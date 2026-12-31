#!/usr/bin/env bash
# Mantiene el repo público al día con el privado, sin que nadie lo recuerde.
#
# Por qué existe: el 2026-12-31 el público seguía en el último commit del 27 y nadie
# sabía si el privado era más nuevo. `sincronizar_publico.sh` hace la copia filtrada y
# revisa la puerta de privacidad; este script la corre cuando el privado está limpio,
# hace el commit en el público y lo empuja. Un timer de systemd lo llama cada 15 min.
#
# Uso:
#   herramientas/publicar_publico.sh                 # sincroniza y empuja si hay cambios
#   herramientas/publicar_publico.sh --seco          # sólo enseña qué cambiaría
#   herramientas/publicar_publico.sh --forzar        # aunque el privado tenga cambios sin commitear
#   herramientas/publicar_publico.sh --instalar-timer
#   herramientas/publicar_publico.sh --desinstalar-timer
#
# Lo que no hace: tocar el repo privado (no hace commit ni push allí), ni publicar si
# el privado tiene cambios sin commitear (salvo --forzar), ni correr si el público
# tiene cambios locales pendientes. Así un experimento a medias no se asoma al público.
set -uo pipefail

PRIV="${ABRAMS_PRIVADO:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
PUB="${ABRAMS_PUBLICO:-$HOME/Desktop/Chat/abrams-coach-publico}"
RAMA="${ABRAMS_RAMA_PUBLICA:-main}"
SECO=0
FORZAR=0
ACCION="publicar"
for arg in "$@"; do
  case "$arg" in
    --seco) SECO=1 ;;
    --forzar) FORZAR=1 ;;
    --revisar|--dry-run) SECO=1 ;;
    --instalar-timer) ACCION="instalar" ;;
    --desinstalar-timer) ACCION="desinstalar" ;;
    *) echo "argumento desconocido: $arg" >&2; exit 2 ;;
  esac
done

unidad_service() {
  cat <<UNIT
[Unit]
Description=Deadlock Coach: publica el tronco privado en el repo público
After=network-online.target

[Service]
Type=oneshot
WorkingDirectory=$PRIV
ExecStart=/usr/bin/env bash $PRIV/herramientas/publicar_publico.sh
Nice=10
UNIT
}

unidad_timer() {
  cat <<UNIT
[Unit]
Description=Revisa cada 15 min si el repo público de Deadlock Coach necesita sincronizarse

[Timer]
OnBootSec=3min
OnUnitActiveSec=15min
Persistent=true

[Install]
WantedBy=timers.target
UNIT
}

if [ "$ACCION" = "instalar" ]; then
  mkdir -p "$HOME/.config/systemd/user"
  unidad_service > "$HOME/.config/systemd/user/abrams-publicar.service"
  unidad_timer   > "$HOME/.config/systemd/user/abrams-publicar.timer"
  systemctl --user daemon-reload
  systemctl --user enable --now abrams-publicar.timer
  echo "timer instalado: systemctl --user list-timers abrams-publicar.timer"
  echo "  log: journalctl --user -u abrams-publicar.service -n 20"
  exit $?
fi
if [ "$ACCION" = "desinstalar" ]; then
  systemctl --user disable --now abrams-publicar.timer 2>/dev/null || true
  rm -f "$HOME/.config/systemd/user/abrams-publicar.service" \
        "$HOME/.config/systemd/user/abrams-publicar.timer"
  systemctl --user daemon-reload
  echo "timer desinstalado"
  exit 0
fi

# Un solo publicador a la vez (si el timer se traslapa con una corrida a mano).
LOCK="${XDG_RUNTIME_DIR:-/tmp}/abrams-publicar.lock"
exec 9>"$LOCK"
if command -v flock >/dev/null 2>&1; then
  flock -n 9 || { echo "ya hay un publicador corriendo"; exit 0; }
fi

