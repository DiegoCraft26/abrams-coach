#!/usr/bin/env bash
# Copia el tronco de desarrollo al repo público sin arrastrar datos ni rutas de casa.
#
# Por qué existe. El 2026-11-18 la copia pública llevaba nueve días de retraso y el
# repo compartido para pedir acceso a la API mostraba una v0.2 de un solo héroe. Una
# sincronización a mano además arrastra tres cosas que no deben viajar:
#
#   - `datos/` (523 MB de corpus y lab.db), `grabaciones/` (5 GB), `salida/`, `dist/`,
#     `informes/` y `experimentos/`: material de trabajo, no código;
#   - `data/items.json`: el catálogo se regenera con herramientas/datos/mineria.py;
#   - tu IP de LAN y las rutas /home de tu máquina, que aparecen en comentarios.
#
# Lo que sí se publica de `data/`: lo que ya está versionado, más el pozo por héroe
# (`data/meta/`, `data/meta_abrams.json`, `data/heroes/`) y todo lo que pide el paquete de
# Windows (`empaquetado/windows/manifiesto.py`) y las pruebas: `data/conocimiento/` (los 44
# héroes) y los JSON sueltos. Del paquete, además, los dos archivos pequeños de `datos/`
# (`modelo_v2.json`, `corpus.json`) y las carpetas `data/poblacion`, `data/tesoros` y
# `data/banco` (decenas de kB): sin ellos el CI público no puede construir el .exe.
# Nunca viaja: `data/api_cache`, `data/demos_cache`, `data/archivo`, `data/iconos`,
# `data/replay_cache.json`, `.cuenta`, el resto de `datos/` (lab.db, coach.db…), `salida/`,
# `grabaciones/`, `informes/`.
#
# Uso:
#   herramientas/sincronizar_publico.sh            # sincroniza y deja el cambio sin commitear
#   herramientas/sincronizar_publico.sh --dry-run  # sólo enseña qué haría
#
# Nunca hace push: eso se revisa con `git -C <público> diff` primero.
set -euo pipefail

PRIV=${ABRAMS_PRIVADO:-$HOME/Desktop/Chat/abrams-coach}
PUB=${ABRAMS_PUBLICO:-$HOME/Desktop/Chat/abrams-coach-publico}
SECO=0
[ "${1:-}" = "--dry-run" ] && SECO=1

# El privado puede ser un worktree (`.git` es un archivo). El público no: ese archivo lleva
# la ruta de casa, y el saneado del paso 4 lo reescribiría y rompería el worktree.
[ -e "$PRIV/.git" ] || { echo "no parece el repo privado: $PRIV" >&2; exit 1; }
[ -d "$PUB/.git" ] || { echo "no parece el repo público: $PUB" >&2; exit 1; }
# Sincronizar un repo consigo mismo con rsync --delete lo borraría. Se corta aquí también
# (no solo en publicar_publico.sh) porque este script se puede llamar directo.
PRIV_REAL="$(cd "$PRIV" && pwd -P)"
PUB_REAL="$(cd "$PUB" && pwd -P)"
[ "$PRIV_REAL" != "$PUB_REAL" ] || {
    echo "privado y público son el mismo repo ($PRIV_REAL): no hago nada" >&2; exit 1; }

RSYNC=(rsync -a --delete --exclude='__pycache__/' --exclude='*.pyc' --exclude='*.pyo')
[ "$SECO" = 1 ] && RSYNC+=(--dry-run --itemize-changes)

echo "privado : $PRIV ($(git -C "$PRIV" log -1 --format='%h %ad' --date=short 2>/dev/null || echo 'sin commits'))"
echo "público : $PUB ($(git -C "$PUB" log -1 --format='%h %ad' --date=short 2>/dev/null || echo 'sin commits'))"
echo

# 1. Código, pruebas, documentación y capturas: se copian enteros.
for d in coach herramientas tests docs config capturas empaquetado; do
    [ -d "$PRIV/$d" ] || continue
    "${RSYNC[@]}" "$PRIV/$d/" "$PUB/$d/"
done

# 2. Archivos de la raíz, uno por uno (un directorio necesita su propia forma).
RAIZ=(arrancar.sh panel_nativo.py run.py deadlock_coach.py instalar.sh requirements.txt
      requirements-windows.txt pytest.ini LICENSE
      NOTICE README.md README.es.md CHANGELOG.md CALIDAD.md CONTRIBUTING.md POLITICA.md ROADMAP.md
      SECURITY.md)
