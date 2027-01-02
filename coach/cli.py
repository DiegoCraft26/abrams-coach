"""Comando único de Deadlock Coach en Python: el equivalente portable de `herramientas/cli.sh`.

`cli.sh` es bash y apunta a systemd, `/tmp` y `panel_nativo.py` (GTK): en Windows no existe
nada de eso. Este módulo hace lo mismo con Python puro y corre igual en Linux y en
Windows. Se invoca con `python deadlock_coach.py <orden>` (en la raíz del repo).

Qué hace distinto en Windows:

- el panel es la página web del coach (`/panel`) en una ventana de Edge, Chrome o Brave en
  modo aplicación (`--app=<url>`), sin pestañas ni barra de direcciones; si no hay ninguno,
  `webbrowser.open`;
- los procesos hijos se paran con `terminate()`, no con señales POSIX;
- los archivos temporales viven en `tempfile.gettempdir()`;
- congelado con PyInstaller (`deadlock-coach.exe`) los procesos propios se lanzan como
  subcomandos internos (`_run`, `_vigilar`, `_overlay`, `_archivar`, `_nota`, `_listo`…) del
  mismo .exe, sin Python instalado: ver `coach/rutas.py`.

Nada de esto toca el juego: solo arranca procesos propios y mira su puerto local. Ver
`POLITICA.md`.
"""
from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import webbrowser

from coach import rutas

#: Solo lectura (código, `data/`, `config/`). Congelado es `_internal`; en el repo, la raíz.
RAIZ = str(rutas.raiz_datos())
PUERTO = 8090
_TMP = tempfile.gettempdir()
PID_COACH = os.path.join(_TMP, "abrams-coach.pid")
PID_PANEL = os.path.join(_TMP, "abrams-panel.pid")
LOG_COACH = os.path.join(_TMP, "abrams-coach.log")
PERFIL_PANEL = os.path.join(_TMP, "abrams-panel-perfil")
VENTANA_PANEL = "460,920"

#: orden -> (script relativo a RAIZ, ¿se le pasan los argumentos restantes?)
SCRIPTS = {
    "listo": "herramientas/listo.py",
    "informe": "herramientas/informe_partida.py",
    "nota": "herramientas/demos/nota.py",
    "plan": "herramientas/demos/plan.py",
    "aperturas": "herramientas/aperturas.py",
    "sesion": "herramientas/demos/sesion.py",
    "verificar": "herramientas/verificar_v2.py",
    "esperar": "herramientas/vigilar.py",
    "medir-captura": "herramientas/medir_captura_windows.py",
}

AYUDA = """Deadlock Coach · el ciclo de una sesión

  Antes de encolar
    listo        revisa cuenta, red, captura, overlay, tesseract, puerto y disco
    plan         qué atacar hoy, con tu referencia de banda y un objetivo
    aperturas    primer ítem: franja contra tu historial, y el huevo

  Durante la partida
    esperar      abre coach y panel solo cuando abres Deadlock
    esperar --overlay   igual, y además la tarjeta encima del HUD (opt-in)
    jugar        abre coach + panel ahora (alias: abrir)
    demo         panel con datos de ejemplo, sin juego

  Al terminar
    nota         las reglas de la última partida
    archivar     importa la sesión a la base local (+ resultados)
    informe      resumen de la última partida archivada
    sesion       cómo fue la sesión, desde las notas archivadas

  Diagnóstico
    estado       qué corre y última lectura
    medir-captura  latencia p50/p95, cuadros y CPU de la captura (Windows)
    verificar    piezas del sistema, una por una
    parar        cierra coach y panel
    version      versión declarada y huella del código

  Lo que el coach NO hace: leer la memoria del juego, inyectar código ni mandar
  teclas o clics. Solo lee la imagen de tu pantalla y datos públicos. Ver POLITICA.md.
"""


def _es_windows():
    """Se mira en cada llamada para poder simular Windows en las pruebas."""
    return sys.platform.startswith("win")


def _es_macos():
    """Se mira en cada llamada para poder simular macOS en las pruebas."""
    return sys.platform == "darwin"


