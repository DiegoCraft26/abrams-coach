"""Ventas según el camino (feedback de Diego, 2026-12-06).

«Debería sugerir ventas siempre considerando el path por si es necesario.»

Con v1.2.0 el panel solo nombraba qué vender cuando la compra de ahora ya se pagaba (o en
la lista de «lo más flojo»), y no sabía nada del resto del camino: con los 12 huecos llenos
y tres pasos de espíritu por delante, no decía cuáles piezas iban a sobrar. Lo que fija
esta suite:

1. cada paso del camino cuyo slot está lleno trae una venta con nombre y con el paso para
   el que es (`para`), aunque aún no toque pagarlo (nivel «luego»);
2. nunca se vende lo que el propio camino compra, ni lo que un paso posterior mejora;
3. el tile del paso lleva `vende` y coincide con la lista `ventas`;
4. si el slot tiene hueco no se inventa ninguna venta para ese paso.

El inventario es el real de la partida del 2026-12-06 (Abrams, min 44, 12 huecos).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coach.motor_api import Motor  # noqa: E402

M = Motor()
ITEMS = M.conoc["items"]
# Inventario real (min 44): 4 de vitalidad, 3 de arma, 4 de espíritu + 1 de vitalidad.
INV = ["2163598980", "2481177645", "1252627263", "2717651715", "1955841979",
       "800008313", "1371725689", "915014646", "2417568017", "1414319208",
       "2407781327", "3005970438"]


def _estado(items, oro, t=2400):
    patrimonio = 60000
    return {"t": t, "yo": {"heroe": "Abrams", "almas": patrimonio, "oro": oro,
                           "items": list(items)},
            "aliados": [{"almas": patrimonio}],
            "enemigos": [{"heroe": h, "almas": patrimonio} for h in ("haze", "lash", "seven")],
            "confianza": 1.0}


def _corridas():
    for items in (INV, INV[:-1], INV[:-2]):
        for oro in (300, 2500, 9000):
            yield items, oro, M.analizar_dict(_estado(items, oro))


def test_las_ventas_son_de_lo_que_llevas_y_no_del_camino():
    for items, oro, r in _corridas():
        camino = {c["id"] for c in r["camino"]}
        for v in r["ventas"]:
            assert v["id"] in set(items), f"vende algo que no lleva: {v['nombre']}"
            assert v["id"] not in camino, f"vende lo que el camino compra: {v['nombre']}"
        if r.get("venta"):
            assert r["venta"]["vender"] not in camino


def test_el_tile_lleva_la_venta_y_coincide_con_la_lista():
    for items, oro, r in _corridas():
        por_para = {v["para_id"]: v for v in r["ventas"] if v.get("para_id")}
        for c in r["camino"]:
            if c.get("vende"):
                assert c["id"] in por_para, f"tile con venta sin entrada: {c['nombre']}"
                assert por_para[c["id"]]["id"] == c["vende_id"]
                assert por_para[c["id"]]["nombre"] == c["vende"]


def test_cada_venta_del_camino_dice_para_que_paso_es():
    visto = 0
    for items, oro, r in _corridas():
        pasos = {c["id"] for c in r["camino"]}
        for v in r["ventas"]:
            if v.get("para_id"):
                visto += 1
                assert v["para_id"] in pasos and v["para"]
                assert v["nivel"] in ("ahora", "luego")
                assert v["paso"] >= 0 and v["motivo"]
    assert visto, "con el inventario lleno el camino no pidió soltar nada"


def test_con_slot_libre_no_hay_venta_para_ese_paso():
    # Sin ítems: nada que soltar para ningún paso.
    r = M.analizar_dict(_estado([], 9000, t=900))
    assert not [v for v in r["ventas"] if v.get("para_id")]


def test_una_sola_venta_ahora_por_orden_de_vender():
    for items, oro, r in _corridas():
        ahora = [v for v in r["ventas"] if v["nivel"] == "ahora" and v.get("para_id")]
        assert len(ahora) <= 1
        if r["decision"]["accion"] == "VENDER":
            assert r["venta"] and r["venta"]["vender"] in {v["id"] for v in r["ventas"]}
