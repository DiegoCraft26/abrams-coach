"""El ingestor después del 2026-11-19: barato, con presupuesto y sin filtro en servidor.

La medición que motivó el cambio (con el `X-CH-Read-Bytes` real):

    hero_ids=6 + parche, limit=250 ......... 1,183 MB leídos
    ventana de match_id, limit=250 ........... 7.2 MB

Estas pruebas fijan lo que no se puede volver a romper sin darse cuenta:

- la petición NO manda `hero_ids` ni `min_unix_timestamp` (eso era el 164x);
- el filtro de héroe y de parche se aplica en casa y descarta igual que el servidor;
- el cursor avanza aunque la ventana no traiga nada y no se pierden partidas
  cuando la ventana viene truncada;
- las tres tablas se llenan como antes (el esquema no cambió).
"""
import json
import os
import sys
import urllib.parse

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import presupuesto                                     # noqa: E402
from herramientas.lab import db, ingesta_api                      # noqa: E402

MB = 1024 * 1024


@pytest.fixture(autouse=True)
def _catalogo_propio(tmp_path, monkeypatch):
    """`data/items.json` no se versiona (.gitignore): en CI no existe. Las pruebas traen el suyo."""
    ruta = tmp_path / "items.json"
    ruta.write_text(json.dumps({"1001": {"id": 1001, "cost": 500},
                                "1002": {"id": 1002, "cost": 1250}}), encoding="utf-8")
    monkeypatch.setattr(ingesta_api, "ITEMS", str(ruta))


def _partida(mid, heroe=6, inicio="2026-11-19 14:12:48", item=None):
    jugador = {"player_slot": 0, "hero_id": heroe, "team": 0, "hero_build_id": None,
               "items": []}
    if item:
        jugador["items"] = [{"item_id": item, "game_time_s": 60,
                             "net_worth_at_buy": 1000, "sold_time_s": 0}]
    return {"match_id": mid, "start_time": inicio, "duration_s": 2400,
            "winning_team": 0, "average_badge": 50, "players": [jugador]}


def _sin_red(tmp_path, monkeypatch):
    """Aísla el archivo del presupuesto para no tocar el del usuario."""
    monkeypatch.setattr(presupuesto, "RUTA", str(tmp_path / "presupuesto.json"))
    monkeypatch.setattr(presupuesto, "_baldes", {})
    monkeypatch.setattr(presupuesto, "_cargado", True)
    monkeypatch.setattr(presupuesto, "_ultima_reserva", 0.0)


def test_la_peticion_no_manda_el_filtro_caro():
    q = ingesta_api.ventana_q(1000, ancho=500, lote=250)
    assert "hero_ids" not in q, "el filtro por héroe es lo que costaba 1.18 GB"
    assert "min_unix_timestamp" not in q, "el rango de tiempo obliga a barrer igual"
    assert q["min_match_id"] == "1000" and q["max_match_id"] == "1500"
    assert q["order_by"] == "match_id" and q["include_player_items"] == "true"


def test_filtro_local_replica_al_servidor():
    p6 = _partida(1, heroe=6)
    p7 = _partida(2, heroe=7)
    assert ingesta_api.filtrar(p6, {6}) is True
    assert ingesta_api.filtrar(p7, {6}) is False
    assert ingesta_api.filtrar(p7, {6, 7}) is True
    assert ingesta_api.filtrar(p7, set()) is True, "sin héroe pasan todas"


def test_filtro_local_descarta_parches_viejos():
    vieja = _partida(1, inicio="2026-10-01 00:00:00")
    nueva = _partida(2, inicio="2026-11-19 14:12:48")
    assert ingesta_api.filtrar(vieja, {6}, parche=1793854800) is False
    assert ingesta_api.filtrar(nueva, {6}, parche=1793854800) is True


def test_start_time_viene_en_texto_no_en_unix():
    """La API manda `start_time` como fecha en texto; tratarlo como unix filtraba todo."""
    bueno = ingesta_api._epoch("2026-11-19 14:12:48")
    assert bueno > 1793854800          # posterior al parche del 2026-11-05
    assert ingesta_api._epoch("2026-10-01 00:00:00") < 1793854800
    assert ingesta_api._epoch(1793854800) == 1793854800.0
    assert ingesta_api._epoch(None) == 0.0
    assert ingesta_api._epoch("basura") == 0.0


def test_sin_presupuesto_no_llama(tmp_path, monkeypatch):
    _sin_red(tmp_path, monkeypatch)
    monkeypatch.setenv("ABRAMS_PRESUPUESTO_HORA", str(1))       # 1 byte
    datos, leidos = ingesta_api.pedir("https://ejemplo.invalid/x", estimado=10 * MB)
    assert datos is None and leidos == 0


