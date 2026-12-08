"""Ventas: cuándo conviene vender para meter algo mejor.

En Deadlock todo se vende por su valor completo, así que la pregunta no es "¿puedo?"
sino "¿mejoro?". El motor solo lo propone con tres condiciones medidas; si no se cumple
ninguna, el componente se queda callado en vez de sugerir ventas a la ligera.
"""
from gi.repository import Gtk

from ..iconos import pixbuf
from .base import envolver, etiqueta, fila, vaciar


class Ventas(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.lbl_vacio = etiqueta("nada que vender", "vacio")
        self.append(self.lbl_vacio)
        self._firma = None

    def actualizar(self, d):
        venta = (d or {}).get("venta")
        # Todo lo que el camino va a pedir soltar (no solo lo de ahora): el jugador ve de
        # una vez qué piezas sobran para los pasos que vienen.
        prioridad = list((d or {}).get("ventas") or [])
        firma = ((venta or {}).get("comprar"), (venta or {}).get("vender"),
                 tuple((v.get("id"), v.get("nivel"), v.get("para")) for v in prioridad))
        if firma == self._firma:
            return
        self._firma = firma
        vaciar(self)
        if not venta:
            # Sin compra pendiente pero con slot lleno: al menos decir qué sale primero.
            # Antes esta tarjeta se quedaba en «nada que vender» con el build completo.
            if prioridad:
                self._lista(prioridad)
            else:
                self.append(self.lbl_vacio)
            return
        caja = fila(8)
        for ident, rotulo in ((venta.get("vender"), "vende"), (venta.get("comprar"), "entra")):
            pb = pixbuf(ident, "items", 22)
            icono = Gtk.Image.new_from_pixbuf(pb) if pb else Gtk.Image.new_from_icon_name("image-missing")
            if not pb:
                icono.set_pixel_size(14)
            icono.set_valign(Gtk.Align.START)
            caja.append(icono)
            caja.append(etiqueta(rotulo, "t11 tenue"))
        texto = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        texto.set_hexpand(True)
        # Nombre y slot explícitos: "vende X (arma)" y no solo un icono.
        quien = venta.get("nombre") or venta.get("vender") or "ese ítem"
        slot = venta.get("slot")
        # Con wrap, el ancho mínimo del texto es el de una palabra: en CI (otra tipografía)
        # el título sin envolver hacía crecer la ventana de 320 a 332 px.
        titulo = etiqueta(f"Vende {quien}" + (f" · {slot}" if slot else ""), "t12 fuerte")
        envolver(titulo, 40)
        texto.append(titulo)
        motivo = etiqueta(venta.get("motivo") or "", "t12 tenue")
        envolver(motivo, 40)
        texto.append(motivo)
        gp = venta.get("ganancia_pp")
        if gp is not None:
            # El signo lo pone el formato: con el "+" fijo, una ganancia negativa
            # salía como "+-3.2 pp".
            texto.append(etiqueta(f"{gp:+.1f} pp de residual",
                                  "t11 acento" if gp >= 0 else "t11 aviso"))
        caja.append(texto)
        self.append(caja)
        resto = [v for v in prioridad if str(v.get("id")) != str(venta.get("vender"))]
        if resto:
            self._lista(resto)

    def _lista(self, ventas):
        """Una línea por venta del camino: «vende X (slot) → para Y», ahora o luego."""
        hay_para = any(v.get("para") for v in ventas)
        self.append(etiqueta("salida según el camino" if hay_para else "salida prioritaria",
                             "t11 tenue"))
        for v in ventas:
            para = f" → {v.get('para')}" if v.get("para") else ""
            cuando = "" if v.get("nivel") == "ahora" else "luego · "
            linea = etiqueta(f"{cuando}{v.get('nombre')} ({v.get('slot_nombre')}){para}",
                             "t12 fuerte" if v.get("nivel") == "ahora" else "t12")
            envolver(linea, 40)
            linea.set_tooltip_text(v.get("motivo") or None)
            self.append(linea)
