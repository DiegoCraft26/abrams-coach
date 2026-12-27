"""Los scripts de herramientas/ que fallaban al arrancar (Issue #16) cargan sin errores.

Carga cada script como módulo (sin ejecutar su main) y comprueba que RAIZ apunta a la
raíz del repo. No usa red, pantalla ni GTK.
"""
import importlib.util
import os
import subprocess
import sys

import pytest

RAIZ_REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ANTES_ROTOS = [
    "herramientas/calibracion/calibrar.py",
    "herramientas/calibracion/calibrar_guiado.py",
    "herramientas/calibracion/diagnostico.py",
    "herramientas/calibracion/replay.py",
    "herramientas/datos/optimizar.py",
]


@pytest.mark.parametrize("relativa", ANTES_ROTOS)
def test_el_script_carga_y_su_raiz_es_la_del_repo(relativa):
    ruta = os.path.join(RAIZ_REPO, relativa)
    nombre = "arranque_" + relativa.replace("/", "_").removesuffix(".py")
    spec = importlib.util.spec_from_file_location(nombre, ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    assert os.path.samefile(modulo.RAIZ, RAIZ_REPO)


def test_replay_responde_a_help_sin_hacer_trabajo():
    r = subprocess.run(
        [sys.executable, os.path.join(RAIZ_REPO, "herramientas/calibracion/replay.py"), "--help"],
        capture_output=True, text=True, timeout=30, cwd=RAIZ_REPO,
    )
    assert r.returncode == 0, r.stderr
    assert "usage:" in r.stdout


def test_optimizar_importa_coach_desde_un_cwd_fuera_del_repo(tmp_path):
    """El sys.path lo pone el script con RAIZ, no el cwd ni pytest (Issue #20).

    En un subproceso limpio (sin PYTHONPATH y con -P, que no añade el cwd a sys.path),
    corriendo desde una carpeta ajena al repo: si alguien vuelve a
    `sys.path.insert(0, ".")` o quita la línea, `coach` no se puede importar y falla.
    """
    ruta = os.path.join(RAIZ_REPO, "herramientas/datos/optimizar.py")
    codigo = (
        "import importlib.util, os, sys\n"
        "spec = importlib.util.spec_from_file_location('optimizar_sub', sys.argv[1])\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(m)\n"
        "from coach import evaluador\n"
        "print(os.path.dirname(os.path.dirname(os.path.abspath(evaluador.__file__))))\n"
    )
    entorno = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    r = subprocess.run(
        [sys.executable, "-P", "-c", codigo, ruta],
        capture_output=True, text=True, timeout=60, cwd=tmp_path, env=entorno,
    )
    assert r.returncode == 0, r.stderr
    assert os.path.samefile(r.stdout.strip().splitlines()[-1], RAIZ_REPO)


def test_optimizar_escribe_mejor_config_bajo_raiz_y_no_en_el_cwd(tmp_path, monkeypatch):
    """`data/mejor_config.json` se escribe en RAIZ/data, sin importar el cwd (Issue #20).

    No toca el `data/` real: se apunta RAIZ del módulo a una carpeta temporal y se
    sustituyen la descarga y la evaluación (sin red ni motor real).
    """
    ruta = os.path.join(RAIZ_REPO, "herramientas/datos/optimizar.py")
    spec = importlib.util.spec_from_file_location("optimizar_salida", ruta)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    raiz_falsa = tmp_path / "raiz"
    (raiz_falsa / "data").mkdir(parents=True)
    otro_cwd = tmp_path / "otro"
    (otro_cwd / "data").mkdir(parents=True)

    class MotorFalso:
        conoc = cat = None

    monkeypatch.setattr(modulo, "RAIZ", str(raiz_falsa))
    monkeypatch.setattr(modulo, "Motor", MotorFalso)
    monkeypatch.setattr(modulo.evaluador, "descargar", lambda n: [])
    monkeypatch.setattr(modulo.evaluador, "construir_casos", lambda p, c, k: ([], (1, 1)))
    monkeypatch.setattr(modulo.evaluador, "evaluar", lambda casos, m, cfg=None: (0.0, 0.0, None))
    monkeypatch.setattr(sys, "argv", ["optimizar.py", "1", "0"])
    monkeypatch.chdir(otro_cwd)

    modulo.main()

    assert (raiz_falsa / "data" / "mejor_config.json").exists()
    assert not (otro_cwd / "data" / "mejor_config.json").exists()
