"""La tarjeta del overlay, dibujada con PIL. Sin GTK, sin ventanas, sin Windows.

`herramientas/overlay.py` (Linux) pinta la tarjeta con widgets GTK y CSS. En Windows la
ventana (`overlay_windows.py`) solo sabe recibir una imagen RGBA con transparencia por
píxel, así que aquí se dibuja la misma tarjeta como imagen:

    [icono]  Weighted Shots            6,400
             vende Close Quarters
    [tile][tile][tile][tile][tile][tile]      <- el camino, el de ahora resaltado

Es una función pura (`renderizar_tarjeta`): el resumen de `overlay_datos.resumen()` entra,
una imagen sale. Por eso se prueba entera en Linux, y en Wine se comprueba que la
imagen llega a una ventana real.

Lo único que se pinta es lo que se sabe con certeza: el ítem, su precio de lista y el
camino. Nada de «te alcanza» ni «faltan N» (ver el docstring de `herramientas/overlay.py`).

Las fuentes se resuelven con respaldo (DejaVu, Segoe UI, Arial, la de Pillow): si no hay
ninguna TrueType, se dibuja con la fuente de Pillow. Falta de fuentes no es un error.
"""
from __future__ import annotations

from functools import lru_cache

__all__ = ["renderizar_tarjeta", "TAMANO", "COLOR_FONDO", "COLOR_BORDE", "COLOR_PRECIO",
           "COLOR_RANCIO", "COLOR_VENDE", "COLOR_TILE", "iniciales", "formatear_precio"]

TAMANO = (440, 132)
MARGEN_X, MARGEN_Y = 16, 14
ICONO = 60
TILE = 28
TILE_SEP = 8
MAX_TILES = 6
RADIO = 14

# Los colores del CSS de herramientas/overlay.py, en RGBA.
COLOR_FONDO = (10, 12, 16, 238)           # rgba(10, 12, 16, 0.94)
COLOR_BORDE = (0x23, 0x29, 0x36, 255)     # #232936
COLOR_NOMBRE = (0xE8, 0xEC, 0xF3, 255)    # #E8ECF3
COLOR_PRECIO = (0xE9, 0xC4, 0x6A, 255)    # #E9C46A
COLOR_RANCIO = (0xF2, 0xB5, 0x44, 255)    # #F2B544
COLOR_VENDE = (0xEF, 0x6B, 0x6B, 255)     # #EF6B6B
COLOR_VACIO = (0x8B, 0x95, 0xA5, 255)     # #8B95A5
COLOR_TILE = (0x0B, 0x0D, 0x11, 255)      # #0b0d11
BORDE_TILE = {
    "hecho": (0x2F, 0x6B, 0x4C, 255),     # #2f6b4c
    "ahora": (0xE9, 0xC4, 0x6A, 255),     # #E9C46A
    "despues": (0x23, 0x29, 0x36, 255),   # #232936
}

_FUENTES_NORMAL = ("DejaVuSans.ttf", "segoeui.ttf", "arial.ttf", "Arial.ttf",
                   "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf")
_FUENTES_NEGRITA = ("DejaVuSans-Bold.ttf", "segoeuib.ttf", "arialbd.ttf", "Arial Bold.ttf",
                    "LiberationSans-Bold.ttf", "NotoSans-Bold.ttf")


# ---------------------------------------------------------------- piezas puras
def formatear_precio(costo) -> str:
    """6400 -> «6,400». Vacío si no hay precio (0, None o basura)."""
    try:
        n = int(round(float(costo)))
    except (TypeError, ValueError):
        return ""
    return f"{n:,}" if n > 0 else ""


def iniciales(nombre) -> str:
    """Hasta dos iniciales del ítem para la caja de respaldo: «Weighted Shots» -> «WS»."""
    palabras = [p for p in str(nombre or "").replace("-", " ").split() if p]
    if not palabras:
        return "?"
    if len(palabras) == 1:
        return palabras[0][:2].upper()
    return (palabras[0][0] + palabras[1][0]).upper()


@lru_cache(maxsize=32)
def _fuente(tamano: int, negrita: bool):
    """Una fuente de ese tamaño. Nunca lanza: en el peor caso, la de Pillow."""
    from PIL import ImageFont
    for nombre in (_FUENTES_NEGRITA if negrita else _FUENTES_NORMAL):
        try:
            return ImageFont.truetype(nombre, tamano)
        except (OSError, ValueError):
            continue
    try:
        return ImageFont.load_default(size=tamano)      # Pillow >= 10.1
    except TypeError:
        return ImageFont.load_default()
    except Exception:                                    # noqa: BLE001
        return ImageFont.load_default()


def _ancho(fuente, texto: str) -> float:
    try:
        return float(fuente.getlength(texto))
    except Exception:                                    # noqa: BLE001
        try:
            return float(fuente.getbbox(texto)[2])
        except Exception:                                # noqa: BLE001
            return float(len(texto) * 7)


def _recortar_texto(fuente, texto: str, ancho_max: float) -> str:
    """Corta con «…» para que el texto quepa en `ancho_max` píxeles."""
    if _ancho(fuente, texto) <= ancho_max:
        return texto
    while texto and _ancho(fuente, texto + "…") > ancho_max:
        texto = texto[:-1]
    return (texto.rstrip() + "…") if texto else ""


def _texto(dibujo, xy, texto, fuente, color):
    try:
        dibujo.text(xy, texto, font=fuente, fill=color)
    except Exception:                                    # noqa: BLE001
        # Una fuente de mapa de bits no sabe de «…» o de acentos: se degrada a ASCII.
        seguro = texto.encode("ascii", "replace").decode("ascii")
        dibujo.text(xy, seguro, font=fuente, fill=color)


