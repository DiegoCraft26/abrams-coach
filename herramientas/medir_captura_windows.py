#!/usr/bin/env python3
"""Mide la captura de Windows: cuadros, latencia p50/p95, repetidos y CPU (fase 5-a).

    deadlock-coach medir-captura --minutos 10              # backend por defecto (dxcam si hay)
    deadlock-coach medir-captura --minutos 10 --backend mss
    python herramientas/medir_captura_windows.py --simulado --segundos 3   # sin Windows

Escribe un JSONL por cuadro y un resumen JSON en `salida/medicion-captura/`. No decide si
«funciona»: imprime los números para compararlos con el umbral de docs/WINDOWS.md §5-a
(>= 1 150 cuadros en 10 min a 2 Hz; p50 <= 50 ms y p95 <= 120 ms; <= 3 % de un núcleo).

Solo lee píxeles del escritorio (igual que el coach); no toca el juego. Ver POLITICA.md.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if RAIZ not in sys.path:
    sys.path.insert(0, RAIZ)

from coach import rutas  # noqa: E402


def percentil(valores, p):
    if not valores:
        return None
    orden = sorted(valores)
    k = min(len(orden) - 1, max(0, int(round(p / 100.0 * (len(orden) - 1)))))
    return orden[k]


def huella_de(imagen) -> str:
    """Huella barata del contenido: una miniatura en gris, no el cuadro entero."""
    mini = imagen.convert("L").resize((48, 27))
    return hashlib.sha1(mini.tobytes()).hexdigest()[:12]


def resumir(muestras, esperados, wall_s, cpu_s, extra=None) -> dict:
    ok = [m for m in muestras if m.get("ok")]
    ms = [m["ms"] for m in ok]
    repetidos = sum(1 for a, b in zip(ok, ok[1:]) if a.get("huella") == b.get("huella"))
    resumen = {
        "cuadros": len(ok), "esperados": int(esperados), "fallos": len(muestras) - len(ok),
        "p50_ms": percentil(ms, 50), "p95_ms": percentil(ms, 95), "max_ms": max(ms) if ms else None,
        "repetidos": repetidos,
        "repetidos_pct": round(100.0 * repetidos / max(1, len(ok) - 1), 1),
        "cpu_pct_de_un_nucleo": round(100.0 * cpu_s / wall_s, 2) if wall_s > 0 else None,
        "duracion_s": round(wall_s, 1),
        "umbral": {"cuadros_min": int(esperados * 0.96), "p50_ms": 50, "p95_ms": 120,
                   "cpu_pct": 3.0},
    }
    u = resumen["umbral"]
    resumen["cumple"] = bool(
        ok and resumen["cuadros"] >= u["cuadros_min"] and resumen["p50_ms"] <= u["p50_ms"]
        and resumen["p95_ms"] <= u["p95_ms"] and resumen["fallos"] == 0
        and (resumen["cpu_pct_de_un_nucleo"] or 0) <= u["cpu_pct"])
    resumen.update(extra or {})
    return resumen


def _backend(a):
    if a.simulado:
        from PIL import Image

        def falso():
            return Image.new("RGB", (a.ancho, a.alto), (int(time.time() * 10) % 255, 10, 10))
        return falso, {"backend": "simulado", "monitores": []}
    from coach.fuentes import captura_windows as cw
    if a.backend == "mss":
        cw._importar_dxcam = lambda: None
    elif a.backend == "dxcam" and cw._importar_dxcam() is None:
        sys.exit("dxcam no está instalado en este paquete: usa --backend mss o pip install dxcam")
    if a.backend == "dxcam":
        cw._importar_mss = lambda: None                 # dxcam solo: sin el respaldo
    region = tuple(int(v) for v in a.region.split(",")) if a.region else None
    camara = cw.backend(region=region)
    info = {"backend": "dxcam" if cw._importar_dxcam() else "mss",
            "motivo": cw.motivo(), "monitores": cw.salidas(),
            "region": list(region) if region else None}
    return camara, info


def medir(camara, segundos, hz, salida_jsonl):
    muestras = []
    paso = 1.0 / hz
    inicio = time.perf_counter()
    cpu0 = time.process_time()
    siguiente = inicio
    with open(salida_jsonl, "w", encoding="utf-8") as f:
        while time.perf_counter() - inicio < segundos:
            t0 = time.perf_counter()
            try:
                imagen = camara()
                ms = (time.perf_counter() - t0) * 1000.0
                ok = imagen is not None
                m = {"t": round(t0 - inicio, 3), "ms": round(ms, 2), "ok": ok}
                if ok:
                    m["tam"] = list(imagen.size)
                    m["huella"] = huella_de(imagen)
            except Exception as exc:                                 # noqa: BLE001
                m = {"t": round(t0 - inicio, 3), "ok": False,
                     "error": f"{type(exc).__name__}: {exc}"[:200]}
            muestras.append(m)
            f.write(json.dumps(m, ensure_ascii=False) + "\n")
            siguiente += paso
            espera = siguiente - time.perf_counter()
            if espera > 0:
                time.sleep(espera)
            else:
                siguiente = time.perf_counter()           # nos atrasamos: no acumular deuda
    wall = time.perf_counter() - inicio
    return muestras, wall, time.process_time() - cpu0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Mide la captura de pantalla de Windows")
    ap.add_argument("--minutos", type=float, default=10.0)
    ap.add_argument("--segundos", type=float, default=None, help="en vez de --minutos")
    ap.add_argument("--hz", type=float, default=2.0)
    ap.add_argument("--backend", choices=("auto", "dxcam", "mss"), default="auto")
    ap.add_argument("--region", default=None, help="x,y,ancho,alto (defecto: monitor primario)")
    ap.add_argument("--etiqueta", default="", help="p. ej. menu, partida-borderless, 1440p")
    ap.add_argument("--salida", default=None, help="carpeta de salida")
    ap.add_argument("--simulado", action="store_true", help="cuadros falsos (sin Windows)")
    ap.add_argument("--ancho", type=int, default=1920)
    ap.add_argument("--alto", type=int, default=1080)
    a = ap.parse_args(argv)

    segundos = a.segundos if a.segundos is not None else a.minutos * 60.0
    carpeta = a.salida or str(rutas.ruta_usuario("salida", "medicion-captura"))
    os.makedirs(carpeta, exist_ok=True)
    marca = time.strftime("%Y%m%d-%H%M%S")
    etiqueta = ("-" + a.etiqueta) if a.etiqueta else ""
    jsonl = os.path.join(carpeta, f"captura-{marca}{etiqueta}.jsonl")

    camara, info = _backend(a)
    print(f"midiendo {segundos:.0f} s a {a.hz:g} Hz con {info['backend']} -> {jsonl}")
    muestras, wall, cpu = medir(camara, segundos, a.hz, jsonl)
    info.update({"etiqueta": a.etiqueta, "hz": a.hz, "plataforma": sys.platform,
                 "python": sys.version.split()[0]})
    r = resumir(muestras, segundos * a.hz, wall, cpu, info)
    with open(jsonl[:-6] + "-resumen.json", "w", encoding="utf-8") as f:
        json.dump(r, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: r[k] for k in ("cuadros", "esperados", "fallos", "p50_ms", "p95_ms",
                                          "max_ms", "repetidos_pct", "cpu_pct_de_un_nucleo",
                                          "cumple")}, ensure_ascii=False, indent=1))
    return 0 if r["cumple"] or a.simulado else 1


if __name__ == "__main__":
    sys.exit(main())
