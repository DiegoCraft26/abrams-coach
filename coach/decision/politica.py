"""Política de compra v2: una sola decisión, un solo objetivo, siempre un ítem.

Por qué existe (reportado jugando el 2026-12-06):

  · La tarjeta decía «Sprint Boots 800» mientras el tile verde del camino decía «Enduring
    Speed 1 600»: eran dos sistemas (el camino fijo y el ranking) y una capa de histéresis
    que reordenaba solo una de las dos salidas.
  · El camino era una lista por héroe y «lo siguiente» era el primer paso que faltara, tuviera
    el valor que tuviera. Con 17 000 almas, el coach pedía Healing Booster y botas porque eran
    lo que quedaba del camino, no porque fueran lo mejor.
  · El camino solo se sabía armar para Abrams.

Aquí hay UN puntaje por ítem (`puntuar`), UNA elección (`elegir`) y UNA secuencia futura
(`secuencia`) de la que salen la tarjeta, el tile `ahora`, los siguientes pasos y el plan.
Nada se pinta que no salga de esa secuencia, así que no hay forma de que se contradigan.

El puntaje está en «puntos» (≈ pp de probabilidad de victoria a efectos de ordenar):

    + WPA encogido del ítem para este héroe y minuto (API `item-wpa-stats`: compara compras
      del mismo tier, héroe, ventana y probabilidad de ganar; ver `conocimiento_heroe`)
    + lift residual (débil: es observacional) + popularidad del ítem en esta fase (lo que
      de verdad se compra) + lo que suele venir después de lo que ya llevas
    + counters de la composición enemiga + completar lo que ya pagaste a medias
    − comprar fuera de su net worth típico, vender, gastar más de lo que falta para el hito

La elección compara el puntaje menos el tiempo de espera hasta poder pagarlo: un ítem mejor
que está a un minuto le gana a uno apenas mejor que ya se paga, y uno solo un poco mejor que
está a cinco minutos no. Los pesos se ajustan con `herramientas/banco/ajustar_pesos.py`
sobre compras reales de quien gana; aquí solo viven los valores por defecto.
"""
from __future__ import annotations

import math

from . import camino as camino_mod
from . import explicador, patrones, situacionales
from .camino import _etapa
from .. import conocimiento_heroe as CH

# Pesos por defecto: ajustados el 2026-12-06 con `herramientas/banco/ajustar_pesos.py` (logit
# condicional sobre lo que compraron las partidas GANADAS de 44 héroes, mitad de las partidas
# del banco) y validados en la otra mitad: acuerdo con la compra real 17.5 → 18.8 % (ganadas),
# sin tocar el atasco ni el parpadeo. `eta` se dejó en 0.015: el ajuste lo bajaba a 0.005
# porque quien gana compra lo que ya se paga, y eso es justo lo que Diego pidió no hacer
# (recomendar piezas chicas teniendo oro para algo mejor).
PESOS = {
    # valor del ítem
    "wpa": 0.45,            # puntos por pp de WPA encogido
    "lift": 0.27,           # por pp de lift residual (observacional: pesa poco)
    "pop": 0.66,            # por nat de la popularidad del ítem en esta fase
    "pop_piso": 0.004,
    "cadena": 2.09,          # × P(siguiente | lo que ya llevas)
    "pareja": 0.15,         # por pp de lift del par con algo que ya llevas
    "counter": 0.5,        # por pp de interacción ítem × héroe enemigo
    "absorbe": 1.24,         # × fracción del precio que ya llevas pagada en componentes
    # situación
    "nw_tarde": 1.19, "nw_tarde_desde": 0.6,     # comprar mucho después de su net worth típico
    "nw_pronto": 0.7, "nw_pronto_desde": 0.5,   # …o mucho antes
    "nw_tope": 4.0,
    "slot": 0.97,            # castigo por ln(precio objetivo por hueco / precio del ítem)
    "slot_tope": 2.5,
    "uso": 0.79,             # premio por gastar el bolsillo (solo ítems que ya se pagan)
    "balance": 0.83,        # premio por rellenar el slot más vacío
    "bonus_cat": 0.4,      # a menos de 1 000 del bonus de categoría (4 800)
    "apertura": 6.0, "presupuesto": 0.15, "recuperacion": 0.90, "venta": 0.93,
    # elección
    "eta": 0.015,           # puntos por segundo de espera hasta poder pagarlo
    "histeresis": 2.5,      # ventaja del objetivo anterior mientras siga siendo válido
    "subsume": 1.0,         # un componente se descarta si su padre ya se paga y puntúa ≥ él − esto
    # filtros
    # Señales evaluadas en el Issue #6 y APAGADAS (0): mejoran acuerdo y atasco, pero en la
    # mitad de validación bajó «gana − pierde» (informes/lab/ALGORITMO-BANCO-2026-12-21.md).
    "pop_lin": 0.0,         # × popularidad del ítem en esta fase (sin log)
    "completa": 0.0,        # el ítem absorbe un componente que ya llevas
    "pick_min": 0.02,       # popularidad conservada mínima (salvo contexto o WPA claro)
    "evidencia_min": -3.0,  # WPA + ½ lift por debajo de esto no se propone sin contexto
    "eta_componente_s": 25, # solo se compra un componente si el padre queda a más de esto
}

def pesos(cfg):
    p = dict(PESOS)
    p.update((cfg or {}).get("pesos_v2") or {})
    return p


def _motor():
    """Import perezoso: el motor importa este módulo."""
    from .. import motor
    return motor


# --------------------------------------------------------------------------------------
# contexto de la partida (lo que no cambia entre una compra simulada y la siguiente)
# --------------------------------------------------------------------------------------
def _contexto(estado, conoc, cat, cfg, heroe, amenazas, perfil, tasa_medida):
    M = _motor()
    P = pesos(cfg)
    econ = M.economia(estado)
    heroes_enemigos = [j.heroe for j in estado.enemigos if j.heroe]
    indice = conoc.get("heroes_index", {})
    senal_datos = {iid: M._bonus_counter(iid, heroes_enemigos, conoc, cfg, indice)
                   for iid in situacionales.SITUACIONALES}
    if cfg.get("contexto_activo", True):
        ctx_puntos, ctx_razones = situacionales.bonus_contexto(
            heroes_enemigos, senal_datos=senal_datos, amenazas=amenazas)
    else:
        ctx_puntos, ctx_razones = {}, {}
    pct = econ.get("delta_pct")
    atras = pct is not None and pct <= -cfg.get("umbral_ventaja", 0.10)
    cc = {**camino_mod.CFG_CAMINO, **{k: v for k, v in cfg.items()
                                       if k in camino_mod.CFG_CAMINO}}
    return {"M": M, "P": P, "econ": econ, "enemigos": heroes_enemigos,
            "indice": indice, "senal_datos": senal_datos,
            "ctx_puntos": ctx_puntos, "ctx_razones": ctx_razones,
            "atras": atras, "heroe": heroe, "perfil": perfil or {},
            "amenazas": amenazas, "cfg": cfg, "cc": cc,
            "tasa_medida": tasa_medida,
            "apertura": M.apertura_ids(conoc, heroe)}


