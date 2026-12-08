"""Qué entra en el paquete de Windows (PyInstaller `--onedir`), en un solo lugar.

Lo importan `deadlock-coach.spec`, `build.py` y `tests/test_empaquetado_windows.py`, así que
lo que el spec empaqueta y lo que la prueba verifica no pueden diverger. Python puro: sin
PyInstaller, corre igual en Linux (CI de Ubuntu) y en Windows.

Reglas de privacidad (las mismas de `herramientas/empaquetar.sh`): nada de la cuenta
(`.cuenta`), la base local (`datos/coach.db`), la salida (`salida/`), cachés de la API ni
el arte de Valve (`data/iconos/`, se baja en el primer arranque) puede viajar.
"""
from __future__ import annotations

import ast
import os
import re
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

NOMBRE_EXE = "deadlock-coach"
NOMBRE_ZIP = "deadlock-coach-windows-x64.zip"
ENTRADA = "deadlock_coach.py"

# ---------------------------------------------------------------- datos de solo lectura
#: Archivos sueltos de `data/` que el código lee (ver `grep -rn '"data"' coach/`).
DATA_ARCHIVOS = (
    "builds.json", "catalogo.json", "componentes.json", "conocimiento.json", "counters.json",
    "dw_atras.json", "dw_items.json", "hero-stats.json", "heroes.json",
    "heroes_clases.json", "heroes_index.json", "historico.json.gz", "item-stats.json",
    "items_por_heroe.json", "items_tipos.json", "mejor_config.json", "meta_abrams.json",
    "modelo.json", "replay_muestra.json",
)
#: Carpetas de `data/` que van enteras (los 44 héroes, el meta, la franja, el banco).
DATA_CARPETAS = ("conocimiento", "heroes", "meta", "poblacion", "banco", "tesoros")
#: Lo que se deja fuera a propósito, con el motivo. La prueba exige que todo lo versionado
#: bajo `data/` esté en uno de los tres grupos: un archivo nuevo obliga a decidir.
DATA_EXCLUIDOS = {
    "api_cache": "caché de la API (5,5 MB), se regenera",
    "demos_cache": "caché de demos, personal y enorme",
    "archivo": "archivo de partidas del usuario",
    "iconos": "arte de Valve: no se distribuye, se baja al primer arranque",
    "replay_cache.json": "8 MB de corpus; `replay_muestra.json` basta para arrancar",
    "replay_actual.json": "estado de una partida concreta",
    "conocimiento.base-2026-11-06.json": "copia histórica del conocimiento",
    "conocimiento.parcial.json": "intermedio de la regeneración",
    "historial_entrenamiento.json": "bitácora de entrenamiento, no se lee en ejecución",
}

#: (origen relativo a la raíz del repo, carpeta destino dentro del paquete)
OTROS_DATOS = (
    ("config", "config"),                       # coach.yaml, regiones.json, config.json
    ("datos/modelo_v2.json", "datos"),
    ("datos/corpus.json", "datos"),
    ("coach/plantillas_digitos.npz", "coach"),
    ("coach/ui/demo_estado.json", "coach/ui"),
    ("LICENSE", "."),
    ("NOTICE", "."),
    ("CHANGELOG.md", "."),                      # `coach.version.leer_version()` lo lee
)

#: Guiones que el .exe despacha como subcomandos internos (`rutas.SUBCOMANDOS`) más los
#: archivos hermanos que importan. Van como datos (con su ruta de siempre) para que
#: `RAIZ = dirname(dirname(__file__))` siga apuntando a la carpeta del programa.
GUIONES = (
    "run.py",
    "herramientas/vigilar.py", "herramientas/listo.py", "herramientas/archivar.py",
    "herramientas/registrar_resultado.py", "herramientas/overlay_windows_cli.py",
    "herramientas/overlay_datos.py", "herramientas/aperturas.py",
    "herramientas/informe_partida.py", "herramientas/verificar_v2.py",
    "herramientas/demos/nota.py", "herramientas/demos/plan.py",
    "herramientas/demos/sesion.py", "herramientas/demos/consulta.py",
    "herramientas/demos/personal.py", "herramientas/medir_captura_windows.py",
)

#: Se instalan junto al .exe, no dentro de `_internal`.
ARCHIVOS_RAIZ_ZIP = ("LICENSE", "NOTICE")
#: Junto al .exe: quitar el programa no debería exigir red ni el repositorio.
SCRIPTS_EN_ZIP = ("desinstalar.ps1",)

EXCLUDES = ("gi", "gtk", "cairo", "tkinter", "pytest", "unittest", "_pytest", "pygments")

#: Módulos que se importan de forma perezosa (dentro de funciones o por nombre) y que el
#: análisis estático podría no ver. Los de `coach/` se completan solos (`modulos_coach`).
HIDDEN_EXTRA = (
    "coach.fuentes.captura_windows", "coach.ui.overlay_windows", "coach.ui.overlay_render",
    "coach.ui.web", "coach.ui.tarjeta", "coach.decision.politica",
    "ctypes", "ctypes.wintypes", "mss", "mss.windows", "yaml", "PIL.ImageDraw",
    "PIL.ImageFont", "sqlite3", "winreg", "numpy",
)
#: Opcionales: se empaquetan solo si están instaladas (dxcam necesita GPU y comtypes).
HIDDEN_OPCIONALES = ("dxcam", "comtypes")

