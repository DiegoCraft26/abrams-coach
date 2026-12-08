"""Se ejecuta con el Python de Windows bajo Wine (lo lanza probar_windows_wine.sh).

Comprueba el camino real de Win32 que en Linux solo se puede leer:

- el renderer de la tarjeta (PIL) y la conversión RGBA → BGRA premultiplicado;
- el ciclo de la ventana: registrar la clase, crear, **conservar la esquina** al pintar con
  UpdateLayeredWindow (no saltar a (0, 0)), quedar «siempre arriba», mostrar sin activar,
  esconder y destruir; sin fugas de objetos GDI al repintar;
- la captura (`captura_windows`: monitores, DPI, mss/dxcam) y `nucleo_demo.juego_abierto()`
  con Toolhelp32.

Wine no es Windows: no hay DXGI real ni compositor, y los tiempos de GDI son de emulación
(no se comparan con los de una máquina real). Ver `docs/WINDOWS.md`.
"""
import ctypes
import sys
import traceback

import captura_windows as cw
import nucleo_demo
import overlay_render as orr
import overlay_windows as ow
from PIL import Image

fallos = []


def check(nombre, cond, detalle=""):
    print(("  ok   " if cond else "  FALLA ") + nombre + (f" — {detalle}" if detalle else ""))
    if not cond:
        fallos.append(nombre)


def resumen_de_prueba(**extra):
    base = {"listo": True, "objetivo": "", "rancio": False, "edad": 0,
            "nombre": "Weighted Shots", "id": "weighted_shots", "costo": 6400,
            "vende": "Close Quarters",
            "tiles": [{"id": "a", "clase": "hecho"}, {"id": "b", "clase": "ahora"},
                      {"id": "c", "clase": "despues"}, {"id": "d", "clase": "despues"}]}
    base.update(extra)
    return base


def objetos_gdi():
    """Objetos GDI del proceso según Windows (0 si Wine no lo implementa)."""
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    u.GetGuiResources.restype = ctypes.c_uint32
    u.GetGuiResources.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    return int(u.GetGuiResources(k.GetCurrentProcess(), 0))      # GR_GDIOBJECTS


def probar_puro():
    check("disponible() es True en Windows", ow.disponible() is True)
    check("estilos 0x080800A0", ow.estilos_ex() == 0x080800A0, hex(ow.estilos_ex()))
    check("posición centro-derecha", ow.posicion((2560, 1440), (440, 132)) == (2092, 654))
    check("SetWindowPos sin SWP_NOZORDER", not (ow.banderas_topmost() & ow.SWP_NOZORDER))

    img = Image.new("RGBA", (2, 1))
    img.putpixel((0, 0), (200, 100, 50, 255))
    img.putpixel((1, 0), (200, 100, 50, 128))
    datos = ow.rgba_a_bgra_premultiplicado(img)
    check("BGRA: orden de canales", datos[:4] == bytes([50, 100, 200, 255]), repr(datos[:4]))
    check("BGRA: alfa premultiplicado exacto", datos[4:8] == bytes([25, 50, 100, 128]),
          repr(datos[4:8]))
    check("BLENDFUNCTION de 4 bytes (0, 0, 255, AC_SRC_ALPHA)",
          bytes(ow.nueva_blend()) == bytes([0, 0, 255, 1]))

    tarjeta = orr.renderizar_tarjeta(resumen_de_prueba(rancio=True, edad=31))
    check("renderizar_tarjeta: RGBA 440x132", tarjeta.size == (440, 132)
          and tarjeta.mode == "RGBA", f"{tarjeta.size} {tarjeta.mode}")
    check("renderizar_tarjeta: tiene píxeles",
          sum(1 for p in tarjeta.getdata() if p[3] > 0) > 1000)
    vacia = orr.renderizar_tarjeta(None)
    check("renderizar_tarjeta sin datos no falla", vacia.size == (440, 132))
    return tarjeta


