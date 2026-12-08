"""El motor no depende de GTK: la invariante que hace posible Windows algún día.

En Linux la UI es GTK4 y la captura es KWin. En Windows no existe ninguna de las dos, así
que todo lo que no sea interfaz tiene que funcionar sin `gi`. Esto no se comprueba
leyendo el código: se comprueba **importando de verdad** con un `gi` falso que falla, en
un subproceso limpio. Si alguien mete un `import gi` en el motor, esta prueba lo caza.
"""
import os
import pathlib
import subprocess
import sys
import tempfile

RAIZ = pathlib.Path(__file__).resolve().parent.parent

MODULOS_MOTOR = [
    "coach.estado", "coach.motor", "coach.motor_api", "coach.valor", "coach.modelo",
    "coach.historico", "coach.conocimiento", "coach.servidor", "coach.decision",
]


def _con_gi_roto(codigo: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as tmp:
        (pathlib.Path(tmp) / "gi.py").write_text(
            "raise ImportError('gi no disponible en esta plataforma')\n", encoding="utf-8")
        # `os.pathsep` y el entorno heredado: en Windows el separador es ";" y sin
        # SYSTEMROOT el intérprete ni arranca. La prueba tiene que correr en los dos.
        entorno = dict(os.environ)
        entorno["PYTHONPATH"] = tmp + os.pathsep + str(RAIZ)
        return subprocess.run([sys.executable, "-c", codigo], cwd=RAIZ, text=True,
                              capture_output=True, env=entorno, timeout=120)


def test_el_motor_importa_sin_gtk():
    codigo = "import " + ", ".join(MODULOS_MOTOR) + "; print('ok')"
    p = _con_gi_roto(codigo)
    assert p.returncode == 0, p.stderr[-1200:]
    assert "ok" in p.stdout


def test_el_panel_web_es_html_puro_sin_gtk():
    p = _con_gi_roto("from coach.ui.web import PAGINA; print(len(PAGINA))")
    assert p.returncode == 0, p.stderr[-1200:]


def test_solo_captura_kwin_importa_gi_fuera_de_la_ui():
    """Invariante estática: si aparece otro, es que la lógica se metió en la plataforma."""
    culpables = []
    for p in sorted((RAIZ / "coach").rglob("*.py")):
        if "ui" in p.parts or "__pycache__" in p.parts:
            continue
        texto = p.read_text(errors="ignore")
        for linea in texto.splitlines():
            s = linea.strip()
            if s.startswith("import gi") or s.startswith("from gi."):
                culpables.append(p.relative_to(RAIZ).as_posix())
                break
    assert culpables == ["coach/fuentes/captura_kwin.py"], culpables


def test_la_captura_se_importa_sin_kwin():
    """Sin KWin (Windows), el módulo de captura debe importarse, no estallar."""
    import importlib.util
    if importlib.util.find_spec("PIL") is None:
        import pytest
        pytest.skip("Pillow no está en este entorno; la app real lo exige")
    # `captura_kwin` importa `gi` dentro de la función, así que el módulo carga sin él;
    # lo que no puede pasar es que el import de la captura estalle en una máquina sin GTK.
    p = _con_gi_roto("from coach.fuentes import captura; print('ok')")
    assert p.returncode == 0, p.stderr[-1200:]
    assert "ok" in p.stdout


# ---------------------------------------------------------------------------- política
PROHIBIDAS = ("ReadProcessMemory", "WriteProcessMemory", "CreateRemoteThread",
              "SetWindowsHookEx", "SendInput", "NtReadVirtualMemory", "ptrace",
              "xdotool", "uinput")


def _ids_de_docstrings(arbol):
    """id() de los nodos Constant que son docstrings (módulo, clase o función)."""
    import ast
    ids = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, (ast.Module, ast.ClassDef, ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            cuerpo = nodo.body
            if (cuerpo and isinstance(cuerpo[0], ast.Expr)
                    and isinstance(cuerpo[0].value, ast.Constant)
                    and isinstance(cuerpo[0].value.value, str)):
                ids.add(id(cuerpo[0].value))
    return ids


def usos_prohibidos(texto, nombres=PROHIBIDAS):
    """Referencias operativas a las APIs vetadas en ese código fuente.

    Con `ast`: nombres, atributos (`user32.SendInput`), imports y cadenas que sean
    EXACTAMENTE el nombre (`getattr(k32, "ReadProcessMemory")`, `["xdotool", ...]`).
    Ignora comentarios (no existen en el árbol) y docstrings. Los nombres se comparan sin
    distinguir mayúsculas y sin el sufijo A/W de Win32 (`SendInputW`).
    """
    import ast
    import re
    objetivo = {n.lower() for n in nombres}

    def vetado(nombre):
        base = str(nombre).lower()
        return base in objetivo or re.sub(r"[aw]$", "", base) in objetivo

    arbol = ast.parse(texto)
    docstrings = _ids_de_docstrings(arbol)
    hallazgos = []
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Name) and vetado(nodo.id):
            hallazgos.append((nodo.lineno, nodo.id))
        elif isinstance(nodo, ast.Attribute) and vetado(nodo.attr):
            hallazgos.append((nodo.lineno, nodo.attr))
        elif isinstance(nodo, (ast.Import, ast.ImportFrom)):
            for alias in nodo.names:
                for parte in (alias.name.split(".") + [alias.asname or ""]):
                    if parte and vetado(parte):
                        hallazgos.append((nodo.lineno, parte))
        elif (isinstance(nodo, ast.Constant) and isinstance(nodo.value, str)
                and id(nodo) not in docstrings):
            for trozo in re.split(r"[\s/\\\"',;:=()\[\]]+", nodo.value):
                if trozo and vetado(trozo):
                    hallazgos.append((nodo.lineno, trozo))
    return hallazgos


def _archivos_de_codigo():
    archivos = []
    for carpeta in ("coach", "herramientas"):
        archivos += sorted(p for p in (RAIZ / carpeta).rglob("*.py")
                           if "__pycache__" not in p.parts)
    for suelto in ("run.py", "deadlock_coach.py", "panel_nativo.py"):
        if (RAIZ / suelto).exists():
            archivos.append(RAIZ / suelto)
    return archivos


def test_politica_sin_apis_prohibidas():
    """POLITICA.md hecha candado: ni leer memoria, ni inyectar, ni sintetizar entrada.

    Escanea con `ast` (no con grep): los comentarios y docstrings que EXPLICAN lo que no
    se hace no cuentan; una llamada, un atributo, un import o una cadena con el nombre sí.
    """
    culpables = []
    for p in _archivos_de_codigo():
        for linea, nombre in usos_prohibidos(p.read_text(encoding="utf-8", errors="ignore")):
            culpables.append(f"{p.relative_to(RAIZ).as_posix()}:{linea} {nombre}")
    assert culpables == [], culpables


def test_el_candado_de_politica_detecta_lo_que_debe():
    """El candado no es decorativo: caza cada forma en que se colaría una API vetada."""
    assert usos_prohibidos("ctypes.windll.user32.SendInput(1, x, 40)")
    assert usos_prohibidos("from ctypes import windll\nwindll.kernel32.ReadProcessMemory(h)")
    assert usos_prohibidos("fn = getattr(k32, 'WriteProcessMemory')")
    assert usos_prohibidos("subprocess.run(['xdotool', 'key', 'a'])")
    assert usos_prohibidos("import ptrace")
    assert usos_prohibidos("SetWindowsHookExW(13, cb, 0, 0)")
    # Lo que explica la política sin usarla no cuenta.
    assert not usos_prohibidos('"""No usa ReadProcessMemory ni SendInput."""\nx = 1')
    assert not usos_prohibidos("# nada de xdotool ni ptrace\nx = 1")
    assert not usos_prohibidos("def f():\n    '''sin CreateRemoteThread'''\n    return 1")
