"""El panel nativo no se recorta a ningún ancho (≥ 320 px).

Caso real (Diego, 2026-12-06): «cuando lo hago menos ancho no veo toda la info». A 420 px
el 5.º tile del camino quedaba cortado y los textos de la tarjeta acababan en «…».

Para cada ancho se construye el `Panel` real con estados de demostración (sin servidor ni
red), se deja asignar el tamaño y se mide cada widget visible: ninguno puede salirse de la
ventana por la derecha ni por la izquierda. La tarjeta y el primer tile del camino tienen
que verse sin hacer scroll a partir de 360×640, y el nombre del ítem no puede acabar en «…».

Sin servidor gráfico (CI sin Xvfb) las pruebas se omiten solas.
"""
import os
import sys
import time

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

gi = pytest.importorskip("gi")
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from coach.ui import app as ui_app, demo_estados  # noqa: E402

ANCHOS = [320, 360, 420, 520, 640, 800, 1000, 1280, 1600]
ALTO = 640
# Cada ventana cuesta ~1.5 s: «ahorrar» recorre todos los anchos; el resto, los que
# cambian la composición (3/4/5 tiles, una o varias columnas).
CASOS = ([(a, "ahorrar") for a in ANCHOS]
         + [(a, "largo") for a in (320, 360, 420, 640, 1000, 1600)]
         + [(a, "riesgo-alto") for a in (320, 420, 800, 1000)]
         + [(a, e) for e in ("comprar", "vender") for a in (320, 1000)]
         + [(320, e) for e in ("componente", "tienes", "sin-camino", "vacio", "sin-datos")]
         + [(800, "vacio")])
TOL = 1.5          # px de tolerancia por redondeos del layout


