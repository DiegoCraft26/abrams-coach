"""Overlay de Windows: ventana siempre arriba y clic a través.

Estado de la verificación (2026-12-07): **probado bajo Wine**, no en un Windows real.
Wine ejecuta de verdad las llamadas de Win32 (registrar clase, crear la ventana,
`UpdateLayeredWindow`, `SetWindowPos`, destruir; ver `herramientas/wine_prueba_windows.py`),
pero no hay compositor de Windows ni Deadlock encima. Lo que sigue sin comprobarse está en
`docs/WINDOWS.md` como pendiente, no como hecho.

Por qué existe. En KDE el overlay es una superficie `wlr-layer-shell` (`herramientas/
overlay.py`). En Windows no hay layer-shell: se hace con una ventana Win32 sin bordes en
la capa `WS_EX_TOPMOST`, con `WS_EX_LAYERED` para la transparencia, `WS_EX_TRANSPARENT`
para que los clics la atraviesen y `WS_EX_NOACTIVATE` para no robarle el foco al juego.

Qué está en funciones puras (y por eso se prueba desde Linux): la combinación de estilos,
las banderas de `SetWindowPos`, el cálculo de la posición por esquina y por monitor, la
conversión RGBA → BGRA con alfa premultiplicado y la estructura `BLENDFUNCTION`.

Diseño: el contenido se pinta a un DIB de 32 bits en BGRA **con alfa premultiplicado** y se
entrega con `UpdateLayeredWindow` + `AC_SRC_ALPHA`, que es la única forma de tener
transparencia por píxel. La tarjeta la dibuja `overlay_render.py` con PIL.

Política: la ventana no lee ni toca el juego. `SetWindowDisplayAffinity` solo le dice a
Windows que NO incluya esta ventana en capturas de pantalla (así el OCR del HUD no lee
nuestra propia tarjeta). Ver `POLITICA.md`.

Uso (en Windows):
    v = VentanaOverlay("Deadlock Coach", (440, 132), esquina="centro-derecha")
    v.crear()
    v.pintar(imagen_pil)      # PIL en RGBA; conserva la esquina
    v.mostrar(True)           # SW_SHOWNOACTIVATE: no le quita el foco al juego
"""
from __future__ import annotations

import ctypes
import sys

__all__ = ["VentanaOverlay", "estilos_ex", "posicion", "disponible", "banderas_topmost",
           "rgba_a_bgra_premultiplicado", "BLENDFUNCTION", "nueva_blend", "elegir_pantalla",
           "posicion_en_pantalla", "bombear_mensajes",
           "WS_EX_LAYERED", "WS_EX_TRANSPARENT", "WS_EX_NOACTIVATE", "WS_EX_TOOLWINDOW",
           "WS_EX_TOPMOST", "SWP_NOZORDER", "SWP_NOACTIVATE", "HWND_TOPMOST",
           "SW_HIDE", "SW_SHOWNOACTIVATE", "WDA_EXCLUDEFROMCAPTURE"]

# Valores de la documentación de Win32 (winuser.h, wingdi.h). Se declaran aquí para poder
# comprobarlos en Linux, donde `ctypes.windll` no existe.
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_POPUP = 0x80000000

SWP_NOZORDER = 0x0004        # NO se usa: con él, SetWindowPos ignora HWND_TOPMOST
SWP_NOACTIVATE = 0x0010
HWND_TOPMOST = -1
SW_HIDE = 0
SW_SHOWNOACTIVATE = 4        # mostrar SIN activar (SW_SHOW = 5 le robaría el foco al juego)
WDA_NONE = 0x00
WDA_EXCLUDEFROMCAPTURE = 0x11   # Windows 10 2004+; antes falla y se ignora
ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
PM_REMOVE = 0x0001


def disponible() -> bool:
    return sys.platform.startswith("win")


def estilos_ex() -> int:
    """La combinación exacta de estilos extendidos del overlay.

    - LAYERED: transparencia por píxel con UpdateLayeredWindow.
    - TRANSPARENT: los clics pasan al juego.
    - NOACTIVATE: no roba el foco al pulsar ni al aparecer.
    - TOOLWINDOW: no sale en la barra de tareas ni en Alt+Tab.
    """
    return (WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)


