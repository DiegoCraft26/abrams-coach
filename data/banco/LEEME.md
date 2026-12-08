# Banco de estados por héroe

Estados reales de partidas ranked sacados del lake público (`match_player`), uno por tick de
decisión (cada 60 s, del 4:00 hasta 3:00 antes del final). Un archivo por héroe:
`<hero_id>.jsonl.gz`; `indice.json` trae los conteos y las alertas. Los `.jsonl.gz` **no se
versionan** (≈16 MB); sí `indice.json` y la muestra `tests/datos/banco_muestra.jsonl.gz`
(300 registros de 6 héroes) que usan las pruebas.

Corrida de referencia (2026-12-06, semilla 7): 44 héroes × 150 partidas-jugador = 6 600
partidas, 192 393 ticks, 8 bloques del lake (30-nov a 5-dic), badge medio 58-63, todo en 51-76.

## Campos de cada registro
`hero_id, match_id, cuenta` (hash con sal, no el id real), `gano, badge, t, almas` (net worth
interpolado), `items` (ids de tienda poseídos en `t`), `oro` (almas − Σ costo de lista de lo
poseído, ≥ 0), `bajas, muertes, asistencias` (última foto ≤ t), `enemigos`/`aliados`
(`{hero_id, almas}`), `siguiente` (próximas 1-3 compras de tienda `{item_id, dt_s}`),
`compras_hasta_t`, `suma_costos`, `badge_fuera_franja`.

## Límites conocidos (medidos)
- El lake guarda una foto de `stats` cada **180 s**: las almas entre fotos son interpolación
  lineal y el KDA es el de la última foto (puede ir hasta 3 min atrasado).
- `oro` es una estimación: no ve las ventas a medias ni el oro perdido al morir. En 192 393 ticks
  hay 179 (0,09 %) con suma de costos > almas (ver `alertas` en `indice.json`).
- `sold_time_s` de un componente con `flags=1` es el instante del upgrade que lo consumió.
- Las partidas se eligen con **ningún abandono en toda la partida** y 12 jugadores.

## Regenerar
Necesita `duckdb` (`pip install duckdb`). Desde la raíz del repo:

    # con los parquet ya bajados en una carpeta
    python3 herramientas/banco/construir_banco.py --lake CARPETA --salida data/banco --por-heroe 150 --semilla 7
    # o bajándolos del manifest público (elige --horas bloques de días distintos)
    python3 herramientas/banco/construir_banco.py --manifest --cache /ruta/cache --horas 8 --salida data/banco

Cada archivo del lake pesa 200-400 MB: la corrida de referencia se hizo en la PC
(`/srv/scratch/banco-2026-12-06/`, 2 min). Un bloque que falla se salta con aviso.

## Usarlo
    python3 herramientas/banco_multi.py --banco data/banco --raiz /ruta/al/repo --max-por-heroe 200 \
        --json salida.json --md informe.md
