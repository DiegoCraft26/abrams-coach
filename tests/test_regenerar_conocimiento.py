"""Regenerar el conocimiento por franja: Spearman, qué se conserva y cuándo no se aplica."""
import copy
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "herramientas"))
sys.path.insert(0, RAIZ)

import regenerar_conocimiento as R  # noqa: E402


def test_rangos_promedian_empates():
    assert R.rangos([10, 20, 20, 30]) == [1.0, 2.5, 2.5, 4.0]


def test_spearman_orden_perfecto_inverso_y_muestra_chica():
    assert R.spearman([1, 2, 3, 4, 5], [10, 20, 30, 40, 50]) == 1.0
    assert R.spearman([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]) == -1.0
    assert R.spearman([1, 2], [1, 2]) is None              # menos de 5: no se afirma nada


VIEJO = {
    "generado": "2026-11-06T23:56:30", "partidas_base": 1_000_000, "winrate_base": 0.5,
    "items": {"1": {"n": 10}, "2": {"n": 10}, "9": {"n": 10}},
    "regresion": {"n": 1},
    "pares": [{"a": "1", "b": "2"}, {"a": "1", "b": "9"}],
    "counters": {"66": {"1": {"n": 5000, "delta": 0.01}}},
    "flujo": {"fases": {}}, "heroes_index": {"x": 1},
}
CAT = {"1": {"nombre": "A", "costo": 800, "slot": "weapon", "tier": 1},
       "2": {"nombre": "B", "costo": 1600, "slot": "weapon", "tier": 2}}


def _fila(i, matches, wins, t):
    return {"item_id": i, "matches": matches, "wins": wins, "avg_buy_time_relative": t,
            "avg_sell_time_relative": None, "sold": 0}


def test_candidato_cambia_items_y_base_pero_conserva_counters_y_flujo():
    istats = [_fila(1, 400, 220, 10.0), _fila(2, 300, 150, 30.0), _fila(3, 500, 250, 50.0)]
    hs = {"wins": 520, "matches": 1000}
    nuevo = R.candidato(copy.deepcopy(VIEJO), istats, hs, CAT, {"badge": "51-76"})
    assert nuevo["partidas_base"] == 1000 and nuevo["winrate_base"] == 0.52
    assert nuevo["counters"] == VIEJO["counters"] and nuevo["flujo"] == VIEJO["flujo"]
    # el ítem 9 no alcanza la muestra de la franja: NO se borra, se conserva de noviembre
    assert set(nuevo["items"]) == {"1", "2", "3", "9"}
    assert nuevo["items"]["9"]["fuente"] == "nov-2026-11-06"
    assert nuevo["items"]["9"]["n"] == 1        # 10 compras * (1000 / 1 000 000), mínimo 1
    assert "fuente" not in nuevo["items"]["1"]
    assert len(nuevo["pares"]) == 2
    assert nuevo["franja"]["badge"] == "51-76"


def test_las_puertas_fallan_con_muestra_chica():
    nuevo = copy.deepcopy(VIEJO)
    res = R.puertas(nuevo, VIEJO, None)
    assert any(r["ok"] is False for r in res)
    assert {r["puerta"].split()[0] for r in res} == {"ítems", "ningún", "partidas"}


def test_con_los_datos_reales_el_candidato_pasa_las_puertas():
    import json
    ruta = os.path.join(RAIZ, "data", "conocimiento.json")
    k = json.load(open(ruta, encoding="utf-8"))
    res = R.puertas(k, k, json.load(open(R.JUEZ)) if os.path.exists(R.JUEZ) else None)
    assert all(r["ok"] is not False for r in res), res


def test_un_item_perdido_hace_fallar_la_puerta():
    nuevo = copy.deepcopy(VIEJO)
    del nuevo["items"]["9"]
    res = {r["puerta"]: r for r in R.puertas(nuevo, VIEJO, None)}
    assert res["ningún ítem del conocimiento anterior se pierde"]["ok"] is False


def _lote(sd_verdad, n_items=60, partidas=5000, base=0.5):
    """Ítems sintéticos cuyo winrate verdadero varía `sd_verdad` entre ítems (sin ruido de muestreo)."""
    import random
    r = random.Random(7)
    filas = []
    for i in range(n_items):
        wr = base + r.gauss(0, sd_verdad)
        filas.append({"item_id": i, "matches": partidas, "wins": round(wr * partidas),
                      "avg_buy_time_relative": 20.0, "avg_sell_time_relative": None, "sold": 0})
    return filas


def test_estimar_k_sin_senal_entre_items_devuelve_el_heredado():
    from coach import conocimiento as C
    assert C.estimar_k(_lote(0.0), 0.5) == C.K_ENCOGIMIENTO


def test_estimar_k_baja_cuando_hay_senal_real_entre_items():
    from coach import conocimiento as C
    # tau ≈ 2 pp  ->  K ≈ 0.25 / 0.0004 = 625 (ruido de muestreo con 5 000 partidas: 0.7 pp); con 60 ítems el estimador baila
    k = C.estimar_k(_lote(0.02), 0.5)
    assert 400 < k < 1500, k          # 60 ítems: la tau muestral baila bastante
    assert k < C.K_ENCOGIMIENTO


def test_el_k_menor_encoge_menos():
    from coach import conocimiento as C
    cat = {}
    ist = _lote(0.02)
    a, _ = C.construir_items(ist, cat, 0.5, min_items=100, k=4000)
    b, _ = C.construir_items(ist, cat, 0.5, min_items=100, k=500)
    mayor = sum(abs(b[i]["lift_residual"]) > abs(a[i]["lift_residual"]) for i in a)
    assert mayor >= 0.9 * len(a)
