"""Descarga y normaliza los iconos que el panel y el reconocimiento necesitan.

El arte de Deadlock es de Valve: no se distribuye con el repo. Este módulo lo baja del
bucket público de `deadlock-api` en el primer arranque (unos 9 MB, una sola vez) y lo
deja en `data/iconos/`, que está en `.gitignore`.

Uso manual:
    python3 coach/iconos.py
"""
try:  # también se corre como script suelto (`python3 coach/iconos.py`)
    from . import identidad, rutas
except ImportError:  # sin paquete: el script está en coach/
    import identidad
    import rutas
import json
import os
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import urllib.request

DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(DIR, "data")
# Arte de Valve: no viaja en el paquete; se baja al primer arranque a la carpeta del
# usuario (en el repo, la misma `data/iconos/` de siempre).
SALIDA = os.path.join(str(rutas.raiz_usuario()), "data", "iconos")
TAM = 48  # lado de la plantilla normalizada

A_LA_VEZ = 8

_hilo = None
_catalogo = None
_cerrojos: dict = {}
_cerrojo = threading.Lock()


def _bajar(url, destino, intentos=3):
    if os.path.exists(destino):
        return True
    for i in range(intentos):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": identidad.AGENTE})
            with urllib.request.urlopen(req, timeout=30) as r:
                crudo = r.read()
            temporal = f"{destino}.{threading.get_ident()}.tmp"
            with open(temporal, "wb") as f:
                f.write(crudo)
            os.replace(temporal, destino)
            return True
        except Exception:                                        # noqa: BLE001
            time.sleep(1 + i)
    return False


def normalizar(ruta):
    """Deja junto al original un PNG de 48×48 con fondo negro (plantilla de lectura)."""
    destino = ruta.rsplit(".", 1)[0] + "_n.png"
    if os.path.exists(destino):
        return True
    from PIL import Image
    try:
        im = Image.open(ruta).convert("RGBA")
        fondo = Image.new("RGBA", im.size, (0, 0, 0, 255))
        im = Image.alpha_composite(fondo, im).convert("RGB").resize((TAM, TAM))
        im.save(destino)
        return True
    except Exception:                                            # noqa: BLE001
        return False


def items():
    faltan = [iid for iid, d in _leer_catalogo().items() if d.get("icono")]
    with ThreadPoolExecutor(A_LA_VEZ) as grupo:
        return sum(1 for ruta in grupo.map(pedir, faltan) if ruta)


def _leer_catalogo():
    global _catalogo
    if _catalogo is None:
        with open(os.path.join(DATA, "catalogo.json"), encoding="utf-8") as f:
            _catalogo = json.load(f)
    return _catalogo


def pedir(iid, intentos=3):
    """La ruta del icono de un ítem; si falta, lo baja ahora. None si no existe o no hay red.

    El panel lo llama al pintar: quien abre la app por primera vez ve los iconos de lo que
    tiene en pantalla sin esperar a que bajen los demás.
    """
    iid = str(iid)
    url = (_leer_catalogo().get(iid) or {}).get("icono")
    if not url:
        return None
    destino = os.path.join(SALIDA, "items", iid + (".webp" if url.endswith(".webp") else ".png"))
    with _cerrojo:
        propio = _cerrojos.setdefault(iid, threading.Lock())
    with propio:                                    # dos peticiones del mismo no lo bajan dos veces
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        if not _bajar(url, destino, intentos):
            return None
        normalizar(destino)
    return destino


def heroes():
    carpeta = os.path.join(SALIDA, "heroes")
    os.makedirs(carpeta, exist_ok=True)
    # Si ya hay retratos normalizados no se vuelve a pedir el catálogo en cada arranque.
    if any(f.endswith("_n.png") for f in os.listdir(carpeta)):
        return len([f for f in os.listdir(carpeta) if f.endswith("_n.png")])
    url = "https://api.deadlock-api.com/v1/assets/heroes"
    req = urllib.request.Request(url, headers={"User-Agent": identidad.AGENTE})
    with urllib.request.urlopen(req, timeout=60) as r:
        hs = json.load(r)
    pares = []
    for h in hs:
        u = (h.get("images", {}).get("icon_hero_card_webp")
             or h.get("images", {}).get("icon_image_small_webp"))
        nombre = (h.get("name") or "").lower().replace(" ", "_")
        if u and nombre:
            pares.append((u, os.path.join(carpeta, f"{nombre}.webp")))
    with ThreadPoolExecutor(A_LA_VEZ) as grupo:
        return sum(grupo.map(lambda p: bool(_bajar(*p) and normalizar(p[1])), pares))


def asegurar():
    """Baja lo que falte. Devuelve (ítems, héroes) o (-1, -1) si no hubo red."""
    try:
        return items(), heroes()
    except Exception as exc:                                     # noqa: BLE001
        print(f"  iconos: no se pudieron bajar ({exc}); el panel usa marcadores")
        return -1, -1


def _completo():
    """¿Ya está el arte en disco? Evita el aviso en cada arranque."""
    items_dir = os.path.join(SALIDA, "items")
    heroes_dir = os.path.join(SALIDA, "heroes")
    if not (os.path.isdir(items_dir) and os.path.isdir(heroes_dir)):
        return False
    return (sum(1 for f in os.listdir(items_dir) if f.endswith("_n.png"))
            >= 100 and any(f.endswith("_n.png") for f in os.listdir(heroes_dir)))


def _tarea():
    if _completo():
        return
    print("  iconos: preparando arte local (una sola vez)…")
    n_items, n_heroes = asegurar()
    if n_items >= 0:
        print(f"  iconos: {n_items} ítems, {n_heroes} héroes")


def en_segundo_plano():
    """Lanza la descarga sin bloquear el arranque del panel."""
    global _hilo
    if _hilo is not None and _hilo.is_alive():
        return _hilo
    _hilo = threading.Thread(target=_tarea, name="iconos", daemon=True)
    _hilo.start()
    return _hilo


if __name__ == "__main__":
    print("items:", items())
    print("héroes:", heroes())
