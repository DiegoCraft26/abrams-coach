"""El port a Windows: toda la lógica portable, probada desde cualquier sistema.

Lo que necesita una máquina Windows de verdad (DXGI, el compositor, el juego en pantalla
completa) no está aquí y no se finge. Lo que sí está: la parte pura y la que se puede
simular cambiando `sys.platform` o inyectando falsos (procesos, registro, VDF, cámaras
dxcam). Corre igual en Linux y en `windows-latest`.
"""
import json
import os
import pathlib
import signal
import subprocess
import sys
import types

import pytest

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "herramientas"))

from coach import cli, diagnostico, nucleo_demo, nucleo_vivo, registro, version  # noqa: E402
from coach.fuentes import captura_bajo_demanda as cbd  # noqa: E402
from coach.fuentes import captura_windows as cw  # noqa: E402
from coach.fuentes import hud_rapido, log_juego  # noqa: E402

import listo  # noqa: E402
import vigilar  # noqa: E402

ES_WINDOWS = sys.platform.startswith("win")
LOG_VIGILAR_REAL = vigilar.LOG


@pytest.fixture(autouse=True)
def _pids_aparte(tmp_path, monkeypatch):
    """Ninguna prueba toca los archivos de pid del coach que pueda estar corriendo."""
    monkeypatch.setattr(cli, "PID_COACH", str(tmp_path / "coach.pid"))
    monkeypatch.setattr(cli, "PID_PANEL", str(tmp_path / "panel.pid"))
    monkeypatch.setattr(vigilar, "LOG", str(tmp_path / "vigilar.log"))


def como_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


# ------------------------------------------------------------------ diagnostico
def test_diagnostico_ruta_usa_el_temporal_del_sistema():
    import tempfile
    r = diagnostico.ruta("coach")
    assert os.path.dirname(r) == tempfile.gettempdir()
    assert os.path.basename(r) == "abrams-coach-crash.log"


def test_diagnostico_activa_sin_sighup_ni_sigusr1(tmp_path):
    """En Windows `signal.SIGHUP` y `SIGUSR1` no existen: no puede lanzar AttributeError."""
    codigo = (
        "import signal, sys\n"
        "for n in ('SIGHUP', 'SIGUSR1'):\n"
        "    if hasattr(signal, n):\n"
        "        delattr(signal, n)\n"
        f"sys.path.insert(0, {str(RAIZ)!r})\n"
        "from coach import diagnostico\n"
        f"r = diagnostico.activar('prueba', archivo={str(tmp_path / 'c.log')!r})\n"
        "assert r is not None\n"
        "print('ok')\n")
    p = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True,
                       text=True, timeout=60)
    assert p.returncode == 0, p.stderr[-800:]
    assert "ok" in p.stdout


# ------------------------------------------------------------------ version sin /proc
def test_version_sin_proc_no_lanza(monkeypatch):
    real_isdir = os.path.isdir
    monkeypatch.setattr(os.path, "isdir",
                        lambda ruta: False if str(ruta) == "/proc" else real_isdir(ruta))

    def sin_proc(ruta="."):
        if str(ruta) == "/proc":
            raise FileNotFoundError(ruta)
        return []
    monkeypatch.setattr(os, "listdir", sin_proc)
    assert version.procesos_en_vivo() == []
    assert version._vivo(1) is False
    assert version._inicio_proceso(1) is None


# ------------------------------------------------------------------ log_juego (VDF)
VDF = '''"libraryfolders"
{
	"0"
	{
		"path"		"C:\\\\Program Files (x86)\\\\Steam"
		"label"		""
	}
	"1"
	{
		"path"		"D:\\\\SteamLibrary"
		"apps" { "1422450" "123" }
	}
	"2"
	{
		"path"		"E:\\\\Juegos\\\\Steam Library"
	}
	"3"
	{
		"path"		"D:\\\\SteamLibrary"
	}
}
'''


def test_vdf_extrae_todas_las_librerias_sin_duplicados():
    rutas = log_juego._rutas_desde_vdf(VDF)
    assert rutas == [r"C:\Program Files (x86)\Steam", r"D:\SteamLibrary",
                     r"E:\Juegos\Steam Library"]


def test_vdf_vacio_o_roto():
    assert log_juego._rutas_desde_vdf("") == []
    assert log_juego._rutas_desde_vdf(None) == []
    assert log_juego._rutas_desde_vdf('"path" sin comillas') == []


def _instalar_deadlock(libreria):
    log = pathlib.Path(libreria) / log_juego._RELATIVA
    log.parent.mkdir(parents=True)
    log.write_text("ChangeGameState: Started (1)\n", encoding="utf-8")
    return str(log)


def test_buscar_console_log_en_una_segunda_libreria(tmp_path):
    steam = tmp_path / "Steam"
    (steam / "steamapps").mkdir(parents=True)
    segunda = tmp_path / "Disco2" / "SteamLibrary"
    esperado = _instalar_deadlock(segunda)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(
        '"libraryfolders" { "0" { "path" "%s" } "1" { "path" "%s" } }'
        % (str(steam).replace("\\", "\\\\"), str(segunda).replace("\\", "\\\\")),
        encoding="utf-8")
    assert log_juego.buscar_console_log([str(steam)]) == esperado


def test_buscar_console_log_directo_y_sin_nada(tmp_path):
    esperado = _instalar_deadlock(tmp_path / "SteamLibrary")
    assert log_juego.buscar_console_log([str(tmp_path / "SteamLibrary")]) == esperado
    assert log_juego.buscar_console_log([str(tmp_path / "no-existe")]) is None
    assert log_juego.buscar_console_log([]) is None


def test_ruta_default_respeta_la_variable_de_entorno(tmp_path, monkeypatch):
    archivo = tmp_path / "mi-console.log"
    archivo.write_text("x", encoding="utf-8")
    monkeypatch.delenv("ABRAMS_LOG", raising=False)
    monkeypatch.setenv("DEADLOCK_LOG", str(archivo))
    assert log_juego.ruta_default() == str(archivo)
    monkeypatch.delenv("DEADLOCK_LOG")
    monkeypatch.setenv("ABRAMS_LOG", str(archivo))
    assert log_juego.resolver_ruta() == str(archivo)
    # Una variable que apunta a la nada se ignora (no se devuelve una ruta rota).
    monkeypatch.setenv("ABRAMS_LOG", str(tmp_path / "no-existe.log"))
    assert log_juego.ruta_default() != str(tmp_path / "no-existe.log")


