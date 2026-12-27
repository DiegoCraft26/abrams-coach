"""Conocimiento por héroe: un archivo por personaje y los índices que el motor necesita.

Antes el motor leía un solo `data/conocimiento.json` (Abrams) y para cualquier otro
héroe usaba los números de Abrams. Ahora cada héroe tiene el suyo en
`data/conocimiento/<hero_id>.json` (lo genera `herramientas/construir_heroes.py` desde la
API de analytics) y este módulo lo resuelve por nombre o id, lo cachea y le añade los
índices derivados que el motor consulta en cada decisión.

Cadena de respaldo (nunca lanza, la app no se queda sin decidir):
  1. `data/conocimiento/<id>.json` del héroe;
  2. `data/conocimiento.json` si el héroe es Abrams (archivo heredado de la fase 2);
  3. `data/conocimiento/0.json` (todos los héroes juntos), si existe;
  4. el heredado de Abrams, marcado `generico` para que el panel no finja precisión.

Índices derivados (`conoc["_idx"]`, se calculan una vez por archivo):
  pick        popularidad conservada de cada ítem: compras × (1 − tasa de venta) / partidas
  pick_fase   popularidad por fase del flujo (0-9, 9-20, 20-30, 30+ min)
  nw_compra   net worth típico al comprar (almas), del flujo o, sin él, de `min_compra`
  wpa         WPA encogido por ventana de compra, listo para interpolar por tiempo
"""
from __future__ import annotations

import json
import os
import re

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(RAIZ, "data")
CARPETA = os.path.join(DATA, "conocimiento")
LEGADO = os.path.join(DATA, "conocimiento.json")
HEROES_INDICE = os.path.join(DATA, "heroes_index.json")
HEROES_NOMBRES = os.path.join(DATA, "heroes.json")
# Nombre interno del juego (`models/heroes/<token>/` del console.log, `hero_<token>` en la API):
# atlas = Abrams, ghost = Lady Geist, gigawatt = Seven... Sin esto, el héroe que el juego
# anuncia no se reconoce y el coach cae a los datos de Abrams.
HEROES_CLASES = os.path.join(DATA, "heroes_clases.json")

HERO_ABRAMS = 6
HERO_GLOBAL = 0
# Desviación a priori del efecto verdadero de un ítem (pp de WPA). Un WPA con error
# estándar `se` se encoge hacia 0 en tau² / (tau² + se²): con se = tau vale la mitad.
TAU_WPA_PP = 3.0

_cache: dict = {}
_nombres: dict = {}


def clave(nombre) -> str:
    """'Lady Geist' / 'lady-geist' / 'Mo & Krill' → clave de `heroes_index.json`."""
    return re.sub(r"[ \-]+", "_", str(nombre or "").strip().lower())


