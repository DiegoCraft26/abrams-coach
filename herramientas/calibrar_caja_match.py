#!/usr/bin/env python3
"""Calibra CAJA_MATCH contra un cuadro real del juego.

Por qué existe: el 34.5 % de las lecturas del match_id salen mal y el patrón es
sistemático — 429 de 620 discrepancias tienen 8 dígitos donde hay 9. La caja actual
(`CAJA_MATCH = (4335, 1390, 4475, 1412)`, 140 px de ancho) probablemente no cabe un
id de 9 dígitos. Pero **no se puede adivinar el ancho**: la caja vieja metía el
minimapa y el texto "SERVER CPU" y el OCR no sacaba nada. Se mide.

Uso:
    python3 herramientas/calibrar_caja_match.py CAPTURA.png
    python3 herramientas/calibrar_caja_match.py CAPTURA.png --esperado 123456789

Sin `--esperado` sólo reporta lo que lee cada variante; con él, marca cuál acierta.
La captura debe ser del escritorio completo (el coach usa coordenadas de 4480x1440).

No toca el coach ni escribe nada: sólo lee la imagen.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PIL import Image  # noqa: E402

CAJA_BASE = (4335, 1390, 4475, 1412)


def variantes(base=CAJA_BASE):
    """Cajas candidatas: crecer a la derecha (el id sigue), a la izquierda y en alto."""
    x0, y0, x1, y1 = base
    for ancho in (140, 150, 160, 170, 180, 190, 200):
        yield f"ancho {ancho:>3} px -> derecha", (x0, y0, x0 + ancho, y1)
    for extra in (6, 10, 14):
        yield f"izquierda -{extra} px", (x0 - extra, y0, x1, y1)
    for dy in (2, 4):
        yield f"alto +{dy}px arriba/abajo", (x0, y0 - dy, x1, y1 + dy)
    for escala in (7, 9, 10):
        yield f"escala {escala}", base


def main() -> int:
    ap = argparse.ArgumentParser(description="Calibra la caja del match_id del HUD.")
    ap.add_argument("imagen", help="PNG del escritorio completo")
    ap.add_argument("--esperado", default=None,
                    help="match_id real, si lo sabes (del console.log). Sin esto sólo reporta.")
    ap.add_argument("--caja", default=None,
                    help="caja base 'x0,y0,x1,y1'. Por defecto la del coach.")
    args = ap.parse_args()

    if not os.path.isfile(args.imagen):
        print(f"no existe: {args.imagen}", file=sys.stderr)
        return 2

    from coach import hud

    base = CAJA_BASE
    if args.caja:
        base = tuple(int(v) for v in args.caja.split(","))
        if len(base) != 4:
            print("--caja necesita 4 enteros: x0,y0,x1,y1", file=sys.stderr)
            return 2

    im = Image.open(args.imagen)
    print(f"imagen: {args.imagen}  tamaño={im.size}  caja base={base}")
    if im.size[0] < base[2] or im.size[1] < base[3]:
        print("AVISO: la imagen es más chica que la caja; no es un escritorio completo.",
              file=sys.stderr)

    escala_por_defecto = 8
    aciertos, filas = 0, []
    for etiqueta, caja in variantes(base):
        escala = int(etiqueta.split()[-1]) if etiqueta.startswith("escala") else escala_por_defecto
        try:
            texto = hud._Cajas(args.imagen).texto(caja, escala, "0123456789", "7") or ""
        except Exception as exc:  # noqa: BLE001
            filas.append((etiqueta, f"ERROR: {type(exc).__name__}: {exc}", False))
            continue
        texto = texto.strip()
        ok = bool(args.esperado) and texto == str(args.esperado).strip()
        aciertos += ok
        filas.append((etiqueta, f"{texto!r} ({len(texto)} dígitos)", ok))

    ancho_max = max((len(e), len(v)) for e, v, _ in filas) if filas else (10, 10)
    for etiqueta, valor, ok in filas:
        marca = "  <== ACIERTA" if ok else ""
        print(f"  {etiqueta:<{ancho_max[0]}}  {valor:<{ancho_max[1]}}{marca}")

    print()
    if args.esperado:
        print(f"variantes que aciertan el id {args.esperado}: {aciertos}")
        if not aciertos:
            print("Ninguna acierta. Ni con estas cajas se lee bien: el problema no es el\n"
                  "ancho, puede ser el umbral de binarización o el PSM de tesseract.")
    else:
        print("Sin --esperado no se puede decidir cuál es correcta. Pásalo para cerrar la\n"
              "calibración; el valor real está en el console.log del juego.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
