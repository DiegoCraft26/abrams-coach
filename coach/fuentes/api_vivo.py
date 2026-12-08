"""Descubrimiento de la partida en 3 capas, con presupuesto de golpes a la API.

Medido el 2026-11-08 (docs/experto/api.md):

- La caché del CDN de `matches/active` es de 120 s (stale hasta ~240 s), así que una
  partida recién empezada puede tardar minutos en aparecer y un `[]` también puede ser
  rancio. Por eso esta capa busca como máximo una vez cada 30 s y, cuando lleva tres
  respuestas vacías seguidas (90 s), repite la consulta con un parámetro de cache-bust.
- El listado global son 150 partidas y trae `account_id` por jugador: filtrar en local
  por cuenta no necesita nada más.
- `matches/live/urls` (~5.8 KB) dice qué partidas tienen broadcast de verdad y no gasta
  cuota de espectador.
- La cuota de espectador es 6/h y el 429 trae `retry-after`: `coach.en_vivo` ya la
  respeta en una sola puerta para todas las llamadas.

Las tres capas, en orden:
  1. HUD: "MATCH: …" de la esquina inferior derecha. Cuesta una captura (`spectacle -f`,
     0.41 s y 449 KB medidos), así que se lee como mucho cada 10 s. No depende de la
     nube ni de la cuota.
  2. API por cuenta: `matches/active?account_ids=<cuenta>`, 1.4 KB.
  3. Listado global: `matches/active` completo, filtrado en local por la cuenta.
"""
from __future__ import annotations

import time

from coach import en_vivo

TTL_S = 30.0             # una búsqueda cada 30 s: la caché de la API es de 120 s
CADA_HUD_S = 10.0        # cadencia máxima de la capa 1
CADA_LOG_S = 5.0         # el console.log es gratis: se puede leer más a menudo
SONDEOS_PARA_UNICO = 3   # tres vacíos seguidos (90 s) -> una consulta sin caché
# Un match_id al que se le abrió el stream y no dio un solo estado en este tiempo se
# da por muerto: se suelta en vez de devolverlo una y otra vez desde la caché.
SIN_SENAL_S = 90.0

_cache = {"match": None, "via": None, "detalle": "sin buscar", "ts": 0.0}
_hud_ts = 0.0
_log_ts = 0.0
_vacios = 0


def _por_silencio():
    """¿El match cacheado lleva demasiado tiempo sin dar un solo estado del stream?

    Solo aplica si de verdad se le abrió el stream (si no, no hay silencio que juzgar).
    """
    match = _cache["match"]
    if not match:
        return False
    red = en_vivo.DIARIO.resumen()
    if red.get("match") != match:
        return False
    edad = red.get("edad_senal_s")
    return edad is None or edad > SIN_SENAL_S


def _guardar(match, via, detalle, rechazo=False, candidato=None):
    """Guarda el resultado del descubrimiento y lo apunta en la telemetría.

    Todo pasa por aquí a propósito: es el único sitio donde se decide qué partida se
    cree el coach, así que es el único que hay que mirar cuando algo no cuadra.
    """
    from coach import telemetria

    _cache.update({"match": int(match) if match is not None else None,
                   "via": via, "detalle": detalle, "ts": time.time()})
    telemetria.anotar("descubrir", match=_cache["match"], via=via,
                      candidato=int(candidato) if candidato else None,
                      rechazo=bool(rechazo), detalle=str(detalle)[:180])
    return dict(_cache, de_cache=False)


def _leer_log():
    """Capa 0: el match_id que el propio juego escribe en su console.log.

    Es gratis (un archivo local), no gasta cuota y no depende de la red. Medido el
    2026-11-09: coincide exactamente con el id que se lee del HUD. Cuando los dos
    coinciden no hace falta preguntarle nada a la API: se ahorra la llamada que más
    cuota gastaba.
    """
    global _log_ts
    ahora = time.time()
    if ahora - _log_ts < CADA_LOG_S:
        return None
    _log_ts = ahora
    try:
        from coach.fuentes import log_juego
        if not log_juego.disponible():
            return None
        mid = log_juego.match_id()
        return int(mid) if mid else None
    except Exception:                                     # noqa: BLE001
        return None


