#!/usr/bin/env python3
"""Micro-benchmark reproducible del camino caliente: motor (y, con `--hud`, el lector HUD).

    python3 herramientas/bench_motor.py [--raiz /otra/copia] [--rep 3] [--hud] [--marcador]
                                        [--json salida.json]

Motor: corre `coach.motor_api.Motor.analizar_dict` sobre la muestra versionada
(`tests/datos/banco_muestra.jsonl.gz`, 300 estados de 9 héroes, con el historial de cada
partida) y sobre estados sintéticos con semilla fija. Un `Motor` por partida-jugador,
como el bucle real (la memoria de histéresis cuenta). Imprime tiempo de construcción,
primera decisión en un proceso nuevo, media / p50 / p95 / máximo y la HUELLA: sha256 de
todas las salidas (sin el campo `ms`). Dos ramas con la misma huella dan exactamente las
mismas decisiones y recomendaciones, con los mismos puntajes.

`--raiz` antepone otra copia del repo a `sys.path` antes de importar `coach`: el mismo
banco se corre contra `master` y contra la rama y se comparan huella y tiempos.

HUD (`--hud`, necesita tesseract): `coach.fuentes.hud_rapido.leer` sobre cuadros
sintéticos de 4480×1440 dibujados con la fuente de Pillow (reloj y oro conocidos), con
y sin `color_oro`. Imprime lo leído y los tiempos por lectura. También `coach.hud`
(`leer_hud` y `leer_match_id` sobre un cuadro en disco, el que usa la API en vivo para el
id de partida), sola y con `hud_rapido` leyendo a la vez, y el sha256 de lo leído para
comparar ramas (Issue #33).

Marcador (`--marcador`, necesita tesseract): `coach.marcador.leer_captura` y
`coach.lector.leer_numero` sobre marcadores sintéticos de 2560×1440. Imprime lo leído
(con su sha256, que debe coincidir entre ramas) y los tiempos por llamada, también con el
HUD leyendo a la vez en otra hebra.

Sin red y sin dependencias nuevas. Los tiempos dependen de la máquina: compara siempre
las dos ramas en la misma, una detrás de otra.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import random
import statistics
import subprocess
import sys
import threading
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ_PROPIA = os.path.dirname(AQUI)
MUESTRA = os.path.join(RAIZ_PROPIA, "tests", "datos", "banco_muestra.jsonl.gz")


# ------------------------------------------------------------------ estados
def _nombres(raiz):
    with open(os.path.join(raiz, "data", "heroes.json"), encoding="utf-8") as f:
        heroes = json.load(f)
    return {int(v["id"]): v["nombre"] for v in heroes.values()
            if isinstance(v, dict) and "id" in v}


def _estado(reg, nombres, previos):
    """El mismo estado que arma `banco_multi.estado_dict` (hasta 3 puntos de historial)."""
    nombre = lambda h: nombres.get(int(h), f"hero_{h}")      # noqa: E731
    return {
        "t": reg["t"],
        "yo": {"heroe": nombre(reg["hero_id"]), "almas": reg["almas"], "oro": reg["oro"],
               "items": [str(i) for i in reg["items"]], "bajas": reg["bajas"],
               "muertes": reg["muertes"], "asistencias": reg["asistencias"]},
        "enemigos": [{"heroe": nombre(e["hero_id"]), "almas": e["almas"]} for e in reg["enemigos"]],
        "aliados": [{"heroe": nombre(e["hero_id"]), "almas": e["almas"]} for e in reg["aliados"]],
        "confianza": 1, "fuente": "banco",
        "historial": [{"t": p["t"], "a": p["almas"]} for p in previos[-3:]],
    }


def estados_muestra(raiz=RAIZ_PROPIA, muestra=MUESTRA):
    """[(clave de partida-jugador, estado)] en orden determinista."""
    with gzip.open(muestra, "rt", encoding="utf-8") as f:
        regs = [json.loads(l) for l in f if l.strip()]
    nombres = _nombres(raiz)
    por = {}
    for r in regs:
        por.setdefault((r["match_id"], r["cuenta"]), []).append(r)
    salida = []
    for clave in sorted(por):
        ticks = sorted(por[clave], key=lambda r: r["t"])
        for i, r in enumerate(ticks):
            salida.append((clave, _estado(r, nombres, ticks[:i])))
    return salida


def estados_sinteticos(base, n=200, semilla=5):
    """Variaciones reproducibles de la muestra: reloj, oro y almas movidos, ítems recortados."""
    rng = random.Random(semilla)
    salida = []
    for k in range(n):
        clave, d = base[rng.randrange(len(base))]
        d = json.loads(json.dumps(d))
        d["t"] = max(0, int(d["t"] + rng.randint(-240, 240)))
        d["yo"]["oro"] = max(0, int(d["yo"]["oro"] * rng.uniform(0.3, 2.5)))
        d["yo"]["almas"] = max(0, int(d["yo"]["almas"] * rng.uniform(0.8, 1.2)))
        if d["yo"]["items"] and rng.random() < 0.4:
            d["yo"]["items"] = d["yo"]["items"][:rng.randrange(len(d["yo"]["items"]))]
        d["historial"] = []
        salida.append((("sintetico", k), d))
    return salida


def canonica(r):
    """Salida del motor sin el tiempo medido: lo que tiene que ser idéntico entre ramas."""
    return json.dumps({k: v for k, v in r.items() if k != "ms"},
                      sort_keys=True, ensure_ascii=False, default=str)


def correr(motor_api, lista, rep=1):
    """(huella sha256, tiempos en ms, salidas canónicas de la primera repetición)."""
    tiempos, salidas, huella = [], [], hashlib.sha256()
    for vuelta in range(rep):
        motores = {}
        for clave, d in lista:
            m = motores.get(clave)
            if m is None:
                m = motores[clave] = motor_api.Motor()
            entrada = json.loads(json.dumps(d))
            t0 = time.perf_counter()
            r = m.analizar_dict(entrada)
            tiempos.append((time.perf_counter() - t0) * 1000)
            if vuelta == 0:
                c = canonica(r)
                salidas.append(c)
                huella.update(c.encode("utf-8"))
    return huella.hexdigest(), tiempos, salidas


def resumen(ts):
    ts = sorted(ts)
    return {"n": len(ts), "media_ms": round(statistics.mean(ts), 2),
            "p50_ms": round(ts[len(ts) // 2], 2), "p95_ms": round(ts[int(0.95 * len(ts))], 2),
            "max_ms": round(ts[-1], 2)}


def primera_llamada(raiz, procesos=5):
    """Construcción del Motor y primera/segunda decisión, cada una en un proceso nuevo."""
    codigo = (
        "import sys, time, json\n"
        f"sys.path.insert(0, {raiz!r}); sys.path.insert(0, {AQUI!r})\n"
        "import bench_motor as b\n"
        "lista = b.estados_muestra()\n"
        "from coach import motor_api\n"
        "t = time.perf_counter(); m = motor_api.Motor(); i = (time.perf_counter() - t) * 1000\n"
        "d = [x for _, x in lista if x['yo']['heroe'] == 'Abrams'][5]\n"
        "t = time.perf_counter(); m.analizar_dict(json.loads(json.dumps(d))); p = (time.perf_counter() - t) * 1000\n"
        "t = time.perf_counter(); m.analizar_dict(json.loads(json.dumps(d))); s = (time.perf_counter() - t) * 1000\n"
        "print(json.dumps([i, p, s]))\n")
    filas = []
    for _ in range(procesos):
        out = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                             cwd=raiz, timeout=300)
        if out.returncode == 0:
            filas.append(json.loads(out.stdout.strip().splitlines()[-1]))
    if not filas:
        return None
    med = lambda k: round(statistics.median(f[k] for f in filas), 1)    # noqa: E731
    return {"construir_ms": med(0), "primera_ms": med(1), "segunda_ms": med(2),
            "procesos": len(filas)}


# ------------------------------------------------------------------ HUD
def cuadro_hud(reloj, oro, color_oro=(120, 255, 140)):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGBA", (4480, 1440), (18, 20, 28, 255))
    dibujo = ImageDraw.Draw(im)
    dibujo.text((3160, 12), reloj, font=ImageFont.load_default(size=34), fill=(255, 255, 255, 255))
    dibujo.text((2560, 962), oro, font=ImageFont.load_default(size=44), fill=tuple(color_oro) + (255,))
    return im


CASOS_HUD = [("3:05", 812), ("12:34", 9801), ("25:00", 23456), ("41:59", 4100)]


def bench_hud(rep=5):
    from coach.fuentes import hud_rapido
    if not hud_rapido.tesseract_disponible():
        return {"error": "tesseract no disponible"}
    cuadros = [(r, o, cuadro_hud(r, f"{o:,}")) for r, o in CASOS_HUD]
    salida = {"lecturas": []}
    for reloj, oro, c in cuadros:
        a = hud_rapido.leer(c)
        b = hud_rapido.leer(c, color_oro=(120, 255, 140))
        salida["lecturas"].append({"esperado": [reloj, oro], "fija": [a["t"], a["oro"]],
                                   "color": [b["t"], b["oro"], b["caja_oro"]]})
    for etiqueta, color in (("sin_color", None), ("con_color", (120, 255, 140))):
        ts = []
        for _ in range(rep):
            for _r, _o, c in cuadros:
                t0 = time.perf_counter()
                hud_rapido.leer(c, color_oro=color)
                ts.append((time.perf_counter() - t0) * 1000)
        salida[etiqueta] = resumen(ts)
    banda = hud_rapido._escalar(hud_rapido.CAJAS_DEFECTO["banda_oro"], (4480, 1440))
    ts = []
    for _ in range(20):
        t0 = time.perf_counter()
        hud_rapido.detectar_bloque_oro(cuadros[1][2], banda, (120, 255, 140), 40)
        ts.append((time.perf_counter() - t0) * 1000)
    salida["detectar_bloque_oro"] = resumen(ts)
    salida["coach_hud"] = bench_hud_disco(rep)
    return salida


def cuadro_hud_disco(reloj, oro, match):
    """Cuadro de 4480×1440 con reloj, oro y MATCH dentro de las cajas de `coach.hud`."""
    from PIL import ImageDraw, ImageFont
    im = cuadro_hud(reloj, "")
    dibujo = ImageDraw.Draw(im)
    dibujo.text((2000, 1200), f"{oro:,}", font=ImageFont.load_default(size=44),
                fill=(255, 255, 255, 255))
    dibujo.text((4340, 1392), str(match), font=ImageFont.load_default(size=16),
                fill=(255, 255, 255, 255))
    return im


def bench_hud_disco(rep=5):
    import tempfile
    from coach import hud
    from coach.fuentes import hud_rapido
    with tempfile.TemporaryDirectory() as carpeta:
        rutas = []
        for i, (r, o) in enumerate(CASOS_HUD):
            rutas.append(os.path.join(carpeta, f"h{i}.png"))
            cuadro_hud_disco(r, o, 134294885 + i).save(rutas[-1])

        def leer(ruta):
            hud._LEIDOS.clear()          # sin la caché por caja: se mide el OCR de verdad
            d = hud.leer_hud(ruta)
            return [d["t"], d["oro"], hud.leer_match_id(ruta)]

        lecturas = [leer(r) for r in rutas]
        salida = {"lecturas": lecturas, "sha_lecturas": hashlib.sha256(
            json.dumps(lecturas).encode("utf-8")).hexdigest()[:16]}
        cuadro, parar = cuadro_hud("12:34", "9,801"), threading.Event()

        def _hud():
            while not parar.is_set():
                hud_rapido.leer(cuadro)

        hebra = threading.Thread(target=_hud)
        for nombre in ("sola", "con_hud_rapido"):
            if nombre == "con_hud_rapido":
                hebra.start()
            ts = []
            for _ in range(rep):
                for ruta in rutas:
                    t0 = time.perf_counter()
                    leer(ruta)
                    ts.append((time.perf_counter() - t0) * 1000)
            salida[nombre] = resumen(ts)
        parar.set()
        hebra.join()
    return salida


# ------------------------------------------------------------------ marcador (Issue #23)
def marcador_sintetico(reloj, almas):
    """Marcador de 2560x1440 con el reloj y las 12 almas dibujados con la fuente de Pillow."""
    from PIL import Image, ImageDraw, ImageFont
    im = Image.new("RGB", (2560, 1440), (14, 16, 22))
    dibujo = ImageDraw.Draw(im)
    dibujo.text((1260, 6), reloj, font=ImageFont.load_default(size=30), fill=(235,) * 3)
    fuente = ImageFont.load_default(size=19)
    for i, valor in enumerate(almas):
        dibujo.text((300 + 150 * i + (250 if i >= 6 else 0), 400), str(valor), font=fuente,
                    fill=(235,) * 3)
    return im


CASOS_MARCADOR = [
    ("7:40", [1234, 987, 4501, 2210, 3333, 860, 5120, 1999, 742, 2468, 3071, 1580]),
    ("12:05", [9876, 5432, 1098, 7654, 3210, 6060, 8123, 4567, 2345, 6789, 1111, 3690]),
    ("31:59", [6034, 8760, 5432, 9001, 7999, 2345, 6222, 7171, 9210, 6000, 4321, 8888]),
    ("3:15", [412, 388, 505, 297, 610, 455, 377, 520, 401, 333, 489, 560]),
]


def bench_marcador(rep=5):
    """`marcador.leer_captura` (reloj + tira de almas) y `lector.leer_numero` sobre los
    marcadores sintéticos. `lecturas` y su sha256 deben salir iguales en master y en la rama."""
    import tempfile
    from coach import lector, marcador
    from coach.fuentes import hud_rapido
    if not hud_rapido.tesseract_disponible():
        return {"error": "tesseract no disponible"}
    ims = [marcador_sintetico(r, a) for r, a in CASOS_MARCADOR]
    with tempfile.TemporaryDirectory() as carpeta:
        rutas = []
        for i, im in enumerate(ims):
            rutas.append(os.path.join(carpeta, f"m{i}.png"))
            im.save(rutas[-1])
        caja_reloj = marcador.REGION_RELOJ
        lecturas = []
        for im, ruta in zip(ims, rutas):
            r = marcador.leer_captura(im)
            lecturas.append({"tiempo_s": r["tiempo_s"], "almas": r["almas"],
                             "metodo": r.get("metodo"), "ok": r["ok"],
                             "lector_reloj": lector.leer_numero(ruta, caja_reloj)})
        salida = {"lecturas": lecturas, "sha_lecturas": hashlib.sha256(
            json.dumps(lecturas, sort_keys=True).encode("utf-8")).hexdigest()[:16]}
        lums = [marcador._lum(marcador._rgb(im)) for im in ims]
        bandas = [marcador.banda_almas(lum) for lum in lums]
        pruebas = {
            "leer_captura": lambda i: marcador.leer_captura(ims[i]),
            "leer_reloj": lambda i: marcador.leer_reloj(lums[i]),
            "leer_almas_tesseract": lambda i: marcador.leer_almas_tesseract(lums[i], *bandas[i]),
            "lector.leer_numero": lambda i: lector.leer_numero(rutas[i], caja_reloj),
        }
        # Con el HUD leyendo a la vez en otra hebra (sus dos Tesseract en paralelo): es donde
        # pesa el límite de hilos, porque los procesos de OpenMP se pisan los núcleos.
        pruebas["leer_captura_con_hud"] = pruebas["leer_captura"]
        cuadro, parar = cuadro_hud("12:34", "9,801"), threading.Event()

        def _hud():
            while not parar.is_set():
                hud_rapido.leer(cuadro)

        hebra = threading.Thread(target=_hud)
        for nombre, f in pruebas.items():
            if nombre == "leer_captura_con_hud":
                hebra.start()
            ts = []
            for _ in range(rep):
                for i in range(len(ims)):
                    t0 = time.perf_counter()
                    f(i)
                    ts.append((time.perf_counter() - t0) * 1000)
            salida[nombre] = resumen(ts)
        parar.set()
        hebra.join()
    return salida


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raiz", default=RAIZ_PROPIA, help="copia del repo a medir")
    ap.add_argument("--rep", type=int, default=3, help="repeticiones de la muestra")
    ap.add_argument("--sinteticos", type=int, default=200)
    ap.add_argument("--hud", action="store_true", help="medir también el lector HUD")
    ap.add_argument("--marcador", action="store_true",
                    help="medir también el marcador y el lector (Issue #23)")
    ap.add_argument("--sin-primera", action="store_true", help="no medir la primera llamada")
    ap.add_argument("--json", help="guardar el resultado en este archivo")
    ap.add_argument("--guardar-huella", metavar="RUTA",
                    help="escribir la huella de referencia (la que lee "
                         "tests/test_rendimiento_equivalencia.py) y salir")
    a = ap.parse_args(argv)

    raiz = os.path.abspath(a.raiz)
    sys.path.insert(0, raiz)
    from coach import motor_api

    base = estados_muestra(raiz)
    sinteticos = estados_sinteticos(base, a.sinteticos)
    res = {"raiz": raiz, "python": sys.version.split()[0]}
    try:
        res["commit"] = subprocess.run(["git", "-C", raiz, "rev-parse", "--short", "HEAD"],
                                       capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:                                    # noqa: BLE001
        res["commit"] = None
    if a.guardar_huella:
        ref = {"base": res["commit"], "python": res["python"],
               "nota": "Huella de las salidas del motor en la base. Si cambia una decisión a "
                       "propósito, se regenera con `herramientas/bench_motor.py "
                       "--guardar-huella tests/datos/huella_motor.json`."}
        for nombre, lista in (("muestra", base), ("sinteticos", sinteticos)):
            huella, _, salidas = correr(motor_api, lista, 1)
            ref[nombre] = {"huella": huella, "n": len(salidas),
                           "por_estado": [hashlib.sha256(c.encode("utf-8")).hexdigest()[:12]
                                          for c in salidas]}
        with open(a.guardar_huella, "w", encoding="utf-8") as f:
            json.dump(ref, f, indent=1, ensure_ascii=False)
            f.write("\n")
        print(f"huella escrita en {a.guardar_huella}")
        return 0
    for nombre, lista in (("muestra", base), ("sinteticos", sinteticos)):
        huella, ts, _ = correr(motor_api, lista, a.rep)
        res[nombre] = {"huella": huella, **resumen(ts)}
    if not a.sin_primera:
        res["primera_llamada"] = primera_llamada(raiz)
    if a.hud:
        res["hud"] = bench_hud()
    if a.marcador:
        res["marcador"] = bench_marcador()

    print(json.dumps(res, indent=2, ensure_ascii=False))
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
