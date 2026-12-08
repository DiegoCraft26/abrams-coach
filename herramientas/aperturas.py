#!/usr/bin/env python3
"""Aperturas: qué compra la franja primero, cómo le va, y qué haces tú.

Compara dos fuentes, sin mezclarlas:
  · franja: `data/poblacion/franja-abrams-2026-12-05.json` (data lake, ranked 51-76,
    ítem comprado en los primeros 100 s). Observacional: no es un experimento.
  · tu historial: `data/replay_cache.json` (tus partidas de Abrams).

Imprime la tabla, tu hábito y el caso del Golden Goose Egg (almas contra peleas).
No cambia ninguna recomendación del coach: es información para que decidas tú.

Uso:
    python3 herramientas/aperturas.py
    python3 herramientas/aperturas.py --json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
FRANJA = RAIZ / "data" / "poblacion" / "franja-abrams-2026-12-05.json"
CACHE = RAIZ / "data" / "replay_cache.json"
CATALOGO = RAIZ / "data" / "catalogo.json"
VENTANA_S = 100          # «primer ítem» = comprado con las almas de salida
HUEVO = "2462046703"


def _json(ruta: Path):
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def primer_item(partida: dict, catalogo: dict) -> str | None:
    """Primer ítem de tienda (800 almas, tier 1) comprado en los primeros 100 s."""
    compras = sorted(partida.get("yo", {}).get("items", []), key=lambda i: i.get("t", 0))
    for c in compras:
        info = catalogo.get(str(c.get("id")))
        if c.get("t", 0) <= VENTANA_S and info and info.get("costo") == 800 and info.get("tier") == 1:
            return str(c["id"])
    return None


def tu_historial(cache: list, catalogo: dict) -> dict:
    por_item: dict[str, list[int]] = {}
    for p in cache or []:
        k = primer_item(p, catalogo) or "ninguno"
        por_item.setdefault(k, []).append(int(bool(p.get("gane"))))
    return {k: {"n": len(v), "wr": sum(v) / len(v)} for k, v in por_item.items()}


def error_pp(wr: float, n: int) -> float:
    """Error estándar del winrate, en puntos porcentuales."""
    return 100 * math.sqrt(wr * (1 - wr) / n) if n else float("nan")


def armar() -> dict:
    franja = _json(FRANJA)
    if not franja:
        raise SystemExit(f"falta {FRANJA}")
    catalogo = _json(CATALOGO) or {}
    mio = tu_historial(_json(CACHE) or [], catalogo)
    base_n = sum(x["n"] for x in franja["primer_item_antes_de_100s"])
    base_w = sum(x["n"] * x["wr"] for x in franja["primer_item_antes_de_100s"])
    base = base_w / base_n
    filas = []
    for x in franja["primer_item_antes_de_100s"]:
        yo = mio.get(str(x["item_id"]))
        filas.append({**x, "dif_pp": round(100 * (x["wr"] - base), 1),
                      "error_pp": round(error_pp(x["wr"], x["n"]), 1),
                      "mio_n": yo["n"] if yo else 0,
                      "mio_wr": round(yo["wr"], 3) if yo else None})
    return {"franja": filas, "base_wr": round(base, 3), "base_n": base_n,
            "huevo": franja["huevo"], "nota": franja["nota_aperturas"],
            "tu_historial": mio}


def imprimir(d: dict) -> None:
    print(f"Primer ítem de tienda (≤{VENTANA_S} s) · Abrams ranked 51-76 · base {d['base_wr']*100:.1f} % "
          f"(n={d['base_n']:,})".replace(",", " "))
    print(f"{'ítem':<18}{'n':>6}{'WR':>8}{'vs base':>10}{'±1σ':>6}{'k+a@15':>8}{'almas@15':>10}"
          f"{'  tú: n':>9}{'WR':>7}")
    for f in sorted(d["franja"], key=lambda r: -r["n"]):
        yo = f"{f['mio_n']:>9}{f['mio_wr']*100:>6.0f}%" if f["mio_n"] else f"{'—':>9}{'':>7}"
        print(f"{f['nombre']:<18}{f['n']:>6}{f['wr']*100:>7.1f}%{f['dif_pp']:>+9.1f}{f['error_pp']:>6.1f}"
              f"{f['ka15']:>8.1f}{f['nw15']:>10,}{yo}".replace(",", " "))
    h = d["huevo"]
    p = h["poblacion_franja"]
    t = h["historial_de_diego"]
    print("\nGolden Goose Egg (huevo)")
    print(f"  franja:  WR {p['wr_huevo_temprano']*100:.1f} % con huevo temprano (n={p['n_huevo_temprano']}) "
          f"vs {p['wr_sin_huevo']*100:.1f} % sin él; k+a al min 15: 3.8-4.1 vs 5.7; "
          f"almas al min 15: +470 a +620")
    print(f"  tú:      WR {t['wr']['huevo']*100:.1f} % con huevo (n={t['n_huevo_temprano']}) vs "
          f"{t['wr']['sin']*100:.1f} % sin él (n={t['n_sin_huevo']}); almas min 30: "
          f"{t['nw30']['huevo']:,} vs {t['nw30']['sin']:,}".replace(",", " "))
    print("  lectura: el huevo SÍ da almas (≈+500 al min 15 en la franja, ≈+600 al min 30 en tu "
          "historial) pero en la franja no se traduce en victorias; con -12 % de daño se pelea menos. "
          "En tu historial es neutro (49.0 vs 49.5 %, ±3 pp).")
    print("\n" + d["nota"])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    d = armar()
    if args.json:
        print(json.dumps(d, indent=1, ensure_ascii=False))
    else:
        imprimir(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
