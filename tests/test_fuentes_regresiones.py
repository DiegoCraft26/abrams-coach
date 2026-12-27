"""Regresiones de hud_rapido y live_api: fallos reproducidos en la auditoría del 2026-12-22.

Sin red, sin pantalla y sin Tesseract: todo lo externo se sustituye por dobles.
"""
import http.client
import itertools
import json
import subprocess
import urllib.error
import urllib.request

import pytest
from PIL import Image

from coach import cuota, en_vivo
from coach.fuentes import hud_rapido, live_api


@pytest.fixture
def api(tmp_path, monkeypatch):
    """live_api con cachés, cupo y pausa propios: nada toca los de la app real."""
    monkeypatch.setattr(live_api, "RUTA_CACHE_URL", str(tmp_path / "urls.json"))
    monkeypatch.setattr(live_api, "RUTA_NEGADAS", str(tmp_path / "negadas.json"))
    monkeypatch.setattr(live_api, "_cache_url", {})
    monkeypatch.setattr(live_api, "_sin_cuota", {})
    monkeypatch.setattr(live_api, "_sin_tv", {})
    monkeypatch.setattr(live_api, "_cache_lista", {"ts": 0.0, "urls": {}})
    monkeypatch.setattr(live_api, "_apuntar", lambda *a, **k: None)
    monkeypatch.setattr(en_vivo, "_PAUSA_HASTA", 0.0)
    fichas = {"tomadas": 0, "devueltas": 0}

    def tomar(_permiso):
        fichas["tomadas"] += 1
        return True

    def devolver(_permiso):
        fichas["devueltas"] += 1

    monkeypatch.setattr(cuota, "tomar", tomar)
    monkeypatch.setattr(cuota, "devolver", devolver)
    return fichas


# --- live_api ------------------------------------------------------------------
def test_partida_sin_tv_devuelve_none_y_lo_cuenta(api):
    """`urls_sin_tv` no estaba en `_metricas`: KeyError en vez de None."""
    antes = live_api.metricas().get("urls_sin_tv", 0)
    live_api.marcar_sin_tv(77)
    assert live_api.url_broadcast(77) is None
    assert live_api.metricas()["urls_sin_tv"] == antes + 1
    assert api["tomadas"] == 0


def test_url_nula_del_listado_no_revienta_ni_envenena_la_cache(api, monkeypatch):
    """Una partida listada con `broadcast_url: null` daba AttributeError y dejaba None
    cacheado una hora, así que la URL buena no se volvía a pedir."""
    def get(url, timeout=20.0):
        if url.endswith("/live/urls"):
            return [{"match_id": 5, "broadcast_url": None},
                    {"match_id": 6, "broadcast_url": "http://tv/seis"}]
        return {"broadcast_url": "http://tv/cinco"}

    monkeypatch.setattr(live_api, "_get_json", get)
    assert live_api.urls_en_vivo() == {6: "http://tv/seis"}
    assert live_api.url_broadcast(5) == "http://tv/cinco"


@pytest.mark.parametrize("cuerpo", [7, True, {"error": "x"}, "texto", None])
def test_listado_con_json_inesperado_da_vacio(api, monkeypatch, cuerpo):
    monkeypatch.setattr(live_api, "_get_json", lambda url, timeout=20.0: cuerpo)
    assert live_api.urls_en_vivo(forzar=True) == {}


@pytest.mark.parametrize("cuerpo", [["x"], "texto", 7, {"broadcast_url": 7}])
def test_live_url_con_json_inesperado_da_none(api, monkeypatch, cuerpo):
    monkeypatch.setattr(live_api, "_get_json", lambda url, timeout=20.0: cuerpo)
    assert live_api.url_broadcast(5, forzar=True) is None
    assert live_api._cache_url == {}


def test_cache_de_urls_con_entrada_dict_no_rompe_el_arranque(api):
    """`valor[0]` sobre un dict es KeyError, y esto corre al importar el módulo."""
    with open(live_api.RUTA_CACHE_URL, "w", encoding="utf-8") as f:
        json.dump({"7": {"url": "http://tv/x"}}, f)
    live_api._cargar_cache_url()
    assert live_api._cache_url == {}


class _Respuesta:
    def __init__(self, cuerpo):
        self.cuerpo = cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        if isinstance(self.cuerpo, Exception):
            raise self.cuerpo
        return self.cuerpo


@pytest.mark.parametrize("cuerpo", [http.client.IncompleteRead(b"{"), b"{no json", b"\xff",
                                    TimeoutError("lectura")])
def test_respuesta_rota_no_devuelve_la_ficha(api, monkeypatch, cuerpo):
    """El servidor ya contestó 200: esa consulta contó. Devolver la ficha local permitía
    pasar de las 6 por hora."""
    monkeypatch.setattr(urllib.request, "urlopen", lambda *a, **k: _Respuesta(cuerpo))
    assert live_api.url_broadcast(5, forzar=True) is None
    assert api == {"tomadas": 1, "devueltas": 0}


def test_sin_conexion_si_devuelve_la_ficha(api, monkeypatch):
    def urlopen(*a, **k):
        raise urllib.error.URLError("sin red")

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    assert live_api.url_broadcast(5, forzar=True) is None
    assert api == {"tomadas": 1, "devueltas": 1}


@pytest.mark.parametrize("linea", [": keep-alive\n", "\n", 'data: {"otro": 1}\n'])
def test_instantanea_respeta_el_plazo_aunque_no_lleguen_filas(api, monkeypatch, linea):
    """El plazo solo se miraba tras una fila válida: con latidos no volvía nunca."""
    reloj = itertools.count(1000.0, 0.5)
    monkeypatch.setattr(live_api.time, "time", lambda: next(reloj))
    leidas = []

    def lineas(url, timeout):
        for i in range(500):             # en la vida real, infinito
            leidas.append(i)
            yield linea

    monkeypatch.setattr(live_api, "_lineas", lineas)
    assert live_api.instantanea(url="http://tv/x", segundos=5.0) is None
    assert len(leidas) < 50


