#!/usr/bin/env bash
# Botón «Deadlock Coach (esperar)»: abre una consola y se queda en modo espera.
#
# Qué hace: `abrams-coach esperar --una-vez`. No abre nada hasta que Deadlock
# aparece en la lista de procesos; al cerrar Deadlock cierra el coach, archiva la
# partida y sale — la consola se cierra sola.
#
# Por qué este script y no `konsole -e ...` en el .desktop: el Exec de un .desktop
# parte las comillas de forma distinta en cada escritorio. Aquí no hay comillas
# anidadas y siempre se puede ejecutar a mano para ver qué falla.
#
# Si el vigilante sale al instante (ya hay otro corriendo, o falla), la ventana se
# queda abierta con el motivo: antes se cerraba en un parpadeo y no se leía nada.
set -uo pipefail

BASE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"
LOG=/tmp/abrams-vigilar.log

inicio=$(date +%s)
"$BASE/herramientas/cli.sh" esperar --una-vez
rc=$?
dur=$(( $(date +%s) - inicio ))

if [ "$rc" -ne 0 ] || [ "$dur" -lt 5 ]; then
  echo
  echo "──────────────────────────────────────────────"
  if [ "$rc" -ne 0 ]; then
    echo "El vigilante salió con código $rc."
  else
    echo "El vigilante salió al instante (${dur}s): probablemente ya había otro"
    echo "corriendo o no encontró la raíz del repo."
  fi
  echo "Últimas líneas de $LOG:"
  tail -n 12 "$LOG" 2>/dev/null || echo "  (sin log)"
  echo "──────────────────────────────────────────────"
  read -r -p "Enter para cerrar " _
fi
exit "$rc"
