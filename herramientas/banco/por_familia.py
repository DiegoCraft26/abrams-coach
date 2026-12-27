#!/usr/bin/env python3
"""`eta` y pesos global, por familia de héroe o por héroe (Issue #9).

Cada héroe corre con su propio conocimiento, así que basta correr el banco una vez por
configuración de la rejilla y armar después cualquier reparto «grupo → configuración».
La elección se hace SOLO en la mitad 0; la mitad 1 evalúa las elecciones ya hechas.

    python3 herramientas/banco/por_familia.py --banco DIR --salida /tmp/fam

Familia: hueco (weapon/vitality/spirit) en el que el héroe gasta más, según la popularidad
de compra de su conocimiento. Regla de elección, por grupo: entre las configuraciones con
atasco ≤ base × 1.02, parpadeo ≤ base + 3 pp y brecha ≥ base, la de mayor acuerdo en
ganadas (`acuerdo`) o mayor brecha ganadas − perdidas (`brecha`); si ninguna, la base.
`cruzada` elige en media mitad 0 y mide en la otra media: avisa del sobreajuste.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
from collections import defaultdict

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))
import banco_multi as B  # noqa: E402
import comparar as C  # noqa: E402

REJILLA = {
    "base": {},
    **{f"eta{int(e * 1000)}": {"eta": e} for e in (0.008, 0.011, 0.022, 0.03)},
    "comp": {"completa": 0.9}, "pop": {"pop_lin": 1.9}, "cad": {"cadena": 3.0},
    "ctr": {"counter": 1.0}, "ctr0": {"counter": 0.2}, "wpa": {"wpa": 0.8},
    "wpa0": {"wpa": 0.2}, "nwt": {"nw_tarde": 0.6}, "slot": {"slot": 1.6},
    "abs": {"absorbe": 2.2},
}
CANDIDATO_R1 = os.path.join(AQUI, "pesos_candidato_2026-12-21.json")
NIVELES = ("global", "familia", "heroe")
REGLAS = ("acuerdo", "brecha")


def familia(conoc):
    pick = (conoc.get("_idx") or {}).get("pick") or {}
    gasto = defaultdict(float)
    for i, d in conoc["items"].items():
        if d.get("slot"):
            gasto[d["slot"]] += pick.get(i, 0.0) * (d.get("costo") or 0)
    return max(sorted(gasto), key=gasto.get) if any(gasto.values()) else "sin_datos"


def metricas(tabla, heroes, parte=None):
    """Totales de `heroes`; `parte` 0/1 parte en dos las partidas de una misma mitad
    (solo afecta al acuerdo: atasco y parpadeo no se guardan por partida)."""
    t = defaultdict(int)
    for h in heroes:
        r = tabla[h]
        for k in ("atasco", "estab", "rareza"):
            t[k + "0"] += r[k][0]
            t[k + "1"] += r[k][1]
        for match_id, k, n, gano in r["pp"]:
            if parte is None or (match_id // 2) % 2 == parte:
                t["kg" if gano else "kp"] += k
                t["ng" if gano else "np"] += n

    def pc(a, b):
        return 100.0 * t[a] / t[b] if t[b] else 0.0

    g, p = pc("kg", "ng"), pc("kp", "np")
    return {"atasco": pc("atasco0", "atasco1"), "flip": pc("estab0", "estab1"),
            "rareza": pc("rareza0", "rareza1"), "g": g, "p": p, "brecha": g - p}


def elegir(tablas, heroes, regla, parte=None):
    """Nombre de la configuración elegida para este grupo (ver la regla arriba)."""
    base = metricas(tablas["base"], heroes, parte)
    clave = "g" if regla == "acuerdo" else "brecha"
    mejor, valor = "base", base[clave]
    for nombre, tabla in tablas.items():
        m = metricas(tabla, heroes, parte)
        if (m["atasco"] <= base["atasco"] * 1.02 and m["flip"] <= base["flip"] + 3
                and m["brecha"] >= base["brecha"] and m[clave] > valor):
            mejor, valor = nombre, m[clave]
    return mejor


def grupos(nivel, familias):
    g = defaultdict(list)
    for h, f in familias.items():
        g[{"global": "todos", "familia": f, "heroe": h}[nivel]].append(h)
    return dict(g)


def seleccion(tablas, familias, nivel, regla, parte=None):
    return {h: cfg for hs in grupos(nivel, familias).values()
            for cfg in [elegir(tablas, hs, regla, parte)] for h in hs}


def mezclar(tablas, sel):
    return {h: tablas[cfg][h] for h, cfg in sel.items()}


# ------------------------------------------------------------------ corrida del motor
def _correr(args):
    nombre, pesos, banco, mitad, maximo, semilla = args
    env = B.Entorno(B.preparar_raiz(None))  # el proceso hijo no hereda sys.path
    from coach import motor
    env.cfg = {**motor.CFG_DEFECTO, "pesos_v2": pesos}
    tabla = {}
    for h in B.heroes_en(banco):
        regs = [r for r in B.leer_heroe(banco, h) if int(r["match_id"]) % 2 == mitad]
        a = B.correr_heroe(env, h, B.muestrear_ticks(regs, maximo, semilla + h), semilla)
        tabla[str(h)] = {
            "atasco": a.atasco, "estab": a.estab, "rareza": a.rareza,
            "viol": sum(a.viol.values()), "exc": a.excepciones, "ms": sum(a.ms), "n": a.n,
            "recs": dict(a.recs),
            "pp": [[k[0], v[0], v[1], v[2]] for k, v in a.por_partida.items()]}
    return nombre, tabla


def _por_partida(tabla):
    d = defaultdict(lambda: {"kg": 0, "ng": 0, "kp": 0, "np": 0})
    for r in tabla.values():
        for match_id, k, n, gano in r["pp"]:
            d[match_id]["kg" if gano else "kp"] += k
            d[match_id]["ng" if gano else "np"] += n
    return dict(d)


def _linea(nombre, tabla):
    m = metricas(tabla, list(tabla))
    recs = defaultdict(int)
    for r in tabla.values():
        for i, c in r["recs"].items():
            recs[i] += c
    n = sum(r["n"] for r in tabla.values())
    return (f"{nombre:18s} " + " ".join(f"{k} {v:.2f}" for k, v in m.items())
            + f" · ids {len(recs)} H {B.entropia(recs):.3f}"
            + f" ids/héroe {sum(len(r['recs']) for r in tabla.values()) / len(tabla):.2f}"
            + f" · viol {sum(r['viol'] for r in tabla.values())}"
            + f" exc {sum(r['exc'] for r in tabla.values())} n {n}"
            + f" ms {sum(r['ms'] for r in tabla.values()) / max(1, n):.1f}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--banco", required=True)
    p.add_argument("--salida", required=True, help="carpeta para las tablas y la selección")
    p.add_argument("--max-por-heroe", type=int, default=200)
    p.add_argument("--semilla", type=int, default=7)
    p.add_argument("--procesos", type=int, default=8)
    a = p.parse_args(argv)
    os.makedirs(a.salida, exist_ok=True)
    with open(CANDIDATO_R1, encoding="utf-8") as f:
        rejilla = {**REJILLA, "cand": json.load(f)["pesos_v2"]}

    def correr(mitad):
        args = [(n, w, a.banco, mitad, a.max_por_heroe, a.semilla) for n, w in rejilla.items()]
        with mp.Pool(a.procesos) as pool:
            res = dict(pool.map(_correr, args, chunksize=1))
        return {n: res[n] for n in rejilla}

    t0 = correr(0)
    env = B.Entorno(B.preparar_raiz(None))
    familias = {h: familia(env.cargar_conocimiento(int(h))[0]) for h in t0["base"]}
    print("familias:", {f: len(hs) for f, hs in grupos("familia", familias).items()})
    print("\n== mitad 0 (ajuste): rejilla global")
    for n, t in t0.items():
        print(_linea(n, t))
    for f, hs in grupos("familia", familias).items():
        print(f"\n== mitad 0, familia {f} ({len(hs)} héroes)")
        for n, t in t0.items():
            print(_linea(n, {h: t[h] for h in hs}))
    print("\n== cruzada dentro de la mitad 0 (elige en una media, mide en la otra), Δ vs base")
    elegidas = {}
    for nivel in NIVELES:
        for regla in REGLAS:
            partes = []
            for parte in (0, 1):
                m = mezclar(t0, seleccion(t0, familias, nivel, regla, parte))
                x = metricas(m, list(m), 1 - parte)
                y = metricas(t0["base"], list(m), 1 - parte)
                partes.append(" ".join(f"Δ{k} {x[k] - y[k]:+.2f}" for k in ("g", "p", "brecha")))
            print(f"{nivel:8s} {regla:8s} " + " || ".join(partes))
            elegidas[f"{nivel}_{regla}"] = seleccion(t0, familias, nivel, regla)
    with open(os.path.join(a.salida, "seleccion.json"), "w", encoding="utf-8") as f:
        json.dump({"familias": familias, "elegidas": elegidas}, f, indent=1)

    t1 = correr(1)
    print("\n== mitad 1 (validación)")
    print(_linea("base", t1["base"]))
    finales = {"eta11 (global)": t1["eta11"]}
    finales.update({n: mezclar(t1, s) for n, s in elegidas.items() if not n.startswith("global")})
    for nombre, tabla in finales.items():
        print(_linea(nombre, tabla))
        for k, (d, ic) in C.diferencias(_por_partida(t1["base"]), _por_partida(tabla)).items():
            print(f"    {k:18s} {d:+.2f}  IC95 [{ic[0]:+.2f}, {ic[1]:+.2f}]")
    for mitad, t in ((0, t0), (1, t1)):
        with open(os.path.join(a.salida, f"tablas_m{mitad}.json"), "w", encoding="utf-8") as f:
            json.dump(t, f)


if __name__ == "__main__":
    B._fijar_semilla_de_hash()
    main()
