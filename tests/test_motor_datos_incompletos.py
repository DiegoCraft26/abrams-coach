"""Regresión: el motor con datos incompletos (sin residual, sin counters, sin reloj…)."""
import copy
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from coach import motor  # noqa: E402
from coach.estado import Estado  # noqa: E402
from coach.motor_api import Motor  # noqa: E402

MOTOR = Motor()


def _estado(items=(), heroe="Abrams", t=1500):
    return Estado.desde_dict({
        "t": t, "yo": {"heroe": heroe, "almas": 9000, "items": list(items)},
        "aliados": [{"almas": 9000}], "enemigos": [{"heroe": "haze", "almas": 9000}]})


def _de(slot, n):
    return [i for i, d in MOTOR.conoc["items"].items() if d["slot"] == slot][:n]


@pytest.mark.parametrize("politica", ["v2", "camino"])
def test_sin_reloj_decide_como_al_inicio(politica):
    cfg = {**MOTOR.cfg, "politica": politica}
    e = _estado()
    e.t = None
    memoria = {}
    r = motor.recomendar(e, MOTOR.conoc, MOTOR.cat, cfg, memoria=memoria)
    r0 = motor.recomendar(_estado(t=0), MOTOR.conoc, MOTOR.cat, cfg)
    assert r["decision"] == r0["decision"]
    assert memoria["t"] == 0.0
    assert e.t is None                                     # no se toca el estado ajeno
    motor.recomendar(e, MOTOR.conoc, MOTOR.cat, cfg, memoria=memoria)


@pytest.mark.parametrize("borrar", [True, False])
def test_inventario_sin_residual(borrar):
    conoc = copy.deepcopy(MOTOR.conoc)
    iid = _de("weapon", 1)[0]
    if borrar:
        del conoc["items"][iid]["lift_residual"]
    else:
        conoc["items"][iid]["lift_residual"] = None
    r = motor.recomendar(_estado([iid]), conoc, MOTOR.cat, MOTOR.cfg)
    assert r["inventario"][0]["valor"] is None


@pytest.mark.parametrize("extra", [{}, {"counters": None}])
def test_bonus_counter_sin_counters(extra):
    conoc = {"items": MOTOR.conoc["items"], **extra}
    assert motor._bonus_counter(_de("weapon", 1)[0], ["13"], conoc, MOTOR.cfg) == 0.0


def test_peor_vendible_con_residual_none():
    conoc = copy.deepcopy(MOTOR.conoc)
    ids = _de("weapon", 4)
    for i in ids:
        conoc["items"][i].update(tasa_venta=1.0, min_venta=None)
    conoc["items"][ids[2]]["lift_residual"] = None
    peor, _ = motor._peor_vendible(_estado(ids), conoc, MOTOR.cat, MOTOR.cfg, "weapon")
    assert peor == ids[2]


def test_componentes_se_recupera_tras_un_fallo(monkeypatch, tmp_path):
    monkeypatch.setattr(motor, "_cache_componentes", None)
    with monkeypatch.context() as m:
        m.setattr(motor, "_RAIZ", str(tmp_path))
        assert motor.mapa_componentes() == {}
    assert motor.mapa_componentes()


def test_item_sin_muestra_ocupa_su_hueco():
    iid, ficha = next((i, c) for i, c in MOTOR.cat.items()
                      if c.get("comprable") and c.get("slot") and c.get("costo")
                      and i not in MOTOR.conoc["items"])
    r = motor.recomendar(_estado([iid]), MOTOR.conoc, MOTOR.cat, MOTOR.cfg)
    assert r["slots"][ficha["slot"]]["usados"] == 1
    assert r["categorias"][ficha["slot"]]["gastado"] == ficha["costo"]


def test_evidencia_de_abrams_no_sale_con_un_heroe_desconocido():
    def modelo(heroe):
        return motor.recomendar(_estado(heroe=heroe), MOTOR.conoc, MOTOR.cat,
                                MOTOR.cfg)["valor_modelo"]
    assert modelo("Abrams") is not None
    assert modelo("Heroe Nuevo") is None
