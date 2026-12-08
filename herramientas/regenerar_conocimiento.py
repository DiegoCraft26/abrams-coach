#!/usr/bin/env python3
"""Regenera la parte `items` del conocimiento para una franja de rango y un parche.

El `conocimiento.json` heredado es de todos los rangos y del 6-nov (1 945 004 partidas).
Esta herramienta pide a la API `item-stats` y `hero-stats` filtrados por franja y fecha
(2 llamadas, ~35 KB) y rehace lo que depende de esa población: `items` (winrate, lift,
lift residual, popularidad `n`), la regresión por tiempo de compra, el encogimiento (K por
empírico-Bayes: con 56 mil partidas no cabe el K=4000 pensado para 1.9 M), `partidas_base` y
`winrate_base`. **No toca** counters, pares ni flujo: su muestra (millones de partidas)
no se puede igualar por franja y el motor exige `n >= 3000` por celda de counter.

Por qué importa `partidas_base`: el filtro del refuerzo (`refuerzo_pick_min`) calcula
popularidad como `n / partidas_base`. Con la base de noviembre dejaba pasar ítems que
hoy casi nadie lleva en tu franja; con la franja, la popularidad es la de hoy.

Los ítems que en la franja no llegan a `MIN_ITEMS_FRANJA` compras NO se borran: conservan
su fila de noviembre con `n` reescalado a la base de la franja, `lift_residual` encogido
hacia 0 según ese `n` y `fuente: "nov-2026-11-06"`. Borrarlos quitó del motor a Toxic
Bullets e Inhibitor (antisanación) y dejó sin contar ítems que el jugador ya llevaba
(revisión independiente, 2026-12-05).

Escribe un archivo candidato; solo `--aplicar` lo vuelve el conocimiento activo, y solo
si pasan las puertas. **Las puertas comprueban que los datos llegan bien** (filtro de la
API aplicado, tamaño de muestra, orden de popularidad y de winrate contra el data lake);
no prueban que el lift sea causal ni validan contra otra fuente: el juez es el mismo
proveedor y su ventana se traslapa con la del candidato.

Uso:
    python3 herramientas/regenerar_conocimiento.py                 # candidato + puertas
    python3 herramientas/regenerar_conocimiento.py --aplicar       # y lo activa si pasa
    python3 herramientas/regenerar_conocimiento.py --desde 2026-11-26 --badge 51-76
Deshacer: `cp data/conocimiento.base-2026-11-06.json data/conocimiento.json` (o `git revert`
del commit que lo activó). La base de noviembre no se modifica nunca.
"""
from __future__ import annotations

import argparse
import copy
import datetime as dt
import json
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from coach import conocimiento as C  # noqa: E402

DATA = RAIZ / "data"
JUEZ = RAIZ / "informes" / "lab" / "revision-items-2026-12-05" / "poblacion-abrams-tiers5-7.json"
MIN_ITEMS_FRANJA = 100       # n mínimo por ítem en la franja (la base vieja usaba 200 sobre 1.9 M)
PUERTA_SPEARMAN = 0.90       # popularidad nueva contra la del data lake (V2), ítems en común
PUERTA_ITEMS = 100
PUERTA_WINRATE = 0.80        # winrate por ítem contra el del data lake (más ruidoso que la popularidad)
PUERTA_PARTIDAS = 20_000


