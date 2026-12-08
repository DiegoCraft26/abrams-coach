#!/usr/bin/env python3
"""Una línea por corrida del banco multi-héroe: violaciones, atascos, parpadeo y acuerdo.

Uso:
    python3 herramientas/banco/resumen.py corrida.json            # total
    python3 herramientas/banco/resumen.py corrida.json 6          # un héroe (id)
Compara dos políticas con los mismos datos:
    python3 herramientas/banco_multi.py --banco BANCO --max-por-heroe 200 --cfg '{"politica":"camino"}' --json a.json
    python3 herramientas/banco_multi.py --banco BANCO --max-por-heroe 200 --json b.json
"""
import json
import sys


def _tomar(ruta, hid=None):
    d = json.load(open(ruta, encoding="utf-8"))
    if hid is None:
        return d["total"]
    hs = d["heroes"]
    if isinstance(hs, dict):
        return hs.get(str(hid))
    return next((h for h in hs if h.get("hero_id") == hid), None)


def linea(t):
    inv = t["invariantes"]
    a = t["acuerdo"]
    return (f"n={t['estados']:5d} exc={t['excepciones']['n']} "
            f"viol={sum(v['n'] for v in inv.values()):4d} "
            f"atasco={t['atasco_barato']['pct']:5.1f}% "
            f"atascoOro={t.get('atasco_oro', {}).get('pct', '-')}% "
            f"rareza={t['rareza']['pct']:4.1f}% flip={t['estabilidad_cambios']['pct']:5.1f}% "
            f"acuerdo gano={a['gano']['p']:.2f}% perdio={a['perdio']['p']:.2f}% "
            f"ms={t['ms_medio']}")


if __name__ == "__main__":
    ruta = sys.argv[1]
    hid = int(sys.argv[2]) if len(sys.argv) > 2 else None
    print(ruta, linea(_tomar(ruta, hid)))
