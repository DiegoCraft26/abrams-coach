#!/usr/bin/env bash
# medir_fps.sh — benchmark reproducible de Deadlock con MangoHud.
#
# Para qué: Diego siente que el juego "iba mejor antes". Sin números no se decide.
# Esto saca un CSV de frametimes por partida, y otro script compara p50/p95/p99 y
# el 1% low entre dos configuraciones.
#
# Uso:
#   herramientas/medir_fps.sh                 # mide el setup actual (con gamescope)
#   herramientas/medir_fps.sh --directo       # mide SIN gamescope (A/B)
#
# Luego: herramientas/comparar_fps.py  salida/fps/*.csv
#
# NO arranca el coach. Si el coach corre, se para: contamina la medida.
set -uo pipefail
RAIZ="$(cd "$(dirname "$0")/.." && pwd)"
SAL="$RAIZ/salida/fps"; mkdir -p "$SAL"
ETIQUETA="${1:-gamescope}"
CSV="$SAL/mangohud-$(date +%Y%m%d-%H%M%S)-$ETIQUETA.csv"

echo "logueando frametimes en: $CSV"
echo "sale del juego y se cierra la medición."
echo

# MangoHud: log CSV de frametimes, sin overlay visible (no queremos que tape el HUD
# que lee el coach si luego comparas con él).
export MANGOHUD=1
export MANGOHUD_CONFIG="no_display,fps_only,output_folder=$(dirname "$CSV"),autostart_log=1,log_duration=0"

# Arranca el juego por Steam con el wrapper de siempre.
exec steam -applaunch 1422450