# GTK: no existe en Windows; el panel es la página web.
_PATRON_GI = re.compile(r"^\s*(import gi\b|from gi\b|from gi\.)", re.M)


def ruta(rel: str) -> str:
    return os.path.join(RAIZ, *rel.split("/"))


def datos_de_data() -> list[tuple[str, str]]:
    """Pares (origen, destino) para todo lo de `data/` que se empaqueta."""
    pares = []
    for nombre in DATA_ARCHIVOS:
        pares.append((ruta("data/" + nombre), "data"))
    for carpeta in DATA_CARPETAS:
        pares.append((ruta("data/" + carpeta), "data/" + carpeta))
    return pares


def datos_completos() -> list[tuple[str, str]]:
    """Todos los `datas` del spec: (origen absoluto, destino relativo en el paquete)."""
    pares = datos_de_data()
    for origen, destino in OTROS_DATOS:
        pares.append((ruta(origen), destino))
    for guion in GUIONES:
        destino = os.path.dirname(guion) or "."
        pares.append((ruta(guion), destino))
    return pares


def origenes_requeridos() -> list[str]:
    """Rutas absolutas que tienen que existir en el repo para que el spec no falle."""
    return [o for o, _ in datos_completos()] + [ruta(ENTRADA)]


def modulos_coach() -> list[str]:
    """Todos los módulos de `coach/` que no dependen de GTK, como nombres con puntos."""
    salida = []
    base = ruta("coach")
    for carpeta, subs, ficheros in os.walk(base):
        subs[:] = sorted(d for d in subs if d != "__pycache__")
        for f in sorted(ficheros):
            if not f.endswith(".py") or f == "__init__.py":
                continue
            completa = os.path.join(carpeta, f)
            with open(completa, encoding="utf-8") as fh:
                if _PATRON_GI.search(fh.read()):
                    continue
            rel = os.path.relpath(completa, RAIZ)[:-3].replace(os.sep, ".")
            salida.append(rel)
    return salida


def _es_modulo(nombre: str) -> bool:
    """`from urllib import request` importa un submódulo; `from pathlib import Path`, no."""
    import importlib.util
    try:
        return importlib.util.find_spec(nombre) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def _importaciones(ruta_py: str) -> set[str]:
    with open(ruta_py, encoding="utf-8") as f:
        arbol = ast.parse(f.read())
    nombres = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            nombres.update(a.name for a in nodo.names)
        elif isinstance(nodo, ast.ImportFrom) and nodo.module and nodo.level == 0:
            nombres.add(nodo.module)
            nombres.update(f"{nodo.module}.{a.name}" for a in nodo.names
                           if _es_modulo(f"{nodo.module}.{a.name}"))
    return nombres


def importaciones_de_guiones() -> list[str]:
    """Lo que importan los guiones despachados: stdlib y terceros que PyInstaller no vería.

    PyInstaller analiza `deadlock_coach.py`; los guiones viajan como datos y se ejecutan con
    `runpy`, así que sus importaciones hay que declararlas. Se descartan los hermanos
    locales (`overlay_datos`, `consulta`…) y los de GTK.
    """
    locales = {os.path.splitext(os.path.basename(g))[0] for g in GUIONES}
    locales |= {"coach", "herramientas"}
    pedidos = set()
    for guion in GUIONES:
        for nombre in _importaciones(ruta(guion)):
            raiz = nombre.split(".")[0]
            if raiz in locales or raiz in ("gi", "gtk") or raiz.startswith("_"):
                continue
            if raiz == "coach" or nombre.startswith("coach."):
                continue
            pedidos.add(nombre)
    # Solo lo que existe en el Python que construye: `fcntl` en Windows o `zstandard` sin
    # instalar serían avisos de PyInstaller sin consecuencia, pero ensucian el registro.
    return sorted(n for n in pedidos if _es_modulo(n))


def hiddenimports(opcionales_instalados=None) -> list[str]:
    lista = set(HIDDEN_EXTRA) | set(modulos_coach()) | set(importaciones_de_guiones())
    lista |= set(opcionales_instalados or ())
    # Nombres de la forma `from x import y` pueden no ser módulos: PyInstaller lo avisa y
    # sigue, pero se filtran los que claramente no lo son para no ensuciar el registro.
    return sorted(n for n in lista if n and not n.endswith(".*"))


def opcionales_instalados() -> list[str]:
    import importlib.util
    return [m for m in HIDDEN_OPCIONALES if importlib.util.find_spec(m) is not None]


def version_declarada() -> str:
    try:
        with open(ruta("CHANGELOG.md"), encoding="utf-8") as f:
            for linea in f:
                if linea.startswith("## v"):
                    return linea[3:].split("—")[0].strip()
    except OSError:
        pass
    return "v0.0"


if __name__ == "__main__":                                   # inspección rápida
    print("datos:", len(datos_completos()), "· hiddenimports:", len(hiddenimports()),
          file=sys.stderr)
