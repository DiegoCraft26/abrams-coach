"""Entorno y partida simulada: lo que permite arrancar sin el juego abierto.

Son los bloques que estaban sueltos al principio de run.py. Sin dependencias de
la app: solo `systemctl`/`ps` para mirar el entorno y el catálogo para el demo.
"""
import glob
import json
import os
import subprocess
import sys
import time

_RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ruta_datos(nombre):
    return os.path.join(_RAIZ, "data", nombre)


def leer_conocimiento():
    """Ítems del catálogo; {} si el archivo falta o está roto."""
    try:
        with open(ruta_datos("conocimiento.json"), encoding="utf-8") as f:
            return json.load(f).get("items") or {}
    except Exception:
        return {}


def aviso_vram():
    """Si el modelo local está cargado, avisa: compite por la GPU con el juego."""
    try:
        estado = subprocess.run(["systemctl", "--user", "is-active", "llama-server.service"],
                                capture_output=True, text=True, timeout=5).stdout.strip()
        if estado != "active":
            return
        vram = 0
        for ruta in glob.glob("/sys/class/drm/card*/device/mem_info_vram_used"):
            try:
                vram = max(vram, int(open(ruta).read()) / 1048576)
            except Exception:
                pass
        print(f"AVISO: llama-server está activo y usa {vram:.0f} MB de VRAM.")
        print("       Eso le quita memoria a Deadlock. Páralo con:")
        print("       ./modo_juego.sh on   (o systemctl --user stop llama-server)")
    except Exception:
        pass


_JUEGO = {"ts": 0.0, "abierto": True}
VIDA_JUEGO_S = 2.0


def _buscar_en_proc():
    """True/False mirando /proc, o None si /proc no está disponible.

    Antes esto era un `subprocess.run(["ps", "-eo", "args"])` por llamada. Con el bucle
    principal, el hilo del HUD y el de descubrimiento preguntando cada pocos segundos,
    eran ~50 ms de CPU por segundo solo en lanzar `ps`: el 5 % de un núcleo medido el
    2026-11-15 con el juego cerrado. Leer /proc cuesta microsegundos.
    """
    buscados = (b"deadlock.exe", b"deadlock/game/bin", b"project8")
    try:
        pids = os.listdir("/proc")
    except OSError:
        return None
    for pid in pids:
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                linea = f.read().lower()
        except OSError:
            continue
        if any(b in linea for b in buscados):
            return True
    return False


_NOMBRES_WIN = ("deadlock.exe", "project8.exe")


def _nombres_ctypes_windows():
    """Nombres (minúsculas) de los procesos en ejecución vía Toolhelp32, o None.

    Solo enumera con `CreateToolhelp32Snapshot` / `Process32FirstW` / `Process32NextW`:
    no abre ningún handle al proceso del juego (ni `PROCESS_VM_READ` ni nada), así que
    no lee su memoria. Es lo mismo que hace el Administrador de tareas para la lista.
    """
    import ctypes
    from ctypes import wintypes

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
                    ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t),
                    ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL

    TH32CS_SNAPPROCESS = 0x2
    invalido = ctypes.c_void_p(-1).value
    instantanea = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if instantanea is None or instantanea == invalido:
        return None
    nombres = []
    try:
        entrada = PROCESSENTRY32W()
        entrada.dwSize = ctypes.sizeof(PROCESSENTRY32W)
        ok = k32.Process32FirstW(instantanea, ctypes.byref(entrada))
        while ok:
            nombres.append(entrada.szExeFile.lower())
            ok = k32.Process32NextW(instantanea, ctypes.byref(entrada))
    finally:
        k32.CloseHandle(instantanea)
    return nombres


def _buscar_en_windows():
    """True/False si corre deadlock.exe o project8.exe en Windows, o None si no se sabe.

    Primero ctypes (sin subprocesos); si falla, `tasklist /FI "IMAGENAME eq ..."`.
    Fuera de Windows devuelve None.
    """
    if not sys.platform.startswith("win"):
        return None
    try:
        nombres = _nombres_ctypes_windows()
        if nombres is not None:
            return any(n in _NOMBRES_WIN for n in nombres)
    except Exception:                                       # noqa: BLE001
        pass
    try:
        for imagen in _NOMBRES_WIN:
            salida = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq {imagen}", "/NH"],
                capture_output=True, text=True, timeout=5).stdout.lower()
            if imagen in salida:
                return True
        return False
    except Exception:                                       # noqa: BLE001
        return None


def juego_abierto(usar_cache=True):
    """¿Está corriendo Deadlock? Si no, no tiene sentido capturar pantalla.

    `comm` del proceso es steam.exe/wine, no deadlock; hay que mirar los args. Se cachea
    dos segundos porque la respuesta no cambia más rápido que eso y lo preguntan tres
    hilos distintos.
    """
    ahora = time.time()
    if usar_cache and ahora - _JUEGO["ts"] < VIDA_JUEGO_S:
        return _JUEGO["abierto"]
    if sys.platform.startswith("win"):
        resultado = _buscar_en_windows()
        if resultado is None:
            resultado = True          # no se pudo mirar: no se apaga la captura a ciegas
        _JUEGO.update({"ts": ahora, "abierto": resultado})
        return resultado
    resultado = _buscar_en_proc()
    if resultado is None:
        try:
            salida = subprocess.run(["ps", "-eo", "args"], capture_output=True,
                                    text=True, timeout=5).stdout.lower()
            resultado = any(n in salida for n in ("deadlock.exe", "deadlock/game/bin",
                                                  "project8"))
        except Exception:                                       # noqa: BLE001
            resultado = True
    _JUEGO.update({"ts": ahora, "abierto": resultado})
    return resultado


def inventario_simulado(t):
    """Inventario plausible de Abrams según el minuto."""
    conoc = leer_conocimiento()
    disponibles = [i for i, d in conoc.items() if (d["costo"] or 0) <= 1600]
    disponibles.sort(key=lambda i: -conoc[i]["lift_residual"])
    if t < 600:
        return disponibles[:2]
    if t < 1200:
        return disponibles[:4]
    return disponibles[:6]


def estado_simulado(t):
    """Partida plausible para probar el motor y la UI.

    Los héroes son reales a propósito: con nombres inventados ("a2", "e0") el panel web
    pedía /icono-heroe/a2 y dejaba una imagen rota, que hacía fallar la puerta de
    calidad de la UI. Detectado el 2026-11-07.
    """
    progreso = t / 2400
    almas = int(300 + progreso * 12000)
    enemigos = [{"heroe": h, "almas": int(almas * (0.85 + 0.05 * i))}
                for i, h in enumerate(["haze", "lash", "seven", "bebop", "wraith"])]
    return {
        "t": t,
        # Oro sin gastar plausible: sin esto el demo no puede pagar nada y el panel
        # se queda siempre en AHORRAR, que no enseña el estado normal.
        "yo": {"heroe": "Abrams", "almas": almas, "oro": int(almas * 0.40),
               "items": inventario_simulado(t)},
        "aliados": [{"heroe": "kelvin", "almas": int(almas * 0.9)},
                    {"heroe": "dynamo", "almas": int(almas * 0.8)}],
        "enemigos": enemigos,
        "confianza": 0.9,
        "fuente": "simulado",
    }
