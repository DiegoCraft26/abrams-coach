"""Issue #5: las optimizaciones del camino caliente no cambian ninguna decisión.

Dos tipos de prueba:
- La huella: las salidas completas del motor (decisión, camino, recomendaciones con sus
  puntajes y desgloses) sobre la muestra versionada y sobre estados sintéticos, contra la
  huella guardada desde master (`tests/datos/huella_motor.json`, commit en su campo `base`).
- Cada atajo contra la fórmula de antes, copiada aquí tal cual estaba, bit a bit.

Cuándo regenerar la huella: la huella cubre la salida COMPLETA, así que cualquier cambio
intencional de pesos, de `data/conocimiento`, de catálogo o de la forma de la salida la
rompe (pasó con el PR #8, que añadió dos claves al desglose). Ese fallo no dice que la
optimización esté mal; dice que la referencia es vieja. Se regenera con el código de master,
no con el de la rama:

    python3 herramientas/bench_motor.py --raiz <copia de master> \
        --guardar-huella tests/datos/huella_motor.json

Solo hay que mirar con lupa si falla en una rama que dice no cambiar decisiones.
"""
import hashlib
import json
import pathlib
import random
import sys

import pytest
from PIL import Image

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "herramientas"))

import bench_motor  # noqa: E402
from coach import conocimiento_heroe, motor, motor_api  # noqa: E402
from coach.fuentes import hud_rapido  # noqa: E402

HUELLA = RAIZ / "tests" / "datos" / "huella_motor.json"


