"""Contrato motor → panel de la evidencia por ítem (Issue #27).

Con el frente cerrado, Abrams recibe la misma recomendación que antes pero sin evidencia ni
desempate, y la tarjeta no pinta la línea. El caso abierto prueba que apagarlo es reversible
y que el interruptor no toca la decisión.
"""
import pytest

from coach import telemetria, valor
from coach.motor_api import Motor


def _recomendar():
    return Motor().analizar_dict({
        "t": 1200, "yo": {"heroe": "Abrams", "almas": 6500, "items": []},
        "aliados": [{"almas": 6500}], "enemigos": [{"heroe": "haze", "almas": 6500}],
        "confianza": 1.0})


@pytest.fixture(autouse=True)
def _sin_telemetria(monkeypatch):
    monkeypatch.setattr(telemetria, "anotar", lambda *a, **k: None)


@pytest.fixture
def artefacto_con_evidencia(monkeypatch):
    """El artefacto real, con una entrada servible para cualquier ítem recomendado."""
    top_id = str(_recomendar()["recomendaciones"][0]["id"])
    doc = {"corpus": {}, "items": {top_id: {
        "efecto_pp": 3.9, "ic90": [2.6, 5.2], "n": 4000, "n_partidas": 4000,
        "etiqueta": "medido", "lcb90": 2.6, "oos_signo": True}}}
    monkeypatch.setattr(valor, "cargar", lambda forzar=False: doc)


def test_cerrado_el_motor_de_abrams_no_adjunta_evidencia(artefacto_con_evidencia):
    r = _recomendar()
    assert r["recomendaciones"]
    assert r["evidencia"] is None and r["desempate"] is None
    assert all("evidencia" not in x for x in r["recomendaciones"])
    assert r["valor_modelo"]["modo"] == "CIEGO"


def test_abrir_el_frente_adjunta_sin_cambiar_la_decision(artefacto_con_evidencia,
                                                         monkeypatch):
    cerrado = _recomendar()
    monkeypatch.setattr(valor, "FRENTE_ITEMS_ABIERTO", True)
    abierto = _recomendar()
    assert abierto["evidencia"]["efecto_pp"] == 3.9
    assert abierto["recomendaciones"][0]["evidencia"] == abierto["evidencia"]
    assert abierto["decision"] == cerrado["decision"]
    assert [x["id"] for x in abierto["recomendaciones"]] == \
        [x["id"] for x in cerrado["recomendaciones"]]


def test_el_panel_no_pinta_la_linea_con_la_salida_del_motor(artefacto_con_evidencia):
    from test_panel_evidencia import _construir

    card = _construir()
    card.actualizar({**_recomendar(), "listo": True})
    assert not card.lbl_evidencia.get_visible()
