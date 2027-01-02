"""Captura multiplataforma: selección por SO/escritorio, monitores y comandos.

Lo que se puede probar sin Windows/macOS/GNOME es la lógica: que cada entorno elija
el backend que toca, que las rutas de monitores se parseen y que un comando externo
devuelva un PIL real (se usa el propio Python como comando falso, así corre igual en
Linux, Windows y macOS).
"""
import json
import os
import sys
import types

import pytest
from PIL import Image

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach.fuentes import captura_cli as C  # noqa: E402
from coach.fuentes import captura_so as S  # noqa: E402


def _falso(nombre, disponible=True):
    m = types.SimpleNamespace()
    m.disponible = lambda: disponible
    m.motivo = lambda: nombre
    m.salidas = lambda: [("mon", 0, 0, 100, 50, 1)]
    m.capturar = lambda x, y, w, h: Image.new("RGB", (w, h), (1, 2, 3))
    m.capturar_escritorio = lambda: Image.new("RGB", (200, 100), (1, 2, 3))
    return m


# ---------------------------------------------------------------- monitores
def test_parsea_kscreen():
    texto = """Output: 1 DP-2
  enabled
  priority 1
  Geometry: 0,0 2560x1440
Output: 2 HDMI-A-1
  enabled
  priority 2
  Geometry: 2560,0 1920x1080
"""
    assert C.parsear_kscreen(texto) == [
        ("DP-2", 0, 0, 2560, 1440, 1), ("HDMI-A-1", 2560, 0, 1920, 1080, 2)]


def test_parsea_xrandr_y_marca_primario():
    texto = """Monitors: 2
 0: +*DP-2 2560/597x1440/336+0+0  DP-2
 1: +HDMI-A-1 1920/527x1080/296+2560+0  HDMI-A-1
"""
    assert C.parsear_xrandr(texto) == [
        ("DP-2", 0, 0, 2560, 1440, 1), ("HDMI-A-1", 2560, 0, 1920, 1080, 2)]


def test_parsea_sway():
    texto = json.dumps([
        {"name": "DP-1", "active": True, "focused": True,
         "rect": {"x": 0, "y": 0, "width": 1920, "height": 1080}},
        {"name": "HDMI-A-1", "active": True, "focused": False,
         "rect": {"x": 1920, "y": 0, "width": 2560, "height": 1440}},
        {"name": "off", "active": False, "rect": {"x": 0, "y": 0, "width": 1, "height": 1}},
    ])
    assert C.parsear_sway(texto) == [
        ("DP-1", 0, 0, 1920, 1080, 1), ("HDMI-A-1", 1920, 0, 2560, 1440, 2)]


def test_parsea_hyprland():
    texto = json.dumps([
        {"name": "DP-1", "x": 0, "y": 0, "width": 2560, "height": 1440, "focused": False},
        {"name": "HDMI-A-1", "x": 2560, "y": 0, "width": 1920, "height": 1080,
         "focused": True},
    ])
    assert C.parsear_hyprland(texto) == [
        ("DP-1", 0, 0, 2560, 1440, 2), ("HDMI-A-1", 2560, 0, 1920, 1080, 1)]


def test_hyprland_escala_el_tamano_y_conserva_el_origen_logico():
    texto = json.dumps([
        {"name": "DP-1", "x": 0, "y": 0, "width": 2560, "height": 1440,
         "scale": 1.25, "focused": True},
        {"name": "DP-2", "x": -1152, "y": -128, "width": 2560, "height": 1440,
         "scale": 1.25, "transform": 1},
    ])
    assert C.parsear_hyprland(texto) == [
        ("DP-1", 0, 0, 2048, 1152, 1), ("DP-2", -1152, -128, 1152, 2048, 2)]


@pytest.mark.parametrize("transformacion, tamano", [
    (0, (2560, 1440)), (1, (1440, 2560)), (2, (2560, 1440)), (3, (1440, 2560)),
    (4, (2560, 1440)), (5, (1440, 2560)), (6, (2560, 1440)), (7, (1440, 2560)),
])
def test_hyprland_rota_tambien_las_salidas_reflejadas(transformacion, tamano):
    texto = json.dumps([{"name": "DP-2", "width": 2560, "height": 1440,
                         "scale": 1.0, "transform": transformacion}])
    assert C.parsear_hyprland(texto) == [("DP-2", 0, 0, *tamano, 1)]


