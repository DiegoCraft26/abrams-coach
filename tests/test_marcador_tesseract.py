"""Issue #23: el marcador y el lector usan Tesseract como el HUD (PR #10) y leen lo mismo.

Antes `coach/marcador.py` (reloj y tira de almas) y `coach/lector.py` escribían un PNG con
nombre fijo en /tmp y lanzaban Tesseract sin límite de hilos. Ahora mandan el PNG por stdin
con `OMP_THREAD_LIMIT=1` solo en el subproceso (`hud_rapido.ocr_png`). La lectura no
cambia porque Tesseract recibe los mismos bytes: se comprueba con Tesseract simulado (sin
binario) y, si está instalado, contra Tesseract leyendo el archivo como antes.
"""
import io
import os
import pathlib
import subprocess
import sys
import tempfile

import pytest
from PIL import Image

RAIZ = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(RAIZ / "herramientas"))

import bench_motor  # noqa: E402
from coach import lector, marcador  # noqa: E402
from coach.fuentes import hud_rapido  # noqa: E402


def _bytes_como_archivo(png, carpeta):
    """Los bytes que dejaba master en /tmp: la misma imagen guardada en un .png."""
    ruta = carpeta / "como_master.png"
    Image.open(io.BytesIO(png)).save(ruta)
    return ruta.read_bytes()


def _espiar(monkeypatch, real=False):
    llamadas = []
    original = subprocess.run

    def run(cmd, **kw):
        llamadas.append((list(cmd), kw))
        if real:
            return original(cmd, **kw)

        class _R:
            stdout = b"12:34\n" if "0123456789:" in cmd[-1] else b"1\n" * 12
        return _R()

    if not real:
        monkeypatch.setattr(hud_rapido, "tesseract_bin", lambda: "tesseract")
        monkeypatch.setattr(hud_rapido, "tesseract_disponible", lambda: True)
    monkeypatch.setattr(hud_rapido.subprocess, "run", run)
    return llamadas


def test_marcador_y_lector_mandan_el_png_por_stdin_a_un_hilo(monkeypatch, tmp_path):
    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))   # master escribía aquí
    llamadas = _espiar(monkeypatch)
    im = bench_motor.marcador_sintetico(*bench_motor.CASOS_MARCADOR[0])
    marcador.leer_captura(im)
    ruta = tmp_path / "m.png"
    im.save(ruta)
    assert lector.leer_numero(str(ruta), marcador.REGION_RELOJ) == "12:34"
    assert len(llamadas) == 3                         # reloj, tira de almas, lector
    for cmd, kw in llamadas:
        assert cmd[1:3] == ["stdin", "stdout"]
        assert kw["input"].startswith(b"\x89PNG")
        assert kw["input"] == _bytes_como_archivo(kw["input"], tmp_path)
        assert kw["env"]["OMP_THREAD_LIMIT"] == "1"
        assert "OMP_THREAD_LIMIT" not in os.environ   # solo en el subproceso
    assert sorted(p.name for p in tmp_path.iterdir()) == ["como_master.png", "m.png"]
    # Si el usuario ya lo fijó, manda el suyo.
    monkeypatch.setenv("OMP_THREAD_LIMIT", "4")
    lector.leer_numero(str(ruta), marcador.REGION_RELOJ)
    assert llamadas[-1][1]["env"]["OMP_THREAD_LIMIT"] == "4"


@pytest.mark.skipif(not hud_rapido.tesseract_disponible(), reason="requiere tesseract")
def test_tesseract_lee_lo_mismo_que_con_el_archivo_de_master(monkeypatch, tmp_path):
    """Cada imagen que va por stdin, leída como en master (archivo, sin límite de hilos)."""
    monkeypatch.delenv("OMP_THREAD_LIMIT", raising=False)
    llamadas = _espiar(monkeypatch, real=True)
    for i, (reloj, almas) in enumerate(bench_motor.CASOS_MARCADOR):
        im = bench_motor.marcador_sintetico(reloj, almas)
        ruta = tmp_path / f"m{i}.png"
        im.save(ruta)
        marcador.leer_captura(im)
        lector.leer_numero(str(ruta), marcador.REGION_RELOJ)
    assert len(llamadas) == 3 * len(bench_motor.CASOS_MARCADOR)
    monkeypatch.undo()
    for cmd, kw in llamadas:
        png = tmp_path / "entrada.png"
        png.write_bytes(kw["input"])
        viejo = subprocess.run([cmd[0], str(png), "stdout", *cmd[3:]], capture_output=True,
                               text=True, timeout=30).stdout
        nuevo = subprocess.run(cmd, **kw).stdout.decode("utf-8", "replace")
        assert nuevo == viejo, cmd
    # Y la lectura completa da algo con sentido (que la prueba no compare vacíos).
    r = marcador.leer_captura(bench_motor.marcador_sintetico(*bench_motor.CASOS_MARCADOR[1]))
    assert r["ok"] and r["tiempo_s"] == 12 * 60 + 5 and r["metodo"].startswith("tesseract")
