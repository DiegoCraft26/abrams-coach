#!/usr/bin/env python3
"""A/B pareado de dos configuraciones sobre los MISMOS ticks del banco, con IC por partida.

`banco_multi.py` da el acuerdo de una configuración; dos corridas por separado no dicen si la
diferencia entre ellas es ruido. Aquí los dos motores ven los mismos estados y se remuestrean
partidas (`match_id`: sus ticks, y los de todos sus jugadores, no son independientes).

    python3 herramientas/banco/comparar.py --banco DIR --mitad 1 --max-por-heroe 200 \
        --b herramientas/banco/pesos_candidato_2026-12-21.json [--a otra.json]

`--a` / `--b` son JSON de claves de `CFG_DEFECTO` (sin `--a`, los valores por defecto).
Todas las diferencias son B − A en puntos porcentuales.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from collections import defaultdict

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
import banco_multi as B  # noqa: E402

MEDIDAS = ("acuerdo_gana", "acuerdo_pierde", "gana_menos_pierde")


def _tasas(partidas):
    s = defaultdict(int)
    for c in partidas:
        for k, v in c.items():
            s[k] += v
    g = s["kg"] / s["ng"] if s["ng"] else 0.0
    p = s["kp"] / s["np"] if s["np"] else 0.0
    return (g, p, g - p)


def diferencias(a, b, reps=2000, semilla=11):
    """a, b = {match_id: {"kg","ng","kp","np"}} → {medida: (B−A en pp, [ic95 bajo, alto])}."""
    claves = sorted(set(a) | set(b))
    rng = random.Random(semilla)

    def resta(ks):
        ta, tb = _tasas([a.get(k, {}) for k in ks]), _tasas([b.get(k, {}) for k in ks])
        return [100 * (y - x) for x, y in zip(ta, tb)]

    punto = resta(claves)
    muestras = [resta([claves[rng.randrange(len(claves))] for _ in claves]) for _ in range(reps)]
    salida = {}
    for i, nombre in enumerate(MEDIDAS):
        col = sorted(m[i] for m in muestras)
        salida[nombre] = (round(punto[i], 2), [round(col[int(0.025 * reps)], 2),
                                               round(col[min(reps - 1, int(0.975 * reps))], 2)])
    return salida


def por_partida(acumuladores):
    out = defaultdict(lambda: {"kg": 0, "ng": 0, "kp": 0, "np": 0})
    for ac in acumuladores:
        for (match_id, _cuenta), (k, n, gano) in ac.por_partida.items():
            c = out[match_id]
            c["kg" if gano else "kp"] += k
            c["ng" if gano else "np"] += n
    return dict(out)


def correr(env, banco, mitad, maximo, semilla):
    acs = []
    for h in B.heroes_en(banco):
        regs = [r for r in B.leer_heroe(banco, h) if mitad < 0 or int(r["match_id"]) % 2 == mitad]
        acs.append(B.correr_heroe(env, h, B.muestrear_ticks(regs, maximo, semilla + h), semilla))
    return acs


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--banco", required=True)
    p.add_argument("--a", default=None)
    p.add_argument("--b", required=True)
    p.add_argument("--mitad", type=int, default=1)
    p.add_argument("--max-por-heroe", type=int, default=200)
    p.add_argument("--semilla", type=int, default=7)
    a = p.parse_args(argv)
    env = B.Entorno(B.preparar_raiz(None))
    from coach import motor
    tablas, heroes = [], []
    for ruta in (a.a, a.b):
        cfg = {}
        if ruta:
            with open(ruta, encoding="utf-8") as f:
                cfg = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
        env.cfg = {**motor.CFG_DEFECTO, **cfg}
        acs = correr(env, a.banco, a.mitad, a.max_por_heroe, a.semilla)
        tablas.append(por_partida(acs))
        heroes.append({ac.hero_id: ac.acuerdo["gano"] for ac in acs})
    res = diferencias(*tablas)
    print(f"mitad {a.mitad} · partidas {len(set(tablas[0]) | set(tablas[1]))} · B − A (pp)")
    for nombre, (d, ic) in res.items():
        print(f"  {nombre:18s} {d:+6.2f}  IC95 [{ic[0]:+.2f}, {ic[1]:+.2f}]")
    cambio = sorted(100 * (heroes[1][h][0] / heroes[1][h][1] - heroes[0][h][0] / heroes[0][h][1])
                    for h in heroes[0] if heroes[0][h][1] and heroes[1].get(h, [0, 0])[1])
    if cambio:
        print(f"  acuerdo (ganadas) por héroe: suben {sum(x > 0 for x in cambio)}, "
              f"bajan {sum(x < 0 for x in cambio)} de {len(cambio)}; "
              f"peor {cambio[0]:+.1f}, mediana {cambio[len(cambio) // 2]:+.1f}, mejor {cambio[-1]:+.1f}")


if __name__ == "__main__":
    B._fijar_semilla_de_hash()
    main()
