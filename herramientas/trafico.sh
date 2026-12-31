#!/usr/bin/env bash
# Guarda un corte diario del tráfico del repo público y lo resume en una línea.
#
# Por qué existe: la API de tráfico de GitHub solo conserva 14 días. Si no se guarda un
# corte, la campaña de promoción se mide a ciegas y no se sabe qué canal trajo gente.
# No publica nada ni gasta cuota de modelos: solo llama a `gh api` con la sesión de Diego.
#
# Uso:
#   herramientas/trafico.sh              # guarda en ~/.local/state/abrams-trafico/
#   herramientas/trafico.sh --texto      # solo resume, sin tocar archivos
#   ABRAMS_REPO=DiegoCraft26/abrams-coach herramientas/trafico.sh
set -uo pipefail

REPO="${ABRAMS_REPO:-DiegoCraft26/abrams-coach}"
DIR="${ABRAMS_TRAFICO_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/abrams-trafico}"
DIA="$(date +%F)"
SOLO_TEXTO=0
[ "${1:-}" = "--texto" ] && SOLO_TEXTO=1
mkdir -p "$DIR"

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

fallo=0
for clave in views clones; do
  if gh api "repos/$REPO/traffic/$clave" > "$tmp/$clave.json" 2> "$tmp/$clave.err"; then
    :
  else
    fallo=1
  fi
done
for clave in referrers paths; do
  gh api "repos/$REPO/traffic/popular/$clave" > "$tmp/$clave.json" 2>/dev/null || true
done
gh api "repos/$REPO" > "$tmp/repo.json" 2>/dev/null || true
gh issue list -R "$REPO" --state open --limit 100 --json number,title,labels \
  > "$tmp/issues.json" 2>/dev/null || echo '[]' > "$tmp/issues.json"
gh pr list -R "$REPO" --state open --limit 100 --json number,title \
  > "$tmp/prs.json" 2>/dev/null || echo '[]' > "$tmp/prs.json"

if [ "$SOLO_TEXTO" = 0 ]; then
  for clave in views clones referrers paths repo issues prs; do
    [ -s "$tmp/$clave.json" ] && cp "$tmp/$clave.json" "$DIR/$DIA-$clave.json"
  done
fi

python3 - "$tmp" "$DIA" "$REPO" "$SOLO_TEXTO" "$DIR" <<'PY'
import csv
import json
import os
import sys

tmp, dia, repo, solo_texto, directorio = sys.argv[1:6]


def leer(nombre, defecto):
    try:
        with open(os.path.join(tmp, nombre + ".json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


views = leer("views", {})
clones = leer("clones", {})
repo_dato = leer("repo", {})
issues = leer("issues", [])
prs = leer("prs", [])
referrers = leer("referrers", [])
vh = views.get("uniques", 0)
ch = clones.get("uniques", 0)
print(f"Tráfico {repo} · {dia}")
print(f"  últimos 14 días: {views.get('count', 0)} vistas / {vh} únicos · "
      f"{clones.get('count', 0)} clones / {ch} únicos")
print(f"  repo: {repo_dato.get('stargazers_count', '?')} estrellas · "
      f"{repo_dato.get('forks_count', '?')} forks · "
      f"{len(issues)} issues abiertos · {len(prs)} PRs abiertos")
if referrers:
    print("  referrers: " + ", ".join(
        f"{r.get('referrer')} {r.get('count')}/{r.get('uniques')}" for r in referrers[:5]))
for i in issues[:8]:
    etiquetas = ",".join(l.get("name", "") for l in i.get("labels", []))
    print(f"  issue #{i.get('number')} {i.get('title')}"
          + (f" [{etiquetas}]" if etiquetas else ""))
for p in prs[:8]:
    print(f"  PR #{p.get('number')} {p.get('title')}")

if solo_texto == "0":
    csv_path = os.path.join(directorio, "historico.csv")
    nuevo = not os.path.exists(csv_path)
    with open(csv_path, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        if nuevo:
            w.writerow(["fecha", "vistas", "unicos", "clones", "clones_unicos",
                        "estrellas", "forks", "issues", "prs", "referrers"])
        w.writerow([
            dia, views.get("count", 0), vh, clones.get("count", 0), ch,
            repo_dato.get("stargazers_count", ""), repo_dato.get("forks_count", ""),
            len(issues), len(prs),
            ",".join(r.get("referrer", "") for r in referrers[:5]),
        ])
    print(f"  guardado: {os.path.join(directorio, dia)}-*.json y historico.csv")
PY

# Un fallo de red/API no debe parecer un cero: se dice y se sale con código 1.
if [ "$fallo" = 1 ]; then
  echo "aviso: la API de tráfico no respondió (¿sesión de gh o permisos?)" >&2
  exit 1
fi
