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
PAT_PRIV="${PAT_IP}\|${PAT_HOME}"
if [ "$SECO" = 0 ]; then
    { grep -rIl "$PAT_PRIV" --exclude-dir=.git --exclude-dir=capturas "$PUB" 2>/dev/null || true; } |
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        sed -i "s|${PAT_IP}|<pc-auxiliar>|g; s|${PAT_HOME}|/home/<usuario>|g" "$f"
        echo "saneado: ${f#"$PUB"/}"
    done

    # Puerta de privacidad estricta: si algo se coló, esto falla (exit 1) y no se publica.
    #  - texto: la IP de la LAN y la ruta de casa no pueden quedar en ningún archivo;
    #  - archivos: ni `.cuenta`, ni bases de datos locales (coach.db, lab.db), ni el corpus
    #    de réplicas, ni las cachés/datos personales, aparezcan donde aparezcan. Que el código
    #    o el .gitignore NOMBREN `lab.db` es legítimo: lo que no puede viajar son los archivos.
    FALLO=0
    # Solo lo que git publicaría: versionado o sin versionar pero no ignorado. Lo ignorado
    # (salida/, restos locales del clon) no viaja y no cuenta.
    LISTA=$(mktemp)
    git -C "$PUB" ls-files -co --exclude-standard > "$LISTA"
    if (cd "$PUB" && xargs -d '\n' -a "$LISTA" grep -Il "$PAT_PRIV" 2>/dev/null | grep .); then
        echo "PRIVACIDAD: quedan la IP de la LAN o la ruta de casa en los archivos de arriba" >&2
        FALLO=1
    fi
    # Secretos: además de datos personales, lo que nunca debe viajar es una credencial.
    # Patrones estrechos (no cualquier palabra con «key») para no marcar documentación:
    # tokens clásicos de GitHub, claves de OpenAI/Anthropic/AWS, claves privadas y Slack.
    PAT_SECRETOS='gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9_-]{20,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----'
    SECRETOS=$(cd "$PUB" && xargs -d '\n' -a "$LISTA" grep -IlE "$PAT_SECRETOS" 2>/dev/null || true)
    if [ -n "$SECRETOS" ]; then
        echo "PRIVACIDAD: hay un patrón de credencial en estos archivos del público:" >&2
        echo "$SECRETOS" | sed 's/^/  /' >&2
        FALLO=1
    fi
    PROHIBIDOS=$(grep -E '(^|/)(\.cuenta|coach\.db[^/]*|lab\.db[^/]*|[^/]*\.db|replay_cache\.json|api_cache|demos_cache|grabaciones|informes|salida)(/|$)|^datos/|^data/(archivo|iconos)/' "$LISTA" |
        grep -vE '^datos/(modelo_v2|corpus)\.json$|^salida/\.gitkeep$|^informes/(lab|pc)/' || true)
    rm -f "$LISTA"
    if [ -n "$PROHIBIDOS" ]; then
        echo "PRIVACIDAD: el repo público tiene rutas que no deben viajar:" >&2
        echo "$PROHIBIDOS" | sed 's/^/  /' >&2
        FALLO=1
    fi
    if [ -e "$PUB/data/replay_cache.json" ]; then
        echo "PRIVACIDAD: data/replay_cache.json existe en el público" >&2
        FALLO=1
    fi
    if [ "$FALLO" = 1 ]; then
        echo "sincronización ABORTADA: corrige lo anterior; no publiques este árbol." >&2
        exit 1
    fi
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