def _leer_hud():
    """Capa 1: 'MATCH: …' del HUD. Devuelve None si no toca leer, o si no hay HUD."""
    global _hud_ts
    ahora = time.time()
    if ahora - _hud_ts < CADA_HUD_S:
        return None
    _hud_ts = ahora
    try:
        from coach import hud
        return hud.leer_match_id()
    except Exception as exc:                                   # noqa: BLE001
        en_vivo.DIARIO.error(f"HUD: {type(exc).__name__}: {exc}")
        return None


def descubrir(cuenta=None, forzar=False, timeout=20.0, con_hud=True):
    """Busca la partida en las 3 capas y devuelve qué encontró y por dónde.

    Devuelve un dict:
        {"match": 133754270 o None, "via": "hud"|"cuenta"|"global"|None,
         "de_cache": bool, "detalle": "texto para el panel", "ts": epoch}

    Nunca lanza: si algo falla lo anota en `en_vivo.DIARIO` y sigue con la capa
    siguiente. Con `con_hud=False` se saltan la captura de pantalla. Un match cacheado
    que lleva más de 90 s sin dar un estado del stream se descarta: es la regla que
    evita quedarse clavado en la partida muerta.

        from coach.fuentes import api_vivo
        hallado = api_vivo.descubrir(cuenta=TU_STEAMID64)
        match = hallado["match"]      # None si no hay partida
    """
    ahora = time.time()
    if (not forzar and _cache["ts"] and (ahora - _cache["ts"]) < TTL_S
            and not _por_silencio()):
        return dict(_cache, de_cache=True)

    if con_hud:
        mid = _leer_hud()
        id_log = _leer_log()
        if mid and id_log and int(mid) == int(id_log):
            # Dos fuentes independientes que coinciden: el id es el de la partida que
            # se está jugando. Sin llamar a la API.
            return _guardar(mid, "hud+log",
                            f"el HUD y el console.log coinciden en {int(mid)}")
        from coach import telemetria
        # Candidatos en orden de confianza. El console.log va primero porque es texto
        # del propio juego; el HUD es una lectura de imagen y puede confundir un dígito.
        # `log_juego` ya descarta un log congelado, así que aquí solo llega texto fresco.
        candidatos = []
        if mid and id_log and int(mid) != int(id_log):
            telemetria.anotar("hud_discrepa", candidato=int(mid), via="log",
                              rechazo=True,
                              detalle=f"el HUD decía {int(mid)}; el console.log dice "
                                      f"{int(id_log)}")
            candidatos = [int(id_log), int(mid)]
        elif id_log:
            candidatos = [int(id_log)]
        elif mid:
            candidatos = [int(mid)]
        if candidatos:
            # El del HUD se puede confundir al leerlo. Si hay cuenta, se contrasta con
            # la partida que la API le asigna; si no, con la lista de retransmisiones.
            if cuenta is not None:
                try:
                    de_cuenta = en_vivo.partida_activa(cuenta, timeout=timeout)
                except Exception as exc:                       # noqa: BLE001
                    de_cuenta = None
                    en_vivo.DIARIO.error(f"descubrir/hud-validar: {type(exc).__name__}: {exc}")
                if de_cuenta and int(de_cuenta) != candidatos[0]:
                    en_vivo.DIARIO.error(
                        f"HUD {candidatos[0]} no coincide con la cuenta {cuenta} "
                        f"({int(de_cuenta)}); se usa la cuenta")
                    return _guardar(de_cuenta, "cuenta",
                                    f"el HUD decía {candidatos[0]}, pero la cuenta está "
                                    f"en {int(de_cuenta)}")
                if de_cuenta:
                    return _guardar(de_cuenta, "hud",
                                    f"match id del HUD verificado con la cuenta "
                                    f"({int(de_cuenta)})")
            try:
                con_broadcast = en_vivo.partidas_con_broadcast(timeout=timeout)
            except Exception as exc:                           # noqa: BLE001
                con_broadcast = set()
                en_vivo.DIARIO.error(f"descubrir/hud-urls: {type(exc).__name__}: {exc}")
            for cand in candidatos:
                if cand in con_broadcast:
                    return _guardar(cand, "hud", f"match id del HUD ({cand})")
            # Ninguno está anunciado. Antes se descartaban y el panel se quedaba en
            # «esperando al juego» toda la partida (2026-11-20, tres partidas seguidas).
            # La partida existe aunque Valve no la retransmita: se devuelve el id y el
            # coach entra en modo pantalla con el reloj, el oro y el inventario del HUD.
            # Se marca para que `live_api` no gaste una de las 6 consultas por hora
            # resolviendo una URL que la lista ya dijo que no está.
            elegido = candidatos[0]
            if con_broadcast:
                from coach.fuentes import live_api
                live_api.marcar_sin_tv(elegido)
                telemetria.anotar("hud_sin_tv", candidato=elegido, via="hud",
                                  detalle="sin retransmisión anunciada: modo pantalla")
                return _guardar(elegido, "hud-sin-tv",
                                f"la partida {elegido} no tiene retransmisión "
                                f"anunciada: sigo con la pantalla")
            return _guardar(elegido, "hud",
                            f"match id del HUD ({elegido}); la lista de "
                            f"retransmisiones no respondió")

    if cuenta is None:
        return _guardar(None, None, "sin cuenta: solo queda la capa del HUD")

    global _vacios
    unico = _vacios >= SONDEOS_PARA_UNICO
    try:
        match = en_vivo.partida_activa(cuenta, timeout=timeout, unico=unico)
    except Exception as exc:                                   # noqa: BLE001
        match = None
        en_vivo.DIARIO.error(f"descubrir/cuenta: {type(exc).__name__}: {exc}")
    if match:
        _vacios = 0
        return _guardar(match, "cuenta", f"la API lista la cuenta {cuenta} en {int(match)}")

    _vacios = 0 if unico else _vacios + 1
    cuco = " (consulta sin caché)" if unico else ""
    try:
        match, activas = en_vivo.buscar_en_listado(cuenta, timeout=timeout, unico=True)
    except Exception as exc:                                   # noqa: BLE001
        match, activas = None, 0
        en_vivo.DIARIO.error(f"descubrir/global: {type(exc).__name__}: {exc}")
    if match:
        return _guardar(match, "global",
                        f"la cuenta {cuenta} aparece en el listado global ({activas} partidas)")
    return _guardar(None, None,
                    f"la cuenta {cuenta} no está en ningún listado{cuco} "
                    f"({activas} partidas activas)")


