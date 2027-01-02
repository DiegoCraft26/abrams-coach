"""Dónde viven las cosas: en el repo, o en un paquete congelado con PyInstaller.

Dos raíces distintas, porque en un paquete instalado no coinciden:

- `raiz_datos()`: lo que **viene con el programa** y solo se lee (`data/`, `config/`,
  `LICENSE`, `NOTICE`, `CHANGELOG.md`, los guiones de `herramientas/`). En el repo es la
  raíz del repo; congelado (`--onedir`) es `sys._MEIPASS` (la carpeta `_internal`).
- `raiz_usuario()`: lo que **escribe el usuario o el programa** (`salida/`, `datos/`,
  `.cuenta`, `config/coach.yaml` editable). En el repo es la misma raíz del repo (nada
  cambia para quien desarrolla); congelado en Windows es `%LOCALAPPDATA%\\DeadlockCoach`,
  para que ninguna escritura falle aunque la carpeta del programa sea de solo lectura.
  `DEADLOCK_COACH_HOME` lo fuerza (pruebas, instalaciones portables).

Congelado, `sys.executable` es `deadlock-coach.exe`, no `python.exe`: lanzar
`[sys.executable, "run.py"]` ejecutaría el .exe con un argumento que no entiende. Por eso
los procesos propios se lanzan con `cmd_interno("_run", ...)`: en el repo da
`[python, <script>, ...]` (igual que siempre); congelado da `[exe, "_run", ...]` y
`deadlock_coach.py` lo despacha con `ejecutar_interno`, sin Python instalado.

Este módulo no toca el juego: solo resuelve rutas y arma líneas de órdenes.
"""
from __future__ import annotations

import contextlib
import os
import runpy
import sys
from pathlib import Path

NOMBRE_CARPETA_USUARIO = "DeadlockCoach"

#: Subcomando interno -> guion relativo a `raiz_datos()`. Los que dependen de la
#: plataforma se resuelven en `_guion`.
SUBCOMANDOS = {
    "_run": "run.py",
    "_vigilar": "herramientas/vigilar.py",
    "_overlay": None,                       # overlay_windows_cli.py en Windows, overlay.py
    "_archivar": "herramientas/archivar.py",
    "_registrar": "herramientas/registrar_resultado.py",
    "_nota": "herramientas/demos/nota.py",
    "_listo": "herramientas/listo.py",
    "_informe": "herramientas/informe_partida.py",
    "_plan": "herramientas/demos/plan.py",
    "_aperturas": "herramientas/aperturas.py",
    "_sesion": "herramientas/demos/sesion.py",
    "_verificar": "herramientas/verificar_v2.py",
    "_medir_captura": "herramientas/medir_captura_windows.py",
}

#: orden pública de la CLI -> subcomando interno.
ORDEN_A_SUBCOMANDO = {
    "listo": "_listo", "informe": "_informe", "nota": "_nota", "plan": "_plan",
    "aperturas": "_aperturas", "sesion": "_sesion", "verificar": "_verificar",
    "esperar": "_vigilar", "medir-captura": "_medir_captura",
}


