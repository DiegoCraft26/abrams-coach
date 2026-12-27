"""Regresiones de `coach/decision/camino.py` (revisión del 2026-12-21).

Conocimiento sintético: no necesita `data/items.json` ni la red.
"""
import json
import os
import subprocess
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import motor  # noqa: E402
from coach.decision import camino, heroe as heroes  # noqa: E402
from coach.estado import Estado, Jugador  # noqa: E402


def _item(costo, slot="weapon", **extra):
    return {"nombre": f"i{costo}", "costo": costo, "slot": slot, "min_compra": 50.0,
            "lift_residual": 0.0, **extra}


def _conoc(items, apertura=(), siguiente=None):
    return {"items": items, "flujo": {"apertura": [{"id": i} for i in apertura],
                                      "siguiente": siguiente or {}, "fases": {}}}


@pytest.fixture(autouse=True)
def _aislado(monkeypatch):
    """Sin meta, ΔW ni componentes reales, y con la caché vacía."""
    monkeypatch.setattr(camino, "meta_observado", lambda: {})
    monkeypatch.setattr(camino, "_dw_items", lambda: {})
    monkeypatch.setattr(motor, "_cache_componentes", {})
    monkeypatch.setattr(camino, "_CACHE", {"clave": None, "caminos": {}})


def _ids(ruta):
    return [p["id"] for p in ruta]


def _dos_ramas():
    return _conoc({"a": _item(800), "b": _item(1600, "spirit"), "c": _item(3200, "vitality")},
                  ["a"], {"a": [{"id": "b", "n": 10}, {"id": "c", "n": 9}]})


# 1) La segunda llamada (cache hit) volvía sin filtrar por reloj ni inventario.
def test_cache_hit_filtra_igual_que_la_primera_vez():
    k = _dos_ramas()
    primera = camino.construir(k, {}, t=1500, poseidos=())
    assert "a" not in _ids(primera)
    assert camino.construir(k, {}, t=1500, poseidos=()) == primera
    assert "a" in _ids(camino.construir(k, {}, t=1500, poseidos=("a",)))
    assert "a" in _ids(camino.construir(k, {}))


# 5) La clave de la caché ignoraba parte de lo que cambia el camino.
@pytest.mark.parametrize("cambio", [
    {"cfg": {"w_freq": 1.0, "w_econ": 0.0, "w_bal": 0.0}, "perfil": {"modo": "arriba", "tope": 6400}},
    {"max_pasos": 1},
    {"cfg": {"core": 0}},
])
def test_cache_distingue_reglas(cambio):
    k = _dos_ramas()
    base = {"perfil": cambio["perfil"]} if "perfil" in cambio else {}
    antes = _ids(camino.construir(k, {}, **base))
    caliente = _ids(camino.construir(k, {}, **cambio))
    camino._CACHE["clave"] = None
    fria = _ids(camino.construir(k, {}, **cambio))
    assert caliente == fria != antes


def test_cache_distingue_puntos_y_amenaza_del_counter():
    k = _dos_ramas()
    k["items"]["x"] = _item(6400, "spirit")
    flojo = {"x": {"puntos": 1.0}}
    fuerte = {"x": {"puntos": 4.0, "amenaza": True, "razon": "frena"}}
    assert "x" not in _ids(camino.construir(k, {}, contra_datos=flojo))
    assert "x" in _ids(camino.construir(k, {}, contra_datos=fuerte))


def test_cache_distingue_conocimiento_del_mismo_tamano():
    uno = _conoc({"a": _item(800), "b": _item(1600)}, ["a"])
    otro = _conoc({"y": _item(800), "z": _item(1600)}, ["y"])
    assert _ids(camino.construir(uno, {})) == ["a"]
    assert _ids(camino.construir(otro, {})) == ["y"]


# 4) `t` nulo, y ETA con el mismo bloque de 10 s que el resto de la decisión.
def _estado(t, oro, items=()):
    return Estado(t=t, yo=Jugador(heroe="Abrams", almas=9000, oro=oro, items=list(items)))


def test_t_nulo_no_lanza():
    d = camino.decidir(_estado(None, 0), _dos_ramas(), {}, heroe=heroes.cargar("abrams"))
    assert d == camino.decidir(_estado(0.0, 0), _dos_ramas(), {}, heroe=heroes.cargar("abrams"))


def test_eta_no_cambia_dentro_del_bloque_de_10_s():
    h = heroes.cargar("abrams")
    etas = {camino.decidir(_estado(t, 0, ["a"]), _dos_ramas(), {}, heroe=h)["eta_s"]
            for t in (590.0, 593.0, 596.0, 599.9)}
    assert len(etas) == 1


# 6) Slot lleno: nunca «COMPRAR» algo que no cabe, salvo que absorba una pieza del slot.
def _slot_lleno():
    items = {f"w{i}": _item(1600) for i in range(4)}
    items["obj"] = _item(3200)
    return _conoc(items, ["obj"])


