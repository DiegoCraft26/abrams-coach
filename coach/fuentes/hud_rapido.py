"""Lectura del HUD a alta frecuencia: reloj y oro desde el cuadro compartido.

Diferencia con `coach/hud.py`: aquel capturaba por su cuenta en cada lectura (415 ms de
`spectacle` por ciclo) y recortaba con cajas fijas. Aquí se usa el cuadro que ya capturó
`coach/fuentes/captura.py` y, para el oro, se busca el bloque por **color** dentro de una
banda antes de recortar, así el desplazamiento del HUD no rompe la lectura.

Las cajas viven en `config/coach.yaml` (sección `hud`) en coordenadas del escritorio y se
escalan según el tamaño real del cuadro. Nada de magia: si el HUD cambia, se recalibra.
"""
import io
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image

# Cajas por defecto para 4480×1440 con el juego en DP-2 (x=1920..4480), medidas en la
# sesión anterior: (izquierda, arriba, derecha, abajo) en coordenadas del escritorio.
# Recalibradas el 2026-11-09 con una ranked en curso: el contador de almas estaba 500 px
# a la izquierda y 200 px más abajo de donde decía la caja vieja, y el OCR leía basura.
CAJAS_DEFECTO = {
    "reloj": (3150, 8, 3265, 52),
    "banda_oro": (2480, 900, 2780, 1100),
    "oro": (2540, 958, 2720, 1012),
    "match": (4050, 1330, 4480, 1440),
}
REFERENCIA = (4480, 1440)

# Las mismas cajas, pero relativas al MONITOR del juego (2560×1440 con origen en 0,0): son
# las de arriba menos el desplazamiento de DP-2 (x − 1920). Sirven cuando el cuadro es un
# monitor suelto (1080p, 1440p, 4K) y no el escritorio dual de 4480×1440: dividir por
# 4480×1440 en una pantalla de 1920×1080 desplazaba todas las cajas a la derecha, fuera
# del HUD.
CAJAS_MONITOR = {
    "reloj": (1230, 8, 1345, 52),
    "banda_oro": (560, 900, 860, 1100),
    "oro": (620, 958, 800, 1012),
    "match": (2130, 1330, 2560, 1440),
}
REFERENCIA_MONITOR = (2560, 1440)
# Por encima de esta relación ancho/alto el cuadro es un escritorio de varios monitores
# (4480×1440 = 3,11). Un monitor suelto, incluso 21:9 (2,4), queda por debajo.
RELACION_ESCRITORIO_DUAL = 2.5
RELACION_MONITOR_MIN = 1.2

_DEFECTO_A_MONITOR = {tuple(CAJAS_DEFECTO[k]): CAJAS_MONITOR[k] for k in CAJAS_DEFECTO}

_TESSERACT_WINDOWS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def _candidatos_tesseract_windows():
    rutas = list(_TESSERACT_WINDOWS)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        rutas.append(os.path.join(local, "Programs", "Tesseract-OCR", "tesseract.exe"))
    return rutas


def tesseract_bin():
    """Ejecutable de tesseract: `TESSERACT_CMD`, el PATH o, en Windows, su instalador.

    Si no aparece en ningún sitio devuelve `"tesseract"` para que el error de siempre
    («no se encontró el comando») sea el que salga, no uno nuevo. Para saber si existe de
    verdad, `tesseract_disponible()`.
    """
    env = os.environ.get("TESSERACT_CMD")
    if env:
        return env
    encontrado = shutil.which("tesseract")
    if encontrado:
        return encontrado
    if sys.platform.startswith("win"):
        for ruta in _candidatos_tesseract_windows():
            if os.path.isfile(ruta):
                return ruta
    return "tesseract"


def tesseract_disponible():
    """True si `tesseract_bin()` apunta a algo que existe."""
    ruta = tesseract_bin()
    return bool(os.path.isfile(ruta) or shutil.which(ruta))


def _es_monitor_unico(tamano):
    """True si el cuadro es un monitor suelto (~16:9 o 16:10) y no un escritorio dual."""
    try:
        ancho, alto = float(tamano[0]), float(tamano[1])
    except (TypeError, ValueError, IndexError):
        return False
    if alto <= 0:
        return False
    return RELACION_MONITOR_MIN <= ancho / alto < RELACION_ESCRITORIO_DUAL


