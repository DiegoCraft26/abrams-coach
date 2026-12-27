"""Stream en vivo que llega ATRASADO (auditoría 2026-12-09, P2).

151347617: el broadcast entregó la partida a ~0.25× durante 25 min de pared (t 14→399)
y el coach publicó como «en vivo» consejos del minuto 3 con la partida en el 25. La
detección de `run.py` solo miraba el tick PARADO, no el tick lento.

Lo que se fija:
1. `Escucha.atraso_s` ≈ 0 con un stream a 1× y crece con uno a 0.25×;
2. el historial que se repite al conectar (más rápido que la pared) no tapa el atraso;
3. cada apertura de conexión reinicia la medida;
4. `run.reconectar_si_atrasado` con > 120 s publica el aviso en el panel, apunta la
   telemetría, corta la escucha y fuerza la reapertura; con un stream sano no hace nada.
"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

import pytest  # noqa: E402

from coach import en_vivo as EV  # noqa: E402


class Reloj:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


@pytest.fixture
def escucha(monkeypatch):
    reloj = Reloj()
    monkeypatch.setattr(EV.time, "time", reloj)
    # Sin red ni parser: el «grupo» ya es el estado.
    monkeypatch.setattr(EV, "interpretar", lambda grupo, *a, **k: dict(grupo[0]))
    monkeypatch.setattr(EV, "_heroes", lambda: {})
    e = EV.Escucha(151347617, url_tv="http://tv/x")
    return e, reloj


def _alimentar(e, reloj, t_partida, paso_pared, velocidad, n):
    """n estados; la pared avanza `paso_pared` y la partida `paso_pared·velocidad`."""
    t = t_partida
    for i in range(n):
        e._publicar([{"tick": int(t * 64), "t": t, "yo": {"cuenta": 1}}])
        reloj.t += paso_pared
        t += paso_pared * velocidad
    return t


def test_stream_sano_no_acumula_atraso(escucha):
    e, reloj = escucha
    _alimentar(e, reloj, 100.0, 1.0, 1.0, 600)        # 10 min a 1×
    assert e.atraso_s() < 2.0


def test_stream_a_un_cuarto_acumula_atraso(escucha):
    e, reloj = escucha
    _alimentar(e, reloj, 14.0, 1.0, 0.25, 200)         # 200 s de pared, 50 de partida
    assert 140 <= e.atraso_s() <= 151, e.atraso_s()


def test_el_historial_repetido_al_conectar_no_tapa_el_atraso(escucha):
    e, reloj = escucha
    # Al conectar el stream repite 20 min de historial en 10 s y luego va lento.
    t = _alimentar(e, reloj, 0.0, 0.1, 1200.0, 100)
    assert e.atraso_s() < 1.0
    _alimentar(e, reloj, t, 1.0, 0.25, 200)
    assert e.atraso_s() > 120, e.atraso_s()


def test_la_medida_se_reinicia_en_cada_conexion(escucha):
    e, reloj = escucha
    _alimentar(e, reloj, 14.0, 1.0, 0.25, 200)
    assert e.atraso_s() > 120
    # Lo que hace `_bucle` al abrir una conexión nueva.
    e._adelanto_max = e._adelanto_ult = None
    assert e.atraso_s() == 0.0
    _alimentar(e, reloj, 1543.0, 1.0, 1.0, 30)
    assert e.atraso_s() < 2.0


# ----------------------------------------------------------------- run.py

class EscuchaFalsa:
    def __init__(self, atraso):
        self._a = atraso
        self.parada = False

    def atraso_s(self):
        return self._a

    def parar(self, espera=2.0):
        self.parada = True
        return self


def _st(escucha):
    return {"match": 151347617, "escucha": escucha, "url_ts": 12345.0,
            "tick": 999, "tick_desde": 0.0, "avisado": True}


def test_run_reconecta_y_avisa_si_el_stream_va_atrasado(monkeypatch):
    import run as R
    from coach import telemetria
    anotado = []
    monkeypatch.setattr(telemetria, "anotar", lambda ev, **k: anotado.append((ev, k)))
    publicado = []
    e = EscuchaFalsa(atraso=1140.0)                 # 19 min, como 151347617
    st = _st(e)
    assert R.reconectar_si_atrasado(st, e, {"t": 399.0}, publicado.append) is True
    assert e.parada and st["escucha"] is None
    assert st["url_ts"] == 0.0 and st["tick"] is None and st["avisado"] is False
    assert len(publicado) == 1
    msg = publicado[0]
    assert msg["listo"] is False and "atrasado" in msg["mensaje"]
    assert "19 min" in msg["mensaje"] and msg["atraso_s"] == 1140.0
    assert anotado and anotado[0][0] == "stream_atrasado"
    assert anotado[0][1]["atraso_s"] == 1140


def test_run_no_toca_un_stream_sano():
    import run as R
    publicado = []
    for atraso in (0.0, 30.0, R.ATRASO_MAX_S):
        e = EscuchaFalsa(atraso)
        st = _st(e)
        assert R.reconectar_si_atrasado(st, e, {"t": 900.0}, publicado.append) is False
        assert not e.parada and st["escucha"] is e
    assert not publicado