def test_slot_lleno_sin_venta_no_dice_comprar():
    d = camino.decidir(_estado(1000, 9000, ["w0", "w1", "w2", "w3"]), _slot_lleno(), {})
    assert d["item"]["id"] == "obj"
    assert d["accion"] == "VENDER" and "lleno" in d["motivo"]


def test_completar_lo_que_ya_llevas_no_exige_vender(monkeypatch):
    monkeypatch.setattr(motor, "_cache_componentes", {"obj": ["w0"]})
    d = camino.decidir(_estado(1000, 9000, ["w0", "w1", "w2", "w3"]), _slot_lleno(), {})
    assert d["item"]["id"] == "obj" and d["accion"] == "COMPRAR"


# 7) Empates: mismo resultado con cualquier PYTHONHASHSEED.
_EMPATE = """
import json, sys
sys.path.insert(0, {raiz!r})
from coach import motor
from coach.decision import camino
from coach.estado import Estado, Jugador
camino.meta_observado = lambda: {{}}
comps = ["c%d" % i for i in range(6)]
motor._cache_componentes = {{"obj": comps}}
it = lambda c, s: {{"nombre": s, "costo": c, "slot": s, "lift_residual": 0.0}}
items = {{c: it(800, "weapon") for c in comps}}
items["obj"] = it(4800, "weapon")
k = {{"items": items, "flujo": {{"apertura": [{{"id": "obj"}}]}}}}
d = camino.decidir(Estado(t=1000, yo=Jugador(almas=900, oro=900)), k, {{}})
items2 = {{"a": it(800, "weapon"), **{{"k%d" % i: it(1600, "spirit") for i in range(6)}}}}
k2 = {{"items": items2, "flujo": {{"apertura": [{{"id": "a"}}]}}}}
r = camino.construir(k2, {{}}, perfil={{"contra": tuple(items2)[1:], "tope": 3200}})
print(json.dumps([d["modo"], d["item"]["id"], [p["id"] for p in r]]))
"""


def test_empates_no_dependen_del_hash():
    procesos = [subprocess.Popen([sys.executable, "-c", _EMPATE.format(raiz=RAIZ)],
                                 stdout=subprocess.PIPE, text=True,
                                 env={**os.environ, "PYTHONHASHSEED": str(s)})
                for s in range(1, 7)]
    salidas = [json.loads(p.communicate(timeout=60)[0]) for p in procesos]
    assert all(s == ["componente", "c0", ["a", "k0"]] for s in salidas), salidas


# 8) `norm: null` en el archivo de ΔW.
def test_norm_nulo_cuenta_como_neutro(monkeypatch):
    k = _dos_ramas()
    monkeypatch.setattr(camino, "_dw_atras", lambda: {"b": {"norm": None}})
    args = {"perfil": {"modo": "atras", "tope": 3200}, "cfg": {"usar_dw_atras": True}}
    monkeypatch.setattr(camino, "_dw_items", lambda: {"b": {"norm": None}})
    nulo = _ids(camino.construir(k, {}, **args))
    camino._CACHE["clave"] = None
    monkeypatch.setattr(camino, "_dw_items", lambda: {"b": {"norm": 0.0}})
    assert nulo == _ids(camino.construir(k, {}, **args))


# 9) A/B: el forzado no saca la apertura y los forzados del mismo slot cuentan todos.
def test_forzados_respetan_apertura_y_tope_del_slot():
    items = {"a1": _item(800, lift_residual=-9.0), "a2": _item(800, lift_residual=-9.0),
             "c1": _item(1600, lift_residual=1.0), "c2": _item(3200, lift_residual=2.0),
             "f1": _item(6400), "f2": _item(6400)}
    k = _conoc(items, ["a1", "a2"], {"a1": [{"id": "c1", "n": 9}], "c1": [{"id": "c2", "n": 9}]})
    # `max_pasos` 4: el camino se llena antes de que los forzados entren como candidatos.
    # ΔW fuera, frecuencia sola: los forzados (n=0) no ganan a c1 ni a c2.
    cfg = {"usar_dw": False, "w_freq": 1.0, "w_econ": 0.0, "w_bal": 0.0}
    uno = _ids(camino.construir(k, {}, max_pasos=4, cfg={**cfg, "forzar_items": ["f1"]}))
    assert uno == ["a1", "a2", "c2", "f1"]
    dos = _ids(camino.construir(k, {}, max_pasos=4, cfg={**cfg, "forzar_items": ["f1", "f2"]}))
    assert sorted(dos) == ["a1", "a2", "f1", "f2"]


# 12) Cuenta atrás previa a la partida: `t` negativo es el arranque, no una pendiente nula.
def test_tasa_con_t_negativo_es_la_del_arranque():
    h = heroes.cargar("abrams")
    assert camino.tasa_almas({}, h, -100) == camino.tasa_almas({}, h, 0) > 4.0


# 3) Ya estaba cubierto: `Heroe.hitos` cae a los de Abrams si el archivo viene vacío.
def test_hitos_vacios_usan_el_respaldo():
    assert camino.tasa_almas({}, heroes.Heroe({"hitos_almas": []}), 600) > 4.0
