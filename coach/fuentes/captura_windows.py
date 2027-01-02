"""Captura de pantalla en Windows. **No probado en un Windows real**: aquí solo hay Linux.

Por qué existe. La captura de KWin (`captura_kwin.py`) importa `gi` y habla D-Bus con
KWin: en Windows no existe ninguna de las dos. Este módulo es el backend que faltaba,
detrás de la misma interfaz que usa `CapturaCompartida`: una función sin argumentos que
devuelve una imagen PIL en RGB (o `None` si no hay cuadro).

Qué usa, en orden:

1. **`dxcam`** si está instalado: DXGI Desktop Duplication, sin borde del sistema. Es la
   opción documentada en `docs/WINDOWS.md`. Si `grab()` falla por pérdida de sesión o de
   acceso (`ACCESS_LOST`, `COMError`: bloqueo de pantalla, cambio de resolución, UAC) la
   cámara se recrea una vez, limpiamente.
2. **`mss`** si está: `BitBlt` por GDI. Más lento, pero funciona en cualquier Windows sin
   privilegios especiales. Un capturador por hilo (los handles de GDI no se comparten).
3. Si no hay ninguna: `RuntimeError` con el comando exacto para instalar, no un
   `ImportError` a medio camino.

Además da lo que el resto del coach necesita para no asumir un escritorio de 4480×1440:

- `activar_dpi_consciente()`: sin esto, con escalado de pantalla al 125 %/150 % Windows
  miente sobre las coordenadas y las cajas del HUD caen en otro sitio.
- `salidas()`: los monitores, en el mismo formato que `captura_bajo_demanda`.
- `capturar(x, y, w, h)` y `capturar_escritorio()`: lo mismo que `captura_kwin`.

Política: solo se **lee la imagen de la pantalla** (DXGI/GDI). Nada de leer la memoria del
juego, inyectar ni sintetizar entrada. Ver `POLITICA.md`.

Lo que **no** hace y no puede hacer desde aquí: medir milisegundos por cuadro en un juego
real, ni comprobar que respeta el juego en pantalla completa. Eso necesita una máquina
Windows, y hasta que exista, cualquier cifra de este módulo sería inventada.
"""
from __future__ import annotations

import sys
import threading

__all__ = ["backend", "disponible", "motivo", "activar_dpi_consciente", "salidas",
           "capturar", "capturar_escritorio", "elegir_primario", "salida_de_punto",
           "formatear_salidas", "pantalla_primaria"]

MONITORINFOF_PRIMARY = 0x1

_LOCAL = threading.local()          # capturador de mss por hilo
_CAMARAS: dict = {}                 # idx de salida -> camara dxcam
_ULTIMO_DX: dict = {}               # idx de salida -> último cuadro (numpy BGR)
_LOCK_DX = threading.Lock()
_DPI = {"hecho": False, "modo": None}


# ---------------------------------------------------------------- lógica pura
def formatear_salidas(monitores) -> list[tuple]:
    """[(nombre, x, y, ancho, alto, prioridad)] desde [(nombre, izq, arr, der, aba, flags)].

    Prioridad 1 para el monitor primario (`MONITORINFOF_PRIMARY`) y 2 para el resto: el
    mismo contrato que `captura_bajo_demanda._parsear_salidas()`. Es pura para poder
    probarla en Linux con monitores inventados. Respeta el orden de enumeración.
    """
    salida = []
    for nombre, izq, arr, der, aba, flags in monitores:
        prioridad = 1 if int(flags) & MONITORINFOF_PRIMARY else 2
        salida.append((str(nombre), int(izq), int(arr), int(der) - int(izq),
                       int(aba) - int(arr), prioridad))
    return salida


def elegir_primario(lista) -> tuple | None:
    """El monitor primario: prioridad 1; si no hay marca, el primero de la lista."""
    if not lista:
        return None
    for s in lista:
        if s[5] == 1:
            return s
    return lista[0]


def salida_de_punto(lista, x, y) -> tuple | None:
    """La salida que contiene el punto (x, y) del escritorio, o la primaria."""
    for s in lista or []:
        if s[1] <= x < s[1] + s[3] and s[2] <= y < s[2] + s[4]:
            return s
    return elegir_primario(lista)