class MarcoPerezoso:
    """Marco sin píxeles: captura lo justo para servir las cajas que le pidan.

    Dos modos, y la diferencia se midió con el juego abierto en el menú (2026-11-15,
    GPU al 62 %):

    - **una_vez=True** (por defecto): pide el monitor del juego una sola vez (25.7 ms) y
      recorta las demás cajas en memoria (gratis).
    - **una_vez=False**: una petición por caja. Con el compositor ocupado cada una cuesta
      ~33 ms —más que el monitor entero, porque se espera al siguiente cuadro— así que
      leer reloj y oro costaba ~66 ms por ciclo.

    Con el juego cerrado el readback es tan barato (0.9–2.5 ms) que los dos modos daban
    igual y por eso el problema solo apareció al medir con el juego vivo.

    Sustituye al cuadro real sin cambiar a los lectores: solo necesitan `.crop(caja)`.
    """

    def __init__(self, capturador=None, tamano=REFERENCIA, una_vez=None, caja=None):
        self._capturar = capturador or _capturar_caja
        self._cuadro = None
        self._origen = (0, 0)
        # Con un capturador inyectado (pruebas) se respeta caja por caja; el modo de una
        # sola captura solo aplica cuando el marco captura de verdad.
        self._una_vez = (capturador is None) if una_vez is None else bool(una_vez)
        self._caja = caja
        self.size = tamano
        self.capturas = 0
        self.errores = 0

    def monitor(self):
        """Cuadro del monitor del juego (se captura una vez), o None si no se puede."""
        if self._una_vez and self._cuadro is None:
            self._cuadro, self._origen = _capturar_monitor(self._caja)
            if self._cuadro is not None:
                self.capturas += 1
        return self._cuadro

    def crop(self, caja):
        if self._una_vez:
            if self.monitor() is not None:
                # Las cajas vienen en coordenadas del escritorio; el cuadro es el
                # monitor, así que hay que descontar su origen. Si el marco ya es un
                # monitor suelto, las cajas se escalan relativas a él (ver `_escalar`).
                ox, oy = (0, 0) if _es_monitor_unico(self.size) else self._origen
                if (_es_monitor_unico(self.size)
                        and (self._cuadro.width, self._cuadro.height) != tuple(self.size)):
                    # HiDPI/Retina: las cajas están en puntos y el cuadro en píxeles.
                    fx = self._cuadro.width / max(1, self.size[0])
                    fy = self._cuadro.height / max(1, self.size[1])
                    caja = (caja[0] * fx, caja[1] * fy, caja[2] * fx, caja[3] * fy)
                return self._cuadro.crop((int(caja[0] - ox), int(caja[1] - oy),
                                          int(caja[2] - ox), int(caja[3] - oy)))
            # Si el monitor entero no se pudo, se cae a pedir la caja suelta.
        im = self._capturar(caja)
        if im is None:
            self.errores += 1
            raise OSError("KWin no entregó la caja")
        self.capturas += 1
        return im

    def metricas(self):
        return {"capturas": self.capturas, "errores": self.errores}


def _capturar_caja(caja):
    """PIL de esa caja del escritorio por el backend de este sistema, o None."""
    try:
        from . import captura_so
        x0, y0, x1, y1 = (int(v) for v in caja)
        return captura_so.capturar(x0, y0, max(1, x1 - x0), max(1, y1 - y0))
    except Exception:                                     # noqa: BLE001
        return None


def _capturar_monitor(caja=None):
    """(PIL del monitor del juego, (x0, y0)), o (None, (0, 0))."""
    try:
        from . import captura_bajo_demanda as cbd
        from . import captura_so
        caja = caja or cbd.caja_juego()
        if not caja:
            im = captura_so.capturar_escritorio()
            return (im, (0, 0)) if im is not None else (None, (0, 0))
        im = captura_so.capturar(caja[0], caja[1], caja[2], caja[3])
        return (im, (caja[0], caja[1])) if im is not None else (None, (0, 0))
    except Exception:                                     # noqa: BLE001
        return None, (0, 0)


def _escalar(caja, tamano):
    """Reescala una caja de la referencia al tamaño real del cuadro.

    Cuadro de escritorio dual (4480×1440, relación > 2,5) o caja propia de
    `config/coach.yaml`: se divide por la referencia del escritorio, como siempre. Cuadro
    de un solo monitor (1920×1080, 2560×1440, 3840×2160…) con una caja por defecto: se
    usa su versión relativa al monitor (`CAJAS_MONITOR`, 2560×1440).
    """
    if _es_monitor_unico(tamano):
        relativa = _DEFECTO_A_MONITOR.get(tuple(caja))
        if relativa is not None:
            fx = tamano[0] / REFERENCIA_MONITOR[0]
            fy = tamano[1] / REFERENCIA_MONITOR[1]
            return (int(relativa[0] * fx), int(relativa[1] * fy),
                    int(relativa[2] * fx), int(relativa[3] * fy))
    fx = tamano[0] / REFERENCIA[0]
    fy = tamano[1] / REFERENCIA[1]
    return (int(caja[0] * fx), int(caja[1] * fy), int(caja[2] * fx), int(caja[3] * fy))


