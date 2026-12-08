"""Derivaciones puras del conocimiento por héroe: sin red, sin disco, probables con fixtures.

`herramientas/construir_heroes.py` pide los datos y los pasa por aquí. Qué sale de cada
fuente de la API (franja de rango = `average_badge` de ambos equipos):

- `hero-stats`            partidas y victorias del héroe -> `partidas_base`, `winrate_base`
- `item-stats`            compras/victorias por ítem     -> `items` (lift residual, encogido)
- `item-stats` temprano   mismas filas con `max_bought_at_s=300` -> pozo de la apertura
- `item-flow-stats`       nodos por fase + aristas        -> `flujo`
- `item-wpa-stats`        `bucket=hero`: el `bucket` de cada fila ES el `hero_id`; el WPA
                          del par héroe×ítem ya viene encogido hacia el del ítem
                          (`hero_weight` = parte que es dato propio del héroe, 0..1)
- `hero-counter-stats`    héroe contra héroe             -> `matchup_base`
- `player-performance-curve` (`resolution=0`: segundos) -> hitos de almas, fases, ritmo
"""
from __future__ import annotations

import re
import time

VENTANAS_WPA = [[0, 600], [600, 1200], [1200, 1800], [1800, 7200]]
CLAVES_CONOCIMIENTO = ("generado", "heroe", "hero_id", "partidas_base", "winrate_base",
                       "regresion", "items", "pares", "counters", "matchup_base", "flujo",
                       "heroes_index", "franja", "wpa")
CLAVES_ITEM = ("nombre", "costo", "slot", "tier", "n", "winrate", "lift", "lift_residual",
               "ic95", "min_compra", "min_venta", "veces_vendido", "tasa_venta")
CLAVES_WPA_FILA = ("wpa", "se", "n", "grade", "hero_peso")
CLAVES_HEROE = ("id", "nombre", "clave", "apertura", "hitos_almas", "fases",
                "ritmo_esperado_por_min", "notas")
GRADOS = ("clearly_better", "better", "unclear", "worse", "clearly_worse")

MIN_PARTIDAS = 20_000          # por debajo: se ensancha la franja
FRANJAS_ENSANCHE = ("41-86", "todas")
MIN_ITEMS_POR_PARTIDA = 0.0018  # 100 compras con 56 mil partidas (valor de regenerar_conocimiento)
MIN_ITEMS_PISO = 50
MIN_MATCHUP = 100              # partidas mínimas para dar un winrate de matchup
TASA_CONSERVADO = 0.3          # sobre esta tasa de venta un ítem NO se conserva (ver `conservado`)

# Apertura: ≤3 ítems de ≤800 almas comprados (en media) antes de los 270 s
APERTURA_MAX = 3
APERTURA_COSTO_MAX = 800
APERTURA_COMPRA_MAX_S = 270
APERTURA_PICK_MIN = 0.08       # fracción de las partidas del héroe que lo compra pronto
# Fases económicas: instantes (s) en que la curva de almas media de Abrams da sus topes
# históricos 8 000 / 13 600 / 22 400 (calibrado con la curva de la franja 51-76). Se
# aplican a la curva de cada héroe. El ritmo es almas/min medias al minuto 25.
FASES_T = (("EARLY", 630), ("MID", 950), ("LATE", 1380))
HITOS_T = (600, 1500)
RITMO_T = 1500
MIN_MUESTRA_CURVA = 500        # partidas vivas en un punto de la curva para fiarse de él


def clave_de(nombre: str) -> str:
    """'Rat King' -> 'ratking' (nombre de archivo en data/heroes/)."""
    return re.sub(r"[^a-z0-9]", "", nombre.lower())


def indice_de(nombre: str) -> str:
    """'Lady Geist' -> 'lady_geist' (clave del `heroes_index` heredado)."""
    return nombre.lower().replace(" ", "_")


def jugables(assets: list[dict]) -> list[dict]:
    """Héroes que se pueden elegir hoy: `player_selectable` y no `disabled`."""
    return sorted((h for h in assets if h.get("player_selectable") and not h.get("disabled")),
                  key=lambda h: h["id"])


def conservado(item: dict) -> bool:
    """¿El ítem se queda en el inventario? `item-stats` cuenta COMPRAS: lo que se compra y
    se vende o se funde en una mejora (Spirit Strike, Duration Extender: ~92 % vendidos) no
    es inventario final. Un ítem con `tasa_venta` ≥ 0.3 no cuenta como conservado."""
    return (item.get("tasa_venta") or 0.0) < TASA_CONSERVADO


def min_items_para(partidas: int) -> int:
    return max(MIN_ITEMS_PISO, round(MIN_ITEMS_POR_PARTIDA * partidas))