# ---------------------------------------------------------------- panel web
def _normalizar_url_panel(url):
    """`http://host:puerto` -> `http://host:puerto/panel` (la raíz solo da un aviso)."""
    base = url.split("?", 1)[0].rstrip("/")
    resto = base.split("://", 1)[-1]
    if "/" not in resto:
        return base + "/panel"
    return url


def _navegadores_windows():
    """Rutas candidatas de Edge, Chrome y Brave, en ese orden de preferencia."""
    carpetas = [os.environ.get(v) for v in ("PROGRAMFILES", "PROGRAMFILES(X86)",
                                            "LOCALAPPDATA")]
    carpetas = [c for c in carpetas if c]
    relativas = (
        os.path.join("Microsoft", "Edge", "Application", "msedge.exe"),
        os.path.join("Google", "Chrome", "Application", "chrome.exe"),
        os.path.join("BraveSoftware", "Brave-Browser", "Application", "brave.exe"),
    )
    rutas = []
    for rel in relativas:
        for carpeta in carpetas:
            rutas.append(os.path.join(carpeta, rel))
    return rutas


def buscar_navegador():
    """Ruta de un navegador Chromium para el modo `--app`, o None."""
    for nombre in ("msedge", "chrome", "brave", "google-chrome", "chromium"):
        encontrado = shutil.which(nombre)
        if encontrado:
            return encontrado
    if _es_windows():
        for ruta in _navegadores_windows():
            if os.path.isfile(ruta):
                return ruta
    if _es_macos():
        for ruta in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ):
            if os.path.isfile(ruta):
                return ruta
    return None


def orden_panel_web(navegador, url):
    """Línea de órdenes para abrir `url` como ventana de aplicación (función pura).

    Se usa un perfil propio (`--user-data-dir`) a propósito: sin él, Edge/Chrome entregan
    la ventana al proceso del navegador que ya esté abierto y el proceso que lanzamos
    termina al instante, así que el vigilante creería que el panel murió. Con perfil
    propio el proceso vive mientras viva la ventana.
    """
    return [navegador, f"--app={url}", f"--window-size={VENTANA_PANEL}",
            f"--user-data-dir={PERFIL_PANEL}", "--no-first-run",
            "--no-default-browser-check", "--disable-extensions",
            "--disable-background-mode"]


def preparar_perfil_panel(perfil=None):
    """Perfil nuevo sin traductor: Edge tapaba el panel con «¿Traducir página?»."""
    destino = os.path.join(perfil or PERFIL_PANEL, "Default", "Preferences")
    if os.path.exists(destino):
        return
    try:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "w", encoding="utf-8") as f:
            json.dump({"translate": {"enabled": False}}, f)
    except OSError:
        pass                                                    # solo es comodidad


