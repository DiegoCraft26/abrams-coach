<div align="center">

# Deadlock Coach

**A second-monitor coach for Deadlock — every hero.** It reads your HUD from the screen, decides what to buy next (one coherent recommendation, per hero, from public win-probability data), and tells you which rule cost you the game. Formerly *Abrams Coach*; the `abrams-coach` command still works next to `deadlock-coach`.

[![ci](https://github.com/DiegoCraft26/abrams-coach/actions/workflows/ci.yml/badge.svg)](https://github.com/DiegoCraft26/abrams-coach/actions/workflows/ci.yml)
[![release](https://img.shields.io/github/v/release/DiegoCraft26/abrams-coach?sort=semver)](https://github.com/DiegoCraft26/abrams-coach/releases/latest)
[![license](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![python](https://img.shields.io/badge/python-3.12%2B-blue)](https://www.python.org/)
[![platforms](https://img.shields.io/badge/platforms-Windows%20%C2%B7%20macOS%20%C2%B7%20Linux-informational)](#platforms)

[Español](README.es.md) · [Docs](docs/) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

</div>

![Panel in demo mode at 1280x720](capturas/ui-1280x720.png)

<sub>Demo mode (`deadlock-coach demo`) with sample data. The panel is the same one you get in a match; the header says `en vivo` (live) or `pantalla` (screen) and enemy souls come from the broadcast.</sub>

## What it is

- **Reads your screen, not the game.** Capture goes through your desktop's screenshot API (KWin on KDE, `grim` on Sway/Hyprland, `gnome-screenshot` on GNOME, `mss` on X11, DXGI/GDI on Windows, `mss`/`screencapture` on macOS) and OCR. No memory reads, no injection, no hooks, no macros, no overlay inside Deadlock.
- **Tells you the next step,** not a score: a build path with `BUY / SAVE / SELL`, how much you're short, and an ETA in seconds.
- **Warns you at six deaths** — one of the two rules with a demonstrated effect on winning.
- **Writes the post-game note:** which rule you missed, with the population behind it and your own history.
- **Runs on a second monitor or in your browser** (`http://127.0.0.1:8090/panel`), and you can close it without leaving anything behind.

## Quick start

Pick your system. Every installer stays in user space: no administrator rights, no Python needed on Windows.

### Windows

1. **Download and run the installer:** [`DeadlockCoach-Setup-x64.exe`](https://github.com/DiegoCraft26/abrams-coach/releases/latest/download/DeadlockCoach-Setup-x64.exe) ([all downloads](https://github.com/DiegoCraft26/abrams-coach/releases/latest)). No administrator rights, no Python needed; installs to `%LOCALAPPDATA%\DeadlockCoach\app`.
2. **Open it like any app:** launch **Deadlock Coach** from your Desktop or Start Menu when you play, and close the window with **X** when you're done (nothing stays running in the background).

<details>
<summary>Advanced options (portable, PowerShell, CLI)</summary>

- **Portable `.zip`:** download `deadlock-coach-windows-x64.zip` from the [latest release](https://github.com/DiegoCraft26/abrams-coach/releases/latest), unzip and double-click `deadlock-coach.exe` (checksums in `SHA256SUMS.txt`).
- **PowerShell (one line):**

  ```powershell
  irm https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/windows/instalar.ps1 | iex
  ```

- **CLI commands:** `deadlock-coach demo`, `deadlock-coach jugar`, `deadlock-coach esperar`, `deadlock-coach listo`.

</details>

### Linux

**One line** (clones the repo to `~/.local/share/deadlock-coach` and runs the installer):

```bash
curl -fsSL https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/instalar-remoto.sh | bash
abrams-coach demo      # panel with sample data, without opening the game
abrams-coach listo     # pre-flight: account, network, capture, overlay, disk
abrams-coach jugar     # opens the coach and the panel for a real match
```

The installer checks your distro's packages and offers to run the install command with you (it asks first). GTK 4 is optional: if it is missing, `abrams-coach` opens the **web panel** instead.

Or from a clone:

```bash
git clone https://github.com/DiegoCraft26/abrams-coach.git
cd abrams-coach
./instalar.sh
abrams-coach listo
abrams-coach jugar
```

`abrams-coach ayuda` prints the whole session cycle in one screen: `listo` → `plan` → `jugar` → `nota` → `sesion`.

### macOS (preview)

```bash
curl -fsSL https://raw.githubusercontent.com/DiegoCraft26/abrams-coach/main/empaquetado/instalar-remoto.sh | bash
deadlock-coach demo
deadlock-coach listo
deadlock-coach jugar
```

The installer uses **Python 3.12+** (Homebrew's `python@3.12` if needed), a local `.venv`, `mss` and Apple's built-in `screencapture`. The panel is the web panel in a browser. The first time it reads the screen, macOS asks for **Screen Recording** permission: *System Settings → Privacy & security → Screen Recording* (enable it for Terminal or the venv's Python, then restart Terminal). There is no floating overlay on macOS; put the browser on your second monitor.

### From source on any system

```bash
git clone https://github.com/DiegoCraft26/abrams-coach.git
cd abrams-coach
python3 -m pip install -r requirements.txt    # plus mss on Windows/macOS/X11
python3 run.py --fuente simulado --acelerar 0 # http://127.0.0.1:8090/panel
```

## Platforms

| System | Screen capture | Panel | Status |
|---|---|---|---|
| KDE Plasma 6 + Wayland | KWin `ScreenShot2` over D-Bus, per region (~40 ms) | GTK panel or web | **tested** (development environment) |
| KDE Plasma + X11 | KWin if D-Bus answers; otherwise `mss` | GTK panel or web | implemented; a real report is welcome |
| GNOME Wayland | `gnome-screenshot` (install it) | web panel | implemented; a real report is welcome |
| Sway / Hyprland / wlroots | `grim` per region | web panel | implemented; a real report is welcome |
| Other X11 | `mss` (XShm) | GTK panel or web | implemented; a real report is welcome |
| Windows 10/11 | DXGI Desktop Duplication, fallback GDI (`mss`) | web panel in an app window | **supported** — `.exe` installer, portable `.zip` and PowerShell installer tested end-to-end on Windows (`windows-latest` and Azure Windows VM) |
| macOS 14+ | `mss` or Apple's `screencapture` | web panel | installer and code paths; a real report is welcome |

`deadlock-coach listo` prints which backend was selected, which alternatives are available, the detected monitors, and the exact command to install what is missing. You can force one with `DEADLOCK_COACH_CAPTURA=kwin|grim|gnome|spectacle|mss|windows|screencapture|import`.

## What the panel shows

| Web panel (Windows / macOS / browser) | Compact overlay card |
|---|---|
| ![Web panel](capturas/panel-web.png) | ![Compact card](capturas/tarjeta-viva-420x160.png) |

| Section | Content |
|---|---|
| Header | clock, unspent gold, net worth, soul lead, tactical state |
| Purchase | next step of the build with `BUY / SAVE / SELL`, how much is missing, ETA |
| Inventory | your 12 slots and each item's performance against what was expected |
| Enemies | souls and KDA of the five opponents |
| Plan | the purchases that usually follow, from the public match graph |
| Against their comp | items their threat level justifies, with its source |
| Sales | when selling beats saving |
| Footer | measured latency of every link in the chain |

## How it works

1. **Capture** the screen through the backend for your desktop and reuse the last frame across readers.
2. **Read** clock, gold and match id from the HUD with OCR; the scoreboard, with templates taken from the game itself.
3. **Attach** to the public broadcast through `deadlock-api`, using the id from the HUD or your account.
4. **Decide** along a build path: three 800 openings, three core pieces (1,600–3,200), then the spikes.
5. **Publish** state on `127.0.0.1:8090`; the native panel and the web panel consume it.
6. **Look up** what it already knows: your own matches for the path, a local archive of public matches for compositions.

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (English) · [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) (original) · What it does and doesn't do with the game: [POLITICA.md](POLITICA.md)

## Measured, not assumed

The distinguishing feature of this project is what it **refuses** to claim. Two rules have a demonstrated effect; everything else is reported as what it is.

| Claim | Evidence | Status |
|---|---|---|
| Six deaths or fewer wins more | 76.9% vs 36.2% in 3,538 matches | **used** |
| 0.40 participation or more wins more | 70.9% vs 12.8% in 3,538 matches | **used** |
| The 3,200 item is a target | 55.1% vs 53.0% (p=0.20) in 3,935 player-matches | reported, not recommended |
| Item ranking by "measured value" | 63,680 purchases across 20 patches, no item replicated | **off** — negative result |
| Enemy souls from the broadcast | arrives 20–25 s late, shown with its age | displayed, never hidden |

Write-ups: [docs/MOTOR-V2.md](docs/MOTOR-V2.md) · [docs/VALIDACION.md](docs/VALIDACION.md)

## deadlock-api usage

The coach is a well-behaved client of the public [Deadlock API](https://deadlock-api.com). What it asks for, and how often:

| Call | Budget | How the coach stays inside it |
|---|---|---|
| `GET /v1/matches/{id}/live/url` (spectate **your** match) | 6/hour per IP | one call per match, URL cached 1 h, local token bucket that stops *before* spending |
| `GET /v1/matches/live/urls` (broadcast listing) | unlimited | refreshed every 30 s; matches listed there resolve **for free** |
| `GET /v1/analytics/*` | 200/minute per IP | 24 h disk cache, 120 requests/hour self-imposed ceiling |
| `GET /v1/assets/*` | free | cached for 24 h |
| `POST /v1/matches/demo/query` | 200/hour per IP | own hourly bucket of 170, polls every 5–15 s |

Every request carries one identifying `User-Agent` with a contact link, so their operators can tell our traffic apart from noise.

## Requirements

- **Windows:** none beyond the installer; the `.exe` bundles Python.
- **Linux:** Python 3.12+, Pillow, NumPy, PyYAML, `tesseract`, and a capture command for your desktop (`grim`, `gnome-screenshot`, `spectacle` or `mss`); GTK 4 + PyGObject only for the native panel.
- **macOS:** Python 3.12+ (the installer uses a venv), Pillow, NumPy, PyYAML, `mss`, optional `tesseract` for HUD OCR.

```bash
# Arch / CachyOS / Manjaro (tested)
sudo pacman -S --needed python-gobject gtk4 tesseract python-pillow python-numpy python-yaml
sudo pacman -S --needed grim        # Sway/Hyprland; spectacle on KDE; gnome-screenshot on GNOME

# Debian / Ubuntu
sudo apt install python3-gi gir1.2-gtk-4.0 libgtk-4-1 tesseract-ocr \
  python3-pil python3-numpy python3-yaml grim
```

Game art is not distributed: on first run the app fetches ~9 MB of icons from the public `deadlock-api` bucket into `data/iconos/` (git-ignored). Code is MIT; Deadlock is a Valve trademark and this project is not affiliated with or endorsed by Valve.

## Docs

| | |
|---|---|
| [docs/GUIA.md](docs/GUIA.md) | user guide |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/ARQUITECTURA.md](docs/ARQUITECTURA.md) | how the pieces fit (English / Spanish) |
| [docs/USO-DIARIO.md](docs/USO-DIARIO.md) | the daily cycle |
| [docs/DATOS-DEL-JUEGO.md](docs/DATOS-DEL-JUEGO.md) | what the game exposes and what it doesn't |
| [docs/WINDOWS.md](docs/WINDOWS.md) · [docs/PRUEBA-WINDOWS.md](docs/PRUEBA-WINDOWS.md) | the Windows port: status, and the first-day test script |
| [ROADMAP.md](ROADMAP.md) | what's next, and what is explicitly not |
| [CONTRIBUTING.md](CONTRIBUTING.md) | how to help, and how to run the tests |

## Development

```bash
python3 -m compileall -q coach herramientas tests run.py panel_nativo.py
python3 -m pytest -q
python3 coach/iconos.py                                   # fetch game art (once)
python3 herramientas/validar_camino.py --cache data/replay_muestra.json --partidas 60
```

CI runs on Ubuntu 24.04 with GTK under Xvfb and in Python 3.12, 3.13 and 3.14, plus a Windows job on every push. The macOS job runs on the daily schedule or on manual dispatch (`gh workflow run ci --ref main`), because GitHub does not always have a free macOS runner. It downloads the icons, runs the full suite, the paint gate for the UI and the platform checks for capture. Locally: 540+ tests, and the tests that need local data say so instead of failing silently.

## Contributing

I'm looking for people to help, in English or Spanish. Start with a [good first issue](https://github.com/DiegoCraft26/abrams-coach/labels/good%20first%20issue), or look at [help wanted](https://github.com/DiegoCraft26/abrams-coach/labels/help%20wanted) if you have a Windows PC with the game, a desktop other than KDE, or a real capture to share. [CONTRIBUTING.md](CONTRIBUTING.md) explains how to run everything without the game.

If the project is useful to you, a star helps other Deadlock players find it.

## Privacy

Pixels only. No process memory, no injection, no macros, no telemetry. Captures and the match database stay on your machine (`salida/`, `datos/`). The API only ever receives a match id or your SteamID64.
