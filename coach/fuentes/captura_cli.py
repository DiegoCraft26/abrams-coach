"""Captura de pantalla con lo que cada escritorio ya trae.

Por qué existe. Hasta hoy había dos backends: KWin por D-Bus (KDE) y DXGI/GDI
(Windows). GNOME, Sway, Hyprland, macOS y cualquier X11 se quedaban fuera. Aquí viven
los backends que no dependen de un compositor concreto:

- `CapturaMSS`: `mss` (X11, Windows y macOS). En macOS hay que dar permiso de
  Grabación de pantalla en Ajustes → Privacidad y seguridad.
- `CapturaComando`: `grim` (Sway/Hyprland/wlroots), `gnome-screenshot` (GNOME),
  `spectacle` (KDE, respaldo), `screencapture` (macOS, viene con el sistema) e
  `import` de ImageMagick (X11). Nunca pide sudo ni instala nada.

Las interfaces son las mismas que `captura_kwin` y `captura_windows`: `disponible()`,
`motivo()`, `capturar(x, y, w, h)`, `capturar_escritorio()` y `salidas()`. La selección
por sistema y escritorio está en `captura_so.py`.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading

from io import BytesIO
from PIL import Image

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def permiso_pantalla_macos():
    """True/False según TCC (Grabación de pantalla); None si no se puede preguntar.

    En macOS 10.15+ `CGPreflightScreenCaptureAccess()` responde sin mostrar diálogo.
    Si no hay permiso, `mss`/`screencapture` devuelven una imagen vacía o fallan: mejor
    decirlo en `listo` que enseñar un panel sin datos.
    """
    if sys.platform != "darwin":
        return None
    try:
        import ctypes
        cg = ctypes.CDLL(
            "/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        return bool(cg.CGPreflightScreenCaptureAccess())
    except Exception:                                       # noqa: BLE001
        return None

# ------------------------------------------------------------------ monitores
def parsear_kscreen(texto: str) -> list[tuple]:
    """[(nombre, x, y, ancho, alto, prioridad)] de `kscreen-doctor -o` (función pura)."""
    salidas = []
    nombre = None
    prioridad = 0
    activo = True
    for linea in ANSI.sub("", texto).splitlines():
        linea = linea.strip()
        encontrado = re.match(r"Output:\s*\d+\s+(\S+)", linea)
        if encontrado:
            nombre, prioridad, activo = encontrado.group(1), 0, True
            continue
        if linea == "disabled":
            activo = False
            continue
        if linea == "enabled":
            activo = True
            continue
        if linea == "primary" and prioridad == 0:
            prioridad = 1
            continue
        if linea.startswith("priority"):
            try:
                prioridad = int(linea.split()[-1])
            except (IndexError, ValueError):
                prioridad = 0
            continue
        if linea.startswith("Geometry:") and nombre and activo:
            try:
                coords, tamano = linea.split(":", 1)[1].split()
                x, y = (int(v) for v in coords.split(","))
                ancho, alto = (int(v) for v in tamano.split("x"))
            except (IndexError, ValueError):
                continue
            salidas.append((nombre, x, y, ancho, alto, prioridad))
    return salidas


def _ejecutar(args, timeout=5.0):
    try:
        p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout or "", p.stderr or ""
    except (OSError, subprocess.SubprocessError):
        return 1, "", ""


def monitores_kscreen() -> list[tuple]:
    codigo, salida, _ = _ejecutar(["kscreen-doctor", "-o"])
    return parsear_kscreen(salida) if codigo == 0 else []


def parsear_xrandr(texto: str) -> list[tuple]:
    """[(nombre, x, y, ancho, alto, prioridad)] de `xrandr --listmonitors`."""
    salidas = []
    for linea in texto.splitlines():
        m = re.match(r"\s*\d+:\s+([+*]*)(\S+)\s+(\d+)(?:/\d+)?x(\d+)(?:/\d+)?([+-]\d+)([+-]\d+)",
                      linea)
        if not m:
            continue
        marcas, nombre, ancho, alto, x, y = m.groups()
        prioridad = 1 if "*" in marcas else 2
        salidas.append((nombre, int(x), int(y), int(ancho), int(alto), prioridad))
    if salidas and not any(s[5] == 1 for s in salidas):
        salidas[0] = (*salidas[0][:5], 1)
    return salidas


def monitores_xrandr() -> list[tuple]:
    codigo, salida, _ = _ejecutar(["xrandr", "--listmonitors"])
    return parsear_xrandr(salida) if codigo == 0 else []


def parsear_sway(texto: str) -> list[tuple]:
    """`swaymsg -t get_outputs -r` (JSON)."""
    try:
        datos = json.loads(texto or "[]")
    except (TypeError, ValueError):
        return []
    salidas = []
    for d in datos:
        rect = d.get("rect") or {}
        if not d.get("active", True) or not rect:
            continue
        salidas.append((str(d.get("name") or "salida"), int(rect.get("x") or 0),
                        int(rect.get("y") or 0), int(rect.get("width") or 0),
                        int(rect.get("height") or 0), 1 if d.get("focused") else 2))
    if salidas and not any(s[5] == 1 for s in salidas):
        salidas[0] = (*salidas[0][:5], 1)
    return salidas


def monitores_sway() -> list[tuple]:
    codigo, salida, _ = _ejecutar(["swaymsg", "-t", "get_outputs", "-r"])
    return parsear_sway(salida) if codigo == 0 else []


def parsear_hyprland(texto: str) -> list[tuple]:
    """`hyprctl monitors -j` (JSON)."""
    try:
        datos = json.loads(texto or "[]")
    except (TypeError, ValueError):
        return []
    salidas = []
    for d in datos:
        if d.get("disabled"):
            continue
        try:
            # Hyprland ya da x e y lógicos, pero el tamaño viene en píxeles físicos.
            ancho, alto = int(d.get("width") or 0), int(d.get("height") or 0)
            if d.get("transform") in (1, 3, 5, 7):
                ancho, alto = alto, ancho
            escala = float(d.get("scale") or 1)
            if escala <= 0:
                escala = 1.0
            # Como Hyprland, redondear el medio píxel hacia arriba.
            salidas.append((str(d.get("name") or "salida"), int(d.get("x") or 0),
                            int(d.get("y") or 0), int(ancho / escala + 0.5),
                            int(alto / escala + 0.5), 1 if d.get("focused") else 2))
        except (TypeError, ValueError, OverflowError):
            continue
    if salidas and not any(s[5] == 1 for s in salidas):
        salidas[0] = (*salidas[0][:5], 1)
    return salidas


def monitores_hyprland() -> list[tuple]:
    codigo, salida, _ = _ejecutar(["hyprctl", "monitors", "-j"])
    return parsear_hyprland(salida) if codigo == 0 else []


def monitores_mss() -> list[tuple]:
    """Monitores según `mss`. Funciona en X11, macOS y Windows (si está instalado)."""
    try:
        import mss
        with mss.mss() as sct:
            lista = list(sct.monitors)[1:] or list(sct.monitors)[:1]
    except Exception:                                       # noqa: BLE001
        return []
    salidas = []
    for i, m in enumerate(lista):
        izq, arr = int(m.get("left", 0)), int(m.get("top", 0))
        ancho, alto = int(m.get("width", 0)), int(m.get("height", 0))
        if ancho <= 0 or alto <= 0:
            continue
        primaria = izq == 0 and arr == 0
        salidas.append((f"display-{i}", izq, arr, ancho, alto, 1 if primaria else 2))
    if salidas and not any(s[5] == 1 for s in salidas):
        salidas[0] = (*salidas[0][:5], 1)
    return salidas


def monitores_linux() -> list[tuple]:
    """Cadena de monitores: cada compositor con su orden de preferencia."""
    entorno = (os.environ.get("XDG_CURRENT_DESKTOP", "") + " " +
               os.environ.get("XDG_SESSION_DESKTOP", "")).lower()
    for fn in (
        monitores_kscreen if "kde" in entorno else None,
        monitores_sway if (os.environ.get("SWAYSOCK") or "sway" in entorno) else None,
        monitores_hyprland if (os.environ.get("HYPRLAND_INSTANCE_SIGNATURE")
                               or "hyprland" in entorno) else None,
        monitores_mss,
        monitores_kscreen,
        monitores_xrandr,
    ):
        if fn is None:
            continue
        lista = fn()
        if lista:
            return lista
    return []


def _recortar_escalado(imagen, x, y, ancho, alto, salidas):
    """Recorta (x, y, ancho, alto) de un cuadro completo, corrigiendo HiDPI/Retina.

    Las coordenadas de los monitores pueden venir en puntos (macOS Retina) y la imagen
    en píxeles (2×). Si el cuadro completo mide más que el escritorio lógico, se escala
    la caja antes de recortar.
    """
    if imagen is None:
        return None
    sx = sy = 1.0
    min_x = min_y = 0
    if salidas:
        min_x = min(s[1] for s in salidas)
        min_y = min(s[2] for s in salidas)
        total_w = max(s[1] + s[3] for s in salidas) - min_x
        total_h = max(s[2] + s[4] for s in salidas) - min_y
        if total_w > 0 and imagen.width != total_w:
            sx = imagen.width / total_w
        if total_h > 0 and imagen.height != total_h:
            sy = imagen.height / total_h
    izq = int(round((x - min_x) * sx))
    arr = int(round((y - min_y) * sy))
    der = int(round((x - min_x + ancho) * sx))
    aba = int(round((y - min_y + alto) * sy))
    izq, arr = max(0, izq), max(0, arr)
    der, aba = min(imagen.width, der), min(imagen.height, aba)
    if der <= izq or aba <= arr:
        return None
    return imagen.crop((izq, arr, der, aba))


# ------------------------------------------------------------------ backend CLI
class CapturaComando:
    """Backend que ejecuta un comando del sistema y abre el PNG resultante."""

    def __init__(self, nombre, binario, args_escritorio, args_region=None,
                 salidas_fn=None, modo="archivo", timeout=8.0):
        self.nombre = nombre
        self.binario = binario
        self.args_escritorio = list(args_escritorio)
        self.args_region = list(args_region) if args_region else None
        self.salidas_fn = salidas_fn
        self.modo = modo            # "archivo" o "stdout"
        self.timeout = timeout

    # -- API común
    def disponible(self) -> bool:
        if self.binario == "screencapture" and permiso_pantalla_macos() is False:
            return False
        return bool(shutil.which(self.binario))

    def motivo(self) -> str:
        if self.binario == "screencapture" and permiso_pantalla_macos() is False:
            return ("macOS sin permiso de Grabación de pantalla "
                    "(Ajustes → Privacidad y seguridad → Grabación de pantalla)")
        if self.disponible():
            return self.nombre
        return f"falta {self.binario} (no está en el PATH)"

    def salidas(self) -> list[tuple]:
        if self.salidas_fn is not None:
            try:
                return list(self.salidas_fn())
            except Exception:                              # noqa: BLE001
                pass
        return []

    def _stdout(self, args):
        """PNG por la salida estándar (grim)."""
        try:
            p = subprocess.run(args, capture_output=True, timeout=self.timeout)
            if p.returncode != 0 or not p.stdout:
                return None
            with Image.open(BytesIO(p.stdout)) as im:
                im.load()
                return im.convert("RGB")
        except (OSError, subprocess.SubprocessError):
            return None

    def _archivo(self, plantilla, region=None):
        """Ejecuta un comando que deja el PNG en `{ruta}` y lo abre."""
        with tempfile.TemporaryDirectory(prefix="dlc-captura-") as d:
            ruta = os.path.join(d, "captura.png")
            args = []
            for a in plantilla:
                if a == "{ruta}":
                    args.append(ruta)
                elif a == "{region}" and region is not None:
                    args.append(f"{region[0]},{region[1]} {region[2]}x{region[3]}")
                elif a == "{region_csv}" and region is not None:
                    args.append(f"{region[0]},{region[1]},{region[2]},{region[3]}")
                else:
                    args.append(a)
            try:
                p = subprocess.run(args, capture_output=True, timeout=self.timeout)
                if p.returncode != 0 or not os.path.isfile(ruta):
                    return None
                with Image.open(ruta) as im:
                    im.load()
                    return im.convert("RGB")
            except (OSError, subprocess.SubprocessError):
                return None

    def capturar_escritorio(self):
        if self.modo == "stdout":
            return self._stdout(self.args_escritorio)
        return self._archivo(self.args_escritorio)

    def capturar(self, x, y, ancho, alto):
        x, y, ancho, alto = int(x), int(y), max(1, int(ancho)), max(1, int(alto))
        if self.args_region:
            args = []
            for a in self.args_region:
                if a == "{region}":
                    args.append(f"{x},{y} {ancho}x{alto}")
                elif a == "{region_csv}":
                    args.append(f"{x},{y},{ancho},{alto}")
                elif a == "{ruta}" and self.modo == "archivo":
                    args.append("{ruta}")
                else:
                    args.append(a)
            if self.modo == "stdout":
                return self._stdout(args)
            return self._archivo(args, region=(x, y, ancho, alto))
        full = self.capturar_escritorio()
        return _recortar_escalado(full, x, y, ancho, alto, self.salidas())


# ------------------------------------------------------------------ mss
class CapturaMSS:
    """`mss`: X11, macOS (con permiso) y Windows. Un capturador por hilo."""

    def __init__(self, nombre="mss", salidas_fn=None):
        self.nombre = nombre
        self.salidas_fn = salidas_fn or monitores_mss
        self._local = threading.local()
        self._error = None

    def disponible(self) -> bool:
        if sys.platform == "darwin" and permiso_pantalla_macos() is False:
            self._error = ("macOS sin permiso de Grabación de pantalla "
                           "(Ajustes → Privacidad y seguridad → Grabación de pantalla)")
            return False
        try:
            import mss  # noqa: F401
            return True
        except Exception as exc:                            # noqa: BLE001
            self._error = f"falta mss: pip install mss ({type(exc).__name__})"
            return False

    def motivo(self) -> str:
        if not self.disponible():
            return self._error or "falta mss"
        return self.nombre

    def _sct(self):
        import mss
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._local.sct = sct
        return sct

    def _grab(self, caja):
        try:
            shot = self._sct().grab(caja)
        except Exception:
            # Sesión bloqueada, cambio de resolución o permiso retirado: se recrea una vez.
            prev = getattr(self._local, "sct", None)
            if prev is not None:
                try:
                    prev.close()
                except Exception:                           # noqa: BLE001
                    pass
            self._local.sct = None
            shot = self._sct().grab(caja)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def capturar(self, x, y, ancho, alto):
        return self._grab({"left": int(x), "top": int(y),
                           "width": max(1, int(ancho)), "height": max(1, int(alto))})

    def capturar_escritorio(self):
        try:
            caja = self._sct().monitors[0]
        except Exception:
            lista = self.salidas()
            if not lista:
                raise
            izq = min(s[1] for s in lista)
            arr = min(s[2] for s in lista)
            caja = {"left": izq, "top": arr,
                    "width": max(s[1] + s[3] for s in lista) - izq,
                    "height": max(s[2] + s[4] for s in lista) - arr}
        return self._grab(caja)

    def salidas(self):
        try:
            return list(self.salidas_fn())
        except Exception:                                   # noqa: BLE001
            return []


# ------------------------------------------------------------------ fábricas
def captura_grim():
    return CapturaComando(
        "grim", "grim", ["grim", "-"],
        ["grim", "-g", "{region}", "-"],
        salidas_fn=lambda: (monitores_sway() or monitores_hyprland() or monitores_mss()),
        modo="stdout",
    )


def captura_gnome():
    return CapturaComando(
        "gnome-screenshot", "gnome-screenshot",
        ["gnome-screenshot", "-f", "{ruta}"],
        salidas_fn=monitores_linux,
    )


def captura_spectacle():
    return CapturaComando(
        "spectacle", "spectacle",
        ["spectacle", "-b", "-n", "-f", "-o", "{ruta}"],
        salidas_fn=monitores_linux,
    )


def captura_screencapture():
    return CapturaComando(
        "screencapture", "screencapture",
        ["screencapture", "-x", "{ruta}"],
        ["screencapture", "-x", "-R", "{region_csv}", "{ruta}"],
        salidas_fn=monitores_mss,
    )


def captura_import():
    return CapturaComando(
        "import", "import",
        ["import", "-window", "root", "{ruta}"],
        salidas_fn=monitores_xrandr,
    )
