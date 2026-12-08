#!/usr/bin/env python3
"""Construye el conocimiento de TODOS los héroes jugables: un solo proceso reproducible.

Salida (todo versionado):
  data/conocimiento/<hero_id>.json   mismo esquema que data/conocimiento.json (Abrams, legado) + `wpa`
  data/conocimiento/indice.json      resumen por héroe (partidas, franja, ítems, flujo, WPA, estado)
  data/heroes/<clave>.json           apertura, hitos de almas, fases y ritmo medidos

Uso:
  python3 herramientas/construir_heroes.py --todos                 # los ~44 héroes
  python3 herramientas/construir_heroes.py --hero 6 --hero Haze    # solo esos
  python3 herramientas/construir_heroes.py --todos --solo-wpa      # refresca solo `wpa` (4 llamadas por franja)
  python3 herramientas/construir_heroes.py --todos --offline       # solo la caché en disco, cero red
  python3 herramientas/construir_heroes.py --check                 # valida lo generado; exit != 0 si falla

Ventana: `--desde` (defecto 2026-11-26, inicio del parche vigente: la lista de parches de la
API, /v1/patches, no trae ninguno posterior al 15-oct, así que se usa la misma fecha que
`regenerar_conocimiento.py`) hasta hoy. Franja de rango (`average_badge` de ambos equipos):
`--badge` (51-76); si el héroe no llega a 20 000 partidas se ensancha a 41-86 y luego a
«todas» (sin filtro de rango; incluye partidas sin rango); queda escrito en `franja`.

Costo: se mide `x-ch-read-compressed-bytes` y `coach/fuentes/api_analitica.py` frena al llegar a
30 000 MB/h propios (la API da 65 000 MB/h por IP, compartidos con otros procesos) y respeta 429.
Todo se cachea en ~/.cache/abrams-coach/analitica/ (vigencia 24 h; `--offline` la ignora).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.error
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from coach import conocimiento as C  # noqa: E402
from coach.fuentes import api_analitica as A  # noqa: E402
from herramientas.heroes import derivar as D  # noqa: E402

DATA = RAIZ / "data"
SALIDA = DATA / "conocimiento"
HEROES_DIR = DATA / "heroes"
LEGADO = DATA / "conocimiento.json"
HERO_LEGADO = 6          # Abrams: sus `pares` y `counters` no se pueden recalcular barato
MIN_PURCHASES_WPA = 20
TTL_S = 24 * 3600
ESPERA_MAX_S = 3 * 3600


class SinDatos(Exception):
    pass


class Cliente:
    """`api_analitica.pedir` con reintentos, espera de presupuesto y modo sin red."""

    def __init__(self, offline=False, ttl_s=TTL_S, log=print):
        self.offline, self.ttl_s, self.log = offline, ttl_s, log

    def pedir(self, ruta, **params):
        params = {k: v for k, v in params.items() if v is not None}
        if self.offline:
            try:
                return A.pedir(ruta, solo_cache=True, **params)
            except A.SinCache as exc:
                raise SinDatos(f"sin caché de {ruta} {params}") from exc
        espera_total = 0.0
        fallos = 0
        while True:
            try:
                return A.pedir(ruta, timeout=180.0, ttl_s=self.ttl_s, **params)
            except A.PresupuestoAgotado as exc:
                espera = 65.0
                if espera_total + espera > ESPERA_MAX_S:
                    raise SinDatos(f"presupuesto agotado: {exc}") from exc
                self.log(f"    · presupuesto: {exc}; espero {espera:.0f} s")
                time.sleep(espera)
                espera_total += espera
            except urllib.error.HTTPError as exc:
                if exc.code == 429:   # api_analitica ya apuntó el retry-after
                    continue
                fallos += 1
                if fallos >= 4:
                    raise SinDatos(f"{ruta} {params}: HTTP {exc.code}") from exc
                time.sleep(3 * fallos)
            except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
                fallos += 1
                if fallos >= 4:
                    raise SinDatos(f"{ruta} {params}: {exc}") from exc
                time.sleep(3 * fallos)


def ts_desde(desde: str) -> int:
    return int(dt.datetime.strptime(desde, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())


def filtro_franja(franja: str, desde: str) -> dict:
    f = {"min_unix_timestamp": ts_desde(desde)}
    if franja != "todas":
        lo, hi = (int(x) for x in franja.split("-"))
        f.update(min_average_badge=lo, max_average_badge=hi)
    return f


def cargar_json(ruta, defecto=None):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def escribir(ruta: Path, datos, minificar=False):
    ruta.parent.mkdir(parents=True, exist_ok=True)
    txt = (json.dumps(datos, ensure_ascii=False, separators=(",", ":")) if minificar
           else json.dumps(datos, ensure_ascii=False, indent=2))
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(txt + "\n", encoding="utf-8")
    tmp.replace(ruta)


class Corrida:
    def __init__(self, args, log=print):
        self.a, self.log = args, log
        self.cli = Cliente(offline=args.offline, log=log)
        self.cat = cargar_json(DATA / "catalogo.json", {})
        self.assets = D.jugables(self.cli.pedir("/v1/assets/heroes"))
        self.ids = {h["id"] for h in self.assets}
        self.hero_stats = {}      # franja -> {hero_id: fila}
        self.matchups_crudos = {}  # franja -> filas
        self.wpa_crudo = {}       # franja -> [4 respuestas]
        self.legado = cargar_json(LEGADO, {}) if LEGADO.exists() else {}
        self.heroes_index = {D.indice_de(h["name"]): str(h["id"]) for h in self.assets}

    # ---- datos compartidos por franja (una llamada devuelve TODOS los héroes)
    def stats_franja(self, franja):
        if franja not in self.hero_stats:
            filas = self.cli.pedir("/v1/analytics/hero-stats", **filtro_franja(franja, self.a.desde))
            self.hero_stats[franja] = {r["hero_id"]: r for r in filas}
        return self.hero_stats[franja]

    def matchups_franja(self, franja):
        if franja not in self.matchups_crudos:
            self.matchups_crudos[franja] = self.cli.pedir(
                "/v1/analytics/hero-counter-stats", **filtro_franja(franja, self.a.desde))
        return self.matchups_crudos[franja]

    def wpa_franja(self, franja):
        if franja not in self.wpa_crudo:
            self.log(f"  WPA franja {franja}: 4 ventanas (≈330 MB c/u)")
            f = filtro_franja(franja, self.a.desde)
            self.wpa_crudo[franja] = [
                self.cli.pedir("/v1/analytics/item-wpa-stats", bucket="hero", min_purchases=MIN_PURCHASES_WPA,
                               min_bought_at_s=lo, max_bought_at_s=hi, **f)
                for lo, hi in D.VENTANAS_WPA]
        return self.wpa_crudo[franja]

    def elegir_franja(self, hero_id):
        ladder = [self.a.badge] + [f for f in D.FRANJAS_ENSANCHE if f != self.a.badge]
        intentos = []
        for f in ladder:
            fila = self.stats_franja(f).get(hero_id)
            intentos.append((f, fila["matches"] if fila else 0))
            if intentos[-1][1] >= self.a.min_partidas:
                break
        return D.elegir_franja(intentos, self.a.min_partidas), intentos

    # ---- un héroe
    def construir(self, h):
        hid, nombre = h["id"], h["name"]
        (franja, partidas, suficiente), intentos = self.elegir_franja(hid)
        if not partidas:
            raise SinDatos(f"{nombre}: sin partidas en ninguna franja")
        hs = self.stats_franja(franja)[hid]
        base = hs["wins"] / hs["matches"]
        f = filtro_franja(franja, self.a.desde)
        istats = self.cli.pedir("/v1/analytics/item-stats", hero_ids=hid, **f)
        temprano = self.cli.pedir("/v1/analytics/item-stats", hero_ids=hid, max_bought_at_s=300, **f)
        flujo_crudo = self.cli.pedir("/v1/analytics/item-flow-stats", hero_ids=hid, **f)
        curva = self.cli.pedir("/v1/analytics/player-performance-curve", hero_ids=hid, resolution=0, **f)

        min_items = D.min_items_para(partidas)
        k = C.estimar_k(istats, base, min_items=min_items)
        items, regresion = C.construir_items(istats, self.cat, base, min_items=min_items, k=k)
        regresion["k_encogimiento"] = k
        regresion["min_items"] = min_items
        desconocidos = sorted(i for i in items if i not in self.cat)

        pares, counters, nota_legado = [], {}, None
        if hid == HERO_LEGADO and self.legado.get("hero_id") == hid:
            ratio = partidas / (self.legado.get("partidas_base") or partidas)
            for iid, v in self.legado["items"].items():   # lo que la ventana no alcanza a medir
                if iid not in items:
                    fila = dict(v)
                    fila["n"] = max(1, round(v["n"] * ratio))
                    fila["fuente"] = "legado-" + str(self.legado.get("generado", "?"))[:10]
                    items[iid] = fila
            pares = [p for p in self.legado.get("pares", []) if p["a"] in items and p["b"] in items]
            counters = self.legado.get("counters", {})
            nota_legado = "pares y counters del conocimiento legado (no se recalculan: ~43 llamadas)"

        flujo = C.construir_flujo(self.cat, items, datos=flujo_crudo, partidas=partidas, minimo=20)
        wpa_items = D.indexar_wpa(self.wpa_franja(franja), hid)
        wpa0 = {i: v[0] for i, v in wpa_items.items() if v[0]}
        apertura_ids, detalle = D.elegir_apertura(temprano, self.cat, partidas, wpa0, base)
        eco = D.derivar_economia(curva)
        franja_meta = {
            "badge": franja, "desde": self.a.desde, "partidas": partidas,
            "winrate": round(base, 5),
            "ensanchada": franja != self.a.badge,
            "intentos": [{"badge": b, "partidas": n} for b, n in intentos],
            "minimo_partidas": self.a.min_partidas, "suficiente": suficiente,
            "fuente": "api.deadlock-api.com /v1/analytics/{hero-stats,item-stats,item-flow-stats,"
                      "item-wpa-stats,hero-counter-stats,player-performance-curve}",
            "alcance": "items, regresion, flujo, matchup_base y wpa medidos en la franja y ventana; "
                       + (nota_legado if nota_legado else "pares y counters vacíos (no se miden por héroe)"),
        }
        k_hero = {
            "generado": D.ahora(), "heroe": nombre, "hero_id": hid,
            "partidas_base": partidas, "winrate_base": round(base, 5),
            "regresion": regresion, "items": items, "pares": pares, "counters": counters,
            "matchup_base": D.matchups(self.matchups_franja(franja), hid, self.ids),
            "flujo": flujo, "heroes_index": self.heroes_index, "franja": franja_meta,
            "wpa": {"ventanas_s": D.VENTANAS_WPA, "items": wpa_items,
                    "parametros": D.parametros_wpa(franja, self.a.desde, MIN_PURCHASES_WPA)},
        }
        nodos, aristas = D.tamano_flujo(flujo)
        alertas = []
        if not suficiente:
            alertas.append(f"datos pobres: {partidas} partidas aun en «{franja}» (< {self.a.min_partidas})")
        elif franja != self.a.badge:
            alertas.append(f"franja ensanchada a {franja} ({intentos[0][1]} partidas en {self.a.badge})")
        if h.get("in_development"):
            alertas.append("héroe marcado in_development en la API")
        if desconocidos:
            alertas.append(f"{len(desconocidos)} ítems fuera de data/catalogo.json")
        if not apertura_ids:
            alertas.append("sin apertura medible")
        elif any(d["sin_wpa"] for d in detalle):
            alertas.append("apertura sin WPA para algún ítem")
        if eco is None:
            alertas.append("curva de almas sin muestra: hitos/fases/ritmo = respaldo de Abrams")
        if not wpa_items:
            alertas.append("sin filas de WPA")
        indice = {
            "nombre": nombre, "clave": D.clave_de(nombre), "archivo": f"{hid}.json",
            "generado": k_hero["generado"], "partidas_base": partidas, "franja": franja,
            "items_medidos": len(items), "nodos_flujo": nodos, "aristas_flujo": aristas,
            "con_wpa": sum(1 for v in wpa_items.values() if any(v)),
            "estado": "ok" if suficiente and franja == self.a.badge
                      else "ensanchada" if suficiente else "datos_pobres",
            "alertas": alertas,
            "apertura": [d["nombre"] for d in detalle],
        }
        return k_hero, indice, (apertura_ids, detalle, eco, base, partidas, franja)

    def solo_wpa(self, h):
        ruta = SALIDA / f"{h['id']}.json"
        k = cargar_json(ruta)
        if not k:
            raise SinDatos(f"{h['name']}: no hay {ruta.name} para refrescar solo el WPA")
        franja = k["franja"]["badge"]
        k["wpa"]["items"] = D.indexar_wpa(self.wpa_franja(franja), h["id"])
        k["wpa"]["parametros"] = D.parametros_wpa(franja, self.a.desde, MIN_PURCHASES_WPA)
        k["generado"] = D.ahora()
        return k


def escribir_heroe(h, ap_ids, detalle, eco, partidas, franja, desde):
    """data/heroes/<clave>.json. Los archivos que ya existían (guías o `lab.db`) conservan su
    apertura y sus campos; lo medido va en `medido`, y solo se rellena lo que faltaba."""
    clave = D.clave_de(h["name"])
    ruta = HEROES_DIR / f"{clave}.json"
    hoy = dt.date.today().isoformat()
    fuente = (f"api.deadlock-api.com item-stats (compras < 300 s) + item-wpa-stats 0-600 s; "
              f"{partidas} partidas, franja {franja}, desde {desde}")
    medido = {"apertura": {"items": ap_ids, "fuente": fuente, "fecha": hoy, "detalle": detalle}}
    notas = []
    if eco:
        medido.update(eco)
        medido["economia_fuente"] = (f"api.deadlock-api.com player-performance-curve (resolución 0): almas medias "
                                     f"de {partidas} partidas, franja {franja}, desde {desde}; fases = almas en "
                                     f"{', '.join(f'{n} {t}s' for n, t in D.FASES_T)}; ritmo = almas medias al min 25 / 25")
    else:
        notas.append("Hitos, fases y ritmo: la curva de almas no tiene muestra suficiente; rige el respaldo de Abrams.")
    previo = cargar_json(ruta)
    if previo is not None and previo.get("generado_por") == "construir_heroes":
        previo = None            # lo escribió esta herramienta: se regenera entero
    if previo is None:
        from coach.decision import heroe as H
        e = eco or {k: H.ABRAMS[k] for k in ("hitos_almas", "fases", "ritmo_esperado_por_min")}
        datos = {"id": h["id"], "nombre": h["name"], "clave": clave,
                 "apertura": medido["apertura"], **e}
        if eco:
            datos["economia_fuente"] = medido["economia_fuente"]
        if not ap_ids:
            notas.append("No se pudo medir una apertura: no hay ítem ≤800 almas comprado pronto con muestra suficiente.")
        datos["notas"] = " ".join(["Generado por herramientas/construir_heroes.py; no es una build cerrada: es el pozo temprano medido."] + notas)
        datos["generado_por"] = "construir_heroes"
    else:
        datos = previo
        datos["medido"] = medido
        for k in ("hitos_almas", "fases", "ritmo_esperado_por_min"):
            if k not in datos and eco:
                datos[k] = eco[k]
                datos[k + "_fuente"] = "medido: " + medido["economia_fuente"]
        previa = datos.get("notas", "").split(" [construir_heroes]")[0]   # idempotente
        datos["notas"] = (previa + " [construir_heroes] La apertura de arriba se conserva; "
                          "la medida con la API está en `medido`. " + " ".join(notas)).strip()
    escribir(ruta, datos)   # data/heroes se queda con sangría: son archivos chicos y revisables
    return ruta


def actualizar_indice(entradas: dict, minificar=False):
    ruta = SALIDA / "indice.json"
    indice = cargar_json(ruta, {})
    indice.update(entradas)
    escribir(ruta, dict(sorted(indice.items(), key=lambda kv: int(kv[0]))), minificar)


def seleccionar(corrida, args):
    if args.todos:
        return corrida.assets
    sel = []
    for q in args.hero or []:
        for h in corrida.assets:
            if str(h["id"]) == q or h["name"].lower() == q.lower() or D.clave_de(h["name"]) == D.clave_de(q):
                sel.append(h)
                break
        else:
            raise SystemExit(f"héroe no jugable o desconocido: {q}")
    return sel


def chequear(log=print) -> int:
    """Valida lo generado (esquema, índice, data/heroes). Código != 0 si algo falla."""
    problemas = []
    indice = cargar_json(SALIDA / "indice.json")
    archivos = sorted(p for p in SALIDA.glob("*.json") if p.name != "indice.json")
    if indice is None:
        problemas.append("falta data/conocimiento/indice.json")
        indice = {}
    if not archivos:
        problemas.append("no hay data/conocimiento/<hero_id>.json")
    for p in archivos:
        k = cargar_json(p)
        if k is None:
            problemas.append(f"{p.name}: JSON ilegible")
            continue
        for m in D.validar(k):
            problemas.append(f"{p.name}: {m}")
        if str(k.get("hero_id")) != p.stem:
            problemas.append(f"{p.name}: hero_id {k.get('hero_id')} no coincide con el archivo")
        e = indice.get(p.stem)
        if e is None:
            problemas.append(f"{p.name}: no está en indice.json")
        elif e["partidas_base"] != k.get("partidas_base") or e["items_medidos"] != len(k.get("items", {})):
            problemas.append(f"{p.name}: indice.json no coincide con el archivo")
        h = cargar_json(HEROES_DIR / f"{D.clave_de(k.get('heroe', ''))}.json")
        if h is None:
            problemas.append(f"{p.name}: falta data/heroes/{D.clave_de(k.get('heroe', ''))}.json")
        else:
            problemas += [f"{p.name}: {m}" for m in D.validar_heroe(h)]
    for i in indice:
        if not (SALIDA / f"{i}.json").exists():
            problemas.append(f"indice.json menciona {i} y no existe su archivo")
    for m in problemas:
        log("✗ " + m)
    log(f"{len(archivos)} héroes revisados, {len(problemas)} problemas")
    return 1 if problemas else 0


def tabla_cobertura() -> str:
    """Tabla markdown por héroe desde data/conocimiento/indice.json (para el informe de cobertura)."""
    indice = cargar_json(SALIDA / "indice.json", {})
    filas = ["| id | héroe | partidas | franja | ítems | nodos/aristas flujo | ítems con WPA | apertura | estado y alertas |",
             "|---:|---|---:|---|---:|---:|---:|---|---|"]
    for hid, e in sorted(indice.items(), key=lambda kv: -kv[1]["partidas_base"]):
        al = "; ".join(e.get("alertas", [])) or "—"
        filas.append(f"| {hid} | {e['nombre']} | {format(e['partidas_base'], ',').replace(',', ' ')} | {e['franja']} | {e['items_medidos']} | "
                     f"{e['nodos_flujo']}/{e['aristas_flujo']} | {e['con_wpa']} | {', '.join(e.get('apertura', [])) or '—'} | "
                     f"{e['estado']}: {al} |")
    return "\n".join(filas)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--todos", action="store_true", help="todos los héroes jugables")
    g.add_argument("--hero", action="append", help="id, nombre o clave (repetible)")
    g.add_argument("--tabla", action="store_true", help="imprime la tabla de cobertura (markdown) desde indice.json")
    g.add_argument("--check", action="store_true", help="valida lo generado y sale con código != 0 si falla")
    ap.add_argument("--desde", default="2026-11-26", help="inicio de la ventana (AAAA-MM-DD, UTC)")
    ap.add_argument("--badge", default="51-76", help="franja de rango preferida (51-76, 41-86 o 'todas')")
    ap.add_argument("--min-partidas", type=int, default=D.MIN_PARTIDAS, help="partidas mínimas para no ensanchar")
    ap.add_argument("--solo-wpa", action="store_true", help="refresca solo `wpa` de los archivos existentes")
    ap.add_argument("--offline", action="store_true", help="solo la caché en disco (cero red)")
    ap.add_argument("--minificar", action="store_true", help="JSON sin sangría")
    ap.add_argument("--max-por-hora", type=int, default=600, help="tope de peticiones/hora (defecto del cliente: 120)")
    args = ap.parse_args(argv)

    if args.check:
        return chequear()
    if args.tabla:
        print(tabla_cobertura())
        return 0
    if not (args.todos or args.hero):
        ap.error("indica --todos, --hero o --check")
    A.configurar(max_por_hora=args.max_por_hora)
    c = Corrida(args)
    sel = seleccionar(c, args)
    print(f"{len(sel)} héroes · franja {args.badge} · desde {args.desde}"
          f"{' · offline' if args.offline else ''}{' · solo WPA' if args.solo_wpa else ''}", flush=True)
    entradas, fallos = {}, []
    for i, h in enumerate(sel, 1):
        t0 = time.time()
        try:
            if args.solo_wpa:
                k = c.solo_wpa(h)
                escribir(SALIDA / f"{h['id']}.json", k, args.minificar)
                ind = cargar_json(SALIDA / "indice.json", {}).get(str(h["id"]), {})
                if ind:
                    ind["con_wpa"] = sum(1 for v in k["wpa"]["items"].values() if any(v))
                    ind["generado"] = k["generado"]
                    entradas[str(h["id"])] = ind
                print(f"[{i}/{len(sel)}] {h['name']}: WPA de {len(k['wpa']['items'])} ítems", flush=True)
                continue
            k, ind, (ap_ids, detalle, eco, base, partidas, franja) = c.construir(h)
            escribir(SALIDA / f"{h['id']}.json", k, args.minificar)
            escribir_heroe(h, ap_ids, detalle, eco, partidas, franja, args.desde)
            entradas[str(h["id"])] = ind
            print(f"[{i}/{len(sel)}] {h['name']}: {partidas} partidas ({franja}), {ind['items_medidos']} ítems, "
                  f"flujo {ind['nodos_flujo']}/{ind['aristas_flujo']}, WPA {ind['con_wpa']}, "
                  f"apertura {ind['apertura']} [{time.time() - t0:.0f} s]"
                  f"{' ⚠ ' + '; '.join(ind['alertas']) if ind['alertas'] else ''}", flush=True)
        except SinDatos as exc:
            fallos.append((h["name"], str(exc)))
            print(f"[{i}/{len(sel)}] {h['name']}: FALLÓ: {exc}", flush=True)
        if entradas and i % 5 == 0:
            actualizar_indice(entradas, args.minificar)
            entradas = {}
    if entradas:
        actualizar_indice(entradas, args.minificar)
    print("presupuesto:", A.presupuesto())
    if fallos:
        print(f"{len(fallos)} héroes sin generar:", ", ".join(n for n, _ in fallos))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
