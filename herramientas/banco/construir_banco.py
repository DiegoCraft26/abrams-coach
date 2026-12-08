#!/usr/bin/env python3
"""Construye el banco de estados reales por héroe a partir de la tabla `match_player` del lake.

Uso (en la PC, con duckdb instalado; ver data/banco/LEEME.md):

    python3 construir_banco.py --lake DIR_PARQUET --catalogo data/catalogo.json \
        --salida data/banco --por-heroe 150 --semilla 7

    # o dejando que baje los archivos solo (elige `--horas` bloques de días distintos):
    python3 construir_banco.py --manifest --cache /srv/scratch/banco/lake --horas 6 ...

Cada partida-jugador muestreada produce un registro JSONL por tick de decisión (cada 60 s,
del 4:00 hasta 3:00 antes del final). Nada de lo que se escribe permite reconocer a la
persona: la cuenta es un hash corto con sal.

Límites de los datos (medidos): el lake guarda una foto de `stats` cada 180 s, así que
almas, bajas, muertes y asistencias entre fotos son interpolación (almas) o la última foto
(KDA). Los componentes consumidos por un upgrade traen en `sold_time_s` el instante del
upgrade (comprobado a mano), por eso el inventario en `t` es: comprado ≤ t y no retirado ≤ t.
"""
from __future__ import annotations

import argparse
import bisect
import gzip
import hashlib
import json
import os
import random
import sys
import time
import urllib.request
from collections import defaultdict

URL_MANIFEST = "https://data.deadlock-api.com/v1/manifest.json"
TABLA = "match_player"
PASO_S = 60
T_INICIO = 240
COLA_S = 180
BADGE_MIN, BADGE_MAX, BADGE_PISO = 51, 76, 41
DUR_MIN_S = 1200

COLUMNAS = ('match_id, account_id, hero_id, team, won, average_badge, duration_s, '
            'abandon_match_time_s, net_worth, "items.item_id" it, "items.game_time_s" itg, '
            '"items.sold_time_s" its, "items.flags" itf, "stats.time_stamp_s" ts, '
            '"stats.net_worth" nw, "stats.kills" sk, "stats.deaths" sd, "stats.assists" sa')


