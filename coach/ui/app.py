#!/usr/bin/env python3
"""Ventana del Deadlock Coach: una sola acción principal y el contexto alrededor.

Responsive de verdad, por ancho disponible (no por coordenadas fijas):

  < 1000 px  una columna; tarjeta de acción y camino arriba. Lo secundario (enemigos,
             equipo, ventas, compras, tendencia) se pliega tras el botón «Más»
  1000-1359  dos columnas (acción/camino/inventario + enemigos)
  >= 1360    tres columnas (principal, contexto y lateral)

El tamaño y la posición se recuerdan en ~/.config/abrams-coach/ui.json.
Los datos llegan por `/api/estado` en un hilo aparte: la UI nunca bloquea el refresco.
"""
import hashlib
import json
import threading
import time
import urllib.request

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

from . import preferencias
from .. import identidad
from .componentes.amenaza import Amenaza, peor_amenaza
from .componentes.base import Limite
from .componentes.cabecera import Header
from .componentes.compras import PurchaseFeed
from .componentes.enemigos import EnemyGrid
from .componentes.equipo import Equipo
from .componentes.inventario import Inventory
from .componentes.pie import StatusBar
from .componentes.plan import BuildPlan
from .componentes.recomendacion import RecommendationCard
from .componentes.riesgo import Riesgo
from .componentes.tendencia import TrendChart
from .componentes.ventas import Ventas

# Umbrales por ancho real: la tarjeta mide como mucho 640 y la columna de contexto
# pide 300. Por debajo de 1,000 no caben las dos sin pisarse; las tres columnas
# necesitan 640 + 300 + 280 + separaciones.
ANCHO_ANGOSTO = 1000
ANCHO_AMPLIO = 1360
ALTO_COMPACTO = 720      # por debajo de esto se ocultan las secciones secundarias
ANCHO_XS = 480           # bajo esto: 3 tiles, cabecera y tarjeta compactas, 6 slots por fila
ANCHO_SM = 640           # bajo esto: 4 tiles; desde aquí 5 tiles y 12 slots en una fila
ANCHO_MIN = 320          # ancho mínimo de la ventana: de aquí hacia arriba no se recorta nada
TOPE_COLUMNA = 640       # una columna no pasa de este ancho (se centra en monitores grandes)
MARGEN = 12


def clase_ancho(ancho):
    """«xs» (<480), «sm» (<640) o «md»: la clase CSS y el reparto dependen solo de esto."""
    ancho = int(ancho or 960)
    return "xs" if ancho < ANCHO_XS else "sm" if ancho < ANCHO_SM else "md"


def pasos_por_ancho(ancho):
    """Tiles del camino que caben sin recortes: 3 / 4 / 5."""
    return {"xs": 3, "sm": 4, "md": 5}[clase_ancho(ancho)]


