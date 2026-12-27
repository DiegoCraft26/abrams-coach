"""Puente: carga datos y expone analizar(estado_dict)."""
import time
from . import catalogo, conocimiento_heroe, motor
from .estado import Estado, validar

# Rango de almas de una partida real. Fuera de esto el dato es una mala lectura, y
# pasarlo a la decisión produce consejos con una economía inventada (QA, 2026-11-07).
ALMAS_MIN, ALMAS_MAX = 0, 200000


def sanear_almas(d):
    """Acota las almas imposibles al rango de una partida real, dejando constancia.

    No basta con que `validar()` lo detecte: el valor seguía llegando a la economía, al
    estado táctico y al panel. Se acota (no a `None`) para que la decisión sea la misma
    que con el valor razonable más cercano y no dependa de por dónde llegó la basura;
    el aviso queda en `notas` y la confianza ya baja por `validar()`.
    """
    if not isinstance(d, dict):
        return d
    d = dict(d)
    avisos = []

    def limpiar(jugador, etiqueta):
        if not isinstance(jugador, dict):
            return jugador
        jugador = dict(jugador)
        valor = jugador.get("almas")
        if valor is None:
            return jugador
        try:
            numero = float(valor)
        except (TypeError, ValueError):
            jugador["almas"] = ALMAS_MIN
            avisos.append(f"{etiqueta}: almas no numéricas ({valor!r}), se toman "
                          f"{ALMAS_MIN}")
            return jugador
        if numero != numero:                      # NaN
            jugador["almas"] = ALMAS_MIN
            avisos.append(f"{etiqueta}: almas NaN, se toman {ALMAS_MIN}")
            return jugador
        acotado = min(max(numero, ALMAS_MIN), ALMAS_MAX)
        if acotado != numero:
            avisos.append(f"{etiqueta}: almas {numero:g} fuera de rango, se toman {acotado:g}")
        jugador["almas"] = int(acotado)
        return jugador

    d["yo"] = limpiar(d.get("yo") or {}, "yo")
    for clave in ("aliados", "enemigos"):
        if isinstance(d.get(clave), list):
            d[clave] = [limpiar(x, clave) for x in d[clave]]
    if avisos:
        d["notas"] = list(d.get("notas") or []) + avisos
    return d


def _es_vivo(d):
    """¿El estado que llega es de ahora?

    El panel se mira entre peleas: un corte histórico calculado con un estado de hace
    medio minuto se leería como si la partida fuera por ahí. Se apaga por dos vías, la
    marca explícita (`rancio`, la pone el bucle que sirve) y la edad real (`edad_s`).
    """
    if not isinstance(d, dict) or d.get("rancio"):
        return False
    edad = d.get("edad_s")
    return not (isinstance(edad, (int, float)) and not isinstance(edad, bool) and edad > motor.EDAD_RANCIO_S)


class Motor:
    def __init__(self, cfg=None, conocimiento=None):
        self.cat = catalogo.cargar()
        # Conocimiento de Abrams por defecto (lo que leen las herramientas y las pruebas);
        # en partida se elige por el héroe del estado (`conocimiento_para`). `conocimiento`
        # lo fija para todos los héroes (pruebas y comparaciones con datos anteriores).
        self._fijo = conocimiento
        self.conoc = conocimiento or conocimiento_heroe.cargar(conocimiento_heroe.HERO_ABRAMS)
        self.cfg = dict(motor.CFG_DEFECTO)
        if cfg:
            self.cfg.update(cfg)
        self.ultimo_ms = 0.0
        # Memoria del bucle: el objetivo vigente, para que el panel no salte entre dos
        # compras casi empatadas (histéresis dentro del motor, no sobre la tarjeta sola).
        self.memoria = {}
        self._hero_memoria = None
        # El ajuste de counters de Abrams (~20 ms) se hacía en la PRIMERA decisión, que
        # así pasaba de 20 ms. Se adelanta a la construcción, que ocurre al arrancar. Es
        # un caché: no cambia ninguna decisión, y si fallara la decisión lo recalcula.
        try:
            motor.interaccion_counters(self.conoc)
        except Exception:                                 # noqa: BLE001
            pass

    def conocimiento_para(self, heroe):
        """Conocimiento del héroe del estado; Abrams si no se reconoce o no hay héroe."""
        if self._fijo is not None or not heroe:
            return self.conoc
        return conocimiento_heroe.cargar(heroe)

    def estado_desde(self, d):
        return Estado.desde_dict(sanear_almas(d))

    def analizar_dict(self, d):
        t0 = time.perf_counter()
        d = sanear_almas(d)
        e = Estado.desde_dict(d)
        problemas = validar(e)
        if problemas:
            e.notas = list(e.notas) + problemas
            e.confianza = min(e.confianza, 0.5)
        # El héroe llega como lo anuncia la fuente (nombre, nombre interno del juego, id):
        # se normaliza una vez para que conocimiento, apertura e hitos sean los de ese héroe.
        canonico = conocimiento_heroe.nombre_canonico(e.yo.heroe)
        if canonico:
            e.yo.heroe = canonico
        conoc = self.conocimiento_para(e.yo.heroe)
        if self._hero_memoria != conoc.get("hero_id"):
            self.memoria.clear()
            self._hero_memoria = conoc.get("hero_id")
        r = motor.recomendar(e, conoc, self.cat, self.cfg, vivo=_es_vivo(d),
                             memoria=self.memoria)
        r["ms"] = round((time.perf_counter() - t0) * 1000, 2)
        r["notas"] = e.notas
        r["heroe"] = e.yo.heroe
        r["fuente"] = e.fuente
        self.ultimo_ms = r["ms"]
        return r
