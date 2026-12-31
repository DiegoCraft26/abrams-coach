"""Elige el backend de captura que corresponde a este sistema y escritorio.

Un solo lugar decide. Los lectores (HUD, marcador, lector, visión) piden aquí y no
vuelven a preguntar `sys.platform` ni a importar `captura_kwin` a mano.

Cadena de preferencia:

- Windows: `captura_windows` (DXGI y si no mss).
- macOS: `mss` si está; si no, `screencapture` (viene con el sistema).
- Linux Wayland:
    KDE → KWin ScreenShot2 por D-Bus (~40 ms, por región);
    Sway/Hyprland/wlroots → `grim` (por región);
    GNOME → `gnome-screenshot`;
    KDE sin D-Bus o XWayland → `spectacle`;
    X11/XWayland → `mss` como último recurso.
- Linux X11: KWin si contesta; si no `mss` (XGetImage), `spectacle`, `import`.

Se puede forzar con `DEADLOCK_COACH_CAPTURA=kwin|grim|gnome|spectacle|mss|windows|
screencapture|import`. `abrams-coach listo` llama a `diagnostico()` y dice cuál quedó
activo, cuáles están disponibles y qué falta.
"""
from __future__ import annotations

import os
import shutil
import sys
import threading
import time

from . import captura_cli as C

_CACHE = {"clave": None, "modulo": None, "elegido": None}
_LOCK = threading.Lock()
_SALIDAS = {"ts": 0.0, "lista": [], "clave": None}
_VIDA_SALIDAS_S = 120.0

NOMBRES = ("kwin", "grim", "gnome", "spectacle", "mss", "windows", "macos",
           "screencapture", "import")
_ALIAS = {
    "gnome-screenshot": "gnome", "gnome_screenshot": "gnome",
    "screencapture": "screencapture", "screenshot": "screencapture",
    "quartz": "macos", "win": "windows", "dxgi": "windows", "gdi": "windows",
    "x11": "mss", "mss-x11": "mss", "wayland": "grim",
}


def sistema() -> str:
    """«windows», «macos» o «linux» (según `sys.platform`)."""
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def escritorio() -> str:
    """Identificador legible del escritorio actual (kde, gnome, sway, hyprland, x11...)."""
    if sistema() == "windows":
        return "windows"
    if sistema() == "macos":
        return "macos"
    entorno = (os.environ.get("XDG_CURRENT_DESKTOP", "") + " " +
               os.environ.get("XDG_SESSION_DESKTOP", "")).lower()
    if "kde" in entorno:
        return "kde"
    if "gnome" in entorno or "ubuntu" in entorno:
        return "gnome"
    if os.environ.get("SWAYSOCK") or "sway" in entorno:
        return "sway"
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") or "hyprland" in entorno:
        return "hyprland"
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "desconocido"


def _kwin():
    try:
        from . import captura_kwin
        return captura_kwin
    except Exception:                                       # noqa: BLE001
        return None


def _windows():
    try:
        from . import captura_windows
        return captura_windows
    except Exception:                                       # noqa: BLE001
        return None


def _fabrica(nombre):
    """Instancia o módulo para un nombre de backend (sin comprobar disponibilidad)."""
    nombre = _ALIAS.get(nombre, nombre)
    if nombre == "kwin":
        return _kwin()
    if nombre == "windows":
        return _windows()
    if nombre == "grim":
        return C.captura_grim()
    if nombre == "gnome":
        return C.captura_gnome()
    if nombre == "spectacle":
        return C.captura_spectacle()
    if nombre == "mss":
        return C.CapturaMSS("mss")
    if nombre == "macos":
        mss = C.CapturaMSS("mss-macos")
        if mss.disponible():
            return mss
        return C.captura_screencapture()
    if nombre == "screencapture":
        return C.captura_screencapture()
    if nombre == "import":
        return C.captura_import()
    return None


