"""Corredor del banco multi-héroe: cuenta bien cada invariante sembrada y no truena sin conocimiento."""
import gzip
import json
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ / "herramientas"))
sys.path.insert(0, str(RAIZ / "herramientas" / "banco"))
import banco_multi as bm  # noqa: E402
import construir_banco as cb  # noqa: E402

MUESTRA = RAIZ / "tests" / "datos" / "banco_muestra.jsonl.gz"


@pytest.fixture(scope="module")
def registros():
    with gzip.open(MUESTRA, "rt") as f:
        regs = [json.loads(l) for l in f]
    por = {}
    for r in regs:
        por.setdefault(r["hero_id"], []).append(r)
    return por


@pytest.fixture(scope="module")
def env():
    return bm.Entorno(str(RAIZ), motor=lambda *a, **k: {})


def bueno(estado, conoc, cat, cfg=None, vivo=True):
    """Resultado sin ninguna violación."""
    return {"recomendaciones": [{"id": "99001", "costo": 800}],
            "camino": [{"id": "99001", "estado": "ahora"}, {"id": "99002", "estado": "despues"}],
            "decision": {"accion": "AHORRAR", "item": {"id": "99001", "costo": 800}, "faltan": 100},
            "venta": None, "objetivo": {"faltan": 100}}


def sembrar(modo):
    def motor(estado, conoc, cat, cfg=None, vivo=True):
        r = bueno(estado, conoc, cat, cfg)
        poseido = str(estado.yo.items[0]) if estado.yo.items else "1"
        if modo == "i_poseida":
            r["recomendaciones"][0]["id"] = poseido
            r["camino"][0]["id"] = poseido
            r["decision"]["item"]["id"] = poseido
            r["camino"][0]["estado"] = "ahora"
        elif modo == "ii_tarjeta_vs_ahora":
            r["camino"][0]["id"] = "99777"
            r["decision"]["item"]["id"] = "99777"
        elif modo == "iii_camino_poseido":
            r["camino"][1]["estado"] = "tienes"
        elif modo == "iv_comprar_sin_oro":
            r["decision"] = {"accion": "COMPRAR", "item": {"id": "99001", "costo": estado.yo.oro + 1}}
        elif modo == "v_ahorrar_sin_faltante":
            r["decision"]["faltan"] = 0
        elif modo == "vi_sin_recomendacion":
            r["recomendaciones"] = []
            r["camino"] = []
            r["decision"] = {}
        elif modo == "vii_ahora_vs_decision":
            r["decision"]["item"]["id"] = "99888"
        elif modo == "viii_vender_sin_nombre":
            r["decision"] = {"accion": "VENDER", "item": {"id": "99001", "costo": 1}}
            r["venta"] = {}
        return r
    return motor


def _usar(env, motor):
    env.motor = motor
    return env


def test_motor_bueno_sin_violaciones(env, registros):
    res = bm.correr_heroe(_usar(env, bueno), 6, registros[6])
    assert res.excepciones == 0 and not res.viol
    assert res.n == len(registros[6])


@pytest.mark.parametrize("modo", list(bm.INVARIANTES))
def test_cada_invariante_se_cuenta_exacto(env, registros, modo):
    regs = registros[13]
    ac = bm.correr_heroe(_usar(env, sembrar(modo)), 13, regs)
    resumen = bm.resumen_heroe(ac)
    assert resumen["invariantes"][modo]["n"] == len(regs), (modo, dict(ac.viol))
    assert resumen["invariantes"][modo]["de"] == len(regs)
    ej = resumen["invariantes"][modo]["ejemplos"]
    assert len(ej) == 5 and "estado" in ej[0] and ej[0]["estado"]["yo"]["items"] is not None
    # la siembra es limpia: ninguna otra invariante se dispara
    esperado = {modo, "iii_camino_poseido"} if modo == "i_poseida" else {modo}  # el poseído también está en el camino
    assert set(ac.viol) == esperado, dict(ac.viol)


def test_excepcion_se_cuenta_y_no_corta(env, registros):
    def roto(*a, **k):
        raise RuntimeError("boom")
    ac = bm.correr_heroe(_usar(env, roto), 6, registros[6])
    assert ac.excepciones == len(registros[6])
    assert len(ac.ej_excepciones) == 5 and "boom" in ac.ej_excepciones[0]["error"]
    assert ac.ms == []


