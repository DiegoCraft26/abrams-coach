#!/usr/bin/env bash
# Comprueba dependencias y deja el comando `abrams-coach` en el PATH del usuario.
# Si faltan paquetes del sistema y hay terminal, ofrece ejecutar el comando de tu
# distro (con sudo, previa confirmación). Sin terminal no instala nada.
set -uo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DESTINO="${XDG_BIN_HOME:-$HOME/.local/bin}"
FALTAN=()
OPCIONALES=()

ok()   { printf '  \033[32mok\033[0m   %s\n' "$1"; }
falta(){ printf '  \033[31mfalta\033[0m %s\n' "$1"; FALTAN+=("$2"); }
opcional(){ printf '  \033[33mopcional\033[0m %s\n' "$1"; OPCIONALES+=("$2"); }

echo "Deadlock Coach · comprobación del entorno"

if command -v python3 >/dev/null; then
  ver=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
  if python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
    ok "python3 $ver"
  else
    falta "python3 $ver (hace falta 3.11 o más)" "python3"
  fi
else
  falta "python3" "python3"
fi

python3 -c "import gi" 2>/dev/null && ok "PyGObject (gtk4)" || opcional "PyGObject (sin él se usa el panel web)" "python-gobject"
python3 -c "
import gi; gi.require_version('Gtk','4.0')
from gi.repository import Gtk" 2>/dev/null && ok "GTK 4" || opcional "GTK 4 (sin él se usa el panel web)" "gtk4"
python3 -c "import PIL" 2>/dev/null && ok "Pillow" || falta "Pillow" "python-pillow"
python3 -c "import numpy" 2>/dev/null && ok "NumPy" || falta "NumPy" "python-numpy"
python3 -c "import yaml" 2>/dev/null && ok "PyYAML" || falta "PyYAML" "python-yaml"

command -v tesseract >/dev/null && ok "tesseract $(tesseract --version 2>&1 | head -1 | awk '{print $2}')" \
  || falta "tesseract" "tesseract"
if command -v grim >/dev/null || command -v gnome-screenshot >/dev/null || command -v spectacle >/dev/null; then
  ok "captura ($(command -v grim >/dev/null && echo grim || (command -v gnome-screenshot >/dev/null && echo gnome-screenshot || echo spectacle)))"
elif python3 -c "import mss" 2>/dev/null; then
  ok "captura mss (X11)"
else
  falta "captura: grim (Sway/Hyprland), gnome-screenshot (GNOME), spectacle (KDE) o mss" "grim"
fi
command -v sqlite3    >/dev/null && ok "sqlite3"   || falta "sqlite3" "sqlite"

