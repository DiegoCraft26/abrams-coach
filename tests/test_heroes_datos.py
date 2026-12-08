"""Los datos por héroe cargan, y el que falta no rompe la decisión.

`data/heroes/` tiene Abrams (de guía) y tres héroes cuya apertura se derivó de `lab.db`
(2026-11-18). Hitos y fases de esos tres no se derivaron: usan el respaldo de Abrams y el
JSON lo dice. Un héroe sin archivo también cae a Abrams: la app nunca se queda sin decidir.
"""
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent

from _datos import falta  # noqa: E402

pytestmark = pytest.mark.skipif(
    bool(falta("datos/lab.db")),
    reason="requiere datos/lab.db (corpus local, 359 MB), no versionado")
sys.path.insert(0, str(RAIZ))

from coach.decision import heroe  # noqa: E402

ESPERADOS = {"abrams": "Abrams", "haze": "Haze", "ratking": "Rat King", "graves": "Graves"}


def test_los_cuatro_heroes_cargan_con_su_apertura():
    for clave, nombre in ESPERADOS.items():
        h = heroe.cargar(clave)
        assert h.nombre == nombre, clave
        # medida poblacional + guía del archivo, sin repetir (política v2)
        guia = set((h.datos.get("apertura") or {}).get("items") or [])
        assert len(h.apertura) >= 5 and guia <= set(h.apertura), clave


def test_el_heroe_sin_archivo_cae_a_abrams():
    h = heroe.cargar("heroe-que-no-existe")
    assert h.nombre == "Abrams"


def test_la_apertura_derivada_dice_de_donde_sale():
    h = heroe.cargar("haze")
    fuente = h.datos["apertura"]["fuente"]
    assert "lab.db" in fuente and "partidas" in fuente
    assert h.datos["apertura"]["fecha"]


def test_hitos_y_fases_de_haze_son_medidos_y_lo_dicen():
    """Antes del 2026-12-06 Haze no tenía hitos ni fases (respaldo de Abrams, sin inventar).
    `herramientas/construir_heroes.py` los midió con la curva de almas de la API y deja la
    fuente escrita; la apertura de `lab.db` se conserva y la medida va aparte en `medido`."""
    import json
    crudo = json.loads((RAIZ / "data" / "heroes" / "haze.json").read_text(encoding="utf-8"))
    assert "player-performance-curve" in crudo["hitos_almas_fuente"]
    assert crudo["medido"]["apertura"]["items"] and len(crudo["apertura"]["items"]) == 5
    h = heroe.cargar("haze")
    assert h.fases[0][0] == "EARLY"
    assert len(h.hitos) == 2 and h.hitos != heroe.cargar("abrams").hitos