@pytest.fixture(scope="module")
def pantalla():
    if not Gtk.init_check() or Gdk.Display.get_default() is None:
        pytest.skip("sin servidor gráfico")
    prov = Gtk.CssProvider()
    prov.load_from_data(ui_app._leer_css())
    Gtk.StyleContext.add_provider_for_display(
        Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    app = Gtk.Application(application_id="gg.diego.abramscoach.pruebas")
    app.register(None)
    return app


class SondeoFalso:
    """Sustituye al hilo que pide /api/estado: entrega el estado de demostración."""

    def __init__(self, datos):
        self.datos, self.error, self.firma = datos, None, "demo"
        self.intervalo, self.parar = 1.0, False

    def start(self):
        pass

    def ultimo(self):
        return self.datos, self.error, self.firma

    def edad_ok_s(self):
        return 0.0


def _girar(segundos=0.5):
    ctx = GLib.MainContext.default()
    fin = time.time() + segundos
    while time.time() < fin:
        while ctx.pending():
            ctx.iteration(False)
        time.sleep(0.01)


def _descendientes(w):
    h = w.get_first_child()
    while h is not None:
        yield h
        yield from _descendientes(h)
        h = h.get_next_sibling()


def _asentar(win, segundos=1.2):
    """Deja pasar el temporizador de 700 ms del panel (recompone por ancho real tras
    mapear la ventana) y un cuadro más para que el layout asigne los tamaños."""
    _girar(segundos)


def _ancho_de_pantalla():
    monitores = Gdk.Display.get_default().get_monitors()
    return min((m.get_geometry().width for m in monitores), default=0) if \
        monitores.get_n_items() else 0


def construir(app, ancho, estado, monkeypatch, alto=ALTO, mas=False):
    # Una ventana más ancha que la pantalla de pruebas la recorta el servidor gráfico
    # (broadway: 1024 px) y la medición no vale: se omite diciéndolo, no se da por buena.
    pantalla = _ancho_de_pantalla()
    if pantalla and ancho > pantalla:
        pytest.skip(f"la pantalla de pruebas mide {pantalla} px: no cabe una ventana "
                    f"de {ancho}")
    datos = (demo_estados.estado_demo(estado) if isinstance(estado, str) else estado)
    monkeypatch.setattr(ui_app, "Sondeo", lambda *a, **k: SondeoFalso(datos))
    win = ui_app.Panel(app, "http://127.0.0.1:1", "auto", 1.0, (ancho, alto))
    win.set_visible(True)
    _girar(0.25)
    win._refrescar()
    _asentar(win)
    if mas:
        abrir_mas(win)
    return win


def abrir_mas(win):
    if win.btn_mas.get_visible() and not win._mas_abierto:
        win._alternar_mas()
        _asentar(win, 0.5)


def desbordes(win, ancho):
    """Widgets visibles cuyo rectángulo se sale de la ventana en horizontal."""
    malos = []
    for w in _descendientes(win):
        if not w.get_mapped():
            continue
        ok, r = w.compute_bounds(win)
        if not ok:
            continue
        if r.get_x() < -TOL or r.get_x() + r.get_width() > ancho + TOL:
            malos.append((type(w).__name__, w.get_css_classes(),
                          round(r.get_x()), round(r.get_width())))
    return malos


def _tiles(win):
    return [w for w in _descendientes(win.plan.tira)
            if "camino-tile" in w.get_css_classes()]


@pytest.mark.parametrize("ancho,estado", CASOS)
def test_el_panel_no_se_recorta_a_ningun_ancho(pantalla, monkeypatch, ancho, estado):
    win = construir(pantalla, ancho, estado, monkeypatch)
    try:
        assert win.get_width() <= ancho + TOL, \
            f"la ventana creció a {win.get_width()} px: algún widget pide más de {ancho}"

        # 1) A ≥360×640 la acción y el primer paso se leen sin tocar el scroll.
        if estado in ("ahorrar", "largo", "riesgo-alto", "comprar", "vender") \
                and ancho >= 360:
            visor = win.desplazable
            for nombre, w in (("tarjeta", win.recomendacion),
                              ("primer tile", win.plan.tira.get_first_child())):
                assert w is not None and w.get_mapped(), f"{nombre} no está visible"
                ok, r = w.compute_bounds(visor)
                assert ok and r.get_y() >= -TOL
                assert r.get_y() + r.get_height() <= visor.get_height() + TOL, \
                    f"{nombre} termina en {r.get_y() + r.get_height():.0f} px y el " \
                    f"visor mide {visor.get_height()}"

        # 2) El nombre del ítem baja de línea, no acaba en «…».
        if estado == "largo":
            lbl = win.recomendacion.lbl_nombre
            assert not lbl.get_layout().is_ellipsized()
            assert lbl.get_label() == "Superior Cooldown Reducing Bullet Resist Shredder"

        # 3) 3 / 4 / 5 tiles según el ancho (el estado de demo trae 5 pasos).
        if estado == "ahorrar":
            assert len(_tiles(win)) == ui_app.pasos_por_ancho(ancho)

        # 4) Ningún widget visible se sale de la ventana, con «Más» cerrado y abierto.
        assert desbordes(win, ancho) == []
        abrir_mas(win)
        assert desbordes(win, ancho) == []
    finally:
        win.destroy()


@pytest.mark.parametrize("ancho,esperado", [(320, 3), (479, 3), (480, 4), (639, 4),
                                            (640, 5), (1600, 5)])
def test_la_tira_reparte_3_4_o_5_tiles_segun_el_ancho(ancho, esperado):
    assert ui_app.pasos_por_ancho(ancho) == esperado


def test_solo_el_tile_ahora_va_en_verde_y_tienes_se_atenua(pantalla, monkeypatch):
    """Con el contrato nuevo no llega `tienes`; si llegara (motor viejo) solo rellena un
    hueco, atenuado, y el único verde sigue siendo `ahora`."""
    datos = demo_estados.estado_demo("tienes")
    datos["camino"] = datos["camino"][:3]        # tienes · ahora · después
    win = construir(pantalla, 800, datos, monkeypatch)
    try:
        clases = [w.get_css_classes() for w in _tiles(win)]
        assert sum("camino-tile-ahora" in c for c in clases) == 1
        assert sum("camino-tile-tienes" in c for c in clases) == 1
        assert "camino-tile-tienes" in clases[0]
    finally:
        win.destroy()


def test_con_camino_nuevo_no_se_pinta_ningun_tienes(pantalla, monkeypatch):
    win = construir(pantalla, 800, "tienes", monkeypatch)
    try:
        assert not any("camino-tile-tienes" in w.get_css_classes() for w in _tiles(win))
    finally:
        win.destroy()


def test_el_panel_conserva_el_alto_si_el_ancho_es_invalido(pantalla, monkeypatch, tmp_path):
    ruta = tmp_path / "ui.json"
    ruta.write_text('{"ancho": "auto", "alto": 720}', encoding="utf-8")
    cargar = ui_app.preferencias.cargar
    monkeypatch.setattr(ui_app.preferencias, "cargar", lambda: cargar(ruta))
    monkeypatch.setattr(ui_app, "Sondeo", lambda *a, **k: SondeoFalso(None))
    win = ui_app.Panel(pantalla)
    try:
        assert tuple(win.get_default_size()) == (960, 720)
    finally:
        win.destroy()


def test_el_titulo_es_deadlock_coach(pantalla, monkeypatch):
    win = construir(pantalla, 420, "ahorrar", monkeypatch)
    try:
        assert win.get_title() == "Deadlock Coach"
    finally:
        win.destroy()


def test_la_ventana_se_puede_achicar_hasta_320(pantalla, monkeypatch):
    win = construir(pantalla, 320, "ahorrar", monkeypatch)
    try:
        minimo, _, _, _ = win.measure(Gtk.Orientation.HORIZONTAL, -1)
        assert minimo <= 320, f"el ancho mínimo de la ventana es {minimo}"
    finally:
        win.destroy()
