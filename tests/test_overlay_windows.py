"""El overlay de Windows: lo que se puede verificar sin Windows.

Lo puro es real y se prueba aquí: la combinación de estilos, la posición por esquina y
que el módulo se importe en Linux. Lo que necesita una máquina Windows (que se componga
encima del juego, que los clics pasen) NO se prueba, y el módulo lo dice.
"""
import pathlib
import sys

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from coach.ui import overlay_windows as ow  # noqa: E402


def test_estilos_incluyen_lo_que_hace_falta():
    e = ow.estilos_ex()
    for flag in (ow.WS_EX_LAYERED, ow.WS_EX_TRANSPARENT, ow.WS_EX_NOACTIVATE,
                 ow.WS_EX_TOOLWINDOW):
        assert e & flag, f"falta 0x{flag:08X}"
    # TOPMOST no va en los estilos: la documentación manda SetWindowPos.
    assert not (e & ow.WS_EX_TOPMOST)


def test_posicion_en_las_seis_esquinas():
    pantalla, tamano, m = (2560, 1440), (440, 132), 28
    assert ow.posicion(pantalla, tamano, "arriba-izquierda", m) == (28, 28)
    assert ow.posicion(pantalla, tamano, "arriba-derecha", m) == (2560 - 440 - 28, 28)
    assert ow.posicion(pantalla, tamano, "abajo-izquierda", m) == (28, 1440 - 132 - 28)
    assert ow.posicion(pantalla, tamano, "abajo-derecha", m) == (2560 - 440 - 28, 1440 - 132 - 28)
    assert ow.posicion(pantalla, tamano, "centro-derecha", m) == (2560 - 440 - 28, (1440 - 132) // 2)
    assert ow.posicion(pantalla, tamano, "centro-izquierda", m) == (28, (1440 - 132) // 2)


def test_posicion_no_sale_de_pantalla():
    # Tarjeta más grande que la pantalla: se pega a la esquina, no da negativo.
    assert ow.posicion((200, 100), (440, 132), "centro-derecha", 28) == (0, 0)


def test_en_linux_no_esta_disponible_y_falla_con_motivo():
    if sys.platform.startswith("win"):
        pytest.skip("esto es Windows de verdad")
    assert ow.disponible() is False
    with pytest.raises(RuntimeError) as exc:
        ow.VentanaOverlay()
    assert "Windows" in str(exc.value)


# ------------------------------------------------------------------ fase 2: lo puro del overlay
import ctypes  # noqa: E402

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

from coach.ui import overlay_render as orr  # noqa: E402


def _tarjeta_completa():
    return {"listo": True, "objetivo": "", "rancio": False, "edad": 0,
            "nombre": "Weighted Shots", "id": "weighted_shots", "costo": 6400,
            "vende": "", "tiles": [{"id": "a", "clase": "hecho"},
                                    {"id": "b", "clase": "ahora"},
                                    {"id": "c", "clase": "despues"}]}


def _opacos(img):
    return sum(1 for p in img.getdata() if p[3] > 0)


def test_las_banderas_de_topmost_no_llevan_nozorder():
    assert ow.banderas_topmost() == ow.SWP_NOACTIVATE == 0x0010
    assert not (ow.banderas_topmost() & ow.SWP_NOZORDER)
    assert ow.SWP_NOZORDER == 0x0004 and ow.HWND_TOPMOST == -1


def test_mostrar_no_activa_la_ventana():
    assert ow.SW_SHOWNOACTIVATE == 4 and ow.SW_HIDE == 0
    assert ow.WDA_EXCLUDEFROMCAPTURE == 0x11


def test_bgra_premultiplicado_orden_de_canales_y_alfa():
    img = Image.new("RGBA", (2, 1))
    img.putpixel((0, 0), (200, 100, 50, 255))        # opaco: B, G, R, A tal cual
    img.putpixel((1, 0), (200, 100, 50, 128))        # medio transparente: premultiplicado
    datos = ow.rgba_a_bgra_premultiplicado(img)
    assert len(datos) == 8
    assert datos[0:4] == bytes([50, 100, 200, 255])
    assert datos[4:8] == bytes([(50 * 128 + 127) // 255, (100 * 128 + 127) // 255,
                                (200 * 128 + 127) // 255, 128])


def test_bgra_premultiplicado_es_exacto_en_todo_el_rango():
    img = Image.new("RGBA", (256, 1))
    for alfa in (0, 1, 17, 127, 128, 200, 254, 255):
        img.putdata([(c, 255 - c, c // 2, alfa) for c in range(256)])
        datos = ow.rgba_a_bgra_premultiplicado(img)
        for c in range(256):
            b, g, r, a = datos[c * 4:c * 4 + 4]
            assert a == alfa
            assert r == (c * alfa + 127) // 255
            assert g == ((255 - c) * alfa + 127) // 255
            assert b == ((c // 2) * alfa + 127) // 255
    # Totalmente transparente: sin color (un halo claro en el borde sería el bug).
    img.putdata([(255, 255, 255, 0)] * 256)
    assert set(ow.rgba_a_bgra_premultiplicado(img)) == {0}


def test_bgra_acepta_otros_modos_y_no_cambia_la_imagen():
    rgb = Image.new("RGB", (3, 2), (10, 20, 30))
    datos = ow.rgba_a_bgra_premultiplicado(rgb)
    assert len(datos) == 3 * 2 * 4 and datos[:4] == bytes([30, 20, 10, 255])
    assert rgb.mode == "RGB"


def test_blendfunction_es_la_de_wingdi():
    b = ow.nueva_blend()
    assert ctypes.sizeof(ow.BLENDFUNCTION) == 4
    assert (b.BlendOp, b.BlendFlags, b.SourceConstantAlpha, b.AlphaFormat) == (0, 0, 255, 1)
    assert bytes(b) == bytes([0, 0, 255, 1])


def test_elegir_pantalla_primaria_indice_y_nombre():
    lista = [(r"\\.\DISPLAY2", 1920, 0, 2560, 1440, 2),
             (r"\\.\DISPLAY1", 0, 0, 1920, 1080, 1)]
    assert ow.elegir_pantalla(lista) == (0, 0, 1920, 1080)            # el primario
    assert ow.elegir_pantalla(lista, 0) == (1920, 0, 2560, 1440)
    assert ow.elegir_pantalla(lista, r"\\.\DISPLAY2") == (1920, 0, 2560, 1440)
    assert ow.elegir_pantalla(lista, 7) == (0, 0, 1920, 1080)         # no existe: primario
    assert ow.elegir_pantalla(lista, -1) == (0, 0, 1920, 1080)
    assert ow.elegir_pantalla(lista, "otro") == (0, 0, 1920, 1080)
    assert ow.elegir_pantalla([]) is None


def test_la_posicion_suma_el_origen_del_monitor():
    # Segundo monitor a la derecha del primario: x empieza en 1920.
    pantalla = (1920, 0, 2560, 1440)
    assert ow.posicion_en_pantalla(pantalla, (440, 132), "centro-derecha", 28) == (
        1920 + 2560 - 440 - 28, (1440 - 132) // 2)
    # Monitor a la izquierda del primario: origen negativo (coordenadas de escritorio).
    assert ow.posicion_en_pantalla((-1920, 0, 1920, 1080), (440, 132), "arriba-izquierda",
                                   28) == (-1920 + 28, 28)
    assert ow.posicion_en_pantalla((0, 0, 2560, 1440), (440, 132)) == ow.posicion(
        (2560, 1440), (440, 132))


def test_el_modulo_no_usa_nozorder_en_setwindowpos():
    fuente = (RAIZ / "coach" / "ui" / "overlay_windows.py").read_text(encoding="utf-8")
    assert "banderas_topmost()" in fuente
    assert "0x0010 | 0x0004" not in fuente
    # pptDst usa la posición guardada, no (0, 0).
    assert "wintypes.POINT(self._pos[0], self._pos[1])" in fuente
    assert "SW_SHOWNOACTIVATE if visible" in fuente
    assert "self.excluir_de_captura(True)" in fuente


# ------------------------------------------------------------------ el renderer de la tarjeta
def test_tarjeta_con_datos_tamano_exacto_y_pixeles():
    img = orr.renderizar_tarjeta(_tarjeta_completa())
    assert img.size == (440, 132) and img.mode == "RGBA"
    assert _opacos(img) > 1000
    # El fondo oscuro de la tarjeta en el centro; las esquinas redondeadas, transparentes.
    assert img.getpixel((220, 120))[3] == 238
    assert img.getpixel((0, 0))[3] == 0


def test_tarjeta_sin_datos_no_falla_y_dice_esperando():
    for vacio in (None, {}, {"nombre": ""}):
        img = orr.renderizar_tarjeta(vacio)
        assert img.size == (440, 132) and _opacos(img) > 500
    # Con objetivo de sesión, es lo que se muestra.
    con_objetivo = orr.renderizar_tarjeta({"nombre": "", "objetivo": "≤6 muertes"})
    sin_objetivo = orr.renderizar_tarjeta({"nombre": ""})
    assert list(con_objetivo.getdata()) != list(sin_objetivo.getdata())


def test_tarjeta_con_venta_pinta_la_linea_vende():
    base = _tarjeta_completa()
    con = orr.renderizar_tarjeta(dict(base, vende="Close Quarters"))
    sin = orr.renderizar_tarjeta(base)
    assert list(con.getdata()) != list(sin.getdata())
    rojo = orr.COLOR_VENDE[:3]
    assert any(p[:3] == rojo and p[3] > 0 for p in con.getdata())
    assert not any(p[:3] == rojo for p in sin.getdata())


def test_tarjeta_con_rancio_dice_la_edad():
    base = _tarjeta_completa()
    viejo = orr.renderizar_tarjeta(dict(base, rancio=True, edad=42))
    fresco = orr.renderizar_tarjeta(base)
    ambar = orr.COLOR_RANCIO[:3]
    assert any(p[:3] == ambar and p[3] > 0 for p in viejo.getdata())
    assert not any(p[:3] == ambar for p in fresco.getdata())


def test_tarjeta_con_y_sin_iconos_mantiene_el_tamano():
    rojo = Image.new("RGBA", (80, 80), (255, 0, 0, 255))
    verde = Image.new("RGB", (16, 16), (0, 255, 0))                 # sin alfa y pequeño
    iconos = {"weighted_shots": rojo, "a": verde, "b": rojo, "c": None}
    con = orr.renderizar_tarjeta(_tarjeta_completa(), iconos=iconos)
    sin = orr.renderizar_tarjeta(_tarjeta_completa(), iconos=None)
    assert con.size == sin.size == (440, 132)
    assert list(con.getdata()) != list(sin.getdata())
    assert con.getpixel((46, 44))[:3] == (255, 0, 0)                # centro del icono 60×60
    # Sin icono: caja con las iniciales, no un hueco.
    assert sin.getpixel((46, 44))[3] > 0


def test_tarjeta_ignora_iconos_basura_y_tamanos_raros():
    img = orr.renderizar_tarjeta(_tarjeta_completa(), iconos={"weighted_shots": "no soy imagen"})
    assert img.size == (440, 132)
    chica = orr.renderizar_tarjeta(_tarjeta_completa(), tamano=(300, 120))
    assert chica.size == (300, 120)
    grande = orr.renderizar_tarjeta(_tarjeta_completa(), tamano=(600, 200))
    assert grande.size == (600, 200)


def test_tarjeta_nombre_largo_se_recorta_sin_salirse():
    largo = dict(_tarjeta_completa(), nombre="Un nombre de ítem absurdamente largo " * 4)
    img = orr.renderizar_tarjeta(largo)
    assert img.size == (440, 132)
    # El borde derecho (dentro del margen) sigue siendo fondo, no texto.
    assert img.getpixel((436, 20))[:3] != orr.COLOR_NOMBRE[:3]


def test_tarjeta_solo_seis_tiles_y_clases_desconocidas():
    tiles = [{"id": str(i), "clase": "hecho"} for i in range(9)] + [{"id": "x", "clase": "??"}]
    img = orr.renderizar_tarjeta(dict(_tarjeta_completa(), tiles=tiles))
    assert img.size == (440, 132)
    # El séptimo tile no existe: a la derecha del sexto solo hay fondo de tarjeta.
    x_septimo = orr.MARGEN_X + 6 * (orr.TILE + orr.TILE_SEP) + 10
    y = orr.MARGEN_Y + orr.ICONO + 10 + 14
    assert img.getpixel((x_septimo, y)) == orr.COLOR_FONDO


def test_tiles_con_el_borde_de_su_clase():
    img = orr.renderizar_tarjeta(_tarjeta_completa())
    y = orr.MARGEN_Y + orr.ICONO + 10 + 14
    bordes = [img.getpixel((orr.MARGEN_X + i * (orr.TILE + orr.TILE_SEP), y))
              for i in range(3)]
    assert bordes == [orr.BORDE_TILE["hecho"], orr.BORDE_TILE["ahora"],
                      orr.BORDE_TILE["despues"]]


def test_fuentes_sin_ninguna_truetype_no_fallan(monkeypatch):
    from PIL import ImageFont
    orr._fuente.cache_clear()

    real = ImageFont.truetype

    def sin_ttf(fuente, *a, **k):
        if isinstance(fuente, str):          # ninguna fuente del sistema por nombre
            raise OSError("no hay fuentes")
        return real(fuente, *a, **k)         # la embebida de Pillow (load_default) sí
    monkeypatch.setattr(ImageFont, "truetype", sin_ttf)
    try:
        img = orr.renderizar_tarjeta(dict(_tarjeta_completa(), vende="Close Quarters",
                                          rancio=True, edad=9))
        assert img.size == (440, 132) and _opacos(img) > 1000
    finally:
        orr._fuente.cache_clear()


def test_precio_e_iniciales():
    assert orr.formatear_precio(6400) == "6,400"
    assert orr.formatear_precio(800) == "800"
    assert orr.formatear_precio(0) == "" and orr.formatear_precio(None) == ""
    assert orr.formatear_precio("basura") == ""
    assert orr.iniciales("Weighted Shots") == "WS"
    assert orr.iniciales("Fleetfoot") == "FL"
    assert orr.iniciales("") == "?" and orr.iniciales(None) == "?"


def test_el_renderer_no_importa_gtk_ni_windows():
    fuente = (RAIZ / "coach" / "ui" / "overlay_render.py").read_text(encoding="utf-8")
    assert "import gi" not in fuente and "windll" not in fuente


# ------------------------------------------------------------------ el ejecutable
sys.path.insert(0, str(RAIZ / "herramientas"))
import overlay_windows_cli as cli_ov  # noqa: E402


def _estado(nombre="Weighted Shots", item="ws", tiles=("a", "b")):
    camino = [{"id": t, "estado": "ahora" if i == 0 else "despues"}
              for i, t in enumerate(tiles)]
    return {"decision": {"objetivo": {"id": item, "nombre": nombre, "costo": 6400},
                         "camino": camino}, "rancio": False, "edad_s": 1}


def _png(color=(255, 0, 0, 255)):
    import io
    b = io.BytesIO()
    Image.new("RGBA", (16, 16), color).save(b, "PNG")
    return b.getvalue()


def test_sondeo_baja_un_estado_y_cachea_los_iconos():
    pedidos = []

    def bytes_(url):
        pedidos.append(url)
        return _png()
    s = cli_ov.Sondeo("http://x:1/", pedir_estado=lambda u: _estado(), pedir_bytes=bytes_)
    s.una_vuelta()
    s.una_vuelta()
    resumen_, iconos, hay = s.instantanea()
    assert hay and resumen_["nombre"] == "Weighted Shots"
    assert set(iconos) == {"ws", "a", "b"} and all(i is not None for i in iconos.values())
    assert sorted(pedidos) == ["http://x:1/icono/a", "http://x:1/icono/b",
                               "http://x:1/icono/ws"]       # una sola vez cada uno


def test_sondeo_sin_coach_y_con_icono_roto():
    s = cli_ov.Sondeo("http://x:1", pedir_estado=lambda u: None, pedir_bytes=lambda u: None)
    s.una_vuelta()
    assert s.instantanea() == (None, {}, False)
    s2 = cli_ov.Sondeo("http://x:1", pedir_estado=lambda u: _estado(),
                       pedir_bytes=lambda u: b"no es una imagen")
    s2.una_vuelta()
    _, iconos, _ = s2.instantanea()
    assert iconos["ws"] is None                                # no tumba nada


def test_sondeo_datos_congelados_conservan_el_ultimo_resumen():
    respuestas = [_estado(), None]
    s = cli_ov.Sondeo("http://x:1", pedir_estado=lambda u: respuestas.pop(0),
                      pedir_bytes=lambda u: None)
    s.una_vuelta()
    s.una_vuelta()
    r, _, hay = s.instantanea()
    assert r["nombre"] == "Weighted Shots" and hay is False
    assert cli_ov.resumen_sin_datos(r)["rancio"] is True
    assert cli_ov.resumen_sin_datos()["objetivo"] == "sin coach"


def test_clave_de_pintado_solo_cambia_si_hay_algo_nuevo():
    r = _tarjeta_completa()
    k = cli_ov.clave_de_pintado(r, {})
    assert cli_ov.clave_de_pintado(dict(r), {}) == k
    assert cli_ov.clave_de_pintado(dict(r, edad=99), {}) == k          # edad sin rancio: igual
    assert cli_ov.clave_de_pintado(dict(r, costo=7000), {}) != k
    assert cli_ov.clave_de_pintado(r, {"a": Image.new("RGBA", (1, 1))}) != k  # llegó un icono
    assert cli_ov.clave_de_pintado(dict(r, rancio=True, edad=5), {}) != \
        cli_ov.clave_de_pintado(dict(r, rancio=True, edad=6), {})


class VentanaFalsa:
    def __init__(self):
        self.eventos = []

    def crear(self):
        self.eventos.append("crear")

    def pintar(self, imagen):
        assert imagen.size == (440, 132)
        self.eventos.append("pintar")

    def mostrar(self, visible):
        self.eventos.append(("mostrar", visible))

    def destruir(self):
        self.eventos.append("destruir")


class SondeoFalso:
    def __init__(self, resultados):
        self.resultados = resultados
        self.vuelta = 0
        self.iniciado = self.detenido = False

    def start(self):
        self.iniciado = True

    def detener(self):
        self.detenido = True

    def instantanea(self):
        r = self.resultados[min(self.vuelta, len(self.resultados) - 1)]
        self.vuelta += 1
        return r


def test_el_bucle_repinta_solo_cuando_cambia_y_alterna_con_el_atajo():
    args = cli_ov.leer_argumentos([])
    ventana, atajo = VentanaFalsa(), []
    r1, r2 = _tarjeta_completa(), dict(_tarjeta_completa(), costo=7000)
    sondeo = SondeoFalso([(r1, {}, True), (r1, {}, True), (r1, {}, True), (r2, {}, True),
                          (r2, {}, True)])

    def bombear(al_atajo):
        atajo.append(1)
        if len(atajo) == 3:                  # llega Alt+Shift+O en la tercera vuelta
            al_atajo(cli_ov.ID_ATAJO)
        return True
    codigo = cli_ov.ejecutar(args, ventana=ventana, sondeo=sondeo, bombear=bombear,
                             con_atajo=False, dormir=lambda s: None, pasadas=5)
    assert codigo == 0
    assert ventana.eventos.count("pintar") == 2          # r1 y r2; las repetidas, no
    assert ("mostrar", True) in ventana.eventos and ("mostrar", False) in ventana.eventos
    assert ventana.eventos[0] == "crear" and ventana.eventos[-1] == "destruir"
    assert sondeo.iniciado and sondeo.detenido


def test_el_bucle_termina_con_wm_quit_y_limpia():
    args = cli_ov.leer_argumentos(["--oculto"])
    ventana = VentanaFalsa()
    sondeo = SondeoFalso([(None, {}, False)])
    assert cli_ov.ejecutar(args, ventana=ventana, sondeo=sondeo, bombear=lambda f: False,
                           con_atajo=False, dormir=lambda s: None) == 0
    assert ("mostrar", False) in ventana.eventos          # --oculto
    assert ventana.eventos[-1] == "destruir" and sondeo.detenido


def test_argumentos_del_overlay_de_windows():
    a = cli_ov.leer_argumentos(["--esquina", "abajo-derecha", "--monitor", "1", "--sin-atajo"])
    assert (a.esquina, a.monitor, a.sin_atajo, a.url) == ("abajo-derecha", 1, True,
                                                          "http://127.0.0.1:8090")
    assert cli_ov.leer_argumentos([]).monitor == -1


@pytest.mark.skipif(sys.platform.startswith("win"), reason="fuera de Windows no se abre")
def test_el_ejecutable_se_niega_fuera_de_windows():
    assert cli_ov.main([]) == 2


def test_overlay_py_delega_en_windows_antes_de_gtk():
    fuente = (RAIZ / "herramientas" / "overlay.py").read_text(encoding="utf-8")
    delegar = fuente.index("overlay_windows_cli import main")
    assert delegar < fuente.index("LD_PRELOAD\"] =") < fuente.index("import gi  # noqa")
    assert 'sys.platform.startswith("win")' in fuente[:delegar]


def test_vigilar_conoce_el_ejecutable_de_windows():
    assert (RAIZ / "herramientas" / "overlay_windows_cli.py").exists()
    fuente = (RAIZ / "herramientas" / "vigilar.py").read_text(encoding="utf-8")
    assert "overlay_windows_cli.py" in fuente