def _candidatos() -> list[str]:
    """Nombres en orden de preferencia para este sistema/escritorio."""
    forzado = os.environ.get("DEADLOCK_COACH_CAPTURA", "").strip().lower()
    if forzado and forzado != "auto":
        return [_ALIAS.get(forzado, forzado)]
    s = sistema()
    if s == "windows":
        return ["windows"]
    if s == "macos":
        return ["macos", "screencapture"]
    escritorio_actual = escritorio()
    wayland = bool(os.environ.get("WAYLAND_DISPLAY"))
    cadena = []
    if wayland:
        # KWin contesta si estamos en KDE; en GNOME/Sway/wlroots tarda un no corto y
        # sigue la cadena. Va primero porque en KDE es el backend rápido por región.
        cadena.append("kwin")
        if escritorio_actual in ("sway", "hyprland"):
            cadena.append("grim")
        if escritorio_actual == "gnome":
            cadena.append("gnome")
        cadena += ["grim", "gnome", "spectacle"]
        if os.environ.get("DISPLAY"):
            cadena.append("mss")         # XWayland/Proton: mejor que nada
    else:
        if escritorio_actual == "kde":
            cadena += ["kwin", "spectacle"]
        cadena += ["mss", "spectacle", "import"]
    # Sin duplicados, en orden.
    return [x for i, x in enumerate(cadena) if x not in cadena[:i]]


def _disponible(modulo) -> bool:
    if modulo is None:
        return False
    try:
        return bool(modulo.disponible())
    except Exception:                                       # noqa: BLE001
        return False


def _clave_entorno():
    return (sistema(), escritorio(), os.environ.get("DISPLAY"),
            os.environ.get("WAYLAND_DISPLAY"),
            os.environ.get("DEADLOCK_COACH_CAPTURA"))


def elegido():
    """(nombre, modulo) del backend activo, o (None, None). Se decide una vez."""
    clave = _clave_entorno()
    with _LOCK:
        if _CACHE["clave"] == clave and (_CACHE["modulo"] is not None
                                         or _CACHE["elegido"] is not None):
            return _CACHE["elegido"], _CACHE["modulo"]
        _CACHE.update({"clave": clave, "modulo": None, "elegido": None})
        for nombre in _candidatos():
            modulo = _fabrica(nombre)
            if _disponible(modulo):
                _CACHE.update({"elegido": nombre, "modulo": modulo})
                return nombre, modulo
        _CACHE.update({"elegido": None, "modulo": None})
        return None, None


def reiniciar():
    """Olvida la elección (pruebas o cambio de entorno en la misma sesión)."""
    with _LOCK:
        _CACHE.update({"clave": None, "modulo": None, "elegido": None})
    _SALIDAS.update({"ts": 0.0, "lista": [], "clave": None})


def disponible() -> bool:
    return elegido()[1] is not None


def motivo() -> str:
    """Nombre del backend activo, o por qué no hay ninguno."""
    nombre, modulo = elegido()
    if modulo is not None:
        return nombre
    errores = []
    for n in _candidatos():
        m = _fabrica(n)
        if m is None:
            errores.append(f"{n}: no existe en este sistema")
        else:
            try:
                errores.append(f"{n}: {m.motivo()}")
            except Exception as exc:                        # noqa: BLE001
                errores.append(f"{n}: {type(exc).__name__}")
    return "ninguno (" + "; ".join(errores) + ")" if errores else "ninguno"


def _salidas_backend(nombre_activo, modulo):
    """Monitores del backend activo, con respaldo por sistema."""
    if hasattr(modulo, "salidas"):
        try:
            lista = modulo.salidas()
            if lista:
                return lista
        except Exception:                                   # noqa: BLE001
            pass
    s = sistema()
    if s == "windows":
        try:
            return modulo.salidas()
        except Exception:                                   # noqa: BLE001
            return []
    if s == "linux":
        lista = C.monitores_linux()
        if lista:
            return lista
        if "kde" in nombre_activo:
            return C.monitores_kscreen() or C.monitores_xrandr()
    if s == "macos":
        return C.monitores_mss()
    return []


def salidas(forzar=False) -> list[tuple]:
    """[(nombre, x, y, ancho, alto, prioridad)] de los monitores. Cachea 2 min.

    Si el backend no sabe enumerar (p. ej. `gnome-screenshot` sin kscreen/xrandr),
    se mide con un cuadro completo para no asumir un escritorio de 4480×1440.
    """
    nombre, modulo = elegido()
    clave = (nombre, escritorio(), os.environ.get("DISPLAY"),
             os.environ.get("WAYLAND_DISPLAY"))
    ahora = time.time()
    with _LOCK:
        if (not forzar and _SALIDAS["lista"] and _SALIDAS["clave"] == clave
                and ahora - _SALIDAS["ts"] < _VIDA_SALIDAS_S):
            return list(_SALIDAS["lista"])
    lista = _salidas_backend(nombre, modulo) if modulo is not None else []
    if not lista and modulo is not None:
        try:
            im = modulo.capturar_escritorio()
            if im is not None:
                lista = [("pantalla", 0, 0, im.width, im.height, 1)]
        except Exception:                                   # noqa: BLE001
            lista = []
    if lista:
        lista = [tuple(s) for s in lista]
        with _LOCK:
            _SALIDAS.update({"ts": ahora, "lista": lista, "clave": clave})
    return list(lista)


