"""Pesos de la política v2 (Issue #6): señales nuevas, vuelta atrás y herramientas."""
import json
import os
import sys

import numpy as np

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(RAIZ, "herramientas"))
sys.path.insert(0, os.path.join(RAIZ, "herramientas", "banco"))

import ajustar_pesos as A  # noqa: E402
import comparar as C  # noqa: E402
from coach.decision import politica  # noqa: E402

CANDIDATO = os.path.join(RAIZ, "herramientas", "banco", "pesos_candidato_2026-12-21.json")


def _feat(**extra):
    f = {c: 0.0 for _, _, c in A.AJUSTABLES}
    f.update({"ctx": 0.0, "apertura": 0.0, "recuperacion": 0.0})
    f.update(extra)
    return f


def test_senales_nuevas_apagadas_por_defecto():
    P = politica.pesos(None)
    assert P["pop_lin"] == 0 and P["completa"] == 0
    base = politica.combinar(P, _feat())[0]
    assert politica.combinar(P, _feat(pop_lin=0.5, completa=1.0))[0] == base


def test_candidato_se_puede_activar_por_cfg():
    with open(CANDIDATO, encoding="utf-8") as f:
        cfg = json.load(f)
    assert set(cfg["pesos_v2"]) <= set(politica.PESOS)
    P = politica.pesos(cfg)
    _, d = politica.combinar(P, _feat(pop_lin=0.5, completa=1.0))
    assert d["pop_lin"] > 0 and d["completa"] > 0
    for k in ("wpa", "lift", "counter", "eta"):
        assert P[k] == politica.PESOS[k]


def test_ajuste_respeta_fijos_y_no_penaliza_lo_nuevo():
    K = len(A.AJUSTABLES) + 2
    rng = np.random.default_rng(1)
    X = rng.normal(size=(300, K))
    i_nuevo = [n for n, _, _ in A.AJUSTABLES].index("pop_lin")
    grupos = np.arange(0, 300, 3)
    etiqueta = np.array([g + int(np.argmax(X[g:g + 3, i_nuevo])) for g in grupos])
    w0 = np.ones(K)
    w0[i_nuevo] = 0.0
    w, _ = A.ajustar(X, grupos, etiqueta, w0, np.maximum(w0, 0.1), 2.0, 200, fijos=[0])
    assert w[0] == w0[0]
    assert w[i_nuevo] > 1.0          # con l2=2 y escala 0.1, penalizado no pasaría de ~0


def test_comparador_pareado():
    a = {m: {"kg": 1, "ng": 10, "kp": 1, "np": 10} for m in range(30)}
    b = {m: {"kg": 3, "ng": 10, "kp": 2, "np": 10} for m in range(30)}
    res = C.diferencias(a, b, reps=100)
    assert res["acuerdo_gana"] == (20.0, [20.0, 20.0])
    assert res["acuerdo_pierde"][0] == 10.0
    assert res["gana_menos_pierde"][0] == 10.0
    assert C.diferencias(a, a, reps=50)["acuerdo_gana"] == (0.0, [0.0, 0.0])
