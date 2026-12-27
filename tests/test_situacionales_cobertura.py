"""Cobertura de `HEROES_CON` frente a data/heroes_index.json (Issue #17)."""
import json
from pathlib import Path

from coach.decision import situacionales as s

INDICE = json.loads((Path(__file__).resolve().parents[1] / "data" / "heroes_index.json")
                    .read_text(encoding="utf-8"))


def test_todo_heroe_tiene_amenaza_o_excepcion():
    clasificados = {h for nombres in s.HEROES_CON.values() for h in nombres}
    assert set(INDICE) == clasificados | set(s.SIN_AMENAZA) | set(s.SIN_ACTIVAR)
    assert not set(s.SIN_ACTIVAR) & set(s.SIN_AMENAZA)
    assert not clasificados & set(s.SIN_AMENAZA)
    assert all(s.SIN_AMENAZA.values())


def test_claves_validas_y_sin_duplicados():
    assert set(s.HEROES_CON) == set(s.SEÑAL_DE_TAG.values())
    for senal, nombres in s.HEROES_CON.items():
        assert set(nombres) <= set(INDICE), senal
        assert len(nombres) == len(set(nombres)), senal


def test_tags_de_los_heroes_del_issue_17():
    # Issue #35: solo la cura de nurse_harrow pasó la puerta de calidad.
    activos = {"nurse_harrow": {"heal"}, "paradox": set(), "rat_king": set(),
               "silver": set(), "venator": set(), "vyper": set()}
    for heroe, tags in activos.items():
        assert set(s.tags_de_heroe(heroe)) == tags, heroe


def test_sin_activar_no_se_solapa_con_lo_activo():
    for heroe, tags in s.SIN_ACTIVAR.items():
        assert heroe in INDICE
        assert set(tags) <= set(s.HEROES_CON), heroe
        assert not set(tags) & set(s.tags_de_heroe(heroe)), heroe
