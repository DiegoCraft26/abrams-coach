"""Conocimiento por héroe (herramientas/construir_heroes.py): esquema, --check, encogimiento.

Sin red: las respuestas de la API se fabrican chicas aquí mismo (un héroe de 30 000 partidas
con 12 ítems reales del catálogo) y el cliente se sustituye. Además se recorren los
`data/conocimiento/*.json` ya generados y se falla si a alguno le falta una clave del esquema.
"""
import json
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from coach import conocimiento as C  # noqa: E402
from herramientas import construir_heroes as CH  # noqa: E402
from herramientas.heroes import derivar as D  # noqa: E402

CAT = json.loads((RAIZ / "data" / "catalogo.json").read_text(encoding="utf-8"))
BARATOS = [i for i, v in CAT.items() if v["costo"] <= 800 and v["comprable"]][:6]
CAROS = [i for i, v in CAT.items() if v["costo"] >= 3000 and v["comprable"]][:6]
HERO = {"id": 7, "name": "Wraith", "player_selectable": True, "disabled": False}
PARTIDAS = 30_000


def filas_items(vendidos=0):
    filas = []
    for j, iid in enumerate(BARATOS + CAROS):
        m = 12_000 - 900 * j
        filas.append({"item_id": int(iid), "bucket": 0, "wins": int(m * (0.50 + 0.004 * j)),
                      "losses": 0, "matches": m, "players": m,
                      "avg_buy_time_s": 120.0 + 150 * j, "avg_sell_time_s": None,
                      "avg_buy_time_relative": 5.0 + 6 * j, "avg_sell_time_relative": 60.0 if vendidos else None,
                      "sold": vendidos if j == 0 else 0})
    return filas


def flujo_crudo():
    nodos = [{"column": c, "item_id": int(iid), "matches": 4000 - 300 * j, "wins": 2000,
              "adjusted_win_rate": 0.5 + 0.01 * j, "avg_net_worth_at_buy": 800 + 1500 * c}
             for c in range(4) for j, iid in enumerate(BARATOS[:4] + CAROS[:2])]
    aristas = [{"from_column": 0, "from_item_id": int(BARATOS[0]), "to_item_id": int(CAROS[0]),
                "matches": 900, "wins": 470, "losses": 430}]
    return {"nodes": nodos, "edges": aristas}


def curva(muestra=20000):
    return [{"game_time": t, "net_worth_avg": 10.4 * t, "samples": muestra if t < 2000 else 100}
            for t in range(180, 4300, 180)]


def wpa_filas(ventana):
    return [{"item_id": int(i), "bucket": 7, "wpa": 0.5 * (j + 1) - ventana, "wpa_low": 0, "wpa_high": 1,
             "standard_error": 0.4, "grade": "better" if j % 2 else "unclear", "purchases": 900,
             "effective_purchases": 800.0, "hero_wpa_raw": 1.0, "hero_weight": 0.6}
            for j, i in enumerate(BARATOS[:3])] + [
            {"item_id": int(BARATOS[0]), "bucket": 99, "wpa": 9.0, "wpa_low": 0, "wpa_high": 1,
             "standard_error": 1.0, "grade": "better", "purchases": 50, "effective_purchases": 50.0,
             "hero_wpa_raw": 9.0, "hero_weight": 0.1}]


