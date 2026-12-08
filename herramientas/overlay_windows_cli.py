#!/usr/bin/env python3
"""Overlay del Deadlock Coach en Windows: la tarjeta de `overlay.py`, sin GTK.

Qué hace, en dos hilos:

- un hilo de sondeo pide `/api/estado` al coach cada `INTERVALO` segundos, lo recorta con
  `overlay_datos.resumen()` y baja (una sola vez por ítem) los iconos de `/icono/{id}`;
- el hilo principal corre el bucle de mensajes de Win32 (`PeekMessageW` /
  `TranslateMessage` / `DispatchMessageW`, que la ventana necesita para no darse por
  colgada) y **repinta solo cuando el resumen cambia**: dibuja la tarjeta con PIL
  (`overlay_render.renderizar_tarjeta`) y se la entrega a `UpdateLayeredWindow`.

El atajo global **Alt+Shift+O** (`RegisterHotKey`, best-effort) muestra y esconde la
tarjeta; es el equivalente del `pkill -USR1` de Linux. Si otro programa ya tiene ese
atajo, el overlay arranca igual, sin atajo.

Política (`POLITICA.md`): es una ventana más del escritorio. No lee la memoria del juego,
no se inyecta en él y no manda teclas ni clics (los clics lo atraviesan). El atajo es un
`RegisterHotKey` del propio usuario sobre ESTE programa, no un gancho global de teclado.

Uso (en Windows):
    python herramientas/overlay_windows_cli.py --url http://127.0.0.1:8090
    python herramientas/overlay_windows_cli.py --esquina abajo-derecha --monitor 1

`herramientas/overlay.py` delega aquí cuando corre en Windows; `vigilar.py --overlay`
también lo lanza. **Probado bajo Wine, no en un Windows real** (ver `docs/WINDOWS.md`).
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
for _ruta in (AQUI, RAIZ):
    if _ruta not in sys.path:
        sys.path.insert(0, _ruta)

from overlay_datos import INTERVALO, _get, estado, resumen  # noqa: E402

ESQUINAS = ["arriba-izquierda", "arriba-derecha", "centro-izquierda", "centro-derecha",
            "abajo-izquierda", "abajo-derecha"]
ID_ATAJO = 0xDC01
MOD_ALT, MOD_SHIFT, MOD_NOREPEAT = 0x0001, 0x0004, 0x4000
VK_O = 0x4F
ATAJO = "Alt+Shift+O"
REINTENTO_ICONO_S = 30.0
PAUSA_BUCLE_S = 0.03


# ---------------------------------------------------------------- piezas puras
def resumen_sin_datos(ultimo=None) -> dict:
    """Lo que se pinta cuando el coach no responde: «sin coach», o el último dato."""
    if ultimo:
        return dict(ultimo, rancio=True)
    return {"nombre": "", "id": "", "costo": 0, "rancio": False, "edad": 0, "vende": "",
            "objetivo": "sin coach", "tiles": []}


def ids_de_iconos(r: dict) -> list[str]:
    """Los ids de los que hace falta un icono: el ítem de ahora y los del camino."""
    ids = [str(r.get("id") or "")] + [str(t.get("id") or "") for t in r.get("tiles") or []]
    vistos, salida = set(), []
    for i in ids:
        if i and i not in vistos:
            vistos.add(i)
            salida.append(i)
    return salida


def clave_de_pintado(r: dict, iconos: dict) -> tuple:
    """Lo que, si cambia, obliga a repintar: el resumen y qué iconos ya están."""
    tiles = tuple((t.get("id"), t.get("clase")) for t in r.get("tiles") or [])
    return (r.get("nombre"), r.get("id"), r.get("costo"), bool(r.get("rancio")),
            r.get("edad") if r.get("rancio") else None, r.get("vende"), r.get("objetivo"),
            tiles, tuple(sorted(i for i in ids_de_iconos(r) if iconos.get(i) is not None)))


def a_imagen(datos: bytes):
    """PIL RGBA de los bytes de un icono, o None si no son una imagen."""
    try:
        from PIL import Image
        return Image.open(io.BytesIO(datos)).convert("RGBA")
    except Exception:                                           # noqa: BLE001
        return None


class Sondeo(threading.Thread):
    """Hilo que mantiene al día el último resumen y la caché de iconos.

    `pedir_estado(url) -> dict | None` y `pedir_bytes(url) -> bytes | None` se pueden
    sustituir (en las pruebas no hay red). Un icono que no se pudo bajar se reintenta a
    los `REINTENTO_ICONO_S` segundos, no en cada vuelta.
    """

    def __init__(self, url, intervalo=INTERVALO, pedir_estado=None, pedir_bytes=None):
        super().__init__(daemon=True, name="sondeo-overlay")
        self.url = url.rstrip("/")
        self.intervalo = intervalo
        self._pedir_estado = pedir_estado or estado
        self._pedir_bytes = pedir_bytes or _get
        self._parar = threading.Event()
        self._lock = threading.Lock()
        self._resumen = None
        self._hay_datos = False
        self._iconos: dict = {}
        self._intentos: dict = {}

    def detener(self):
        self._parar.set()

    def instantanea(self):
        """(resumen o None si nunca hubo datos, copia de los iconos, ¿datos al día?)."""
        with self._lock:
            return self._resumen, dict(self._iconos), self._hay_datos

    def _icono(self, item_id):
        if item_id in self._iconos and self._iconos[item_id] is not None:
            return
        if time.time() - self._intentos.get(item_id, 0) < REINTENTO_ICONO_S:
            return
        self._intentos[item_id] = time.time()
        crudo = self._pedir_bytes(f"{self.url}/icono/{item_id}")
        imagen = a_imagen(crudo) if crudo else None
        with self._lock:
            self._iconos[item_id] = imagen

    def una_vuelta(self):
        d = self._pedir_estado(self.url)
        if d is None:
            with self._lock:
                self._hay_datos = False
            return
        r = resumen(d)
        with self._lock:
            self._resumen, self._hay_datos = r, True
        for item_id in ids_de_iconos(r):
            self._icono(item_id)

    def run(self):
        while not self._parar.is_set():
            try:
                self.una_vuelta()
            except Exception:                                   # noqa: BLE001
                pass
            self._parar.wait(self.intervalo)


# ---------------------------------------------------------------- Win32
def registrar_atajo() -> bool:                        # pragma: no cover - solo Windows
    """Alt+Shift+O global para esconder/mostrar. False si otro programa lo tiene."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.RegisterHotKey.restype = wintypes.BOOL
    u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    try:
        return bool(u.RegisterHotKey(None, ID_ATAJO, MOD_ALT | MOD_SHIFT | MOD_NOREPEAT, VK_O))
    except Exception:                                           # noqa: BLE001
        return False


