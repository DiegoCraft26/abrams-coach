#!/usr/bin/env python3
"""Comando único de Deadlock Coach, portable (Linux y Windows).

    python deadlock_coach.py demo        # panel con datos de ejemplo, sin juego
    python deadlock_coach.py jugar       # coach + panel ahora
    python deadlock_coach.py esperar     # arranca solo cuando abres Deadlock
    python deadlock_coach.py listo       # chequeo previo
    python deadlock_coach.py ayuda       # el ciclo de una sesión

La lógica vive en `coach/cli.py`; esto solo la invoca desde la raíz del repo.

Congelado con PyInstaller (`deadlock-coach.exe`) es el mismo punto de entrada: además de
estas órdenes acepta los subcomandos internos (`_run`, `_vigilar`, `_overlay`, `_archivar`,
`_nota`, `_listo`…) con los que el .exe se relanza a sí mismo sin necesitar Python.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from coach import rutas  # noqa: E402
from coach.cli import main  # noqa: E402

rutas.asegurar_salida_estandar()

if __name__ == "__main__":
    sys.exit(main())