for f in "${RAIZ[@]}"; do
    [ -e "$PRIV/$f" ] && "${RSYNC[@]}" "$PRIV/$f" "$PUB/$f"
done
if [ -d "$PRIV/.github" ]; then
    "${RSYNC[@]}" "$PRIV/.github/" "$PUB/.github/"
fi
[ -e "$PRIV/.gitignore" ] && cp "$PRIV/.gitignore" "$PUB/.gitignore"

# 3. `data/`: lo ya versionado en el público, más lo que piden el paquete y las pruebas.
#    Lista cerrada de exclusiones: nada de esto se copia aunque esté en `data/`.
EXCLUIR_DATA=(api_cache demos_cache archivo iconos replay_cache.json)
excluido() { local x; for x in "${EXCLUIR_DATA[@]}"; do [ "$1" = "$x" ] && return 0; done; return 1; }

[ "$SECO" = 1 ] || mkdir -p "$PUB/data"
if [ "$SECO" = 0 ]; then
    while IFS= read -r f; do
        excluido "${f#data/}" && continue
        [ -e "$PRIV/$f" ] && cp "$PRIV/$f" "$PUB/$f"
    done < <(git -C "$PUB" ls-files data)
fi
DATA_PUBLICA=(meta_abrams.json heroes meta conocimiento
    heroes_clases.json heroes_index.json heroes.json items_tipos.json catalogo.json
    componentes.json conocimiento.json flujo.json counters.json modelo.json
    replay_muestra.json ability-order.json builds.json hero-stats.json item-stats.json
    items_por_heroe.json mejor_config.json dw_atras.json dw_items.json historico.json.gz
    poblacion tesoros banco)
for f in "${DATA_PUBLICA[@]}"; do
    excluido "$f" && continue
    # `flujo.json` y `ability-order.json` están en .gitignore (datos crudos grandes): se
    # copian solo si existen aquí y la prueba que los pida los regenera si faltan.
    [ -e "$PRIV/data/$f" ] || continue
    if [ "$SECO" = 1 ]; then echo "data/$f"; continue; fi
    rm -rf "$PUB/data/$f"
    cp -r "$PRIV/data/$f" "$PUB/data/$f"
done
# `datos/` no viaja entero (lab.db, coach.db, corpus…): solo lo que lee el paquete.
for f in modelo_v2.json corpus.json; do
    [ -e "$PRIV/datos/$f" ] || continue
    if [ "$SECO" = 1 ]; then echo "datos/$f"; continue; fi
    mkdir -p "$PUB/datos"
    cp "$PRIV/datos/$f" "$PUB/datos/$f"
done
# Aunque el público ya los trajera por un commit viejo, jamás se quedan.
if [ "$SECO" = 0 ]; then
    for x in "${EXCLUIR_DATA[@]}"; do rm -rf "$PUB/data/$x"; done
    rm -rf "$PUB/.cuenta"
fi

# 4. Nada de tu máquina ni de tu red en un repo público.
# Los patrones se arman partidos para que este mismo script nunca contenga la IP ni el
# usuario literales ni se auto-sanee al copiarse al repo público.
PAT_IP='192\.168\.1\.8''1'
PAT_HOME='/home/diegocraft''26'
LISTA=$(mktemp)
git -C "$PUB" ls-files -co --exclude-standard > "$LISTA"

# Solo lo que git publicaría: versionado o sin versionar pero no ignorado. Lo ignorado
# (salida/, restos locales del clon) no viaja y no cuenta. La lectura se hace en Python
# (no `xargs -d` ni `sed -i` sin sufijo) para que funcione igual en BSD/macOS.
if [ "$SECO" = 0 ]; then
    python3 - "$PUB" "$LISTA" "$PAT_IP" "$PAT_HOME" <<'PY'
import os
import sys

pub, lista, ip, home = sys.argv[1:]
for rel in open(lista, encoding="utf-8"):
    rel = rel.rstrip("\n")
    if not rel:
        continue
    ruta = os.path.join(pub, rel)
    if not os.path.isfile(ruta):
        continue
    try:
        with open(ruta, "rb") as f:
            datos = f.read()
    except OSError:
        continue
    if b"\0" in datos:                       # binario: no se toca ni se escanea como texto
        continue
    texto = datos.decode("utf-8", "ignore")
    nuevo = texto.replace(ip, "<pc-auxiliar>").replace(home, "/home/<usuario>")
    if nuevo != texto:
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(nuevo)
        print("saneado: " + rel)