def formatear_salidas(monitores) -> list[tuple]:
    """[(nombre, izq, arr, der, aba, flags)] -> formato con ancho/alto."""
    salida = []
    for nombre, izq, arr, der, aba, flags in monitores:
        salida.append((str(nombre), int(izq), int(arr), int(der) - int(izq),
                       int(aba) - int(arr), 1 if int(flags) & 1 else 2))
    return salida


def elegir_primario(lista) -> tuple | None:
    if not lista:
        return None
    for s in lista:
        if s[5] == 1:
            return s
    return lista[0]


def salida_de_punto(lista, x, y) -> tuple | None:
    for s in lista or []:
        if s[1] <= x < s[1] + s[3] and s[2] <= y < s[2] + s[4]:
            return s
    return elegir_primario(lista)


def pantalla_primaria() -> tuple[int, int] | None:
    p = elegir_primario(salidas())
    return (p[3], p[4]) if p else None


def activar_dpi_consciente() -> str | None:
    """En Windows, pide coordenadas reales en pantallas escaladas. Aquí no-op."""
    if sistema() == "windows":
        try:
            from . import captura_windows
            return captura_windows.activar_dpi_consciente()
        except Exception:                                   # noqa: BLE001
            pass
    return None


def capturar(x, y, ancho, alto):
    """PIL RGB de la caja (x, y, ancho, alto), o None. Nunca lanza."""
    _, modulo = elegido()
    if modulo is None:
        return None
    try:
        return modulo.capturar(x, y, ancho, alto)
    except Exception:                                       # noqa: BLE001
        return None


def capturar_escritorio():
    """PIL RGB del escritorio completo, o None. Nunca lanza."""
    _, modulo = elegido()
    if modulo is None:
        return None
    try:
        return modulo.capturar_escritorio()
    except Exception:                                       # noqa: BLE001
        return None


def backend(region=None):
    """Función de captura sin argumentos, o lanza RuntimeError con el motivo.

    Sin `region`, devuelve el monitor primario (o el escritorio si no se sabe cuál es).
    """
    nombre, modulo = elegido()
    if modulo is None:
        etiqueta = {"windows": "captura de Windows", "macos": "captura de macOS",
                    "linux": "captura de Linux"}.get(sistema(), "captura de pantalla")
        raise RuntimeError(f"{etiqueta} no disponible: {motivo()}")
    activar_dpi_consciente()

    def _cuadro():
        if region is not None:
            return capturar(*region)
        primario = elegir_primario(salidas())
        if primario:
            return capturar(primario[1], primario[2], primario[3], primario[4])
        return capturar_escritorio()

    return _cuadro


def diagnostico() -> dict:
    """Estado legible para `listo`: activo, disponibles, monitores y sugerencia."""
    nombre, modulo = elegido()
    s, e = sistema(), escritorio()
    disponibles = []
    for n in _candidatos():
        m = _fabrica(n)
        if _disponible(m):
            disponibles.append(n)
    sugerencia = ""
    if modulo is None:
        if s == "linux":
            if e in ("sway", "hyprland"):
                sugerencia = "instala grim (Sway/Hyprland): sudo pacman -S grim  /  sudo apt install grim"
            elif e == "gnome":
                sugerencia = "instala gnome-screenshot o usa el portal: sudo apt install gnome-screenshot"
            else:
                sugerencia = "instala grim, spectacle o mss; ver docs/INSTALACION.md"
        elif s == "windows":
            sugerencia = "pip install mss (o dxcam); ver docs/WINDOWS.md"
        elif s == "macos":
            sugerencia = "da permiso de Grabación de pantalla a la terminal/Python (Ajustes → Privacidad)"
    return {
        "sistema": s, "escritorio": e, "activo": nombre, "motivo": motivo(),
        "disponibles": disponibles, "monitores": salidas(),
        "sugerencia": sugerencia,
    }
