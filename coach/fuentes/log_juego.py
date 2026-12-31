"""Fase de la partida leída del console.log del juego (`-condebug`).

No sustituye al HUD ni al broadcast: sirve para saber **si hay partida** y con qué
héroe, sin capturar la pantalla ni gastar API. Cuando el log no existe (juego sin
`-condebug`), todo esto queda en `None` y la app sigue como antes.
"""
import os
import re
import sys
import time

_RELATIVA = os.path.join("steamapps", "common", "Deadlock", "game", "citadel",
                         "console.log")
_LINUX = os.path.expanduser(
    "~/.local/share/Steam/steamapps/common/Deadlock/game/citadel/console.log")
_MACOS = os.path.expanduser(
    "~/Library/Application Support/Steam/steamapps/common/Deadlock/game/citadel/console.log")
_STEAM_MACOS = os.path.expanduser("~/Library/Application Support/Steam")
_VDF_PATH = re.compile(r'"path"\s+"((?:[^"\\]|\\.)*)"', re.IGNORECASE)
_STEAM_COMUNES_WIN = (r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam",
                      r"D:\SteamLibrary", r"E:\SteamLibrary", r"D:\Steam",
                      r"E:\Steam", r"F:\SteamLibrary")


def _rutas_desde_vdf(texto):
    """Rutas de librerías Steam que declara `libraryfolders.vdf` (función pura).

    Cada librería trae una línea `"path"  "D:\\SteamLibrary"`; en el VDF las barras
    invertidas van duplicadas y aquí se deshacen. Sin duplicados, en orden de aparición.
    """
    rutas = []
    for crudo in _VDF_PATH.findall(texto or ""):
        ruta = crudo.replace("\\\\", "\\").replace('\\"', '"')
        if ruta and ruta not in rutas:
            rutas.append(ruta)
    return rutas


