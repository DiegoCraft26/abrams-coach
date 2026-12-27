"""Política de compra v2: una sola decisión, siempre un ítem, camino solo futuro.

Fija lo que Diego reportó jugando el 2026-12-06 y lo que el banco multi-héroe midió en
`master` (informes/lab/deadlock-coach-2026-12-06/BANCO-2026-12-06.md):

  · la tarjeta decía un ítem y el tile verde «ahora» del camino otro (495 de 8 800 estados);
  · el camino traía ítems que ya llevaba (86 de 8 800);
  · se quedaba pidiendo Healing Booster o botas teniendo oro para un 3 200;
  · tenía que decidir un ítem SIEMPRE;
  · la decisión no puede depender de `PYTHONHASHSEED` (el motor de master sí dependía).
"""
import copy
import json
import os
import subprocess
import sys

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach.motor_api import Motor  # noqa: E402

M = Motor()
ITEMS = M.conoc["items"]
ID = {d["nombre"]: i for i, d in ITEMS.items()}
ENEMIGOS = ["Vyper", "Yamato", "Drifter", "Lash", "Mo & Krill", "Nurse Harrow"]


def _estado(t, nombres, oro=None, almas=None, enemigos=ENEMIGOS, heroe="Abrams"):
    items = [ID[n] for n in nombres]
    gastado = sum(ITEMS[i]["costo"] for i in items)
    if almas is None:
        almas = gastado + (oro if oro is not None else 0)
    d = {"t": t, "yo": {"heroe": heroe, "almas": almas, "items": items,
                         "bajas": 3, "muertes": 3, "asistencias": 4},
         "enemigos": [{"heroe": h, "almas": int(almas * 0.95)} for h in enemigos],
         "aliados": [{"heroe": h, "almas": almas} for h in ("Bebop", "Seven", "Haze")],
         "fuente": "en_vivo", "confianza": 1.0}
    if oro is not None:
        d["yo"]["oro"] = oro
    return d


# partida 3 del 2026-12-06 (la que se atascó en botas y Healing Booster)
PARTIDA3 = ["Berserker", "Bullet Resist Shredder", "Healing Booster", "Point Blank",
            "Spirit Resilience", "Spirit Snatch"]


def _ahora(r):
    return [c for c in r["camino"] if c.get("estado") == "ahora"]


def _coherente(r, poseidos):
    """La tarjeta, el tile «ahora» y la decisión son el mismo ítem; el camino es futuro."""
    dec = r["decision"]
    assert dec.get("item"), "sin ítem"
    tarjeta = r["recomendaciones"][0]["id"]
    assert tarjeta == dec["item"]["id"], "la tarjeta no es el ítem de la decisión"
    ahora = _ahora(r)
    assert len(ahora) == 1 and ahora[0]["id"] == tarjeta, (
        f"el tile verde {[a['nombre'] for a in ahora]} ≠ la tarjeta {dec['item']['nombre']}")
    assert r["camino"][0]["id"] == tarjeta, "el primer tile no es la tarjeta"
    for c in r["camino"]:
        assert c.get("estado") != "tienes", f"el camino trae un tile `tienes`: {c['nombre']}"
        assert c["id"] not in poseidos, f"el camino recomienda lo que ya llevas: {c['nombre']}"
    ids = [c["id"] for c in r["camino"]]
    assert len(ids) == len(set(ids)), "el camino repite un ítem"


def _grilla():
    inventarios = [
        [], ["Close Quarters"], ["Close Quarters", "Restorative Shot"],
        ["Close Quarters", "Restorative Shot", "Bullet Resist Shredder", "Stalker"],
        PARTIDA3,
        PARTIDA3 + ["Enduring Speed", "Crushing Fists", "Superior Duration"],
    ]
    for t, inv in zip((60, 180, 300, 840, 1294, 2332), inventarios):
        for oro in (0, 500, 1500, 4000, 9000):
            yield t, inv, oro


def test_tarjeta_tile_y_decision_son_el_mismo_item():
    for t, inv, oro in _grilla():
        r = M.analizar_dict(_estado(t, inv, oro=oro))
        _coherente(r, {ID[n] for n in inv})


