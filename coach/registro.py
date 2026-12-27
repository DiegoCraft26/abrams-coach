"""Registro de decisiones para aprendizaje posterior."""
import json, os, time
from coach import rutas

DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RUTA = os.path.join(str(rutas.raiz_usuario()), "salida", "decisiones.jsonl")

_VERSION = {"v": None}


def _version_corta():
    """Versión declarada + huella corta del código (para relevos). Se calcula una vez."""
    if _VERSION["v"] is None:
        try:
            from . import version
            declarada = version.leer_version() or "?"
            _VERSION["v"] = f"{declarada}+{version.huella()[:8]}"
        except Exception:                                  # noqa: BLE001
            _VERSION["v"] = "?"
    return _VERSION["v"]


def _camino_compacto(resultado):
    """Lista corta de {id, estado} del camino de compra, para reconstruir una queja."""
    compacto = []
    for it in (resultado.get("camino") or [])[:12]:
        if isinstance(it, dict):
            compacto.append({"id": it.get("id"), "estado": it.get("estado")})
    return compacto


def anotar(resultado, estado_dict):
    """Una línea por consulta: entrada (estado_dict) + salida (resultado).

    `resultado` es lo que devuelve analizar(); antes se leía el estado de entrada
    y por eso todas las filas salían con heroe/almas/estado en null.
    """
    os.makedirs(os.path.dirname(RUTA), exist_ok=True)
    est = resultado.get("estado")
    if isinstance(est, dict):
        est = est.get("estado")
    venta = resultado.get("venta")
    if isinstance(venta, dict):
        venta = venta.get("nombre")
    yo = estado_dict.get("yo") or {}
    fila = {
        "ts": time.time(),
        "t": estado_dict.get("t"),
        "heroe": yo.get("heroe"),
        "almas": yo.get("almas"),
        "estado": est,
        "recomendado": [r.get("nombre") for r in (resultado.get("recomendaciones") or [])][:3],
        "venta": venta,
        "ms": resultado.get("ms"),
        "fuente": estado_dict.get("fuente"),
        # Para poder reconstruir una queja como "me mandó a vender algo que no tenía".
        "items": [str(i) for i in yo.get("items") or []],
        "venta_id": (resultado.get("venta") or {}).get("vender"),
        # Para el relevo: oro de bolsillo (lo que se podía pagar en ese instante), el
        # camino con su estado y qué versión del coach decidió.
        "oro": resultado.get("bolsillo"),
        "camino": _camino_compacto(resultado),
        "version": _version_corta(),
        # Campos añadidos el 2026-12-09 (auditoría): solo se agregan claves al final, las
        # anteriores no cambian. `tasa_s` es la tasa de almas con la que se calcularon los
        # ETA; `tasa_medida_s`, la del historial (None si no había); `lectura_dudosa`, si
        # el estabilizador congeló la decisión; `atraso_s`, cuánto va el broadcast por
        # detrás del reloj real en esta conexión (None fuera del modo en vivo).
        "tasa_s": resultado.get("tasa_usada_s"),
        "tasa_medida_s": resultado.get("tasa_almas_s"),
        "lectura_dudosa": resultado.get("lectura_dudosa"),
        "atraso_s": resultado.get("atraso_s"),
        # Issue #4: `t` sigue siendo el reloj de pantalla. `t_motor` es el reloj con el
        # que decidió el motor (el del broadcast/API; igual a `t` si no hubo HUD) y
        # `desfase_hud_s`, cuánto iba el HUD por delante (None si no se aplicó).
        "t_motor": estado_dict.get("t_motor", estado_dict.get("t")),
        "desfase_hud_s": estado_dict.get("desfase_hud_s"),
        # Auditoría 2026-12-09, #8: por qué era dudosa la lectura y cuánto iba el HUD por
        # delante del broadcast en ese ciclo (None si no hubo lectura fresca del HUD).
        "notas": [str(n) for n in resultado.get("notas") or []],
        "broadcast_s": (resultado.get("latencia") or {}).get("broadcast_s"),
    }
    with open(RUTA, "a", encoding="utf-8") as f:
        f.write(json.dumps(fila, ensure_ascii=False) + "\n")
    return fila


def leer_todas():
    if not os.path.exists(RUTA):
        return []
    with open(RUTA, encoding="utf-8") as f:
        return [json.loads(l) for l in f if l.strip()]
