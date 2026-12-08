"""Almas contra la franja en la nota: percentiles honestos, sin datos no inventa."""
import json
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "herramientas" / "demos"))
import nota  # noqa: E402

CUENTA = 123456789
FRANJA = {"percentiles_almas": {
    "n_partidas": 1000,
    "minuto_9": [5000, 5500, 6000, 6500, 7000],
    "minuto_15": [10000, 11000, 12000, 13000, 14000],
    "minuto_20": [15000, 16000, 18000, 19000, 21000]}}


def _meta(tmp, stats, items=None, heroe=6, match=77):
    jugador = {"account_id": CUENTA, "hero_id": heroe, "stats": stats, "items": items or []}
    (tmp / f"{match}.json").write_text(json.dumps({"match_info": {"players": [jugador]}}))
    return tmp


def test_percentil_interpola_y_no_inventa_fuera_de_rango():
    cortes = [10, 20, 30, 40, 50]
    assert nota.percentil_de(30, cortes) == "p50"
    assert nota.percentil_de(25, cortes) == "p38"        # a mitad entre p25 y p50
    assert nota.percentil_de(9, cortes) == "<p10"
    assert nota.percentil_de(51, cortes) == ">p90"


def test_minutos_con_su_percentil(tmp_path):
    _meta(tmp_path, [{"time_stamp_s": 540, "net_worth": 6000},
                     {"time_stamp_s": 900, "net_worth": 15000},
                     {"time_stamp_s": 1200, "net_worth": 17000}])
    a = nota.almas_vs_franja(77, tmp_path, CUENTA, FRANJA)
    por_min = {x["min"]: x for x in a["minutos"]}
    assert por_min[9]["percentil"] == "p50"
    assert por_min[15]["percentil"] == ">p90"
    assert por_min[20]["percentil"] == "p38"   # 37.5 redondea a 38
    assert 25 not in por_min and 30 not in por_min       # no hay tick: no se inventa
    assert a["huevo"] is None
    assert "min 15 15 000 (>p90)" in nota.texto_almas(a)


def test_huevo_comprado_y_vendido(tmp_path):
    items = [{"item_id": nota.HUEVO_ID, "game_time_s": 54, "sold_time_s": 705, "flags": 0}]
    _meta(tmp_path, [{"time_stamp_s": 900, "net_worth": 12000}], items)
    a = nota.almas_vs_franja(77, tmp_path, CUENTA, FRANJA)
    assert a["huevo"] == {"compra_s": 54, "fuera_s": 705, "fundido": False}
    assert "huevo 0:54 → fuera al 11:45" in nota.texto_almas(a)


def test_huevo_conservado(tmp_path):
    items = [{"item_id": nota.HUEVO_ID, "game_time_s": 60, "sold_time_s": 0, "flags": 0}]
    _meta(tmp_path, [{"time_stamp_s": 900, "net_worth": 12000}], items)
    assert "lo conservó" in nota.texto_almas(nota.almas_vs_franja(77, tmp_path, CUENTA, FRANJA))


def test_otro_heroe_sin_tabla_o_sin_metadata_no_agrega_nada(tmp_path):
    _meta(tmp_path, [{"time_stamp_s": 900, "net_worth": 12000}], heroe=4)
    assert nota.almas_vs_franja(77, tmp_path, CUENTA, FRANJA) is None     # no es Abrams
    _meta(tmp_path, [{"time_stamp_s": 900, "net_worth": 12000}])
    assert nota.almas_vs_franja(999, tmp_path, CUENTA, FRANJA) is None    # sin metadata
    assert nota.texto_almas(None) == ""


def test_la_tabla_real_carga_y_es_coherente():
    f = nota.cargar_franja()
    assert f is not None
    for clave, cortes in f["percentiles_almas"].items():
        if clave.startswith("minuto_"):
            assert cortes == sorted(cortes), clave


def test_huevo_con_flags_no_se_reporta_como_conservado(tmp_path):
    items = [{"item_id": nota.HUEVO_ID, "game_time_s": 60, "sold_time_s": 900, "flags": 1}]
    _meta(tmp_path, [{"time_stamp_s": 900, "net_worth": 12000}], items)
    t = nota.texto_almas(nota.almas_vs_franja(77, tmp_path, CUENTA, FRANJA))
    assert "lo conservó" not in t and "fuera al 15:00 (fundido)" in t