def test_el_motivo_y_la_accion_cuadran_con_el_oro():
    for t, inv, oro in _grilla():
        r = M.analizar_dict(_estado(t, inv, oro=oro))
        d = r["decision"]
        if d["accion"] == "COMPRAR":
            assert d["item"]["costo"] <= d["bolsillo"], (t, oro, d["item"], d["bolsillo"])
        if d["accion"] == "AHORRAR":
            assert d["faltan"] > 0 and d["eta_s"] >= 0


def test_con_oro_no_se_queda_en_botas_ni_healing_booster():
    """Los tres estados reales donde la app pedía Sprint Boots / Enduring Speed."""
    for t, oro in ((1246, 1277), (1264, 2388), (1294, 4077), (1330, 6000)):
        r = M.analizar_dict(_estado(t, PARTIDA3, oro=oro))
        d = r["decision"]
        nombre = d["item"]["nombre"]
        assert nombre not in ("Sprint Boots", "Enduring Speed", "Healing Booster"), (
            f"t={t} oro={oro}: pide {nombre}")
        if oro >= 3200:
            # con 3 200 en la mano no se recomienda una pieza chica: o es una de 3 200+
            # o es un componente que se absorbe en algo de 3 200+.
            objetivo = d["objetivo"]
            assert objetivo["costo_lista"] >= 3200, (
                f"t={t} oro={oro}: objetivo chico {objetivo['nombre']} ({objetivo['costo_lista']})")


def test_siempre_hay_un_item_desde_el_primer_minuto():
    for heroe in ("Abrams", "Haze", "Lady Geist", "Mo & Krill", "Violet", "Baba"):
        for t in (30, 120, 300, 700, 1500, 2300, 3000):
            for oro in (0, 800, 5000):
                r = M.analizar_dict(_estado(t, [], oro=oro, heroe=heroe))
                assert r["decision"].get("item"), (heroe, t, oro)
                assert r["recomendaciones"], (heroe, t, oro)


def test_con_el_inventario_lleno_sigue_habiendo_item_y_nombra_que_vender():
    lleno = []
    for slot in ("weapon", "vitality", "spirit"):
        lista = [i for i, d in ITEMS.items() if d.get("slot") == slot]
        lista.sort(key=lambda i: -(ITEMS[i].get("tasa_venta") or 0))
        lleno += lista[:4]
    r = M.analizar_dict({"t": 2000, "yo": {"heroe": "Abrams", "items": lleno, "almas": 60000,
                                          "oro": 6000},
                         "enemigos": [{"heroe": "Haze", "almas": 50000}], "aliados": []})
    d = r["decision"]
    assert d.get("item")
    if d["accion"] == "VENDER":
        assert r["venta"] and r["venta"]["nombre"] and r["venta"]["para"]
        assert str(r["venta"]["vender"]) in {str(i) for i in lleno}


def test_la_apertura_se_cierra_por_piezas_no_por_reloj():
    # con dos 800 puestos no se pide un tercero: a los 5 minutos toca juntar 1 600
    r = M.analizar_dict(_estado(300, ["Close Quarters", "Restorative Shot"], oro=700))
    assert r["decision"]["item"]["costo_lista"] >= 1600
    # con uno solo, sí se abre
    r = M.analizar_dict(_estado(180, ["Close Quarters"], oro=900))
    assert r["decision"]["item"]["costo_lista"] <= 800


def test_nada_raro_sin_contexto():
    """La popularidad conservada mínima (`pick_min`) se respeta salvo contexto o WPA claro."""
    idx = M.conoc["_idx"]
    for t, inv, oro in _grilla():
        r = M.analizar_dict(_estado(t, inv, oro=oro, enemigos=[]))
        rec = r["recomendaciones"][0]
        assert idx["pick"].get(rec["id"], 0) >= 0.02 or rec.get("razones"), rec["nombre"]


def test_la_misma_consulta_dos_veces_da_lo_mismo_y_el_objetivo_se_mantiene():
    m = Motor()
    est = _estado(1294, PARTIDA3, oro=2000)
    a = m.analizar_dict(est)["decision"]["target"]
    b = m.analizar_dict(est)["decision"]["target"]
    assert a == b
    # unos segundos después, con el mismo inventario, sigue el mismo objetivo
    est2 = _estado(1304, PARTIDA3, oro=2100)
    assert m.analizar_dict(est2)["decision"]["target"] == a


