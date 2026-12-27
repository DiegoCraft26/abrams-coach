"""Cortes y trozos incompletos del stream SSE (`en_vivo.Escucha`), sin red."""
import http.client
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import en_vivo as EV  # noqa: E402


def _fila(i, tick):
    return {"tick": tick, "m_unEconAccountID": 1000 + i, "m_iTeamNum": 2 if i < 6 else 3,
            "m_PlayerDataGlobal__m_iGold": 100, "m_PlayerDataGlobal__m_iGoldNetWorth": 1000 + i,
            "m_PlayerDataGlobal__m_nHeroID": 10}


def test_un_corte_a_mitad_de_chunk_reconecta(monkeypatch):
    """`IncompleteRead` no es OSError: mataba el hilo y no se reconectaba nunca."""
    aperturas = []

    class Cortada:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            yield b"data: " + json.dumps(_fila(0, 64)).encode()
            raise http.client.IncompleteRead(b"")

    escucha = EV.Escucha(1, url_tv="http://tv/x")

    def abrir(*a, **k):
        aperturas.append(1)
        if len(aperturas) == 2:
            escucha._parar.set()
        return Cortada()

    monkeypatch.setattr(EV, "_abrir", abrir)
    monkeypatch.setattr(EV, "ESPERAS_RECONEXION_S", (0.0,))
    monkeypatch.setattr(escucha, "_anotar_apertura", lambda: None)
    escucha._bucle()                              # en este hilo: si lanza, el test falla
    assert len(aperturas) == 2
    assert any("IncompleteRead" in e["texto"] for e in EV.DIARIO.resumen()["errores"])
    assert escucha.conectado is False


def test_un_trozo_sin_mi_fila_conserva_los_equipos():
    escucha = EV.Escucha(1, cuenta=1000, url_tv="http://tv/x")
    escucha._publicar([_fila(i, 64) for i in range(12)])
    estado = escucha._publicar([_fila(i, 128) for i in range(1, 12)])
    assert estado["yo"]["cuenta"] == 1000
    assert len(estado["aliados"]) == 5
    assert len(estado["enemigos"]) == 6