# ---------------------------------------------------------------- disponibilidad
def motivo() -> str:
    """Por qué no se puede capturar aquí, en una línea."""
    if not sys.platform.startswith("win"):
        return f"captura de Windows pedida en {sys.platform}"
    try:
        import dxcam  # noqa: F401
        return "dxcam"
    except Exception:                                       # noqa: BLE001
        pass
    try:
        import mss  # noqa: F401
        return "mss"
    except Exception:                                       # noqa: BLE001
        return "sin dxcam ni mss: pip install dxcam (o mss)"


def disponible() -> bool:
    return motivo() in ("dxcam", "mss")


# ---------------------------------------------------------------- DPI
def activar_dpi_consciente() -> str | None:
    """Pide a Windows coordenadas reales en pantallas escaladas (best-effort).

    Intenta `SetProcessDpiAwarenessContext(-4)` (Per-Monitor V2), luego
    `SetProcessDpiAwareness(2)` (shcore) y por último `SetProcessDPIAware()`. Devuelve el
    método que funcionó o None. No hace nada fuera de Windows, y no falla nunca: si el
    proceso ya tenía una consciencia fijada (manifiesto), Windows devuelve error y se
    queda la que había.
    """
    if not sys.platform.startswith("win"):
        return None
    if _DPI["hecho"]:
        return _DPI["modo"]
    _DPI["hecho"] = True
    try:
        import ctypes
        user32 = ctypes.windll.user32
        try:
            user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
            user32.SetProcessDpiAwarenessContext.restype = ctypes.c_bool
            if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                _DPI["modo"] = "per-monitor-v2"
                return _DPI["modo"]
        except (AttributeError, OSError):
            pass
        try:
            if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
                _DPI["modo"] = "per-monitor"
                return _DPI["modo"]
        except (AttributeError, OSError):
            pass
        try:
            if user32.SetProcessDPIAware():
                _DPI["modo"] = "system"
        except (AttributeError, OSError):
            pass
    except Exception:                                       # noqa: BLE001
        pass
    return _DPI["modo"]


# ---------------------------------------------------------------- monitores
def _monitores_win32() -> list[tuple]:
    """[(nombre, izq, arr, der, aba, flags)] con EnumDisplayMonitors + GetMonitorInfoW."""
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD),
                    ("szDevice", ctypes.c_wchar * 32)]

    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, proc,
                                           wintypes.LPARAM]
    user32.EnumDisplayMonitors.restype = wintypes.BOOL
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = wintypes.BOOL
    encontrados = []

    def _cb(hmon, _hdc, _rect, _datos):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            r = info.rcMonitor
            encontrados.append((info.szDevice, r.left, r.top, r.right, r.bottom,
                                info.dwFlags))
        return True

    cb = proc(_cb)                      # referencia viva mientras dura la enumeración
    user32.EnumDisplayMonitors(None, None, cb, 0)
    return encontrados


def salidas() -> list[tuple]:
    """Los monitores conectados: [(nombre, x, y, ancho, alto, prioridad)].

    Mismo formato que `captura_bajo_demanda._parsear_salidas()`. Lista vacía fuera de
    Windows o si la consulta falla (quien llama decide el plan B).
    """
    if not sys.platform.startswith("win"):
        return []
    activar_dpi_consciente()
    try:
        return formatear_salidas(_monitores_win32())
    except Exception:                                       # noqa: BLE001
        return []


def pantalla_primaria() -> tuple[int, int] | None:
    """(ancho, alto) del monitor primario, o None si no se puede saber."""
    if not sys.platform.startswith("win"):
        return None
    primario = elegir_primario(salidas())
    if primario:
        return primario[3], primario[4]
    try:
        import ctypes
        activar_dpi_consciente()
        ancho = ctypes.windll.user32.GetSystemMetrics(0)
        alto = ctypes.windll.user32.GetSystemMetrics(1)
        return (ancho, alto) if ancho > 0 and alto > 0 else None
    except Exception:                                       # noqa: BLE001
        return None


