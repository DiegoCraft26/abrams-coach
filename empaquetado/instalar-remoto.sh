#!/usr/bin/env bash
# Instalador de una línea para Linux y macOS: baja el repo público y llama al instalador
# de su sistema. No usa bash 4 (macOS trae 3.2).
#
#   Linux/macOS:
#     curl -fsSL https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/instalar-remoto.sh | bash
#
# Variables:
#   DEADLOCK_COACH_HOME   carpeta de instalación (defecto ~/.local/share/deadlock-coach)
#   ABRAMS_REMOTO_REF     rama o etiqueta (defecto main; para releases: v1.4.0)
#   ABRAMS_REMOTO_SHA256  si se da, el tarball debe tener esa suma antes de extraerlo
#   ABRAMS_SIN_TTY=1      no abrir /dev/tty (pruebas/CI): el instalador no pregunta nada
set -eu

DEST="${DEADLOCK_COACH_HOME:-$HOME/.local/share/deadlock-coach}"
REF="${ABRAMS_REMOTO_REF:-main}"
REPO="https://github.com/DiegoCraft26/abrams-coach.git"
TARBALL="https://github.com/DiegoCraft26/abrams-coach/archive/${REF}.tar.gz"

# Un `rm -rf "$DEST"` con DEADLOCK_COACH_HOME=$HOME borraría el home entero. Se rechaza
# cualquier destino que sea la raíz, el home o un directorio existente que no parezca el
# proyecto; así un typo no destruye datos.
DEST="${DEST%/}"
case "$DEST" in
  ""|"/"|"$HOME"|"$HOME/."|"$HOME/..")
    echo "destino peligroso para el instalador: '$DEST'; usa una subcarpeta como ~/.local/share/deadlock-coach" >&2
    exit 1
    ;;
esac
if [ -e "$DEST" ]; then
  if [ ! -d "$DEST/.git" ] && [ ! -f "$DEST/empaquetado/instalar-remoto.sh" ] && [ ! -f "$DEST/run.py" ]; then
    echo "el destino '$DEST' ya existe y no parece Deadlock Coach; no lo borro. Elige otra carpeta o bórrala tú." >&2
    exit 1
  fi
fi

echo "Deadlock Coach · instalador remoto ($REF)"
echo "destino: $DEST"

if [ -d "$DEST/.git" ] && command -v git >/dev/null 2>&1; then
  echo "  actualizando el repo existente…"
  git -C "$DEST" fetch --depth 1 origin "$REF" 2>/dev/null || true
  git -C "$DEST" checkout -q FETCH_HEAD 2>/dev/null || git -C "$DEST" pull --ff-only 2>/dev/null || true
elif command -v git >/dev/null 2>&1; then
  echo "  clonando $REPO…"
  rm -rf "$DEST"
  mkdir -p "$(dirname "$DEST")"
  git clone --depth 1 --branch "$REF" "$REPO" "$DEST"
else
  echo "  bajando $TARBALL…"
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT
  curl -fsSL "$TARBALL" -o "$TMP/repo.tar.gz"
  if [ -n "${ABRAMS_REMOTO_SHA256:-}" ]; then
    if command -v sha256sum >/dev/null 2>&1; then
      ACTUAL="$(sha256sum "$TMP/repo.tar.gz" | awk '{print $1}')"
    else
      ACTUAL="$(shasum -a 256 "$TMP/repo.tar.gz" | awk '{print $1}')"
    fi
    if [ "$ACTUAL" != "$ABRAMS_REMOTO_SHA256" ]; then
      echo "FALLA: el SHA-256 del tarball no coincide (esperado $ABRAMS_REMOTO_SHA256, recibido $ACTUAL); no extraigo nada." >&2
      exit 1
    fi
    echo "  suma SHA-256 verificada"
  fi
  rm -rf "$DEST"
  mkdir -p "$DEST"
  tar xzf "$TMP/repo.tar.gz" -C "$DEST" --strip-components=1
fi

SISTEMA="$(uname -s 2>/dev/null || echo desconocido)"
case "$SISTEMA" in
  Linux)
    GIST="$DEST/empaquetado/linux/instalar.sh"
    ;;
  Darwin)
    GIST="$DEST/empaquetado/macos/instalar.sh"
    ;;
  *)
    echo "Sistema no soportado por este instalador: $SISTEMA"
    echo "Windows: empaquetado/windows/instalar.ps1"
    exit 1
    ;;
esac

# El usuario acaba de correr `curl | bash`: stdin es el pipe, no su terminal. El
# instalador sí quiere preguntar (paquetes de la distro, SteamID opcional), así que se
# reabre /dev/tty cuando existe. En CI/pruebas sin terminal se pasa a stdin vacío.
if [ "${ABRAMS_SIN_TTY:-0}" != "1" ] && (exec </dev/tty) 2>/dev/null; then
  exec bash "$GIST" "$@" </dev/tty
fi
exec bash "$GIST" "$@" </dev/null
