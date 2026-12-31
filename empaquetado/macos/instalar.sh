#!/bin/bash
# Instala Deadlock Coach en macOS (bash 3.2 compatible: el macOS moderno trae bash 3.2).
#
# Por qué no usa GTK aquí: el panel web es el mismo producto, corre en cualquier navegador
# y no necesita PyGObject. La captura usa `mss` o `screencapture` (viene con macOS); el
# HUD en vivo necesita permiso de Grabación de pantalla (Ajustes → Privacidad y
# seguridad → Grabación de pantalla).
#
# Uso desde el repo:      ./empaquetado/macos/instalar.sh
# Uso remoto (una línea): curl -fsSL https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/instalar-remoto.sh | bash
set -u

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DEST_BIN="${HOME}/.local/bin"
VENV="$BASE/.venv"
PY=""

echo "Deadlock Coach · instalador macOS"
echo "repo: $BASE"

sin_tty=0
[ -t 0 ] || sin_tty=1

# ---------------------------------------------------------------- Python
buscar_python() {
  for c in python3.13 python3.12 python3; do
    ruta="$(command -v "$c" 2>/dev/null || true)"
    if [ -n "$ruta" ] && "$ruta" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      PY="$ruta"
      return 0
    fi
  done
  return 1
}

if ! buscar_python; then
  echo "  falta Python 3.12 o más."
  if command -v brew >/dev/null 2>&1; then
    echo "  instalando python@3.12 con Homebrew…"
    brew install python@3.12 || true
    BREW_PY="$(brew --prefix python@3.12 2>/dev/null || true)/bin/python3.12"
    if [ -x "$BREW_PY" ]; then
      PY="$BREW_PY"
    else
      buscar_python || true
    fi
  else
    echo "  instala Homebrew (https://brew.sh) y luego: brew install python@3.12 tesseract"
    echo "  o instala Python 3.12 desde https://www.python.org/downloads/macos/"
    exit 1
  fi
fi
if [ -z "$PY" ]; then
  echo "  no encontré Python 3.12 tras intentarlo; salgo sin tocar nada."
  exit 1
fi
echo "  python: $PY ($("$PY" --version 2>&1))"

# ---------------------------------------------------------------- tesseract (opcional)
if ! command -v tesseract >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    echo "  instalando tesseract (OCR del HUD) con Homebrew…"
    brew install tesseract || true
  fi
  if ! command -v tesseract >/dev/null 2>&1; then
    echo "  aviso: tesseract no está; el coach funciona por broadcast/visión, pero el HUD"
    echo "         por OCR (modo sin TV) lo necesita: brew install tesseract"
  fi
fi

# ---------------------------------------------------------------- entorno virtual
if [ ! -x "$VENV/bin/python" ]; then
  echo "  creando entorno virtual en $VENV"
  "$PY" -m venv "$VENV" || {
    echo "  no pude crear el venv; prueba: brew install python@3.12"
    exit 1
  }
fi
"$VENV/bin/python" -m pip install --upgrade pip >/dev/null 2>&1 || true
echo "  instalando dependencias de Python (Pillow, numpy, PyYAML, mss)…"
if ! "$VENV/bin/python" -m pip install -r "$BASE/requirements.txt" 'mss>=10.2.0'; then
  echo "  falló pip; revisa la conexión o ejecuta a mano:"
  echo "    $VENV/bin/python -m pip install -r $BASE/requirements.txt 'mss>=10.2.0'"
  exit 1
fi

# ---------------------------------------------------------------- comandos
mkdir -p "$DEST_BIN"
cat > "$DEST_BIN/deadlock-coach" <<EOF
#!/bin/bash
exec "$VENV/bin/python" "$BASE/deadlock_coach.py" "\$@"
EOF
chmod +x "$DEST_BIN/deadlock-coach"
ln -sfn "deadlock-coach" "$DEST_BIN/abrams-coach"

# ---------------------------------------------------------------- prueba mínima
echo "  probando el comando…"
if ! "$DEST_BIN/deadlock-coach" version; then
  echo "  el comando se creó pero no respondió; revisa el error de arriba."
  exit 1
fi

echo
echo "Listo. Prueba:"
echo "  deadlock-coach demo        # panel de ejemplo en el navegador"
echo "  deadlock-coach jugar       # coach + panel para una partida"
echo "  deadlock-coach listo       # chequeo previo (incluye captura y permisos)"
echo
echo "Si deadlock-coach no está en el PATH, añade a ~/.zshrc:"
echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
echo
echo "macOS: la primera vez que lea la pantalla pide permiso en"
echo "  Ajustes → Privacidad y seguridad → Grabación de pantalla"
echo "  (actívalo para la Terminal o para el Python del venv y reinicia la Terminal)."
echo "El overlay flotante no existe en macOS: se usa el panel web en el segundo monitor."