# ---------------------------------------------------------------- backends
def _importar_dxcam():
    try:
        import dxcam
        return dxcam
    except Exception:                                       # noqa: BLE001
        return None


def _importar_mss():
    try:
        import mss
        return mss
    except Exception:                                       # noqa: BLE001
        return None


def _a_pil_bgr(cuadro):
    from PIL import Image
    return Image.fromarray(cuadro[:, :, :3][:, :, ::-1])    # BGR -> RGB


def _camara_dx(dxcam, idx):
    camara = _CAMARAS.get(idx)
    if camara is None:
        try:
            camara = dxcam.create(output_idx=idx, output_color="BGR")
        except TypeError:                   # dxcam viejo sin output_color
            camara = dxcam.create(output_idx=idx)
        if camara is None:
            raise RuntimeError("dxcam no encontró una salida de escritorio")
        _CAMARAS[idx] = camara
    return camara


def _soltar_camara_dx(idx):
    camara = _CAMARAS.pop(idx, None)
    _ULTIMO_DX.pop(idx, None)
    if camara is None:
        return
    for nombre in ("stop", "release"):
        try:
            getattr(camara, nombre)()
        except Exception:                                   # noqa: BLE001
            pass


def _error_de_sesion(exc) -> bool:
    """¿El fallo de DXGI es de sesión/acceso (se arregla recreando la cámara)?"""
    texto = f"{type(exc).__name__} {exc}".upper()
    return ("COMERROR" in texto or "ACCESS_LOST" in texto or "ACCESSLOST" in texto
            or "DXGI_ERROR" in texto or "0X887A" in texto)


def _grab_dx(dxcam, idx):
    """Último cuadro BGR de la salida `idx`. Recrea la cámara 1 vez si se perdió.

    `grab()` devuelve None cuando no hay cuadro nuevo (pantalla quieta): se reutiliza el
    último para que una petición bajo demanda nunca se quede sin imagen.
    """
    with _LOCK_DX:
        for intento in (0, 1):
            try:
                cuadro = _camara_dx(dxcam, idx).grab()
            except Exception as exc:                        # noqa: BLE001
                if intento == 0 and _error_de_sesion(exc):
                    _soltar_camara_dx(idx)
                    continue
                raise
            if cuadro is None:
                return _ULTIMO_DX.get(idx)
            _ULTIMO_DX[idx] = cuadro
            return cuadro
    return None


def _capturador_mss(mss):
    sct = getattr(_LOCAL, "sct", None)
    if sct is None:
        sct = mss.mss()
        _LOCAL.sct = sct
    return sct


def _grab_mss(mss, region):
    """PIL RGB de la región del escritorio {'left','top','width','height'} por GDI."""
    from PIL import Image
    try:
        sct = _capturador_mss(mss)
        bruto = sct.grab(region)
    except Exception:                                       # noqa: BLE001
        prev = getattr(_LOCAL, "sct", None)
        if prev is not None:
            try:
                prev.close()
            except Exception:                               # noqa: BLE001
                pass
        _LOCAL.sct = None           # los handles GDI se pierden con el escritorio
        sct = _capturador_mss(mss)
        bruto = sct.grab(region)
    return Image.frombytes("RGB", bruto.size, bruto.bgra, "raw", "BGRX")


def _recortar(imagen, caja):
    """Recorta (izq, arr, der, aba) del cuadro, ajustando a sus bordes."""
    izq, arr, der, aba = caja
    izq, arr = max(0, izq), max(0, arr)
    der, aba = min(imagen.width, der), min(imagen.height, aba)
    if der <= izq or aba <= arr:
        return None
    if (izq, arr, der, aba) == (0, 0, imagen.width, imagen.height):
        return imagen
    return imagen.crop((izq, arr, der, aba))