# Tesseract compilado con OpenMP abre un hilo por núcleo en cada proceso, y aquí se lanzan
# dos a la vez (reloj y oro). Medido en 4 vCPU: uno solo tarda lo mismo con o sin el
# límite (82 ms), pero dos en paralelo pasan de 192 ms a 105 ms con un hilo cada uno. El
# texto leído es el mismo (es lo que recomienda Tesseract al correr varios procesos). Si
# el usuario ya fijó `OMP_THREAD_LIMIT`, se respeta.
def _entorno_tesseract():
    return {**os.environ, "OMP_THREAD_LIMIT": os.environ.get("OMP_THREAD_LIMIT", "1")}


def _otsu(recorte):
    """Umbral que mejor separa tinta de fondo en ESE recorte (Otsu).

    Un umbral fijo no sirve: con el mismo HUD, el contador de almas se lee bien a 110
    en un cuadro y solo a 140 en otro, porque el brillo del borde cambia con la escena.
    Otsu lo calcula por recorte, así la lectura no depende de acertar la constante.
    """
    hist = recorte.histogram()
    total = sum(hist)
    if not total:
        return 140
    suma = sum(i * h for i, h in enumerate(hist))
    peso_fondo = 0
    suma_fondo = 0
    mejor, umbral = -1.0, 140
    for i, h in enumerate(hist):
        peso_fondo += h
        if not peso_fondo:
            continue
        peso_frente = total - peso_fondo
        if not peso_frente:
            break
        suma_fondo += i * h
        media_fondo = suma_fondo / peso_fondo
        media_frente = (suma - suma_fondo) / peso_frente
        varianza = peso_fondo * peso_frente * (media_fondo - media_frente) ** 2
        if varianza > mejor:
            mejor, umbral = varianza, i
    return umbral


def _ocr(imagen, caja, escala=6, whitelist="0123456789:", psm="7", umbral=140):
    """OCR de un recorte con el preprocesado que se midió como mejor (130 ms/12 números).

    Antes era `autocontrast` + `invert`, y contra el HUD real del juego fallaba: el reloj
    salía vacío o como «7 5» (medido el 2026-11-09 con la partida abierta). Con un umbral
    sobre el brillo el mismo recorte lee «9:15» sin error. El texto del HUD es blanco
    sobre fondo oscuro, así que no hay que invertir. Con `umbral=None` se usa Otsu.
    """
    recorte = imagen.crop(caja).convert("L")   # spectacle entrega RGBA
    recorte = recorte.resize((recorte.width * escala, recorte.height * escala),
                             Image.LANCZOS)
    corte = _otsu(recorte) if umbral is None else umbral
    recorte = recorte.point(lambda p: 255 if p > corte else 0)
    return ocr_png(recorte, ["--psm", psm, "-c", f"tessedit_char_whitelist={whitelist}"]).strip()


def ocr_png(imagen, opciones, timeout=10):
    """Texto que Tesseract lee en `imagen` (PIL). Lo usan también el marcador y el lector.

    El PNG va por la entrada estándar (`tesseract stdin`), no por un archivo temporal:
    son los mismos bytes, así que la lectura es la misma, y se ahorra crear, escribir y
    borrar un archivo en cada lectura (~2 ms). Tampoco hay nombre que dos hebras o dos
    procesos puedan pisarse (el reloj y el oro se leen en paralelo; con un archivo
    compartido una hebra leía la imagen de la otra: 3,807 donde decía 9,801).
    """
    png = io.BytesIO()
    imagen.save(png, format="PNG")
    salida = subprocess.run([tesseract_bin(), "stdin", "stdout", *opciones],
                            input=png.getvalue(), capture_output=True, timeout=timeout,
                            env=_entorno_tesseract()).stdout
    return salida.decode("utf-8", "replace")


def _parecido(pixel, color, tolerancia):
    return all(abs(p - c) <= tolerancia for p, c in zip(pixel, color))


def detectar_bloque_oro(cuadro, banda, color=None, tolerancia=40, minimo=8):
    """Caja del número de oro dentro de la banda, buscando por color.

    Sin color configurado devuelve None y el llamador usa la caja fija: no se inventa una
    detección que no se pueda sostener.
    """
    if not color:
        return None
    zona = cuadro.crop(banda).convert("RGB")
    ancho, alto = zona.size
    paso = 2                       # muestreo: 4× más rápido y sobra para un bloque grande
    # Lo mismo que recorrer píxel a píxel con `_parecido` (mismos píxeles muestreados, misma
    # comparación por canal), pero con numpy: ~5 ms → <1 ms en la banda por defecto.
    canales = min(3, len(color))
    muestra = np.asarray(zona)[::paso, ::paso, :canales].astype(np.int32)
    referencia = np.asarray(list(color)[:canales], dtype=np.float64)
    parecidos = (np.abs(muestra - referencia) <= tolerancia).all(axis=2)
    ys, xs = np.nonzero(parecidos)
    if len(xs) < minimo:
        return None
    x0, x1 = int(xs.min()) * paso, int(xs.max()) * paso
    y0, y1 = int(ys.min()) * paso, int(ys.max()) * paso
    if (x1 - x0) < 6 or (y1 - y0) < 6:
        return None
    margen = 6
    return (banda[0] + max(0, x0 - margen), banda[1] + max(0, y0 - margen),
            banda[0] + min(ancho, x1 + margen), banda[1] + min(alto, y1 + margen))


