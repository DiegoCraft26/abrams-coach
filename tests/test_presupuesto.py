"""El presupuesto de lectura: el freno que evita gastar la ventana de la API.

Estas pruebas fijan el contrato que evita repetir el fallo del 2026-11-19 (el ingestor
leía 1.18 GB en una sola llamada contra un techo de 1 GB/minuto):

- se reserva antes de llamar y se corrige con lo que diga el servidor;
- las dos ventanas (minuto y hora) se respetan a la vez;
- una llamada que falló devuelve lo reservado;
- `Retry-After` se entiende en sus dos formas y nunca es negativo;
- el conteo sobrevive al reinicio y un archivo corrupto no rompe nada.
"""
import os
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import presupuesto      # noqa: E402

MB = 1024 * 1024


def _limpio(tmp_path, monkeypatch, minuto=100 * MB, hora=100 * MB):
    monkeypatch.setattr(presupuesto, "RUTA", str(tmp_path / "presupuesto.json"))
    monkeypatch.setattr(presupuesto, "_baldes", {})
    monkeypatch.setattr(presupuesto, "_cargado", True)
    monkeypatch.setattr(presupuesto, "_ultima_reserva", 0.0)
    monkeypatch.setenv("ABRAMS_PRESUPUESTO_MINUTO", str(minuto))
    monkeypatch.setenv("ABRAMS_PRESUPUESTO_HORA", str(hora))


def test_arranca_lleno_y_se_agota(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    assert presupuesto.disponible("hora") == 100 * MB
    assert presupuesto.reservar(60 * MB) is True
    assert presupuesto.reservar(60 * MB) is False, "no cabe en la hora"


def test_la_ventana_de_minuto_es_la_que_salta(tmp_path, monkeypatch):
    """Caso real: 1.18 GB de golpe contra 1 GB/minuto, con la hora casi vacía."""
    _limpio(tmp_path, monkeypatch, minuto=1 * 1024 * MB, hora=10 * 1024 * MB)
    assert presupuesto.reservar(8 * MB) is True
    presupuesto.asentar(1183 * MB)          # una llamada del patrón viejo
    assert presupuesto.reservar(8 * MB) is False, "el minuto ya no da"
    assert presupuesto.estado()["minuto"]["usado_pct"] > 99
    assert presupuesto.faltan_s(8 * MB) > 0


def test_asentar_corrige_en_las_dos_direcciones(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    # Lee menos de lo reservado: el sobrante vuelve.
    assert presupuesto.reservar(8 * MB) is True
    presupuesto.asentar(2 * MB)
    assert abs(presupuesto.disponible("hora") - 98 * MB) < 10_000
    # Lee más de lo reservado: se paga la diferencia.
    assert presupuesto.reservar(8 * MB) is True
    presupuesto.asentar(20 * MB)
    assert abs(presupuesto.disponible("hora") - 78 * MB) < 10_000


def test_asentar_no_pasa_de_la_capacidad(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    assert presupuesto.reservar(8 * MB) is True
    presupuesto.asentar(0)                   # crédito por una llamada que no leyó
    assert presupuesto.disponible("hora") <= 100 * MB


def test_devolver_la_reserva_cuando_la_llamada_falla(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    assert presupuesto.reservar(30 * MB) is True
    presupuesto.devolver()
    assert abs(presupuesto.disponible("hora") - 100 * MB) < 10_000


def test_el_conteo_sobrevive_al_reinicio(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    assert presupuesto.reservar(70 * MB) is True
    presupuesto.asentar(70 * MB)
    monkeypatch.setattr(presupuesto, "_baldes", {})
    monkeypatch.setattr(presupuesto, "_cargado", False)
    assert presupuesto.reservar(40 * MB) is False, "reiniciar no devuelve presupuesto"


def test_un_archivo_corrupto_no_rompe_el_arranque(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    (tmp_path / "presupuesto.json").write_text("{esto no es json", encoding="utf-8")
    monkeypatch.setattr(presupuesto, "_cargado", False)
    assert presupuesto.reservar(8 * MB) is True


def test_retry_after_en_segundos_y_en_fecha(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    assert presupuesto.retry_s({"Retry-After": "51"}) == 51.0
    assert presupuesto.retry_s({"retry-after": "0"}) == 0.0
    # Una fecha HTTP vencida da 0, no negativo.
    assert presupuesto.retry_s(
        {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}) == 0.0
    # Basura o ausencia: el valor por defecto, sin lanzar.
    assert presupuesto.retry_s({"Retry-After": "mañana"}) == 30.0
    assert presupuesto.retry_s({}) == 30.0
    assert presupuesto.retry_s(None) == 30.0


def test_la_recarga_devuelve_presupuesto_con_el_tiempo(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch, minuto=10 * MB, hora=100 * MB)
    assert presupuesto.reservar(10 * MB) is True
    presupuesto.asentar(10 * MB)
    assert presupuesto.faltan_s(10 * MB) > 0
    # Media hora más tarde la ventana de la hora repuso la mitad.
    balde = presupuesto._baldes["hora"]
    balde["ts"] -= 1800
    balde_min = presupuesto._baldes["minuto"]
    balde_min["ts"] -= 3600
    assert presupuesto.disponible("hora") > 45 * MB
    assert presupuesto.reservar(10 * MB) is True


def test_resumen_no_lanza_sin_estado(tmp_path, monkeypatch):
    _limpio(tmp_path, monkeypatch)
    texto = presupuesto.resumen()
    assert "presupuesto:" in texto and "GB" in texto