def elegir_franja(intentos: list[tuple[str, int]], minimo: int = MIN_PARTIDAS):
    """De [(franja, partidas)] en orden de preferencia: la primera con ≥ `minimo`; si
    ninguna, la que más partidas tiene. Devuelve (franja, partidas, suficiente)."""
    for f, n in intentos:
        if n >= minimo:
            return f, n, True
    f, n = max(intentos, key=lambda x: x[1])
    return f, n, False


# ---------------------------------------------------------------- wpa
def indexar_wpa(respuestas: list[list[dict]], hero_id: int) -> dict:
    """`wpa.items` de un héroe a partir de las 4 respuestas (una por ventana) de
    `item-wpa-stats?bucket=hero`. `{item_id: [fila|None]*4}`; `bucket` = hero_id."""
    items: dict[str, list] = {}
    for v, filas in enumerate(respuestas):
        for r in filas or []:
            if r.get("bucket") != hero_id:
                continue
            fila = {"wpa": round(r["wpa"], 3), "se": round(r["standard_error"], 3),
                    "n": r["purchases"], "grade": r["grade"],
                    "hero_peso": round(r.get("hero_weight") or 0.0, 3)}
            items.setdefault(str(r["item_id"]), [None] * len(respuestas))[v] = fila
    return items


def parametros_wpa(franja: str, desde: str, min_purchases: int) -> dict:
    return {"bucket": "hero", "franja": franja, "desde": desde, "min_purchases": min_purchases,
            "half_life_days": "por defecto de la API (decaimiento por edad calibrado a diario)",
            "unidades": "wpa y se en puntos porcentuales; n = compras; hero_peso = parte del "
                        "valor que es dato propio del héroe (el resto es el del ítem en todos "
                        "los héroes); intervalo ≈ wpa ± 1.96·se",
            "ventana_compra": "tiempo de la compra en cubos de 5 min dentro de [min, max)",
            "fuente": "api.deadlock-api.com /v1/analytics/item-wpa-stats (experimental)"}


# ---------------------------------------------------------------- apertura
def elegir_apertura(temprano: list[dict], cat: dict, partidas: int, wpa0: dict,
                    base: float) -> tuple[list[str], list[dict]]:
    """Hasta 3 ítems de ≤800 almas que se compran pronto y mucho, ordenados por hora de compra.

    Pozo: costo ≤ 800, comprable, compra media < 270 s y comprado pronto en ≥ 8 % de las
    partidas del héroe. Ranking: WPA de la ventana 0-600 s (ya encogido; mismo tier, héroe y
    situación) y no `worse`/`clearly_worse`. Sin fila de WPA se cae al winrate sobre la base
    (marcado `sin_wpa`). Ordenar por winrate crudo o popularidad no reproduce lo que juegan
    los que ganan (`coach/meta_heroe.py`); por eso el pozo se define por hora y costo."""
    pozo = []
    for r in temprano:
        iid = str(r["item_id"])
        c = cat.get(iid)
        t = r.get("avg_buy_time_s")
        if not c or not c.get("comprable") or (c.get("costo") or 0) > APERTURA_COSTO_MAX:
            continue
        if t is None or t >= APERTURA_COMPRA_MAX_S or r["matches"] < APERTURA_PICK_MIN * partidas:
            continue
        w = wpa0.get(iid)
        if w and w["grade"] in ("worse", "clearly_worse"):
            continue
        # sin WPA el ítem solo entra si no hay con WPA: va siempre detrás de los medidos
        puntaje = w["wpa"] if w else -1000.0 + 100.0 * (r["wins"] / r["matches"] - base)
        pozo.append({"id": iid, "nombre": c["nombre"], "costo": c["costo"], "n": r["matches"],
                     "compra_s": round(t), "wpa": w["wpa"] if w else None,
                     "se": w["se"] if w else None, "grade": w["grade"] if w else None,
                     "sin_wpa": w is None, "_p": puntaje})
    pozo.sort(key=lambda x: (-x["_p"], -x["n"]))
    elegidos = sorted(pozo[:APERTURA_MAX], key=lambda x: x["compra_s"])
    for e in elegidos:
        e.pop("_p")
    return [e["id"] for e in elegidos], elegidos


# ---------------------------------------------------------------- curva de almas
def almas_en(curva: list[dict], t: float, minimo: int = MIN_MUESTRA_CURVA) -> float | None:
    """Almas medias (net worth) en el segundo `t`, interpolando la curva de
    `player-performance-curve?resolution=0`. None si el punto no tiene muestra fiable."""
    pts = [(r["game_time"], r["net_worth_avg"]) for r in curva
           if r.get("samples", 0) >= minimo and r.get("net_worth_avg") is not None]
    pts.sort()
    if not pts or t < pts[0][0] or t > pts[-1][0]:
        return None
    for (t0, a0), (t1, a1) in zip(pts, pts[1:]):
        if t0 <= t <= t1:
            return a0 + (a1 - a0) * (t - t0) / (t1 - t0) if t1 > t0 else a0
    return pts[-1][1] if t == pts[-1][0] else None