echo
if [ ${#FALTAN[@]} -gt 0 ]; then
  echo "Faltan ${#FALTAN[@]} piezas."
  CMD=""
  if command -v pacman >/dev/null; then
    CMD="sudo pacman -S --needed ${FALTAN[*]}"
  elif command -v apt >/dev/null; then
    # Traduce los nombres de Arch a los de Debian/Ubuntu.
    declare -A EQUIV=(
      [python3]=python3 [python-gobject]=python3-gi [gtk4]=gir1.2-gtk-4.0
      [python-pillow]=python3-pil [python-numpy]=python3-numpy [python-yaml]=python3-yaml
    )
    apt=(); for paquete in "${FALTAN[@]}"; do apt+=("${EQUIV[$paquete]:-$paquete}"); done
    CMD="sudo apt install ${apt[*]}"
  elif command -v dnf >/dev/null; then
    CMD="sudo dnf install ${FALTAN[*]}"
  else
    echo "  instala: ${FALTAN[*]}"
  fi
  if [ -n "$CMD" ]; then
    echo "  $CMD"
    if [ -t 0 ]; then
      read -r -p "¿Ejecuto ese comando por ti? [s/N]: " hacer
      if [ "${hacer,,}" = "s" ] || [ "${hacer,,}" = "si" ] || [ "${hacer,,}" = "sí" ]; then
        eval "$CMD" || echo "  no se pudieron instalar del todo; revisa el error de arriba"
      fi
    fi
  fi
  echo
  echo "El comando se instala igual; el panel arrancará cuando estén las piezas."
fi
if [ ${#OPCIONALES[@]} -gt 0 ]; then
  echo "Opcional (panel nativo GTK; si no está, se abre el panel web): ${OPCIONALES[*]}"
fi

# Cuenta de Steam opcional: sin ella el modo vivo usa el id de partida del HUD.
if [ ! -f "$BASE/.cuenta" ] && [ -t 0 ]; then
  echo
  read -r -p "SteamID64 para el modo vivo (Enter para omitir, se guarda en .cuenta): " cuenta
  if [ -n "$cuenta" ]; then
    printf '%s\n' "$cuenta" > "$BASE/.cuenta"
    chmod 600 "$BASE/.cuenta"
    echo "  guardada en .cuenta (ignorada por git)"
  fi
fi

mkdir -p "$DESTINO"
ln -sfn "$BASE/herramientas/cli.sh" "$DESTINO/abrams-coach"

# Entrada de menú. El `Exec` apunta al symlink de `~/.local/bin`, no a la carpeta
# desde donde se corrió el instalador: el 2026-11-18 el menú llamaba a
# `/tmp/pkgtest/abrams-coach-v0.9-.../cli.sh`, un directorio de pruebas, y abría la
# versión vieja sin que nada lo dijera.
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/abrams-coach.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Deadlock Coach
Comment=Panel de decisiones para Deadlock
Exec=$DESTINO/abrams-coach jugar
Icon=applications-games
Terminal=false
Categories=Game;
DESKTOP
echo "  menú   Deadlock Coach (atajo global: Ajustes → Atajos → «abrams-coach jugar»)"
echo "         (atajo global: Ajustes → Atajos → comando «abrams-coach jugar»)"

# Arranque automático opcional: al iniciar sesión queda esperando a Deadlock.
if [ -t 0 ]; then
  echo
  read -r -p "¿Abrir el panel solo cuando abras Deadlock? [s/N]: " auto
  if [ "${auto,,}" = "s" ] || [ "${auto,,}" = "si" ] || [ "${auto,,}" = "sí" ]; then
    # Servicio de usuario en vez de autostart de escritorio: si el vigilante se cae,
    # systemd lo vuelve a levantar. Un .desktop solo arranca una vez al entrar.
    mkdir -p "$HOME/.config/systemd/user"
    cat > "$HOME/.config/systemd/user/abrams-coach-esperar.service" <<UNIT
[Unit]
Description=Deadlock Coach en espera (arranca al abrir Deadlock)
After=graphical-session.target

[Service]
Type=simple
WorkingDirectory=$BASE
ExecStart=$BASE/herramientas/cli.sh esperar
Restart=always
RestartSec=10
TimeoutStopSec=15

[Install]
WantedBy=default.target
UNIT
    systemctl --user daemon-reload
    systemctl --user enable --now abrams-coach-esperar.service
    # El autostart viejo duplicaría el vigilante: se aparta, no se borra.
    if [ -f "$HOME/.config/autostart/abrams-coach-esperar.desktop" ]; then
      mv "$HOME/.config/autostart/abrams-coach-esperar.desktop" \
         "$HOME/.config/autostart/abrams-coach-esperar.desktop.bak"
      echo "  apartado  ~/.config/autostart/abrams-coach-esperar.desktop.bak"
    fi
    echo "  listo  se abrirá solo al jugar (deshacer: systemctl --user disable --now abrams-coach-esperar)"
  fi
fi
chmod +x "$BASE/herramientas/cli.sh" "$BASE/herramientas/partida.sh" 2>/dev/null

case ":$PATH:" in
  *":$DESTINO:"*) echo "Listo. Prueba: abrams-coach estado" ;;
  *) echo "Añade $DESTINO al PATH y prueba: abrams-coach estado" ;;
esac
