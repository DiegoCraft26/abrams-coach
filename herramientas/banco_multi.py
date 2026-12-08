#!/usr/bin/env python3
"""Corredor del banco multi-héroe: ejecuta `coach.motor.recomendar` sobre estados reales.

    python3 herramientas/banco_multi.py --banco data/banco --raiz /ruta/al/repo \
        [--heroes 6,7] [--max-por-heroe 400] [--json salida.json] [--md informe.md]

`--raiz` se antepone a `sys.path` ANTES de importar `coach`: el mismo banco se corre contra
`master` y contra otra rama y se comparan los JSON. Sin red: todo es local.

Qué mide (siempre con n absoluto; sin la muestra el porcentaje no significa nada):
excepciones y tiempo, ocho invariantes, «atasco barato», rareza, estabilidad, acuerdo con las
compras reales (ganadas vs perdidas) y la distribución de lo recomendado. El acuerdo NO es
causal: dice si la política se parece a lo que hacen quienes ganan, no si copiarlo gana.
"""
from __future__ import annotations

import argparse
import gzip
import json
import math
import os
import random
import subprocess
import sys
import time
from collections import Counter, defaultdict

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ_PROPIA = os.path.dirname(AQUI)

INVARIANTES = {
    "i_poseida": "recomendación principal ya poseída o componente de algo poseído",
    "ii_tarjeta_vs_ahora": "tarjeta (recomendaciones[0]) distinta del tile «ahora»",
    "iii_camino_poseido": "camino con ítems poseídos o con estado «tienes»",
    "iv_comprar_sin_oro": "COMPRAR con costo > oro",
    "v_ahorrar_sin_faltante": "AHORRAR con faltan ≤ 0",
    "vi_sin_recomendacion": "sin recomendación alguna con t ≥ 240 s",
    "vii_ahora_vs_decision": "tile «ahora» distinto de decision.item.id",
    "viii_vender_sin_nombre": "VENDER sin venta.nombre",
}
BANDAS = [("4-10", 240, 600), ("10-20", 600, 1200), ("20-30", 1200, 1800), ("30+", 1800, 10 ** 9)]
VENTANA_ACUERDO_S = 180
ATASCO_T, ATASCO_COSTO, ATASCO_ORO, ATASCO_ALMAS = 1200, 1600, 3200, 12000
RAREZA_MIN = 0.05


def banda(t):
    return next(n for n, a, b in BANDAS if a <= t < b)


# ------------------------------------------------------------------ entorno (raíz del repo)
def preparar_raiz(raiz):
    raiz = os.path.abspath(raiz or RAIZ_PROPIA)
    sys.path.insert(0, raiz)
    return raiz