def derivar_economia(curva: list[dict]) -> dict | None:
    """`hitos_almas`, `fases` y `ritmo_esperado_por_min` de la curva media del héroe,
    o None si falta muestra en algún punto (entonces rige el respaldo de Abrams)."""
    hitos = [almas_en(curva, t) for t in HITOS_T]
    fases = [almas_en(curva, t) for _, t in FASES_T]
    ritmo = almas_en(curva, RITMO_T)
    if None in hitos or None in fases or ritmo is None:
        return None
    r10 = lambda x: int(round(x / 10.0) * 10)  # noqa: E731
    return {"hitos_almas": [[t, r10(a)] for t, a in zip(HITOS_T, hitos)],
            "fases": [[n, r10(a)] for (n, _), a in zip(FASES_T, fases)],
            "ritmo_esperado_por_min": r10(ritmo / (RITMO_T / 60.0))}


# ---------------------------------------------------------------- matchups
def matchups(filas: list[dict], hero_id: int, validos: set[int]) -> dict:
    """Winrate del héroe contra cada héroe enemigo (de `hero-counter-stats`)."""
    return {str(r["enemy_hero_id"]): round(r["wins"] / r["matches_played"], 5)
            for r in filas
            if r.get("hero_id") == hero_id and r.get("enemy_hero_id") in validos
            and r.get("matches_played", 0) >= MIN_MATCHUP}


# ---------------------------------------------------------------- tamaño del flujo
def tamano_flujo(flujo: dict) -> tuple[int, int]:
    nodos = sum(len(v) for v in flujo.get("fases", {}).values())
    aristas = sum(len(v) for v in flujo.get("siguiente", {}).values())
    return nodos, aristas


# ---------------------------------------------------------------- validación
def validar(k: dict) -> list[str]:
    """Problemas de esquema de un conocimiento por héroe (lista vacía = válido)."""
    p = []
    for c in CLAVES_CONOCIMIENTO:
        if c not in k:
            p.append(f"falta la clave '{c}'")
    if p:
        return p
    if not isinstance(k["hero_id"], int):
        p.append("hero_id no es entero")
    if not k["partidas_base"] or not 0 < k["winrate_base"] < 1:
        p.append("partidas_base/winrate_base fuera de rango")
    if not k["items"]:
        p.append("items vacío")
    for iid, it in k["items"].items():
        falta = [c for c in CLAVES_ITEM if c not in it]
        if falta:
            p.append(f"ítem {iid}: faltan {falta}")
            break
        if not 0 <= it["tasa_venta"] <= 1.0 + 1e-9 or it["n"] <= 0:
            p.append(f"ítem {iid}: n/tasa_venta fuera de rango")
            break
    for c in ("pendiente", "intercepto", "r2", "n"):
        if c not in k["regresion"]:
            p.append(f"regresion sin '{c}'")
    for c in ("badge", "desde", "partidas"):
        if c not in k["franja"]:
            p.append(f"franja sin '{c}'")
    for c in ("fases", "apertura", "siguiente"):
        if c not in k["flujo"]:
            p.append(f"flujo sin '{c}'")
    if not isinstance(k["pares"], list) or not isinstance(k["counters"], dict) \
            or not isinstance(k["matchup_base"], dict) or not isinstance(k["heroes_index"], dict):
        p.append("pares/counters/matchup_base/heroes_index con tipo equivocado")
    for e, v in k["matchup_base"].items():
        if not 0 <= v <= 1:
            p.append(f"matchup_base[{e}] fuera de [0,1]")
            break
    w = k["wpa"]
    if w.get("ventanas_s") != VENTANAS_WPA:
        p.append("wpa.ventanas_s distinto de las 4 ventanas")
    if not isinstance(w.get("parametros"), dict):
        p.append("wpa sin parametros")
    for iid, filas in (w.get("items") or {}).items():
        if len(filas) != len(VENTANAS_WPA):
            p.append(f"wpa.items[{iid}] no tiene {len(VENTANAS_WPA)} ventanas")
            break
        for f in filas:
            if f is None:
                continue
            if any(c not in f for c in CLAVES_WPA_FILA) or f["grade"] not in GRADOS \
                    or not 0 <= f["hero_peso"] <= 1:
                p.append(f"wpa.items[{iid}]: fila mal formada")
                break
    return p


def validar_heroe(h: dict) -> list[str]:
    p = [f"data/heroes: falta '{c}'" for c in CLAVES_HEROE if c not in h]
    if p:
        return p
    ap = h["apertura"]
    if not isinstance(ap, dict) or not {"items", "fuente", "fecha"} <= set(ap):
        p.append("apertura sin items/fuente/fecha")
    elif len(ap["items"]) > 5:
        p.append("apertura con más de 5 ítems")
    if not h["hitos_almas"] or not h["fases"] or not h["ritmo_esperado_por_min"]:
        p.append("hitos/fases/ritmo vacíos")
    return p


def ahora() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")
