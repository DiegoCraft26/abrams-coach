"""Multi-héroe en el bucle vivo (Issue #13).

El motor v2 ya carga `data/conocimiento/<id>.json` del héroe del estado, pero el bucle
vivo seguía la ruta vieja «motor solo Abrams»: con cualquier otro héroe ponía el aviso,
borraba las recomendaciones del motor y pisaba el plan con el camino observado. Esto fija:

  a) un héroe con conocimiento propio conserva recomendaciones y plan del motor, sin aviso;
  b) un héroe que no se reconoce, o sin datos propios, cae al respaldo de antes;
  c) Abrams no cambia;
  d) `mi_camino --motor` re-juega cada fila con el héroe que guardó el log.
"""
import copy
import importlib.util
import os
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import camino_heroe as C            # noqa: E402
from coach import conocimiento_heroe as CH     # noqa: E402
from coach.motor_api import Motor              # noqa: E402


def _estado(heroe):
    return {"t": 900, "yo": {"heroe": heroe, "almas": 9000, "items": []},
            "aliados": [], "enemigos": []}


@pytest.fixture(scope="module")
def motor():
    return Motor()


# --- a) héroe con conocimiento propio ------------------------------------------------

@pytest.mark.parametrize("heroe,hid", [("Haze", 13), ("Infernus", 1)])
def test_heroe_con_conocimiento_conserva_la_salida_del_motor(motor, heroe, hid):
    assert CH.tiene_propio(heroe)
    salida = motor.analizar_dict(_estado(heroe))
    assert salida["heroe"] == heroe
    assert motor.conocimiento_para(heroe)["hero_id"] == hid
    assert salida.get("recomendaciones"), "el motor tiene que recomendar algo"
    antes = copy.deepcopy(salida)
    assert C.ajustar_por_heroe(salida, heroe) == "motor"
    assert "aviso_heroe" not in salida
    assert salida == antes


def test_heroe_con_conocimiento_no_usa_el_camino_observado(monkeypatch):
    llamado = []
    monkeypatch.setattr(C, "aplicar_a_salida", lambda *a: llamado.append(a) or True)
    salida = {"t": 900, "plan": [{"id": "1", "nombre": "Del motor"}],
              "recomendaciones": [{"id": "x"}]}
    assert C.ajustar_por_heroe(salida, "haze") == "motor"
    assert not llamado
    assert salida["plan"] == [{"id": "1", "nombre": "Del motor"}]
    assert salida["recomendaciones"] == [{"id": "x"}]


def test_el_nombre_interno_del_juego_tambien_cuenta():
    # El console.log anuncia `hero_<token>`; Haze es `hero_haze` en heroes_clases.json.
    hid = CH.hero_id("hero_haze")
    if hid is None:
        pytest.skip("heroes_clases.json no trae hero_haze")
    assert CH.tiene_propio("hero_haze")


# --- b) respaldo: héroe desconocido o sin datos propios -------------------------------

def test_heroe_desconocido_cae_al_respaldo():
    salida = {"t": 900, "plan": [{"id": "1"}], "recomendaciones": [{"id": "x"}]}
    assert not CH.tiene_propio("NoExiste")
    assert C.ajustar_por_heroe(salida, "NoExiste") == "respaldo"
    assert salida["aviso_heroe"] == "motor solo Abrams · juegas NoExiste"


def test_heroe_sin_datos_propios_usa_su_camino_observado(monkeypatch):
    # Wrecker (48) está en heroes.json pero no tiene data/conocimiento/48.json. El salto
    # mira el archivo, no `tiene_propio`: si no, la prueba se saltaría justo cuando
    # `tiene_propio` se equivocara (revisión del PR #14).
    if os.path.isfile(os.path.join(RAIZ, "data", "conocimiento", "48.json")):
        pytest.skip("Wrecker ya tiene conocimiento propio")
    assert CH.hero_id("Wrecker") == 48
    assert not CH.tiene_propio("Wrecker")
    camino = {"tramos": {"10-20": [{"id": "222", "nombre": "Medio", "costo": 3000,
                                    "n": 400}]}}
    original = C.plan_para
    monkeypatch.setattr(C, "plan_para", lambda hid, t: original(hid, t, camino=camino))
    monkeypatch.setattr("coach.historico.nombre_a_id", lambda: {"wrecker": 48})
    salida = {"t": 900, "plan": [{"id": "1", "nombre": "De Abrams"}],
              "recomendaciones": [{"id": "x"}], "estado": {"estado": "EQUILIBRIO"}}
    assert C.ajustar_por_heroe(salida, "Wrecker") == "respaldo"
    assert salida["aviso_heroe"] == "motor solo Abrams · juegas Wrecker"
    assert [p["nombre"] for p in salida["plan"]] == ["Medio"]
    assert salida["recomendaciones"] == []


def test_el_global_no_cuenta_como_conocimiento_propio():
    assert not CH.tiene_propio(0)
    assert not CH.tiene_propio(None)


# --- c) Abrams no cambia ------------------------------------------------------------------

@pytest.mark.parametrize("heroe", ["Abrams", "abrams", "6", "", None])
def test_abrams_y_sin_heroe_no_tocan_nada(motor, heroe):
    salida = motor.analizar_dict(_estado("Abrams"))
    antes = copy.deepcopy(salida)
    assert C.ajustar_por_heroe(salida, heroe) is None
    assert salida == antes
    assert "aviso_heroe" not in salida


# --- d) mi_camino --motor usa el héroe del log ------------------------------------------

def _mi_camino():
    ruta = os.path.join(RAIZ, "herramientas", "mi_camino.py")
    spec = importlib.util.spec_from_file_location("mi_camino_t13", ruta)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_mi_camino_rejuega_con_el_heroe_de_cada_fila(monkeypatch, capsys):
    MC = _mi_camino()
    vistos = []

    class MotorFalso:
        def __init__(self, cfg=None):
            pass

        def analizar_dict(self, d):
            vistos.append(d["yo"]["heroe"])
            return {"recomendaciones": [{"nombre": "X"}]}

    monkeypatch.setattr("coach.motor_api.Motor", MotorFalso)
    monkeypatch.setattr(MC, "nombres", lambda: {})
    monkeypatch.setattr(MC, "leer", lambda *a, **k: [])
    monkeypatch.setattr(MC, "sesiones", lambda filas: filas)
    haze = [{"t": 100, "heroe": "Haze", "almas": 500, "items": ["1"]},
            {"t": 200, "heroe": "Haze", "almas": 900, "items": ["1", "2"]}]
    vieja = [{"t": 100, "almas": 500, "items": ["1"]},
             {"t": 200, "almas": 900, "items": ["1", "3"]}]
    monkeypatch.setattr(MC, "jugables", lambda s, **k: [haze, vieja])
    MC._pasar_por_motor()
    assert vistos == ["Haze", "Abrams"]
    assert "re-jugado con el motor: 2 compras" in capsys.readouterr().out