@pytest.mark.parametrize("escala, ancho, alto", [(0, 1365, 768), (-1, 1365, 768), (2, 683, 384)])
def test_hyprland_escala_invalida_y_redondeo(escala, ancho, alto):
    texto = json.dumps([{"name": "DP-1", "width": 1365, "height": 768, "scale": escala}])
    assert C.parsear_hyprland(texto) == [("DP-1", 0, 0, ancho, alto, 1)]


def test_hyprland_ignora_salidas_deshabilitadas():
    texto = json.dumps([
        {"name": "DP-3", "x": 0, "y": 0, "width": 2560, "height": 1440,
         "scale": 1.0, "disabled": True},
        {"name": "DP-1", "x": 0, "y": 0, "width": 1920, "height": 1080,
         "scale": 1.0, "disabled": False},
    ])
    assert C.parsear_hyprland(texto) == [("DP-1", 0, 0, 1920, 1080, 1)]


def test_kscreen_ignora_deshabilitados_y_reconoce_primary_plasma5():
    texto = """Output: 1 eDP-1
  disabled
  Geometry: 0,0 1920x1080
Output: 2 DP-1
  enabled
  primary
  Geometry: 0,0 2560x1440
"""
    assert C.parsear_kscreen(texto) == [("DP-1", 0, 0, 2560, 1440, 1)]


def test_xrandr_acepta_desplazamientos_negativos():
    texto = """Monitors: 2
 0: +*DP-1 2560/600x1440/340+0-1080  DP-1
 1: +HDMI-A-1 1920/520x1080/290-1920+0  HDMI-A-1
"""
    assert C.parsear_xrandr(texto) == [
        ("DP-1", 0, -1080, 2560, 1440, 1),
        ("HDMI-A-1", -1920, 0, 1920, 1080, 2),
    ]


# ---------------------------------------------------------------- selección
@pytest.fixture
def limpio(monkeypatch):
    monkeypatch.setenv("DEADLOCK_COACH_CAPTURA", "")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("XDG_CURRENT_DESKTOP", raising=False)
    monkeypatch.delenv("SWAYSOCK", raising=False)
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    S.reiniciar()
    yield
    S.reiniciar()


def _simular(monkeypatch, plataforma, escritorio="", wayland=False, x11=True):
    monkeypatch.setattr(sys, "platform", plataforma)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", escritorio)
    if wayland:
        monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-1")
    else:
        monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    if x11:
        monkeypatch.setenv("DISPLAY", ":0")
    else:
        monkeypatch.delenv("DISPLAY", raising=False)
    S.reiniciar()


def test_windows_elige_windows(limpio, monkeypatch):
    _simular(monkeypatch, "win32", "Windows", x11=False)
    assert S._candidatos() == ["windows"]


def test_macos_elige_macos_o_screencapture(limpio, monkeypatch):
    _simular(monkeypatch, "darwin", "", x11=False)
    assert S._candidatos() == ["macos", "screencapture"]


def test_gnome_wayland_no_depende_de_kwin(limpio, monkeypatch):
    _simular(monkeypatch, "linux", "GNOME", wayland=True, x11=True)
    cadena = S._candidatos()
    assert cadena[0] == "kwin"                 # se intenta; si no contesta, sigue
    assert "grim" in cadena and "gnome" in cadena
    assert "mss" in cadena                     # último recurso en XWayland


def test_sway_wayland_prefiere_grim(limpio, monkeypatch):
    monkeypatch.setenv("SWAYSOCK", "/run/user/1000/socket")
    _simular(monkeypatch, "linux", "sway", wayland=True, x11=False)
    cadena = S._candidatos()
    assert cadena.index("grim") < cadena.index("spectacle")


def test_x11_prefiere_mss(limpio, monkeypatch):
    _simular(monkeypatch, "linux", "X11", wayland=False, x11=True)
    cadena = S._candidatos()
    assert cadena == ["mss", "spectacle", "import"]


def test_forzar_backend(limpio, monkeypatch):
    monkeypatch.setenv("DEADLOCK_COACH_CAPTURA", "grim")
    monkeypatch.setattr(sys, "platform", "linux")
    assert S._candidatos() == ["grim"]