class Falso:
    """Sustituye a Cliente: responde según el endpoint y recuerda las llamadas."""

    def __init__(self, partidas_por_franja):
        self.partidas, self.llamadas = partidas_por_franja, []

    def pedir(self, ruta, **p):
        self.llamadas.append((ruta, p))
        if ruta == "/v1/assets/heroes":
            return [HERO]
        if ruta == "/v1/analytics/hero-stats":
            franja = f"{p['min_average_badge']}-{p['max_average_badge']}" if "min_average_badge" in p else "todas"
            n = self.partidas.get(franja, 0)
            return [{"hero_id": 7, "matches": n, "wins": int(n * 0.51)}]
        if ruta == "/v1/analytics/item-stats":
            return [r for r in filas_items(vendidos=7000) if r["avg_buy_time_s"] < 300] \
                if p.get("max_bought_at_s") else filas_items(vendidos=7000)
        if ruta == "/v1/analytics/item-flow-stats":
            return flujo_crudo()
        if ruta == "/v1/analytics/player-performance-curve":
            return curva()
        if ruta == "/v1/analytics/hero-counter-stats":
            return [{"hero_id": 7, "enemy_hero_id": 1, "wins": 600, "matches_played": 1000},
                    {"hero_id": 7, "enemy_hero_id": 2, "wins": 5, "matches_played": 10},
                    {"hero_id": 7, "enemy_hero_id": 999, "wins": 600, "matches_played": 1000}]
        if ruta == "/v1/analytics/item-wpa-stats":
            return wpa_filas(p["min_bought_at_s"] // 600)
        raise AssertionError(ruta)


@pytest.fixture()
def corrida(monkeypatch):
    def hacer(partidas):
        falso = Falso(partidas)
        monkeypatch.setattr(CH.Cliente, "__init__", lambda self, **k: None)
        monkeypatch.setattr(CH.Cliente, "pedir", lambda self, ruta, **p: falso.pedir(ruta, **p))
        args = CH.argparse.Namespace(desde="2026-11-26", badge="51-76", min_partidas=D.MIN_PARTIDAS,
                                     offline=False)
        c = CH.Corrida(args, log=lambda *a: None)
        c.ids = {1, 2, 7}
        return c, falso
    return hacer


# ---------------------------------------------------------------- esquema y franja
def test_la_salida_cumple_el_esquema_y_el_legado_sigue_siendo_subconjunto(corrida):
    c, _ = corrida({"51-76": PARTIDAS})
    k, ind, _ = c.construir(HERO)
    assert D.validar(k) == []
    legado = json.loads((RAIZ / "data" / "conocimiento.json").read_text(encoding="utf-8"))
    assert set(legado) <= set(k)              # mismas claves que Abrams + `wpa`
    assert k["pares"] == [] and k["counters"] == {}
    assert k["matchup_base"] == {"1": 0.6}    # el de 10 partidas y el héroe 999 no entran
    assert ind["estado"] == "ok" and ind["partidas_base"] == PARTIDAS
    assert ind["con_wpa"] == 3 and ind["nodos_flujo"] > 0 and ind["aristas_flujo"] == 1


def test_con_pocas_partidas_se_ensancha_la_franja_y_queda_escrito(corrida):
    c, falso = corrida({"51-76": 5_000, "41-86": 25_000})
    k, ind, _ = c.construir(HERO)
    assert k["franja"]["badge"] == "41-86" and k["franja"]["ensanchada"] is True
    assert [x["badge"] for x in k["franja"]["intentos"]] == ["51-76", "41-86"]
    assert k["wpa"]["parametros"]["franja"] == "41-86"      # el WPA se pide en la misma franja
    assert ind["estado"] == "ensanchada" and any("ensanchada" in a for a in ind["alertas"])
    wpa = [p for r, p in falso.llamadas if r.endswith("item-wpa-stats")]
    assert len(wpa) == 4 and all(p["min_average_badge"] == 41 for p in wpa)


def test_sin_muestra_en_ninguna_franja_queda_datos_pobres(corrida):
    c, _ = corrida({"51-76": 3_000, "41-86": 6_000, "todas": 9_000})
    k, ind, _ = c.construir(HERO)
    assert k["franja"]["badge"] == "todas" and k["franja"]["suficiente"] is False
    assert ind["estado"] == "datos_pobres"


# ---------------------------------------------------------------- encogimiento y «conservado»
def test_el_lift_residual_se_encoge_con_m_sobre_m_mas_k():
    base = 0.5
    filas = filas_items()
    k = 600
    items, _ = C.construir_items(filas, CAT, base, min_items=50, k=k)
    chico = {**filas[0], "item_id": 1, "matches": 100, "wins": 70}
    grande = {**chico, "item_id": 2, "matches": 10_000, "wins": 7_000}
    it, _ = C.construir_items(filas + [chico, grande], CAT, base, min_items=50, k=k)
    # misma tasa de victoria (70 %): con 100 partidas se queda con 100/(100+k) del residual crudo
    assert abs(it["1"]["lift_residual"]) < abs(it["2"]["lift_residual"]) * 0.2
    assert it["1"]["lift"] == pytest.approx(it["2"]["lift"], abs=1e-4)


def test_lo_que_se_vende_no_cuenta_como_conservado(corrida):
    c, _ = corrida({"51-76": PARTIDAS})
    k, _, _ = c.construir(HERO)
    vendido = k["items"][BARATOS[0]]
    assert vendido["veces_vendido"] == 7000 and vendido["tasa_venta"] == pytest.approx(7000 / 12000, abs=1e-3)
    assert not D.conservado(vendido)
    assert D.conservado(k["items"][BARATOS[1]])
    assert all(0 <= v["tasa_venta"] <= 1 for v in k["items"].values())


# ---------------------------------------------------------------- piezas
def test_el_flujo_escala_sus_umbrales_a_la_muestra_del_heroe():
    datos = flujo_crudo()
    fijo = C.construir_flujo(CAT, {}, datos=datos)                    # 20 000 de piso: vacío
    escalado = C.construir_flujo(CAT, {}, datos=datos, partidas=PARTIDAS, minimo=20)
    assert all(not v for v in fijo["fases"].values()) and not fijo["siguiente"]
    assert any(escalado["fases"].values()) and escalado["siguiente"]


def test_wpa_toma_solo_las_filas_del_heroe_y_deja_none_donde_no_hay():
    resp = [wpa_filas(0), wpa_filas(1), [], wpa_filas(3)]
    it = D.indexar_wpa(resp, 7)
    assert set(it) == set(BARATOS[:3])
    fila = it[BARATOS[0]]
    assert len(fila) == 4 and fila[2] is None and fila[0]["n"] == 900
    assert set(fila[0]) == set(D.CLAVES_WPA_FILA) and fila[0]["hero_peso"] == 0.6


def test_apertura_maximo_tres_baratos_y_tempranos_sin_los_que_empeoran():
    base = 0.5
    temprano = [{"item_id": int(i), "wins": 1200, "matches": 3000, "avg_buy_time_s": 100.0 + 20 * j}
                for j, i in enumerate(BARATOS)]
    temprano.append({"item_id": int(CAROS[0]), "wins": 900, "matches": 2000, "avg_buy_time_s": 100.0})
    temprano.append({"item_id": int(BARATOS[0]), "wins": 1, "matches": 5, "avg_buy_time_s": 100.0})
    wpa0 = {BARATOS[j]: {"wpa": 1.0 + j, "se": 0.3, "n": 2000, "grade": "better", "hero_peso": 0.5}
            for j in range(5)}
    wpa0[BARATOS[4]]["grade"] = "clearly_worse"
    ids, detalle = D.elegir_apertura(temprano, CAT, PARTIDAS, wpa0, base)
    assert len(ids) == 3 and BARATOS[4] not in ids and CAROS[0] not in ids
    assert all(CAT[i]["costo"] <= 800 for i in ids)
    assert [d["compra_s"] for d in detalle] == sorted(d["compra_s"] for d in detalle)
    assert BARATOS[3] in ids      # el mejor WPA entre los permitidos (BARATOS[4] está vetado)


def test_economia_de_la_curva_y_sin_muestra_no_se_inventa():
    eco = D.derivar_economia(curva())
    assert eco["hitos_almas"] == [[600, 6240], [1500, 15600]]
    assert [n for n, _ in eco["fases"]] == ["EARLY", "MID", "LATE"]
    assert eco["ritmo_esperado_por_min"] == 620
    assert D.derivar_economia(curva(muestra=50)) is None


def test_clave_y_jugables():
    assert D.clave_de("Rat King") == "ratking" and D.clave_de("Mo & Krill") == "mokrill"
    assert D.indice_de("Lady Geist") == "lady_geist"
    sel = D.jugables([{"id": 2, "player_selectable": True, "disabled": False},
                      {"id": 1, "player_selectable": False, "disabled": True},
                      {"id": 3, "player_selectable": True, "disabled": True}])
    assert [h["id"] for h in sel] == [2]


# ---------------------------------------------------------------- --check
def _generar(tmp_path, monkeypatch, corrida):
    c, _ = corrida({"51-76": PARTIDAS})
    k, ind, (ap, det, eco, base, partidas, franja) = c.construir(HERO)
    sal, her = tmp_path / "conocimiento", tmp_path / "heroes"
    monkeypatch.setattr(CH, "SALIDA", sal)
    monkeypatch.setattr(CH, "HEROES_DIR", her)
    CH.escribir(sal / "7.json", k)
    CH.escribir_heroe(HERO, ap, det, eco, partidas, franja, "2026-11-26")
    CH.actualizar_indice({"7": ind})
    return sal, her, k


def test_check_acepta_lo_generado_y_falla_si_falta_una_clave(tmp_path, monkeypatch, corrida):
    sal, her, k = _generar(tmp_path, monkeypatch, corrida)
    msgs0 = []
    assert CH.chequear(log=msgs0.append) == 0, msgs0
    heroe = json.loads((her / "wraith.json").read_text(encoding="utf-8"))
    assert D.validar_heroe(heroe) == []
    del k["wpa"]
    CH.escribir(sal / "7.json", k)
    msgs = []
    assert CH.chequear(log=msgs.append) == 1
    assert any("wpa" in m for m in msgs)


def test_check_falla_con_un_wpa_mal_formado_y_con_indice_desfasado(tmp_path, monkeypatch, corrida):
    sal, _, k = _generar(tmp_path, monkeypatch, corrida)
    k["wpa"]["items"][BARATOS[0]][0]["grade"] = "genial"
    CH.escribir(sal / "7.json", k)
    assert CH.chequear(log=lambda *a: None) == 1
    k["wpa"]["items"][BARATOS[0]][0]["grade"] = "better"
    k["partidas_base"] += 1
    CH.escribir(sal / "7.json", k)
    assert CH.chequear(log=lambda *a: None) == 1


# ---------------------------------------------------------------- lo ya generado
GENERADOS = sorted(p for p in (RAIZ / "data" / "conocimiento").glob("*.json") if p.name != "indice.json")


@pytest.mark.skipif(not GENERADOS, reason="aún no se ha generado data/conocimiento/")
@pytest.mark.parametrize("ruta", GENERADOS, ids=lambda p: p.stem)
def test_cada_conocimiento_generado_tiene_todas_las_claves(ruta):
    k = json.loads(ruta.read_text(encoding="utf-8"))
    assert D.validar(k) == [], ruta.name
    assert str(k["hero_id"]) == ruta.stem
    assert any(D.conservado(v) for v in k["items"].values())


@pytest.mark.skipif(not GENERADOS, reason="aún no se ha generado data/conocimiento/")
def test_el_indice_cubre_los_archivos_y_cada_heroe_tiene_su_json():
    indice = json.loads((RAIZ / "data" / "conocimiento" / "indice.json").read_text(encoding="utf-8"))
    assert set(indice) == {p.stem for p in GENERADOS}
    for hid, e in indice.items():
        assert {"nombre", "clave", "archivo", "generado", "partidas_base", "franja", "items_medidos",
                "nodos_flujo", "aristas_flujo", "con_wpa", "estado"} <= set(e), hid
        h = json.loads((RAIZ / "data" / "heroes" / f"{e['clave']}.json").read_text(encoding="utf-8"))
        assert D.validar_heroe(h) == [], hid
        assert h["id"] == int(hid)
