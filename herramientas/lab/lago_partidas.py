#!/usr/bin/env python3
"""Partidas del data lake en el formato de `data/replay_cache.json`.

Sirve para rejugar el motor con partidas **recientes** (no solo las 626 de la caché de
noviembre) y para armar bancos grandes sin gastar cupo de la API: lee el DuckLake público
por HTTP, igual que `desde_lago.py`. Una ventana de `match_id` es barata (solo toca su
partición); un filtro por héroe o por fecha sin ventana no lo es.

    python3 herramientas/lab/lago_partidas.py --match 148984612 148974657 -o /tmp/p.json
    python3 herramientas/lab/lago_partidas.py --desde 148000000 --hasta 148020000 \
        --badge 51 76 --modo Ranked -o /tmp/banco.json

Necesita `duckdb` (no está en el sistema: `uv pip install --target /tmp/duckdblib duckdb`
y `PYTHONPATH=/tmp/duckdblib`).
"""
import argparse
import json
import sys

CATALOGO = "https://data.deadlock-api.com/v1/catalog.ducklake"
ABRAMS = 6

_COLS = """match_id, account_id, player_slot, team, hero_id, won, duration_s,
           average_badge, match_mode, kills, deaths, assists,
           "items.game_time_s" AS it_t, "items.item_id" AS it_id,
           "items.sold_time_s" AS it_v,
           "stats.time_stamp_s" AS st_t, "stats.net_worth" AS st_nw"""


def conectar():
    import duckdb
    con = duckdb.connect()
    con.execute("INSTALL ducklake; LOAD ducklake;")
    con.execute(f"ATTACH 'ducklake:{CATALOGO}' AS lago (READ_ONLY);")
    return con


def _stats(ts, nw):
    return [{"t": int(t), "neto": int(n)} for t, n in zip(ts or [], nw or [])]


def _items(ts, ids, vendidos):
    filas = [{"t": int(t), "id": str(i), "vendido": int(v or 0)}
             for t, i, v in zip(ts or [], ids or [], vendidos or [])]
    filas.sort(key=lambda f: f["t"])
    return filas


def construir(filas, cuenta=None, heroe=ABRAMS):
    """Arma una partida desde las 12 filas de `match_player`. None si no hay jugador foco."""
    foco = [f for f in filas
            if (cuenta is not None and f["account_id"] == cuenta)
            or (cuenta is None and f["hero_id"] == heroe)]
    if len(foco) != 1 or len(filas) < 10:
        return None
    y = foco[0]
    return {
        "match_id": int(y["match_id"]),
        "duracion_s": int(y["duration_s"] or 0),
        "gane": bool(y["won"]),
        "badge": y["average_badge"],
        "modo": y["match_mode"],
        "cuenta": int(y["account_id"]),
        "kda_final": [int(y["kills"]), int(y["deaths"]), int(y["assists"])],
        "yo": {"slot": int(y["player_slot"]), "team": 0 if y["team"] == "Team0" else 1,
               "items": _items(y["it_t"], y["it_id"], y["it_v"]),
               "stats": _stats(y["st_t"], y["st_nw"])},
        "jugadores": [{"slot": int(f["player_slot"]),
                       "team": 0 if f["team"] == "Team0" else 1,
                       "hero": int(f["hero_id"]),
                       "stats": _stats(f["st_t"], f["st_nw"])} for f in filas],
    }


def _agrupar(cur):
    nombres = [d[0] for d in cur.description]
    por = {}
    for r in cur.fetchall():
        d = dict(zip(nombres, r))
        por.setdefault(d["match_id"], []).append(d)
    return por


def por_ids(con, ids, cuenta=None, heroe=ABRAMS):
    lista = ", ".join(str(int(i)) for i in ids)
    cur = con.execute(f"SELECT {_COLS} FROM lago.main.match_player "
                      f"WHERE match_id IN ({lista})")
    return [p for p in (construir(v, cuenta, heroe) for v in _agrupar(cur).values()) if p]


def por_ventana(con, desde, hasta, badge=None, modo="Ranked", heroe=ABRAMS, limite=None):
    """Partidas del héroe en una ventana de match_id, con filtro de rango y modo."""
    cond = [f"match_id BETWEEN {int(desde)} AND {int(hasta)}", "game_mode = 'Normal'"]
    if modo:
        cond.append(f"match_mode = '{modo}'")
    if badge:
        cond.append(f"average_badge BETWEEN {int(badge[0])} AND {int(badge[1])}")
    where = " AND ".join(cond)
    ids = [r[0] for r in con.execute(
        f"SELECT DISTINCT match_id FROM lago.main.match_player "
        f"WHERE {where} AND hero_id = {int(heroe)}").fetchall()]
    if limite:
        ids = ids[:limite]
    if not ids:
        return []
    cur = con.execute(f"SELECT {_COLS} FROM lago.main.match_player "
                      f"WHERE match_id BETWEEN {int(desde)} AND {int(hasta)} "
                      f"AND match_id IN ({', '.join(str(i) for i in ids)})")
    return [p for p in (construir(v, None, heroe) for v in _agrupar(cur).values()) if p]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--match", type=int, nargs="*")
    ap.add_argument("--cuenta", type=int, help="foco en esta cuenta (si no, el Abrams)")
    ap.add_argument("--desde", type=int)
    ap.add_argument("--hasta", type=int)
    ap.add_argument("--badge", type=int, nargs=2)
    ap.add_argument("--modo", default="Ranked")
    ap.add_argument("--limite", type=int)
    ap.add_argument("-o", "--salida", required=True)
    a = ap.parse_args()
    con = conectar()
    if a.match:
        partidas = por_ids(con, a.match, a.cuenta)
    elif a.desde and a.hasta:
        partidas = por_ventana(con, a.desde, a.hasta, a.badge, a.modo, limite=a.limite)
    else:
        ap.error("pasa --match o --desde/--hasta")
    with open(a.salida, "w", encoding="utf-8") as f:
        json.dump(partidas, f)
    print(f"{len(partidas)} partidas -> {a.salida}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