def rangos(valores: list[float]) -> list[float]:
    """Rangos con empates promediados (para Spearman sin scipy)."""
    orden = sorted(range(len(valores)), key=lambda i: valores[i])
    r = [0.0] * len(valores)
    i = 0
    while i < len(orden):
        j = i
        while j + 1 < len(orden) and valores[orden[j + 1]] == valores[orden[i]]:
            j += 1
        for k in range(i, j + 1):
            r[orden[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 5 or len(a) != len(b):
        return None
    ra, rb = rangos(a), rangos(b)
    ma, mb = sum(ra) / len(ra), sum(rb) / len(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb))
    va = sum((x - ma) ** 2 for x in ra)
    vb = sum((y - mb) ** 2 for y in rb)
    return cov / (va * vb) ** 0.5 if va and vb else None


def pedir(ruta: str, **params):
    time.sleep(0.5)            # cortesía: son 2 llamadas, el límite de la API es muy superior
    datos = C.get(ruta, **params)
    if not datos:
        raise SystemExit(f"la API no devolvió datos de {ruta} {params}")
    return datos


def candidato(viejo: dict, istats: list, hs: dict, cat: dict, meta: dict) -> dict:
    base = hs["wins"] / hs["matches"]
    k = C.estimar_k(istats, base, min_items=MIN_ITEMS_FRANJA)
    items, regresion = C.construir_items(istats, cat, base, min_items=MIN_ITEMS_FRANJA, k=k)
    regresion["k_encogimiento"] = k
    nuevo = copy.deepcopy(viejo)
    # Lo que la franja no alcanza a medir se conserva de noviembre, a la escala de la franja.
    ratio = hs["matches"] / (viejo.get("partidas_base") or hs["matches"])
    for iid, v in viejo["items"].items():
        if iid in items:
            continue
        n_viejo = max(1, v.get("n") or 1)
        n_nuevo = max(1, round(n_viejo * ratio))
        crudo = (v.get("lift_residual") or 0.0) / (n_viejo / (n_viejo + C.K_ENCOGIMIENTO))
        fila = dict(v)
        fila["n"] = n_nuevo
        fila["lift_residual"] = round(crudo * (n_nuevo / (n_nuevo + k)), 5)
        fila["fuente"] = "nov-2026-11-06"
        items[iid] = fila
    nuevo["items"] = items
    nuevo["regresion"] = regresion
    nuevo["partidas_base"] = hs["matches"]
    nuevo["winrate_base"] = round(base, 5)
    nuevo["generado"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    # los pares solo valen si sus dos ítems siguen en el conocimiento (ahora son todos)
    nuevo["pares"] = [p for p in viejo.get("pares", []) if p["a"] in items and p["b"] in items]
    nuevo["franja"] = meta
    return nuevo


def puertas(nuevo: dict, viejo: dict, juez: dict | None) -> list[dict]:
    res = []
    ni = len(nuevo["items"])
    res.append({"puerta": f"ítems ≥ {PUERTA_ITEMS}", "valor": ni, "ok": ni >= PUERTA_ITEMS})
    perdidos = [i for i in viejo["items"] if i not in nuevo["items"]]
    res.append({"puerta": "ningún ítem del conocimiento anterior se pierde", "valor": len(perdidos),
                "ok": not perdidos})
    pb = nuevo["partidas_base"]
    res.append({"puerta": f"partidas de la franja ≥ {PUERTA_PARTIDAS:,}".replace(",", " "),
                "valor": pb, "ok": pb >= PUERTA_PARTIDAS})
    if juez:
        # El juez cuenta el ítem en el inventario FINAL; `item-stats` cuenta compras, y lo
        # que se compra y se vende (Spirit Strike, Duration Extender: ~92 % vendidos) sale
        # «popular» en una y raro en la otra. La comparación justa es con lo que se
        # conserva: tasa_venta < 0.3. Se imprime también la de todos, como referencia.
        def rho_de(items, base_n, filtro):
            com = [i for i in juez["items"] if i in items and filtro(items[i])]
            a = [items[i]["n"] / base_n for i in com]
            b = [juez["items"][i]["n2"] / juez["partidas_v2"] for i in com]
            return spearman(a, b), len(com)

        rho, n = rho_de(nuevo["items"], nuevo["partidas_base"], lambda x: x["tasa_venta"] < 0.3)
        res.append({"puerta": f"Spearman popularidad vs data lake (ítems que se conservan) ≥ {PUERTA_SPEARMAN}",
                    "valor": None if rho is None else round(rho, 3), "n": n,
                    "ok": rho is not None and rho >= PUERTA_SPEARMAN})
        com = [i for i in juez["items"] if i in nuevo["items"]
               and nuevo["items"][i]["tasa_venta"] < 0.3 and nuevo["items"][i].get("fuente") is None]
        rho_w = spearman([nuevo["items"][i]["winrate"] for i in com],
                         [juez["items"][i]["wr2"] for i in com])
        res.append({"puerta": f"Spearman winrate vs data lake (ítems que se conservan) ≥ {PUERTA_WINRATE}",
                    "valor": None if rho_w is None else round(rho_w, 3), "n": len(com),
                    "ok": rho_w is not None and rho_w >= PUERTA_WINRATE})
        rho_t, n_t = rho_de(nuevo["items"], nuevo["partidas_base"], lambda x: True)
        res.append({"puerta": "referencia: todos los ítems (compras vs inventario final)",
                    "valor": None if rho_t is None else round(rho_t, 3), "n": n_t, "ok": None})
        rho_v, n_v = rho_de(viejo["items"], viejo["partidas_base"], lambda x: x["tasa_venta"] < 0.3)
        res.append({"puerta": "referencia: base de noviembre, mismos ítems que se conservan",
                    "valor": None if rho_v is None else round(rho_v, 3), "n": n_v, "ok": None})
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--desde", default="2026-11-26", help="inicio del parche (AAAA-MM-DD, zona local)")
    ap.add_argument("--badge", default="51-76", help="franja de rango medio, p. ej. 51-76")
    ap.add_argument("--salida", default=str(DATA / "conocimiento.franja.json"))
    ap.add_argument("--base", default=str(DATA / "conocimiento.base-2026-11-06.json"),
                    help="conocimiento de partida (defecto: el de noviembre, inmutable)")
    ap.add_argument("--aplicar", action="store_true", help="si pasan las puertas, vuelve activo el candidato")
    args = ap.parse_args(argv)

    lo, hi = (int(x) for x in args.badge.split("-"))
    desde = int(dt.datetime.strptime(args.desde, "%Y-%m-%d").timestamp())
    filtro = {"hero_ids": C.HERO, "min_average_badge": lo, "max_average_badge": hi,
              "min_unix_timestamp": desde}

    # La base es siempre la de noviembre (inmutable): regenerar dos veces no encadena
    # franjas ni reescala dos veces las filas conservadas.
    base_ruta = Path(args.base)
    viejo = json.loads(base_ruta.read_text(encoding="utf-8"))
    if "franja" in viejo:
        raise SystemExit(f"{base_ruta} ya es un conocimiento por franja; usa la base de noviembre")
    cat = json.loads((DATA / "catalogo.json").read_text(encoding="utf-8"))
    istats = pedir("/v1/analytics/item-stats", **filtro)
    hs_lista = pedir("/v1/analytics/hero-stats", **{k: v for k, v in filtro.items() if k != "hero_ids"})
    hs = next((r for r in hs_lista if r.get("hero_id") == C.HERO), None)
    if not hs:
        raise SystemExit("hero-stats no trae a Abrams")

    meta = {"badge": args.badge, "desde": args.desde, "partidas": hs["matches"],
            "winrate": round(hs["wins"] / hs["matches"], 5),
            "fuente": "api.deadlock-api.com /v1/analytics/item-stats y hero-stats",
            "alcance": "solo items, regresion, partidas_base y winrate_base; counters, pares y flujo "
                       "vienen de la base de noviembre (todos los rangos)",
            "base_anterior": {"generado": viejo.get("generado"), "partidas": viejo.get("partidas_base")}}
    nuevo = candidato(viejo, istats, hs, cat, meta)
    juez = json.loads(JUEZ.read_text(encoding="utf-8")) if JUEZ.exists() else None
    res = puertas(nuevo, viejo, juez)

    Path(args.salida).write_text(json.dumps(nuevo, ensure_ascii=False), encoding="utf-8")
    print(f"candidato: {args.salida}")
    print(f"franja {args.badge} desde {args.desde}: {hs['matches']:,} partidas de Abrams, "
          f"winrate {100 * hs['wins'] / hs['matches']:.2f} %, {len(nuevo['items'])} ítems "
          f"(antes {len(viejo['items'])})".replace(",", " "))
    for r in res:
        marca = "✓" if r["ok"] else "✗" if r["ok"] is False else "·"
        extra = f" (n={r['n']})" if "n" in r else ""
        print(f"  {marca} {r['puerta']}: {r['valor']}{extra}")
    pasan = all(r["ok"] is not False for r in res)
    if args.aplicar:
        if not pasan:
            print("NO se aplica: alguna puerta falló.")
            return 1
        (DATA / "conocimiento.json").write_text(json.dumps(nuevo, ensure_ascii=False), encoding="utf-8")
        print("aplicado a data/conocimiento.json (deshacer: cp data/conocimiento.base-2026-11-06.json data/conocimiento.json)")
    return 0 if pasan else 1


if __name__ == "__main__":
    sys.exit(main())