@pytest.fixture(scope="module")
def referencia():
    with open(HUELLA, encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture(scope="module")
def muestra():
    return bench_motor.estados_muestra(str(RAIZ))


def _comparar(nombre, lista, referencia):
    huella, _, salidas = bench_motor.correr(motor_api, lista, 1)
    ref = referencia[nombre]
    if huella != ref["huella"]:
        distintos = [i for i, c in enumerate(salidas)
                     if hashlib.sha256(c.encode("utf-8")).hexdigest()[:12] != ref["por_estado"][i]]
        pytest.fail(f"{nombre}: {len(distintos)} de {len(salidas)} salidas distintas de "
                    f"master {referencia['base']} (primeras: {distintos[:10]})")
    assert len(salidas) == ref["n"]


def test_decisiones_de_la_muestra_iguales_a_master(muestra, referencia):
    _comparar("muestra", muestra, referencia)


def test_decisiones_sinteticas_iguales_a_master(muestra, referencia):
    _comparar("sinteticos", bench_motor.estados_sinteticos(muestra, 200), referencia)


# ------------------------------------------------------------------ counters
def _interaccion_original(conoc):
    """`motor.interaccion_counters` de master 6016f48, sin caché."""
    celdas, n_de = {}, {}
    for eid, por_item in (conoc.get("counters") or {}).items():
        for iid, v in por_item.items():
            if v.get("delta") is not None and (v.get("n") or 0) >= 3000:
                celdas.setdefault(iid, {})[eid] = float(v["delta"])
                n_de.setdefault(iid, {})[eid] = float(v["n"])
    items = [i for i, e in celdas.items() if len(e) >= 20]
    enemigos = sorted({e for i in items for e in celdas[i]})
    m_i = {i: 0.0 for i in items}
    m_e = {e: 0.0 for e in enemigos}
    for _ in range(60):
        for i in items:
            den = sum(n_de[i].values())
            m_i[i] = sum(n_de[i][e] * (celdas[i][e] - m_e[e]) for e in celdas[i]) / den
        for e in enemigos:
            pares = [(i, n_de[i][e]) for i in items if e in celdas[i]]
            den = sum(n for _, n in pares)
            m_e[e] = (sum(n * (celdas[i][e] - m_i[i]) for i, n in pares) / den) if den else 0.0
    datos = {}
    for eid, por_item in (conoc.get("counters") or {}).items():
        fila = {}
        for iid, v in por_item.items():
            if iid in m_i and v.get("delta") is not None:
                fila[iid] = float(v["delta"]) - m_i[iid] - m_e.get(eid, 0.0)
        datos[eid] = fila
    return datos


def _counters_sinteticos(semilla=3):
    rng = random.Random(semilla)
    items = [str(1000 + i) for i in range(30)]
    return {"counters": {str(e): {i: {"delta": rng.uniform(-0.08, 0.08),
                                      "n": rng.choice([1000, 3000, 4000, 9000])}
                                  for i in items if rng.random() < 0.9}
                         for e in range(40)}}


def test_interaccion_counters_identica_a_la_formula_de_master():
    abrams = conocimiento_heroe.cargar(conocimiento_heroe.HERO_ABRAMS)
    for conoc in (abrams, _counters_sinteticos()):
        assert motor.interaccion_counters(conoc) == _interaccion_original(conoc)


def test_interaccion_counters_no_se_recalcula_al_alternar_heroes():
    a, b = _counters_sinteticos(1), _counters_sinteticos(2)
    da = motor.interaccion_counters(a)
    db = motor.interaccion_counters(b)
    # Con una sola entrada de caché, volver a `a` rehacía el ajuste (~50 ms con Abrams).
    assert motor.interaccion_counters(a) is da
    assert motor.interaccion_counters(b) is db
    assert da == _interaccion_original(a) and db == _interaccion_original(b)


def test_interaccion_counters_otro_objeto_con_el_mismo_contenido_se_calcula():
    a = _counters_sinteticos(4)
    copia = json.loads(json.dumps(a))
    assert motor.interaccion_counters(copia) == motor.interaccion_counters(a)


# ------------------------------------------------------------------ cadena
def test_mapa_cadena_igual_a_bonus_cadena_item_por_item(muestra):
    conoc = conocimiento_heroe.cargar(conocimiento_heroe.HERO_ABRAMS)
    ids = list(conoc["items"]) + ["no-existe"]
    for _, d in muestra[:60]:
        poseidos = {str(i) for i in d["yo"]["items"]}
        mapa = motor.mapa_cadena(poseidos, conoc)
        for iid in ids:
            assert mapa.get(iid, 0.0) == motor._bonus_cadena(iid, poseidos, conoc)


# ------------------------------------------------------------------ HUD
def _bloque_oro_original(cuadro, banda, color=None, tolerancia=40, minimo=8):
    """`hud_rapido.detectar_bloque_oro` de master 6016f48 (bucle píxel a píxel)."""
    if not color:
        return None
    zona = cuadro.crop(banda).convert("RGB")
    ancho, alto = zona.size
    pixeles = zona.load()
    xs, ys = [], []
    for y in range(0, alto, 2):
        for x in range(0, ancho, 2):
            if all(abs(p - c) <= tolerancia for p, c in zip(pixeles[x, y], color)):
                xs.append(x)
                ys.append(y)
    if len(xs) < minimo:
        return None
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    if (x1 - x0) < 6 or (y1 - y0) < 6:
        return None
    return (banda[0] + max(0, x0 - 6), banda[1] + max(0, y0 - 6),
            banda[0] + min(ancho, x1 + 6), banda[1] + min(alto, y1 + 6))


def test_detectar_bloque_oro_igual_al_bucle_de_master():
    rng = random.Random(11)
    casos = 0
    for k in range(40):
        ancho, alto = rng.randint(20, 120), rng.randint(20, 90)
        im = Image.new("RGBA", (ancho + 40, alto + 40), (rng.randrange(60),) * 3 + (255,))
        color = (rng.randrange(256), rng.randrange(256), rng.randrange(256))
        for _ in range(rng.randint(0, 6)):
            x0, y0 = rng.randrange(ancho), rng.randrange(alto)
            ruido = tuple(max(0, min(255, c + rng.randint(-50, 50))) for c in color)
            im.paste(ruido + (255,), (x0, y0, x0 + rng.randint(1, 30), y0 + rng.randint(1, 20)))
        banda = (10, 10, 10 + ancho, 10 + alto)
        for tol, col in ((40, color), (rng.randint(0, 80), list(color)), (25, color + (255,)),
                         (40, None), (30, color[:2])):
            esperado = _bloque_oro_original(im, banda, col, tol)
            assert hud_rapido.detectar_bloque_oro(im, banda, col, tol) == esperado, (k, tol, col)
            casos += esperado is not None
    assert casos > 10          # que la prueba de verdad pase por bloques detectados


def test_ocr_manda_el_png_por_stdin_con_tesseract_a_un_hilo(monkeypatch):
    llamadas = []

    class _R:
        stdout = b"12:34\n"

    def falso(cmd, **kw):
        llamadas.append((cmd, kw))
        return _R()

    monkeypatch.setattr(hud_rapido, "tesseract_bin", lambda: "tesseract")
    monkeypatch.setattr(hud_rapido.subprocess, "run", falso)
    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    im = Image.new("RGB", (60, 20), (0, 0, 0))
    assert hud_rapido._ocr(im, (0, 0, 60, 20)) == "12:34"
    cmd, kw = llamadas[-1]
    assert cmd[1:3] == ["stdin", "stdout"]
    assert kw["input"].startswith(b"\x89PNG")
    assert kw["env"]["OMP_THREAD_LIMIT"] == "1"
    # Si el usuario ya lo fijó, manda el suyo.
    monkeypatch.setenv("OMP_THREAD_LIMIT", "4")
    hud_rapido._ocr(im, (0, 0, 60, 20))
    assert llamadas[-1][1]["env"]["OMP_THREAD_LIMIT"] == "4"


@pytest.mark.skipif(not hud_rapido.tesseract_disponible(), reason="requiere tesseract")
def test_leer_cuadro_sintetico_por_stdin():
    r = hud_rapido.leer(bench_motor.cuadro_hud("12:34", "9,801"))
    assert r["t"] == 12 * 60 + 34
    assert r["oro"] == 9801


# ---- Issue #33: coach.hud lee por stdin como el resto (antes, archivo temporal)
def _ocr_hud_original(im, caja, escala, whitelist, psm="7", umbral=100):
    """`coach.hud._ocr` antes del Issue #33, tal cual (archivo temporal por llamada)."""
    import contextlib
    import os
    import subprocess
    import tempfile
    c = im.crop(caja).convert("L")
    c = c.resize((c.width * escala, c.height * escala), Image.LANCZOS)
    c = c.point(lambda p: 255 if p > umbral else 0)
    fd, ruta = tempfile.mkstemp(prefix="abrams-ocr-", suffix=".png")
    os.close(fd)
    try:
        c.save(ruta)
        salida = subprocess.run(
            [hud_rapido.tesseract_bin(), ruta, "stdout", "--psm", psm,
             "-c", f"tessedit_char_whitelist={whitelist}"],
            capture_output=True, text=True, timeout=10).stdout
    finally:
        with contextlib.suppress(OSError):
            os.unlink(ruta)
    return salida.strip()


# Las tres lecturas de coach.hud: reloj, oro y MATCH (escala, whitelist, psm).
_LECTURAS_HUD = [(6, "0123456789:", "7"), (3, "0123456789, ", "6"), (8, "0123456789", "7")]


def _recortes_hud():
    """Recortes de reloj, oro y MATCH de los cuadros sintéticos del benchmark y, por cada
    caja, un parche pequeño de ruido determinista sobre fondo liso (sin texto que leer).
    El ruido ocupa como mucho 120×60 px antes de escalar: sobre la caja entera del oro,
    Tesseract tardaba más de los 10 s del timeout."""
    cajas = ((3150, 8, 3265, 52), (1950, 1080, 2450, 1440), (4335, 1390, 4475, 1412))
    for i, (reloj, oro) in enumerate(bench_motor.CASOS_HUD):
        cuadro = bench_motor.cuadro_hud_disco(reloj, oro, 134294885 + i)
        for caja, (escala, whitelist, psm) in zip(cajas, _LECTURAS_HUD):
            yield cuadro.crop(caja).convert("L"), escala, whitelist, psm
    rng = random.Random(33)
    for caja, (escala, whitelist, psm) in zip(cajas, _LECTURAS_HUD):
        fondo = Image.new("L", (caja[2] - caja[0], caja[3] - caja[1]), 20)
        tam = (min(120, fondo.width), min(60, fondo.height))
        fondo.paste(Image.frombytes("L", tam, rng.randbytes(tam[0] * tam[1])), (0, 0))
        yield fondo, escala, whitelist, psm


def test_hud_manda_a_tesseract_los_mismos_bytes_que_el_archivo_de_antes(monkeypatch):
    import subprocess

    from coach import hud
    vistos = []

    def falso(cmd, **kw):
        if "input" in kw:                       # nuevo: el PNG llega por stdin, en bytes
            vistos.append(("nuevo", cmd[3:], kw["input"], kw["env"]["OMP_THREAD_LIMIT"]))
            return subprocess.CompletedProcess(cmd, 0, b" 12:34\n")
        with open(cmd[1], "rb") as f:           # antes: el PNG en un archivo, texto
            vistos.append(("antes", cmd[3:], f.read(), None))
        return subprocess.CompletedProcess(cmd, 0, " 12:34\n")

    monkeypatch.setattr(hud_rapido, "tesseract_bin", lambda: "tesseract")
    monkeypatch.setattr(subprocess, "run", falso)
    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    for im, escala, whitelist, psm in _recortes_hud():
        caja = (0, 0, im.width, im.height)
        assert _ocr_hud_original(im, caja, escala, whitelist, psm) == \
            hud._ocr(im, caja, escala, whitelist, psm) == "12:34"
        antes, nuevo = vistos[-2], vistos[-1]
        assert (antes[0], nuevo[0]) == ("antes", "nuevo")
        assert antes[1] == nuevo[1]             # mismas opciones de Tesseract
        assert antes[2] == nuevo[2]             # el mismo PNG, byte a byte
        assert nuevo[3] == "1"
    assert len(vistos) == 30


@pytest.mark.skipif(not hud_rapido.tesseract_disponible(), reason="requiere tesseract")
def test_hud_lee_lo_mismo_que_antes_con_tesseract():
    from coach import hud
    for im, escala, whitelist, psm in _recortes_hud():
        caja = (0, 0, im.width, im.height)
        assert hud._ocr(im, caja, escala, whitelist, psm) == \
            _ocr_hud_original(im, caja, escala, whitelist, psm)


@pytest.mark.skipif(not hud_rapido.tesseract_disponible(), reason="requiere tesseract")
def test_hud_lee_un_cuadro_sintetico_en_disco(tmp_path):
    from coach import hud
    ruta = tmp_path / "cuadro.png"
    bench_motor.cuadro_hud_disco("12:34", 9801, 134294885).save(ruta)
    hud._LEIDOS.clear()
    d = hud.leer_hud(str(ruta))
    assert (d["t"], d["oro"]) == (12 * 60 + 34, 9801)
    assert hud.leer_match_id(str(ruta)) == 134294885