def existe_match(match, timeout=20.0):
    """¿Ese match_id sigue activo y tiene broadcast? Para el diagnóstico del panel.

    Dos golpes a la API, sin gastar cuota de espectador. Lo que no se pudo medir
    queda en None, no se adivina.
    """
    resultado = {"match": int(match), "en_listado": None, "con_broadcast": None,
                 "activas": None}
    try:
        urls = en_vivo.partidas_con_broadcast(timeout=timeout)
        if urls:
            resultado["con_broadcast"] = int(match) in urls
    except Exception as exc:                                   # noqa: BLE001
        en_vivo.DIARIO.error(f"existe_match/urls: {type(exc).__name__}: {exc}")
    try:
        partidas = en_vivo.listado_activo(timeout=timeout, unico=True)
        if partidas:
            resultado["activas"] = len(partidas)
            resultado["en_listado"] = any(
                p.get("match_id") == int(match) for p in partidas)
    except Exception as exc:                                   # noqa: BLE001
        en_vivo.DIARIO.error(f"existe_match/listado: {type(exc).__name__}: {exc}")
    return resultado


def olvidar():
    """Suelta el match cacheado para forzar un descubrimiento nuevo en la próxima."""
    _cache.update({"match": None, "via": None, "detalle": "olvidado", "ts": 0.0})


def estado():
    """Lo último que se descubrió, sin tocar la red (para logs y diagnóstico)."""
    return dict(_cache, de_cache=bool(_cache["ts"]))
