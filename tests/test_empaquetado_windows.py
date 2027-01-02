"""Empaquetado de Windows (fase 3): rutas, subcomandos internos, manifiesto, spec e instaladores.

Nada de esto necesita Windows ni PyInstaller: comprueba lo que se puede comprobar en el
árbol (el spec solo referencia archivos que existen, los .ps1 tienen lo que exige
docs/WINDOWS.md §5-d y ninguna elevación) y ejecuta los subcomandos internos en modo normal
y en modo «congelado» simulado. El paquete real se construye, instala y desinstala en el CI
(`.github/workflows/windows-build.yml`).
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parent.parent
EMP = RAIZ / "empaquetado" / "windows"
sys.path.insert(0, str(RAIZ))
sys.path.insert(0, str(EMP))

from coach import rutas  # noqa: E402
import manifiesto  # noqa: E402


def _puerto_libre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _entorno(tmp_path, **extra):
    entorno = dict(os.environ, DEADLOCK_COACH_HOME=str(tmp_path / "usuario"), PYTHONUTF8="1")
    entorno.update(extra)
    return entorno


def _pwsh():
    return os.environ.get("PWSH") or shutil.which("pwsh")


# ------------------------------------------------------------------ rutas
def test_modo_repo_las_dos_raices_son_la_del_repo(monkeypatch):
    monkeypatch.delenv("DEADLOCK_COACH_HOME", raising=False)
    assert rutas.es_congelado() is False
    assert rutas.raiz_datos() == RAIZ
    assert rutas.raiz_usuario() == RAIZ
    assert rutas.ruta_usuario("salida", "x.json") == RAIZ / "salida" / "x.json"
    assert rutas.banderas_ocultas() == 0
    assert rutas.cwd_hijos() == str(RAIZ)


def test_home_forzado_por_entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("DEADLOCK_COACH_HOME", str(tmp_path))
    assert rutas.raiz_usuario() == tmp_path
    assert rutas.raiz_datos() == RAIZ                   # lo de solo lectura no se mueve


def test_congelado_en_windows_escribe_en_localappdata(tmp_path, monkeypatch):
    monkeypatch.delenv("DEADLOCK_COACH_HOME", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_internal"), raising=False)
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert rutas.es_congelado() is True
    assert rutas.raiz_datos() == tmp_path / "_internal"
    assert rutas.raiz_usuario() == tmp_path / "Local" / "DeadlockCoach"
    # nunca dentro de la carpeta del programa (puede ser de solo lectura)
    assert tmp_path / "_internal" not in rutas.raiz_usuario().parents


def test_congelado_sin_meipass_usa_la_carpeta_del_ejecutable(tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delattr(sys, "_MEIPASS", raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "deadlock-coach.exe"))
    assert rutas.raiz_datos() == tmp_path


def test_config_editable_del_usuario_gana_al_del_programa(tmp_path, monkeypatch):
    monkeypatch.setenv("DEADLOCK_COACH_HOME", str(tmp_path))
    assert rutas.ruta_config() == RAIZ / "config" / "coach.yaml"
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "coach.yaml").write_text("motor: {}\n", encoding="utf-8")
    assert rutas.ruta_config() == tmp_path / "config" / "coach.yaml"
    assert rutas.ruta_lectura("datos", "modelo_v2.json") == RAIZ / "datos" / "modelo_v2.json"


def test_config_guarda_en_la_carpeta_del_usuario_cuando_esta_congelado(tmp_path, monkeypatch):
    from coach import config
    monkeypatch.setenv("DEADLOCK_COACH_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(RAIZ), raising=False)
    assert config._ruta_guardado() == str(tmp_path / "config" / "coach.yaml")
    assert config._ruta_defecto() == str(RAIZ / "config" / "coach.yaml")


def test_cmd_interno_en_el_repo_sigue_siendo_python_y_el_guion():
    orden = rutas.cmd_interno("_run", "--fuente", "simulado", "--puerto", 8123)
    assert orden[0] == sys.executable
    assert Path(orden[1]) == RAIZ / "run.py"
    assert orden[2:] == ["--fuente", "simulado", "--puerto", "8123"]
    assert Path(rutas.cmd_interno("_listo")[1]) == RAIZ / "herramientas" / "listo.py"
    assert Path(rutas.cmd_interno("_archivar")[1]).name == "archivar.py"


def test_cmd_interno_congelado_relanza_el_propio_exe(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\app\deadlock-coach.exe")
    assert rutas.cmd_interno("_run", "--fuente", "auto") == [
        r"C:\app\deadlock-coach.exe", "_run", "--fuente", "auto"]
    assert rutas.cmd_interno("_vigilar")[1] == "_vigilar"
    with pytest.raises(KeyError):
        rutas.cmd_interno("_nada")


def test_overlay_interno_depende_de_la_plataforma(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    assert Path(rutas.cmd_interno("_overlay")[1]).name == "overlay_windows_cli.py"
    monkeypatch.setattr(sys, "platform", "linux")
    assert Path(rutas.cmd_interno("_overlay")[1]).name == "overlay.py"


def test_banderas_ocultas_solo_congelado_en_windows(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "platform", "linux")
    assert rutas.banderas_ocultas() == 0
    monkeypatch.setattr(sys, "platform", "win32")
    assert rutas.banderas_ocultas() == 0x08000000       # CREATE_NO_WINDOW


def test_todos_los_subcomandos_apuntan_a_guiones_que_existen():
    for sub, rel in rutas.SUBCOMANDOS.items():
        for plataforma in ("win32", "linux"):
            guion = rel or ("herramientas/overlay_windows_cli.py" if plataforma == "win32"
                            else "herramientas/overlay.py")
            assert (RAIZ / guion).is_file(), (sub, guion)
    for orden, sub in rutas.ORDEN_A_SUBCOMANDO.items():
        assert sub in rutas.SUBCOMANDOS, orden


def test_los_subcomandos_de_windows_viajan_en_el_paquete():
    """Cada guion que el .exe puede despachar en Windows está en `GUIONES` del manifiesto."""
    empaquetados = set(manifiesto.GUIONES)
    for sub, rel in rutas.SUBCOMANDOS.items():
        guion = rel or "herramientas/overlay_windows_cli.py"
        assert guion in empaquetados, f"{sub}: {guion} no está en el manifiesto"


# ------------------------------------------------------------------ subcomandos internos
def _correr(args, tmp_path, timeout=120, **extra):
    return subprocess.run([sys.executable, str(RAIZ / "deadlock_coach.py"), *args],
                          capture_output=True, text=True, timeout=timeout, cwd=str(tmp_path),
                          env=_entorno(tmp_path, **extra))


def test_version_acepta_la_bandera_larga(tmp_path):
    for bandera in ("--version", "-V", "version"):
        p = _correr([bandera], tmp_path)
        assert p.returncode == 0, p.stderr[-400:]
        assert "Deadlock Coach" in p.stdout


def test_listo_interno_da_json_valido_en_modo_normal(tmp_path):
    p = _correr(["_listo", "--json"], tmp_path)
    doc = json.loads(p.stdout)                           # JSON aunque falte alguna pieza
    assert doc and p.returncode in (0, 1)
    assert not (tmp_path / "usuario" / ".cuenta").exists()


def test_listo_interno_en_modo_congelado_simulado(tmp_path):
    codigo = (
        "import sys; sys.frozen = True; sys._MEIPASS = %r\n"
        "sys.path.insert(0, %r)\n"
        "from coach import cli\n"
        "sys.exit(cli.main(['_listo', '--json']))\n" % (str(RAIZ), str(RAIZ)))
    p = subprocess.run([sys.executable, "-c", codigo], capture_output=True, text=True,
                       timeout=120, cwd=str(tmp_path), env=_entorno(tmp_path))
    assert json.loads(p.stdout) and p.returncode in (0, 1), p.stderr[-500:]


def _arrancar_run(tmp_path, congelado):
    puerto = _puerto_libre()
    if congelado:
        codigo = (
            "import sys; sys.frozen = True; sys._MEIPASS = %r\n"
            "sys.path.insert(0, %r)\n"
            "from coach import cli\n"
            "sys.exit(cli.main(['_run', '--fuente', 'simulado', '--puerto', %r]))\n"
            % (str(RAIZ), str(RAIZ), str(puerto)))
        orden = [sys.executable, "-c", codigo]
    else:
        orden = [sys.executable, str(RAIZ / "deadlock_coach.py"), "_run", "--fuente",
                 "simulado", "--puerto", str(puerto)]
    proc = subprocess.Popen(orden, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                            text=True, cwd=str(tmp_path), env=_entorno(tmp_path))
    return proc, puerto


@pytest.mark.parametrize("congelado", [False, True], ids=["normal", "congelado-simulado"])
def test_run_interno_sirve_una_recomendacion_real(tmp_path, congelado):
    proc, puerto = _arrancar_run(tmp_path, congelado)
    try:
        estado = None
        fin = time.time() + 60
        while time.time() < fin and estado is None:
            assert proc.poll() is None, "`_run` terminó: " + (proc.stderr.read() or "")[-500:]
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/estado",
                                            timeout=3) as r:
                    doc = json.loads(r.read())
                    if doc.get("recomendaciones"):
                        estado = doc
            except OSError:
                time.sleep(0.3)
        assert estado, "/api/estado sin recomendaciones"
        with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/salud", timeout=3) as r:
            assert r.status == 200
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


def test_archivar_interno_escribe_la_base_en_la_carpeta_del_usuario(tmp_path):
    """Lo que escribe el coach va a la carpeta del usuario, no al repo ni al programa."""
    p = _correr(["_archivar"], tmp_path)
    assert p.returncode == 0, p.stderr[-400:]
    assert (tmp_path / "usuario" / "datos" / "coach.db").is_file()


def test_subcomando_interno_desconocido_no_se_despacha():
    assert rutas.es_subcomando_interno("_run") and not rutas.es_subcomando_interno("run")
    assert not rutas.es_subcomando_interno("_rm")


def test_ejecutar_interno_devuelve_el_codigo_de_salida(tmp_path, monkeypatch):
    guion = tmp_path / "herramientas"
    guion.mkdir()
    (guion / "listo.py").write_text("import sys\nsys.exit(int(sys.argv[1]))\n", encoding="utf-8")
    monkeypatch.setattr(rutas, "raiz_datos", lambda: tmp_path)
    assert rutas.ejecutar_interno(["_listo", "3"]) == 3
    assert rutas.ejecutar_interno(["_listo", "0"]) == 0
    assert "herramientas/listo.py" not in sys.argv       # sys.argv restaurado


def test_vigilar_lanza_los_hijos_con_cmd_interno(monkeypatch, tmp_path):
    """Congelado, `vigilar` no puede lanzar `python run.py`: lanza el .exe con `_run`."""
    sys.path.insert(0, str(RAIZ / "herramientas"))
    import vigilar
    monkeypatch.setenv("DEADLOCK_COACH_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", r"C:\app\deadlock-coach.exe")
    monkeypatch.setattr(sys, "platform", "win32")
    lanzados = []

    class Falso:
        pid = 1
        args = []

        def poll(self):
            return None
    monkeypatch.setattr(vigilar.subprocess, "Popen",
                        lambda orden, **kw: lanzados.append((orden, kw)) or Falso())
    monkeypatch.setattr(vigilar, "OVERLAY_LOG", os.devnull)
    monkeypatch.setattr(vigilar, "PID_OVERLAY", os.devnull)
    monkeypatch.setattr(os.path, "exists", lambda r: True)
    vigilar.abrir_overlay([])
    orden, kw = lanzados[0]
    assert orden[:2] == [r"C:\app\deadlock-coach.exe", "_overlay"]
    assert kw["creationflags"] == 0x08000000


# ------------------------------------------------------------------ manifiesto y spec
def test_el_manifiesto_solo_referencia_archivos_que_existen():
    faltan = [o for o in manifiesto.origenes_requeridos() if not os.path.exists(o)]
    assert not faltan, faltan


def test_el_spec_usa_el_manifiesto_y_solo_archivos_del_repo():
    spec = (EMP / "deadlock-coach.spec").read_text(encoding="utf-8")
    ast.parse(spec)                                       # es Python válido
    assert "import manifiesto" in spec
    assert "M.datos_completos()" in spec and "M.hiddenimports(" in spec
    # `--onedir`, no `--onefile` (docs/WINDOWS.md §0.3): los binarios van en COLLECT
    assert "COLLECT(" in spec and "exclude_binaries=True" in spec
    codigo = "\n".join(l for l in spec.splitlines() if not l.lstrip().startswith("#"))
    assert "onefile" not in codigo.lower()
    assert "upx=False" in spec
    # rutas literales del spec: ninguna fuera del manifiesto
    literales = re.findall(r"""["']([\w./\\-]+\.(?:py|json|yaml|npz|md))["']""", spec)
    for lit in literales:
        assert (EMP / lit).exists() or (RAIZ / lit).exists(), lit


def test_los_excludes_piden_lo_que_dice_el_brief():
    for modulo in ("gi", "gtk", "cairo", "tkinter", "pytest", "unittest"):
        assert modulo in manifiesto.EXCLUDES


def test_datos_privados_y_cachés_gigantes_no_viajan():
    origenes = [Path(o).resolve() for o, _ in manifiesto.datos_completos()]
    prohibidos = [RAIZ / "salida", RAIZ / "datos" / "coach.db", RAIZ / ".cuenta",
                  RAIZ / "data" / "api_cache", RAIZ / "data" / "demos_cache",
                  RAIZ / "data" / "archivo", RAIZ / "data" / "iconos",
                  RAIZ / "data" / "replay_cache.json", RAIZ / "capturas", RAIZ / ".git"]
    for o in origenes:
        for p in prohibidos:
            assert o != p and p not in o.parents, (o, p)
    for guion in manifiesto.GUIONES:
        assert guion.endswith(".py")


def _versionados_en_data():
    try:
        r = subprocess.run(["git", "ls-files", "data"], cwd=RAIZ, capture_output=True,
                           text=True, timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return [l[len("data/"):] for l in r.stdout.splitlines()]
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def test_todo_lo_versionado_en_data_esta_decidido():
    """Un archivo nuevo en `data/` obliga a decidir si viaja o no (no se cuela ni se pierde)."""
    versionados = _versionados_en_data()
    if versionados is None:
        pytest.skip("sin git: no se puede listar lo versionado")
    sueltos = set(manifiesto.DATA_ARCHIVOS)
    carpetas = set(manifiesto.DATA_CARPETAS)
    excluidos = set(manifiesto.DATA_EXCLUIDOS)
    sin_decidir = []
    for rel in versionados:
        primero = rel.split("/")[0]
        if rel in sueltos or primero in carpetas or rel in excluidos or primero in excluidos:
            continue
        sin_decidir.append(rel)
    assert not sin_decidir, sin_decidir[:10]
    assert not (sueltos & excluidos) and not (carpetas & excluidos)


def test_los_hiddenimports_cubren_los_modulos_perezosos():
    ocultos = set(manifiesto.hiddenimports())
    for modulo in ("coach.fuentes.captura_windows", "coach.ui.overlay_windows",
                   "coach.ui.overlay_render", "coach.ui.web", "coach.ui.tarjeta",
                   "coach.decision.politica", "coach.rutas", "coach.cli", "mss",
                   "ctypes.wintypes", "sqlite3", "yaml"):
        assert modulo in ocultos, modulo
    # ninguno de GTK, y cada módulo de coach existe
    for m in ocultos:
        if m.startswith("coach."):
            assert (RAIZ / (m.replace(".", "/") + ".py")).is_file(), m
    assert "coach.ui.app" not in ocultos and "coach.fuentes.captura_kwin" not in ocultos


def test_build_py_tiene_alias_sumas_y_nombre_del_zip():
    build = (EMP / "build.py").read_text(encoding="utf-8")
    ast.parse(build)
    assert "abrams-coach.cmd" in build and "deadlock-coach.exe" in build
    assert "SHA256SUMS.txt" in build and manifiesto.NOMBRE_ZIP == "deadlock-coach-windows-x64.zip"
    assert "PROHIBIDOS" in build                          # puerta de privacidad


def test_requirements_windows():
    texto = (RAIZ / "requirements-windows.txt").read_text(encoding="utf-8")
    assert "-r requirements.txt" in texto and "mss>=10.2.0" in texto
    assert re.search(r'^dxcam; platform_system == "Windows"', texto, re.M)


# ------------------------------------------------------------------ instaladores
def _ps(nombre):
    return (EMP / nombre).read_text(encoding="utf-8")


@pytest.mark.parametrize("nombre", ["instalar.ps1", "desinstalar.ps1", "probar_instalacion.ps1"])
def test_los_ps1_son_ascii_y_no_piden_elevacion(nombre):
    """ASCII puro: Windows PowerShell 5.1 lee un .ps1 sin BOM como ANSI y los bytes de «—» o
    «≤» se vuelven comillas tipográficas. Y nada de elevar: ni RunAs ni HKLM."""
    crudo = (EMP / nombre).read_bytes()
    assert all(b < 128 for b in crudo), "caracteres no ASCII en " + nombre
    texto = crudo.decode("ascii")
    assert not re.search(r"-Verb\s+RunAs", texto, re.I)
    assert "HKLM" not in texto and "HKEY_LOCAL_MACHINE" not in texto
    assert not re.search(r"Start-Process[^\n]*-Verb", texto, re.I)


def test_instalar_cumple_el_5d_de_windows_md():
    s = _ps("instalar.ps1")
    for requerido in ("Get-FileHash", "-Algorithm SHA256", "LOCALAPPDATA", "SHA256SUMS.txt",
                      r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Run",
                      "$ZipPath", "$SkipHash", "$Autostart", "esperar", "jugar",
                      "Deadlock Coach.lnk", "0x1A", "'Environment'", "ExpandString",
                      "releases/latest/download", "DeadlockCoach"):
        assert requerido in s, requerido
    # el hash es obligatorio salvo -SkipHash
    assert "throw" in s[s.index("if ($SkipHash)"):s.index("# 3. Descomprimir")]
    # la orden de autoarranque está acotada a 260 caracteres
    assert "260" in s
    # sin duplicar en el PATH: la función existe y se usa
    assert "Add-EntradaPath $antes $app" in s


def test_desinstalar_deja_el_sistema_limpio():
    s = _ps("desinstalar.ps1")
    for requerido in ("Stop-Process", "deadlock-coach", "Remove-ItemProperty",
                      r"HKCU:\Software\Microsoft\Windows\CurrentVersion\Run", "Remove-EntradaPath",
                      "Deadlock Coach.lnk", "$Purgar", "LOCALAPPDATA", "0x1A"):
        assert requerido in s, requerido
    # sin -Purgar se conservan los datos: solo se borra `app`
    assert "Remove-ConReintentos $app" in s


def test_la_prueba_de_instalacion_compara_antes_y_despues():
    s = _ps("probar_instalacion.ps1")
    for requerido in ("--version", "listo --json", "/api/salud", "/api/estado",
                      "desinstalar.ps1", "-Purgar", "PATH de usuario idéntico".replace("é", "e"),
                      "ExigirSinPython", "no escribio dentro de su carpeta"):
        assert requerido in s, requerido


@pytest.mark.skipif(_pwsh() is None, reason="sin PowerShell (pwsh) para analizar los .ps1")
@pytest.mark.parametrize("nombre", ["instalar.ps1", "desinstalar.ps1", "probar_instalacion.ps1"])
def test_los_ps1_se_analizan_sin_errores(nombre):
    orden = [_pwsh(), "-NoProfile", "-NonInteractive", "-Command",
             "$e=$null; [void][System.Management.Automation.Language.Parser]::ParseFile("
             f"'{EMP / nombre}',[ref]$null,[ref]$e); $e | ForEach-Object {{ $_.Message }}; "
             "exit $e.Count"]
    p = subprocess.run(orden, capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1"))
    assert p.returncode == 0, p.stdout + p.stderr


@pytest.mark.skipif(_pwsh() is None, reason="sin PowerShell (pwsh)")
def test_funciones_del_path_y_del_hash_en_powershell():
    guion = (
        f". '{EMP / 'instalar.ps1'}'\n"
        "$r = @{}\n"
        "$r.a = Add-EntradaPath 'C:\\a;C:\\b\\' 'C:\\B'\n"                    # ya estaba
        "$r.b = Add-EntradaPath 'C:\\a' 'C:\\x\\app'\n"                       # se agrega al final
        "$r.c = Remove-EntradaPath 'C:\\a;C:\\X\\APP\\;C:\\b' 'C:\\x\\app'\n"  # solo esa
        "$r.d = Remove-EntradaPath 'C:\\a;C:\\b' 'C:\\x\\app'\n"              # nada que quitar
        "$r.e = Add-EntradaPath '' 'C:\\x\\app'\n"
        "$h = ('a' * 64) + '  otro.zip' + \"`n\" + ('B' * 64) + '  deadlock-coach-windows-x64.zip'\n"
        "$r.f = Get-SumaEsperada $h 'deadlock-coach-windows-x64.zip'\n"
        "$r.g = [string](Get-SumaEsperada $h 'no-esta.zip')\n"
        "$r.h = New-ComandoRun 'C:\\u\\app\\deadlock-coach.exe'\n"
        "$largo = 'C:\\' + ('x' * 300) + '\\deadlock-coach.exe'\n"
        "try { New-ComandoRun $largo; $r.i = 'sin error' } catch { $r.i = 'error' }\n"
        "$r | ConvertTo-Json -Compress\n")
    p = subprocess.run([_pwsh(), "-NoProfile", "-NonInteractive", "-Command", guion],
                       capture_output=True, text=True, timeout=120,
                       env=dict(os.environ, DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1"))
    assert p.returncode == 0, p.stdout + p.stderr
    r = json.loads(p.stdout.strip().splitlines()[-1])
    assert r["a"] == "C:\\a;C:\\b\\"
    assert r["b"] == "C:\\a;C:\\x\\app"
    assert r["c"] == "C:\\a;C:\\b"
    assert r["d"] == "C:\\a;C:\\b"
    assert r["e"] == "C:\\x\\app"
    assert r["f"] == "b" * 64                           # normaliza a minúsculas
    assert r["g"] == ""
    assert r["h"] == '"C:\\u\\app\\deadlock-coach.exe" esperar'
    assert r["i"] == "error"


@pytest.mark.skipif(_pwsh() is None, reason="sin PowerShell (pwsh)")
def test_instalar_rechaza_un_paquete_con_hash_distinto(tmp_path):
    (tmp_path / "paquete.zip").write_bytes(b"no soy un zip")
    (tmp_path / "SHA256SUMS.txt").write_text("a" * 64 + "  paquete.zip\n", encoding="utf-8")
    p = subprocess.run(
        [_pwsh(), "-NoProfile", "-NonInteractive", "-File", str(EMP / "instalar.ps1"),
         "-ZipPath", str(tmp_path / "paquete.zip"), "-Destino", str(tmp_path / "DC")],
        capture_output=True, text=True, timeout=120,
        env=dict(os.environ, DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1"))
    assert p.returncode != 0
    assert "SHA-256 distinto" in p.stdout + p.stderr
    assert not (tmp_path / "DC" / "app").exists()          # no instala nada


@pytest.mark.skipif(_pwsh() is None, reason="sin PowerShell (pwsh)")
def test_instalar_sin_sumas_exige_skiphash(tmp_path):
    (tmp_path / "paquete.zip").write_bytes(b"x")
    p = subprocess.run(
        [_pwsh(), "-NoProfile", "-NonInteractive", "-File", str(EMP / "instalar.ps1"),
         "-ZipPath", str(tmp_path / "paquete.zip"), "-Destino", str(tmp_path / "DC")],
        capture_output=True, text=True, timeout=120,
        env=dict(os.environ, DOTNET_SYSTEM_GLOBALIZATION_INVARIANT="1"))
    assert p.returncode != 0 and "SHA256SUMS.txt" in p.stdout + p.stderr


# ------------------------------------------------------------------ medición de captura (§5-a)
def test_medir_captura_percentiles_y_umbrales():
    sys.path.insert(0, str(RAIZ / "herramientas"))
    import medir_captura_windows as mc
    assert mc.percentil([10, 20, 30, 40, 50], 50) == 30
    assert mc.percentil([], 95) is None
    buenas = [{"ok": True, "ms": 20.0, "huella": str(i)} for i in range(1200)]
    r = mc.resumir(buenas, 1200, 600.0, 6.0)
    assert r["cumple"] and r["repetidos"] == 0 and r["cpu_pct_de_un_nucleo"] == 1.0
    lentas = [{"ok": True, "ms": 200.0, "huella": str(i)} for i in range(1200)]
    assert not mc.resumir(lentas, 1200, 600.0, 6.0)["cumple"]               # p95 > 120 ms
    assert not mc.resumir(buenas[:100], 1200, 600.0, 6.0)["cumple"]         # faltan cuadros
    con_fallo = buenas + [{"ok": False, "error": "x"}]
    assert mc.resumir(con_fallo, 1200, 600.0, 6.0)["fallos"] == 1
    repes = [{"ok": True, "ms": 5.0, "huella": "igual"} for _ in range(11)]
    assert mc.resumir(repes, 11, 5.0, 0.01)["repetidos_pct"] == 100.0


def test_medir_captura_simulado_escribe_jsonl_y_resumen(tmp_path):
    p = _correr(["medir-captura", "--simulado", "--segundos", "1.2", "--hz", "5",
                 "--salida", str(tmp_path / "m")], tmp_path)
    assert p.returncode == 0, p.stderr[-400:]
    jsonl = list((tmp_path / "m").glob("captura-*.jsonl"))
    resumen = list((tmp_path / "m").glob("captura-*-resumen.json"))
    assert len(jsonl) == 1 and len(resumen) == 1
    lineas = [json.loads(l) for l in jsonl[0].read_text(encoding="utf-8").splitlines()]
    assert lineas and all("ms" in l for l in lineas)
    assert json.loads(resumen[0].read_text(encoding="utf-8"))["backend"] == "simulado"


# ------------------------------------------------------------------ release pública (v1.3.0)
def _texto(*partes):
    return (RAIZ.joinpath(*partes)).read_text(encoding="utf-8")


def test_instalador_inno_sin_admin_y_en_la_misma_ruta_que_instalar_ps1():
    ruta = EMP / "instalador.iss"
    assert ruta.exists()
    crudo = ruta.read_bytes()
    assert not crudo.startswith(b"\xef\xbb\xbf")                 # sin BOM
    iss = crudo.decode("ascii")                                  # ASCII puro: ISCC no se confunde
    for requerido in (
        "PrivilegesRequired=lowest", "OutputBaseFilename=DeadlockCoach-Setup-x64",
        "ChangesEnvironment=yes", r"DefaultDirName={localappdata}\DeadlockCoach\app",
        "DisableDirPage=no", "ArchitecturesAllowed=x64compatible",
        "ArchitecturesInstallIn64BitMode=x64compatible", "AppName=Deadlock Coach",
        "AppVersion={#MyAppVersion}", '#define MyAppVersion "1.4.2"',
        "AppPublisherURL=https://github.com/DiegoCraft26/abrams-coach",
        "ShowLanguageDialog=no", "LanguageDetectionMethod=uilanguage",
        r"compiler:Languages\Spanish.isl",
        r"OutputDir=..\..\dist", "Compression=lzma2/normal", "SolidCompression=yes",
        r"LicenseFile=..\..\LICENSE", r"build\pyinstaller\dist\deadlock-coach\*",
        "ignoreversion recursesubdirs createallsubdirs",
        "procedure CurStepChanged", "procedure CurUninstallStepChanged",
        "ssPostInstall", "usPostUninstall", "WizardIsTaskSelected('addtopath')",
        "RegWriteExpandStringValue", "uninsdeletevalue",
    ):
        assert requerido in iss, requerido
    assert "PrivilegesRequired=admin" not in iss and "PrivilegesRequiredOverridesAllowed" not in iss
    # tareas: escritorio y PATH marcados; autoarranque no (solo corre cuando se abre)
    assert re.search(r'Name: "desktopicon";(?![^\n]*unchecked)', iss)
    assert re.search(r'Name: "addtopath";(?![^\n]*unchecked)', iss)
    assert re.search(r'Name: "autostart";[^\n]*unchecked', iss)
    assert 'Parameters: "jugar"' in iss and 'Parameters: "demo"' in iss
    assert "{uninstallexe}" in iss and "esperar" in iss
    assert 'Parameters: "jugar"; Description: "Abrir Deadlock Coach"; Flags: nowait postinstall skipifsilent' in iss
    # misma carpeta que instalar.ps1
    ps1 = (EMP / "instalar.ps1").read_text(encoding="utf-8")
    assert "'app'" in ps1 and "DeadlockCoach" in ps1


def test_instalador_inno_la_version_por_defecto_es_la_del_changelog():
    iss = (EMP / "instalador.iss").read_text(encoding="ascii")
    por_defecto = re.search(r'#define MyAppVersion "([\d.]+)"', iss).group(1)
    assert manifiesto.version_declarada() == "v" + por_defecto


def test_urls_publicas_apuntan_a_main_no_a_master():
    for rel in (("empaquetado", "windows", "instalar.ps1"), ("README.md",), ("README.es.md",),
                ("docs", "PRUEBA-WINDOWS.md"), ("docs", "WINDOWS.md"),
                (".github", "workflows", "windows-build.yml")):
        texto = _texto(*rel)
        assert "abrams-coach/master/" not in texto, rel
    for rel in (("empaquetado", "windows", "instalar.ps1"), ("README.md",), ("README.es.md",)):
        assert ("raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/"
                "windows/instalar.ps1") in _texto(*rel), rel


def test_readme_windows_instalador_y_version():
    for nombre in ("README.md", "README.es.md"):
        texto = _texto(nombre)
        assert "release" in texto and "changelog" in texto.lower()
        assert "### Windows" in texto and "Windows (preview)" not in texto
        assert "releases/latest" in texto and "DeadlockCoach-Setup-x64.exe" in texto
        assert "deadlock-coach-windows-x64.zip" in texto and "SHA256SUMS.txt" in texto
        for orden in ("deadlock-coach demo", "deadlock-coach jugar", "deadlock-coach esperar",
                      "deadlock-coach listo"):
            assert orden in texto, (nombre, orden)


def test_changelog_promueve_v140():
    cl = _texto("CHANGELOG.md")
    assert "## v1.4.2" in cl
    assert "## v1.4.1" in cl
    assert "## v1.3.1 — 2026-12-07" in cl
    assert "## v1.3.0 — 2026-12-07" in cl
    assert "## Sin publicar — Windows fase 3" not in cl
    assert manifiesto.version_declarada() == "v1.4.2"


def test_workflow_windows_build_publica_la_release():
    wf = _texto(".github", "workflows", "windows-build.yml")
    assert "tags: ['v*']" in wf
    assert "branches: [main, master, feat/windows]" in wf
    assert "ISCC" in wf and "instalador.iss" in wf and "choco install innosetup" in wf
    assert "DeadlockCoach-Setup-x64.exe" in wf
    assert "/VERYSILENT" in wf and "/NORESTART" in wf and "/SUPPRESSMSGBOXES" in wf
    assert "unins000.exe" in wf
    assert "[scriptblock]::Create" in wf and "-SinAccesoDirecto" in wf
    assert "-ExigirSinPython" in wf
    assert "publicar:" in wf and "startsWith(github.ref, 'refs/tags/v')" in wf
    assert "gh release" in wf and "--clobber" in wf and "secrets.GITHUB_TOKEN" in wf
    # permisos mínimos: lectura global, escritura solo en `publicar`
    assert re.search(r"^permissions:\n  contents: read\n", wf, re.M)
    cabeza, _, cola = wf.partition("\n  publicar:")
    assert "contents: write" not in cabeza and "contents: write" in cola
    # sube el instalador, el zip, las sumas y los dos .ps1
    for archivo in ("DeadlockCoach-Setup-x64.exe", "deadlock-coach-windows-x64.zip",
                    "SHA256SUMS.txt", "instalar.ps1", "desinstalar.ps1"):
        assert f"dist/{archivo}" in wf, archivo


def test_workflow_es_yaml_valido():
    yaml = pytest.importorskip("yaml")
    doc = yaml.safe_load(_texto(".github", "workflows", "windows-build.yml"))
    assert set(doc["jobs"]) == {"paquete", "publicar"}
    assert doc["jobs"]["paquete"]["runs-on"] == "windows-latest"
    assert doc["jobs"]["publicar"]["needs"] == "paquete"
    assert doc["jobs"]["publicar"]["permissions"] == {"contents": "write"}
    assert doc[True]["push"]["tags"] == ["v*"]               # `on` se lee como True en YAML 1.1


def test_sincronizar_publico_lleva_todo_lo_que_pide_el_paquete():
    sh = _texto("herramientas", "sincronizar_publico.sh")
    assert "capturas empaquetado; do" in sh
    assert "deadlock_coach.py" in sh and "requirements-windows.txt" in sh
    assert "conocimiento" in sh and "heroes_clases.json" in sh and "item-stats.json" in sh
    for excluido in ("api_cache", "demos_cache", "archivo", "iconos", "replay_cache.json"):
        assert excluido in sh
    assert "192" in sh and "exit 1" in sh                    # la puerta de privacidad aborta
    if not sys.platform.startswith("win") and shutil.which("bash"):
        assert subprocess.run(["bash", "-n", str(RAIZ / "herramientas" / "sincronizar_publico.sh")]
                              ).returncode == 0


def test_sincronizar_publico_cubre_los_origenes_del_manifiesto():
    """Todo origen que pide el spec debe estar en lo que el script copia al público."""
    sh = _texto("herramientas", "sincronizar_publico.sh")
    bloque = sh[sh.index("DATA_PUBLICA=("):]
    bloque = bloque[:bloque.index(")")]
    copiados = set(bloque.replace("DATA_PUBLICA=(", "").split())
    for origen, _ in manifiesto.datos_de_data():
        rel = os.path.relpath(origen, RAIZ / "data")
        assert rel in copiados, f"data/{rel} lo pide el paquete y el script no lo sincroniza"
    for rel in ("datos/modelo_v2.json", "datos/corpus.json"):
        assert rel.split("/")[1] in sh


def _sincronizar(tmp_path, preparar=None):
    """Corre el script contra un público de mentira (git init) y devuelve (proceso, ruta)."""
    pub = tmp_path / "pub"
    pub.mkdir()
    subprocess.run(["git", "init", "-q", str(pub)], check=True)
    if preparar:
        preparar(pub)
    entorno = dict(os.environ, ABRAMS_PRIVADO=str(RAIZ), ABRAMS_PUBLICO=str(pub))
    p = subprocess.run(["bash", str(RAIZ / "herramientas" / "sincronizar_publico.sh")],
                       capture_output=True, text=True, env=entorno, timeout=300)
    return p, pub


@pytest.mark.skipif(not shutil.which("rsync") or not shutil.which("git"),
                    reason="necesita rsync y git")
def test_sincronizar_publico_el_arbol_resultante_construye_y_no_filtra(tmp_path):
    p, pub = _sincronizar(tmp_path)
    assert p.returncode == 0, p.stdout[-600:] + p.stderr[-600:]
    assert "puerta de privacidad: ok" in p.stdout
    # lo que exige el spec viaja
    for origen, _ in manifiesto.datos_completos():
        rel = os.path.relpath(origen, RAIZ)
        assert (pub / rel).exists(), rel
    for rel in ("deadlock_coach.py", "requirements-windows.txt",
                "empaquetado/windows/instalador.iss", "data/conocimiento"):
        assert (pub / rel).exists(), rel
    # lo privado no
    for rel in ("data/replay_cache.json", "data/api_cache", "data/demos_cache", "data/archivo",
                "data/iconos", "datos/lab.db", "datos/coach.db", ".cuenta", "grabaciones",
                "salida", "informes"):
        assert not (pub / rel).exists(), rel
    assert sorted(x.name for x in (pub / "datos").iterdir()) == ["corpus.json", "modelo_v2.json"]


@pytest.mark.skipif(not shutil.which("rsync") or not shutil.which("git"),
                    reason="necesita rsync y git")
def test_sincronizar_publico_aborta_si_se_cuela_una_base_de_datos(tmp_path):
    def sucio(pub):
        (pub / "datos").mkdir()
        (pub / "datos" / "otra.db").write_bytes(b"x")
    p, _ = _sincronizar(tmp_path, sucio)
    assert p.returncode == 1
    assert "PRIVACIDAD" in p.stderr and "otra.db" in p.stderr