def _icono_a(imagen, lado: int):
    """El icono (PIL) reescalado a `lado`×`lado` en RGBA, o None si no sirve."""
    from PIL import Image
    if imagen is None or not hasattr(imagen, "convert"):
        return None
    try:
        rgba = imagen.convert("RGBA")
        rgba.thumbnail((lado, lado), Image.LANCZOS)
        lienzo = Image.new("RGBA", (lado, lado), (0, 0, 0, 0))
        lienzo.paste(rgba, ((lado - rgba.width) // 2, (lado - rgba.height) // 2))
        return lienzo
    except Exception:                                    # noqa: BLE001
        return None


def _caja_iniciales(dibujo, caja, nombre):
    """Respaldo sin icono: una caja oscura con las iniciales del ítem."""
    x0, y0, x1, y1 = caja
    dibujo.rounded_rectangle(caja, radius=10, fill=COLOR_TILE, outline=COLOR_BORDE, width=2)
    fuente = _fuente(20, True)
    texto = iniciales(nombre)
    ancho = _ancho(fuente, texto)
    _texto(dibujo, (x0 + (x1 - x0 - ancho) / 2, y0 + (y1 - y0) / 2 - 13), texto, fuente,
           COLOR_VACIO)


# ---------------------------------------------------------------- la tarjeta
def renderizar_tarjeta(resumen_dict, tamano=TAMANO, iconos=None):
    """La tarjeta del overlay como imagen PIL RGBA de exactamente `tamano`.

    `resumen_dict` es lo que devuelve `overlay_datos.resumen()` (o None/{} si no hay
    coach): `nombre`, `id`, `costo`, `rancio`, `edad`, `vende`, `objetivo` y `tiles`
    (`[{"id", "clase"}]`, `clase` en hecho/ahora/despues). `iconos` es `{id: PIL.Image}`;
    un icono que falte no rompe nada (caja con iniciales para el ítem principal, tile
    vacío para el camino).
    """
    from PIL import Image, ImageDraw

    ancho, alto = int(tamano[0]), int(tamano[1])
    r = resumen_dict or {}
    iconos = iconos or {}

    imagen = Image.new("RGBA", (ancho, alto), (0, 0, 0, 0))
    d = ImageDraw.Draw(imagen)
    d.rounded_rectangle((0, 0, ancho - 1, alto - 1), radius=RADIO, fill=COLOR_FONDO,
                        outline=COLOR_BORDE, width=1)

    nombre = str(r.get("nombre") or "")
    x_texto = MARGEN_X + ICONO + 12
    ancho_texto = max(10, ancho - x_texto - MARGEN_X)

    if not nombre:
        # Sin partida, antes de la primera ranked: el objetivo de la sesión, o la espera.
        frase = str(r.get("objetivo") or "") or "esperando partida"
        fuente = _fuente(14, False)
        _texto(d, (MARGEN_X, MARGEN_Y + 2), _recortar_texto(fuente, frase,
                                                            ancho - 2 * MARGEN_X),
               fuente, COLOR_VACIO)
        return imagen

    # --- icono del ítem (o iniciales)
    caja_icono = (MARGEN_X, MARGEN_Y, MARGEN_X + ICONO, MARGEN_Y + ICONO)
    icono = _icono_a(iconos.get(str(r.get("id") or "")), ICONO)
    if icono is not None:
        imagen.paste(icono, (MARGEN_X, MARGEN_Y), icono)
    else:
        _caja_iniciales(d, caja_icono, nombre)

    # --- nombre, precio, edad del dato, «vende X»
    f_nombre, f_precio, f_chico = _fuente(19, True), _fuente(17, True), _fuente(12, False)
    _texto(d, (x_texto, MARGEN_Y - 1), _recortar_texto(f_nombre, nombre, ancho_texto),
           f_nombre, COLOR_NOMBRE)

    y_linea = MARGEN_Y + 26
    precio = formatear_precio(r.get("costo"))
    x = x_texto
    if precio:
        _texto(d, (x, y_linea), precio, f_precio, COLOR_PRECIO)
        x += int(_ancho(f_precio, precio)) + 8
    if r.get("rancio"):
        try:
            edad = int(round(float(r.get("edad") or 0)))
        except (TypeError, ValueError):
            edad = 0
        _texto(d, (x, y_linea + 4), f"datos de hace {edad} s", f_chico, COLOR_RANCIO)

    vende = str(r.get("vende") or "")
    if vende:
        _texto(d, (x_texto, y_linea + 24),
               _recortar_texto(f_chico, f"vende {vende}", ancho_texto), f_chico,
               COLOR_VENDE)

    # --- el camino: hasta 6 tiles de 28×28, el borde dice en qué punto está
    y_tiles = MARGEN_Y + ICONO + 10
    for i, t in enumerate((r.get("tiles") or [])[:MAX_TILES]):
        x0 = MARGEN_X + i * (TILE + TILE_SEP)
        caja = (x0, y_tiles, x0 + TILE - 1, y_tiles + TILE - 1)
        borde = BORDE_TILE.get(str(t.get("clase") or "despues"), BORDE_TILE["despues"])
        d.rounded_rectangle(caja, radius=7, fill=COLOR_TILE, outline=borde, width=2)
        mini = _icono_a(iconos.get(str(t.get("id") or "")), TILE - 6)
        if mini is not None:
            imagen.paste(mini, (x0 + 3, y_tiles + 3), mini)
    return imagen