def banderas_topmost() -> int:
    """Banderas de `SetWindowPos` para ponerse encima sin quitarle el foco al juego.

    Solo `SWP_NOACTIVATE`. El bug que había: llevaba también `SWP_NOZORDER`, que hace que
    Windows IGNORE el `hWndInsertAfter` (HWND_TOPMOST) y la ventana no quedara arriba.
    """
    return SWP_NOACTIVATE


def posicion(pantalla: tuple[int, int], tamano: tuple[int, int],
             esquina: str = "centro-derecha", margen: int = 28) -> tuple[int, int]:
    """Esquina superior izquierda de la tarjeta, en píxeles.

    Misma semántica que el overlay de Linux: el borde medio derecho es el único hueco
    del HUD de Deadlock (arriba están los retratos, abajo el minimapa o el inventario).
    """
    ancho, alto = pantalla
    cw, ch = tamano
    vertical, _, horizontal = esquina.partition("-")
    x = margen if horizontal == "izquierda" else ancho - cw - margen
    if vertical == "arriba":
        y = margen
    elif vertical == "abajo":
        y = alto - ch - margen
    else:
        y = (alto - ch) // 2
    return max(0, x), max(0, y)


def elegir_pantalla(salidas, monitor=None):
    """(x, y, ancho, alto) del monitor elegido, o None si no hay lista (función pura).

    `salidas` es lo que da `captura_windows.salidas()`: [(nombre, x, y, ancho, alto,
    prioridad)]. `monitor=None` → el primario (prioridad 1; si ninguno, el primero);
    un entero → ese índice de la lista; un nombre (`\\\\.\\DISPLAY2`) → ese monitor. Si el
    monitor pedido no existe, el primario: la tarjeta nunca debe quedar fuera de pantalla.
    """
    if not salidas:
        return None
    elegido = None
    if isinstance(monitor, int) and not isinstance(monitor, bool) and 0 <= monitor < len(salidas):
        elegido = salidas[monitor]
    elif isinstance(monitor, str):
        elegido = next((s for s in salidas if s[0] == monitor), None)
    if elegido is None:
        elegido = next((s for s in salidas if s[5] == 1), salidas[0])
    return int(elegido[1]), int(elegido[2]), int(elegido[3]), int(elegido[4])


def posicion_en_pantalla(pantalla, tamano, esquina="centro-derecha", margen=28):
    """Posición ABSOLUTA del escritorio: origen del monitor + la esquina dentro de él.

    `pantalla` es (x, y, ancho, alto). Con un segundo monitor a la izquierda el origen
    es negativo, y con uno a la derecha es mayor que 0: sin sumarlo, la tarjeta caería
    siempre en el monitor primario.
    """
    ox, oy, ancho, alto = pantalla
    x, y = posicion((ancho, alto), tamano, esquina, margen)
    return ox + x, oy + y


def rgba_a_bgra_premultiplicado(imagen) -> bytes:
    """Bytes B, G, R, A por píxel con el color multiplicado por el alfa.

    `UpdateLayeredWindow` con `AC_SRC_ALPHA` exige **alfa premultiplicado** y orden BGRA.
    Con RGBA directo los bordes con transparencia salen con un halo claro y los canales
    rojo y azul cambiados. Cada canal es `round(c * a / 255)`. Es pura: se verifica en
    Linux sin ventana.
    """
    return imagen.convert("RGBA").convert("RGBa").tobytes("raw", "BGRa")


class BLENDFUNCTION(ctypes.Structure):
    """`BLENDFUNCTION` de wingdi.h: cuatro bytes."""
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


def nueva_blend() -> BLENDFUNCTION:
    """AC_SRC_OVER, sin banderas, opacidad global 255 y alfa por píxel (AC_SRC_ALPHA)."""
    return BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)


def _captura_windows():
    """El módulo de monitores de Windows, o None. Funciona suelto (Wine) y en el paquete."""
    try:
        from ..fuentes import captura_windows
        return captura_windows
    except ImportError:
        pass
    try:
        import captura_windows          # copiado al lado, como en la prueba de Wine
        return captura_windows
    except ImportError:
        return None


