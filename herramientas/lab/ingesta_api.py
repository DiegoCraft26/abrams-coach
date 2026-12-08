#!/usr/bin/env python3
"""Baja partidas reales (con la línea de compras de cada jugador) al laboratorio.

Por qué: `data/replay_cache.json` son 626 partidas de una sola cuenta y de parches
viejos. Con esa muestra todo ensayo sale «sin evidencia» y el laboratorio no sirve.
El endpoint `/v1/matches/metadata` devuelve, por partida y por jugador, cada compra con
`game_time_s` y **`net_worth_at_buy`** — justo el campo que permite comparar ítems entre
jugadores que iban igual de ricos, en vez de comparar promedios que mezclan al que va
ganando con el que va perdiendo.

CAMBIO DEL 2026-11-19 — por qué este archivo ya no filtra en el servidor.
La API pasó de limitar por peticiones a limitar por **bytes leídos de la base**
(10 GB/h y 1 GB/min por IP). Medido ese día con el `X-CH-Read-Bytes` real:

    hero_ids=6 + parche, limit=250 ............ 1,183 MB leídos (una sola llamada
                                                 agotaba el minuto y devolvía 429)
    la misma consulta sin items .............. 1,171 MB (los items NO eran el gasto)
    ventana de match_id, limit=250, con items .... 7.2 MB
    una partida por id ....................... 0.041 MB

El filtro por héroe obliga a barrer `match_player` completo para encontrar sus partidas;
la ventana por `match_id` solo toca la partición que le toca. **164x más barato**, y trae
las mismas 250 partidas. Así que ahora se pagina por rangos de `match_id` y los filtros
de héroe y de parche se aplican en casa, sobre lo que ya se bajó: mismo corpus, una
fracción del gasto.

Lo que guarda: partidas_api, jugadores_api y compras_api (ver `db.py`). El esquema no
cambia. Se puede parar y volver a correr: arranca desde el último match_id guardado.

Uso:
    python3 herramientas/lab/ingesta_api.py --max 2000
    python3 herramientas/lab/ingesta_api.py --max 20000 --heroes 6,7
    python3 herramientas/lab/ingesta_api.py --todos-los-heroes --max 20000
    python3 herramientas/lab/ingesta_api.py --desde 131553926 --max 500
    python3 herramientas/lab/ingesta_api.py --esperar --max 20000   # aguanta el 429
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, RAIZ)

from coach import presupuesto          # noqa: E402
from herramientas.lab import db        # noqa: E402

BASE = "https://api.deadlock-api.com/v1/matches/metadata"
H = {"User-Agent": "abrams-coach/lab", "Accept": "application/json"}
PARCHE_ACTUAL = 1793854800        # 2026-11-05 05:00 UTC, Minor Update 11-04-2026

ITEMS = os.path.join(RAIZ, "data", "items.json")

# Ids por ventana. Medido: ~1.92 ids por partida, así que 500 ids ≈ 260 partidas, que es
# lo que cabe en un `limit=250` sin truncar. Ver `--ventana`.
ANCHO = 500
CABECERA_COSTO = "x-ch-read-bytes"


def costes():
    with open(ITEMS, encoding="utf-8") as f:
        datos = json.load(f)
    valores = datos.values() if isinstance(datos, dict) else datos
    return {int(v["id"]): v.get("cost") or 0 for v in valores if v.get("id")}


def ventana_q(desde, ancho=ANCHO, lote=250, items=True):
    """Query de una ventana de match_id. El parche NO se manda: se filtra en casa."""
    inicio = max(0, int(desde))
    return {"min_match_id": str(inicio),
            "max_match_id": str(inicio + int(ancho)),
            "include_player_items": "true" if items else "false",
            "limit": str(int(lote)),
            "order_by": "match_id",
            "order_direction": "asc",
            "format": "json"}


def _num(valor, defecto=0.0):
    """La API devuelve `start_time` como texto en algunas respuestas: se compara igual."""
    try:
        return float(valor)
    except (TypeError, ValueError):
        return float(defecto)


def _epoch(valor):
    """Fecha de la API a segundos. Viene como texto `2026-11-19 14:12:48` (UTC).

    Medido contra la API real: `start_time` es texto, no un número. Compararlo con el
    parche como si fuera unix descartaba **todas** las partidas en silencio.
    """
    if isinstance(valor, (int, float)):
        return float(valor)
    texto = str(valor or "").strip()
    for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            fecha = datetime.datetime.strptime(texto, formato)
            return fecha.replace(tzinfo=datetime.timezone.utc).timestamp()
        except ValueError:
            continue
    try:
        return float(texto)
    except (TypeError, ValueError):
        return 0.0


def filtrar(partida, heroes=None, parche=None):
    """Filtro local. `heroes` vacío o None = todas las partidas.

    Pedirle este filtro al servidor cuesta 164x más (ver el docstring del módulo), así
    que se aplica aquí, sobre lo que ya se bajó.
    """
    if parche and _epoch(partida.get("start_time")) < parche:
        return False
    if not heroes:
        return True
    for p in (partida.get("players") or []):
        try:
            if int(_num(p.get("hero_id"))) in heroes:
                return True
        except (TypeError, ValueError):
            continue
    return False


def pedir(url, esperar=False, intentos=3, estimado=None, vacio_404=False):
    """Una llamada con presupuesto y `Retry-After`.

    Devuelve `(datos, leidos)`. `datos` es None cuando no se pudo (sin presupuesto, 429
    definitivo o error de red) y el motivo ya se imprimió.
    """
    estimado = estimado if estimado is not None else presupuesto.ESTIMADO
    for intento in range(max(1, intentos)):
        if not presupuesto.reservar(estimado):
            print(f"  sin presupuesto: faltan {presupuesto.faltan_s(estimado):.0f} s "
                  f"para reservar {estimado / 1e6:.0f} MB · {presupuesto.resumen()}",
                  file=sys.stderr)
            return None, 0
        leidos = 0
        try:
            peticion = urllib.request.Request(url, headers=H)
            with urllib.request.urlopen(peticion, timeout=180) as r:
                leidos = int(float(r.headers.get(CABECERA_COSTO) or 0))
                cuerpo = json.load(r)
            presupuesto.asentar(leidos)
            return cuerpo, leidos
        except urllib.error.HTTPError as exc:
            try:
                leidos = int(float((exc.headers or {}).get(CABECERA_COSTO) or 0))
            except (TypeError, ValueError):
                leidos = 0
            presupuesto.asentar(leidos)
            if exc.code == 429 and esperar and intento < intentos - 1:
                pausa = presupuesto.retry_s(exc.headers or {})
                print(f"  429: la API pide {pausa:.0f} s · {presupuesto.resumen()}",
                      file=sys.stderr)
                time.sleep(pausa)
                continue
            if exc.code == 404 and vacio_404:
                # Una ventana sin partidas devuelve 404, no una lista vacía (medido).
                return [], leidos
            print(f"  fallo HTTP {exc.code}: {exc.reason}", file=sys.stderr)
            return None, leidos
        except Exception as exc:                                   # noqa: BLE001
            presupuesto.devolver()
            if intento < intentos - 1:
                time.sleep(2 * (intento + 1))
                continue
            print(f"  fallo: {exc}", file=sys.stderr)
            return None, 0
    return None, 0


def cabeza_actual():
    """match_id más reciente. Cuesta ~6.7 MB; no vale la pena adivinarlo."""
    q = {"limit": "1", "order_by": "match_id", "order_direction": "desc",
         "include_player_items": "false", "format": "json"}
    datos, _ = pedir(f"{BASE}?{urllib.parse.urlencode(q)}", estimado=8 * 1024 * 1024)
    try:
        return int(datos[0]["match_id"]) if datos else 0
    except (TypeError, ValueError, KeyError, IndexError):
        return 0


def db_ultimo(con):
    """match_id más alto ya guardado, o 0. Tolerante a una base recién creada."""
    try:
        return con.execute("SELECT max(match_id) FROM partidas_api").fetchone()[0] or 0
    except Exception:                                              # noqa: BLE001
        return 0


def guardar_partida(con, m, coste, parche):
    """Escribe una partida y su línea de compras. Aislada para poder probarla sin red."""
    mid = int(m.get("match_id") or 0)
    inicio = m.get("start_time") or 0
    dur = m.get("duration_s") or 0
    ganador = m.get("winning_team")
    con.execute("INSERT OR REPLACE INTO partidas_api "
                "(match_id,start_time,duracion_s,ganador,badge,parche) "
                "VALUES (?,?,?,?,?,?)",
                (mid, inicio, dur, ganador, m.get("average_badge"), str(parche)))
    for p in (m.get("players") or []):
        slot = p.get("player_slot")
        hero = p.get("hero_id")
        gano = 1 if (ganador is not None and p.get("team") == ganador) else 0
        con.execute("INSERT OR REPLACE INTO jugadores_api "
                    "(match_id,player_slot,hero_id,ganador,build_id) "
                    "VALUES (?,?,?,?,?)",
                    (mid, slot, hero, gano, p.get("hero_build_id")))
        filas = []
        for it in (p.get("items") or []):
            iid = it.get("item_id")
            if not iid:
                continue
            # El array mezcla compras de tienda con mejoras de habilidad.
            # Las compras reales traen `upgrade_id = 1`; las habilidades, su
            # propio id. El filtro fiable es que el id sea un ítem de tienda.
            if int(iid) not in coste:
                continue
            filas.append((it.get("game_time_s") or 0, str(iid),
                          coste.get(int(iid), 0),
                          it.get("net_worth_at_buy") or 0,
                          it.get("sold_time_s") or 0))
        filas.sort(key=lambda f: f[0])
        con.executemany(
            "INSERT OR REPLACE INTO compras_api (match_id,player_slot,orden,"
            "t,item_id,coste,net_worth,vendido_t) VALUES (?,?,?,?,?,?,?,?)",
            [(mid, slot, i + 1, f[0], f[1], f[2], f[3], f[4])
             for i, f in enumerate(filas)])
    return mid


def main():
    ap = argparse.ArgumentParser(description="Ingesta masiva desde deadlock-api")
    ap.add_argument("--parche", type=int, default=PARCHE_ACTUAL)
    ap.add_argument("--heroes", default="6",
                    help="ids separados por coma; se filtra en casa ('' = todos)")
    ap.add_argument("--todos-los-heroes", action="store_true",
                    help="no filtra por héroe (mismo gasto, corpus más ancho)")
    ap.add_argument("--max", type=int, default=1000)
    ap.add_argument("--lote", type=int, default=250, help="partidas por petición")
    ap.add_argument("--ventana", type=int, default=ANCHO,
                    help="ancho en match_id de cada petición (default %d)" % ANCHO)
    ap.add_argument("--desde", type=int, default=0,
                    help="match_id inicial; por defecto, donde se quedó la base")
    ap.add_argument("--db", default=db.RUTA)
    ap.add_argument("--esperar", action="store_true",
                    help="aguanta el Retry-After en vez de parar la corrida")
    args = ap.parse_args()

    heroes = set()
    if not args.todos_los_heroes:
        for trozo in str(args.heroes).split(","):
            trozo = trozo.strip()
            if trozo:
                try:
                    heroes.add(int(trozo))
                except ValueError:
                    print(f"  héroe ignorado: {trozo!r}", file=sys.stderr)

    con = db.conectar(args.db)
    db.crear_esquema(con)
    coste = costes()
    desde = args.desde or db_ultimo(con)
    cabeza = cabeza_actual()
    if not cabeza:
        print("no se pudo leer la cabeza de match_id; se aborta sin gastar más",
              file=sys.stderr)
        return 2
    if not desde:
        # Base vacía: sin cursor se arranca en la cabeza. Recorrer desde 0 serían ~140
        # millones de ids = decenas de GB para llegar a lo mismo.
        desde = max(0, cabeza - args.ventana)
    print(f"arranca en match_id > {desde} · cabeza {cabeza} · ventana {args.ventana} "
          f"· lote {args.lote} · héroes {sorted(heroes) or 'todos'} · parche {args.parche}")

    traidos = partidas = 0
    leidos_total = 0
    ventanas = 0
    vacias = 0
    while traidos < args.max and desde <= cabeza:
        url = f"{BASE}?{urllib.parse.urlencode(ventana_q(desde, args.ventana, args.lote))}"
        datos, leidos = pedir(url, esperar=args.esperar, vacio_404=True)
        if datos is None:
            break                                    # el motivo ya se imprimió
        leidos_total += leidos
        ventanas += 1
        if not isinstance(datos, list):
            print(f"respuesta inesperada: {list(datos)[:5]}")
            break

        ids = []
        for m in datos:
            mid = int(m.get("match_id") or 0)
            if not mid:
                continue
            ids.append(mid)
            if not filtrar(m, heroes, args.parche):
                continue
            if con.execute("SELECT 1 FROM partidas_api WHERE match_id = ?",
                           (mid,)).fetchone():
                continue
            guardar_partida(con, m, coste, args.parche)
            partidas += 1
            traidos += 1
        con.commit()

        # Avance del cursor. Si la ventana vino truncada (llegó justo el lote), lo
        # siguiente empieza después de la última partida vista: así no se pierde
        # ninguna aunque la densidad de ids cambie.
        if ids:
            vacias = 0
            desde = (max(ids) + 1) if len(datos) >= args.lote else (desde + args.ventana + 1)
        else:
            vacias += 1
            desde += args.ventana + 1
        print(f"  {partidas} guardadas · {traidos} de {args.max} · ventana {ventanas} "
              f"· leídos {leidos_total / 1e6:.0f} MB en total "
              f"(última {leidos / 1e6:.1f} MB)")
        if vacias >= 3:
            print("  tres ventanas vacías seguidas: se llegó a la cabeza")
            break

    con.commit()
    r = db.resumen(con)
    n_api = con.execute("SELECT count(*) FROM partidas_api").fetchone()[0]
    c_api = con.execute("SELECT count(*) FROM compras_api").fetchone()[0]
    print(f"listo: {n_api} partidas api, {c_api} compras api · total histórico "
          f"{r['partidas']} partidas")
    print(f"gasto: {leidos_total / 1e6:.0f} MB leídos en {ventanas} ventanas "
          f"({leidos_total / max(1, partidas) / 1e3:.0f} KB por partida guardada) "
          f"· {presupuesto.resumen()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