def quitar_atajo():                                   # pragma: no cover - solo Windows
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.UnregisterHotKey.restype = wintypes.BOOL
    u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    try:
        u.UnregisterHotKey(None, ID_ATAJO)
    except Exception:                                           # noqa: BLE001
        pass


def ejecutar(args, ventana=None, sondeo=None, bombear=None, con_atajo=None,
             dormir=time.sleep, pasadas=None) -> int:
    """El bucle del overlay. Los parámetros opcionales existen para probarlo sin Windows.

    `pasadas` limita las vueltas del bucle (pruebas); en uso real es None = hasta WM_QUIT
    o Ctrl+C.
    """
    from coach.ui import overlay_render
    if ventana is None:
        from coach.ui.overlay_windows import VentanaOverlay
        monitor = args.monitor if args.monitor >= 0 else None
        ventana = VentanaOverlay("Deadlock Coach", overlay_render.TAMANO, args.esquina,
                                 monitor=monitor)
    if bombear is None:
        from coach.ui.overlay_windows import bombear_mensajes as bombear
    if con_atajo is None:
        con_atajo = not args.sin_atajo

    sondeo = sondeo or Sondeo(args.url)
    visible = not args.oculto
    cambios = {"alternar": False}

    def al_atajo(_id):
        cambios["alternar"] = True

    atajo_ok = False
    ventana.crear()
    try:
        if con_atajo:
            atajo_ok = registrar_atajo()
            print(f"atajo {ATAJO}: " + ("registrado" if atajo_ok
                                         else "no disponible (lo usa otro programa)"),
                  flush=True)
        ventana.mostrar(visible)
        sondeo.start()
        ultima_clave = None
        vueltas = 0
        while pasadas is None or vueltas < pasadas:
            vueltas += 1
            if not bombear(al_atajo):
                break
            if cambios["alternar"]:
                cambios["alternar"] = False
                visible = not visible
                ventana.mostrar(visible)
            r, iconos, hay = sondeo.instantanea()
            if r is None:
                r = resumen_sin_datos()
            elif not hay:
                r = resumen_sin_datos(r)           # datos congelados: se dice
            clave = clave_de_pintado(r, iconos)
            if clave != ultima_clave:
                try:
                    ventana.pintar(overlay_render.renderizar_tarjeta(r, iconos=iconos))
                    ultima_clave = clave
                except Exception as exc:                        # noqa: BLE001
                    print(f"overlay: error al pintar ({exc}); se reintenta", flush=True)
            dormir(PAUSA_BUCLE_S)
    except KeyboardInterrupt:
        pass
    finally:
        sondeo.detener()
        if atajo_ok:
            quitar_atajo()
        try:
            ventana.destruir()
        except Exception:                                       # noqa: BLE001
            pass
    return 0


def leer_argumentos(argv=None):
    ap = argparse.ArgumentParser(description="Overlay de Windows: siguiente compra y camino.")
    ap.add_argument("--url", default="http://127.0.0.1:8090")
    ap.add_argument("--esquina", default="centro-derecha", choices=ESQUINAS)
    ap.add_argument("--oculto", action="store_true",
                    help=f"empieza escondido ({ATAJO} alterna)")
    ap.add_argument("--monitor", type=int, default=-1,
                    help="índice del monitor; -1 = el primario (donde suele estar el juego)")
    ap.add_argument("--sin-atajo", action="store_true", help=f"no registrar {ATAJO}")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    a = leer_argumentos(argv)
    if not sys.platform.startswith("win"):
        print("overlay_windows_cli.py es para Windows; en Linux usa herramientas/overlay.py",
              file=sys.stderr)
        return 2
    return ejecutar(a)


if __name__ == "__main__":
    sys.exit(main())