def test_elegido_disponible_y_cache_por_entorno(limpio, monkeypatch):
    monkeypatch.setattr(
        S, "_candidatos",
        lambda: ["uno"] if os.environ.get("DEADLOCK_COACH_CAPTURA") == "uno"
        else ["uno", "dos"])
    vinculos = {"uno": _falso("uno", False), "dos": _falso("dos", True)}
    monkeypatch.setattr(S, "_fabrica", lambda n: vinculos[n])
    assert S.elegido()[0] == "dos"
    assert S.disponible() is True
    monkeypatch.setenv("DEADLOCK_COACH_CAPTURA", "uno")
    S.reiniciar()
    assert S.elegido()[0] is None
    assert S.disponible() is False
    assert "uno" in S.motivo()


def test_backend_sin_nada_da_motivo(limpio, monkeypatch):
    _simular(monkeypatch, "win32", "Windows", x11=False)
    monkeypatch.setattr(S, "_fabrica", lambda n: None)
    with pytest.raises(RuntimeError) as exc:
        S.backend()
    assert "Windows" in str(exc.value)


# ---------------------------------------------------------------- recorte HiDPI
def test_recortar_escalado_en_retina():
    """Monitor de 1440x900 puntos capturado a 2880x1800 píxeles."""
    full = Image.new("RGB", (2880, 1800), (0, 0, 0))
    for x in range(600, 700):
        for y in range(300, 400):
            full.putpixel((x, y), (255, 0, 0))
    salidas = [("built-in", 0, 0, 1440, 900, 1)]
    recorte = C._recortar_escalado(full, 300, 150, 50, 50, salidas)
    assert recorte.size == (100, 100)
    assert recorte.getpixel((10, 10)) == (255, 0, 0)


def test_recortar_sin_escala_ni_salidas():
    full = Image.new("RGB", (100, 80), (9, 8, 7))
    recorte = C._recortar_escalado(full, 10, 20, 30, 40, [])
    assert recorte.size == (30, 40)


def test_recorte_fuera_de_la_imagen_devuelve_none():
    full = Image.new("RGB", (100, 80))
    assert C._recortar_escalado(full, 200, 200, 10, 10, []) is None


# ---------------------------------------------------------------- comando real
def _comando_que_dibuja():
    """Un `CapturaComando` cuyo «binario» es el propio Python."""
    codigo = (
        "import sys; from PIL import Image; "
        "im = Image.new('RGB', (int(sys.argv[2]), int(sys.argv[3])), (7, 8, 9)); "
        "im.save(sys.argv[1])"
    )
    return C.CapturaComando(
        "falso", sys.executable,
        [sys.executable, "-c", codigo, "{ruta}", "320", "200"],
        salidas_fn=lambda: [("fake", 0, 0, 320, 200, 1)],
    )


def test_comando_captura_escritorio_y_region():
    captura = _comando_que_dibuja()
    assert captura.disponible() is True
    assert captura.motivo() == "falso"
    assert captura.capturar_escritorio().size == (320, 200)
    assert captura.capturar(10, 10, 50, 40).size == (50, 40)


def test_comando_stdout_leer_png():
    codigo = (
        "import sys; from PIL import Image; import io; "
        "b = io.BytesIO(); Image.new('RGB', (40, 30), (1, 1, 1)).save(b, 'PNG'); "
        "sys.stdout.buffer.write(b.getvalue())"
    )
    captura = C.CapturaComando(
        "falso-stdout", sys.executable,
        [sys.executable, "-c", codigo],
        salidas_fn=lambda: [("fake", 0, 0, 40, 30, 1)],
        modo="stdout",
    )
    assert captura.capturar_escritorio().size == (40, 30)


# ---------------------------------------------------------------- HiDPI en HUD
def test_marco_perezoso_escala_recorte_en_retina(monkeypatch):
    from coach.fuentes import hud_rapido
    maneja = Image.new("RGB", (2880, 1800), (0, 0, 0))
    for x in range(600, 700):
        for y in range(300, 400):
            maneja.putpixel((x, y), (255, 0, 0))
    marco = hud_rapido.MarcoPerezoso(
        capturador=lambda caja: Image.new("RGB", (10, 10)), tamano=(1440, 900),
        una_vez=True)
    marco._cuadro = maneja
    marco._origen = (0, 0)
    recorte = marco.crop((300, 150, 350, 200))
    assert recorte.size == (100, 100)
    assert recorte.getpixel((10, 10)) == (255, 0, 0)