def abrir_panel_web(url):
    """Abre el panel web. Devuelve el `Popen` de la ventana, o None con `webbrowser`.

    En Windows busca Edge, Chrome o Brave y los abre con `--app=<url> --window-size=460,920`.
    Si no hay ninguno (o falla el arranque), `webbrowser.open(url)`: una pestaña normal,
    sin pid que seguir.
    """
    url = _normalizar_url_panel(url)
    navegador = buscar_navegador()
    if navegador:
        preparar_perfil_panel()
        try:
            return subprocess.Popen(orden_panel_web(navegador, url), cwd=RAIZ,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except (OSError, subprocess.SubprocessError):
            pass
    try:
        webbrowser.open(url)
    except Exception:                                           # noqa: BLE001
        pass
    return None


# ---------------------------------------------------------------- procesos
def _url(puerto=PUERTO):
    return f"http://127.0.0.1:{puerto}"


def _get_json(ruta, puerto=PUERTO, timeout=2):
    try:
        with urllib.request.urlopen(_url(puerto) + ruta, timeout=timeout) as r:  # noqa: S310
            return json.loads(r.read())
    except Exception:                                           # noqa: BLE001
        return None


def coach_vivo(puerto=PUERTO):
    return _get_json("/api/salud", puerto) is not None


def esperar_salud(puerto=PUERTO, limite=40.0, proceso=None):
    """Espera a que `/api/salud` responda. False si no llega o si el proceso murió."""
    fin = time.time() + limite
    while time.time() < fin:
        if coach_vivo(puerto):
            return True
        if proceso is not None and proceso.poll() is not None:
            return False
        time.sleep(0.4)
    return False


def cuenta_guardada():
    """SteamID64 de `.cuenta`, o de ABRAMS_CUENTA, o None."""
    try:
        with open(rutas.ruta_usuario(".cuenta"), encoding="utf-8") as f:
            valor = f.read().strip()
        if valor.isdigit():
            return valor
    except OSError:
        pass
    valor = os.environ.get("ABRAMS_CUENTA", "").strip()
    return valor if valor.isdigit() else None


def orden_coach(fuente, puerto=PUERTO, cuenta=None, heroe=None):
    """Línea de órdenes de `run.py` para esa fuente (función pura)."""
    orden = rutas.cmd_interno("_run", "--fuente", fuente, "--puerto", str(puerto))
    if fuente in ("auto", "vivo"):
        if cuenta:
            orden += ["--cuenta", str(cuenta)]
        if heroe:
            orden += ["--mi-heroe", heroe]
    return orden


def _escribir_pid(ruta, pid):
    try:
        with open(ruta, "w", encoding="utf-8") as f:
            f.write(str(pid))
    except OSError:
        pass


def _leer_pid(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def arrancar_coach(fuente, puerto=PUERTO, cuenta=None, heroe=None):
    """Lanza `run.py` en segundo plano. Devuelve el `Popen`."""
    try:
        log = open(LOG_COACH, "w", encoding="utf-8")
    except OSError:
        log = subprocess.DEVNULL
    proceso = subprocess.Popen(orden_coach(fuente, puerto, cuenta, heroe),
                               cwd=rutas.cwd_hijos(), stdout=log, stderr=subprocess.STDOUT,
                               creationflags=rutas.banderas_ocultas())
    _escribir_pid(PID_COACH, proceso.pid)
    return proceso


def _terminar(proceso):
    if proceso is None or proceso.poll() is not None:
        return
    try:
        proceso.terminate()
        proceso.wait(timeout=10)
    except (OSError, subprocess.SubprocessError):
        with contextlib.suppress(OSError):
            proceso.kill()


def _matar_pid(pid):
    """Termina ese pid sin esperar. Devuelve True si se pudo pedir."""
    if not pid or pid == os.getpid():
        return False
    try:
        import signal
        os.kill(pid, signal.SIGTERM)       # en Windows es TerminateProcess
        return True
    except (OSError, ValueError):
        return False


def _sesion(fuente, args, heroe=None):
    """Arranca el coach (si no corre), abre el panel y limpia al cerrarse la ventana."""
    puerto = args.puerto
    propio = None
    if coach_vivo(puerto):
        print(f"el coach ya corre en {_url(puerto)}: se reutiliza")
    else:
        cuenta = args.cuenta or (cuenta_guardada() if fuente == "auto" else None)
        propio = arrancar_coach(fuente, puerto, cuenta, heroe)
        print(f"arrancando el coach ({fuente}) en {_url(puerto)} · log {LOG_COACH}")
        if not esperar_salud(puerto, proceso=propio):
            print("el coach no respondió a tiempo; mira el log")
            _terminar(propio)
            return 1
    panel = None
    try:
        usar_web = _es_windows() or _es_macos() or args.web
        if usar_web:
            panel = abrir_panel_web(f"{_url(puerto)}/panel")
            if panel is not None:
                _escribir_pid(PID_PANEL, panel.pid)
        else:
            guion = os.path.join(RAIZ, "panel_nativo.py")
            panel = subprocess.Popen([sys.executable, guion, "--url", _url(puerto)],
                                     cwd=RAIZ)
            _escribir_pid(PID_PANEL, panel.pid)
        if panel is not None:
            print("panel abierto; al cerrar la ventana se apaga el coach")
            panel.wait()
        else:
            print(f"panel en el navegador: {_url(puerto)}/panel · Ctrl+C para terminar")
            while propio is None or propio.poll() is None:
                time.sleep(1)
    except KeyboardInterrupt:
        print("\ncerrando")
    finally:
        _terminar(propio)
        for ruta in (PID_COACH, PID_PANEL):
            with contextlib.suppress(OSError):
                os.remove(ruta)
    return 0


# ---------------------------------------------------------------- órdenes
def _script(nombre, resto):
    return subprocess.call(rutas.cmd_interno(rutas.ORDEN_A_SUBCOMANDO[nombre], *resto),
                           cwd=rutas.cwd_hijos())


def cmd_archivar(resto):
    codigo = subprocess.call(rutas.cmd_interno("_archivar", *resto), cwd=rutas.cwd_hijos())
    if codigo == 0:
        extra = []
        for i, a in enumerate(resto):
            if a == "--db" and i + 1 < len(resto):
                extra = ["--db", resto[i + 1]]
            elif a.startswith("--db="):
                extra = ["--db", a[5:]]
        subprocess.call(rutas.cmd_interno("_registrar", "--todas", "--limite", "10", *extra),
                        cwd=rutas.cwd_hijos())
    return codigo


def cmd_estado(puerto=PUERTO):
    d = _get_json("/api/estado", puerto)
    if d is None:
        print("panel: sin respuesta (¿está corriendo `demo` o `jugar`?)")
        return 0
    print(f"panel: t={int(d.get('t') or 0)}s · almas={d.get('almas')} · "
          f"oro={d.get('oro')} · fuente={d.get('fuente')} · edad={d.get('edad_s')}s")
    top = (d.get("recomendaciones") or [{}])[0]
    if top:
        print(f"recomendado: {top.get('name') or top.get('nombre')} "
              f"({top.get('costo')}) · {len(top.get('razones') or [])} razones")
    return 0


def cmd_parar():
    hecho = False
    for ruta in (PID_PANEL, PID_COACH):
        if _matar_pid(_leer_pid(ruta)):
            hecho = True
        with contextlib.suppress(OSError):
            os.remove(ruta)
    print("coach y panel cerrados" if hecho else "no había nada que cerrar")
    return 0


def cmd_version():
    sys.path.insert(0, RAIZ)
    from coach import version
    print(f"Deadlock Coach {version.leer_version() or '?'} · código {version.huella()}")
    return 0


def _parsear_sesion(resto):
    import argparse
    ap = argparse.ArgumentParser(prog="deadlock_coach", add_help=False)
    ap.add_argument("--puerto", type=int, default=PUERTO)
    ap.add_argument("--cuenta", default=None)
    ap.add_argument("--heroe", default=None)
    ap.add_argument("--web", action="store_true",
                    help="panel web en vez de la ventana GTK (en Windows siempre)")
    return ap.parse_args(resto)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    # Doble clic directo a deadlock-coach.exe (sin argumentos, consola propia) abre la app.
    orden = argv[0] if argv else ("jugar" if rutas.es_consola_propia() else "estado")
    resto = argv[1:]

    if rutas.es_subcomando_interno(orden):
        return rutas.ejecutar_interno(argv)
    if orden in ("--version", "-V"):
        return cmd_version()

    if orden in ("ayuda", "--ayuda", "-h", "--help"):
        print(AYUDA)
        return 0
    if orden == "version":
        return cmd_version()
    if orden == "demo":
        rutas.ocultar_consola_propia()
        return _sesion("simulado", _parsear_sesion(resto))
    if orden in ("jugar", "abrir"):
        rutas.ocultar_consola_propia()
        a = _parsear_sesion(resto)
        heroe = a.heroe or os.environ.get("ABRAMS_HEROE", "abrams").strip() or None
        return _sesion("auto", a, heroe)
    if orden == "estado":
        return cmd_estado()
    if orden == "archivar":
        return cmd_archivar(resto)
    if orden == "parar":
        return cmd_parar()
    if orden in SCRIPTS:
        if orden == "esperar":
            rutas.ocultar_consola_propia()
        return _script(orden, resto)
    print(f"orden desconocida: {orden}\n")
    print(AYUDA)
    return 1


if __name__ == "__main__":
    sys.exit(main())