def _leer_json(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _tabla_nombres():
    """{clave: hero_id} con los 42 héroes del índice y los que `heroes.json` añadió después."""
    if _nombres:
        return _nombres
    indice = _leer_json(HEROES_INDICE) or {}
    for k, v in indice.items():
        try:
            _nombres[clave(k)] = int(v)
        except (TypeError, ValueError):
            continue
    extra = _leer_json(HEROES_NOMBRES) or {}
    for hid, v in extra.items():
        nombre = (v or {}).get("nombre") if isinstance(v, dict) else None
        if nombre:
            try:
                _nombres.setdefault(clave(nombre), int(hid))
            except (TypeError, ValueError):
                continue
    for token, hid in (_leer_json(HEROES_CLASES) or {}).items():
        try:
            _nombres.setdefault(clave(token), int(hid))
            _nombres.setdefault(clave("hero_" + token), int(hid))
        except (TypeError, ValueError):
            continue
    # El índice de la fase de héroes, si existe, manda sobre lo anterior.
    nuevo = _leer_json(os.path.join(CARPETA, "indice.json")) or {}
    for hid, v in nuevo.items():
        try:
            hid_i = int(hid)
        except (TypeError, ValueError):
            continue
        for campo in ("nombre", "clave"):
            if isinstance(v, dict) and v.get(campo):
                _nombres[clave(v[campo])] = hid_i
    return _nombres


def hero_id(heroe):
    """id numérico a partir de un nombre, una clave o un id (None si no se reconoce)."""
    if heroe is None:
        return None
    if isinstance(heroe, bool):
        return None
    if isinstance(heroe, int):
        return heroe
    texto = str(heroe).strip()
    if texto.isdigit():
        return int(texto)
    return _tabla_nombres().get(clave(texto))


def nombre_canonico(heroe):
    """«atlas», «hero_atlas», 6 o «Abrams» → «Abrams» (el nombre que usan los demás módulos).

    None si no se reconoce: quien llama deja el valor como venía."""
    hid = hero_id(heroe)
    if hid is None:
        return None
    fila = (_leer_json(HEROES_NOMBRES) or {}).get(str(hid)) or {}
    return fila.get("nombre") or None


def tiene_propio(heroe):
    """True si el héroe se reconoce y tiene su propio `data/conocimiento/<id>.json`.

    Es lo que separa a un héroe que el motor v2 sabe jugar de uno que cae a la cadena de
    respaldo de `cargar()` (datos globales o los de Abrams). El 0 (todos juntos) no cuenta.
    """
    hid = hero_id(heroe)
    if hid is None or hid == HERO_GLOBAL:
        return False
    return os.path.isfile(os.path.join(CARPETA, f"{hid}.json"))


def disponibles():
    """ids de héroe que tienen archivo propio."""
    try:
        return sorted(int(f[:-5]) for f in os.listdir(CARPETA)
                      if f.endswith(".json") and f[:-5].isdigit())
    except OSError:
        return []


def _wpa_filas(conoc):
    """{item_id: [(centro_s, wpa_encogido_pp, se, n) | None, ...]} por ventana."""
    bloque = conoc.get("wpa") or {}
    ventanas = bloque.get("ventanas_s") or []
    salida = {}
    centros = []
    for lo, hi in ventanas:
        # La última ventana suele ser abierta (1800-7200): su centro real está cerca de
        # los 40 min, no a los 75.
        centros.append((lo + min(hi, lo + 1200)) / 2.0)
    for iid, filas in (bloque.get("items") or {}).items():
        columna = []
        for centro, f in zip(centros, filas or []):
            if not isinstance(f, dict) or f.get("wpa") is None:
                columna.append(None)
                continue
            se = float(f.get("se") or 0.0)
            w = float(f["wpa"])
            encogido = w * (TAU_WPA_PP ** 2) / (TAU_WPA_PP ** 2 + se ** 2)
            columna.append((centro, encogido, se, int(f.get("n") or 0)))
        if any(columna):
            salida[str(iid)] = columna
    return salida


def _indices(conoc):
    items = conoc.get("items") or {}
    base = float(conoc.get("partidas_base") or 0) or 1.0
    pick = {}
    for iid, d in items.items():
        n = float(d.get("n") or 0)
        pick[iid] = n * (1.0 - float(d.get("tasa_venta") or 0.0)) / base

    flujo = conoc.get("flujo") or {}
    base_flujo = float(flujo.get("partidas_base") or conoc.get("partidas_flujo") or base) or base
    pick_fase = {}
    acum = {}
    for col, filas in (flujo.get("fases") or {}).items():
        pick_fase[str(col)] = {x["id"]: float(x.get("n") or 0) / base_flujo for x in filas}
        for x in filas:
            n = float(x.get("n") or 0)
            nw = float(x.get("almas_compra") or 0)
            if n > 0 and nw > 0:
                s = acum.setdefault(x["id"], [0.0, 0.0])
                s[0] += n * nw
                s[1] += n
    nw_compra = {iid: s[0] / s[1] for iid, s in acum.items() if s[1] > 0}
    # Pares de ítems con su lift, por ítem: el motor mira solo los pares del candidato con lo
    # que ya llevas (recorrer los 400 pares por cada candidato costaba el 27 % de la decisión).
    pares_de = {}
    for p in conoc.get("pares") or []:
        a, b = str(p.get("a")), str(p.get("b"))
        lift = float(p.get("lift") or 0.0)
        pares_de.setdefault(a, []).append((b, lift))
        pares_de.setdefault(b, []).append((a, lift))
    return {"pick": pick, "pick_fase": pick_fase, "nw_compra": nw_compra,
            "wpa": _wpa_filas(conoc), "base_flujo": base_flujo, "pares_de": pares_de}


def con_indices(conoc):
    """Añade `_idx` (una sola vez) y devuelve el mismo diccionario."""
    if isinstance(conoc, dict) and "_idx" not in conoc:
        conoc["_idx"] = _indices(conoc)
    return conoc


def wpa_en(conoc, item_id, t_s):
    """WPA encogido (pp) del ítem para ese segundo de partida, interpolando entre
    ventanas, y su error estándar. `(0.0, None)` si el ítem no tiene medición."""
    columna = ((conoc.get("_idx") or {}).get("wpa") or {}).get(str(item_id))
    if not columna:
        return 0.0, None
    t = float(t_s)
    puntos = [p for p in columna if p]
    if not puntos:
        return 0.0, None
    if t <= puntos[0][0]:
        p = puntos[0]
        return p[1], p[2]
    for a, b in zip(puntos, puntos[1:]):
        if t <= b[0]:
            f = (t - a[0]) / max(1.0, b[0] - a[0])
            return a[1] * (1 - f) + b[1] * f, a[2] * (1 - f) + b[2] * f
    p = puntos[-1]
    return p[1], p[2]


def cargar(heroe=None):
    """Conocimiento del héroe (con `_idx`). Nunca lanza: cae a la cadena de respaldo."""
    hid = hero_id(heroe)
    if hid is None:
        hid = HERO_ABRAMS
    if hid in _cache:
        return _cache[hid]
    conoc = _leer_json(os.path.join(CARPETA, f"{hid}.json"))
    origen = f"data/conocimiento/{hid}.json"
    if conoc is None and hid == HERO_ABRAMS:
        conoc = _leer_json(LEGADO)
        origen = "data/conocimiento.json"
    if conoc is None:
        conoc = _leer_json(os.path.join(CARPETA, f"{HERO_GLOBAL}.json"))
        origen = f"data/conocimiento/{HERO_GLOBAL}.json"
    if conoc is None:
        conoc = _leer_json(LEGADO) or {"items": {}, "pares": [], "counters": {},
                                       "flujo": {}, "heroes_index": {}}
        origen = "data/conocimiento.json (genérico)"
        conoc["generico"] = True
    conoc["origen"] = origen
    conoc.setdefault("hero_id", hid)
    if origen.startswith("data/conocimiento.json") and not conoc.get("partidas_flujo"):
        # El flujo heredado es de noviembre (todos los rangos, 1 945 004 partidas); los
        # `items` ya son de la franja. Sin esta base la popularidad por fase sale >> 1.
        conoc["partidas_flujo"] = 1945004
    con_indices(conoc)
    _cache[hid] = conoc
    return conoc


def legado():
    """El `data/conocimiento.json` heredado (Abrams, fase 2 del 2026-12-05) con sus índices.

    No pasa por la caché de héroes: sirve para comparar políticas con los datos de antes y
    para las pruebas del camino fijo (`politica: "camino"`), que se escribieron contra él.
    """
    conoc = _leer_json(LEGADO) or {}
    conoc["origen"] = "data/conocimiento.json"
    conoc.setdefault("hero_id", HERO_ABRAMS)
    if not conoc.get("partidas_flujo"):
        conoc["partidas_flujo"] = 1945004
    return con_indices(conoc)


def olvidar():
    """Vacía las cachés (pruebas y regeneración de datos)."""
    _cache.clear()
    _nombres.clear()
