"""Filtro de estabilidad: detecta lecturas imposibles y evita que el panel parpadee."""
import time
from collections import deque


# Todo lo que describe «qué comprar ahora»: viaja junto o no viaja.
BLOQUE_DECISION = ("recomendaciones", "decision", "camino", "plan", "objetivo", "venta",
                   "ventas", "bolsillo", "slots", "categorias", "inventario")


class Estabilizador:
    def __init__(self, margen_cambio=0.8, repeticiones=2, ventana=6, quietud_s=10.0):
        self.margen = margen_cambio
        self.repeticiones = repeticiones
        self.historial = deque(maxlen=ventana)
        self.anterior = None          # última salida buena
        self.items_anterior = None    # inventario con el que se decidió `anterior`
        self.actual = None            # recomendación fijada
        self.contador = 0
        self.tiempo_quieto = 0
        self.quietud_s = quietud_s
        self.cambio_ts = 0.0

    # ---------- detección de errores de lectura ----------
    def anomalias(self, estado):
        problemas = []
        almas = estado.yo.almas
        t = estado.t
        ult = self.historial[-1] if self.historial else None

        if ult:
            t_ant, almas_ant = ult
            if t is not None and t_ant is not None:
                if t < t_ant - 2:
                    problemas.append("el reloj retrocedió")
                elif t == t_ant:
                    self.tiempo_quieto += 1
                    if self.tiempo_quieto >= 4:
                        problemas.append("el reloj no avanza")
                else:
                    self.tiempo_quieto = 0
            if almas is not None and almas_ant is not None:
                subida = almas - almas_ant
                if subida > 12000:
                    problemas.append(f"salto imposible de almas (+{subida:,})")
                if subida < -12000:
                    problemas.append(f"caída imposible de almas ({subida:,})")
        else:
            self.tiempo_quieto = 0

        if almas is not None and almas < 0:
            problemas.append("almas negativas")
        if t is not None and t > 5400:
            problemas.append("tiempo fuera de rango")
        self.historial.append((t, almas))
        return problemas

    # ---------- cuántas lecturas seguidas dicen lo mismo ----------
    def _fijar_actual(self, nuevo, ahora):
        self.actual, self.contador = nuevo, 1
        self.cambio_ts = ahora

    def fijar(self, salida):
        """Solo MIDE la estabilidad; ya no reordena `recomendaciones`.

        Antes retenía la tarjeta anterior hasta 10 s mientras `decision`, `camino` y `plan`
        ya traían el objetivo nuevo: el panel enseñaba un ítem arriba y otro (en verde) en
        la tira de pasos (reportado el 2026-12-06). La histéresis ahora vive dentro del
        motor (`politica.decidir`, memoria del objetivo vigente), que da una sola decisión
        coherente en todas sus salidas.
        """
        recos = salida.get("recomendaciones") or []
        if not recos:
            self.actual = None
            self.contador = 0
            return salida
        nuevo = recos[0]
        ahora = time.time()
        if self.actual is not None and nuevo["id"] == self.actual["id"]:
            self.contador += 1
        else:
            self._fijar_actual(nuevo, ahora)
        self.actual = nuevo
        salida["estable"] = self.contador >= self.repeticiones
        return salida

    def procesar(self, estado, salida):
        # en modo demo la partida se reinicia en bucle: no es una lectura rota
        if estado.fuente == "simulado":
            self.historial.clear()
            self.tiempo_quieto = 0
        problemas = self.anomalias(estado)
        items = {str(i) for i in estado.yo.items or []}
        if problemas:
            salida["notas"] = list(salida.get("notas") or []) + problemas
            salida["confianza"] = min(salida.get("confianza", 1.0), 0.35)
            salida["lectura_dudosa"] = True
            # Si el inventario cambió, el bloque anterior ya no vale: pedía ítems recién
            # comprados tras un salto del stream (auditoría 2026-12-09, #6) o los de la
            # partida anterior al empezar otra. Se deja la decisión nueva, marcada dudosa.
            if self.anterior and items == self.items_anterior:
                # Se congela la decisión ENTERA: tarjeta, camino, plan y venta salen de la
                # misma lectura; repetir solo `recomendaciones` los desalineaba.
                for k in BLOQUE_DECISION:
                    if k in self.anterior:
                        salida[k] = self.anterior[k]
        else:
            salida["lectura_dudosa"] = False
            salida = self.fijar(salida)
            self.anterior = salida
            self.items_anterior = items
        salida["ts"] = time.time()
        return salida