def _cuadro_a_leer(cuadro, cajas):
    """El monitor ya capturado si las cajas son las de defecto; si no, el mismo cuadro.

    `MarcoPerezoso.size` es el tamaño del escritorio, cacheado varios minutos. Escalar por
    él solo acierta en 4480×1440: con dos monitores iguales, o tras cambiar la resolución,
    el recorte caía fuera del HUD y el reloj desaparecía sin ningún error. El tamaño del
    monitor capturado no se puede quedar viejo. Las cajas propias de `coach.yaml` sí están
    en coordenadas del escritorio y siguen por `MarcoPerezoso.crop`.

    Capturar aquí, antes de lanzar las dos hebras, evita además que cada una pida su
    propio monitor.
    """
    if not isinstance(cuadro, MarcoPerezoso):
        return cuadro
    monitor = cuadro.monitor()
    de_defecto = all(tuple(cajas[k]) == CAJAS_DEFECTO[k]
                     for k in ("reloj", "banda_oro", "oro"))
    if monitor is not None and de_defecto and _es_monitor_unico(monitor.size):
        return monitor
    return cuadro


def leer(cuadro, cajas=None, color_oro=None, tolerancia=40):
    """Devuelve {'t', 'oro', 'ms_reloj', 'ms_oro', 'caja_oro'} y los tiempos reales.

    Si falla el OCR del oro, el reloj se devuelve igual y el motivo va en `error_oro`.
    """
    cajas = {**CAJAS_DEFECTO, **(cajas or {})}
    cuadro = _cuadro_a_leer(cuadro, cajas)
    tamano = cuadro.size
    salida = {"t": None, "oro": None, "caja_oro": "fija",
              "ms_reloj": None, "ms_oro": None, "error_oro": None}

    # Reloj y oro son dos recortes independientes: se leen en paralelo. Tesseract tarda
    # ~90 ms solo en arrancar, así que en serie el ciclo era 269 ms y en paralelo baja a
    # lo que tarda el más lento.
    def _reloj():
        t0 = time.perf_counter()
        texto = _ocr(cuadro, _escalar(cajas["reloj"], tamano), 6, "0123456789:", "7")
        # Segundos de 00 a 59: «9:75» es una mala lectura, no las 10:15.
        m = re.search(r"(\d{1,2}):([0-5]\d)", texto)
        return (int(m.group(1)) * 60 + int(m.group(2)) if m else None,
                round((time.perf_counter() - t0) * 1000, 1))

    def _oro():
        t0 = time.perf_counter()
        caja = detectar_bloque_oro(cuadro, _escalar(cajas["banda_oro"], tamano),
                                   color_oro, tolerancia)
        origen = "color" if caja else "fija"
        if not caja:
            caja = _escalar(cajas["oro"], tamano)
        texto = _ocr(cuadro, caja, 4, "0123456789,", "7")
        # La caja recorta solo la línea del número grande (la de «| 1789» queda fuera),
        # así que el último número del recorte es el bueno.
        numeros = re.findall(r"\d[\d,]*", texto)
        valor = None
        if numeros:
            try:
                valor = int(numeros[-1].replace(",", ""))
            except ValueError:
                valor = None
        return valor, origen, round((time.perf_counter() - t0) * 1000, 1)

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_reloj = pool.submit(_reloj)
        f_oro = pool.submit(_oro)
        t, ms_reloj = f_reloj.result()
        try:
            oro, origen, ms_oro = f_oro.result()
        except Exception as exc:                          # noqa: BLE001
            oro, origen, ms_oro = None, "fija", None
            salida["error_oro"] = f"{type(exc).__name__}: {exc}"

    salida.update({"t": t, "oro": oro, "caja_oro": origen,
                   "ms_reloj": ms_reloj, "ms_oro": ms_oro})
    return salida


def leer_actual(max_edad_s=2.0, cajas=None, color_oro=None):
    """Lee el último cuadro de la captura compartida, con su edad."""
    from . import captura
    cuadro, edad = captura.global_().ultimo(max_edad_s)
    if cuadro is None:
        return None
    datos = leer(cuadro, cajas, color_oro)
    datos["edad_captura_s"] = round(edad, 3) if edad is not None else None
    return datos
