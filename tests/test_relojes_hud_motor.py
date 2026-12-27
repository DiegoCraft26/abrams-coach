"""Dos relojes: el de pantalla (HUD) y el del motor (API/broadcast). Issue #4.

`ajustar_con_hud` ponía el reloj del HUD en `crudo["t"]`, y ese mismo estado entraba a
`analizar()`: las ventanas por minuto y fase del motor quedaban desplazadas 1:12-2:14
respecto a las líneas base de la API. Contrato elegido:

- `crudo["t"]` sigue siendo el reloj de pantalla (lo que ve el jugador y muestra el panel).
- Si se aplicó el HUD, `crudo["t_motor"]` lleva el reloj de la API y
  `crudo["desfase_hud_s"]` cuánto iba el HUD por delante.
- `analizar()` decide con `t_motor` y devuelve `salida["t"]` con el reloj de pantalla.
- Sin HUD no aparece ninguna clave nueva y todo queda como antes.
"""
import copy
import json
import os
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))

import pytest  # noqa: E402

import run as R  # noqa: E402
from coach import nucleo_vivo, registro  # noqa: E402
from coach.motor_api import Motor  # noqa: E402
from test_politica import _estado_151347617  # noqa: E402

T_API = 900.0

# Claves que cambian aunque la decisión sea la misma: el reloj publicado, la marca de
# tiempo, lo que tardó el cálculo, la nota de la fuente del reloj y el historial
# publicado (va en reloj de pantalla; se comprueba aparte).
VOLATILES = {"t", "t_motor", "ts", "ms", "notas", "historial"}


@pytest.fixture(autouse=True)
def _sin_desfase_previo():
    nucleo_vivo.olvidar_reloj_hud()
    yield
    nucleo_vivo.olvidar_reloj_hud()


def _estado_api():
    d = _estado_151347617()
    d["t"] = T_API
    return d


def _hud(adelanto_s):
    return {"t": int(T_API + adelanto_s), "ts": time.time(), "oro": None}


def _decision(salida):
    return json.dumps({k: v for k, v in salida.items() if k not in VOLATILES},
                      sort_keys=True, default=str)


@pytest.mark.parametrize("adelanto", [72, 134])
def test_con_hud_adelantado_decide_igual_que_a_reloj_api(adelanto):
    a_reloj_api = _estado_api()
    con_hud = _estado_api()
    nucleo_vivo.ajustar_con_hud(con_hud, _hud(adelanto), {}, False)

    assert con_hud["t"] == T_API + adelanto            # el panel: reloj del HUD
    assert con_hud["t_motor"] == T_API                 # el motor: reloj de la API
    assert con_hud["desfase_hud_s"] == adelanto

    salida_api = R.crear_analizador(Motor())(a_reloj_api)
    salida_hud = R.crear_analizador(Motor())(con_hud)
    assert _decision(salida_hud) == _decision(salida_api)
    assert salida_hud["t"] == T_API + adelanto
    assert salida_hud["t_motor"] == T_API
    assert salida_hud["historial"] == [{**h, "t": h["t"] + adelanto}
                                       for h in salida_api["historial"]]


@pytest.mark.parametrize("adelanto", [72, 134])
def test_la_prueba_no_es_vacia_el_desfase_si_cambia_la_decision(adelanto):
    """Si el motor recibiera el reloj del HUD, la decisión cambiaría en este estado."""
    a_reloj_api = _estado_api()
    a_reloj_hud = _estado_api()
    a_reloj_hud["t"] = T_API + adelanto
    salida_api = R.crear_analizador(Motor())(a_reloj_api)
    salida_hud = R.crear_analizador(Motor())(a_reloj_hud)
    assert _decision(salida_hud) != _decision(salida_api)


def test_desfase_reciente_sin_lectura_nueva_tambien_separa_relojes():
    nucleo_vivo.ajustar_con_hud(_estado_api(), _hud(80), {}, False)
    sin_lectura = _estado_api()
    nucleo_vivo.ajustar_con_hud(sin_lectura, {"t": None, "ts": 0.0}, {}, False)
    assert sin_lectura["t"] == T_API + 80
    assert sin_lectura["t_motor"] == T_API
    assert sin_lectura["desfase_hud_s"] == 80