def _capturar_dx(dxcam, x, y, w, h):
    lista = salidas()
    salida = salida_de_punto(lista, x, y)
    idx = lista.index(salida) if salida in lista else 0
    cuadro = _grab_dx(dxcam, idx)
    if cuadro is None:
        return None
    imagen = _a_pil_bgr(cuadro)
    if salida and imagen.size != (salida[3], salida[4]):
        raise RuntimeError("tamaño DXGI distinto al monitor esperado")
    ox, oy = (salida[1], salida[2]) if salida else (0, 0)
    return _recortar(imagen, (x - ox, y - oy, x - ox + w, y - oy + h))


def capturar(x, y, w, h):
    """PIL RGB de la región (x, y, w, h) del escritorio, o None si no hay cuadro.

    Mismo contrato que `captura_kwin.capturar`. Con un solo monitor usa `dxcam` si está;
    con varios monitores prefiere `mss` porque el orden de `EnumDisplayMonitors` no tiene
    por qué coincidir con `output_idx` de DXGI (especialmente en GPU híbrida).
    """
    if not sys.platform.startswith("win"):
        raise RuntimeError(f"captura de Windows no disponible: {motivo()}")
    activar_dpi_consciente()
    x, y, w, h = int(x), int(y), max(1, int(w)), max(1, int(h))
    dxcam = _importar_dxcam()
    if dxcam is not None and len(salidas()) <= 1:
        try:
            imagen = _capturar_dx(dxcam, x, y, w, h)
            # Cámara recién recreada y pantalla quieta: DXGI no da nada hasta que algo cambie.
            if imagen is not None or _importar_mss() is None:
                return imagen
        except Exception:                                   # noqa: BLE001
            if _importar_mss() is None:
                raise
    mss = _importar_mss()
    if mss is None:
        raise RuntimeError(
            "ni dxcam ni mss instalados en Windows: pip install dxcam (recomendado) "
            "o pip install mss")
    return _grab_mss(mss, {"left": x, "top": y, "width": w, "height": h})


def capturar_escritorio():
    """PIL RGB del escritorio completo (todos los monitores) con `mss`, o del primario.

    Con `mss` es `monitors[0]` (el escritorio virtual). Con solo `dxcam` se devuelve el
    monitor primario: DXGI duplica una salida por cámara.
    """
    if not sys.platform.startswith("win"):
        raise RuntimeError(f"captura de Windows no disponible: {motivo()}")
    activar_dpi_consciente()
    mss = _importar_mss()
    if mss is not None:
        try:
            return _grab_mss(mss, _capturador_mss(mss).monitors[0])
        except Exception:                                   # noqa: BLE001
            if _importar_dxcam() is None:
                raise
    dxcam = _importar_dxcam()
    if dxcam is None:
        raise RuntimeError(
            "ni dxcam ni mss instalados en Windows: pip install dxcam (recomendado) "
            "o pip install mss")
    primario = elegir_primario(salidas())
    if primario is None:
        cuadro = _grab_dx(dxcam, 0)
        return _a_pil_bgr(cuadro) if cuadro is not None else None
    return _capturar_dx(dxcam, primario[1], primario[2], primario[3], primario[4])


def backend(region=None):
    """Devuelve la función de captura. Lanza RuntimeError si no hay backend real.

    Sin `region`, cada llamada devuelve el monitor primario completo. Con
    `region=(x, y, ancho, alto)` (coordenadas del escritorio), solo esa caja.
    """
    if not sys.platform.startswith("win"):
        raise RuntimeError(f"captura de Windows no disponible: {motivo()}")
    dxcam = _importar_dxcam()
    mss = _importar_mss()
    if dxcam is None and mss is None:
        raise RuntimeError(
            "ni dxcam ni mss instalados en Windows: pip install dxcam (recomendado) "
            "o pip install mss")
    activar_dpi_consciente()
    if dxcam is not None:
        # Falla temprano (al arrancar, no a media partida) si DXGI no da salida.
        try:
            _camara_dx(dxcam, 0)
        except Exception:                                   # noqa: BLE001
            if mss is None:
                raise

    def _cuadro():
        if region is not None:
            return capturar(*region)
        primario = elegir_primario(salidas())
        if primario is not None:
            return capturar(primario[1], primario[2], primario[3], primario[4])
        return capturar_escritorio()

    return _cuadro