def slots_por_ancho(ancho):
    """(lado, columnas) del inventario. Bajo 640 px son 2 filas de 6; el lado se ajusta
    para que las 6 columnas quepan aun con la barra de scroll vertical."""
    ancho = int(ancho or 960)
    if ancho >= ANCHO_SM:
        return 44, 12
    util = ancho - 2 * MARGEN - 16 - 24          # márgenes, barra de scroll y 5 huecos
    return max(30, min(44, util // 6)), 6


def _leer_css():
    """CSS del paquete; si falta, el panel sigue con el tema del sistema."""
    import os
    ruta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tema.css")
    with open(ruta, "rb") as f:
        return f.read()


def marcar_rancio(datos, error, edad, intervalo=1.0):
    """Marca el dato como viejo cuando el servidor dejó de responder.

    Aislado para poder probarlo sin GTK: es la regla que impedía que el panel dijera
    «en vivo» con las cifras congeladas. Devuelve (datos, firma_extra); si no aplica,
    devuelve los datos tal cual y None.
    """
    if not isinstance(datos, dict) or not error or edad is None:
        return datos, None
    if edad <= max(3.0, 2.0 * float(intervalo or 1.0)):
        return datos, None
    copia = dict(datos)
    copia["rancio"] = True
    copia["edad_s"] = round(float(edad), 1)
    copia["mensaje"] = f"sin respuesta del coach hace {int(edad)} s"
    return copia, f"sin-respuesta-{int(edad // 5)}"


class Sondeo(threading.Thread):
    """Pide /api/estado cada segundo sin bloquear GTK.

    El panel anterior hacía `urlopen` dentro del bucle de GTK con timeout de 2 s: si el
    servidor tardaba, la ventana se quedaba congelada y dejaba de repintar.
    """

    def __init__(self, url, intervalo=1.0):
        super().__init__(daemon=True)
        self.url = url.rstrip("/") + "/api/estado"
        self.intervalo = intervalo
        self.lock = threading.Lock()
        self.datos = None
        self.error = None
        self.firma = None
        self.ts_ok = None          # instante de la última respuesta buena
        self.parar = False
        self._ultimo_error_log = 0.0

    def run(self):
        while not self.parar:
            t0 = time.perf_counter()
            try:
                req = urllib.request.Request(self.url,
                                             headers=identidad.cabeceras(Accept="application/json"))
                with urllib.request.urlopen(req, timeout=5) as r:
                    datos = json.load(r)
                firma = hashlib.blake2b(
                    json.dumps(datos, sort_keys=True, default=str).encode(),
                    digest_size=8).hexdigest()
                with self.lock:
                    self.datos, self.error, self.firma = datos, None, firma
                    self.ts_ok = time.time()
            except Exception as exc:                       # noqa: BLE001
                with self.lock:
                    self.error = str(exc)
                # Deja rastro para saber si el panel perdió el hilo de verdad o solo
                # fue una lectura lenta; el refresco no debe bloquear la UI.
                ahora = time.time()
                if ahora - self._ultimo_error_log > 10:
                    self._ultimo_error_log = ahora
                    print(f"{time.strftime('%H:%M:%S')} sin respuesta: {exc}",
                          flush=True)
                # Coach apagado o reiniciándose: se pinta lo último que quedó guardado,
                # con su edad y marcado como guardado. Una pantalla vacía no informa.
                if self.datos is None:
                    try:
                        from coach.estado_guardado import como_respaldo
                        respaldo = como_respaldo()
                    except Exception:                  # noqa: BLE001
                        respaldo = None
                    if respaldo is not None:
                        with self.lock:
                            self.datos = respaldo
            time.sleep(max(0.1, self.intervalo - (time.perf_counter() - t0)))

    def ultimo(self):
        with self.lock:
            return self.datos, self.error, self.firma

    def edad_ok_s(self):
        """Segundos desde la última respuesta buena del servidor (None si nunca hubo)."""
        with self.lock:
            return None if self.ts_ok is None else (time.time() - self.ts_ok)


class Panel(Gtk.ApplicationWindow):
    def __init__(self, app, url="http://127.0.0.1:8090", breakpoint="auto", intervalo=1.0,
                 tamano=None):
        prefs = preferencias.cargar()
        super().__init__(application=app, title="Deadlock Coach")
        self.add_css_class("coach")
        self.url = url
        self.prefs = prefs
        self.forzado = None if breakpoint in (None, "auto") else breakpoint
        ancho, alto = tamano or (prefs["ancho"], prefs["alto"])
        self.set_default_size(int(ancho), int(alto))
        self.set_size_request(ANCHO_MIN, 300)
        if prefs.get("maximizado"):
            self.maximize()

        self.sondeo = Sondeo(url, intervalo)
        self.sondeo.start()

        self._modo = None
        self._firma = None
        self._clase = None
        self._mas_abierto = False
        self._construir()

        self.connect("close-request", self._al_cerrar)
        self.connect("notify::default-width", self._al_redimensionar)
        GLib.timeout_add(700, self._refrescar)

    # ------------------------------------------------------------------ construcción
    def _construir(self):
        self.raiz = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=MARGEN)
        for lado in ("top", "bottom", "start", "end"):
            getattr(self.raiz, f"set_margin_{lado}")(MARGEN)
        self.set_child(self.raiz)

        self.cabecera = Header()
        self.raiz.append(self.cabecera)

        # componentes (se reparten entre columnas según el ancho)
        self.recomendacion = RecommendationCard()
        self.recomendacion.actualizar({"listo": False, "mensaje": "conectando al coach"})
        self.inventario = Inventory()
        self.enemigos = EnemyGrid()
        self.compras = PurchaseFeed()
        self.plan = BuildPlan()
        self.tendencia = TrendChart()
        self.ventas = Ventas()
        self.equipo = Equipo()
        self.pie = StatusBar()
        self.riesgo = Riesgo()
        self.amenaza = Amenaza()
        self.btn_mas = Gtk.Button(label="Más ▾")
        self.btn_mas.add_css_class("boton")
        self.btn_mas.connect("clicked", self._alternar_mas)

        # el cuerpo va en un scrolled: si el monitor es 800×600 no se pierde nada
        self.desplazable = Gtk.ScrolledWindow()
        self.desplazable.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.desplazable.set_vexpand(True)
        self.cuerpo = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        # Alto = el que pide el contenido, no el del visor. Con valign FILL el Box
        # horizontal medía el ANCHO de sus columnas «para el alto del visor» y, cuando el
        # contenido era más alto, los textos con salto de línea pedían más ancho (a 1000 px
        # la columna principal salía de 640 a 714 y empujaba la lateral fuera de la ventana).
        self.cuerpo.set_vexpand(False)
        self.cuerpo.set_valign(Gtk.Align.START)
        # `Limite` pone el tope de ancho sin imponer un mínimo (antes: set_size_request).
        self.limite = Limite(self.cuerpo, TOPE_COLUMNA)
        self.desplazable.set_child(self.limite)
        self.raiz.append(self.desplazable)

        self.barra_pie = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.pie.set_hexpand(True)
        self.barra_pie.append(self.pie)
        self.raiz.append(self.barra_pie)

        self._atajos()
        self._aplicar_ancho(self._ancho_actual())
        self._aplicar_modo(self.forzado or self._modo_por_ancho(
            self.get_width() or self.prefs["ancho"]))

    def _aplicar_ancho(self, ancho):
        """Todo lo que depende del ancho y no de las columnas. Devuelve True si cambió."""
        clase = clase_ancho(ancho)
        lado, columnas = slots_por_ancho(ancho)
        firma = (clase, lado, columnas)
        if firma == getattr(self, "_firma_ancho", None):
            return False
        self._firma_ancho = firma
        for c in ("xs", "sm", "md"):
            self.remove_css_class(c)
        self.add_css_class(clase)
        self._clase = clase
        compacto = clase == "xs"
        self.cabecera.set_compacto(compacto)
        self.recomendacion.set_compacto(compacto)
        self.enemigos.set_compacto(compacto)
        self.pie.set_compacto(compacto or int(ancho or 960) < ANCHO_ANGOSTO)
        self.plan.set_max_pasos(pasos_por_ancho(ancho))
        self.inventario.set_lado(lado, columnas=columnas)
        self._firma = None            # repinta con la forma nueva
        return True

    def _alternar_mas(self, *_):
        self._mas_abierto = not self._mas_abierto
        self._pintar_mas()

    def _pintar_mas(self):
        caja = getattr(self, "mas_caja", None)
        if caja is not None:
            caja.set_visible(self._mas_abierto)
        self.btn_mas.set_label("Menos ▴" if self._mas_abierto else "Más ▾")

    def _seccion(self, rotulo, widget, clase_extra=""):
        caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        if clase_extra:
            caja.add_css_class(clase_extra)
        if rotulo:
            from .componentes.base import etiqueta
            caja.append(etiqueta(rotulo, "rotulo"))
        caja.append(widget)
        return caja

    def _es_compacto(self):
        alto = self.get_height() or (self.get_default_size()[1] if self.get_default_size() else 0)
        return bool(alto and alto < ALTO_COMPACTO)

    @staticmethod
    def _fija(columna, ancho):
        """Columna de ancho propio, independiente del alto (ver `Limite`)."""
        env = Limite(columna, ancho)
        env.set_hexpand(False)
        env.set_vexpand(False)
        env.set_valign(Gtk.Align.START)
        return env

    def _relleno(self):
        """Empuja el contenido hacia arriba cuando la ventana es más alta que el panel."""
        caja = Gtk.Box()
        caja.set_vexpand(True)
        return caja

    def _columna(self):
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        col.set_hexpand(True)
        col.set_vexpand(True)
        col.set_valign(Gtk.Align.FILL)
        return col

    def _aplicar_modo(self, modo):
        """Reparte los componentes según el ancho. Solo se hace al cambiar de modo."""
        modo = modo or "angosto"
        if modo == self._modo and getattr(self, "_compacto", None) == self._es_compacto():
            return
        self._modo = modo
        self._compacto = self._es_compacto()

        from .componentes.base import desacoplar, vaciar
        vaciar(self.cuerpo)
        for comp in (self.recomendacion, self.inventario, self.enemigos,
                     self.compras, self.plan, self.tendencia, self.ventas,
                     self.equipo, self.riesgo, self.amenaza, self.btn_mas):
            desacoplar(comp)

        principal = self._columna()
        # La columna principal no se come el ancho sobrante: la tarjeta mide 640 y el
        # contexto va pegado a ella, no empujado al borde del monitor.
        principal.set_hexpand(False)
        contexto = self._columna()
        lateral = self._columna()

        # Inventario: lado y columnas salen del ANCHO (`slots_por_ancho`), no del modo.
        # La tarjeta no se estira por encima del tope de `Limite` (640 en una columna).
        self.recomendacion.set_vexpand(False)
        # La tendencia NO se estira: con vexpand se comía ~630 px de alto a 1920x1080
        # para dos polilíneas (medido en QA). Alto fijo y el sobrante va a un relleno.
        self.tendencia.set_vexpand(False)
        self.tendencia.set_size_request(-1, 170)

        angosto = modo == "angosto"
        # El ancho útil lo fija `Limite` (columna principal 640 + las laterales): el
        # cuerpo lo llena y la principal se queda con lo que sobra. Centrar por ancho
        # natural dejaba columnas más anchas que la ventana a ~1000 px.
        self.limite.set_maximo({"angosto": TOPE_COLUMNA,
                                "medio": TOPE_COLUMNA + 12 + 300,
                                "amplio": TOPE_COLUMNA + 12 + 300 + 12 + 280}[modo])
        self.cuerpo.set_halign(Gtk.Align.FILL)
        # Una columna: el cuerpo es vertical. Un Box HORIZONTAL mide el ancho de sus
        # columnas «para el alto que tiene» y los textos con salto de línea pedían más
        # ancho del que había (columna de 640 → 714 y la lateral fuera de la ventana).
        self.cuerpo.set_orientation(Gtk.Orientation.VERTICAL if angosto
                                    else Gtk.Orientation.HORIZONTAL)
        # En 2-3 columnas la ventana mide ≥1000 px, así que fijar la principal en 640 es
        # seguro (aquí un mínimo no recorta nada) y evita la misma trampa.
        principal.set_hexpand(angosto)
        principal.set_size_request(-1 if angosto else TOPE_COLUMNA, -1)

        # Cada sección declara QUÉ dato la justifica: si ese dato no existe, la caja
        # no se pinta. Antes el panel enseñaba ocho cajas vacías («sin camino»,
        # «sin compras nuevas»...) que ocupaban la pantalla sin decir nada.
        # La clave puede ser una función: así las secciones de amenaza y riesgo, que
        # deciden solas si hay algo que decir, no se fuerzan visibles.
        self._secciones = {
            "plan": (self._seccion("PRÓXIMOS PASOS", self.plan), ("plan", "camino")),
            "riesgo": (self.riesgo, (lambda d: bool(d.get("riesgo")),)),
            "inventario": (self._seccion("INVENTARIO", self.inventario), ("inventario",)),
            "amenaza": (self._seccion("AMENAZA", self.amenaza),
                        (lambda d: peor_amenaza(d) is not None,)),
            "enemigos": (self._seccion("ENEMIGOS", self.enemigos), ("enemigos",)),
            "compras": (self._seccion("COMPRAS", self.compras), ("compras",)),
            "ventas": (self._seccion("VENTAS", self.ventas), ("ventas", "venta")),
            "equipo": (self._seccion("TU EQUIPO", self.equipo), ("aliados",)),
            # `historial` (no «serie»/«tendencia»): antes la caja salía vacía siempre
            # o no salía nunca.
            "tendencia": (self._seccion("TENDENCIA DE ALMAS", self.tendencia),
                          ("historial",)),
        }
        sec = {k: v[0] for k, v in self._secciones.items()}
        # Las secciones que decide el motor (riesgo, amenaza) nacen ocultas hasta que
        # llegan datos: sin esto asomaban vacías en el primer fotograma.
        sec["riesgo"].set_visible(False)
        sec["amenaza"].set_visible(False)
        # En ancho angosto las ventas van en lo principal (se ocultan solas sin datos): qué
        # soltar es una decisión de partida, no contexto.
        self._mas = (("enemigos", "equipo", "compras", "tendencia") if angosto
                     else ("enemigos", "equipo", "ventas", "compras", "tendencia"))

        if angosto:
            # Jerarquía de partida (lo que se mira entre peleas, en 1-2 s): acción →
            # próximos pasos → riesgo → inventario → peor amenaza. El resto, tras «Más».
            principal.append(self.recomendacion)
            for k in ("plan", "riesgo", "inventario", "ventas", "amenaza"):
                principal.append(sec[k])
            self.mas_caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
            for k in self._mas:
                self.mas_caja.append(sec[k])
            principal.append(self.btn_mas)
            principal.append(self.mas_caja)
            self._pintar_mas()
            self.cuerpo.append(principal)
        elif modo == "medio":
            principal.append(self.recomendacion)
            principal.append(sec["plan"])
            principal.append(sec["riesgo"])
            principal.append(sec["inventario"])
            principal.append(sec["tendencia"])
            contexto.append(sec["amenaza"])
            contexto.append(sec["enemigos"])
            contexto.append(sec["compras"])
            contexto.append(sec["ventas"])
            contexto.append(sec["equipo"])
            contexto.set_size_request(300, -1)
            contexto.set_hexpand(False)
            self.cuerpo.append(self._fija(principal, TOPE_COLUMNA))
            self.cuerpo.append(self._fija(contexto, 300))
        else:
            principal.append(self.recomendacion)
            principal.append(sec["plan"])
            principal.append(sec["riesgo"])
            principal.append(sec["inventario"])
            principal.append(sec["tendencia"])
            contexto.append(sec["amenaza"])
            contexto.append(sec["enemigos"])
            contexto.append(sec["equipo"])
            lateral.append(sec["compras"])
            lateral.append(sec["ventas"])
            lateral.append(self._relleno())
            contexto.set_size_request(300, -1)
            lateral.set_size_request(280, -1)
            contexto.set_hexpand(False)
            lateral.set_hexpand(False)
            self.cuerpo.append(self._fija(principal, TOPE_COLUMNA))
            self.cuerpo.append(self._fija(contexto, 300))
            self.cuerpo.append(self._fija(lateral, 280))

        self.pie.set_visible(True)

    def _secciones_con_dato(self, datos):
        """Muestra solo las secciones cuyo dato existe. Sin datos, una caja es ruido."""
        sin_servidor = not isinstance(datos, dict) or datos.get("listo") is False
        for seccion, claves in getattr(self, "_secciones", {}).values():
            if sin_servidor:
                seccion.set_visible(False)
                continue
            visible = any(k(datos) if callable(k) else datos.get(k) for k in claves)
            seccion.set_visible(bool(visible))
        # «Más» solo existe si hay algo que desplegar.
        if getattr(self, "_mas", None) and self.btn_mas.get_parent() is not None:
            hay = (not sin_servidor) and any(
                self._secciones[k][0].get_visible() for k in self._mas)
            self.btn_mas.set_visible(hay)
            self.mas_caja.set_visible(hay and self._mas_abierto)

    def _modo_por_ancho(self, ancho):
        ancho = int(ancho or 960)
        if ancho < ANCHO_ANGOSTO:
            return "angosto"
        if ancho < ANCHO_AMPLIO:
            return "medio"
        return "amplio"

    # ------------------------------------------------------------------ eventos
    def _ancho_actual(self):
        """Ancho real, con dos fuentes: `get_width()` es 0 hasta que la ventana se mapea."""
        ancho = self.get_width()
        if not ancho:
            ancho = self.get_default_size()[0] or 960
        return ancho

    def _al_redimensionar(self, *_):
        self._aplicar_ancho(self._ancho_actual())
        if self.forzado:
            return
        modo = self._modo_por_ancho(self._ancho_actual())
        if modo != self._modo:
            self._aplicar_modo(modo)

    def _al_cerrar(self, *_):
        ancho, alto = self.get_default_size()
        preferencias.guardar(ancho, alto, self.is_maximized(), None,
                             self.forzado or "auto")
        self.sondeo.parar = True
        return False

    def _atajos(self):
        ctrl = Gtk.EventControllerKey()
        ctrl.connect("key-pressed", self._tecla)
        self.add_controller(ctrl)

    def _tecla(self, _c, tecla, _code, estado):
        nombre = Gdk.keyval_name(tecla) or ""
        if nombre in ("1", "KP_1"):
            self.recomendacion.grab_focus()
            return True
        if nombre in ("2", "KP_2"):
            self.enemigos.grab_focus()
            return True
        if nombre in ("3", "KP_3"):
            self.compras.grab_focus()
            return True
        if nombre in ("question", "questiondown"):
            self._ayuda()
            return True
        if nombre == "Escape":
            self.close()
            return True
        return False

    def _ayuda(self):
        dlg = Gtk.Window(transient_for=self, modal=True, title="Atajos")
        dlg.add_css_class("coach")
        caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for lado in ("top", "bottom", "start", "end"):
            getattr(caja, f"set_margin_{lado}")(18)
        dlg.set_child(caja)
        from .componentes.base import etiqueta
        caja.append(etiqueta("Atajos", "t20"))
        for linea in ("1 · ir a la recomendación", "2 · ir a los enemigos",
                      "3 · ir a las compras", "? · esta ayuda", "Esc · cerrar"):
            caja.append(etiqueta(linea, "t13 tenue"))
        dlg.present()

    # ------------------------------------------------------------------ refresco
    def _refrescar(self):
        # El ancho definitivo no se conoce hasta que la ventana está mapeada: aquí se
        # corrige el breakpoint si hace falta (antes se quedaba en el de construcción).
        self._aplicar_ancho(self._ancho_actual())
        if not self.forzado:
            modo = self._modo_por_ancho(self._ancho_actual())
            if modo != self._modo:
                self._aplicar_modo(modo)
            elif self._es_compacto() != self._compacto:
                # cambió el alto: se recompone para no dejar secciones cortadas
                self._compacto = self._es_compacto()
                self._aplicar_modo(None)
        datos, error, firma = self.sondeo.ultimo()
        # Con el coach caído, `datos` conserva la última respuesta buena y la firma no
        # cambia: el panel se quedaba en «● en vivo» con cifras congeladas para
        # siempre. Si hay error y el último dato bueno ya es viejo, se marca rancio y
        # se repinta con la edad, que es lo único honesto que se puede decir.
        datos, extra = marcar_rancio(datos, error, self.sondeo.edad_ok_s(),
                                     getattr(self.sondeo, "intervalo", 1.0))
        if extra:
            firma = f"{firma or ''}|{extra}"
        self._secciones_con_dato(datos)
        if datos is None:
            self.cabecera.actualizar(None)
            # La tarjeta nace con su estado vacío compacto; sin esto se quedaba con
            # el alto de construcción (190 px) aunque no hubiera servidor.
            self.recomendacion.actualizar(
                {"listo": False, "mensaje": "sin servidor del coach: arráncalo con "
                                            "«abrams-coach demo» o «abrams-coach jugar»"})
            self.pie.lbl_fuente.set_label(f"sin servidor ({error or 'sin datos'})"[:80])
            return True
        if firma == self._firma:
            return True                     # nada cambió: ni un repintado
        self._firma = firma
        try:
            self.cabecera.actualizar(datos)
            self.recomendacion.actualizar(datos)
            self.inventario.actualizar(datos)
            self.enemigos.actualizar(datos)
            self.compras.actualizar(datos)
            self.riesgo.actualizar(datos)
            self.amenaza.actualizar(datos)
            self.plan.actualizar(datos)
            self.tendencia.actualizar(datos)
            self.ventas.actualizar(datos)
            self.equipo.actualizar(datos)
            self.pie.actualizar(datos)
        except Exception as exc:                           # noqa: BLE001
            self.pie.lbl_aviso.set_label(f"error de pintado: {exc}"[:90])
        return True


class App(Gtk.Application):
    def __init__(self, url="http://127.0.0.1:8090", breakpoint="auto", intervalo=1.0,
                 tamano=None):
        super().__init__(application_id="gg.diego.abramscoach")
        self.url = url
        self.breakpoint = breakpoint
        self.intervalo = intervalo
        self.tamano = tamano
        self._css = None

    def do_startup(self):
        Gtk.Application.do_startup(self)
        prov = Gtk.CssProvider()
        try:
            prov.load_from_data(_leer_css())
        except Exception:                                  # noqa: BLE001
            return
        self._css = prov
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), prov, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def do_activate(self):
        win = Panel(self, self.url, self.breakpoint, self.intervalo, self.tamano)
        # `present()` pide activación: el compositor se lleva el foco a esta ventana y,
        # con Deadlock en pantalla completa, eso te saca de la partida (pasó el
        # 2026-11-09 y Diego lo pidió expresamente). Se muestra sin pedir foco.
        win.set_can_focus(False)
        win.set_visible(True)