class VentanaOverlay:
    """Ventana Win32 del overlay. En Linux lanza al construir, con motivo.

    Lo que aprendió Wine (2026-11-18): `ctypes.wintypes` **no** trae `WNDCLASSW`, y sin
    `restype` explícito un `HWND` de 64 bits se trunca a 32. Las dos cosas hacían que
    `crear()` fallara en un Windows real aunque en Linux pareciera correcto por lectura.
    Lo que añadió la segunda pasada (2026-12-07): `SWP_NOZORDER` anulaba el «siempre
    arriba», `pintar` mandaba `POINT(0, 0)` y la tarjeta saltaba a la esquina de la
    pantalla en cada repintado, no se declaraba `BLENDFUNCTION` (sin alfa por píxel
    real) y faltaban `SelectObject` de vuelta y el chequeo del retorno.
    """

    def __init__(self, titulo: str = "Deadlock Coach", tamano=(440, 132),
                 esquina: str = "centro-derecha", margen: int = 28, monitor=None):
        if not disponible():
            raise RuntimeError(f"overlay de Windows pedido en {sys.platform}")
        self.titulo = titulo
        self.tamano = tuple(tamano)
        self.esquina = esquina
        self.margen = margen
        self.monitor = monitor          # None = primario; índice o nombre de captura_windows
        self.hwnd = None
        self.excluida_de_captura = False
        self._pos = None                # (x, y) absolutas del escritorio
        self._user32 = None
        self._gdi32 = None
        self._proc = None

    # -- declaraciones de tipos
    def _declarar(self):
        from ctypes import wintypes

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASSW(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT),
                        ("lpfnWndProc", WNDPROC),
                        ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wintypes.HINSTANCE),
                        ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE),
                        ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR),
                        ("lpszClassName", wintypes.LPCWSTR)]

        self._ctypes = ctypes
        self._wintypes = wintypes
        self._WNDPROC = WNDPROC
        self._WNDCLASSW = WNDCLASSW
        vp = ctypes.c_void_p

        u = self._user32
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
        u.DefWindowProcW.restype = ctypes.c_longlong
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                     wintypes.LPARAM]
        u.RegisterClassW.restype = wintypes.ATOM
        u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
        u.SetWindowPos.restype = wintypes.BOOL
        u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                   wintypes.UINT]
        u.ShowWindow.restype = wintypes.BOOL
        u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        u.DestroyWindow.restype = wintypes.BOOL
        u.DestroyWindow.argtypes = [wintypes.HWND]
        u.PostQuitMessage.restype = None
        u.PostQuitMessage.argtypes = [ctypes.c_int]
        u.GetDC.restype = vp
        u.GetDC.argtypes = [wintypes.HWND]
        u.ReleaseDC.restype = ctypes.c_int
        u.ReleaseDC.argtypes = [wintypes.HWND, vp]
        u.GetSystemMetrics.restype = ctypes.c_int
        u.GetSystemMetrics.argtypes = [ctypes.c_int]
        u.GetWindowRect.restype = wintypes.BOOL
        u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        u.SetWindowDisplayAffinity.restype = wintypes.BOOL
        u.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        u.UpdateLayeredWindow.restype = wintypes.BOOL
        u.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, vp, ctypes.POINTER(wintypes.POINT),
            ctypes.POINTER(wintypes.SIZE), vp, ctypes.POINTER(wintypes.POINT),
            wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD]

        g = self._gdi32
        g.CreateCompatibleDC.restype = vp
        g.CreateCompatibleDC.argtypes = [vp]
        g.CreateDIBSection.restype = vp
        g.CreateDIBSection.argtypes = [vp, vp, wintypes.UINT, ctypes.POINTER(vp),
                                       wintypes.HANDLE, wintypes.DWORD]
        g.SelectObject.restype = vp
        g.SelectObject.argtypes = [vp, vp]
        g.DeleteObject.restype = wintypes.BOOL
        g.DeleteObject.argtypes = [vp]
        g.DeleteDC.restype = wintypes.BOOL
        g.DeleteDC.argtypes = [vp]

    # -- ciclo de vida
    def crear(self):
        # Antes de crear la ventana: con escalado del 125 %/150 %, sin esto Windows miente
        # sobre las coordenadas y la esquina cae en otro sitio.
        cw = _captura_windows()
        if cw is not None:
            try:
                cw.activar_dpi_consciente()
            except Exception:                                   # noqa: BLE001
                pass

        self._user32 = ctypes.windll.user32
        self._gdi32 = ctypes.windll.gdi32
        self._declarar()
        kernel32 = ctypes.windll.kernel32
        kernel32.GetModuleHandleW.restype = self._wintypes.HINSTANCE
        kernel32.GetModuleHandleW.argtypes = [self._wintypes.LPCWSTR]
        hinst = kernel32.GetModuleHandleW(None)

        def _proc(hwnd, msg, wparam, lparam):        # pragma: no cover - solo Windows
            if msg == 0x0002:                        # WM_DESTROY
                self._user32.PostQuitMessage(0)
            return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = self._WNDPROC(_proc)
        clase = self._WNDCLASSW()
        clase.lpfnWndProc = self._proc
        clase.hInstance = hinst
        clase.lpszClassName = "AbramsCoachOverlay"
        if not self._user32.RegisterClassW(ctypes.byref(clase)):
            # ERROR_CLASS_ALREADY_EXISTS (1410) es normal al abrir por segunda vez.
            if ctypes.GetLastError() not in (0, 1410):
                raise RuntimeError(f"RegisterClassW falló ({ctypes.GetLastError()})")

        ancho, alto = self.tamano
        self.hwnd = self._user32.CreateWindowExW(
            estilos_ex(), "AbramsCoachOverlay", self.titulo, WS_POPUP,
            0, 0, ancho, alto, None, None, hinst, None)
        if not self.hwnd:
            raise RuntimeError(f"CreateWindowExW falló ({ctypes.GetLastError()})")
        self.mover_a_esquina()
        self.excluir_de_captura(True)        # best-effort: no es un error si no se puede
        return self

    # -- posición
    def _pantalla(self):
        """(x, y, ancho, alto) del monitor elegido; GetSystemMetrics como respaldo."""
        cw = _captura_windows()
        if cw is not None:
            try:
                pantalla = elegir_pantalla(cw.salidas(), self.monitor)
                if pantalla is not None:
                    return pantalla
            except Exception:                                   # noqa: BLE001
                pass
        return (0, 0, self._user32.GetSystemMetrics(0), self._user32.GetSystemMetrics(1))

    def mover_a_esquina(self):                        # pragma: no cover - solo Windows
        x, y = posicion_en_pantalla(self._pantalla(), self.tamano, self.esquina, self.margen)
        # HWND_TOPMOST (-1) + SWP_NOACTIVATE, SIN SWP_NOZORDER: encima del resto sin
        # quitarle el foco al juego. La posición se recuerda para repintar en el mismo sitio.
        self._user32.SetWindowPos(self.hwnd, HWND_TOPMOST, x, y, self.tamano[0],
                                  self.tamano[1], banderas_topmost())
        self._pos = (x, y)
        return self._pos

    def rectangulo(self):                             # pragma: no cover - solo Windows
        """(izquierda, arriba, derecha, abajo) real de la ventana según Windows."""
        r = self._wintypes.RECT()
        if not self._user32.GetWindowRect(self.hwnd, ctypes.byref(r)):
            raise RuntimeError(f"GetWindowRect falló ({ctypes.GetLastError()})")
        return r.left, r.top, r.right, r.bottom

    # -- captura de pantalla
    def excluir_de_captura(self, activo: bool = True) -> bool:   # pragma: no cover
        """Pide que Windows no meta esta ventana en capturas de pantalla (best-effort).

        `WDA_EXCLUDEFROMCAPTURE` (0x11) exige Windows 10 2004 o más; en Wine o en uno
        viejo la llamada falla y aquí solo se devuelve False: no es motivo para abortar.
        """
        try:
            ok = bool(self._user32.SetWindowDisplayAffinity(
                self.hwnd, WDA_EXCLUDEFROMCAPTURE if activo else WDA_NONE))
        except Exception:                                       # noqa: BLE001
            ok = False
        self.excluida_de_captura = bool(ok and activo)
        return ok

    # -- pintado
    def pintar(self, imagen):                         # pragma: no cover - solo Windows
        """Pinta una imagen PIL RGBA con transparencia por píxel, sin mover la ventana."""
        from ctypes import wintypes

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
                        ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD),
                        ("biXPelsPerMeter", ctypes.c_long),
                        ("biYPelsPerMeter", ctypes.c_long),
                        ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]

        ancho, alto = imagen.size
        if (ancho, alto) != tuple(self.tamano):
            # La ventana toma el tamaño de lo que se pinta; la esquina se recalcula.
            self.tamano = (ancho, alto)
            self.mover_a_esquina()
        if self._pos is None:
            self.mover_a_esquina()

        crudo = rgba_a_bgra_premultiplicado(imagen)
        hdc_pantalla = self._user32.GetDC(None)
        hdc_mem = self._gdi32.CreateCompatibleDC(hdc_pantalla)
        hbmp = prev_obj = None
        try:
            bmi = BITMAPINFO()
            bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.bmiHeader.biWidth = ancho
            bmi.bmiHeader.biHeight = -alto          # negativo = de arriba abajo
            bmi.bmiHeader.biPlanes = 1
            bmi.bmiHeader.biBitCount = 32
            bmi.bmiHeader.biCompression = 0         # BI_RGB
            bits = ctypes.c_void_p()
            hbmp = self._gdi32.CreateDIBSection(hdc_pantalla, ctypes.byref(bmi), 0,
                                                ctypes.byref(bits), None, 0)
            if not hbmp or not bits.value:
                raise RuntimeError(f"CreateDIBSection falló ({ctypes.GetLastError()})")
            prev_obj = self._gdi32.SelectObject(hdc_mem, hbmp)
            ctypes.memmove(bits, crudo, len(crudo))

            # La esquina se conserva: pptDst es la posición ACTUAL, no (0, 0).
            punto_dst = wintypes.POINT(self._pos[0], self._pos[1])
            tam_dst = wintypes.SIZE(ancho, alto)
            punto_src = wintypes.POINT(0, 0)
            blend = nueva_blend()
            ok = self._user32.UpdateLayeredWindow(
                self.hwnd, hdc_pantalla, ctypes.byref(punto_dst), ctypes.byref(tam_dst),
                hdc_mem, ctypes.byref(punto_src), 0, ctypes.byref(blend), ULW_ALPHA)
            if not ok:
                raise RuntimeError(f"UpdateLayeredWindow falló ({ctypes.GetLastError()})")
        finally:
            # Sin devolver el bitmap anterior al DC, DeleteObject no libera el DIB (fuga
            # de GDI a razón de un cuadro por repintado).
            if prev_obj:
                self._gdi32.SelectObject(hdc_mem, prev_obj)
            if hbmp:
                self._gdi32.DeleteObject(hbmp)
            self._gdi32.DeleteDC(hdc_mem)
            self._user32.ReleaseDC(None, hdc_pantalla)
        return True

    def mostrar(self, visible: bool = True):          # pragma: no cover - solo Windows
        # SW_SHOWNOACTIVATE (4), no SW_SHOW (5): mostrarse no puede quitarle el foco al juego.
        self._user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE if visible else SW_HIDE)

    def destruir(self):                               # pragma: no cover - solo Windows
        if self.hwnd:
            self._user32.DestroyWindow(self.hwnd)
            self.hwnd = None


def bombear_mensajes(al_hotkey=None) -> bool:         # pragma: no cover - solo Windows
    """Atiende los mensajes pendientes del hilo sin bloquear. False si llegó WM_QUIT.

    El hilo que creó la ventana tiene que bombear su cola o Windows la da por colgada.
    `al_hotkey(id)` se llama por cada `WM_HOTKEY` (el atajo global, si se registró).
    """
    from ctypes import wintypes
    u = ctypes.windll.user32
    u.PeekMessageW.restype = wintypes.BOOL
    u.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
                               wintypes.UINT, wintypes.UINT]
    u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    u.DispatchMessageW.restype = ctypes.c_longlong
    u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    msg = wintypes.MSG()
    while u.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
        if msg.message == WM_QUIT:
            return False
        if msg.message == WM_HOTKEY and al_hotkey is not None:
            al_hotkey(int(msg.wParam))
            continue
        u.TranslateMessage(ctypes.byref(msg))
        u.DispatchMessageW(ctypes.byref(msg))
    return True
