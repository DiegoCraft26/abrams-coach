#!/usr/bin/env python3
"""Construye `dist/deadlock-coach-windows-x64.zip` (PyInstaller `--onedir`) y lo prueba.

    python empaquetado/windows/build.py              # construye, empaqueta y prueba
    python empaquetado/windows/build.py --sin-prueba # solo construye

Qué deja en `dist/`:

- `deadlock-coach-windows-x64.zip`: la carpeta del programa (`deadlock-coach.exe`,
  `_internal/`, `abrams-coach.cmd`, `desinstalar.ps1`, `LICENSE`, `NOTICE` y un
  `SHA256SUMS.txt` con la suma de cada archivo del paquete);
- `SHA256SUMS.txt`: la suma del .zip, en el formato de `sha256sum` (`<hash>  <archivo>`),
  que `instalar.ps1` compara con `Get-FileHash` antes de descomprimir.

Se puede correr también en Linux (genera un binario Linux con el mismo spec): sirve para
probar el congelado sin Windows. El nombre del .zip es el mismo; solo el de Windows se
publica. Requiere `pip install pyinstaller` y las dependencias de `requirements.txt`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import zipfile

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
import manifiesto as M  # noqa: E402

RAIZ = M.RAIZ
DIST = os.path.join(RAIZ, "dist")
TRABAJO = os.path.join(RAIZ, "build", "pyinstaller")
SPEC = os.path.join(AQUI, "deadlock-coach.spec")
PAQUETE = os.path.join(TRABAJO, "dist", M.NOMBRE_EXE)   # carpeta que sale de COLLECT
WINDOWS = sys.platform.startswith("win")
EXE = M.NOMBRE_EXE + (".exe" if WINDOWS else "")

#: Lo que no puede aparecer jamás dentro del paquete (misma puerta que `empaquetar.sh`).
PROHIBIDOS = (".cuenta", "coach.db", "lab.db", ".git", "salida", "api_cache", "demos_cache",
              "replay_cache.json")
ALIAS_CMD = '@echo off\r\n"%~dp0deadlock-coach.exe" %*\r\n'


def sha256(ruta: str) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


def archivos(carpeta: str) -> list[str]:
    """Rutas relativas (con `/`) de todos los archivos, ordenadas."""
    salida = []
    for base, subs, ficheros in os.walk(carpeta):
        subs.sort()
        for f in sorted(ficheros):
            salida.append(os.path.relpath(os.path.join(base, f), carpeta).replace(os.sep, "/"))
    return sorted(salida)


def construir() -> None:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        sys.exit("falta PyInstaller: python -m pip install pyinstaller")
    shutil.rmtree(TRABAJO, ignore_errors=True)
    orden = [sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean",
             "--distpath", os.path.join(TRABAJO, "dist"),
             "--workpath", os.path.join(TRABAJO, "work"), SPEC]
    print("PyInstaller:", " ".join(orden[2:]))
    subprocess.run(orden, cwd=RAIZ, check=True)
    if not os.path.isfile(os.path.join(PAQUETE, EXE)):
        sys.exit(f"PyInstaller no dejó {EXE} en {PAQUETE}")


def preparar_paquete() -> None:
    """Alias, licencias junto al .exe y puerta de privacidad."""
    with open(os.path.join(PAQUETE, "abrams-coach.cmd"), "w", encoding="ascii",
              newline="") as f:
        f.write(ALIAS_CMD)
    for nombre in M.ARCHIVOS_RAIZ_ZIP:
        shutil.copy2(os.path.join(RAIZ, nombre), os.path.join(PAQUETE, nombre))
    # El desinstalador viaja con el programa: se puede quitar sin red ni repositorio.
    for nombre in M.SCRIPTS_EN_ZIP:
        shutil.copy2(os.path.join(AQUI, nombre), os.path.join(PAQUETE, nombre))
    malos = [r for r in archivos(PAQUETE)
             if any(p in r.split("/") or r.endswith("/" + p) or r == p for p in PROHIBIDOS)]
    if malos:
        sys.exit("el paquete trae archivos que no deben salir:\n  " + "\n  ".join(malos[:10]))
    sumas = []
    for rel in archivos(PAQUETE):
        if rel == "SHA256SUMS.txt":
            continue
        sumas.append(f"{sha256(os.path.join(PAQUETE, *rel.split('/')))}  {rel}")
    with open(os.path.join(PAQUETE, "SHA256SUMS.txt"), "w", encoding="utf-8",
              newline="\n") as f:
        f.write("\n".join(sumas) + "\n")


def comprimir() -> str:
    os.makedirs(DIST, exist_ok=True)
    destino = os.path.join(DIST, M.NOMBRE_ZIP)
    if os.path.exists(destino):
        os.remove(destino)
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for rel in archivos(PAQUETE):
            info = zipfile.ZipInfo(rel, date_time=(2026, 1, 1, 0, 0, 0))
            modo = os.stat(os.path.join(PAQUETE, *rel.split("/"))).st_mode
            info.external_attr = (stat.S_IMODE(modo) | stat.S_IFREG) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with open(os.path.join(PAQUETE, *rel.split("/")), "rb") as f:
                z.writestr(info, f.read())
    with open(os.path.join(DIST, "SHA256SUMS.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(f"{sha256(destino)}  {M.NOMBRE_ZIP}\n")
    return destino


def _correr(exe: str, *args, entorno=None, timeout=120):
    return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout,
                          env=entorno)


def probar(zip_ruta: str) -> None:
    """Descomprime en un directorio limpio y arranca el .exe: versión, `listo` y `_run`."""
    with tempfile.TemporaryDirectory(prefix="dlc-prueba-") as tmp:
        app = os.path.join(tmp, "app")
        with zipfile.ZipFile(zip_ruta) as z:
            z.extractall(app)
            for info in z.infolist():
                modo = (info.external_attr >> 16) & 0o777
                if modo:
                    os.chmod(os.path.join(app, info.filename), modo)
        exe = os.path.join(app, EXE)
        entorno = dict(os.environ, DEADLOCK_COACH_HOME=os.path.join(tmp, "usuario"),
                       PYTHONUTF8="1")
        entorno.pop("PYTHONPATH", None)
        for var in ("PYTHONHOME",):
            entorno.pop(var, None)
        v = _correr(exe, "--version", entorno=entorno)
        assert v.returncode == 0 and "Deadlock Coach" in v.stdout, (v.stdout, v.stderr[-400:])
        print("  --version:", v.stdout.strip())
        listo = _correr(exe, "listo", "--json", entorno=entorno)
        json.loads(listo.stdout)                       # JSON válido aunque algo "falte"
        print("  listo --json: JSON válido (código", listo.returncode, ")")
        import socket
        import time
        import urllib.request
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            puerto = s.getsockname()[1]
        proc = subprocess.Popen([exe, "_run", "--fuente", "simulado", "--puerto", str(puerto)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                env=entorno)
        try:
            fin = time.time() + 60
            estado = None
            while time.time() < fin and estado is None:
                if proc.poll() is not None:
                    raise AssertionError("`_run` terminó: " + (proc.stderr.read() or "")[-600:])
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{puerto}/api/estado",
                                                timeout=3) as r:
                        doc = json.loads(r.read())
                        if doc.get("recomendaciones"):
                            estado = doc
                except Exception:                                  # noqa: BLE001
                    time.sleep(0.5)
            assert estado, "/api/estado no devolvió recomendaciones"
            print("  _run simulado: /api/estado con", len(estado["recomendaciones"]),
                  "recomendaciones")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--sin-prueba", action="store_true", help="no arranca el paquete al final")
    ap.add_argument("--reusar", action="store_true",
                    help="no vuelve a correr PyInstaller (usa build/pyinstaller)")
    a = ap.parse_args(argv)
    print(f"Deadlock Coach {M.version_declarada()} · {sys.platform} · Python "
          f"{sys.version.split()[0]}")
    if not a.reusar:
        construir()
    preparar_paquete()
    destino = comprimir()
    print(f"  {destino} ({os.path.getsize(destino) / 1e6:.1f} MB)")
    print(f"  SHA256SUMS.txt: {open(os.path.join(DIST, 'SHA256SUMS.txt')).read().strip()}")
    if not a.sin_prueba:
        probar(destino)
    print("listo")
    return 0


if __name__ == "__main__":
    sys.exit(main())