# --- hud_rapido ----------------------------------------------------------------
def _ocr_falso(monkeypatch, reloj="12:34", oro="1,234"):
    def ocr(imagen, caja, escala=6, whitelist="", psm="7", umbral=140):
        valor = reloj if ":" in whitelist else oro
        if isinstance(valor, Exception):
            raise valor
        return valor

    monkeypatch.setattr(hud_rapido, "_ocr", ocr)


@pytest.mark.parametrize("texto,t", [("9:75", None), ("12:60", None), ("9:59", 599),
                                     ("0:00", 0)])
def test_reloj_con_segundos_imposibles_no_se_publica(monkeypatch, texto, t):
    """«9:75» se publicaba como 10:15."""
    _ocr_falso(monkeypatch, reloj=texto)
    assert hud_rapido.leer(Image.new("RGB", (2560, 1440)))["t"] == t


def test_un_fallo_del_oro_no_tira_el_reloj(monkeypatch):
    _ocr_falso(monkeypatch, oro=subprocess.TimeoutExpired("tesseract", 10))
    r = hud_rapido.leer(Image.new("RGB", (2560, 1440)))
    assert (r["t"], r["oro"]) == (754, None)
    assert "TimeoutExpired" in r["error_oro"]


def test_un_fallo_del_reloj_se_sigue_viendo(monkeypatch):
    _ocr_falso(monkeypatch, reloj=OSError("sin tesseract"))
    with pytest.raises(OSError):
        hud_rapido.leer(Image.new("RGB", (2560, 1440)))


@pytest.mark.parametrize("escritorio,monitor,origen", [
    ((4480, 1440), (2560, 1440), (1920, 0)),     # el de referencia
    ((2560, 1440), (1920, 1080), (0, 0)),        # cambió la resolución, tamaño cacheado
    ((3840, 1080), (1920, 1080), (0, 0)),        # dos 1080p, juego a la izquierda
    ((3840, 1080), (1920, 1080), (1920, 0)),     # dos 1080p, juego a la derecha
    ((5120, 1440), (2560, 1440), (2560, 0)),     # dos 1440p
    ((3000, 1920), (1920, 1080), (0, 0)),        # 1080p + uno vertical
])
def test_las_cajas_caen_en_el_hud_del_monitor_capturado(monkeypatch, escritorio, monitor,
                                                        origen):
    """Fuera del escritorio de 4480×1440 el recorte caía en otro sitio sin avisar."""
    im = Image.new("RGB", monitor)
    fx, fy = monitor[0] / 2560, monitor[1] / 1440
    colores = {"reloj": (200, 0, 0), "oro": (0, 200, 0)}
    for nombre, color in colores.items():
        x0, y0, x1, y1 = hud_rapido.CAJAS_MONITOR[nombre]
        im.paste(color, (int(x0 * fx), int(y0 * fy), int(x1 * fx), int(y1 * fy)))
    capturas = []

    def capturar(caja=None):
        capturas.append(1)
        return im, origen

    vistos = {}

    def ocr(imagen, caja, escala=6, whitelist="", psm="7", umbral=140):
        nombre = "reloj" if ":" in whitelist else "oro"
        vistos[nombre] = imagen.crop(caja).getcolors()
        return ""

    monkeypatch.setattr(hud_rapido, "_capturar_monitor", capturar)
    monkeypatch.setattr(hud_rapido, "_ocr", ocr)
    hud_rapido.leer(hud_rapido.MarcoPerezoso(tamano=escritorio))
    for nombre, color in colores.items():
        assert [c for _, c in vistos[nombre]] == [color], nombre
    assert len(capturas) == 1


def test_las_cajas_propias_siguen_en_coordenadas_del_escritorio(monkeypatch):
    im = Image.new("RGB", (2560, 1440))
    im.paste((200, 0, 0), (100, 100, 200, 150))
    vistos = {}

    def ocr(imagen, caja, escala=6, whitelist="", psm="7", umbral=140):
        vistos["reloj" if ":" in whitelist else "oro"] = imagen.crop(caja).getcolors()
        return ""

    monkeypatch.setattr(hud_rapido, "_capturar_monitor", lambda caja=None: (im, (1920, 0)))
    monkeypatch.setattr(hud_rapido, "_ocr", ocr)
    hud_rapido.leer(hud_rapido.MarcoPerezoso(tamano=(4480, 1440)),
                    cajas={"reloj": [2020, 100, 2120, 150]})
    assert [c for _, c in vistos["reloj"]] == [(200, 0, 0)]


def test_dos_lectores_a_la_vez_hacen_una_sola_captura(monkeypatch):
    """Reloj y oro van en dos hebras: sin captura previa las dos veían `_cuadro` vacío y
    pedían el monitor dos veces por ciclo."""
    import time
    capturas = []

    def capturar(caja=None):
        capturas.append(1)
        time.sleep(0.05)                 # la captura real tarda ~30 ms
        return Image.new("RGB", (2560, 1440)), (1920, 0)

    def ocr(imagen, caja, escala=6, whitelist="", psm="7", umbral=140):
        imagen.crop(caja)
        return ""

    monkeypatch.setattr(hud_rapido, "_capturar_monitor", capturar)
    monkeypatch.setattr(hud_rapido, "_ocr", ocr)
    hud_rapido.leer(hud_rapido.MarcoPerezoso(), cajas={"reloj": [3150, 8, 3266, 52]})
    assert len(capturas) == 1