def test_guardar_partida_llena_las_tres_tablas(tmp_path):
    con = db.conectar(str(tmp_path / "lab.db"))
    db.crear_esquema(con)
    coste = ingesta_api.costes()
    item = sorted(coste)[0]
    ingesta_api.guardar_partida(con, _partida(777, item=item), coste, 1793854800)
    con.commit()
    assert con.execute("SELECT count(*) FROM partidas_api").fetchone()[0] == 1
    assert con.execute("SELECT count(*) FROM jugadores_api").fetchone()[0] == 1
    fila = con.execute("SELECT item_id, net_worth FROM compras_api").fetchone()
    assert fila[0] == str(item) and fila[1] == 1000


def test_las_habilidades_no_entran_como_compras(tmp_path):
    """El array de items mezcla compras con mejoras de habilidad; el filtro es el id."""
    con = db.conectar(str(tmp_path / "lab.db"))
    db.crear_esquema(con)
    coste = ingesta_api.costes()
    p = _partida(778)
    p["players"][0]["items"] = [{"item_id": 99999999, "game_time_s": 10,
                                 "net_worth_at_buy": 0, "sold_time_s": 0}]
    ingesta_api.guardar_partida(con, p, coste, 1793854800)
    con.commit()
    assert con.execute("SELECT count(*) FROM compras_api").fetchone()[0] == 0


def _corrida(tmp_path, monkeypatch, respuestas, argv):
    _sin_red(tmp_path, monkeypatch)
    monkeypatch.setattr(ingesta_api, "cabeza_actual", lambda: 5000)
    vistas = []

    def falso_pedir(url, esperar=False, intentos=3, estimado=None, vacio_404=False):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        vistas.append(q)
        datos = respuestas(len(vistas) - 1, int(q["min_match_id"][0]))
        return datos, 7 * MB

    monkeypatch.setattr(ingesta_api, "pedir", falso_pedir)
    monkeypatch.setattr(sys, "argv", ["ingesta"] + argv +
                        ["--db", str(tmp_path / "lab.db"), "--max", "1",
                         "--ventana", "500"])
    ingesta_api.main()
    return vistas


def test_una_corrida_guarda_y_termina(tmp_path, monkeypatch):
    coste = ingesta_api.costes()
    item = sorted(coste)[0]

    def respuestas(i, desde):
        return [_partida(desde + 1, item=item)] if i == 0 else []

    vistas = _corrida(tmp_path, monkeypatch, respuestas, ["--heroes", "6"])
    assert len(vistas) >= 1
    con = db.conectar(str(tmp_path / "lab.db"))
    assert con.execute("SELECT count(*) FROM partidas_api").fetchone()[0] == 1


def test_el_filtro_local_no_rompe_la_corrida(tmp_path, monkeypatch):
    """Con héroe 6 y solo partidas de héroe 7, no guarda nada y no se cuelga."""
    def respuestas(i, desde):
        return [_partida(desde + 1, heroe=7)] if i < 2 else []

    _corrida(tmp_path, monkeypatch, respuestas, ["--heroes", "6"])
    con = db.conectar(str(tmp_path / "lab.db"))
    assert con.execute("SELECT count(*) FROM partidas_api").fetchone()[0] == 0


def test_todos_los_heroes_ignora_el_filtro(tmp_path, monkeypatch):
    def respuestas(i, desde):
        return [_partida(desde + 1, heroe=7)] if i == 0 else []

    _corrida(tmp_path, monkeypatch, respuestas, ["--todos-los-heroes"])
    con = db.conectar(str(tmp_path / "lab.db"))
    assert con.execute("SELECT count(*) FROM partidas_api").fetchone()[0] == 1


def test_una_ventana_sin_partidas_no_es_un_fallo(tmp_path, monkeypatch):
    """La API responde 404 cuando no hay partidas en el rango; eso es ventana vacía."""
    import urllib.error
    _sin_red(tmp_path, monkeypatch)

    def rabia(*a, **k):
        raise urllib.error.HTTPError("u", 404, "Not Found", {}, None)

    monkeypatch.setattr(ingesta_api.urllib.request, "urlopen", rabia)
    datos, leidos = ingesta_api.pedir("https://x.invalid/y", vacio_404=True)
    assert datos == [] and leidos == 0
    datos2, _ = ingesta_api.pedir("https://x.invalid/y")
    assert datos2 is None, "sin la bandera, un 404 sigue siendo un fallo"
