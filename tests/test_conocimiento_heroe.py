"""Conocimiento por héroe: el motor usa los datos del héroe que se juega (no los de Abrams).

Antes cualquier héroe caía a `data/conocimiento.json` (Abrams): ítems, flujo y apertura de
otro personaje. Aquí se fija que el nombre, el nombre interno del juego (`models/heroes/
atlas/` del console.log) y el id llevan al mismo héroe, que cada héroe trae su archivo y
que el motor recomienda con sus datos y su apertura.
"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import conocimiento_heroe as CH  # noqa: E402
from coach.motor_api import Motor  # noqa: E402


def test_el_nombre_el_token_del_juego_y_el_id_son_el_mismo_heroe():
    for variantes, hid, nombre in (
            (("Abrams", "atlas", "hero_atlas", 6, "6"), 6, "Abrams"),
            (("Lady Geist", "lady_geist", "ghost", "lady-geist", 4), 4, "Lady Geist"),
            (("Mo & Krill", "mo_&_krill", "krill"), 18, "Mo & Krill"),
            (("Vyper", "viper"), 58, "Vyper"),
            (("The Doorman", "doorman"), 69, "The Doorman")):
        for v in variantes:
            assert CH.hero_id(v) == hid, v
            assert CH.nombre_canonico(v) == nombre, v
    assert CH.hero_id("heroe-que-no-existe") is None
    assert CH.hero_id(None) is None


def test_cada_heroe_jugable_trae_su_propio_conocimiento():
    ids = CH.disponibles()
    assert len(ids) >= 40, ids
    for hid in ids:
        c = CH.cargar(hid)
        assert c["hero_id"] == hid and c["origen"].endswith(f"{hid}.json"), hid
        assert c["items"] and c["_idx"]["pick"], hid
        assert c.get("flujo", {}).get("fases"), hid
    # Abrams ya no sale del archivo heredado
    assert CH.cargar("Abrams")["origen"] == "data/conocimiento/6.json"


def test_un_heroe_desconocido_cae_a_abrams_sin_lanzar():
    assert CH.cargar("heroe-que-no-existe")["hero_id"] == 6
    assert CH.cargar(None)["hero_id"] == 6


def _estado(heroe, t=60, oro=800, items=()):
    return {"t": t, "yo": {"heroe": heroe, "almas": oro, "oro": oro, "items": list(items)},
            "enemigos": [{"heroe": "Haze", "almas": oro}], "aliados": []}


def test_el_motor_recomienda_con_los_datos_del_heroe_y_su_apertura():
    m = Motor()
    from coach.decision import heroe as heroes
    for nombre in ("Haze", "Lady Geist", "Mo & Krill", "Violet", "Warden", "Seven"):
        r = m.analizar_dict(_estado(nombre))
        h = heroes.cargar(nombre)
        assert h.nombre == nombre and r["heroe_datos"] == h.datos["clave"], (
            nombre, r["heroe_datos"])
        apertura = set(h.apertura)
        assert str(r["decision"]["item"]["id"]) in apertura, (
            nombre, r["decision"]["item"]["nombre"])
    # y por el nombre interno del juego, que es lo que dice el console.log
    assert m.analizar_dict(_estado("ghost"))["heroe_datos"] == heroes.cargar("Lady Geist").datos["clave"]


def test_los_heroes_no_comparten_las_mismas_recomendaciones_tardias():
    """Con un inventario de media partida, héroes distintos reciben compras distintas."""
    m = Motor()
    vistos = set()
    for nombre in ("Abrams", "Haze", "Lady Geist", "Seven", "Warden", "Vindicta"):
        r = m.analizar_dict(_estado(nombre, t=1500, oro=6000, items=[]))
        vistos.add(r["decision"]["item"]["id"])
    assert len(vistos) >= 3, vistos
