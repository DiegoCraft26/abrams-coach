#!/usr/bin/env bash
# Instalador para cualquier sistema: elige Linux o macOS y delega.
#
#   Linux:  empaquetado/linux/instalar.sh   (comprueba dependencias y crea `abrams-coach`)
#   macOS:  empaquetado/macos/instalar.sh    (crea un venv, instala y crea `deadlock-coach`)
#   Windows: empaquetado/windows/instalar.ps1 (una línea en PowerShell)
#
# Este archivo se queda en bash 3.2 (macOS) a propósito: no usa arrays asociativos ni
# `${x,,}`, que solo existen en bash 4.
set -u
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SISTEMA="$(uname -s 2>/dev/null || echo desconocido)"
case "$SISTEMA" in
  Linux)
    exec bash "$DIR/empaquetado/linux/instalar.sh" "$@"
    ;;
  Darwin)
    exec bash "$DIR/empaquetado/macos/instalar.sh" "$@"
    ;;
  MINGW*|MSYS*|CYGWIN*)
    echo "En Windows usa el instalador de PowerShell:"
    echo "  empaquetado/windows/instalar.ps1"
    exit 1
    ;;
  *)
    echo "Sistema no reconocido: $SISTEMA"
    echo "Linux/macOS: ./instalar.sh · Windows: empaquetado/windows/instalar.ps1"
    exit 1
    ;;
esac
