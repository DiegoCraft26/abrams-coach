"""Estados de demostración del panel, sin servidor ni red.

Parten de una foto real del simulador (`demo_estado.json`) y la retocan para cubrir los
casos que hay que ver bien a cualquier ancho: AHORRAR, COMPRAR, VENDER, componente,
riesgo alto, nombre larguísimo, sin datos y camino vacío. Los usan las pruebas de ancho y
`herramientas/capturar_ui.py --estado`.
"""
import copy
import json
import os

RUTA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "demo_estado.json")

NOMBRES = ("ahorrar", "comprar", "vender", "componente", "riesgo-alto", "largo",
           "tienes", "vacio", "sin-datos", "sin-camino")

RIESGO_ALTO = {"muertes": 9, "participacion": 0.21, "muertes_meta": 6, "part_meta": 0.4,
               "cruza_muertes": True, "bajo_participacion": True,
               "contexto": "≤6 muertes: 76.9 % vs 36.2 % · ≥0.40: 70.9 % vs 12.8 % (n=3 538)"}


def base():
    with open(RUTA, encoding="utf-8") as f:
        return json.load(f)


def _poner_accion(d, accion, **extra):
    d["decision"]["accion"] = accion
    d["decision"].update(extra)


def estado_demo(nombre="ahorrar"):
    """Estado listo para `Panel`; `None` para «sin datos» (servidor caído)."""
    if nombre == "sin-datos":
        return None
    d = base()
    if nombre == "vacio":
        d.update({"listo": False, "mensaje": "esperando partida", "recomendaciones": [],
                  "camino": [], "plan": [], "objetivo": None, "inventario": [],
                  "enemigos": [], "aliados": [], "historial": []})
        return d
    if nombre in ("comprar", "riesgo-alto", "componente"):
        d["oro"] = 2400
        d["recomendaciones"][0]["alcanza"] = True
        # las razones de AHORRAR dicen «faltan N almas»: con oro suficiente no aplican
        d["recomendaciones"][0]["razones"] = d["recomendaciones"][0]["razones"][1:]
        d["decision"]["motivo"] = d["recomendaciones"][0]["razones"][0]
        _poner_accion(d, "COMPRAR", faltan=0, eta_s=0)
    if nombre == "componente":
        d["decision"]["modo"] = "componente"
        item = d["recomendaciones"][0]
        item["nombre"], item["costo"] = "Extra Charge", 800
        d["decision"]["item"].update(nombre="Extra Charge", costo=800, costo_lista=800)
        d["camino"][0].update(nombre="Extra Charge", costo=800, etapa="componente")
        d["camino"][1]["para"] = "Slowing Hex"
    if nombre == "riesgo-alto":
        d["riesgo"] = dict(RIESGO_ALTO)
        d["amenazas"]["peor"].update(nivel="critico", evitar_solo=True)
    if nombre == "vender":
        _poner_accion(d, "VENDER", faltan=0)
        d["venta"] = {"vender": d["inventario"][0]["id"], "nombre": "Restorative Shot",
                      "slot": "arma", "comprar": d["recomendaciones"][0]["id"],
                      "se_vende": 4, "motivo": "el slot de arma está lleno",
                      "ganancia_pp": 1.4}
        d["riesgo"] = {**RIESGO_ALTO, "muertes": 4, "participacion": 0.55,
                       "cruza_muertes": False, "bajo_participacion": False}
    if nombre == "largo":
        nombre_largo = "Superior Cooldown Reducing Bullet Resist Shredder"
        d["recomendaciones"][0]["nombre"] = nombre_largo
        d["camino"][0]["nombre"] = nombre_largo
        d["decision"]["item"]["nombre"] = nombre_largo
        d["riesgo"] = dict(RIESGO_ALTO, muertes=7, participacion=0.31)
    if nombre == "tienes":
        d["camino"].insert(0, {**d["camino"][1], "estado": "tienes"})
    if nombre == "sin-camino":
        d["camino"], d["plan"], d["objetivo"] = [], [], None
    return d