def commit_de(raiz):
    try:
        return subprocess.run(["git", "-C", raiz, "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except Exception:
        return None


def _json(ruta, defecto=None):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


class Entorno:
    """Lo que el corredor necesita del repo bajo prueba, en un solo sitio."""

    def __init__(self, raiz, motor=None):
        self.raiz = raiz
        from coach import catalogo
        from coach.estado import Estado
        self.Estado = Estado
        self.cat = catalogo.cargar()
        if motor is None:
            from coach import motor as motor_mod
            motor = motor_mod.recomendar
        self.motor = motor
        # El bucle real de la app lleva una memoria del objetivo vigente por partida
        # (histéresis dentro del motor): se le pasa al motor que la admita (master no).
        try:
            import inspect
            self.admite_memoria = "memoria" in inspect.signature(motor).parameters
        except (TypeError, ValueError):
            self.admite_memoria = False
        heroes = _json(os.path.join(raiz, "data", "heroes.json"), {}) or {}
        self.nombres = {int(v["id"]): v["nombre"] for v in heroes.values()
                        if isinstance(v, dict) and "id" in v}
        self.componentes = _json(os.path.join(raiz, "data", "componentes.json"), {}) or {}
        self._conoc = {}
        self._base = _json(os.path.join(raiz, "data", "conocimiento.json"))
        try:
            from coach import conocimiento_heroe as _ch
            self._cargador = _ch.cargar
        except Exception:
            self._cargador = None

    def cargar_conocimiento(self, hero_id):
        """(conocimiento, propio). `propio=False` ⇒ «sin conocimiento»: se usa el respaldo
        que usaría la app en partida (el de Abrams) y no se mide rareza con él.
        Cambiar de cargador es cambiar esta función."""
        if hero_id in self._conoc:
            return self._conoc[hero_id]
        res = None
        if self._cargador is not None:
            try:
                c = self._cargador(hero_id)
                if c:
                    res = (c, True)
            except Exception:
                res = None
        if res is None:
            if hero_id == 6 and self._base:
                res = (self._base, True)
            else:
                res = (self._base or {"items": {}, "partidas_base": 0}, False)
        self._conoc[hero_id] = res
        return res

    def nombre(self, hero_id):
        return self.nombres.get(int(hero_id), f"hero_{hero_id}")


# ------------------------------------------------------------------ banco → estado
def leer_heroe(banco, hero_id):
    ruta = os.path.join(banco, f"{hero_id}.jsonl.gz")
    with gzip.open(ruta, "rt", encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]


def heroes_en(banco):
    return sorted(int(f.split(".")[0]) for f in os.listdir(banco) if f.endswith(".jsonl.gz"))


def muestrear_ticks(regs, maximo, semilla):
    """Reduce a ~`maximo` registros conservando PARES consecutivos (para medir estabilidad)
    y repartiendo entre todas las partidas-jugador. Determinista con la semilla."""
    if not maximo or len(regs) <= maximo:
        return regs
    por = defaultdict(list)
    for r in regs:
        por[(r["match_id"], r["cuenta"])].append(r)
    claves = sorted(por)
    rng = random.Random(semilla)
    rng.shuffle(claves)
    claves = claves[:max(1, maximo // 2)]
    cupo = max(2, maximo // len(claves))
    out = []
    for k in sorted(claves):
        ticks = sorted(por[k], key=lambda r: r["t"])
        n = min(cupo, len(ticks))
        i = rng.randrange(0, len(ticks) - n + 1)
        out += ticks[i:i + n]
    return out


def estado_dict(reg, env, previos):
    """`previos`: ticks anteriores de la misma partida-jugador (hasta 3 puntos de historial)."""
    return {
        "t": reg["t"],
        "yo": {"heroe": env.nombre(reg["hero_id"]), "almas": reg["almas"], "oro": reg["oro"],
               "items": [str(i) for i in reg["items"]], "bajas": reg["bajas"],
               "muertes": reg["muertes"], "asistencias": reg["asistencias"]},
        "enemigos": [{"heroe": env.nombre(e["hero_id"]), "almas": e["almas"]} for e in reg["enemigos"]],
        "aliados": [{"heroe": env.nombre(e["hero_id"]), "almas": e["almas"]} for e in reg["aliados"]],
        "confianza": 1, "fuente": "banco",
        "historial": [{"t": p["t"], "a": p["almas"]} for p in previos[-3:]],
    }


# ------------------------------------------------------------------ invariantes
def _id(x):
    return None if x is None else str(x)


def comprobar(res, d, env):
    """Devuelve [(invariante, detalle)] violados para un resultado del motor."""
    viol = []
    yo = d["yo"]
    poseidos = set(yo["items"])
    componentes = set()
    for i in poseidos:
        componentes.update(str(c) for c in env.componentes.get(i, []))
    recs = res.get("recomendaciones") or []
    principal = _id(recs[0].get("id")) if recs else None
    camino = res.get("camino") or []
    ahora = next((p for p in camino if p.get("estado") == "ahora"), None)
    dec = res.get("decision") or {}
    dec_item = _id((dec.get("item") or {}).get("id"))
    if principal and (principal in poseidos or principal in componentes):
        viol.append(("i_poseida", f"{principal} ya lo tienes o es componente de lo que tienes"))
    if principal and ahora and _id(ahora.get("id")) != principal:
        viol.append(("ii_tarjeta_vs_ahora", f"tarjeta {principal} vs ahora {_id(ahora.get('id'))}"))
    malos = [_id(p.get("id")) for p in camino
             if _id(p.get("id")) in poseidos or p.get("estado") == "tienes"]
    if malos:
        viol.append(("iii_camino_poseido", f"camino con {malos}"))
    accion = dec.get("accion")
    costo = (dec.get("item") or {}).get("costo")
    if accion == "COMPRAR" and costo is not None and costo > (yo["oro"] or 0):
        viol.append(("iv_comprar_sin_oro", f"costo {costo} > oro {yo['oro']}"))
    if accion == "AHORRAR":
        falta = dec.get("faltan", (res.get("objetivo") or {}).get("faltan"))
        if falta is not None and falta <= 0:
            viol.append(("v_ahorrar_sin_faltante", f"faltan={falta}"))
    if d["t"] >= 240 and not recs:
        viol.append(("vi_sin_recomendacion", "recomendaciones vacías"))
    if ahora and dec_item and _id(ahora.get("id")) != dec_item:
        viol.append(("vii_ahora_vs_decision", f"ahora {_id(ahora.get('id'))} vs decision {dec_item}"))
    if accion == "VENDER" and not (res.get("venta") or {}).get("nombre"):
        viol.append(("viii_vender_sin_nombre", "VENDER sin venta.nombre"))
    return viol


# ------------------------------------------------------------------ estadística
def wilson(k, n, z=1.96):
    if n <= 0:
        return (None, None)
    p = k / n
    c = (p + z * z / (2 * n)) / (1 + z * z / n)
    h = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / (1 + z * z / n)
    return (max(0.0, c - h), min(1.0, c + h))


def diff_newcombe(k1, n1, k2, n2):
    """IC 95 % de p1 − p2 (Newcombe híbrido); trata los ticks como independientes."""
    if n1 <= 0 or n2 <= 0:
        return None
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    return (p1 - p2 - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2),
            p1 - p2 + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


def diff_bootstrap(g1, g2, reps=400, semilla=11):
    """IC 95 % de p1 − p2 remuestreando PARTIDAS (g = [(aciertos, ticks), ...]); respeta que los
    ticks de una misma partida no son independientes."""
    if not g1 or not g2:
        return None
    rng = random.Random(semilla)
    ds = []
    for _ in range(reps):
        a = [g1[rng.randrange(len(g1))] for _ in g1]
        b = [g2[rng.randrange(len(g2))] for _ in g2]
        n1, n2 = sum(x[1] for x in a), sum(x[1] for x in b)
        if n1 and n2:
            ds.append(sum(x[0] for x in a) / n1 - sum(x[0] for x in b) / n2)
    if not ds:
        return None
    ds.sort()
    return (ds[int(0.025 * len(ds))], ds[min(len(ds) - 1, int(0.975 * len(ds)))])


def entropia(cnt):
    n = sum(cnt.values())
    return -sum(c / n * math.log2(c / n) for c in cnt.values()) if n else 0.0


def pct(k, n):
    return round(100.0 * k / n, 2) if n else None


# ------------------------------------------------------------------ corrida
class Acum:
    """Acumulador por héroe."""

    def __init__(self, hero_id, nombre, propio):
        self.hero_id, self.nombre, self.propio = hero_id, nombre, propio
        self.n = 0
        self.partidas = set()
        self.excepciones = 0
        self.ej_excepciones = []
        self.ms = []
        self.viol = Counter()
        self.ej = defaultdict(list)
        self.atasco = [0, 0]          # [casos, base]
        self.atasco_oro = [0, 0]      # igual, pero exigiendo ORO real ≥ ATASCO_ORO (sin patrimonio)
        self.rareza = [0, 0]
        self.estab = [0, 0]           # [cambios, pares]
        self.acuerdo = {"gano": [0, 0], "perdio": [0, 0]}
        self.acuerdo_banda = defaultdict(lambda: {"gano": [0, 0], "perdio": [0, 0]})
        self.por_partida = defaultdict(lambda: [0, 0, False])   # clave → [aciertos, ticks, gano]
        self.recs = Counter()
        self.recs_banda = defaultdict(Counter)
        self.sin_rec = 0


def _reg_viol(ac, nombre, detalle, d, reg):
    ac.viol[nombre] += 1
    if len(ac.ej[nombre]) < 5:
        ac.ej[nombre].append({"detalle": detalle, "match_id": reg["match_id"], "t": reg["t"], "estado": d})


def correr_heroe(env, hero_id, regs, semilla=7, ver_progreso=None):
    conoc, propio = env.cargar_conocimiento(hero_id)
    ac = Acum(hero_id, env.nombre(hero_id), propio)
    por = defaultdict(list)
    for r in regs:
        por[(r["match_id"], r["cuenta"])].append(r)
    base_n = float((conoc or {}).get("partidas_base") or 0)
    items_c = (conoc or {}).get("items") or {}
    for clave in sorted(por):
        ticks = sorted(por[clave], key=lambda r: r["t"])
        anterior = None
        memoria = {}
        for k, reg in enumerate(ticks):
            d = estado_dict(reg, env, ticks[:k])
            ac.n += 1
            ac.partidas.add(clave)
            t0 = time.perf_counter()
            try:
                cfg = getattr(env, "cfg", None)
                if env.admite_memoria:
                    res = env.motor(env.Estado.desde_dict(d), conoc, env.cat, cfg,
                                    memoria=memoria)
                else:
                    res = env.motor(env.Estado.desde_dict(d), conoc, env.cat, cfg)
                if not isinstance(res, dict):
                    raise TypeError(f"el motor devolvió {type(res).__name__}")
            except Exception as e:  # el motor no puede lanzar nunca: se cuenta, no se oculta
                ac.excepciones += 1
                if len(ac.ej_excepciones) < 5:
                    ac.ej_excepciones.append({"error": f"{type(e).__name__}: {e}", "match_id": reg["match_id"],
                                              "t": reg["t"], "estado": d})
                anterior = None
                continue
            ac.ms.append((time.perf_counter() - t0) * 1000)
            for nombre, det in comprobar(res, d, env):
                _reg_viol(ac, nombre, det, d, reg)
            recs = res.get("recomendaciones") or []
            rec = recs[0] if recs else None
            rid = _id(rec.get("id")) if rec else None
            b = banda(reg["t"])
            if rid:
                ac.recs[rid] += 1
                ac.recs_banda[b][rid] += 1
            else:
                ac.sin_rec += 1
            # atasco barato
            if reg["t"] >= ATASCO_T and rec is not None:
                ac.atasco[1] += 1
                if (rec.get("costo") or 0) <= ATASCO_COSTO and (reg["oro"] >= ATASCO_ORO or reg["almas"] >= ATASCO_ALMAS):
                    ac.atasco[0] += 1
            if reg["t"] >= ATASCO_T and rec is not None and reg["oro"] >= ATASCO_ORO:
                # precio de LISTA: un 3 200 que se paga a 1 600 por completar lo que ya
                # llevas no es una pieza chica.
                ac.atasco_oro[1] += 1
                if (rec.get("costo_lista") or rec.get("costo") or 0) <= ATASCO_COSTO:
                    ac.atasco_oro[0] += 1
            # rareza (solo con conocimiento propio del héroe)
            if propio and rid and base_n:
                ac.rareza[1] += 1
                if (items_c.get(rid, {}).get("n") or 0) / base_n < RAREZA_MIN:
                    ac.rareza[0] += 1
            # estabilidad: ticks consecutivos (60 s) con el mismo inventario
            if anterior is not None and anterior[0] == reg["t"] - 60 and anterior[1] == set(reg["items"]) \
                    and anterior[2] is not None and rid is not None:
                ac.estab[1] += 1
                ac.estab[0] += anterior[2] != rid
            anterior = (reg["t"], set(reg["items"]), rid)
            # acuerdo con la realidad
            if rid:
                prox = {str(s["item_id"]) for s in reg["siguiente"] if s["dt_s"] <= VENTANA_ACUERDO_S}
                hit = int(rid in prox)
                g = "gano" if reg["gano"] else "perdio"
                ac.acuerdo[g][0] += hit
                ac.acuerdo[g][1] += 1
                ac.acuerdo_banda[b][g][0] += hit
                ac.acuerdo_banda[b][g][1] += 1
                pp = ac.por_partida[clave]
                pp[0] += hit
                pp[1] += 1
                pp[2] = bool(reg["gano"])
    return ac


def acuerdo_resumen(g, por_partida):
    """g = {'gano':[k,n],'perdio':[k,n]}; por_partida = {clave: [k, n, gano]}."""
    kg, ng = g["gano"]
    kp, np_ = g["perdio"]
    out = {"gano": {"k": kg, "n": ng, "p": pct(kg, ng), "wilson95": wilson(kg, ng)},
           "perdio": {"k": kp, "n": np_, "p": pct(kp, np_), "wilson95": wilson(kp, np_)}}
    if ng and np_:
        out["diff_pp"] = round(100 * (kg / ng - kp / np_), 2)
        d = diff_newcombe(kg, ng, kp, np_)
        out["diff_ic95_ticks_pp"] = [round(100 * x, 2) for x in d]
        if por_partida is not None:
            bs = diff_bootstrap([(v[0], v[1]) for v in por_partida.values() if v[2]],
                                [(v[0], v[1]) for v in por_partida.values() if not v[2]])
            out["diff_ic95_partidas_pp"] = [round(100 * x, 2) for x in bs] if bs else None
    return out


def resumen_heroe(ac):
    ms = sorted(ac.ms)
    return {
        "hero_id": ac.hero_id, "nombre": ac.nombre, "conocimiento_propio": ac.propio,
        "estados": ac.n, "partidas": len(ac.partidas),
        "excepciones": {"n": ac.excepciones, "ejemplos": ac.ej_excepciones},
        "ms_medio": round(sum(ms) / len(ms), 2) if ms else None,
        "ms_p95": round(ms[min(len(ms) - 1, int(0.95 * len(ms)))], 2) if ms else None,
        "invariantes": {k: {"n": ac.viol.get(k, 0), "de": ac.n, "ejemplos": ac.ej.get(k, [])}
                        for k in INVARIANTES},
        "atasco_barato": {"n": ac.atasco[0], "de": ac.atasco[1], "pct": pct(*ac.atasco)},
        "atasco_oro": {"n": ac.atasco_oro[0], "de": ac.atasco_oro[1],
                       "pct": pct(*ac.atasco_oro)},
        "rareza": {"n": ac.rareza[0], "de": ac.rareza[1], "pct": pct(*ac.rareza),
                   "nota": None if ac.propio else "sin conocimiento propio: no se mide"},
        "estabilidad_cambios": {"n": ac.estab[0], "de": ac.estab[1], "pct": pct(*ac.estab)},
        "acuerdo": acuerdo_resumen(ac.acuerdo, ac.por_partida),
        "acuerdo_por_banda": {b: acuerdo_resumen(ac.acuerdo_banda[b], None) for b, _, _ in BANDAS
                              if b in ac.acuerdo_banda},
        "sin_recomendacion": ac.sin_rec,
        "entropia_bits": round(entropia(ac.recs), 3),
        "ids_distintos": len(ac.recs),
        "top10": _top(ac.recs, ac),
        "top10_por_banda": {b: _top(c, ac) for b, c in ac.recs_banda.items()},
    }


def _top(cnt, ac):
    n = sum(cnt.values())
    return [{"id": i, "veces": c, "pct": pct(c, n)} for i, c in cnt.most_common(10)]


def sumar(acs):
    """Totales: suma de acumuladores (los porcentajes se recalculan sobre las sumas)."""
    t = Acum(0, "TOTAL", False)
    for a in acs:
        t.n += a.n
        t.excepciones += a.excepciones
        t.ms += a.ms
        t.viol.update(a.viol)
        t.sin_rec += a.sin_rec
        t.recs.update(a.recs)
        for b, c in a.recs_banda.items():
            t.recs_banda[b].update(c)
        for i in (0, 1):
            t.atasco[i] += a.atasco[i]
            t.atasco_oro[i] += a.atasco_oro[i]
            t.rareza[i] += a.rareza[i]
            t.estab[i] += a.estab[i]
        for g in ("gano", "perdio"):
            for i in (0, 1):
                t.acuerdo[g][i] += a.acuerdo[g][i]
            for b in a.acuerdo_banda:
                for i in (0, 1):
                    t.acuerdo_banda[b][g][i] += a.acuerdo_banda[b][g][i]
        for k, v in a.por_partida.items():
            t.por_partida[(a.hero_id,) + tuple(k)] = v
        t.partidas |= {(a.hero_id,) + tuple(k) for k in a.partidas}
    return t


def correr(env, banco, heroes=None, max_por_heroe=0, semilla=7, log=None, mitad=-1):
    """`mitad` 0/1 usa solo las partidas con match_id par/impar (validar pesos ajustados
    con `ajustar_pesos.py` en lo que no vieron); -1 usa todas."""
    ids = heroes or heroes_en(banco)
    acs = []
    for h in ids:
        if not os.path.exists(os.path.join(banco, f"{h}.jsonl.gz")):
            if log:
                log(f"héroe {h}: sin archivo en el banco")
            continue
        todos = leer_heroe(banco, h)
        if mitad >= 0:
            todos = [r for r in todos if (int(r["match_id"]) % 2) == mitad]
        regs = muestrear_ticks(todos, max_por_heroe, semilla + h)
        t0 = time.time()
        acs.append(correr_heroe(env, h, regs, semilla))
        if log:
            log(f"héroe {h} ({acs[-1].nombre}): {acs[-1].n} estados en {time.time() - t0:.1f}s")
    tot = sumar(acs)
    res_tot = resumen_heroe(tot)
    res_tot["hero_id"] = None
    res_tot["conocimiento_propio"] = None
    res_tot["rareza"]["nota"] = "solo héroes con conocimiento propio (ver heroes_con_conocimiento_propio)"
    res_tot["heroes_con_conocimiento_propio"] = [a.hero_id for a in acs if a.propio]
    return {"heroes": {str(a.hero_id): resumen_heroe(a) for a in acs}, "total": res_tot}


# ------------------------------------------------------------------ informe Markdown
def _f(x, d=1):
    return "–" if x is None else f"{x:.{d}f}"


def informe_md(res, meta, nombres_items=None):
    nombres_items = nombres_items or {}
    L = [f"# Banco multi-héroe · {meta['fecha']}", "",
         f"- Repo bajo prueba: `{meta['raiz']}` @ `{meta.get('commit')}`",
         f"- Banco: `{meta['banco']}` · héroes {len(res['heroes'])} · estados {res['total']['estados']} · "
         f"partidas-jugador {res['total']['partidas']} · tope por héroe {meta['max_por_heroe'] or 'sin tope'}",
         f"- Con conocimiento propio: {len(res['total']['heroes_con_conocimiento_propio'])} héroes; el resto se mide "
         "con el respaldo del motor (el conocimiento de Abrams) y **no** entra en rareza.", "",
         "Todas las cifras llevan su n. El acuerdo es una correlación con lo que compran quienes ganan, no causalidad. "
         "Los IC de «partidas» remuestrean partidas (los ticks de una partida no son independientes); los de «ticks» "
         "son optimistas.", "",
         "## Tabla por héroe", "",
         "| héroe | partidas | estados | excep. | ms medio/p95 | violaciones (ΣI–VIII) | atasco % (n/de) | rareza % (n/de) | "
         "parpadeo % (n/de) | acuerdo gana % | acuerdo pierde % | Δ pp [IC partidas] | entropía |",
         "|---|---|---|---|---|---|---|---|---|---|---|---|---|"]

    def fila(r, nombre):
        v = sum(x["n"] for x in r["invariantes"].values())
        a = r["acuerdo"]
        ic = a.get("diff_ic95_partidas_pp")
        return (f"| {nombre} | {r['partidas']} | {r['estados']} | {r['excepciones']['n']} | "
                f"{_f(r['ms_medio'])}/{_f(r['ms_p95'])} | {v} | {_f(r['atasco_barato']['pct'])} "
                f"({r['atasco_barato']['n']}/{r['atasco_barato']['de']}) | {_f(r['rareza']['pct'])} "
                f"({r['rareza']['n']}/{r['rareza']['de']}) | {_f(r['estabilidad_cambios']['pct'])} "
                f"({r['estabilidad_cambios']['n']}/{r['estabilidad_cambios']['de']}) | "
                f"{_f(a['gano']['p'])} ({a['gano']['k']}/{a['gano']['n']}) | "
                f"{_f(a['perdio']['p'])} ({a['perdio']['k']}/{a['perdio']['n']}) | "
                f"{_f(a.get('diff_pp'))} {('[' + _f(ic[0]) + ', ' + _f(ic[1]) + ']') if ic else ''} | "
                f"{_f(r['entropia_bits'], 2)} |")
    for r in sorted(res["heroes"].values(), key=lambda r: r["nombre"]):
        L.append(fila(r, r["nombre"] + ("" if r["conocimiento_propio"] else " †")))
    L.append(fila(res["total"], "**TOTAL**"))
    L += ["", "† sin conocimiento propio (respaldo del motor).", "", "## Invariantes (violaciones / estados, total)", "",
          "| invariante | n | de | % |", "|---|---|---|---|"]
    tot = res["total"]
    for k, desc in INVARIANTES.items():
        x = tot["invariantes"][k]
        L.append(f"| {k}: {desc} | {x['n']} | {x['de']} | {_f(pct(x['n'], x['de']), 2)} |")
    L += ["", "## Acuerdo por franja de tiempo (total)", "", "| franja | gana % (k/n) | pierde % (k/n) | Δ pp [IC ticks] |",
          "|---|---|---|---|"]
    for b, a in tot["acuerdo_por_banda"].items():
        ic = a.get("diff_ic95_ticks_pp")
        L.append(f"| {b} min | {_f(a['gano']['p'])} ({a['gano']['k']}/{a['gano']['n']}) | "
                 f"{_f(a['perdio']['p'])} ({a['perdio']['k']}/{a['perdio']['n']}) | "
                 f"{_f(a.get('diff_pp'))} {('[' + _f(ic[0]) + ', ' + _f(ic[1]) + ']') if ic else ''} |")
    L += ["", "## Top-3 recomendado por héroe y franja", ""]
    for r in sorted(res["heroes"].values(), key=lambda r: r["nombre"]):
        partes = []
        for b, top in r["top10_por_banda"].items():
            s = ", ".join(f"{nombres_items.get(x['id'], x['id'])} {x['pct']:.0f}%" for x in top[:3])
            partes.append(f"{b}: {s}")
        L.append(f"- **{r['nombre']}** (ids distintos {r['ids_distintos']}): " + " · ".join(partes))
    L.append("")
    return "\n".join(L)


# ------------------------------------------------------------------ CLI
def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--banco", default=os.path.join(RAIZ_PROPIA, "data", "banco"))
    p.add_argument("--raiz", default=None, help="repo con el motor a probar (por defecto, este)")
    p.add_argument("--heroes", default=None, help="ids separados por comas")
    p.add_argument("--max-por-heroe", type=int, default=0)
    p.add_argument("--mitad", type=int, default=-1,
                   help="0/1: solo partidas con match_id par/impar (validación de pesos ajustados)")
    p.add_argument("--semilla", type=int, default=7)
    p.add_argument("--json", dest="salida_json")
    p.add_argument("--md", dest="salida_md")
    p.add_argument("--motor-falso", default=None, help="modulo:funcion con la firma de recomendar (pruebas)")
    p.add_argument("--cfg", default=None,
                   help='JSON con claves de CFG_DEFECTO a cambiar, p. ej. \'{"politica":"camino"}\' '
                        "(política heredada con los mismos datos)")
    a = p.parse_args(argv)
    raiz = preparar_raiz(a.raiz)
    motor = None
    if a.motor_falso:
        import importlib
        mod, fn = a.motor_falso.split(":")
        motor = getattr(importlib.import_module(mod), fn)
    env = Entorno(raiz, motor)
    env.cfg = json.loads(a.cfg) if a.cfg else None
    if env.cfg:
        from coach import motor as _m
        env.cfg = {**_m.CFG_DEFECTO, **env.cfg}
    heroes = [int(x) for x in a.heroes.split(",")] if a.heroes else None
    res = correr(env, a.banco, heroes, a.max_por_heroe, a.semilla,
                 log=lambda s: print(s, file=sys.stderr, flush=True), mitad=a.mitad)
    meta = {"fecha": time.strftime("%Y-%m-%d"), "raiz": raiz, "commit": commit_de(raiz),
            "banco": a.banco, "max_por_heroe": a.max_por_heroe, "semilla": a.semilla}
    res["meta"] = meta
    if a.salida_json:
        with open(a.salida_json, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=1)
    nombres = {i: (d.get("nombre") or i) for i, d in env.cat.items()}
    md = informe_md(res, meta, nombres)
    if a.salida_md:
        with open(a.salida_md, "w", encoding="utf-8") as f:
            f.write(md)
    else:
        print(md)
    t = res["total"]
    print(f"estados {t['estados']} · excepciones {t['excepciones']['n']} · "
          f"violaciones {sum(x['n'] for x in t['invariantes'].values())}", file=sys.stderr)


def _fijar_semilla_de_hash():
    """El motor desempata recorriendo sets: con otro PYTHONHASHSEED cambian ~2-3 % de las
    recomendaciones (medido). Para comparar ramas hay que fijarla: se re-ejecuta una vez."""
    if os.environ.get("PYTHONHASHSEED") != "0":
        os.environ["PYTHONHASHSEED"] = "0"
        os.execv(sys.executable, [sys.executable] + sys.argv)


if __name__ == "__main__":
    _fijar_semilla_de_hash()
    main()