def test_heroes_sin_conocimiento_no_truenan_con_el_motor_real(registros):
    env = bm.Entorno(str(RAIZ))
    # cada héroe de la muestra con el motor real; el corredor nunca debe lanzar
    for h, regs in registros.items():
        ac = bm.correr_heroe(env, h, regs[:6])
        r = bm.resumen_heroe(ac)
        assert r["estados"] == 6 and r["excepciones"]["n"] == 0, (h, r["excepciones"])
        assert isinstance(r["conocimiento_propio"], bool)
        if not r["conocimiento_propio"]:
            assert r["rareza"]["de"] == 0


def test_acuerdo_estabilidad_y_atasco(env, registros):
    regs = registros[52]

    def clarividente(estado, conoc, cat, cfg=None, vivo=True):
        # acierta siempre: recomienda lo siguiente que compró el jugador (dt ≤ 180 s)
        for r in regs:
            if r["t"] == estado.t and r["items"] == [int(i) for i in estado.yo.items]:
                s = [x for x in r["siguiente"] if x["dt_s"] <= 180]
                if s:
                    return {"recomendaciones": [{"id": str(s[0]["item_id"]), "costo": 3200}],
                            "camino": [], "decision": {}, "venta": None}
        return {"recomendaciones": [{"id": "1", "costo": 100}], "camino": [], "decision": {}}
    ac = bm.correr_heroe(_usar(env, clarividente), 52, regs)
    k = ac.acuerdo["gano"][0] + ac.acuerdo["perdio"][0]
    n = ac.acuerdo["gano"][1] + ac.acuerdo["perdio"][1]
    con_sig = sum(1 for r in regs if any(x["dt_s"] <= 180 for x in r["siguiente"]))
    assert n == len(regs) and k == con_sig and k > 0

    # parpadeo: una recomendación que cambia en cada llamada
    cuenta = {"n": 0}

    def parpadea(estado, conoc, cat, cfg=None, vivo=True):
        cuenta["n"] += 1
        return {"recomendaciones": [{"id": str(cuenta["n"]), "costo": 100}], "camino": [], "decision": {}}
    ac = bm.correr_heroe(_usar(env, parpadea), 52, regs)
    pares = sum(1 for a, b in zip(regs, regs[1:])
                if (a["match_id"], a["cuenta"]) == (b["match_id"], b["cuenta"])
                and b["t"] == a["t"] + 60 and a["items"] == b["items"])
    assert ac.estab[1] == pares and ac.estab[0] == pares

    # atasco: barato (≤1600) con mucho oro/almas a partir del minuto 20
    elegibles = [r for r in regs if r["t"] >= 1200 and (r["oro"] >= 3200 or r["almas"] >= 12000)]
    base = [r for r in regs if r["t"] >= 1200]
    ac = bm.correr_heroe(_usar(env, parpadea), 52, regs)
    assert ac.atasco == [len(elegibles), len(base)]


def test_estadistica():
    lo, hi = bm.wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60
    assert bm.wilson(0, 0) == (None, None)
    d = bm.diff_newcombe(60, 100, 40, 100)
    assert d[0] < 0.2 < d[1]
    assert bm.entropia({"a": 1, "b": 1}) == pytest.approx(1.0)
    bs = bm.diff_bootstrap([(1, 2)] * 10, [(0, 2)] * 10)
    assert bs[0] > 0.3


def test_muestreo_conserva_pares(registros):
    regs = [r for r in registros[6]] * 1
    sub = bm.muestrear_ticks(regs, 20, 1)
    assert len(sub) <= 40 and sub == bm.muestrear_ticks(regs, 20, 1)


def test_reconstruccion_del_generador():
    # net worth interpolado, última foto de KDA e inventario con consumo de componentes
    assert cb.interpolar([180, 360], [1000, 3000], 270, (600, 5000)) == 2000
    assert cb.interpolar([180], [1000], 90, None) == 500
    assert cb.interpolar([180], [1000], 700, (600, 5000)) == 5000
    assert cb.ultimo_snapshot([180, 360], [1, 2], 359) == 1 and cb.ultimo_snapshot([180], [1], 100) == 0
    cat = {"10": {"costo": 800}, "20": {"costo": 3200}}
    fila = {"it": [10, 20, 555], "itg": [100, 300, 50], "its": [300, 0, 0]}
    ev = cb.eventos_tienda(fila, cat)
    assert [e[1] for e in ev] == [10, 20]            # 555 es una habilidad: fuera
    assert cb.inventario(ev, 200) == [10] and cb.inventario(ev, 300) == [20]
