"""Identidad de la partida: de dónde sale el id y cuándo se puede creer.

Regla del relevo: si no hay certeza, se muestra fase y héroe y «sin datos», nunca una
partida falsa. Y no se gasta cuota de espectador en un id que no está validado.
"""
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))

from coach.fuentes import api_vivo  # noqa: E402


def _limpiar(monkeypatch):
    monkeypatch.setattr(api_vivo, "_cache",
                        {"match": None, "via": None, "detalle": "", "ts": 0.0})
    monkeypatch.setattr(api_vivo, "_vacios", 0)


def test_hud_y_console_log_de_acuerdo_no_gastan_api(monkeypatch):
    _limpiar(monkeypatch)
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: 134452212)
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: 134452212)

    def _no_llamar(*a, **k):
        raise AssertionError("no debía preguntar a la API")

    monkeypatch.setattr(api_vivo.en_vivo, "partidas_con_broadcast", _no_llamar)
    monkeypatch.setattr(api_vivo.en_vivo, "partida_activa", _no_llamar)

    hallado = api_vivo.descubrir(cuenta=123456789, forzar=True)
    assert hallado["match"] == 134452212
    assert hallado["via"] == "hud+log"


def test_solo_el_console_log_sirve_como_candidato(monkeypatch):
    _limpiar(monkeypatch)
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: None)
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: 134452212)
    monkeypatch.setattr(api_vivo.en_vivo, "partidas_con_broadcast",
                        lambda timeout=20: {134452212})
    hallado = api_vivo.descubrir(cuenta=None, forzar=True)
    assert hallado["match"] == 134452212
    assert hallado["via"] == "hud"


def test_si_no_coinciden_manda_el_console_log(monkeypatch, tmp_path):
    """El HUD se lee de una imagen; el console.log lo escribe el juego. Manda el texto."""
    from coach import telemetria

    _limpiar(monkeypatch)
    monkeypatch.setattr(telemetria, "RUTA", str(tmp_path / "tel.jsonl"))
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: 134358843)   # lectura mala
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: 134452212)
    monkeypatch.setattr(api_vivo.en_vivo, "partidas_con_broadcast",
                        lambda timeout=20: {134452212})
    hallado = api_vivo.descubrir(cuenta=123456789, forzar=True)
    assert hallado["match"] == 134452212
    assert hallado["via"] == "hud"
    rechazos = [e for e in telemetria.leer(5, ruta=str(tmp_path / "tel.jsonl"))
                if e.get("rechazo")]
    assert rechazos and rechazos[-1]["candidato"] == 134358843


def test_la_cuenta_manda_sobre_un_hud_equivocado(monkeypatch):
    _limpiar(monkeypatch)
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: 134358843)
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: None)
    monkeypatch.setattr(api_vivo.en_vivo, "partida_activa",
                        lambda cuenta, timeout=20: 134452212)
    hallado = api_vivo.descubrir(cuenta=123456789, forzar=True)
    assert hallado["match"] == 134452212
    assert hallado["via"] == "cuenta"


def test_la_decision_queda_en_telemetria(monkeypatch, tmp_path):
    from coach import telemetria

    _limpiar(monkeypatch)
    monkeypatch.setattr(telemetria, "RUTA", str(tmp_path / "tel.jsonl"))
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: 134452212)
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: 134452212)
    api_vivo.descubrir(cuenta=123456789, forzar=True)
    eventos = telemetria.leer(5, ruta=str(tmp_path / "tel.jsonl"))
    assert eventos[-1]["via"] == "hud+log"
    assert eventos[-1]["match"] == 134452212


def test_sin_retransmision_no_se_tira_un_id_del_hud_valido(monkeypatch):
    """Caso real del 2026-11-20 03:45-04:32.

    El HUD daba un id bueno, la lista de retransmisiones no lo anunciaba y el coach lo
    tiraba: se quedaba en «esperando al juego» con la partida en curso, 57 minutos. Un id
    que no se retransmite sigue siendo una partida: devolverlo enciende el modo pantalla
    (reloj, oro, inventario) y no gasta la consulta de pago del TV.
    """
    from coach.fuentes import live_api

    _limpiar(monkeypatch)
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: 140621129)
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: None)
    monkeypatch.setattr(api_vivo.en_vivo, "partida_activa",
                        lambda cuenta, timeout=20: None)
    monkeypatch.setattr(api_vivo.en_vivo, "partidas_con_broadcast",
                        lambda timeout=20: {111222333})
    monkeypatch.setattr(live_api, "_sin_tv", {})
    monkeypatch.setattr(live_api, "_anotar", lambda *a, **k: None)
    monkeypatch.setattr(live_api, "_apuntar", lambda *a, **k: None)

    hallado = api_vivo.descubrir(cuenta=123456789, forzar=True)
    assert hallado["match"] == 140621129
    assert hallado["via"] == "hud-sin-tv"
    # Queda marcada y la URL del TV no se pide: ni la de pago ni la del escaparate.
    assert live_api.sin_tv(140621129) is True
    assert live_api.url_broadcast(140621129) is None


def test_si_la_lista_no_responde_se_usa_el_id_sin_marcarlo(monkeypatch):
    """Una caída de la API no es lo mismo que «esta partida no se retransmite»."""
    from coach.fuentes import live_api

    _limpiar(monkeypatch)
    monkeypatch.setattr(api_vivo, "_leer_hud", lambda: 140621129)
    monkeypatch.setattr(api_vivo, "_leer_log", lambda: None)
    monkeypatch.setattr(api_vivo.en_vivo, "partida_activa",
                        lambda cuenta, timeout=20: None)
    monkeypatch.setattr(api_vivo.en_vivo, "partidas_con_broadcast",
                        lambda timeout=20: set())
    monkeypatch.setattr(live_api, "_sin_tv", {})

    hallado = api_vivo.descubrir(cuenta=123456789, forzar=True)
    assert hallado["match"] == 140621129
    assert hallado["via"] == "hud"
    assert live_api.sin_tv(140621129) is False


def test_el_sse_lleva_identidad_y_no_revienta(monkeypatch):
    """`_lineas` usaba `identidad` sin importarlo: NameError latente desde el 9-nov.

    El camino principal (`Escucha`) no pasa por ahí; `abrams-coach api` sí, y por eso
    ningún test lo veía. Aquí se ejecuta la función de verdad con `urlopen` falseado.
    """
    import urllib.request

    from coach.fuentes import live_api

    visto = {}

    class Respuesta:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def __iter__(self):
            return iter([b"data: {}\n"])

    def falso_urlopen(peticion, timeout=None):
        visto["cabeceras"] = dict(peticion.header_items())
        return Respuesta()

    monkeypatch.setattr(urllib.request, "urlopen", falso_urlopen)
    lineas = list(live_api._lineas("http://ejemplo.local/tv", timeout=5))
    assert lineas == ["data: {}\n"]
    assert visto["cabeceras"].get("User-agent") == live_api.identidad.AGENTE
    assert visto["cabeceras"].get("Accept") == "text/event-stream"
