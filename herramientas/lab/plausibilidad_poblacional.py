#!/usr/bin/env python3
"""¿Qué tan plausible es lo que recomienda el motor para la población de la franja?

Métrica **no circular**: `evaluar_motor.py` mide residual y ΔW (que el propio motor usa
para decidir) y el acierto contra el historial de un solo jugador. Esta mira lo que *no*
usa: qué fracción de los Abrams de la franja lleva al final de la partida el ítem
recomendado (`informes/lab/revision-items-2026-12-05/poblacion-abrams-tiers5-7.json`,
sacada del data lake). «Raro» = lo lleva menos del 5 %.

Es plausibilidad, no calidad: un ítem raro puede ser un buen counter. Sirve para ver
*qué cambia* entre dos versiones del motor y para cazar recomendaciones sin respaldo.

    python3 herramientas/lab/plausibilidad_poblacional.py
    python3 herramientas/lab/plausibilidad_poblacional.py --cache data/replay_cache.json \
        --partidas 200 --config '{"refuerzo_pick_min": 0}'
"""
import argparse
import collections
import importlib.util
import json
import os
import statistics
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, RAIZ)

from coach.motor_api import Motor  # noqa: E402

POBLACION = os.path.join(RAIZ, "informes", "lab", "revision-items-2026-12-05",
                         "poblacion-abrams-tiers5-7.json")
RARO = 0.05


def _cargar_evaluador():
    spec = importlib.util.spec_from_file_location(
        "evaluar_motor", os.path.join(RAIZ, "herramientas", "evaluar_motor.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fase(t):
    return "10-25 min" if t < 1500 else "tardío (≥25 min)"


def _linea(etiqueta, picks):
    raros = sum(1 for p in picks if p < RARO)
    return (f"  {etiqueta:18s} n={len(picks):5d}  pick poblacional medio="
            f"{100 * statistics.fmean(picks):5.1f}%  raros={100 * raros / len(picks):5.1f}%")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(RAIZ, "data", "replay_muestra.json"))
    ap.add_argument("--partidas", type=int, default=0, help="0 = todas las del archivo")
    ap.add_argument("--desde-min", type=int, default=10)
    ap.add_argument("--config", default=None, help="overrides JSON del motor")
    a = ap.parse_args()

    with open(POBLACION, encoding="utf-8") as f:
        pob = json.load(f)
    n2 = float(pob["partidas_v2"])
    pick = {i: d["n2"] / n2 for i, d in pob["items"].items()}   # fuera de tabla = <3 %

    ev = _cargar_evaluador()
    motor = Motor(cfg=json.loads(a.config) if a.config else None)
    with open(os.path.join(RAIZ, "data", "heroes.json"), encoding="utf-8") as f:
        heroes = {k: v["nombre"].lower().replace(" ", "_") for k, v in json.load(f).items()}
    partidas = ev.cargar_cache(a.partidas, a.cache)

    por_fase, por_modo, top = collections.defaultdict(list), collections.defaultdict(list), \
        collections.Counter()
    for p in partidas:
        for c in p["yo"]["items"]:
            if c["t"] < a.desde_min * 60 or c["id"] not in motor.conoc["items"]:
                continue
            estado = ev.estado_en(p, c["t"], heroes)
            if not estado["yo"]["almas"] or not estado["enemigos"]:
                continue
            d = motor.analizar_dict(estado)["decision"]
            if not d.get("item"):
                continue
            iid = str(d["item"]["id"])
            por_fase[_fase(c["t"])].append(pick.get(iid, 0.0))
            if c["t"] >= 1500:
                por_modo[d.get("modo")].append(pick.get(iid, 0.0))
            top[d["item"]["nombre"]] += 1

    print(f"== {len(partidas)} partidas de {a.cache} · franja {pob['poblacion']} ==")
    for fase in sorted(por_fase):
        print(_linea(fase, por_fase[fase]))
    todos = [x for v in por_fase.values() for x in v]
    if todos:
        print(_linea("TOTAL", todos))
    print("tramo tardío por modo de decisión:")
    for modo, v in sorted(por_modo.items(), key=lambda kv: -len(kv[1])):
        print(_linea(str(modo), v))
    print("ítems más recomendados:", top.most_common(6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