def test_la_decision_no_depende_de_pythonhashseed():
    """master dependía del orden de iteración de sets (71 vs 73 violaciones entre corridas)."""
    codigo = (
        "import sys, json; sys.path.insert(0, %r)\n"
        "from coach.motor_api import Motor\n"
        "m = Motor(); K = m.conoc['items']; ID = {d['nombre']: i for i, d in K.items()}\n"
        "out = []\n"
        "for t, inv, oro in ((1294, %r, 2000), (700, ['Close Quarters','Restorative Shot'], 1500),\n"
        "                    (2332, %r, 9000), (60, [], 800)):\n"
        "    its = [ID[n] for n in inv]\n"
        "    d = {'t': t, 'yo': {'heroe': 'Abrams', 'items': its, 'oro': oro,\n"
        "         'almas': sum(K[i]['costo'] for i in its) + oro},\n"
        "         'enemigos': [{'heroe': 'Haze', 'almas': 9000}], 'aliados': []}\n"
        "    r = m.analizar_dict(d)\n"
        "    out.append([x['id'] for x in r['recomendaciones']] + [c['id'] for c in r['camino']])\n"
        "print(json.dumps(out))\n"
    ) % (RAIZ, PARTIDA3, PARTIDA3 + ["Enduring Speed", "Crushing Fists", "Superior Duration"])
    salidas = set()
    for semilla in ("1", "7", "123"):
        env = {**os.environ, "PYTHONHASHSEED": semilla}
        r = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                           env=env, timeout=120)
        assert r.returncode == 0, r.stderr[-400:]
        salidas.add(r.stdout.strip())
    assert len(salidas) == 1, "la recomendación cambia con PYTHONHASHSEED"


# ---------------------------------------------------------------- vender para pagar
def _escenario_venta():
    """Los 12 huecos llenos y un ítem de 1 600 que arrasa en el puntaje (lift forzado)."""
    conoc = copy.deepcopy(M.conoc)
    cat = M.cat
    from coach import motor
    sellables = {slot: sorted(
        (i for i, d in ITEMS.items()
         if d.get("slot") == slot and 1600 <= (d.get("costo") or 0) <= 3200
         and not motor.componentes_de([i])),
        key=lambda i: -(ITEMS[i].get("tasa_venta") or 0))
        for slot in ("weapon", "vitality", "spirit")}
    inventario = []
    for lista in sellables.values():
        inventario += lista[:4]
    candidatos = [i for i, d in ITEMS.items()
                  if (d.get("costo") or 0) == 1600 and i not in inventario
                  and (cat.get(i) or {}).get("comprable", True)
                  and (conoc["_idx"]["pick"].get(i, 0) >= 0.05)]
    return conoc, inventario, candidatos


def test_vender_para_pagar_ordena_vender_cuando_la_venta_alcanza():
    from coach import motor
    conoc, inventario, candidatos = _escenario_venta()
    if len(inventario) < 12 or not candidatos:
        pytest.skip("el conocimiento actual no da un inventario de 12 ítems de 1 600 vendibles")
    # el ítem forzado: de un slot que ya está lleno y que no absorbe nada de lo que llevas
    from coach.decision import camino as camino_mod
    comp = motor.componentes_de(inventario)
    objetivo = next((i for i in candidatos if i not in comp
                     and not (motor.componentes_de([i]) & set(inventario))
                     and camino_mod._elegible(conoc, {"id": i, "costo": 1600}, 2000, False)),
                    None)
    if objetivo is None:
        pytest.skip("sin ítem candidato libre de componentes")
    conoc["items"][objetivo]["lift_residual"] = 0.60        # 60 pp: domina cualquier término
    gastado = sum(ITEMS[i]["costo"] for i in inventario)
    est = {"t": 2000, "yo": {"heroe": "Abrams", "items": inventario, "oro": 600,
                             "almas": gastado + 600},
           "enemigos": [{"heroe": "Haze", "almas": gastado}], "aliados": []}
    from coach.estado import Estado
    r = motor.recomendar(Estado.desde_dict(est), conoc, M.cat, motor.CFG_DEFECTO)
    d = r["decision"]
    assert d["item"]["id"] == objetivo
    assert d["accion"] == "VENDER", d
    v = r["venta"]
    assert v and v["para_pagar"] and v["nombre"] and v["comprar"] == objetivo
    assert 600 + d["devuelve"] >= d["item"]["costo"]
    assert "vende" in d["motivo"].lower()
    assert r["camino"][0].get("vende") == v["nombre"]