PY
fi

FALLO=0
if [ "$SECO" = 0 ]; then
    # Puerta de privacidad estricta: si algo se coló, esto falla (exit 1) y no se publica.
    #  - texto: IP de LAN/ruta de casa genéricas, correos personales y credenciales;
    #  - archivos: ni `.cuenta`, ni bases de datos locales (coach.db, lab.db), ni el corpus
    #    de réplicas, ni las cachés/datos personales, aparezcan donde aparezcan.
    python3 - "$PUB" "$LISTA" "$PAT_IP" "$PAT_HOME" <<'PY'
import os
import re
import sys

pub, lista, ip_literal, home_literal = sys.argv[1:]
RUTAS = {
    "IP de LAN/ruta de casa": re.compile(
        re.escape(ip_literal) + r"|" + re.escape(home_literal) + r"|"
        r"\b(?:10\.(?:\d{1,3}\.){2}\d{1,3}|192\.168\.(?:\d{1,3}\.){2}\d{1,3}|"
        r"172\.(?:1[6-9]|2\d|3[01])\.(?:\d{1,3}\.){2}\d{1,3})\b|"
        r"/home/(?!<)[A-Za-z0-9._-]+|/Users/[A-Za-z0-9._-]+"),
    "credencial": re.compile(
        r"(?i)(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"sk-(?:ant-)?[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|"
        r"xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|"
        r"https://discord(?:app)?\.com/api/webhooks/|"
        r"AIza[0-9A-Za-z_-]{35}|glpat-[A-Za-z0-9_-]{20,}|"
        r"(?:api[_-]?key|secret|token|password)\s*[:=]\s*[\"']?[A-Za-z0-9_\-]{24,})"),
}
CORREO = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
errores = []
for rel in open(lista, encoding="utf-8"):
    rel = rel.rstrip("\n")
    if not rel or rel == "herramientas/sincronizar_publico.sh":
        continue
    ruta = os.path.join(pub, rel)
    try:
        with open(ruta, "rb") as f:
            datos = f.read()
    except OSError:
        continue
    if b"\0" in datos:
        continue
    texto = datos.decode("utf-8", "ignore")
    for nombre, patron in RUTAS.items():
        if patron.search(texto):
            errores.append(f"{rel}: {nombre}")
    for m in CORREO.findall(texto):
        if not m.lower().endswith(("users.noreply.github.com", "noreply.github.com")):
            errores.append(f"{rel}: correo ({m})")
if errores:
    print("PRIVACIDAD: hay datos que no deben viajar en el repo público:", file=sys.stderr)
    for e in errores[:30]:
        print("  " + e, file=sys.stderr)
    sys.exit(1)
PY
    [ $? -eq 0 ] || FALLO=1
    PROHIBIDOS=$(grep -E '(^|/)(\.cuenta|coach\.db[^/]*|lab\.db[^/]*|[^/]*\.db|replay_cache\.json|api_cache|demos_cache|grabaciones|informes|salida)(/|$)|^datos/|^data/(archivo|iconos)/' "$LISTA" |
        grep -vE '^datos/(modelo_v2|corpus)\.json$|^salida/\.gitkeep$|^informes/(lab|pc)/' || true)
    if [ -n "$PROHIBIDOS" ]; then
        echo "PRIVACIDAD: el repo público tiene rutas que no deben viajar:" >&2
        echo "$PROHIBIDOS" | sed 's/^/  /' >&2
        FALLO=1
    fi
    if [ -e "$PUB/data/replay_cache.json" ]; then
        echo "PRIVACIDAD: data/replay_cache.json existe en el público" >&2
        FALLO=1
    fi
fi
rm -f "$LISTA"
if [ "$FALLO" = 1 ]; then
    echo "sincronización ABORTADA: corrige lo anterior; no publiques este árbol." >&2
    exit 1
fi
if [ "$SECO" = 0 ]; then
    echo "puerta de privacidad: ok"
fi

echo
if [ "$SECO" = 1 ]; then
    echo "dry-run: no se tocó nada."
else
    echo "cambios sin commitear en el público:"
    git -C "$PUB" status --porcelain | awk '{print "  " $1}' | sort | uniq -c
    echo
    echo "revisa con:  git -C $PUB diff --stat"
    echo "y luego:     git -C $PUB add -A && git -C $PUB commit -m '...' && git -C $PUB push origin main"
fi
