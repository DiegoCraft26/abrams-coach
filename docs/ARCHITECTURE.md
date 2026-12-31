# Architecture

How the coach is put together and why. Read this first if you are going to touch code.

> English translation of [ARQUITECTURA.md](ARQUITECTURA.md). The Spanish file is the
> original; if the two disagree, the Spanish one and the code win.

## Data flow

```
KWin / grim / gnome-screenshot / mss / DXGI   deadlock-api SSE (20-25 s late)
                    |                                      |
            shared capture                         en_vivo.Escucha
                    |                                      |
             hud_rapido (OCR)                      estado_del_broadcast
                     \                                    /
                       \____ run.py: bucle_vivo ________/
                                    |
                              motor.recomendar
                                    |
                     servidor EST (bus) ---> /api/estado ---> GTK4 panel
                                                        \---> web panel
```

One capture per cycle: `coach/fuentes/captura.py` keeps a thread with the latest frame.
Readers (HUD, scoreboard, match state) look at that frame instead of capturing separately.
The backend is chosen by `coach/fuentes/captura_so.py` (KWin on KDE, `grim` on
Sway/Hyprland, `gnome-screenshot` on GNOME, `mss` on X11, DXGI/GDI on Windows,
`mss`/`screencapture` on macOS).

## Modules

| Module | Responsibility | Must not |
|---|---|---|
| `run.py` | wire sources, engine, server and loops | contain decision logic |
| `coach/motor.py` | score items and choose | know where the data comes from |
| `coach/decision/` | patterns, situational rules and explanations | read files |
| `coach/fuentes/` | obtain state (API, HUD, capture, demo) | decide |
| `coach/estado.py` | normalize a dict into `Estado` | touch network or disk |
| `coach/servidor.py` | publish `/api/estado` and SSE | compute recommendations |
| `coach/persistencia/` | SQLite, migrations and queries | format text for the panel |
| `coach/ui/` | paint and remember preferences | know the sources |
| `coach/agente/` | post-game report with a model | run during the match |

## Decisions that were made, and why

**One capture thread.** Capturing used to cost 415-514 ms. With one reader per module, a
cycle with three readers cost more than a second. With a shared frame, the cost is one
capture and the readers share the CPU time.

**The engine does not know the sources.** It receives an `Estado` and returns a decision.
That made it possible to evaluate it against 626 real matches without opening the game
(`herramientas/evaluar_motor.py`).

**Clock signals in 10-second blocks.** Two queries four seconds apart landed on different
sides of the opening ramp and the recommended item changed. With blocks, "almost the same
moment" gives the same answer. There is an invariant that watches this.

**Situational items do not enter the ranking.** Their residual data is negative because
they are bought by players who are already losing. They are shown separately, with their
source and reason, instead of distorting the main recommendation.

**No chat.** It was ruled out on 2026-11-07: during a match you cannot type. The AI is
used before and after (post-game report), not at the moment of the decision.

**The panel consumes HTTP, not internal state.** That way the web and native panels see
the same thing, and the server can run without a window.

## Configuration

`config/coach.yaml`. Loaded by `coach/config.py`, which:

- corrects out-of-range values against a table of limits,
- records every correction in `cfg.avisos`,
- never raises: a broken YAML falls back to the defaults.

Flags (`flags`): `patrones_nuevos`, `informe_partida`, `hud_ocr`, `archivado_auto`,
`interfaz_responsive`. Everything new can be turned off without reverting code.

## HUD by vision

`coach/fuentes/hud_rapido.py`. Two readings per frame:

1. **Clock**: fixed crop, scale x6, autocontrast and inversion, tesseract `--psm 7`.
   147 ms.
2. **Gold**: first the block is searched for by colour inside a band
   (`fuentes.hud.color_oro`); if no colour is configured or it is not found, the fixed box
   is used. 122 ms.

The boxes live in `coach/fuentes/hud_rapido.py` (`CAJAS_DEFECTO`) and can be overridden in
`config/coach.yaml`. They are scaled according to the actual frame size.

To recalibrate with a new capture:

```bash
python3 - <<'PY'
from PIL import Image
im = Image.open("captura.png").convert("RGB")
# print the dominant colour of the area where the gold number is
from collections import Counter
zona = im.crop((1950, 1080, 2450, 1440))
print(Counter(zona.getdata()).most_common(5))
PY
```

## Persistence

`datos/coach.db`, SQLite with WAL and idempotent migrations. Tables: `partidas`,
`muestras`, `compras`, `recomendaciones`, `resultados`, `videos`, `agente_log`,
`migraciones`.

`herramientas/archivar.py` imports `salida/*.jsonl` and videos. It is idempotent: running
it twice does not duplicate rows (checked by `tests/test_persistencia.py`).

## Tests

| Suite | What it protects |
|---|---|
| `test_motor` | coherent decisions and latency < 20 ms |
| `test_invariantes` | 6 engine invariants over 50 states |
| `test_robustez` | garbage input without exceptions |
| `test_lectura`, `test_deteccion`, `test_autocalibrado` | scoreboard and icon reading |
| `test_en_vivo`, `test_vivo_*` | broadcast mapping and frozen data |
| `test_servidor` | `/api/estado` with age and staleness |
| `test_persistencia` | idempotent archiving |
| `test_backend` | domain, bus and config |
| `test_fuentes` | source precedence and HUD validation |
| `test_agente` | credentials, budget and allow-list |
| `test_ui` | the window builds and paints at 4 sizes |
| `test_captura_plataformas` | platform/desktop backend selection, monitor parsing, HiDPI crop |