# ------------------------------------------------------------ P1 (auditoría 2026-12-09)
FIXTURE_151347617 = os.path.join(RAIZ, "tests", "fixtures", "estado_ultimo_151347617.json")


def _estado_151347617():
    """Estado publicado en 151347617 (t 1557.4): oro 2 499, almas planas en 26 499."""
    with open(FIXTURE_151347617, encoding="utf-8") as f:
        d = json.load(f)["datos"]
    yo = {"heroe": d["heroe"], "almas": d["almas"], "oro": d["oro"],
          "items": [x["id"] for x in d["inventario"]]}
    return {"t": d["t"], "yo": yo, "enemigos": d["enemigos"], "aliados": d["aliados"],
            "historial": d["historial"], "fuente": d["fuente"],
            "confianza": d["confianza"], "notas": d["notas"]}


def test_pasado_el_ultimo_hito_la_tasa_no_cae_al_piso():
    """Los hitos acaban en t=1500: la pendiente daba 0 y el ETA usaba 4 almas/s."""
    from coach.decision import camino as camino_mod, heroe as heroes
    h = heroes.cargar("abrams")
    antes = camino_mod.tasa_almas(M.conoc, h, 1440)
    for t in (1500, 1557.4, 2200, 3000):
        tasa = camino_mod.tasa_almas(M.conoc, h, t)
        assert tasa > 10, f"t={t}: tasa {tasa} (el piso es 4.0)"
        assert abs(tasa - antes) < 1e-6, "pasado el último hito se usa la pendiente del último tramo"


def test_151347617_no_recomienda_debuff_reducer_por_la_tasa_piso():
    """Auditoría 2026-12-09 §0: sin tasa medida (almas planas) y t>1500 el ETA con 4/s
    hundía a Berserker/Spellbreaker y ganaba Debuff Reducer (1 600)."""
    r = M.analizar_dict(_estado_151347617())
    item = r["decision"]["item"]
    assert item["nombre"] != "Debuff Reducer", r["decision"]
    assert item["costo"] > 1600, r["decision"]


# ------------------------------------------------------------ P3 (auditoría 2026-12-09)
def _estado_151322366(t, almas, oro):
    """151322366, min 9: solo Restorative Shot + Lifestrike y el bolsillo lleno."""
    ids = {v.get("nombre"): k for k, v in M.conoc["items"].items()}
    return {"t": t, "yo": {"heroe": "Abrams", "almas": almas, "oro": oro,
                           "items": [ids["Restorative Shot"], ids["Lifestrike"]]},
            "aliados": [{"almas": almas}],
            "enemigos": [{"heroe": h, "almas": almas} for h in ("haze", "seven", "lash")],
            "confianza": 1.0}


def test_151322366_con_oro_para_un_core_no_fuerza_la_apertura():
    """Con 3 364-3 760 de oro a los 9 min pedía Close Quarters (800): la rampa de
    apertura castigaba −4.45 pts a todo lo que no fuera apertura sin mirar el bolsillo."""
    for t, almas, oro in ((536, 7364, 3364), (542, 7436, 3436), (572, 7760, 3760)):
        item = M.analizar_dict(_estado_151322366(t, almas, oro))["decision"]["item"]
        assert item["nombre"] != "Close Quarters", (t, oro, item)
        assert item["costo"] > 800, (t, oro, item)


def test_sin_oro_para_un_core_la_apertura_sigue_mandando():
    """Control: el mismo minuto con 1 436 de oro sigue pidiendo la pieza de apertura."""
    item = M.analizar_dict(_estado_151322366(542, 5436, 1436))["decision"]["item"]
    assert item["costo"] <= 800, item
