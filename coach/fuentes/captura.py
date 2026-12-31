"""Captura compartida del escritorio, de alta frecuencia.

Por qué existe: capturar la pantalla cuesta, y si cada lector captura por su cuenta el
ciclo se multiplica. Aquí hay **un** hilo capturando y todos los lectores miran el último
cuadro.

Medido en la máquina de desarrollo, escritorio 4480×1440:
    `spectacle -f` (método viejo) .... 415 ms + 71 ms de abrir el PNG
    KWin CaptureWorkspace ............ 34 ms en frío, 38 ms de mediana ya en el ciclo
    tesseract (recorte) .............. 94 ms

Con KWin el ciclo baja de ~490 ms a ~40 ms. El intervalo por defecto es 0.5 s (2 Hz):
el reloj del HUD cambia una vez por segundo y el marcador se lee del último cuadro, así
que capturar a 5.5 Hz solo gastaba GPU en recomponer cuadros. Si KWin no contesta en
300 ms, se cae a `spectacle` como antes.

El hilo no se enciende solo: lo enciende `coach.nucleo_vivo.hilo_hud` cuando hay juego
abierto y lo para cuando no, que es cuando no hay nada que leer.
"""
import os
import statistics
import sys
import subprocess
import tempfile
import threading
import time

from PIL import Image

# La elección de backend (KWin, grim, gnome-screenshot, mss, DXGI...) vive en
# `captura_so`. Se importa aparte para que un gi/KWin roto no tumbe el arranque.
try:                                        # pragma: no cover - depende de la plataforma
    from . import captura_so
except Exception:                           # noqa: BLE001
    captura_so = None

RUTA_CUADRO = os.path.join(tempfile.gettempdir(), "abrams-cuadro.png")
ESPECTACLE = ["spectacle", "-b", "-n", "-f", "-o"]


class CapturaCompartida:
    """Un hilo que captura sin parar y publica el último cuadro con su hora."""

    def __init__(self, ruta=RUTA_CUADRO, intervalo=0.5, comando=None, backend=None):
        self.ruta = ruta
        self.intervalo = intervalo
        self.comando = comando      # None = KWin; una lista = ese comando y su archivo
        # `backend` es una función sin argumentos que devuelve PIL o None. Se pide el
        # backend de este sistema/escritorio aquí y, si no hay ninguno, esta línea lanza
        # con el motivo (mejor al arrancar que un cuadro vacío durante la partida).
        if backend is None and comando is None and captura_so is not None:
            try:
                backend = captura_so.backend()
            except RuntimeError:
                # En Windows la falta de captura debe verse al arrancar. En Linux/macOS
                # una máquina sin backend (CI sin pantalla, GNOME sin gnome-screenshot)
                # puede construir el objeto y simplemente no publicar cuadros; el
                # diagnóstico real lo da `listo`, no un traceback en un test o en el hilo.
                if sys.platform.startswith("win"):
                    raise
                backend = None
        self.backend = backend
        self.lock = threading.Lock()
        self.cuadro = None          # PIL.Image del último cuadro válido
        self.ts = 0.0               # cuándo se terminó de capturar
        self.capturas = 0
        self.fallos = 0
        self.ms = []                # últimas 40 duraciones de captura
        self._parar = threading.Event()
        self._hilo = None
        self.ultimo_error = None

    # ------------------------------------------------------------------
    def arrancar(self):
        if self._hilo and self._hilo.is_alive():
            return self
        self._hilo = threading.Thread(target=self._bucle, daemon=True)
        self._hilo.start()
        return self

    def parar(self):
        self._parar.set()

    def _cuadro(self):
        """Un cuadro del escritorio: backend inyectado, KWin (~35 ms) o el comando."""
        if self.backend is not None:
            im = self.backend()
            return im.convert("RGB") if im is not None else None
        if self.comando is None:
            return None
        subprocess.run((self.comando or ESPECTACLE) + [self.ruta], check=True, timeout=10,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cuadro = Image.open(self.ruta)
        cuadro.load()
        return cuadro

    def _bucle(self):
        while not self._parar.is_set():
            t0 = time.perf_counter()
            try:
                cuadro = self._cuadro()
                if cuadro is None:          # backend sin cuadro nuevo: no se publica
                    time.sleep(self.intervalo)
                    continue
                dur = (time.perf_counter() - t0) * 1000
                with self.lock:
                    self.cuadro = cuadro
                    self.ts = time.time()
                    self.capturas += 1
                    self.ms = (self.ms + [dur])[-40:]
                del cuadro
            except Exception as exc:                            # noqa: BLE001
                self.ultimo_error = f"{type(exc).__name__}: {exc}"
                with self.lock:
                    self.fallos += 1
                time.sleep(min(2.0, self.intervalo + 0.2))
            time.sleep(self.intervalo)

    # ------------------------------------------------------------------
    def ultimo(self, max_edad_s=2.0):
        """(cuadro, edad_en_segundos) o (None, None) si no hay nada fresco."""
        with self.lock:
            if self.cuadro is None:
                return None, None
            edad = time.time() - self.ts
            if max_edad_s is not None and edad > max_edad_s:
                return None, edad
            return self.cuadro, edad

    def metricas(self):
        with self.lock:
            ms = list(self.ms)
            return {
                "capturas": self.capturas,
                "fallos": self.fallos,
                "ms_mediana": round(statistics.median(ms), 1) if ms else None,
                "ms_p95": round(sorted(ms)[int(len(ms) * 0.95)], 1) if len(ms) >= 4 else None,
                "edad_s": round(time.time() - self.ts, 2) if self.ts else None,
                "error": self.ultimo_error,
            }


_INSTANCIA = None
_LOCK = threading.Lock()


def global_():
    """Instancia única por proceso (la captura es cara como para tener varias)."""
    global _INSTANCIA
    with _LOCK:
        if _INSTANCIA is None:
            _INSTANCIA = CapturaCompartida().arrancar()
        return _INSTANCIA


def metricas_si_arriba():
    """Métricas de la captura si ya está arriba; {} si no. No la arranca.

    Pedir métricas para el panel no puede encender un hilo que captura el escritorio
    entero: eso costaba ~10 % de un núcleo solo por rellenar un número.
    """
    inst = _INSTANCIA
    return inst.metricas() if inst is not None else {}