[ -e "$PRIV/.git" ] || { echo "no parece el repo privado: $PRIV" >&2; exit 1; }
[ -d "$PUB/.git" ]   || { echo "no parece el repo público: $PUB" >&2; exit 1; }
# En la copia pública este script existe, pero ahí `PRIV` sería el propio público:
# sincronizar un repo consigo mismo con rsync --delete es una forma de borrarlo. Se corta.
PRIV_REAL="$(cd "$PRIV" && pwd -P)"; PUB_REAL="$(cd "$PUB" && pwd -P)"
if [ "$PRIV_REAL" = "$PUB_REAL" ]; then
  echo "privado y público son el mismo repo ($PRIV_REAL): no hago nada" >&2
  exit 1
fi

echo "== $(date '+%F %T') =="
echo "privado : $PRIV ($(git -C "$PRIV" log -1 --format='%h %ad %s' --date=short 2>/dev/null || echo 'sin commits'))"
echo "público : $PUB ($(git -C "$PUB" log -1 --format='%h %ad %s' --date=short 2>/dev/null || echo 'sin commits'))"

DIRTY_PRIV="$(git -C "$PRIV" status --porcelain --untracked-files=normal 2>/dev/null || true)"
if [ -n "$DIRTY_PRIV" ] && [ "$FORZAR" != 1 ]; then
  echo "el privado tiene cambios sin commitear; no publico nada:"
  echo "$DIRTY_PRIV" | sed 's/^/  /' | head -20
  exit 0
fi
DIRTY_PUB="$(git -C "$PUB" status --porcelain --untracked-files=normal 2>/dev/null || true)"
if [ -n "$DIRTY_PUB" ] && [ "$FORZAR" != 1 ]; then
  echo "el público tiene cambios locales sin commitear; no lo toco:"
  echo "$DIRTY_PUB" | sed 's/^/  /' | head -20
  exit 1
fi

ARGS=()
[ "$SECO" = 1 ] && ARGS+=(--dry-run)
ABRAMS_PRIVADO="$PRIV" ABRAMS_PUBLICO="$PUB" \
  bash "$PRIV/herramientas/sincronizar_publico.sh" "${ARGS[@]}"
RC=$?
if [ "$RC" -ne 0 ]; then
  echo "la sincronización falló; restauro el público al último commit (estaba limpio)" >&2
  git -C "$PUB" reset --hard -q HEAD || true
  git -C "$PUB" clean -fdq || true
  exit "$RC"
fi

if [ "$SECO" = 1 ]; then
  echo "--seco: no se hizo commit ni push"
  exit 0
fi

# Si una corrida anterior commiteó y falló el push, el árbol está limpio pero HEAD va
# delante del remoto. Se reintenta el push antes de decir «al día».
git -C "$PUB" fetch -q origin "$RAMA" 2>/dev/null || true
if git -C "$PUB" rev-parse --verify "refs/remotes/origin/$RAMA" >/dev/null 2>&1; then
  ADELANTE="$(git -C "$PUB" rev-list --count "origin/$RAMA..HEAD" 2>/dev/null || echo 1)"
else
  ADELANTE=1
fi
if [ -z "$(git -C "$PUB" status --porcelain --untracked-files=normal)" ]; then
  if [ "${ADELANTE:-0}" -gt 0 ]; then
    if git -C "$PUB" push origin "$RAMA"; then
      echo "reintento de push: publicado $(git -C "$PUB" log -1 --format='%h %s')"
      exit 0
    fi
    echo "FALLA el reintento de push del público" >&2
    exit 1
  fi
  echo "el público ya está al día"
  exit 0
fi

ASUNTO="$(git -C "$PRIV" log -1 --format=%s 2>/dev/null || echo 'Sincroniza con el privado')"
SHA_PRIV="$(git -C "$PRIV" rev-parse --short HEAD 2>/dev/null || echo '?')"
git -C "$PUB" add -A
git -C "$PUB" commit -q -m "Sincroniza con privado: $ASUNTO" \
  -m "Privado: $SHA_PRIV. Copia filtrada con herramientas/sincronizar_publico.sh."
if ! git -C "$PUB" push origin "$RAMA"; then
  echo "FALLA el push del público; el commit local '$ASUNTO' quedó hecho" >&2
  exit 1
fi
echo "publicado: $(git -C "$PUB" log -1 --format='%h %s') -> origin/$RAMA"