def probar_ventana(tarjeta):
    u = ctypes.windll.user32
    u.GetWindowLongW.restype = ctypes.c_long
    u.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    u.IsWindowVisible.restype = ctypes.c_int
    u.IsWindowVisible.argtypes = [ctypes.c_void_p]

    v = None
    try:
        v = ow.VentanaOverlay("Deadlock Coach prueba", (440, 132), "centro-derecha")
        v.crear()
        check("CreateWindowExW devuelve HWND", bool(v.hwnd), str(v.hwnd))

        pantalla = ow.elegir_pantalla(cw.salidas(), None)
        if pantalla is None:
            pantalla = (0, 0, u.GetSystemMetrics(0), u.GetSystemMetrics(1))
        esperado = ow.posicion_en_pantalla(pantalla, (440, 132), "centro-derecha", 28)
        check("la esquina se guardó (monitor primario)", v._pos == esperado,
              f"{v._pos} vs {esperado} en {pantalla}")
        izq, arr, der, aba = v.rectangulo()
        check("GetWindowRect: esquina tras crear", (izq, arr) == esperado, f"{(izq, arr)}")
        check("GetWindowRect: tamaño 440x132", (der - izq, aba - arr) == (440, 132),
              f"{(der - izq, aba - arr)}")

        estilo = u.GetWindowLongW(v.hwnd, -20) & 0xFFFFFFFF          # GWL_EXSTYLE
        check("estilos extendidos: layered + transparent + noactivate + toolwindow",
              estilo & ow.estilos_ex() == ow.estilos_ex(), hex(estilo))
        check("HWND_TOPMOST se aplicó (sin SWP_NOZORDER)", bool(estilo & ow.WS_EX_TOPMOST),
              hex(estilo))

        excluida = v.excluir_de_captura(True)
        check("SetWindowDisplayAffinity no lanza (best-effort)", isinstance(excluida, bool),
              f"devolvió {excluida}")

        v.pintar(tarjeta)
        check("pintar(tarjeta real) → UpdateLayeredWindow ok", True)
        izq2, arr2, der2, aba2 = v.rectangulo()
        check("tras pintar la esquina NO se fue a (0, 0)", (izq2, arr2) != (0, 0),
              f"{(izq2, arr2)}")
        check("tras pintar la esquina se conserva", (izq2, arr2) == esperado,
              f"{(izq2, arr2)} vs {esperado}")
        check("tras pintar el tamaño se conserva", (der2 - izq2, aba2 - arr2) == (440, 132))

        antes = objetos_gdi()
        for i in range(60):
            v.pintar(orr.renderizar_tarjeta(resumen_de_prueba(costo=1000 + i)))
        despues = objetos_gdi()
        if antes == 0 and despues == 0:
            print("  nota  GetGuiResources devuelve 0 en este Wine: fugas de GDI sin medir")
        else:
            check("60 repintados sin fugas de GDI (SelectObject de vuelta)",
                  despues - antes <= 3, f"{antes} → {despues}")
        izq3, arr3, _, _ = v.rectangulo()
        check("tras 60 repintados la esquina sigue", (izq3, arr3) == esperado,
              f"{(izq3, arr3)}")

        v.mostrar(True)
        check("mostrar(True): IsWindowVisible", bool(u.IsWindowVisible(v.hwnd)))
        v.mostrar(False)
        check("mostrar(False): oculta", not u.IsWindowVisible(v.hwnd))
        v.mostrar(True)
        v.pintar(tarjeta)
        check("mostrar + pintar seguidos no lanzan", True)
    except Exception:
        traceback.print_exc()
        check("ciclo de vida de la ventana", False)
    finally:
        if v is not None:
            try:
                v.destruir()
                check("DestroyWindow no lanza y limpia el hwnd", v.hwnd is None)
            except Exception:
                traceback.print_exc()
                check("DestroyWindow", False)


def probar_captura():
    cw.activar_dpi_consciente()
    check("activar_dpi_consciente no lanza", True, str(cw.activar_dpi_consciente()))
    lista = cw.salidas()
    check("salidas(): al menos un monitor", len(lista) >= 1, str(lista))
    if lista:
        check("salidas(): formato (nombre, x, y, ancho, alto, prioridad)",
              all(len(s) == 6 and s[3] > 0 and s[4] > 0 and s[5] in (1, 2) for s in lista))
        check("salidas(): hay un primario", cw.elegir_primario(lista) is not None)
    check("pantalla_primaria()", (cw.pantalla_primaria() or (0, 0))[0] > 0,
          str(cw.pantalla_primaria()))

    if cw.disponible():
        try:
            import time
            fn = cw.backend()
            t0 = time.perf_counter()
            img = fn()
            ms = (time.perf_counter() - t0) * 1000
            check("captura devuelve imagen RGB", img is not None and img.mode == "RGB",
                  f"{img.size if img else None}")
            check("captura termina (Wine emula GDI: el tiempo no es el de Windows)",
                  ms < 15000, f"{ms:.0f} ms")
            parte = cw.capturar(10, 10, 64, 32)
            check("captura por región (mss left/top/width/height)",
                  parte is not None and parte.size == (64, 32), f"{parte.size if parte else None}")
            todo = cw.capturar_escritorio()
            check("captura del escritorio", todo is not None and todo.width > 0)
        except Exception:
            traceback.print_exc()
            check("captura del backend", False)
    else:
        check("captura sin dxcam/mss lo dice", "dxcam" in cw.motivo(), cw.motivo())
        try:
            cw.backend()
            check("backend() lanza sin dependencias", False)
        except RuntimeError as exc:
            check("backend() lanza con comando de instalación", "pip install" in str(exc))


def probar_juego_abierto():
    nombres = nucleo_demo._nombres_ctypes_windows()
    check("Toolhelp32 enumera procesos", bool(nombres), f"{len(nombres or [])} procesos")
    check("Toolhelp32 ve nuestro python.exe", any(n.startswith("python") for n in nombres or []))
    abierto = nucleo_demo.juego_abierto(usar_cache=False)
    check("juego_abierto() es False sin Deadlock", abierto is False, str(abierto))
    check("_buscar_en_windows() devuelve un booleano",
          isinstance(nucleo_demo._buscar_en_windows(), bool))


def main() -> int:
    tarjeta = probar_puro()
    probar_ventana(tarjeta)
    probar_captura()
    probar_juego_abierto()
    if fallos:
        print(f"FALLOS: {fallos}")
        return 1
    print("todo ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
