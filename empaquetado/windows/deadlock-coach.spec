# -*- mode: python ; coding: utf-8 -*-
# PyInstaller `--onedir` de Deadlock Coach para Windows (docs/WINDOWS.md §0.3).
#
# Se construye con `python empaquetado/windows/build.py` (que además arma el .zip y las
# sumas SHA-256). La lista de qué entra y qué se queda fuera vive en `manifiesto.py`.
#
# `--onedir` y no `--onefile`: `--onefile` descomprime en una carpeta temporal en cada
# arranque, lo peor para una app que arranca con el juego. Un solo `deadlock-coach.exe`
# (de consola) sirve la CLI y los subcomandos internos (`_run`, `_vigilar`, `_overlay`…):
# los procesos hijos se lanzan sin ventana y la consola propia se oculta (coach/rutas.py).
import os
import sys

sys.path.insert(0, os.path.abspath(SPECPATH))   # SPECPATH: carpeta de este spec
import manifiesto as M  # noqa: E402

RAIZ = M.RAIZ

a = Analysis(
    [M.ruta(M.ENTRADA)],
    pathex=[RAIZ],
    binaries=[],
    datas=M.datos_completos(),
    hiddenimports=M.hiddenimports(M.opcionales_instalados()),
    hookspath=[],
    runtime_hooks=[],
    excludes=list(M.EXCLUDES),
    noarchive=False,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=M.NOMBRE_EXE,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,            # UPX dispara antivirus y SmartScreen sin ganar casi nada
    console=True,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name=M.NOMBRE_EXE,
)