# --------------------------------------------------------------------------------------
# señales por ítem
# --------------------------------------------------------------------------------------
_CENTROS_FASE = (300.0, 900.0, 1500.0, 2100.0)


def _pick_en_fase(idx, iid, t):
    """Popularidad del ítem en la fase del reloj (interpolada entre columnas del flujo)."""
    retenida = idx["pick"].get(iid, 0.0)
    cols = idx["pick_fase"]
    if t <= _CENTROS_FASE[0]:
        pares = [(0, 1.0)]
    elif t >= _CENTROS_FASE[-1]:
        pares = [(3, 1.0)]
    else:
        k = max(i for i, c in enumerate(_CENTROS_FASE) if c <= t)
        f = (t - _CENTROS_FASE[k]) / (_CENTROS_FASE[k + 1] - _CENTROS_FASE[k])
        pares = [(k, 1.0 - f), (k + 1, f)]
    total = 0.0
    for k, w in pares:
        col = cols.get(str(k)) or {}
        p = col.get(iid)
        if p is None:
            # No está entre los más comprados de esa fase: a lo sumo la mitad de lo que
            # cuesta entrar a la lista, y nunca más que lo que conserva en total.
            piso = min(col.values()) if col else retenida
            p = min(retenida, piso) * 0.5
        total += w * p
    return total


def _nw_tipico(conoc, iid, info, heroe, M):
    idx = conoc.get("_idx") or {}
    nw = (idx.get("nw_compra") or {}).get(iid)
    if nw:
        return nw
    mc = info.get("min_compra")
    if mc is not None:
        return patrones.benchmark_almas(float(mc) * 24.0, heroe)   # % de 2 400 s → s
    return None


def _nw_exceso(nw, tipico, P):
    """(tarde, pronto): cuánto se pasa el net worth de su valor típico de compra, en
    fracciones del propio valor (con piso de 1 500), descontada la tolerancia de cada lado."""
    if not tipico or tipico <= 0:
        return 0.0, 0.0
    r = (nw - tipico) / max(tipico, 1500.0)
    return (max(0.0, r - P["nw_tarde_desde"]), max(0.0, -r - P["nw_pronto_desde"]))


# Términos que suman y términos que restan. `ctx` (counters de composición) entra con peso 1.
TERMINOS_POSITIVOS = ("wpa", "lift", "pop", "cadena", "pareja", "counter", "absorbe",
                      "balance", "bonus_cat", "uso", "pop_lin", "completa")


def combinar(P, feat):
    """Puntaje = Σ peso × característica (con los dos topes) y su desglose por término."""
    d = {"ctx": feat.get("ctx", 0.0)}
    for k in TERMINOS_POSITIVOS:
        d[k] = P[k] * feat[k]
    nw = min(P["nw_tope"], P["nw_tarde"] * feat["nw_tarde"] + P["nw_pronto"] * feat["nw_pronto"])
    d["nw"] = -nw
    d["slot"] = -min(P["slot_tope"], P["slot"] * feat["slot"])
    for k in ("presupuesto", "recuperacion", "apertura", "venta"):
        d[k] = -P[k] * feat[k]
    return sum(d.values()), d


