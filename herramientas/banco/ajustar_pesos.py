#!/usr/bin/env python3
"""Ajusta los pesos del puntaje v2 imitando lo que compra quien gana (logit condicional).

Cada estado del banco multi-héroe es una elección: el jugador tenía unas 100 compras
posibles y compró una (la primera de `siguiente`, en ≤ 180 s). El puntaje v2 es lineal en
sus características crudas (`politica.combinar`), así que ajustar sus pesos es un logit
condicional: P(compra i | estado) = softmax(w · x_i). Se maximiza la verosimilitud de lo
que compraron las partidas GANADAS, con una penalización L2 hacia los pesos por defecto
(para que nadie cambie de signo ni se vaya a un extremo por ruido) y pesos ≥ 0.

Qué NO es: no demuestra que imitar a quien gana gane más (quien gana compra distinto
porque va ganando) ni es causal; es la mejor política de partida que se puede medir con
miles de compras reales por héroe. La validación va aparte, en las partidas que no se
usaron para ajustar (`--mitad`), con `herramientas/banco_multi.py --cfg`.

Uso:
    python3 herramientas/banco/ajustar_pesos.py --banco DIR --mitad 0 --salida pesos.json
    python3 herramientas/banco_multi.py --banco DIR --mitad 1 --cfg "$(cat pesos.json)"

El candidato del Issue #6 (`pesos_candidato_2026-12-21.json`, NO adoptado) sale de:
    python3 herramientas/banco/ajustar_pesos.py --banco DIR --mitad 0 --l2 0.2 \\
        --fijos wpa,lift,counter,eta
Un peso ajustable que parte de 0 es una característica nueva y la L2 no lo penaliza.
`--fijos` no se ajustan: el WPA y el lift son evidencia de valor (imitar compras con poca
L2 lleva el WPA a 0) y `eta` es una decisión de producto.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "herramientas"))

# (peso, signo, característica): el puntaje suma signo × peso × característica.
AJUSTABLES = [
    ("wpa", +1, "wpa"), ("lift", +1, "lift"), ("pop", +1, "pop"), ("cadena", +1, "cadena"),
    ("pareja", +1, "pareja"), ("counter", +1, "counter"), ("absorbe", +1, "absorbe"),
    ("balance", +1, "balance"), ("bonus_cat", +1, "bonus_cat"), ("uso", +1, "uso"),
    ("nw_tarde", -1, "nw_tarde"), ("nw_pronto", -1, "nw_pronto"), ("slot", -1, "slot"),
    ("presupuesto", -1, "presupuesto"), ("venta", -1, "venta"),
    ("pop_lin", +1, "pop_lin"), ("completa", +1, "completa"),
]
VENTANA_S = 180


def cargar_estados(banco, por_heroe, mitad, solo_ganadas, semilla):
    import banco_multi as B
    ganadas = []
    for hid in B.heroes_en(banco):
        regs = B.leer_heroe(banco, hid)
        regs = [r for r in regs if mitad < 0 or (int(r["match_id"]) % 2) == mitad]
        regs = [r for r in regs if r["t"] >= 240 and r["siguiente"]
                and r["siguiente"][0]["dt_s"] <= VENTANA_S]
        if solo_ganadas:
            regs = [r for r in regs if r["gano"]]
        ganadas.append((hid, B.muestrear_ticks(regs, por_heroe, semilla)))
    return ganadas


def matriz(env, ganadas, log):
    """X (filas × K), `grupo` (inicio de cada estado), `etiqueta` (fila elegida)."""
    from coach.decision import amenazas as amenazas_mod, perfil as perfil_mod, politica
    from coach.decision import heroe as heroes
    from coach import motor
    import banco_multi as B
    filas, grupos, etiquetas, meta = [], [], [], []
    n_estado = n_sin = 0
    for hid, regs in ganadas:
        conoc, _ = env.cargar_conocimiento(hid)
        h = heroes.cargar(hid)
        for reg in regs:
            d = B.estado_dict(reg, env, [])
            e = env.Estado.desde_dict(d)
            amen = amenazas_mod.evaluar(e)
            econ = motor.economia(e)
            t_ef = (int(max(0.0, float(e.t))) // 10) * 10.0
            perfil = perfil_mod.calcular(e, econ, amen, t_ef=t_ef,
                                         poseidos={str(i) for i in e.yo.items})
            ctx, poseidos, t, t_ef, nw, bolsillo, tasa = politica.preparar(
                e, conoc, env.cat, motor.CFG_DEFECTO, h, amen["lista"], perfil, None)
            rows = politica.puntuar(ctx, conoc, env.cat, poseidos, t_ef, nw, bolsillo, tasa,
                                    permisivo=3)
            ids = [r["id"] for r in rows]
            etiqueta = str(reg["siguiente"][0]["item_id"])
            n_estado += 1
            if etiqueta not in ids or len(rows) < 2:
                n_sin += 1
                continue
            grupos.append(len(filas))
            etiquetas.append(len(filas) + ids.index(etiqueta))
            for r in rows:
                f = r["feat"]
                v = [sg * f[c] for _, sg, c in AJUSTABLES] + [-float(r["eta_s"]), f["ctx"]]
                filas.append(v)
            meta.append((hid, reg["match_id"], reg["gano"]))
        log(f"  {hid}: {len(regs)} estados")
    log(f"estados {n_estado} · sin la compra real entre los candidatos {n_sin} "
        f"({100 * n_sin / max(1, n_estado):.1f} %) · usables {len(grupos)}")
    X = np.asarray(filas, dtype=np.float64)
    return X, np.asarray(grupos), np.asarray(etiquetas), meta


def _por_grupo(X, grupos, w):
    """Log-verosimilitud y gradiente de softmax por grupo, vectorizado."""
    z = X @ w
    n = len(z)
    fin = np.append(grupos[1:], n)
    zmax = np.maximum.reduceat(z, grupos)
    e = np.exp(z - np.repeat(zmax, fin - grupos))
    suma = np.add.reduceat(e, grupos)
    p = e / np.repeat(suma, fin - grupos)
    return z, zmax, suma, p


def ajustar(X, grupos, etiqueta, w0, escala, l2, iteraciones, lr=0.03, fijos=()):
    """Adam sobre −log-verosimilitud + L2 hacia w0, con w ≥ 0 en los pesos ajustables.
    Un peso ajustable con w0 = 0 es nuevo y no se penaliza; `fijos` (índices) no se mueven."""
    K = X.shape[1]
    w = w0.copy()
    penaliza = np.ones(K)
    penaliza[:len(AJUSTABLES)] = w0[:len(AJUSTABLES)] != 0
    fijos = list(fijos)
    m = np.zeros(K)
    v = np.zeros(K)
    N = len(grupos)
    xe = X[etiqueta]
    historia = []
    for it in range(1, iteraciones + 1):
        z, zmax, suma, p = _por_grupo(X, grupos, w)
        ll = float(np.sum(z[etiqueta] - zmax - np.log(suma)))
        esperado = np.add.reduceat(p[:, None] * X, grupos, axis=0)
        grad = (xe - esperado).sum(axis=0) / N          # d(ll)/dw por estado
        grad -= penaliza * l2 * (w - w0) / escala ** 2
        # ascenso (Adam)
        m = 0.9 * m + 0.1 * grad
        v = 0.999 * v + 0.001 * grad ** 2
        mh, vh = m / (1 - 0.9 ** it), v / (1 - 0.999 ** it)
        w = w + lr * mh / (np.sqrt(vh) + 1e-8)
        w[:len(AJUSTABLES)] = np.maximum(w[:len(AJUSTABLES)], 0.0)   # signos fijos
        w[-2] = max(w[-2], 0.0)                                       # eta
        w[-1] = 1.0                                                   # ctx fijo
        w[fijos] = w0[fijos]
        if it % 50 == 0:
            historia.append((it, ll / N))
    return w, historia


def metricas(X, grupos, etiqueta, w):
    z, zmax, suma, p = _por_grupo(X, grupos, w)
    N = len(grupos)
    ll = float(np.sum(z[etiqueta] - zmax - np.log(suma))) / N
    fin = np.append(grupos[1:], len(z))
    top1 = top3 = 0
    for g, f, e in zip(grupos, fin, etiqueta):
        orden = np.argsort(-z[g:f])
        pos = int(np.where(orden == (e - g))[0][0])
        top1 += pos == 0
        top3 += pos < 3
    return {"ll_por_estado": round(ll, 4), "top1": round(100 * top1 / N, 2),
            "top3": round(100 * top3 / N, 2), "estados": N}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--banco", required=True)
    ap.add_argument("--por-heroe", type=int, default=120)
    ap.add_argument("--mitad", type=int, default=0, help="0/1: partidas con match_id par/impar; -1 todas")
    ap.add_argument("--incluir-perdidas", action="store_true")
    ap.add_argument("--l2", type=float, default=2.0)
    ap.add_argument("--iter", type=int, default=400)
    ap.add_argument("--semilla", type=int, default=7)
    ap.add_argument("--fijos", default="", help="pesos que no se ajustan, separados por comas")
    ap.add_argument("--salida", default=None)
    a = ap.parse_args(argv)
    log = lambda s: print(s, file=sys.stderr, flush=True)

    import banco_multi as B
    from coach.decision import politica
    env = B.Entorno(RAIZ)
    t0 = time.time()
    ganadas = cargar_estados(a.banco, a.por_heroe, a.mitad, not a.incluir_perdidas, a.semilla)
    X, grupos, etiqueta, meta = matriz(env, ganadas, log)
    log(f"matriz {X.shape} en {time.time() - t0:.0f} s")

    P = politica.PESOS
    nombres = [n for n, _, _ in AJUSTABLES] + ["eta", "ctx"]
    w0 = np.array([P[n] for n, _, _ in AJUSTABLES] + [P["eta"], 1.0])
    escala = np.maximum(np.abs(w0), 0.1)
    fijos = [nombres.index(n.strip()) for n in a.fijos.split(",") if n.strip()]

    # partir en dos para medir el sobreajuste (por partida, no por estado)
    pares = np.array([(hash((h, m)) & 1) for h, m, _ in meta])
    ent = np.where(pares == 0)[0]
    val = np.where(pares == 1)[0]

    def sub(idx):
        # reconstruye X/grupos/etiqueta solo con esos estados
        fin = np.append(grupos[1:], len(X))
        filas, gs, es = [], [], []
        for i in idx:
            gs.append(len(filas))
            es.append(len(filas) + etiqueta[i] - grupos[i])
            filas.extend(range(grupos[i], fin[i]))
        return X[np.asarray(filas)], np.asarray(gs), np.asarray(es)

    Xe, ge, ee = sub(ent)
    Xv, gv, ev = sub(val)
    log(f"ajuste en {len(ent)} estados · validación interna en {len(val)}")
    antes_e, antes_v = metricas(Xe, ge, ee, w0), metricas(Xv, gv, ev, w0)
    w, hist = ajustar(Xe, ge, ee, w0, escala, a.l2, a.iter, fijos=fijos)
    despues_e, despues_v = metricas(Xe, ge, ee, w), metricas(Xv, gv, ev, w)
    # con todo: el ajuste final usa todos los estados
    wf, _ = ajustar(X, grupos, etiqueta, w0, escala, a.l2, a.iter, fijos=fijos)
    log("pesos (por defecto → ajustado en la mitad → ajustado en todo):")
    for n, a0, a1, a2 in zip(nombres, w0, w, wf):
        log(f"  {n:12s} {a0:7.3f} → {a1:7.3f} → {a2:7.3f}")
    log(f"entrenamiento  antes {antes_e}  después {despues_e}")
    log(f"validación     antes {antes_v}  después {despues_v}")
    salida = {"pesos_v2": {n: round(float(x), 4) for n, x in zip(nombres, wf)
                           if n not in ("ctx",)},
              "_meta": {"estados": len(grupos), "mitad": a.mitad, "l2": a.l2,
                        "fijos": a.fijos,
                        "validacion_interna": {"antes": antes_v, "despues": despues_v}}}
    salida["pesos_v2"]["eta"] = round(float(wf[-2]), 4)
    if a.salida:
        with open(a.salida, "w", encoding="utf-8") as f:
            json.dump(salida, f, ensure_ascii=False, indent=1)
    print(json.dumps({"pesos_v2": salida["pesos_v2"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
