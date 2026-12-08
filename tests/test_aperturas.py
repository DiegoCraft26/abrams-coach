"""Aperturas: la tabla sale de los datos, no inventa y marca el ruido."""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "herramientas"))
import aperturas  # noqa: E402

CAT = {"1": {"costo": 800, "tier": 1}, "2": {"costo": 3200, "tier": 3}}


def _p(t, id_, gane):
    return {"gane": gane, "yo": {"items": [{"t": t, "id": id_}]}}


def test_primer_item_es_de_tienda_y_antes_de_100s():
    assert aperturas.primer_item(_p(50, "1", True), CAT) == "1"
    assert aperturas.primer_item(_p(101, "1", True), CAT) is None     # fuera de la ventana
    assert aperturas.primer_item(_p(50, "2", True), CAT) is None      # no es T1 de 800
    assert aperturas.primer_item({"yo": {}}, CAT) is None


def test_tu_historial_cuenta_y_saca_winrate():
    h = aperturas.tu_historial([_p(10, "1", True), _p(20, "1", False), _p(30, "1", True),
                                _p(500, "1", True)], CAT)
    assert h["1"]["n"] == 3 and abs(h["1"]["wr"] - 2 / 3) < 1e-9
    assert h["ninguno"]["n"] == 1


def test_error_estandar():
    assert abs(aperturas.error_pp(0.5, 100) - 5.0) < 1e-9
    assert aperturas.error_pp(0.5, 0) != aperturas.error_pp(0.5, 0)   # nan


def test_armar_con_datos_reales_es_consistente():
    d = aperturas.armar()
    assert d["franja"] and 0.4 < d["base_wr"] < 0.6
    nombres = {f["nombre"] for f in d["franja"]}
    assert {"Restorative Shot", "Golden Goose Egg"} <= nombres
    assert all(f["error_pp"] > 0 for f in d["franja"])