# --------------------------------------------------------------------------------------
# el puntaje
# --------------------------------------------------------------------------------------
def puntuar(ctx, conoc, cat, poseidos, t, nw, bolsillo, tasa, previo=None,
            permisivo=0, solo=None, con_razones=False):
    """Todas las compras posibles en este estado, ordenadas por puntaje.

    `permisivo` relaja los filtros por niveles cuando no queda nada (siempre hay ítem):
      0 normal · 1 sin filtro de popularidad ni de evidencia · 2 sin ventanas de tiempo ·
      3 sin filtro de apertura/800 (último recurso).
    `solo` (ids) puntúa únicamente esos ítems: sirve para valorar lo que ya llevas.
    """
    M, P, cfg, heroe = ctx["M"], ctx["P"], ctx["cfg"], ctx["heroe"]
    items = conoc["items"]
    idx = conoc.get("_idx") or {}
    t_ef = (int(max(0.0, float(t))) // 10) * 10.0
    poseidos = {str(i) for i in poseidos}
    superados = M.componentes_de(poseidos)

    def costo_de(x):
        return (items.get(x) or {}).get("costo") or 0

    def slot_de(x):
        return (items.get(x) or {}).get("slot") or (cat.get(x) or {}).get("slot")

    usados, gastado = {}, {}
    for iid in poseidos:
        s = slot_de(iid)
        if s:
            usados[s] = usados.get(s, 0) + 1
            gastado[s] = gastado.get(s, 0) + costo_de(iid)
    cap = dict(cfg.get("slots") or {"weapon": 4, "vitality": 4, "spirit": 4})

    aperturas_pactadas = int(ctx["cc"].get("aperturas", 2))
    n800 = sum(1 for i in poseidos if costo_de(i) <= 800)
    permitir_apertura = n800 < aperturas_pactadas
    hasta_800 = ctx["cc"].get("sin_800_hasta_s")
    bloqueo_800 = (hasta_800 is not None and t_ef < hasta_800 and not permitir_apertura)
    apertura = ctx["apertura"]
    # La apertura se cierra por piezas, no por reloj (igual que el camino de siempre): con
    # dos de 800 ya puestos no hay nada que "abrir"; mientras no, solo cuentan los ítems de
    # apertura del héroe y la restricción se apaga en rampa pasado el minuto 8.
    # Con oro para un core la apertura ya no manda: pedir un 800 con 3 400 en el bolsillo
    # es lo que la regla «con 3 200 no pidas piezas chicas» prohíbe (auditoría 2026-12-09,
    # P3: 151322366, t 536-572 s, Close Quarters con 3 364-3 760 de oro).
    peso_ap = (M.peso_apertura(t_ef, cfg)
               if (apertura and permitir_apertura
                   and bolsillo < cfg.get("apertura_bolsillo_max", 3200)) else 0.0)

    # Precio que debería tener cada hueco que queda: lo que hay para gastar (bolsillo + lo
    # que se farmeará hasta el final típico) repartido entre los huecos libres. Un ítem
    # mucho más barato que eso ocupa un hueco que valdría más con otra cosa (con 12 huecos
    # y ~45 000 almas por partida, un 1 600 a los 17 min es una pieza de relleno).
    huecos_total = sum(cap.get(sl, 4) for sl in cap)
    huecos_libres = max(1, huecos_total - sum(usados.values()))
    horizonte = max(300.0, float(cfg.get("duracion_tipica_s", 2400)) - float(t_ef))
    por_hueco = (bolsillo + 0.8 * tasa * horizonte) / huecos_libres

    hito = patrones.hito_siguiente(nw, heroe)
    faltan_fase = (hito - nw) if hito else 0
    tope = ctx["perfil"].get("tope")
    modo_perfil = ctx["perfil"].get("modo")
    hueco_max = max(1, max(cap.get(s, 4) - usados.get(s, 0) for s in cap))

    _absorbe_cache = {}
    # El counter de un ítem solo depende de los enemigos y del conocimiento, que no cambian
    # dentro de una decisión: se calcula una vez por ítem y no en cada una de las ~6
    # pasadas de `puntuar` (decisión, secuencia y ventas). Era la mitad del tiempo del motor.
    memo_counter = ctx.setdefault("_memo_counter", {})
    cadena_de = M.mapa_cadena(poseidos, conoc)
    # Fila del flujo por fase para cada ítem (la primera que aparece, como el bucle de antes).
    fase_de = {}
    for fila_f in ((conoc.get("flujo") or {}).get("fases") or {}).get(
            str(min(3, int(t_ef // 600))), []):
        fase_de.setdefault(fila_f["id"], fila_f)

    def absorbe(iid):
        if iid not in _absorbe_cache:
            _absorbe_cache[iid] = {c for c in M.componentes_de([iid]) if c in poseidos}
        return _absorbe_cache[iid]

    filas = []
    for iid, d in items.items():
        if solo is not None and iid not in solo:
            continue
        if iid in poseidos or iid in superados:
            continue
        c = cat.get(iid, {})
        if not c.get("comprable", True):
            continue
        costo_lista = d.get("costo") or c.get("costo") or 0
        if costo_lista <= 0:
            continue
        slot = d.get("slot") or c.get("slot")
        if not slot:
            continue
        ab = absorbe(iid)
        ahorro = sum(costo_de(x) for x in ab)
        costo = max(0, costo_lista - ahorro)
        ctx_pts = ctx["ctx_puntos"].get(iid, 0.0)

        # --- filtros duros ---
        ficha = {"id": iid, "costo": costo_lista}
        if permisivo < 2 and not camino_mod._elegible(conoc, ficha, t_ef, permitir_apertura):
            continue
        if permisivo < 3:
            if costo_lista <= 800 and bloqueo_800 and not ab:
                continue
            if peso_ap > 0 and iid not in apertura and t_ef < cfg.get("apertura_desde_s", 480.0):
                continue
            if modo_perfil in ("atras", "contra") and tope and costo_lista > tope and not ctx_pts:
                continue

        wpa, wpa_se = CH.wpa_en(conoc, iid, t_ef)
        residual = d.get("lift_residual") or 0.0
        pick = _pick_en_fase(idx, iid, t_ef) if idx else 0.0
        retenida = (idx.get("pick") or {}).get(iid, 0.0)
        if permisivo < 1:
            if retenida < P["pick_min"] and not ctx_pts and not (wpa_se and wpa - 1.96 * wpa_se > 0):
                continue
            if (wpa + 50.0 * residual) < P["evidencia_min"] and ctx_pts <= 0:
                continue

        # --- slot: si está lleno hace falta algo que vender ---
        libera = sum(1 for x in ab if slot_de(x) == slot)
        libre = cap.get(slot, 4) - usados.get(slot, 0) + libera
        requiere_venta = False
        if libre <= 0:
            vendibles = [i for i in poseidos if slot_de(i) == slot
                         and (items.get(i) or {}).get("tasa_venta", 0)
                         >= (0.0 if permisivo >= 1 else cfg.get("venta_minima_tasa", 0.4))]
            if not vendibles:
                continue
            requiere_venta = True

        # --- características crudas (las mismas que ajusta `banco/ajustar_pesos.py`) ---
        counter = ctx["senal_datos"].get(iid)
        if counter is None:
            counter = memo_counter.get(iid)
            if counter is None:
                counter = memo_counter[iid] = M._bonus_counter(
                    iid, ctx["enemigos"], conoc, cfg, ctx["indice"])
        pareja = max((lift for otro, lift in (idx.get("pares_de") or {}).get(iid, ())
                      if otro in poseidos), default=0.0)
        cadena = cadena_de.get(iid, 0.0)
        tarde, pronto = _nw_exceso(nw, _nw_tipico(conoc, iid, d, heroe, M), P)
        ahorro_frac = (ahorro / costo_lista) if costo_lista else 0.0
        hueco = max(0, cap.get(slot, 4) - usados.get(slot, 0))
        falta_bonus = 4800 - gastado.get(slot, 0)
        feat = {
            "wpa": wpa, "lift": residual * 100.0,
            "pop": math.log(max(P["pop_piso"], min(1.0, pick))),
            "pop_lin": max(P["pop_piso"], min(1.0, pick)), "completa": 1.0 if ab else 0.0,
            "cadena": cadena, "pareja": pareja * 100.0, "counter": counter * 100.0,
            "ctx": ctx_pts, "absorbe": ahorro_frac, "balance": hueco / hueco_max,
            "bonus_cat": (1.0 - falta_bonus / 1000.0) if 0 < falta_bonus <= 1000 else 0.0,
            "nw_tarde": tarde, "nw_pronto": pronto,
            "slot": max(0.0, math.log(por_hueco / max(float(costo_lista), 800.0))),
            "uso": (min(1.0, costo / max(bolsillo, 800.0)) if costo <= bolsillo else 0.0),
            "presupuesto": ((costo - faltan_fase) / 1000.0
                            if faltan_fase and faltan_fase > 0 and costo > faltan_fase
                            else 0.0),
            "recuperacion": 1.0 if (ctx["atras"] and costo > 3200) else 0.0,
            "apertura": peso_ap if (peso_ap > 0 and iid not in apertura) else 0.0,
            "venta": 1.0 if requiere_venta else 0.0,
        }
        score, desglose = combinar(P, feat)

        faltan = max(0, costo - bolsillo)
        eta = int(-(-faltan // max(1.0, tasa))) if faltan else 0

        info_fase = fase_de.get(iid)
        # Las razones (texto) solo se arman para lo que se va a enseñar: `completar_razones`.
        args_razones = (d, iid, wpa, wpa_se, residual, pick, counter, pareja, cadena,
                        ctx_pts, info_fase, ab, ahorro, costo, costo_lista, requiere_venta,
                        slot, t_ef, nw, faltan_fase)
        razones = (_razones(ctx, conoc, *args_razones, cat, heroe) if con_razones else [])
        filas.append({
            "id": iid, "nombre": d.get("nombre") or c.get("nombre") or iid,
            "costo": costo, "slot": slot, "score": round(score, 4),
            "residual": residual, "n": d.get("n"), "razones": razones,
            "alcanzable": costo <= bolsillo, "costo_lista": costo_lista,
            "ahorro": ahorro, "absorbe": sorted(
                (items.get(x) or cat.get(x) or {}).get("nombre", x) for x in ab),
            "absorbe_ids": sorted(ab),
            "min_compra": d.get("min_compra"),
            "fase": info_fase["wr_ajustado"] if info_fase else None,
            "requiere_venta": requiere_venta, "icono": d.get("icono") or f"/icono/{iid}",
            "peso_lift": 1.0, "coef_pp": round(residual * 100.0, 2),
            "wpa": round(wpa, 2), "pick": round(pick, 4), "etapa": _etapa(costo_lista),
            "contra": (ctx["ctx_razones"].get(iid) if ctx_pts >= 2.5 else None),
            "faltan": faltan, "eta_s": eta, "desglose": desglose, "feat": feat,
            "_rz": args_razones,
            "ajustado": round(score - P["eta"] * eta, 4),
        })
    # Un componente que ya no hace falta: si el ítem que lo contiene se paga HOY y puntúa
    # casi igual, se compra ese directamente (Duration Extender + Superior Duration son dos
    # órdenes para lo que con 3 200 en la mano es una sola).
    if len(filas) > 1:
        por_id = {f["id"]: f for f in filas}
        subsumidos = set()
        for f in filas:
            if f["costo"] > bolsillo:
                continue
            for c in M.componentes_de([f["id"]]):
                comp = por_id.get(c)
                if comp is not None and comp["score"] <= f["score"] + P["subsume"]:
                    subsumidos.add(c)
        if subsumidos:
            filas = [f for f in filas if f["id"] not in subsumidos]
    # La histéresis va DESPUÉS de filtrar y sobre el puntaje ajustado: es un desempate
    # entre casi-iguales, no un valor del ítem (no decide qué se subsume).
    if previo is not None:
        for f in filas:
            if f["id"] == str(previo):
                f["ajustado"] = round(f["ajustado"] + P["histeresis"], 4)
    # Orden: puntaje ajustado por espera; a igualdad el más barato (llega antes).
    filas.sort(key=lambda f: (-f["ajustado"], f["costo"], f["id"]))
    return filas


def completar_razones(ctx, conoc, cat, heroe, filas):
    """Arma el texto de razones de las filas indicadas (una sola vez por fila)."""
    for f in filas:
        args = f.get("_rz")
        if args is not None and not f.get("razones"):
            f["razones"] = _razones(ctx, conoc, *args, cat, heroe)
    return filas


def _razones(ctx, conoc, d, iid, wpa, wpa_se, residual, pick, counter, pareja, cadena,
             ctx_pts, info_fase, ab, ahorro, costo, costo_lista, requiere_venta, slot,
             t, nw, faltan_fase, cat, heroe):
    out = []
    if wpa_se is not None and abs(wpa) >= 0.8:
        out.append(f"{wpa:+.1f} pp frente a otras compras del mismo tier a esta hora "
                   f"(WPA de la API, encogido)")
    base = conoc.get("heroe")
    if pick >= 0.05:
        out.append(f"lo compra el {pick * 100:.0f}% de las partidas"
                   + (f" de {base}" if base else "") + " en esta fase")
    if ctx_pts > 0:
        r = ctx["ctx_razones"].get(iid)
        if r:
            out.append(r)
    base_razones = explicador.razones(
        residual=residual if residual > 0.004 else 0.0, counter=counter, pareja=pareja,
        cadena=cadena, info_fase=info_fase, requiere_venta=requiere_venta, slot=slot,
        t_s=t, almas=nw, faltan_fase=faltan_fase, heroe=heroe)
    for r in base_razones:
        if r not in out and not r.startswith("lo mejor disponible"):
            out.append(r)
    if ahorro:
        nombres = ", ".join(sorted((conoc["items"].get(x) or cat.get(x) or {}).get("nombre", x)
                                   for x in ab))
        out.append(f"aprovecha lo que ya llevas ({nombres}): pagas {costo:,} en vez de "
                   f"{costo_lista:,}")
    if not out:
        out.append(f"lo mejor disponible ahora en {slot}")
    return out


# --------------------------------------------------------------------------------------
# la elección
# --------------------------------------------------------------------------------------
def elegir(filas):
    """La mejor compra por puntaje ajustado por espera (ya vienen ordenadas)."""
    return filas[0] if filas else None


def _componente_para(objetivo, conoc, cat, poseidos, bolsillo, M, filas_por_id, usados_slot):
    """El mayor componente del objetivo que se paga hoy y cabe en su slot (o None)."""
    mejor = None
    for comp in M.mapa_componentes().get(objetivo["id"], ()):
        comp = str(comp)
        if comp in poseidos or comp in M.componentes_de(poseidos):
            continue
        if not (cat.get(comp) or {}).get("comprable", True):
            continue
        info = conoc["items"].get(comp)
        if not info:
            continue
        costo_c = info.get("costo") or 0
        # lo que ya llevas de ese componente lo absorbe: se paga la diferencia
        costo_c = max(0, costo_c - sum(
            (conoc["items"].get(x) or {}).get("costo") or 0
            for x in (M.componentes_de([comp]) & poseidos)))
        if costo_c <= 0 or costo_c > bolsillo:
            continue
        slot = info.get("slot") or (cat.get(comp) or {}).get("slot")
        if slot and usados_slot.get(slot, 0) >= 4:
            continue
        clave = (costo_c, (filas_por_id.get(comp) or {}).get("score", -99.0))
        if mejor is None or clave > mejor[0]:
            mejor = (clave, comp, costo_c, info)
    return mejor


def _ficha(iid, nombre, costo, ahorro=0, lista=None):
    return {"id": str(iid), "nombre": nombre, "costo": int(costo),
            "costo_lista": int(lista if lista is not None else costo),
            "ahorro": int(ahorro), "icono": f"/icono/{iid}"}


def _tile(f, estado, **extra):
    t = {"id": f["id"], "nombre": f["nombre"], "costo": int(f["costo"]),
         "slot": f.get("slot"), "etapa": f.get("etapa") or _etapa(f.get("costo_lista") or f["costo"]),
         "contra": f.get("contra"), "icono": f.get("icono") or f"/icono/{f['id']}",
         "estado": estado}
    t.update({k: v for k, v in extra.items() if v is not None})
    return t


_PADRES = {"clave": None, "datos": {}}


def _padres(M):
    """{componente: [ítems que lo usan]}: lo que se vuelve atractivo al comprar el componente."""
    mapa = M.mapa_componentes()
    if _PADRES["clave"] is not mapa:
        inv = {}
        for item, comps in mapa.items():
            for c in comps:
                inv.setdefault(str(c), []).append(str(item))
        _PADRES.update({"clave": mapa, "datos": inv})
    return _PADRES["datos"]


def secuencia(ctx, conoc, cat, poseidos, t, nw, bolsillo, tasa, primero, previo,
              pasos=3, base_ids=None):
    """Los siguientes `pasos` objetivos después de `primero`, simulando que se compra.

    Se avanza el reloj lo que tarde en pagarse cada paso y el net worth con la tasa; el
    bolsillo queda en cero al comprar lo que no alcanzaba. Es determinista y sale de la
    misma función de puntaje que la decisión, así que el primer paso y los demás no se
    contradicen.
    """
    M = ctx["M"]
    sim_pos = set(str(i) for i in poseidos)
    sim_pos -= set(primero.get("absorbe_ids") or ())
    sim_pos.add(str(primero["id"]))
    sim_t = float(t) + float(primero.get("eta_s") or 0)
    sim_nw = float(nw) + float(tasa) * float(primero.get("eta_s") or 0)
    sim_bol = max(0.0, float(bolsillo) - float(primero["costo"]))
    salida = []
    visto = {str(primero["id"])}
    padres = _padres(M)
    for _ in range(pasos):
        # Solo se puntúan los candidatos plausibles (los mejores de la primera pasada y los
        # ítems que usan lo que se acaba de «comprar»): repetir los ~100 de cada paso era
        # el 70 % del costo de la decisión.
        solo = None
        if base_ids is not None:
            solo = set(base_ids)
            for c in sim_pos:
                solo.update(padres.get(c, ()))
        filas = []
        # Igual que la decisión: si los filtros no dejan nada (con los 12 huecos llenos casi
        # todo exige vender algo), se relajan por niveles; sin esto el camino de late se
        # quedaba en un solo paso y no había de dónde sacar qué soltar después.
        for nivel_sec in range(4):
            filas = puntuar(ctx, conoc, cat, sim_pos, sim_t, sim_nw, sim_bol, tasa, solo=solo,
                            permisivo=nivel_sec)
            filas = [f for f in filas if f["id"] not in visto]
            if filas:
                break
        if not filas:
            break
        f = filas[0]
        salida.append(f)
        visto.add(f["id"])
        sim_pos -= set(f.get("absorbe_ids") or ())
        sim_pos.add(f["id"])
        eta = f.get("eta_s") or 0
        sim_t += eta
        sim_nw += tasa * eta
        sim_bol = max(0.0, sim_bol - f["costo"]) if eta == 0 else 0.0
    return salida


def valor_propio(ctx, conoc, cat, poseidos, t, nw, tasa, iid):
    """Puntaje que tendría COMPRAR `iid` ahora (sin filtros): cuánto vale lo que ya llevas."""
    sin = set(poseidos) - {iid}
    fila = puntuar(ctx, conoc, cat, sin, t, nw, 0, tasa, permisivo=3, solo={iid})
    return fila[0]["score"] if fila else -99.0


def _peor_propio(ctx, conoc, cat, poseidos, t, nw, tasa, slot, excluir=()):
    """El ítem del slot que menos valdría comprar hoy (y que de verdad se vende en partidas).

    Los que casi nadie vende en partidas reales, o aún no llegaron a su ventana típica de
    venta, van al final (no es una orden que se ejecute), igual que en la lista de
    prioridad de venta (`ventas.prioridad`); si no queda otro, se nombran igual.
    Devuelve `(id, valor, tasa_venta)` o None si el slot no tiene nada que soltar.
    """
    items = conoc["items"]
    excluir = set(excluir)

    def slot_de(x):
        return (items.get(x) or {}).get("slot") or (cat.get(x) or {}).get("slot")

    propios = [i for i in poseidos if slot_de(i) == slot and i not in excluir]
    if not propios:
        return None
    minimo = float(ctx["cfg"].get("venta_minima_tasa", 0.4))
    t_rel = float(t) / max(1.0, float(ctx["cfg"].get("duracion_tipica_s", 2400))) * 100.0
    mejor = None
    for i in propios:
        valor = valor_propio(ctx, conoc, cat, poseidos, t, nw, tasa, i)
        info_i = items.get(i) or {}
        tasa_v = info_i.get("tasa_venta") or 0.0
        min_venta = info_i.get("min_venta")
        apto = tasa_v >= minimo and not (min_venta is not None and t_rel < float(min_venta) - 1.0)
        clave = (0 if apto else 1, valor, -tasa_v, i)
        if mejor is None or clave < mejor[0]:
            mejor = (clave, i, valor, tasa_v)
    return mejor[1], mejor[2], mejor[3]


def vender_para(ctx, conoc, cat, poseidos, t, nw, objetivo, tasa, excluir=()):
    """Qué soltar para hacer sitio a `objetivo`: lo que menos valdría comprar hoy en ese slot.

    Cada ítem del slot se puntúa como si se fuera a comprar ahora (mismo puntaje que las
    compras, sin filtros): lo viejo y barato que ya no encaja con el net worth sale primero.
    Nunca se propone vender algo que el propio objetivo absorbe (eso libera su hueco solo)
    ni lo que `excluir` protege (lo que los pasos siguientes del camino van a mejorar).
    """
    items = conoc["items"]
    slot = objetivo["slot"]
    libera = set(objetivo.get("absorbe_ids") or ())
    r = _peor_propio(ctx, conoc, cat, poseidos, t, nw, tasa, slot, libera | set(excluir))
    if r is None and excluir:
        r = _peor_propio(ctx, conoc, cat, poseidos, t, nw, tasa, slot, libera)
    if r is None:
        return None
    i, valor, tasa_v = r
    info = items.get(i) or {}
    nombre = info.get("nombre") or (cat.get(i) or {}).get("nombre") or i
    devuelve = int(info.get("costo") or (cat.get(i) or {}).get("costo") or 0)
    return {"vender": i, "nombre": nombre, "slot": slot, "comprar": objetivo["id"],
            "para": objetivo["nombre"], "costo": objetivo["costo"],
            "ahorro": objetivo["ahorro"],
            "ganancia_pp": round(objetivo["score"] - valor, 2),
            "se_vende": f"{tasa_v * 100:.0f}% de las partidas", "devuelve": devuelve,
            "motivo": (f"slot {slot} lleno: vende {nombre} (te devuelve {devuelve:,}) "
                       f"y entra {objetivo['nombre']}")}


NOMBRE_SLOT = {"weapon": "arma", "vitality": "vitalidad", "spirit": "espíritu"}


def plan_ventas(ctx, conoc, cat, poseidos, t, nw, tasa, pasos, venta0=None, pagable0=False):
    """Qué soltar a lo largo del camino: una venta por cada paso que no tiene hueco.

    Recorre `pasos` (el objetivo y los siguientes de la secuencia) simulando las compras y
    las ventas en orden, y cuando el slot del paso está lleno nombra qué sale. Así la venta
    no se descubre en el último momento: con 12 huecos llenos y tres pasos de espíritu por
    delante, el panel dice desde ya cuáles tres piezas son las que sobran.

    - Nunca se vende lo que un paso posterior va a mejorar (esa pieza se absorbe sola).
    - `nivel` es «ahora» solo para el primer paso cuando ya se paga con la venta
      (`pagable0`); el resto es «luego»: cuando llegue ese paso.
    - Un slot con hueco libre no genera venta: solo se vende lo que hace falta.
    `venta0` es la venta ya decidida para el primer paso (para no contradecirla).
    """
    items = conoc["items"]
    cap = dict(ctx["cfg"].get("slots") or {"weapon": 4, "vitality": 4, "spirit": 4})

    def slot_de(x):
        return (items.get(x) or {}).get("slot") or (cat.get(x) or {}).get("slot")

    sim = {str(i) for i in poseidos}
    # Lo que el propio camino va a comprar no se vende para hacer sitio a otro paso.
    del_camino = {str(g["id"]) for g in pasos}
    vendidos, salida = set(), []
    sim_t, sim_nw = float(t), float(nw)
    for k, f in enumerate(pasos):
        slot = f.get("slot")
        absorbe = {str(x) for x in (f.get("absorbe_ids") or ())} & sim
        if slot:
            ocupa = sum(1 for x in sim if slot_de(x) == slot)
            libera = sum(1 for x in absorbe if slot_de(x) == slot)
            if cap.get(slot, 4) - ocupa + libera <= 0:
                # lo que los pasos que vienen van a mejorar no se vende: se absorbe solo
                futuros = set()
                for g in pasos[k + 1:]:
                    futuros |= {str(x) for x in (g.get("absorbe_ids") or ())}
                protegidos = absorbe | futuros | vendidos | del_camino
                elegido = None
                if k == 0 and venta0:
                    elegido = (str(venta0["vender"]), None, None)
                if elegido is None:
                    elegido = (_peor_propio(ctx, conoc, cat, sim, sim_t, sim_nw, tasa, slot,
                                            protegidos)
                               or _peor_propio(ctx, conoc, cat, sim, sim_t, sim_nw, tasa, slot,
                                               absorbe | vendidos | del_camino))
                if elegido is not None:
                    iid, valor, tasa_v = elegido
                    info = items.get(iid) or {}
                    if valor is None:
                        valor = valor_propio(ctx, conoc, cat, sim, sim_t, sim_nw, tasa, iid)
                        tasa_v = info.get("tasa_venta") or 0.0
                    nombre = info.get("nombre") or (cat.get(iid) or {}).get("nombre") or iid
                    devuelve = int(info.get("costo") or (cat.get(iid) or {}).get("costo") or 0)
                    ahora = (k == 0 and pagable0)
                    sn = NOMBRE_SLOT.get(slot, slot)
                    if ahora:
                        motivo = (f"{sn} lleno: vende {nombre} (devuelve {devuelve:,}) "
                                  f"y entra {f['nombre']}")
                    elif k == 0:
                        motivo = (f"{sn} lleno: cuando juntes lo de {f['nombre']}, "
                                  f"vende {nombre} (devuelve {devuelve:,})")
                    else:
                        motivo = (f"{sn} lleno: para {f['nombre']} (paso {k + 1} del "
                                  f"camino) saldrá {nombre} (devuelve {devuelve:,})")
                    salida.append({
                        "id": iid, "nombre": nombre, "slot": slot, "slot_nombre": sn,
                        "pp": round(float(valor), 1), "tasa": round(float(tasa_v), 3),
                        "costo": devuelve, "nivel": "ahora" if ahora else "luego",
                        "paso": k, "para": f["nombre"], "para_id": str(f["id"]),
                        "motivo": motivo})
                    vendidos.add(iid)
                    sim.discard(iid)
        sim -= absorbe
        sim.add(str(f["id"]))
        eta = float(f.get("eta_s") or 0)
        sim_t += eta
        sim_nw += tasa * eta
    return salida


# --------------------------------------------------------------------------------------
# decisión
# --------------------------------------------------------------------------------------
def decidir(estado, conoc, cat, cfg, heroe, amenazas, perfil, tasa_medida, memoria=None):
    """Como `_decidir`, más las etiquetas que el resto del motor y los paneles leen."""
    decision, filas, extra = _decidir(estado, conoc, cat, cfg, heroe, amenazas, perfil,
                                      tasa_medida, memoria)
    obj = decision.get("objetivo") or decision.get("item") or {}
    decision["target"] = obj.get("id")
    decision["target_nombre"] = obj.get("nombre")
    decision["perfil"] = perfil.get("etiqueta")
    decision["perfil_modo"] = perfil.get("modo")
    decision["perfil_motivo"] = perfil.get("motivo")
    decision["perfil_contra"] = perfil.get("rival")
    return decision, filas, extra


def preparar(estado, conoc, cat, cfg, heroe, amenazas, perfil, tasa_medida):
    """Contexto y escalares de la decisión: lo que `puntuar` necesita de un estado.

    Público porque `herramientas/banco/ajustar_pesos.py` puntúa los mismos candidatos que
    el motor. Devuelve `(ctx, poseidos, t, t_ef, nw, bolsillo, tasa)`.
    """
    ctx = _contexto(estado, conoc, cat, cfg, heroe, amenazas, perfil, tasa_medida)
    poseidos = {str(i) for i in estado.yo.items}
    t = float(estado.t or 0.0)
    t_ef = (int(max(0.0, t)) // 10) * 10.0
    nw = float(estado.yo.almas or 0)
    bolsillo = camino_mod._bolsillo(estado, conoc)
    tasa = camino_mod.tasa_almas(conoc, heroe, t, real=tasa_medida)
    return ctx, poseidos, t, t_ef, nw, bolsillo, tasa


def _objetivo_previo(memoria, heroe, t, poseidos):
    """El objetivo de la consulta anterior, solo si de verdad es «la misma situación».

    La histéresis evita el parpadeo entre dos compras casi empatadas mientras el jugador
    farmea; no puede arrastrar un objetivo de otra partida, de hace minutos ni de antes de
    comprar algo. Con el mismo estado exacto devuelve el mismo objetivo que ya ganó, así
    que la consulta repetida da lo mismo (invariante 3).
    """
    if not memoria:
        return None
    if memoria.get("hero") != getattr(heroe, "datos", {}).get("clave"):
        return None
    if abs(float(t) - float(memoria.get("t", -1e9))) > 120.0:
        return None
    if memoria.get("items") != sorted(poseidos):
        return None
    return memoria.get("objetivo")


def _decidir(estado, conoc, cat, cfg, heroe, amenazas, perfil, tasa_medida, memoria=None):
    """Decisión de compra completa. Devuelve `(decision, filas, extra)`.

    `decision` tiene la forma de siempre (`accion`, `modo`, `item`, `objetivo`, `faltan`,
    `eta_s`, `motivo`, `camino`, `alternativas`, `bolsillo`) para que el resto del motor y
    los paneles no cambien. `camino` ya trae solo pasos futuros, el primero siempre es
    `item` con estado `ahora`, y `filas` trae todas las compras posibles con su puntaje.
    """
    M = _motor()
    ctx, poseidos, t, t_ef, nw, bolsillo, tasa = preparar(
        estado, conoc, cat, cfg, heroe, amenazas, perfil, tasa_medida)
    P = ctx["P"]
    previo = _objetivo_previo(memoria, heroe, t, poseidos)

    filas, nivel = [], 0
    for nivel in range(4):
        filas = puntuar(ctx, conoc, cat, poseidos, t_ef, nw, bolsillo, tasa,
                        previo=previo, permisivo=nivel)
        if filas:
            break
    objetivo = elegir(filas)
    if objetivo is None:
        # Sin un solo ítem posible (conocimiento vacío o 12 huecos sin nada vendible):
        # no se inventa nada; el motor lo dice y el panel no se rompe.
        return ({"accion": "COMPRAR", "modo": "completo", "item": None, "objetivo": None,
                 "faltan": 0, "eta_s": 0, "bolsillo": bolsillo,
                 "motivo": "no hay ninguna compra posible con los datos de este héroe",
                 "camino": [], "alternativas": [], "perfil": perfil.get("etiqueta")},
                filas, {"nivel": nivel, "plan": []})

    sufijo = ""
    if perfil.get("modo") not in (None, "base"):
        sufijo += f" · {perfil.get('motivo')}"
    if objetivo.get("contra"):
        sufijo += f" · {objetivo['contra']}"
    slot = objetivo["slot"]
    gastado = sum((conoc["items"].get(i) or {}).get("costo") or 0 for i in poseidos
                  if ((conoc["items"].get(i) or {}).get("slot") or
                      (cat.get(i) or {}).get("slot")) == slot)
    falta_bonus = ctx["cc"]["bonus_categoria_s"] - gastado
    if 0 < falta_bonus <= ctx["cc"]["bonus_aviso_s"]:
        sufijo += f" · a {falta_bonus:,} del bonus de {slot}"

    costo, ahorro, lista = objetivo["costo"], objetivo["ahorro"], objetivo["costo_lista"]
    faltan, eta = objetivo["faltan"], objetivo["eta_s"]
    ficha_obj = _ficha(objetivo["id"], objetivo["nombre"], costo, ahorro, lista)

    secuencia_futura = secuencia(ctx, conoc, cat, poseidos, t_ef, nw, bolsillo, tasa,
                                 objetivo, previo,
                                 base_ids={f["id"] for f in filas[:30]})
    # Lo que los pasos siguientes van a mejorar no se vende para hacer sitio hoy.
    futuros_ab = set()
    for g in secuencia_futura:
        futuros_ab |= {str(x) for x in (g.get("absorbe_ids") or ())}

    # Slot lleno: hay que soltar algo. Vender devuelve su precio completo, así que cuenta
    # para pagar lo que entra (no se pide ahorrar lo que ya tienes en otro ítem).
    venta = None
    if objetivo["requiere_venta"]:
        venta = vender_para(ctx, conoc, cat, poseidos, t_ef, nw, objetivo, tasa,
                            excluir=futuros_ab)
        if venta:
            # El tope es el patrimonio: vender no crea almas, solo las mueve del ítem que
            # sale (un estado imposible —12 huecos con 900 de patrimonio— no se «paga»).
            disponible = min(bolsillo + venta["devuelve"], max(float(nw), float(bolsillo)))
            faltan = max(0, costo - disponible)
            eta = int(-(-faltan // max(1.0, tasa))) if faltan else 0

    usados_slot = {}
    for i in poseidos:
        s = (conoc["items"].get(i) or {}).get("slot") or (cat.get(i) or {}).get("slot")
        if s:
            usados_slot[s] = usados_slot.get(s, 0) + 1
    por_id = {f["id"]: f for f in filas}

    # 1) Componente: avance real que no estorba, solo si el padre queda lejos.
    comp = None
    if venta is None and faltan > 0 and eta > P["eta_componente_s"]:
        comp = _componente_para(objetivo, conoc, cat, poseidos, bolsillo, M, por_id,
                                usados_slot)

    # Texto de razones solo de lo que se muestra: el objetivo y las 10 compras que ya se pagan.
    completar_razones(ctx, conoc, cat, heroe,
                      [objetivo] + [f for f in filas if f["costo"] <= bolsillo][:10])
    for f in filas:
        f.pop("_rz", None)          # argumentos internos: no viajan al panel ni al JSON

    # Ventas a lo largo del camino: qué sale para cada paso sin hueco (aunque aún no toque).
    pagable0 = bool(venta is not None and faltan <= 0)
    ventas_camino = plan_ventas(ctx, conoc, cat, poseidos, t_ef, nw, tasa,
                                [objetivo] + list(secuencia_futura), venta0=venta,
                                pagable0=pagable0)
    vende_para = {v["para_id"]: v for v in ventas_camino}
    protegidos_camino = sorted(futuros_ab | {str(g["id"]) for g in secuencia_futura}
                               | {str(objetivo["id"])}
                               | {str(x) for x in (objetivo.get("absorbe_ids") or ())})

    def _vende(f):
        v = vende_para.get(str(f["id"]))
        return {"vende": v["nombre"], "vende_id": v["id"]} if v else {}

    def tiles(primero_tile, objetivo_tile=None):
        out = [primero_tile]
        if objetivo_tile is not None:
            out.append(objetivo_tile)
        out.extend(_tile(f, "despues", **_vende(f)) for f in secuencia_futura)
        return out[:5]

    if comp is not None:
        _, cid, c_comp, info = comp[0], comp[1], comp[2], comp[3]
        f_comp = por_id.get(cid) or {"id": cid, "nombre": info.get("nombre", cid),
                                     "costo": c_comp, "slot": info.get("slot"),
                                     "costo_lista": info.get("costo") or c_comp}
        decision = {
            "accion": "COMPRAR", "modo": "componente", "bolsillo": bolsillo,
            "item": _ficha(cid, info.get("nombre", cid), c_comp),
            "objetivo": ficha_obj, "faltan": 0, "eta_s": 0,
            "motivo": (f"componente de {objetivo['nombre']}: se absorbe al comprarlo y "
                       f"pagas {c_comp:,} ahora" + sufijo),
            "camino": tiles(_tile(f_comp, "ahora", para=objetivo["nombre"]),
                            _tile(objetivo, "despues", meta=True, **_vende(objetivo))),
            "alternativas": [],
        }
        return decision, filas, {"nivel": nivel, "plan": secuencia_futura,
                                 "objetivo_fila": objetivo, "componente": cid,
                                 "ventas_camino": ventas_camino,
                                 "protegidos_camino": protegidos_camino}

    if venta is not None and faltan <= 0:
        decision = {
            "accion": "VENDER", "modo": "slot", "bolsillo": bolsillo,
            "item": ficha_obj, "objetivo": dict(ficha_obj), "faltan": 0, "eta_s": 0,
            "devuelve": venta["devuelve"], "motivo": venta["motivo"] + sufijo,
            "camino": tiles(_tile(objetivo, "ahora", vende=venta["nombre"],
                                  vende_id=venta["vender"])),
            "alternativas": [],
        }
    elif faltan <= 0:
        etapa = objetivo.get("etapa") or _etapa(lista)
        decision = {
            "accion": "COMPRAR", "modo": "objetivo", "bolsillo": bolsillo,
            "item": ficha_obj, "objetivo": dict(ficha_obj), "faltan": 0, "eta_s": 0,
            "motivo": (f"mejor compra ahora ({etapa})"
                       + (f"; pagas {costo:,} con lo que ya llevas" if ahorro else "")
                       + sufijo),
            "camino": tiles(_tile(objetivo, "ahora")), "alternativas": [],
        }
    else:
        cc = ctx["cc"]
        if faltan <= cc["ahorro_faltan"] and eta <= cc["ahorro_eta_s"]:
            modo, motivo = "ahorro", f"faltan {faltan:,} almas; a tu ritmo son {eta} s" + sufijo
        elif lista >= cc["rush_costo"] and eta <= cc["rush_eta_s"]:
            modo, motivo = "rush", (f"rush a {objetivo['nombre']} ({lista:,}): faltan "
                                    f"{faltan:,} y llegas en {eta} s" + sufijo)
        else:
            modo, motivo = "farm", (f"farmea {faltan:,} almas para {objetivo['nombre']} "
                                    f"(ETA {eta} s); no gastes en un 800 suelto" + sufijo)
        extra_tile = {"faltan": faltan}
        if venta:
            motivo += f"; al llegar, vende {venta['nombre']} ({slot}) para hacer sitio"
            extra_tile.update(vende=venta["nombre"], vende_id=venta["vender"])
        decision = {
            "accion": "AHORRAR", "modo": modo, "bolsillo": bolsillo,
            "item": ficha_obj, "objetivo": dict(ficha_obj), "faltan": faltan,
            "eta_s": eta, "motivo": motivo,
            "camino": tiles(_tile(objetivo, "ahora", **extra_tile)), "alternativas": [],
        }
    # `venta` (la orden «suelta X») solo se publica cuando toca ejecutarla ya (VENDER); si
    # aún falta oro, el nombre va en el motivo y en el tile, no como orden pendiente.
    if venta is not None:
        # El bolsillo solo no paga el ítem: la venta es también lo que lo paga.
        venta["para_pagar"] = bolsillo < costo
    return decision, filas, {
        "nivel": nivel, "plan": secuencia_futura, "objetivo_fila": objetivo,
        "ventas_camino": ventas_camino,
        "protegidos_camino": protegidos_camino,
        "venta": venta if decision["accion"] == "VENDER" else None,
        "valor_propio": lambda iid: valor_propio(ctx, conoc, cat, poseidos, t_ef, nw,
                                                 tasa, iid)}