# ---------------------------------------------------------------- selección de archivos
def elegir_archivos(manifest, n, semilla):
    """`n` bloques base recientes, repartidos en días distintos (no depender de una hora rara)."""
    import datetime as dt
    fs = [f for f in manifest["tables"][TABLA]["files"]
          if f.get("kind") == "base" and "max_start_time" in f and f["rows"] >= 100_000]
    fs.sort(key=lambda f: -f["max_start_time"])
    por_dia = defaultdict(list)
    for f in fs[:200]:
        dia = dt.datetime.fromtimestamp(f["max_start_time"], dt.timezone.utc).date()
        por_dia[dia].append(f)
    rng = random.Random(semilla)
    dias = sorted(por_dia, reverse=True)[:max(3, (n + 1) // 2)]
    elegidos = []
    while len(elegidos) < n and any(por_dia[d] for d in dias):
        for d in dias:
            if por_dia[d] and len(elegidos) < n:
                elegidos.append(por_dia[d].pop(rng.randrange(len(por_dia[d]))))
    return elegidos


def bajar(manifest, f, cache):
    os.makedirs(cache, exist_ok=True)
    destino = os.path.join(cache, os.path.basename(f["key"]))
    if os.path.exists(destino) and os.path.getsize(destino) == f["bytes"]:
        return destino
    req = urllib.request.Request(manifest["public_url"].rstrip("/") + "/" + f["key"],
                                 headers={"User-Agent": "deadlock-coach-banco"})
    with urllib.request.urlopen(req, timeout=120) as r, open(destino + ".part", "wb") as o:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            o.write(b)
    os.replace(destino + ".part", destino)
    return destino


# ---------------------------------------------------------------- reconstrucción (puro)
def interpolar(ts, nw, t, final=None):
    """Net worth en `t` por interpolación lineal; (0,0) al inicio y `final=(dur, nw)` al cierre."""
    xs, ys = [0], [0]
    for a, b in zip(ts or [], nw or []):
        if a > xs[-1]:
            xs.append(a)
            ys.append(b)
    if final and final[0] > xs[-1]:
        xs.append(final[0])
        ys.append(final[1])
    if t >= xs[-1]:
        return ys[-1]
    i = bisect.bisect_right(xs, t)
    x0, x1, y0, y1 = xs[i - 1], xs[i], ys[i - 1], ys[i]
    return y0 + (y1 - y0) * (t - x0) / (x1 - x0)


def ultimo_snapshot(ts, serie, t):
    """Valor de la última foto con ts <= t (0 antes de la primera)."""
    i = bisect.bisect_right(ts or [], t)
    return int(serie[i - 1]) if i and serie else 0


def eventos_tienda(fila, cat):
    """[(t_compra, item_id, t_retirada|0)] solo de ítems de tienda, ordenados por compra."""
    ev = []
    for iid, tc, ts_ in zip(fila["it"] or [], fila["itg"] or [], fila["its"] or []):
        if str(iid) in cat:
            ev.append((int(tc), int(iid), int(ts_ or 0)))
    ev.sort()
    return ev


def inventario(ev, t):
    return [iid for tc, iid, tr in ev if tc <= t and not (tr > 0 and tr <= t)]


def ticks_de(fila, equipo_propio, rivales, cat, hash_cuenta, extra):
    """Genera los registros de una partida-jugador. `rivales`/`equipo_propio` son filas crudas."""
    dur = int(fila["duration_s"])
    ev = eventos_tienda(fila, cat)
    fin = (dur, int(fila["net_worth"] or 0))
    costo = {int(k): v.get("costo") or 0 for k, v in cat.items()}
    out = []
    for t in range(T_INICIO, dur - COLA_S + 1, PASO_S):
        poseidos = inventario(ev, t)
        almas = int(round(interpolar(fila["ts"], fila["nw"], t, fin)))
        suma = sum(costo.get(i, 0) for i in poseidos)
        sig = [{"item_id": iid, "dt_s": tc - t} for tc, iid, _ in ev if tc > t][:3]
        reg = {
            "hero_id": int(fila["hero_id"]), "match_id": int(fila["match_id"]),
            "cuenta": hash_cuenta, "gano": bool(fila["won"]),
            "badge": float(fila["average_badge"]), "t": t, "almas": almas,
            "items": poseidos, "oro": max(0, almas - suma),
            "bajas": ultimo_snapshot(fila["ts"], fila["sk"], t),
            "muertes": ultimo_snapshot(fila["ts"], fila["sd"], t),
            "asistencias": ultimo_snapshot(fila["ts"], fila["sa"], t),
            "enemigos": [{"hero_id": int(r["hero_id"]),
                          "almas": int(round(interpolar(r["ts"], r["nw"], t,
                                                        (int(r["duration_s"]), int(r["net_worth"] or 0)))))}
                         for r in rivales],
            "aliados": [{"hero_id": int(r["hero_id"]),
                         "almas": int(round(interpolar(r["ts"], r["nw"], t,
                                                       (int(r["duration_s"]), int(r["net_worth"] or 0)))))}
                        for r in equipo_propio],
            "siguiente": sig,
            "compras_hasta_t": [iid for tc, iid, _ in ev if tc <= t],
            "suma_costos": suma,
        }
        reg.update(extra)
        out.append(reg)
    return out


# ---------------------------------------------------------------- lectura del lake
def _filas(rel):
    cols = [d[0] for d in rel.description]
    return [dict(zip(cols, r)) for r in rel.fetchall()]


def candidatos(con, archivo):
    """Partidas-jugador elegibles de un archivo: [(match_id, account_id, hero_id, badge)]."""
    q = f"""
    select match_id, account_id, hero_id, average_badge from (
      select match_id, account_id, hero_id, average_badge, abandon_match_time_s,
             max(abandon_match_time_s) over (partition by match_id) ab_max,
             count(*) over (partition by match_id) n
      from read_parquet('{archivo}')
      where match_mode='Ranked' and game_mode='Normal' and not not_scored
            and duration_s >= {DUR_MIN_S} and average_badge >= {BADGE_PISO})
    where ab_max = 0 and n = 12"""
    return con.sql(q).fetchall()


def partidas(con, archivo, ids):
    q = f"""select {COLUMNAS} from read_parquet('{archivo}')
            where match_id in (select unnest(?::BIGINT[]))"""
    por = defaultdict(list)
    for f in _filas(con.execute(q, [list(ids)])):
        por[f["match_id"]].append(f)
    return por


def muestrear(cands, por_heroe, rng):
    """Por héroe: primero la franja 51-76; si falta, completa con badge ≥ 41 (marcado)."""
    por = defaultdict(lambda: ([], []))
    for mid, acc, h, b in cands:
        por[h][0 if BADGE_MIN <= b <= BADGE_MAX else 1].append((mid, acc, h, b))
    elegidos = {}
    for h, (dentro, fuera) in por.items():
        dentro.sort(); fuera.sort()
        rng.shuffle(dentro); rng.shuffle(fuera)
        sel = [(c, False) for c in dentro[:por_heroe]]
        if len(sel) < por_heroe:
            sel += [(c, True) for c in fuera[:por_heroe - len(sel)]]
        elegidos[h] = sel
    return elegidos


def principal(a):
    import duckdb
    cat = json.load(open(a.catalogo))
    rng = random.Random(a.semilla)
    sal = a.sal or f"banco-{a.semilla}"
    os.makedirs(a.salida, exist_ok=True)
    archivos, usados = [], []
    if a.lake:
        archivos = sorted(os.path.join(a.lake, f) for f in os.listdir(a.lake) if f.endswith(".parquet"))
        archivos = archivos[:a.horas] if a.horas else archivos
    else:
        man = json.load(urllib.request.urlopen(urllib.request.Request(
            URL_MANIFEST, headers={"User-Agent": "deadlock-coach-banco"}), timeout=60))
        for f in elegir_archivos(man, a.horas or 6, a.semilla):
            try:
                archivos.append(bajar(man, f, a.cache))
            except Exception as e:  # un archivo que falla no tumba el banco
                print(f"[aviso] no se pudo bajar {f['key']}: {e}", file=sys.stderr)
    con = duckdb.connect()
    cands, por_archivo = [], {}
    for ar in archivos:
        try:
            c = candidatos(con, ar)
        except Exception as e:
            print(f"[aviso] archivo ilegible {ar}: {e}", file=sys.stderr)
            continue
        usados.append(os.path.basename(ar))
        por_archivo[ar] = {m for m, *_ in c}
        cands += [(m, acc, h, b, ar) for m, acc, h, b in c]
        print(f"{os.path.basename(ar)}: {len(c)} partidas-jugador elegibles", flush=True)
    # un mismo match_id puede aparecer en dos archivos solo si el lake lo duplica: se deduplica
    vistos, unicos = set(), []
    for c in sorted(cands):
        if (c[0], c[1]) not in vistos:
            vistos.add((c[0], c[1]))
            unicos.append(c)
    origen = {(m, acc): ar for m, acc, h, b, ar in unicos}
    elegidos = muestrear([c[:4] for c in unicos], a.por_heroe, rng)
    pedidos = defaultdict(set)
    for h, sel in elegidos.items():
        for (m, acc, hh, b), fuera in sel:
            pedidos[origen[(m, acc)]].add(m)
    escritores, indice = {}, {}
    marcas = {(m, acc): fuera for h, sel in elegidos.items() for (m, acc, hh, b), fuera in sel}
    sel_por_match = defaultdict(list)
    for (m, acc), fuera in marcas.items():
        sel_por_match[m].append(acc)
    horas = defaultdict(set)
    for ar, ids in pedidos.items():
        try:
            filas = partidas(con, ar, sorted(ids))
        except Exception as e:
            print(f"[aviso] fallo leyendo partidas de {ar}: {e}", file=sys.stderr)
            continue
        for mid, rows in filas.items():
            for acc in sel_por_match[mid]:
                yo = next((r for r in rows if r["account_id"] == acc), None)
                if yo is None or (mid, acc) not in origen or origen[(mid, acc)] != ar:
                    continue
                prop = [r for r in rows if r["team"] == yo["team"] and r is not yo]
                riv = [r for r in rows if r["team"] != yo["team"]]
                h = int(yo["hero_id"])
                hc = hashlib.sha1(f"{sal}:{acc}".encode()).hexdigest()[:10]
                regs = ticks_de(yo, prop, riv, cat, hc, {"badge_fuera_franja": marcas[(mid, acc)]})
                if not regs:
                    continue
                w = escritores.get(h)
                if w is None:
                    w = escritores[h] = gzip.open(os.path.join(a.salida, f"{h}.jsonl.gz"), "wt", encoding="utf-8")
                    indice[h] = {"partidas": 0, "ticks": 0, "ganadas": 0, "perdidas": 0, "badges": 0.0,
                                 "fuera_franja": 0, "bolsillo_cero": 0, "suma_mayor_almas": 0,
                                 "oro_max": 0, "horas": set()}
                ix = indice[h]
                ix["partidas"] += 1
                ix["ganadas" if yo["won"] else "perdidas"] += 1
                ix["badges"] += float(yo["average_badge"])
                ix["fuera_franja"] += int(marcas[(mid, acc)])
                ix["horas"].add(os.path.basename(ar))
                for r in regs:
                    ix["ticks"] += 1
                    ix["bolsillo_cero"] += r["oro"] == 0
                    ix["suma_mayor_almas"] += r["suma_costos"] > r["almas"] * 1.05 + 200
                    ix["oro_max"] = max(ix["oro_max"], r["oro"])
                    w.write(json.dumps(r, separators=(",", ":")) + "\n")
    for w in escritores.values():
        w.close()
    heroes = {}
    for h, ix in sorted(indice.items()):
        alertas = []
        if ix["partidas"] < 150:
            alertas.append(f"muestra_corta:{ix['partidas']}")
        if ix["fuera_franja"]:
            alertas.append(f"badge_fuera_de_51_76:{ix['fuera_franja']}_partidas")
        if ix["suma_mayor_almas"]:
            alertas.append(f"costos_mayores_que_almas:{ix['suma_mayor_almas']}_ticks")
        heroes[str(h)] = {"partidas": ix["partidas"], "ticks": ix["ticks"], "ganadas": ix["ganadas"],
                          "perdidas": ix["perdidas"], "badge_medio": round(ix["badges"] / ix["partidas"], 2),
                          "partidas_fuera_franja": ix["fuera_franja"],
                          "frac_bolsillo_cero": round(ix["bolsillo_cero"] / ix["ticks"], 4),
                          "oro_max": ix["oro_max"], "horas_usadas": sorted(ix["horas"]), "alertas": alertas}
    meta = {"generado": time.strftime("%Y-%m-%d"), "semilla": a.semilla, "por_heroe": a.por_heroe,
            "archivos_usados": usados, "paso_s": PASO_S, "heroes": heroes}
    with open(os.path.join(a.salida, "indice.json"), "w") as f:
        json.dump(meta, f, indent=1, ensure_ascii=False)
    print(f"{len(heroes)} héroes · {sum(h['partidas'] for h in heroes.values())} partidas · "
          f"{sum(h['ticks'] for h in heroes.values())} ticks · archivos {len(usados)}")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--lake", help="carpeta con parquet de match_player ya bajados")
    p.add_argument("--manifest", action="store_true", help="bajar archivos según el manifest público")
    p.add_argument("--cache", default="lake_cache")
    p.add_argument("--catalogo", default=os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                      "..", "..", "data", "catalogo.json"))
    p.add_argument("--horas", type=int, default=0, help="nº de archivos del lake a usar")
    p.add_argument("--por-heroe", type=int, default=150)
    p.add_argument("--salida", default="data/banco")
    p.add_argument("--semilla", type=int, default=7)
    p.add_argument("--sal", default=None, help="sal del hash de cuenta (por defecto, según la semilla)")
    a = p.parse_args(argv)
    if not a.lake and not a.manifest:
        p.error("indica --lake o --manifest")
    principal(a)


if __name__ == "__main__":
    main()
