"""Regla de elección de `herramientas/banco/por_familia.py` (sin banco)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "herramientas", "banco"))
import por_familia as F  # noqa: E402


def _heroe(atasco, flip, gana, pierde):
    return {"atasco": [atasco, 100], "estab": [flip, 100], "rareza": [0, 100],
            "pp": [[2, gana, 100, True], [4, pierde, 100, False]]}


def test_elegir_respeta_las_guardas_y_si_no_queda_la_base():
    tablas = {"base": {"6": _heroe(40, 7, 20, 15)},
              "atasca": {"6": _heroe(45, 7, 40, 15)},
              "parpadea": {"6": _heroe(40, 11, 40, 15)},
              "sin_brecha": {"6": _heroe(40, 7, 40, 38)}}
    assert F.elegir(tablas, ["6"], "acuerdo") == "base"
    tablas["buena"] = {"6": _heroe(35, 8, 25, 18)}
    assert F.elegir(tablas, ["6"], "acuerdo") == "buena"


def test_cada_heroe_toma_la_configuracion_de_su_grupo():
    tablas = {"base": {"1": _heroe(40, 7, 20, 15), "2": _heroe(40, 7, 20, 15)},
              "x": {"1": _heroe(30, 7, 30, 15), "2": _heroe(30, 7, 10, 15)}}
    familias = {"1": "weapon", "2": "spirit"}
    sel = F.seleccion(tablas, familias, "familia", "acuerdo")
    assert sel == {"1": "x", "2": "base"}
    assert F.mezclar(tablas, sel)["1"] is tablas["x"]["1"]


def test_familia_es_el_hueco_donde_mas_se_gasta():
    conoc = {"items": {"a": {"slot": "weapon", "costo": 800}, "b": {"slot": "spirit", "costo": 3200}},
             "_idx": {"pick": {"a": 0.9, "b": 0.5}}}
    assert F.familia(conoc) == "spirit"
    assert F.familia({"items": {}}) == "sin_datos"
