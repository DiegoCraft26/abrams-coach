"""Con el camino agotado, el refuerzo no propone ítems que casi nadie lleva.

Historia real (2026-12-05): sobre 2 000 estados de ≥10 min, el modo `refuerzo` (camino
completo, la pieza sale del ranking) era el 39 % del tramo tardío y el 67 % de lo que
proponía lo lleva menos del 5 % de los Abrams. Scourge salía 163 veces de 339: tiene el
`lift_residual` más alto de la tabla (+6.1 pp) justo porque solo lo compran partidas que
ya van ganando largo. `refuerzo_pick_min` lo corta con la popularidad que ya trae el
conocimiento.
"""
import importlib.util
import json
import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach.motor_api import Motor  # noqa: E402

MUESTRA = os.path.join(RAIZ, "data", "replay_muestra.json")


def _evaluador():
    spec = importlib.util.spec_from_file_location(
        "evaluar_motor", os.path.join(RAIZ, "herramientas", "evaluar_motor.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _refuerzos(cfg=None, retenido=False):
    """[(nombre, fracción de partidas que llevan el ítem)] de los estados en `refuerzo`.

    `retenido`: descuenta lo que se vende o se funde en otra pieza (`tasa_venta`)."""
    ev = _evaluador()
    # El modo `refuerzo` es del camino heredado: en la política v2 no hay «camino agotado»
    # (siempre se elige la mejor compra) y su equivalente es el filtro `pick_min` de
    # `puntuar`, que fija `tests/test_politica.py`.
    motor = Motor(cfg={"politica": "camino", **(cfg or {})})
    base = float(motor.conoc["partidas_base"])
    with open(os.path.join(RAIZ, "data", "heroes.json"), encoding="utf-8") as f:
        heroes = {k: v["nombre"].lower().replace(" ", "_") for k, v in json.load(f).items()}
    with open(MUESTRA, encoding="utf-8") as f:
        partidas = json.load(f)
    salida = []
    for p in partidas:
        for c in p["yo"]["items"]:
            if c["t"] < 1500 or c["id"] not in motor.conoc["items"]:
                continue
            estado = ev.estado_en(p, c["t"], heroes)
            if not estado["yo"]["almas"] or not estado["enemigos"]:
                continue
            d = motor.analizar_dict(estado)["decision"]
            if d.get("modo") == "refuerzo":
                info = motor.conoc["items"][str(d["item"]["id"])]
                n = info["n"] * ((1 - (info.get("tasa_venta") or 0)) if retenido else 1)
                salida.append((d["item"]["nombre"], n / base))
    return salida


@pytest.mark.skipif(not os.path.exists(MUESTRA), reason="falta data/replay_muestra.json")
def test_el_refuerzo_no_propone_lo_que_menos_del_5_por_ciento_lleva():
    con = _refuerzos()
    assert len(con) >= 20, f"la muestra debe producir refuerzos para que la prueba valga ({len(con)})"
    raros = [x for x in con if x[1] < 0.05]
    assert not raros, f"refuerzo con ítems raros: {sorted({n for n, _ in raros})}"


@pytest.mark.skipif(not os.path.exists(MUESTRA), reason="falta data/replay_muestra.json")
def test_sin_el_filtro_el_refuerzo_si_proponia_raros():
    """Control: sin el umbral aparecen los ítems raros, así que la prueba de arriba discrimina."""
    sin = _refuerzos({"refuerzo_pick_min": 0.0})
    raros = [x for x in sin if x[1] < 0.05]
    assert raros, "sin el filtro la muestra debería producir al menos un refuerzo raro"


@pytest.mark.skipif(not os.path.exists(MUESTRA), reason="falta data/replay_muestra.json")
def test_el_umbral_cuenta_lo_que_se_conserva_no_lo_que_se_compra():
    """Superior Cooldown: 5.1 % lo compra pero 41 % lo vende o lo funde (3.0 % lo conserva)."""
    con = _refuerzos(retenido=True)
    assert len(con) >= 20
    raros = [x for x in con if x[1] < 0.05]
    assert not raros, f"refuerzo con ítems que casi nadie conserva: {sorted({n for n, _ in raros})}"