@pytest.mark.parametrize("estado_hud, sin_hud", [
    ({"t": int(T_API + 80), "ts": 0.0, "oro": None}, False),   # HUD rancio
    ({"t": None, "ts": 0.0}, False),                           # sin lectura
    ({"t": int(T_API + 80), "ts": time.time(), "oro": None}, True),   # --sin-hud
])
def test_sin_hud_no_cambia_nada(estado_hud, sin_hud):
    original = _estado_api()
    crudo = copy.deepcopy(original)
    nucleo_vivo.ajustar_con_hud(crudo, estado_hud, {}, sin_hud)
    assert "t_motor" not in crudo and "desfase_hud_s" not in crudo
    assert crudo["t"] == T_API
    salida = R.crear_analizador(Motor())(crudo)
    assert "t_motor" not in salida
    assert salida["t"] == T_API
    referencia = R.crear_analizador(Motor())(original)
    assert _decision(salida) == _decision(referencia)
    assert salida["historial"] == referencia["historial"]


def _fila(tmp_path, monkeypatch, crudo):
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "decisiones.jsonl"))
    salida = R.crear_analizador(Motor())(crudo)
    registro.anotar(salida, crudo)
    with open(registro.RUTA, encoding="utf-8") as f:
        return [json.loads(x) for x in f if x.strip()][-1]


def test_el_registro_guarda_el_reloj_del_motor_y_el_desfase(tmp_path, monkeypatch):
    crudo = _estado_api()
    nucleo_vivo.ajustar_con_hud(crudo, _hud(100), {}, False)
    fila = _fila(tmp_path, monkeypatch, crudo)
    assert list(fila)[-4:-2] == ["t_motor", "desfase_hud_s"]
    assert fila["t"] == T_API + 100                    # reloj de pantalla, como antes
    assert fila["t_motor"] == T_API
    assert fila["desfase_hud_s"] == 100


def test_el_registro_sin_hud_usa_el_mismo_reloj(tmp_path, monkeypatch):
    crudo = _estado_api()
    nucleo_vivo.ajustar_con_hud(crudo, {"t": None, "ts": 0.0}, {}, False)
    fila = _fila(tmp_path, monkeypatch, crudo)
    assert fila["t"] == fila["t_motor"] == T_API
    assert fila["desfase_hud_s"] is None


# --- revisión del PR #7 --------------------------------------------------------------

class _EstadoFalso:
    def __init__(self):
        self.ultimo = None

    def publicar(self, datos):
        self.ultimo = datos


def test_broadcast_pantalla_broadcast_no_hace_retroceder_el_reloj(monkeypatch):
    """Broadcast y pantalla comparten analizador (y estabilizador) en `bucle_vivo`.

    Si la pantalla le daba al motor el reloj del HUD y el broadcast el de la API, al
    volver al broadcast el motor veía el reloj ir 100 s hacia atrás: «el reloj
    retrocedió», lectura dudosa y recomendaciones vacías durante un ciclo.
    """
    nucleo_vivo._RELOJ.update({"t": None, "cand": None, "veces": 0})
    falso = _EstadoFalso()
    monkeypatch.setattr(nucleo_vivo.servidor, "EST", falso)
    analizar = R.crear_analizador(Motor())

    vivo = _estado_api()
    nucleo_vivo.ajustar_con_hud(vivo, _hud(100), {}, False)
    primera = analizar(vivo)
    assert primera["recomendaciones"]

    hud_pantalla = {"t": int(T_API + 110), "ts": time.time(), "oro": None}
    assert nucleo_vivo.publicar_pantalla(hud_pantalla, analizar)
    assert falso.ultimo["t"] == T_API + 110            # el panel: reloj del HUD
    assert falso.ultimo["t_motor"] == T_API + 10        # el motor: reloj de la API

    de_vuelta = _estado_api()
    de_vuelta["t"] = T_API + 20
    nucleo_vivo.ajustar_con_hud(de_vuelta, {"t": int(T_API + 120), "ts": time.time(),
                                            "oro": None}, {}, False)
    salida = analizar(de_vuelta)
    assert "el reloj retrocedió" not in (salida.get("notas") or [])
    assert salida["lectura_dudosa"] is False
    assert salida["recomendaciones"]


def test_pantalla_sin_desfase_medido_no_cambia_nada(monkeypatch):
    nucleo_vivo._RELOJ.update({"t": None, "cand": None, "veces": 0})
    falso = _EstadoFalso()
    monkeypatch.setattr(nucleo_vivo.servidor, "EST", falso)
    vistos = []

    def analizar(crudo):
        vistos.append(dict(crudo))
        return {"listo": True, "plan": [{"id": "1"}], "notas": [], "t": crudo["t"]}

    assert nucleo_vivo.publicar_pantalla({"t": 700, "ts": time.time(), "oro": None},
                                         analizar)
    assert "t_motor" not in vistos[0] and "desfase_hud_s" not in vistos[0]


