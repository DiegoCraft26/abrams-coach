"""El bloque que congela el estabilizador no puede ser de otro inventario.

Auditoría 2026-12-09, #6 (151347617): el stream saltó de t=399 a t=1543 (+22 676 almas) y
el panel repitió un ciclo el camino viejo, con un ítem que ya estaba comprado.
"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))

import run as R  # noqa: E402
from coach.motor_api import Motor  # noqa: E402
from test_politica import _estado_151347617  # noqa: E402


def _estado(t, almas, oro, items=None):
    crudo = _estado_151347617()
    crudo["t"] = t
    crudo["yo"].update(almas=almas, oro=oro)
    if items is not None:
        crudo["yo"]["items"] = items
    return crudo


def _ids(salida):
    return [str(p["id"]) for p in salida["camino"]]


def test_tras_un_salto_no_pide_items_ya_comprados():
    analizar = R.crear_analizador(Motor())
    antes = analizar(_estado(399.0, 3823, 300, items=[]))
    crudo = _estado_151347617()
    tengo = {str(i) for i in crudo["yo"]["items"]}
    assert tengo & set(_ids(antes)), "el caso no reproduce: el camino viejo no toca lo comprado"

    salida = analizar(crudo)
    assert salida["lectura_dudosa"] is True               # sigue avisando
    assert any("salto imposible" in n for n in salida["notas"])
    assert not [p for p in salida["camino"]
                if str(p["id"]) in tengo and p["estado"] != "tienes"]
    assert len(salida["inventario"]) == len(tengo)


def test_partida_nueva_no_arrastra_el_bloque_de_la_anterior():
    analizar = R.crear_analizador(Motor())
    analizar(_estado_151347617())
    salida = analizar(_estado(10.0, 0, 0, items=[]))
    assert salida["lectura_dudosa"] is True
    assert salida["inventario"] == []


def test_con_el_mismo_inventario_la_decision_se_sigue_congelando():
    analizar = R.crear_analizador(Motor())
    buena = analizar(_estado(399.0, 3823, 300, items=[]))
    salida = analizar(_estado(400.0, 60000, 50000, items=[]))
    assert salida["lectura_dudosa"] is True
    assert _ids(salida) == _ids(buena)
    assert salida["decision"] == buena["decision"]