def _steam_desde_registro():
    """Carpetas de Steam que dice el registro de Windows ([] fuera de Windows)."""
    if not sys.platform.startswith("win"):
        return []
    encontradas = []
    try:
        import winreg
    except ImportError:
        return encontradas
    for raiz, subclave, valor in (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam",
             "InstallPath"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
        try:
            with winreg.OpenKey(raiz, subclave) as clave:
                dato = winreg.QueryValueEx(clave, valor)[0]
        except OSError:
            continue
        if dato:
            ruta = os.path.normpath(str(dato))
            if ruta not in encontradas:
                encontradas.append(ruta)
    return encontradas


def _librerias(rutas_steam):
    """Las carpetas de Steam dadas más las librerías extra de su libraryfolders.vdf."""
    todas = []
    for base in rutas_steam:
        if base and base not in todas:
            todas.append(base)
        vdf = os.path.join(base, "steamapps", "libraryfolders.vdf")
        try:
            with open(vdf, encoding="utf-8", errors="replace") as f:
                texto = f.read()
        except OSError:
            continue
        for extra in _rutas_desde_vdf(texto):
            if extra not in todas:
                todas.append(extra)
    return todas


def buscar_console_log(rutas_steam=None):
    """Primer `console.log` de Deadlock que exista en esas instalaciones de Steam.

    `rutas_steam=None` usa el registro de Windows y las rutas comunes. Es independiente
    del sistema operativo para poder probarla en Linux con carpetas falsas. Devuelve
    None si no hay ninguno.
    """
    if rutas_steam is None:
        rutas_steam = _steam_desde_registro() + list(_STEAM_COMUNES_WIN)
        if sys.platform == "darwin":
            rutas_steam.append(_STEAM_MACOS)
    for libreria in _librerias(list(rutas_steam)):
        candidato = os.path.join(libreria, _RELATIVA)
        if os.path.isfile(candidato):
            return candidato
    return None


def ruta_default():
    """Dónde está el console.log: variable de entorno, Steam de Windows o la de Linux.

    1. `DEADLOCK_LOG` o `ABRAMS_LOG`, si apuntan a un archivo.
    2. Windows: instalación de Steam (registro + libraryfolders.vdf + rutas comunes).
    3. Linux: `~/.local/share/Steam/...` (lo de siempre, exista o no el archivo).
    """
    for nombre in ("DEADLOCK_LOG", "ABRAMS_LOG"):
        valor = os.environ.get(nombre)
        if valor and os.path.isfile(os.path.expanduser(valor)):
            return os.path.expanduser(valor)
    if sys.platform.startswith("win"):
        return buscar_console_log() or os.path.join(
            _STEAM_COMUNES_WIN[0], _RELATIVA)
    if sys.platform == "darwin":
        return buscar_console_log() or _MACOS
    return _LINUX


resolver_ruta = ruta_default

# Se resuelve al importar y los tests pueden hacer monkeypatch de `RUTA`.
RUTA = ruta_default()

_FASE = re.compile(r"ChangeGameState:\s+(\w+)\s+\((\d+)\)")
_CUENTA = re.compile(r"\[U:1:(\d+)\]")
_HEROE = re.compile(r"models/heroes(?:_wip|_staging)?/(\w+)/")
_LOBBY = re.compile(r"Lobby\s+(\d+)\s+for\s+Match\s+(\d+)\s+created")
# El mapa que el juego acaba de cargar. Es la señal que distingue una partida de verdad
# del hideout: el menú también pasa por HeroSelection y GameInProgress, así que la fase
# sola mentía (el panel decía «en partida» con Diego en el menú, 2026-11-15).
_MAPA = re.compile(r"Host activate: Loading \((\w+)\)")
# El juego escribe esto al cerrarse. Sin esta señal, el panel seguía diciendo «en partida»
# hasta que el log cumplía 90 s: el cierre es inmediato y se sabe.
_CIERRE = "Source2Shutdown"

_cache = {"mtime": None, "size": None, "pos": 0, "fase": None, "cuenta": None,
          "heroe": None, "lobby": None, "match": None, "mapa": None, "cerrado": False,
          "ts": 0.0}

# Un console.log más viejo que esto no describe la partida de ahora. El juego escribe
# constantemente mientras corre (red, entrada, recursos), así que 15 minutos sin una
# línea significan que el archivo se quedó congelado: sin `-condebug`, o con un log que
# el juego dejó de escribir.
#
# Pasó de verdad el 2026-11-20: el log quedó parado el 18 a las 21:37 y el coach creyó
# durante tres partidas seguidas que el juego seguía cerrado («esperando al juego» en el
# panel) y que la partida era la 139985779 de hacía 30 horas. Ninguna de las dos cosas se
# puede afirmar con un archivo que no se escribe; ahora se devuelve «no se sabe».
VIEJO_S = 900.0


def _desconocido():
    _cache.update({"mtime": None, "size": None, "pos": 0, "fase": None,
                   "cuenta": None, "heroe": None, "lobby": None,
                   "match": None, "mapa": None, "cerrado": False,
                   "ts": time.time()})
    return _cache


def _leer_desde(pos, tam):
    try:
        with open(RUTA, "rb") as f:
            f.seek(pos)
            return f.read(max(0, tam - pos)).decode("utf-8", "ignore")
    except OSError:
        return None


def actualizar(force=False):
    """Lee solo lo nuevo del log (o todo la primera vez). Devuelve el estado."""
    try:
        st = os.stat(RUTA)
    except OSError:
        return _desconocido()
    # Log congelado: nada de lo que dice vale como estado de ahora (ver VIEJO_S).
    if time.time() - st.st_mtime > VIEJO_S:
        return _desconocido()
    if (not force and _cache["mtime"] == st.st_mtime
            and _cache["size"] == st.st_size):
        return _cache
    if st.st_size < _cache["pos"]:          # el juego reescribió el archivo
        _cache["pos"] = 0
        _cache.update({"fase": None, "cuenta": None, "heroe": None,
                       "lobby": None, "match": None, "mapa": None, "cerrado": False})
    inicio = _cache["pos"] if _cache["pos"] else 0
    texto = _leer_desde(inicio, st.st_size)
    if texto is None:
        return _cache
    fases = _FASE.findall(texto)
    cuentas = _CUENTA.findall(texto)
    heroes = _HEROE.findall(texto)
    lobbies = _LOBBY.findall(texto)
    mapas = _MAPA.findall(texto)
    # ¿Lo último que pasó fue el cierre del juego o un evento de partida?
    cierre = texto.rfind(_CIERRE)
    if cierre >= 0:
        evento = max(texto.rfind("ChangeGameState:"), texto.rfind("Host activate:"))
        _cache["cerrado"] = cierre > evento
    elif "ChangeGameState:" in texto or "Host activate:" in texto:
        _cache["cerrado"] = False
    _cache.update({
        "mtime": st.st_mtime, "size": st.st_size, "pos": st.st_size,
        "fase": fases[-1][0] if fases else _cache.get("fase"),
        "cuenta": int(cuentas[-1]) if cuentas else _cache.get("cuenta"),
        "heroe": heroes[-1] if heroes else _cache.get("heroe"),
        "lobby": int(lobbies[-1][0]) if lobbies else _cache.get("lobby"),
        "match": int(lobbies[-1][1]) if lobbies else _cache.get("match"),
        "mapa": mapas[-1] if mapas else _cache.get("mapa"),
        "ts": time.time(),
    })
    return _cache


def disponible():
    """¿Hay log y sirve? Un archivo congelado no: se comporta como si no existiera."""
    f = frescura()
    return f is not None and f <= VIEJO_S


def mapa():
    """Último mapa cargado (`dl_hideout`, `dl_midtown`...), o None.

    Es la señal que de verdad separa menú de partida: el hideout del menú también pasa
    por HeroSelection y termina en `GameInProgress`, así que la fase sola decía «estás
    en partida» con el jugador en el menú (visto 2026-11-15).
    """
    return actualizar().get("mapa")


def en_menu():
    """True si el mapa cargado es el hideout del menú."""
    m = mapa()
    return bool(m) and str(m).lower().endswith("hideout")


def cerrado():
    """True si el juego se cerró después del último evento de partida."""
    return bool(actualizar().get("cerrado"))


def en_partida():
    """True solo con `GameInProgress` y un mapa que no sea el hideout."""
    if cerrado() or en_menu():
        return False
    return actualizar().get("fase") == "GameInProgress"


def fase():
    return actualizar().get("fase")


def frescura():
    """Segundos desde la última escritura del log, o None si no hay log.

    El juego escribe constantemente mientras corre (red, entrada, recursos): un log con
    minutos de antigüedad significa que el juego ya no está y que la última fase escrita
    no vale como estado actual.
    """
    try:
        return time.time() - os.path.getmtime(RUTA)
    except OSError:
        return None


def estado_ui(max_s=90.0):
    """('menu' | 'partida' | None, frescura_s): lo que el panel puede afirmar sin capturar.

    `None` = no hay log o está viejo: no se sabe, y no se inventa. Estar en el menú, en
    la cola o en el hideout no es `GameInProgress`, y eso no es un error.
    """
    f = frescura()
    if f is None or f > max_s:
        return None, f
    if cerrado():
        return None, f
    if en_menu():
        return "menu", f
    return ("partida" if actualizar().get("fase") == "GameInProgress" else "menu"), f


def match_id():
    return actualizar().get("match")


def cuenta():
    return actualizar().get("cuenta")


def heroe():
    return actualizar().get("heroe")