def test_ruta_default_en_linux_es_la_de_steam_de_siempre(monkeypatch):
    monkeypatch.delenv("DEADLOCK_LOG", raising=False)
    monkeypatch.delenv("ABRAMS_LOG", raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert log_juego.ruta_default() == log_juego._LINUX
    assert os.path.normpath(log_juego._LINUX).endswith(
        os.path.join("game", "citadel", "console.log"))


def test_ruta_default_en_windows_busca_en_steam(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.delenv("DEADLOCK_LOG", raising=False)
    monkeypatch.delenv("ABRAMS_LOG", raising=False)
    esperado = _instalar_deadlock(tmp_path / "SteamLibrary")
    monkeypatch.setattr(log_juego, "_steam_desde_registro", lambda: [])
    monkeypatch.setattr(log_juego, "_STEAM_COMUNES_WIN", (str(tmp_path / "SteamLibrary"),))
    assert log_juego.ruta_default() == esperado


def test_la_variable_de_modulo_RUTA_sigue_existiendo():
    assert isinstance(log_juego.RUTA, str) and log_juego.RUTA


# ------------------------------------------------------------------ hud_rapido
def test_cajas_de_un_monitor_1440p_son_las_relativas_al_monitor():
    for nombre, caja in hud_rapido.CAJAS_DEFECTO.items():
        assert hud_rapido._escalar(caja, (2560, 1440)) == hud_rapido.CAJAS_MONITOR[nombre]


def test_cajas_en_1080p_no_se_desplazan_a_la_derecha():
    reloj = hud_rapido._escalar(hud_rapido.CAJAS_DEFECTO["reloj"], (1920, 1080))
    assert reloj == (922, 6, 1008, 39)
    for nombre, caja in hud_rapido.CAJAS_DEFECTO.items():
        x0, y0, x1, y1 = hud_rapido._escalar(caja, (1920, 1080))
        assert 0 <= x0 < x1 <= 1920 and 0 <= y0 < y1 <= 1080, nombre


def test_cajas_en_4k_escalan_por_1_5():
    oro = hud_rapido._escalar(hud_rapido.CAJAS_DEFECTO["oro"], (3840, 2160))
    assert oro == (930, 1437, 1200, 1518)


def test_escritorio_dual_4480x1440_queda_exactamente_como_antes():
    for caja in hud_rapido.CAJAS_DEFECTO.values():
        assert hud_rapido._escalar(caja, (4480, 1440)) == tuple(int(v) for v in caja)


def test_una_caja_propia_de_la_config_se_escala_por_la_referencia_dual():
    # No es una caja por defecto: manda lo que el usuario puso (coordenadas de escritorio).
    assert hud_rapido._escalar((2240, 720, 2800, 1000), (2240, 720)) == (1120, 360, 1400, 500)
    assert hud_rapido._escalar((4480, 1440, 4480, 1440), (1920, 1080)) == (1920, 1080,
                                                                           1920, 1080)


def test_monitor_unico_vs_escritorio_dual():
    assert hud_rapido._es_monitor_unico((1920, 1080))
    assert hud_rapido._es_monitor_unico((2560, 1440))
    assert hud_rapido._es_monitor_unico((3440, 1440))      # ultrapanorámico 21:9
    assert hud_rapido._es_monitor_unico((1920, 1200))
    assert not hud_rapido._es_monitor_unico((4480, 1440))
    assert not hud_rapido._es_monitor_unico((3840, 1080))  # 2 × 1080p
    assert not hud_rapido._es_monitor_unico((0, 0))
    assert not hud_rapido._es_monitor_unico(None)


# ------------------------------------------------------------------ tesseract_bin
def test_tesseract_bin_respeta_la_variable(monkeypatch):
    monkeypatch.setenv("TESSERACT_CMD", "/opt/raro/tesseract")
    assert hud_rapido.tesseract_bin() == "/opt/raro/tesseract"


def test_tesseract_bin_usa_el_path(monkeypatch):
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    monkeypatch.setattr(hud_rapido.shutil, "which", lambda n: "/usr/bin/tesseract")
    assert hud_rapido.tesseract_bin() == "/usr/bin/tesseract"


def test_tesseract_bin_en_windows_busca_su_instalador(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    exe = tmp_path / "Tesseract-OCR" / "tesseract.exe"
    exe.parent.mkdir()
    exe.write_text("", encoding="utf-8")
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    monkeypatch.setattr(hud_rapido.shutil, "which", lambda n: None)
    monkeypatch.setattr(hud_rapido, "_candidatos_tesseract_windows",
                        lambda: [str(tmp_path / "otro.exe"), str(exe)])
    assert hud_rapido.tesseract_bin() == str(exe)
    assert hud_rapido.tesseract_disponible() is True


def test_tesseract_bin_sin_nada_devuelve_el_nombre_corriente(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    monkeypatch.setattr(hud_rapido.shutil, "which", lambda n: None)
    monkeypatch.setattr(hud_rapido, "_candidatos_tesseract_windows", lambda: [])
    assert hud_rapido.tesseract_bin() == "tesseract"
    assert hud_rapido.tesseract_disponible() is False


def test_los_candidatos_de_tesseract_incluyen_localappdata(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", os.path.join("X", "Local"))
    candidatos = hud_rapido._candidatos_tesseract_windows()
    assert any(c.endswith(os.path.join("Programs", "Tesseract-OCR", "tesseract.exe"))
               for c in candidatos)
    assert any("Program Files" in c for c in candidatos)


# ------------------------------------------------------------------ captura_windows
MONITORES = [(r"\\.\DISPLAY2", 1920, 0, 4480, 1440, 0),     # secundario enumerado primero
             (r"\\.\DISPLAY1", 0, 0, 1920, 1080, 1)]        # primario


def test_formatear_salidas_marca_el_primario_con_prioridad_1():
    lista = cw.formatear_salidas(MONITORES)
    assert lista == [(r"\\.\DISPLAY2", 1920, 0, 2560, 1440, 2),
                     (r"\\.\DISPLAY1", 0, 0, 1920, 1080, 1)]


def test_elegir_primario_aunque_no_sea_el_primero():
    lista = cw.formatear_salidas(MONITORES)
    assert cw.elegir_primario(lista)[0] == r"\\.\DISPLAY1"
    assert cw.elegir_primario([]) is None
    # Sin marca de primario, el primero de la lista.
    sin_marca = [("A", 0, 0, 10, 10, 2), ("B", 10, 0, 10, 10, 2)]
    assert cw.elegir_primario(sin_marca)[0] == "A"


def test_salida_de_punto_elige_el_monitor_que_contiene_el_punto():
    lista = cw.formatear_salidas(MONITORES)
    assert cw.salida_de_punto(lista, 2000, 100)[0] == r"\\.\DISPLAY2"
    assert cw.salida_de_punto(lista, 10, 10)[0] == r"\\.\DISPLAY1"
    assert cw.salida_de_punto(lista, 99999, 99999)[0] == r"\\.\DISPLAY1"   # primaria


def test_el_formato_de_salidas_es_el_de_captura_bajo_demanda():
    ejemplo = cbd._parsear_salidas.__doc__ or ""
    assert cw.formatear_salidas([("X", 0, 0, 100, 50, 1)])[0] == ("X", 0, 0, 100, 50, 1)
    assert isinstance(ejemplo, str)


@pytest.mark.skipif(ES_WINDOWS, reason="comprueba el comportamiento fuera de Windows")
def test_fuera_de_windows_no_hay_salidas_ni_dpi_ni_captura():
    assert cw.salidas() == []
    assert cw.pantalla_primaria() is None
    assert cw.activar_dpi_consciente() is None
    with pytest.raises(RuntimeError):
        cw.capturar(0, 0, 10, 10)
    with pytest.raises(RuntimeError):
        cw.capturar_escritorio()
    with pytest.raises(RuntimeError):
        cw.backend()
    assert cw.disponible() is False


def _camara_falsa(cuadros):
    """Cámara dxcam falsa: `cuadros` es una lista de ndarray o excepciones, en orden."""
    class Camara:
        def __init__(self):
            self.cola = list(cuadros)
            self.parada = False

        def grab(self):
            siguiente = self.cola.pop(0)
            if isinstance(siguiente, Exception):
                raise siguiente
            return siguiente

        def stop(self):
            self.parada = True
    return Camara()


def _dxcam_falso(camaras):
    creadas = []

    def create(output_idx=0, output_color="BGR"):
        camara = camaras.pop(0)
        creadas.append(camara)
        return camara
    return types.SimpleNamespace(create=create, creadas=creadas)


@pytest.fixture
def limpio_dx():
    cw._CAMARAS.clear()
    cw._ULTIMO_DX.clear()
    yield
    cw._CAMARAS.clear()
    cw._ULTIMO_DX.clear()


def test_dxcam_recrea_la_camara_una_vez_si_se_pierde_el_acceso(limpio_dx):
    np = pytest.importorskip("numpy")
    cuadro = np.zeros((4, 6, 3), dtype=np.uint8)
    rota = _camara_falsa([RuntimeError("DXGI_ERROR_ACCESS_LOST (0x887A0026)")])
    sana = _camara_falsa([cuadro])
    dx = _dxcam_falso([rota, sana])
    assert cw._grab_dx(dx, 0) is cuadro
    assert rota.parada is True                        # la vieja se soltó
    assert len(dx.creadas) == 2


def test_dxcam_no_reintenta_en_bucle_ni_traga_errores_ajenos(limpio_dx):
    rota = _camara_falsa([ValueError("otra cosa")])
    with pytest.raises(ValueError):
        cw._grab_dx(_dxcam_falso([rota]), 0)
    cw._CAMARAS.clear()
    a = _camara_falsa([RuntimeError("COMError"), ])
    b = _camara_falsa([RuntimeError("COMError")])
    with pytest.raises(RuntimeError):                 # segundo fallo: se propaga
        cw._grab_dx(_dxcam_falso([a, b]), 0)


def test_dxcam_reutiliza_el_ultimo_cuadro_si_la_pantalla_no_cambia(limpio_dx):
    np = pytest.importorskip("numpy")
    cuadro = np.ones((2, 2, 3), dtype=np.uint8)
    camara = _camara_falsa([cuadro, None])
    dx = _dxcam_falso([camara])
    assert cw._grab_dx(dx, 0) is cuadro
    assert cw._grab_dx(dx, 0) is cuadro               # None → el último


def test_captura_dx_recorta_relativa_al_origen_del_monitor(limpio_dx, monkeypatch):
    np = pytest.importorskip("numpy")
    pytest.importorskip("PIL")
    lista = cw.formatear_salidas(MONITORES)
    monkeypatch.setattr(cw, "salidas", lambda: lista)
    # Monitor DISPLAY2 (índice 0): 2560x1440 en x=1920. Se pinta un píxel marcado.
    cuadro = np.zeros((1440, 2560, 3), dtype=np.uint8)
    cuadro[100:110, 200:230] = (10, 20, 30)           # BGR
    dx = _dxcam_falso([_camara_falsa([cuadro])])
    img = cw._capturar_dx(dx, 1920 + 200, 100, 30, 10)
    assert img.size == (30, 10)
    assert img.getpixel((0, 0)) == (30, 20, 10)       # BGR -> RGB


def test_recortar_ajusta_a_los_bordes():
    Image = pytest.importorskip("PIL.Image")
    im = Image.new("RGB", (100, 50))
    assert cw._recortar(im, (-10, -10, 200, 200)) is im
    assert cw._recortar(im, (90, 40, 200, 200)).size == (10, 10)
    assert cw._recortar(im, (200, 0, 300, 10)) is None


class _CapturaFalsa:
    """Doble de `mss.mss()` para comprobar qué región se pide."""
    monitors = [{"left": 0, "top": 0, "width": 4480, "height": 1440}]

    def __init__(self):
        self.pedidos = []

    def grab(self, region):
        self.pedidos.append(dict(region))
        ancho, alto = region["width"], region["height"]
        return types.SimpleNamespace(size=(ancho, alto), bgra=bytes(ancho * alto * 4))


def test_mss_pide_la_region_con_left_top_width_height(monkeypatch):
    pytest.importorskip("PIL")
    falsa = _CapturaFalsa()
    mss = types.SimpleNamespace(mss=lambda: falsa)
    monkeypatch.setattr(cw._LOCAL, "sct", None, raising=False)
    img = cw._grab_mss(mss, {"left": 10, "top": 20, "width": 3, "height": 2})
    assert falsa.pedidos == [{"left": 10, "top": 20, "width": 3, "height": 2}]
    assert img.size == (3, 2) and img.mode == "RGB"
    cw._LOCAL.sct = None


def test_capturar_en_windows_simulado_usa_mss_si_no_hay_dxcam(monkeypatch):
    pytest.importorskip("PIL")
    como_windows(monkeypatch)
    falsa = _CapturaFalsa()
    mss = types.SimpleNamespace(mss=lambda: falsa)
    monkeypatch.setattr(cw, "_importar_dxcam", lambda: None)
    monkeypatch.setattr(cw, "_importar_mss", lambda: mss)
    monkeypatch.setattr(cw, "activar_dpi_consciente", lambda: None)
    monkeypatch.setattr(cw._LOCAL, "sct", None, raising=False)
    img = cw.capturar(5, 6, 7, 8)
    assert img.size == (7, 8)
    assert falsa.pedidos[0] == {"left": 5, "top": 6, "width": 7, "height": 8}
    escritorio = cw.capturar_escritorio()
    assert escritorio.size == (4480, 1440)            # monitors[0] = escritorio virtual
    cw._LOCAL.sct = None


def test_backend_en_windows_simulado_captura_el_monitor_primario(monkeypatch):
    pytest.importorskip("PIL")
    como_windows(monkeypatch)
    falsa = _CapturaFalsa()
    mss = types.SimpleNamespace(mss=lambda: falsa)
    monkeypatch.setattr(cw, "_importar_dxcam", lambda: None)
    monkeypatch.setattr(cw, "_importar_mss", lambda: mss)
    monkeypatch.setattr(cw, "activar_dpi_consciente", lambda: None)
    monkeypatch.setattr(cw, "salidas", lambda: cw.formatear_salidas(MONITORES))
    monkeypatch.setattr(cw._LOCAL, "sct", None, raising=False)
    img = cw.backend()()
    assert img.size == (1920, 1080)
    assert falsa.pedidos[-1] == {"left": 0, "top": 0, "width": 1920, "height": 1080}
    img = cw.backend(region=(100, 200, 30, 40))()
    assert falsa.pedidos[-1] == {"left": 100, "top": 200, "width": 30, "height": 40}
    cw._LOCAL.sct = None


def test_sin_dxcam_ni_mss_el_error_trae_el_comando(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(cw, "_importar_dxcam", lambda: None)
    monkeypatch.setattr(cw, "_importar_mss", lambda: None)
    with pytest.raises(RuntimeError) as exc:
        cw.backend()
    assert "pip install" in str(exc.value)


def test_captura_bajo_demanda_delega_en_windows(monkeypatch):
    como_windows(monkeypatch)
    lista = [("DP", 0, 0, 1920, 1080, 1)]
    monkeypatch.setattr(cw, "salidas", lambda: lista)
    assert cbd.salidas() == lista


def test_tamano_del_escritorio_en_windows_es_el_monitor_primario(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(nucleo_vivo, "_TAMANO", {"ts": 0.0, "v": (4480, 1440)})
    monkeypatch.setattr(cbd, "salidas", lambda: cw.formatear_salidas(MONITORES))
    assert nucleo_vivo._tamano_escritorio() == (1920, 1080)


def test_tamano_del_escritorio_en_windows_sin_salidas_mide_la_pantalla(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(nucleo_vivo, "_TAMANO", {"ts": 0.0, "v": (4480, 1440)})
    monkeypatch.setattr(cbd, "salidas", lambda: [])
    monkeypatch.setattr(cw, "pantalla_primaria", lambda: (1920, 1080))
    assert nucleo_vivo._tamano_escritorio() == (1920, 1080)


# ------------------------------------------------------------------ ¿hay juego?
def test_buscar_en_windows_es_none_fuera_de_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert nucleo_demo._buscar_en_windows() is None


def test_buscar_en_windows_con_toolhelp(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(nucleo_demo, "_nombres_ctypes_windows",
                        lambda: ["explorer.exe", "deadlock.exe"])
    assert nucleo_demo._buscar_en_windows() is True
    monkeypatch.setattr(nucleo_demo, "_nombres_ctypes_windows",
                        lambda: ["explorer.exe", "steam.exe"])
    assert nucleo_demo._buscar_en_windows() is False
    monkeypatch.setattr(nucleo_demo, "_nombres_ctypes_windows", lambda: ["project8.exe"])
    assert nucleo_demo._buscar_en_windows() is True


def test_buscar_en_windows_cae_a_tasklist(monkeypatch):
    como_windows(monkeypatch)

    def roto():
        raise OSError("sin ctypes")
    monkeypatch.setattr(nucleo_demo, "_nombres_ctypes_windows", roto)
    llamadas = []

    def falso_run(orden, **kw):
        llamadas.append(orden)
        salida = "deadlock.exe   1234 Console" if "deadlock.exe" in orden[2] else "INFO: nada"
        return types.SimpleNamespace(stdout=salida)
    monkeypatch.setattr(nucleo_demo.subprocess, "run", falso_run)
    assert nucleo_demo._buscar_en_windows() is True
    assert llamadas[0][:2] == ["tasklist", "/FI"]
    assert llamadas[0][2] == "IMAGENAME eq deadlock.exe"


def test_juego_abierto_en_windows_no_se_apaga_a_ciegas(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(nucleo_demo, "_buscar_en_windows", lambda: None)
    assert nucleo_demo.juego_abierto(usar_cache=False) is True
    monkeypatch.setattr(nucleo_demo, "_buscar_en_windows", lambda: False)
    assert nucleo_demo.juego_abierto(usar_cache=False) is False


def test_no_se_abre_ningun_handle_con_lectura_de_memoria():
    """Toolhelp32 solo enumera: ni OpenProcess ni PROCESS_VM_READ en la detección."""
    from test_plataforma import usos_prohibidos
    fuente = (RAIZ / "coach" / "nucleo_demo.py").read_text(encoding="utf-8")
    assert usos_prohibidos(fuente, ("OpenProcess", "PROCESS_VM_READ")) == []
    assert "CreateToolhelp32Snapshot" in fuente


def test_vigilar_delega_en_la_misma_fuente_de_verdad(monkeypatch):
    monkeypatch.setattr(nucleo_demo, "juego_abierto", lambda usar_cache=True: usar_cache is False)
    assert vigilar.juego_abierto() is True


# ------------------------------------------------------------------ vigilar en Windows
def test_vigilar_lock_en_windows_simulado(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    ruta = str(tmp_path / "v.lock")
    primero = vigilar.tomar_bloqueo(ruta)
    assert primero is not None
    try:
        assert vigilar.tomar_bloqueo(ruta) is None
    finally:
        primero.close()
    assert str(os.getpid()) in pathlib.Path(ruta).read_text(encoding="utf-8")


def test_vigilar_rutas_temporales_usan_el_temporal_del_sistema():
    import tempfile
    tmp = tempfile.gettempdir()
    for ruta in (LOG_VIGILAR_REAL, vigilar.PANEL_LOG, vigilar.OVERLAY_LOG, vigilar.BLOQUEO,
                 vigilar.PID_PANEL, vigilar.PID_OVERLAY):
        assert os.path.dirname(ruta) == tmp, ruta


def test_vigilar_sin_sigkill_sigue_describiendo(monkeypatch):
    monkeypatch.delattr(signal, "SIGKILL", raising=False)
    texto = vigilar.describir_fin(-9)
    assert "SIGKILL" in texto and "falta de memoria" in texto
    assert vigilar.describir_fin(3) == "código 3"


def test_vigilar_panel_y_overlay_en_windows_cuentan_el_pid_que_vive(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    pid_panel, pid_over = tmp_path / "panel.pid", tmp_path / "overlay.pid"
    monkeypatch.setattr(vigilar, "PID_PANEL", str(pid_panel))
    monkeypatch.setattr(vigilar, "PID_OVERLAY", str(pid_over))
    vivos = {4321}
    monkeypatch.setattr(vigilar, "_pid_vivo_windows", lambda pid: pid in vivos)
    assert vigilar.panel_vivo() is None and vigilar.overlay_vivo() is None
    pid_panel.write_text("4321", encoding="utf-8")
    pid_over.write_text("4321", encoding="utf-8")
    assert vigilar.panel_vivo() == 4321 and vigilar.overlay_vivo() == 4321
    vivos.clear()
    assert vigilar.panel_vivo() is None and vigilar.overlay_vivo() is None


def test_vigilar_abre_el_panel_web_en_windows(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(vigilar, "PID_PANEL", str(tmp_path / "panel.pid"))
    abiertos = []
    falso = types.SimpleNamespace(pid=777)
    monkeypatch.setattr(cli, "abrir_panel_web", lambda url: abiertos.append(url) or falso)
    procesos, inicios = [], {}
    vigilar.abrir_panel(None, procesos, inicios)
    assert abiertos == [f"http://127.0.0.1:{vigilar.PUERTO}/panel"]
    assert procesos == [falso] and 777 in inicios
    assert (tmp_path / "panel.pid").read_text(encoding="utf-8") == "777"


def test_vigilar_panel_con_webbrowser_no_deja_pid(monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(cli, "abrir_panel_web", lambda url: None)
    procesos = []
    vigilar.abrir_panel(None, procesos, {})
    assert procesos == []


def test_vigilar_overlay_en_windows_lanza_overlay_windows_cli(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(vigilar, "OVERLAY_LOG", str(tmp_path / "o.log"))
    monkeypatch.setattr(vigilar, "PID_OVERLAY", str(tmp_path / "o.pid"))
    lanzados = []

    def falso_popen(orden, **kw):
        lanzados.append(orden)
        return types.SimpleNamespace(pid=555, args=orden)
    monkeypatch.setattr(vigilar.subprocess, "Popen", falso_popen)
    real_existe = os.path.exists
    monkeypatch.setattr(vigilar.os.path, "exists",
                        lambda r: True if str(r).endswith("overlay_windows_cli.py")
                        else real_existe(r))
    procesos = []
    vigilar.abrir_overlay(procesos)
    assert os.path.basename(lanzados[0][1]) == "overlay_windows_cli.py"
    assert lanzados[0][2:] == ["--url", f"http://127.0.0.1:{vigilar.PUERTO}"]


def test_vigilar_overlay_en_windows_sin_el_guion_no_abre_nada(tmp_path, monkeypatch, capsys):
    como_windows(monkeypatch)
    monkeypatch.setattr(vigilar, "LOG", str(tmp_path / "v.log"))
    real_existe = os.path.exists
    monkeypatch.setattr(vigilar.os.path, "exists",
                        lambda r: False if str(r).endswith("overlay_windows_cli.py")
                        else real_existe(r))
    monkeypatch.setattr(vigilar.subprocess, "Popen",
                        lambda *a, **k: pytest.fail("no debería lanzar nada"))
    procesos = []
    vigilar.abrir_overlay(procesos)
    assert procesos == []


def test_vigilar_overlay_en_linux_sigue_siendo_overlay_py(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(vigilar, "OVERLAY_LOG", str(tmp_path / "o.log"))
    monkeypatch.setattr(vigilar, "PID_OVERLAY", str(tmp_path / "o.pid"))
    lanzados = []
    monkeypatch.setattr(vigilar.subprocess, "Popen",
                        lambda orden, **kw: lanzados.append(orden) or
                        types.SimpleNamespace(pid=1, args=orden))
    vigilar.abrir_overlay([])
    assert os.path.basename(lanzados[0][1]) == "overlay.py"


def test_vigilar_nota_en_windows_sin_bash(monkeypatch):
    como_windows(monkeypatch)
    lanzados = []

    def falso_popen(orden, **kw):
        lanzados.append((orden, kw))
        return types.SimpleNamespace(pid=1)
    monkeypatch.setattr(vigilar.subprocess, "Popen", falso_popen)
    vigilar.lanzar_nota()
    orden, kw = lanzados[0]
    assert isinstance(orden, list) and orden[0] == sys.executable
    assert "bash" not in orden and "notify-send" not in " ".join(orden)
    assert orden[1].endswith(os.path.join("demos", "nota.py"))
    assert "--guardar" in orden
    assert "start_new_session" not in kw


# ------------------------------------------------------------------ listo en Windows
def test_listo_captura_en_windows(monkeypatch):
    monkeypatch.setattr(listo, "_es_windows", lambda: True)
    monkeypatch.setattr(cw, "motivo", lambda: "mss")
    ok, detalle, _ = listo.captura()
    assert ok is True and "mss" in detalle
    monkeypatch.setattr(cw, "motivo", lambda: "sin dxcam ni mss: pip install dxcam (o mss)")
    ok, detalle, arreglo = listo.captura()
    assert ok is False and "pip install" in arreglo


def test_listo_overlay_en_windows(monkeypatch):
    from coach.ui import overlay_windows
    monkeypatch.setattr(listo, "_es_windows", lambda: True)
    monkeypatch.setattr(overlay_windows, "disponible", lambda: True)
    assert listo.overlay()[0] is True
    monkeypatch.setattr(overlay_windows, "disponible", lambda: False)
    assert listo.overlay()[0] is False


def test_listo_tesseract_y_console_log(tmp_path, monkeypatch):
    monkeypatch.setattr(hud_rapido, "tesseract_disponible", lambda: True)
    monkeypatch.setattr(hud_rapido, "tesseract_bin", lambda: "/x/tesseract")
    assert listo.tesseract() == (True, "/x/tesseract", "")
    monkeypatch.setattr(hud_rapido, "tesseract_disponible", lambda: False)
    assert listo.tesseract()[0] is False
    log = tmp_path / "console.log"
    monkeypatch.setattr(log_juego, "RUTA", str(log))
    assert listo.log_juego()[0] is None               # falta: aviso, no bloqueo
    log.write_text("x", encoding="utf-8")
    assert listo.log_juego()[0] is True


def test_listo_en_windows_trae_los_chequeos_nuevos_y_en_linux_los_de_siempre(monkeypatch):
    monkeypatch.setattr(listo, "_es_windows", lambda: False)
    base = [n for n, _ in listo.checks()]
    assert base == ["cuenta", "red", "clave API", "captura", "overlay", "puerto", "disco",
                    "silencio"]
    monkeypatch.setattr(listo, "_es_windows", lambda: True)
    win = [n for n, _ in listo.checks()]
    assert win[:5] == base[:5]
    assert "tesseract" in win and "console.log" in win and win[-1] == "silencio"


def test_listo_puerto_en_windows_usa_acceso_exclusivo(monkeypatch):
    monkeypatch.setattr(listo, "_es_windows", lambda: True)
    # Sin SO_EXCLUSIVEADDRUSE (Linux) se cae a SO_REUSEADDR y no lanza.
    ok, detalle, _ = listo.puerto()
    assert isinstance(ok, bool) and detalle


def test_listo_silencio_sugiere_el_borrado_de_la_plataforma(tmp_path, monkeypatch):
    monkeypatch.setattr(listo.Path, "home", classmethod(lambda cls: tmp_path))
    (tmp_path / ".abrams-silencio").write_text("", encoding="utf-8")
    monkeypatch.setattr(listo, "_es_windows", lambda: True)
    assert listo.silencio()[2].startswith("del ")
    monkeypatch.setattr(listo, "_es_windows", lambda: False)
    assert listo.silencio()[2].startswith("rm ")


# ------------------------------------------------------------------ humo y registro
def test_humo_vivo_usa_el_temporal_del_sistema():
    import importlib
    import tempfile
    humo = importlib.import_module("humo_vivo")
    assert os.path.dirname(humo.LOG_HUMO) == tempfile.gettempdir()
    fuente = (RAIZ / "herramientas" / "humo_vivo.py").read_text(encoding="utf-8")
    assert '"/tmp/' not in fuente


def test_el_registro_de_decisiones_guarda_oro_camino_y_version(tmp_path, monkeypatch):
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "salida" / "decisiones.jsonl"))
    resultado = {"estado": {"estado": "comprar"}, "bolsillo": 1250,
                 "recomendaciones": [{"nombre": "Fleetfoot"}],
                 "camino": [{"id": "a", "estado": "hecho", "nombre": "A", "costo": 500},
                            {"id": "b", "estado": "ahora"}, "basura"],
                 "venta": {"nombre": "X", "vender": "x"}}
    fila = registro.anotar(resultado, {"t": 600, "yo": {"heroe": "abrams", "almas": 3000,
                                                        "items": ["a"]}, "fuente": "vivo"})
    leida = registro.leer_todas()[0]
    assert leida == json.loads(json.dumps(fila, ensure_ascii=False))
    assert leida["oro"] == 1250
    assert leida["camino"] == [{"id": "a", "estado": "hecho"}, {"id": "b", "estado": "ahora"}]
    assert leida["version"] and leida["version"] != ""
    # Nada de lo que ya había se quitó ni se renombró.
    for campo in ("ts", "t", "heroe", "almas", "estado", "recomendado", "venta", "ms",
                  "fuente", "items", "venta_id"):
        assert campo in leida
    assert leida["recomendado"] == ["Fleetfoot"] and leida["venta_id"] == "x"


def test_registro_sin_camino_ni_oro_no_falla(tmp_path, monkeypatch):
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "d.jsonl"))
    fila = registro.anotar({}, {})
    assert fila["oro"] is None and fila["camino"] == []


# ------------------------------------------------------------------ coach.cli
def test_cli_ayuda_y_orden_desconocida(capsys):
    assert cli.main(["ayuda"]) == 0
    assert "el ciclo de una sesión" in capsys.readouterr().out
    assert cli.main(["nada-de-esto"]) == 1
    assert "orden desconocida" in capsys.readouterr().out


def test_cli_cubre_todas_las_ordenes_de_cli_sh():
    for orden in ("demo", "jugar", "abrir", "esperar", "listo", "estado", "archivar",
                  "informe", "nota", "plan", "aperturas", "sesion", "verificar", "parar",
                  "version", "ayuda"):
        assert orden in cli.AYUDA or orden in cli.SCRIPTS or orden in (
            "abrir", "jugar", "demo", "estado", "archivar", "parar", "version", "ayuda")
    for orden, script in cli.SCRIPTS.items():
        assert (RAIZ / script).exists(), (orden, script)


def test_cli_despacha_a_los_scripts(monkeypatch):
    llamadas = []
    monkeypatch.setattr(cli.subprocess, "call", lambda orden, **kw: llamadas.append(orden) or 0)
    for orden, script in cli.SCRIPTS.items():
        assert cli.main([orden, "--x"]) == 0
        assert os.path.normpath(llamadas[-1][1]).endswith(os.path.normpath(script))
        assert llamadas[-1][-1] == "--x"


def test_cli_archivar_encadena_el_resultado_con_la_misma_base(monkeypatch):
    llamadas = []
    monkeypatch.setattr(cli.subprocess, "call", lambda orden, **kw: llamadas.append(orden) or 0)
    assert cli.main(["archivar", "--db", "x.db"]) == 0
    assert llamadas[0][1].endswith("archivar.py")
    assert llamadas[1][1].endswith("registrar_resultado.py")
    assert llamadas[1][-2:] == ["--db", "x.db"]
    llamadas.clear()
    monkeypatch.setattr(cli.subprocess, "call", lambda orden, **kw: llamadas.append(orden) or 3)
    assert cli.main(["archivar"]) == 3
    assert len(llamadas) == 1                         # si falla, no se registran resultados


def test_cli_version(capsys):
    assert cli.main(["version"]) == 0
    assert "Deadlock Coach" in capsys.readouterr().out


def test_cli_orden_del_coach_segun_la_fuente():
    demo = cli.orden_coach("simulado", 8123, cuenta="1", heroe="abrams")
    assert demo[2:] == ["--fuente", "simulado", "--puerto", "8123"]      # sin cuenta/héroe
    jugar = cli.orden_coach("auto", 8090, cuenta="42", heroe="abrams")
    assert jugar[2:] == ["--fuente", "auto", "--puerto", "8090", "--cuenta", "42",
                         "--mi-heroe", "abrams"]
    assert "--cuenta" not in cli.orden_coach("auto", 8090)


def test_cli_url_del_panel_apunta_a_panel():
    assert cli._normalizar_url_panel("http://127.0.0.1:8090") == "http://127.0.0.1:8090/panel"
    assert cli._normalizar_url_panel("http://127.0.0.1:8090/") == "http://127.0.0.1:8090/panel"
    assert cli._normalizar_url_panel("http://127.0.0.1:8090/tarjeta") == \
        "http://127.0.0.1:8090/tarjeta"


def test_cli_orden_del_navegador_es_modo_app():
    orden = cli.orden_panel_web("msedge.exe", "http://127.0.0.1:8090/panel")
    assert orden[0] == "msedge.exe"
    assert "--app=http://127.0.0.1:8090/panel" in orden
    assert "--window-size=460,920" in orden
    assert "--disable-extensions" in orden
    assert "--disable-background-mode" in orden
    assert any(a.startswith("--user-data-dir=") for a in orden)


def test_cli_abre_el_panel_en_el_navegador_encontrado(monkeypatch):
    lanzados = []
    monkeypatch.setattr(cli, "buscar_navegador", lambda: r"C:\x\msedge.exe")
    falso = types.SimpleNamespace(pid=9)
    monkeypatch.setattr(cli.subprocess, "Popen", lambda orden, **kw: lanzados.append(orden) or falso)
    assert cli.abrir_panel_web("http://127.0.0.1:8090") is falso
    assert lanzados[0][1] == "--app=http://127.0.0.1:8090/panel"


def test_cli_sin_navegador_o_si_falla_cae_a_webbrowser(monkeypatch):
    abiertas = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: abiertas.append(url))
    monkeypatch.setattr(cli, "buscar_navegador", lambda: None)
    assert cli.abrir_panel_web("http://127.0.0.1:8090") is None
    assert abiertas == ["http://127.0.0.1:8090/panel"]
    monkeypatch.setattr(cli, "buscar_navegador", lambda: "/x/chrome")

    def falla(*a, **k):
        raise OSError("no arranca")
    monkeypatch.setattr(cli.subprocess, "Popen", falla)
    assert cli.abrir_panel_web("http://127.0.0.1:8090") is None
    assert len(abiertas) == 2


def test_cli_buscar_navegador_en_windows_por_carpetas(tmp_path, monkeypatch):
    como_windows(monkeypatch)
    monkeypatch.setattr(cli.shutil, "which", lambda n: None)
    exe = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("", encoding="utf-8")
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path))
    assert cli.buscar_navegador() == str(exe)


def test_cli_demo_arranca_abre_y_apaga_el_coach(monkeypatch):
    eventos = []

    class Proc:
        pid = 31337

        def __init__(self):
            self.vivo = True

        def poll(self):
            return None if self.vivo else 0

        def terminate(self):
            eventos.append("terminate")
            self.vivo = False

        def wait(self, timeout=None):
            return 0

    coach, ventana = Proc(), Proc()
    monkeypatch.setattr(cli, "coach_vivo", lambda puerto=cli.PUERTO: False)
    monkeypatch.setattr(cli, "arrancar_coach", lambda *a, **k: eventos.append(a) or coach)
    monkeypatch.setattr(cli, "esperar_salud", lambda *a, **k: True)
    monkeypatch.setattr(cli, "abrir_panel_web", lambda url: eventos.append(url) or ventana)
    monkeypatch.setattr(cli, "_escribir_pid", lambda *a: None)
    como_windows(monkeypatch)
    assert cli.main(["demo", "--puerto", "8123"]) == 0
    assert eventos[0][0] == "simulado" and eventos[0][1] == 8123
    assert eventos[1] == "http://127.0.0.1:8123/panel"
    assert eventos[-1] == "terminate" and coach.poll() == 0   # al cerrar el panel se apaga


def test_cli_jugar_usa_fuente_auto_con_cuenta_y_heroe(monkeypatch):
    pedido = {}
    monkeypatch.setattr(cli, "coach_vivo", lambda puerto=cli.PUERTO: False)
    monkeypatch.setattr(cli, "cuenta_guardada", lambda: "777")
    monkeypatch.setattr(cli, "arrancar_coach",
                        lambda fuente, puerto, cuenta, heroe: pedido.update(
                            f=fuente, c=cuenta, h=heroe) or types.SimpleNamespace(
                            poll=lambda: 0, terminate=lambda: None, wait=lambda timeout=None: 0))
    monkeypatch.setattr(cli, "esperar_salud", lambda *a, **k: True)
    monkeypatch.setattr(cli, "abrir_panel_web", lambda url: types.SimpleNamespace(
        pid=1, wait=lambda: 0))
    monkeypatch.setattr(cli, "_escribir_pid", lambda *a: None)
    como_windows(monkeypatch)
    monkeypatch.delenv("ABRAMS_HEROE", raising=False)
    assert cli.main(["jugar"]) == 0
    assert pedido == {"f": "auto", "c": "777", "h": "abrams"}


def test_cli_doble_clic_sin_argumentos_abre_jugar_y_desde_terminal_hace_estado(monkeypatch):
    llamadas = []
    monkeypatch.setattr(cli.rutas, "es_consola_propia", lambda: True)
    monkeypatch.setattr(cli.rutas, "ocultar_consola_propia", lambda: llamadas.append("ocultar") or True)
    monkeypatch.setattr(cli, "_sesion", lambda fuente, args, heroe=None: llamadas.append(fuente) or 0)
    assert cli.main([]) == 0
    assert llamadas == ["ocultar", "auto"]

    llamadas.clear()
    monkeypatch.setattr(cli.rutas, "es_consola_propia", lambda: False)
    monkeypatch.setattr(cli, "cmd_estado", lambda: llamadas.append("estado") or 0)
    assert cli.main([]) == 0
    assert llamadas == ["estado"]


def test_cli_demo_oculta_consola_propia(monkeypatch):
    oculto = []
    monkeypatch.setattr(cli.rutas, "ocultar_consola_propia", lambda: oculto.append(1) or True)
    monkeypatch.setattr(cli, "_sesion", lambda *a, **k: 0)
    assert cli.main(["demo"]) == 0
    assert oculto == [1]


def test_cli_si_el_coach_no_responde_lo_apaga_y_falla(monkeypatch):
    cerrado = []
    proc = types.SimpleNamespace(poll=lambda: None, terminate=lambda: cerrado.append(1),
                                 wait=lambda timeout=None: 0)
    monkeypatch.setattr(cli, "coach_vivo", lambda puerto=cli.PUERTO: False)
    monkeypatch.setattr(cli, "arrancar_coach", lambda *a, **k: proc)
    monkeypatch.setattr(cli, "esperar_salud", lambda *a, **k: False)
    assert cli.main(["demo"]) == 1
    assert cerrado == [1]


def test_cli_parar_no_se_mata_a_si_mismo(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "PID_COACH", str(tmp_path / "c.pid"))
    monkeypatch.setattr(cli, "PID_PANEL", str(tmp_path / "p.pid"))
    (tmp_path / "c.pid").write_text(str(os.getpid()), encoding="utf-8")
    assert cli.cmd_parar() == 0
    assert not (tmp_path / "c.pid").exists()


def test_el_wrapper_de_la_raiz_importa_y_muestra_la_version():
    p = subprocess.run([sys.executable, str(RAIZ / "deadlock_coach.py"), "version"],
                       capture_output=True, text=True, timeout=60, cwd=RAIZ)
    assert p.returncode == 0, p.stderr[-500:]
    assert "Deadlock Coach" in p.stdout


def test_listo_no_truena_con_la_salida_de_windows():
    """Con la salida redirigida, Windows da cp1252: un «→» o un «≤» no debe tumbar el programa."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    raiz = Path(__file__).resolve().parent.parent
    entorno = {k: v for k, v in os.environ.items() if k != "PYTHONUTF8"}
    r = subprocess.run([sys.executable, "-c",
                        "import sys; sys.path.insert(0, '.'); from coach import rutas;"
                        "rutas.asegurar_salida_estandar(); print('ahorra \\u2192 compra \\u2264 800')"],
                       cwd=raiz, capture_output=True, env={**entorno, "PYTHONIOENCODING": "cp1252"}, timeout=60)
    assert r.returncode == 0, r.stderr.decode(errors="replace")
    assert r.stdout.decode("utf-8").strip() == "ahorra \u2192 compra \u2264 800"


def test_sin_cuadro_de_dxcam_usa_mss(monkeypatch):
    """Visto en Windows real: con la cámara recreada y la pantalla quieta, dxcam no daba imagen."""
    from coach.fuentes import captura_windows as cw

    monkeypatch.setattr(cw.sys, "platform", "win32")
    monkeypatch.setattr(cw, "activar_dpi_consciente", lambda: None)
    monkeypatch.setattr(cw, "salidas", lambda: [("D", 0, 0, 10, 10, 1)])
    monkeypatch.setattr(cw, "_importar_dxcam", lambda: object())
    monkeypatch.setattr(cw, "_capturar_dx", lambda *a: None)
    monkeypatch.setattr(cw, "_importar_mss", lambda: "mss")
    monkeypatch.setattr(cw, "_grab_mss", lambda mss, region: region)
    assert cw.capturar(0, 0, 10, 10) == {"left": 0, "top": 0, "width": 10, "height": 10}


def test_el_perfil_del_panel_no_traduce(tmp_path):
    import json

    from coach import cli

    cli.preparar_perfil_panel(str(tmp_path))
    archivo = tmp_path / "Default" / "Preferences"
    assert json.loads(archivo.read_text())["translate"]["enabled"] is False
    archivo.write_text("{}")
    cli.preparar_perfil_panel(str(tmp_path))                # el que ya existe no se toca
    assert archivo.read_text() == "{}"