def test_el_historial_publicado_va_en_reloj_de_pantalla():
    analizar = R.crear_analizador(Motor())
    for paso in (0, 10):
        crudo = _estado_api()
        crudo["t"] = T_API + paso
        nucleo_vivo.ajustar_con_hud(crudo, {"t": int(T_API + paso + 100),
                                            "ts": time.time(), "oro": None}, {}, False)
        salida = analizar(crudo)
    assert [h["t"] for h in salida["historial"]] == [T_API + 100, T_API + 110]
    assert salida["historial"][-1]["t"] == salida["t"]


def test_aplicar_a_salida_usa_el_reloj_del_motor(monkeypatch):
    from coach import camino_heroe as C
    camino = {"tramos": {
        "10-20": [{"id": "222", "nombre": "Medio", "costo": 3000, "n": 400}],
        "20-30": [{"id": "333", "nombre": "Tarde", "costo": 6400, "n": 300}]}}
    original = C.plan_para
    monkeypatch.setattr(C, "plan_para", lambda hid, t: original(hid, t, camino=camino))
    monkeypatch.setattr("coach.historico.nombre_a_id", lambda: {"haze": 13})
    salida = {"t": 1230, "t_motor": 1130, "plan": [], "recomendaciones": [],
              "estado": {"estado": "EQUILIBRIO"}}
    assert C.aplicar_a_salida(salida, "haze") is True
    assert [p["nombre"] for p in salida["plan"]] == ["Medio"]


# --- segunda revisión del PR #7 --------------------------------------------------------

def _pantalla(analizar, t_hud, monkeypatch):
    falso = _EstadoFalso()
    monkeypatch.setattr(nucleo_vivo.servidor, "EST", falso)
    assert nucleo_vivo.publicar_pantalla(
        {"t": int(t_hud), "ts": time.time(), "oro": None}, analizar)
    return falso.ultimo


def _broadcast(analizar, t_api, adelanto=100):
    crudo = _estado_api()
    crudo["t"] = t_api
    nucleo_vivo.ajustar_con_hud(crudo, {"t": int(t_api + adelanto), "ts": time.time(),
                                        "oro": None}, {}, False)
    return analizar(crudo)


def _sin_retroceso(salida):
    assert "el reloj retrocedió" not in (salida.get("notas") or [])
    assert salida["lectura_dudosa"] is False
    assert salida["recomendaciones"]


@pytest.mark.parametrize("t_api", [400.0, 900.0])
def test_caso_a_pantalla_antes_del_primer_broadcast(t_api, monkeypatch):
    """Arranque normal: la pantalla publica sin desfase medido y luego engancha."""
    nucleo_vivo._RELOJ.update({"t": None, "cand": None, "veces": 0})
    analizar = R.crear_analizador(Motor())
    pantalla = _pantalla(analizar, t_api + 95, monkeypatch)
    assert "t_motor" not in pantalla
    _sin_retroceso(_broadcast(analizar, t_api))


@pytest.mark.parametrize("t_api", [400.0, 900.0])
def test_caso_b_mas_de_5_min_en_pantalla_y_vuelve_el_broadcast(t_api, monkeypatch):
    nucleo_vivo._RELOJ.update({"t": None, "cand": None, "veces": 0})
    analizar = R.crear_analizador(Motor())
    _broadcast(analizar, t_api - 400)
    nucleo_vivo._RELOJ_HUD["ts"] -= 400                 # el desfase ya caducó
    pantalla = _pantalla(analizar, t_api + 95, monkeypatch)
    assert "t_motor" not in pantalla
    _sin_retroceso(_broadcast(analizar, t_api))


def test_un_retroceso_real_dentro_del_mismo_reloj_se_sigue_detectando():
    analizar = R.crear_analizador(Motor())
    _broadcast(analizar, 900.0)
    salida = _broadcast(analizar, 800.0)
    assert "el reloj retrocedió" in salida["notas"]
    assert salida["lectura_dudosa"] is True


def test_desfase_de_otra_partida_no_da_reloj_negativo(monkeypatch):
    """Partida nueva en pantalla <300 s después de la anterior: el desfase viejo no vale."""
    nucleo_vivo._RELOJ.update({"t": None, "cand": None, "veces": 0})
    nucleo_vivo.ajustar_con_hud(_estado_api(), _hud(100), {}, False)
    vistos = []

    def analizar(crudo):
        vistos.append(dict(crudo))
        return {"listo": True, "plan": [{"id": "1"}], "notas": [], "t": crudo["t"]}

    _pantalla(analizar, 30, monkeypatch)
    assert "t_motor" not in vistos[0] and "desfase_hud_s" not in vistos[0]