def es_congelado() -> bool:
    """True si corre dentro de un paquete de PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def _es_windows() -> bool:
    return sys.platform.startswith("win")


def _raiz_repo() -> Path:
    return Path(__file__).resolve().parent.parent


def raiz_datos() -> Path:
    """Carpeta de solo lectura con `data/`, `config/`, `LICENSE`, `NOTICE`…"""
    if es_congelado():
        base = getattr(sys, "_MEIPASS", None)
        return Path(base) if base else Path(sys.executable).resolve().parent
    return _raiz_repo()


def raiz_usuario() -> Path:
    """Carpeta escribible: `salida/`, `datos/`, `.cuenta`, `config/coach.yaml`."""
    forzada = os.environ.get("DEADLOCK_COACH_HOME", "").strip()
    if forzada:
        return Path(forzada)
    if not es_congelado():
        return _raiz_repo()
    if _es_windows():
        base = os.environ.get("LOCALAPPDATA") or os.path.join(
            os.path.expanduser("~"), "AppData", "Local")
        return Path(base) / NOMBRE_CARPETA_USUARIO
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "share")
    return Path(base) / NOMBRE_CARPETA_USUARIO


def ruta_usuario(*partes: str, crear: bool = False) -> Path:
    """`raiz_usuario()/partes...`; con `crear=True` crea la carpeta padre (best-effort)."""
    ruta = raiz_usuario().joinpath(*partes)
    if crear:
        with contextlib.suppress(OSError):
            ruta.parent.mkdir(parents=True, exist_ok=True)
    return ruta


def ruta_lectura(*partes: str) -> Path:
    """Para leer: la copia del usuario si existe; si no, la que trae el programa."""
    propio = raiz_usuario().joinpath(*partes)
    return propio if propio.exists() else raiz_datos().joinpath(*partes)


def ruta_config(nombre: str = "coach.yaml") -> Path:
    """`config/<nombre>` editable del usuario si existe; si no, el que trae el programa."""
    propio = raiz_usuario() / "config" / nombre
    if propio.is_file():
        return propio
    return raiz_datos() / "config" / nombre


# ---------------------------------------------------------------- procesos propios
def _guion(subcomando: str) -> str:
    if subcomando not in SUBCOMANDOS:
        raise KeyError(f"subcomando interno desconocido: {subcomando}")
    rel = SUBCOMANDOS[subcomando]
    if rel is None:                                   # _overlay
        rel = ("herramientas/overlay_windows_cli.py" if _es_windows()
               else "herramientas/overlay.py")
    return rel


def cmd_interno(subcomando: str, *args) -> list:
    """Línea de órdenes para lanzar un proceso propio.

    Repo: `[python, <raiz>/<guion>, *args]`. Congelado: `[exe, "_run", *args]`.
    """
    resto = [str(a) for a in args]
    if es_congelado():
        _guion(subcomando)                            # falla pronto si no existe
        return [sys.executable, subcomando, *resto]
    return [sys.executable, os.path.join(str(raiz_datos()), *_guion(subcomando).split("/")),
            *resto]


def es_subcomando_interno(texto: str) -> bool:
    return texto in SUBCOMANDOS


def ejecutar_interno(argv) -> int:
    """Corre un subcomando interno dentro de este proceso (`_run`, `_vigilar`, …).

    Equivale a `python <guion> *args`: `sys.argv` y `sys.path` quedan como los dejaría el
    intérprete y el guion corre con `__name__ == "__main__"`.
    """
    argv = list(argv)
    guion = os.path.join(str(raiz_datos()), *_guion(argv[0]).split("/"))
    antes = (list(sys.argv), list(sys.path))
    sys.argv = [guion, *argv[1:]]
    for carpeta in (os.path.dirname(guion), str(raiz_datos())):
        if carpeta not in sys.path:
            sys.path.insert(0, carpeta)
    try:
        runpy.run_path(guion, run_name="__main__")
        return 0
    except SystemExit as salida:
        codigo = salida.code
        if codigo is None:
            return 0
        if isinstance(codigo, int):
            return codigo
        print(codigo, file=sys.stderr)
        return 1
    finally:
        sys.argv, sys.path[:] = antes[0], antes[1]


def cwd_hijos() -> str:
    """Directorio de trabajo de los procesos propios: escribible (en el repo, la raíz)."""
    carpeta = raiz_usuario()
    try:
        carpeta.mkdir(parents=True, exist_ok=True)
    except OSError:
        return str(raiz_datos())
    return str(carpeta)


def banderas_ocultas() -> int:
    """`creationflags` para hijos sin ventana de consola (solo congelado en Windows).

    El .exe es de consola: si lo lanza el autoarranque o un acceso directo, cada hijo
    abriría su propia ventana negra. En el repo (Linux o Windows con Python) vale 0 y
    nada cambia.
    """
    if es_congelado() and _es_windows():
        import subprocess
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return 0


def es_consola_propia() -> bool:
    """True si Windows creó una consola solo para este .exe (doble clic o acceso directo).

    Si se lanzó desde un terminal que ya existía (`GetConsoleProcessList` > 1), devuelve
    False para no ocultarle el terminal al usuario ni cambiar el comportamiento CLI.
    """
    if not (es_congelado() and _es_windows()):
        return False
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        if not kernel.GetConsoleWindow():
            return False
        procesos = (ctypes.c_uint * 4)()
        return kernel.GetConsoleProcessList(procesos, 4) == 1
    except Exception:                                          # noqa: BLE001
        return False


def ocultar_consola_propia() -> bool:
    """Oculta la consola si el sistema la creó solo para este proceso (Windows)."""
    if not es_consola_propia():
        return False
    try:
        import ctypes
        ventana = ctypes.windll.kernel32.GetConsoleWindow()
        if not ventana:
            return False
        ctypes.windll.user32.ShowWindow(ventana, 0)      # SW_HIDE
        return True
    except Exception:                                          # noqa: BLE001
        return False


def asegurar_salida_estandar() -> None:
    """Sin consola (`pythonw`, .exe de ventana) `sys.stdout` es None: `print` rompería."""
    for nombre in ("stdout", "stderr"):
        if getattr(sys, nombre, None) is None:
            setattr(sys, nombre, open(os.devnull, "w", encoding="utf-8"))
            continue
        # En Windows, con la salida a un archivo o a otro programa, Python usa cp1252 y un
        # «→» tumbaba `listo`. En la consola real ya es UTF-8 y esto no cambia nada.
        flujo = getattr(sys, nombre)
        codificacion = (getattr(flujo, "encoding", None) or "").lower().replace("-", "")
        if codificacion != "utf8" and hasattr(flujo, "reconfigure"):
            flujo.reconfigure(encoding="utf-8", errors="replace")
            os.environ["PYTHONIOENCODING"] = "utf-8:replace"  # para los guiones que lanzamos
