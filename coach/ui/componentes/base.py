"""Ayudas comunes de los componentes: etiquetas, tarjetas y vaciado de contenedores."""
from gi.repository import Gdk, Gtk, Pango


def etiqueta(texto="", clase="t13", xalign=0.0):
    l = Gtk.Label(label=texto)
    if clase:
        for c in clase.split():
            l.add_css_class(c)
    l.set_xalign(xalign)
    return l


def sin_foco(flow):
    """Las celdas (`FlowBoxChild`) de un FlowBox son enfocables: el foco inicial caía en
    una y el visor se desplazaba solo para mostrarla. Aquí no hay nada que seleccionar."""
    celda = flow.get_first_child()
    while celda is not None:
        celda.set_focusable(False)
        celda = celda.get_next_sibling()


def envolver_libre(l, chars=40):
    """Texto que baja de línea en vez de cortarse: sin elipsis y sin ancho mínimo propio."""
    l.set_wrap(True)
    l.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    l.set_ellipsize(Pango.EllipsizeMode.NONE)
    l.set_max_width_chars(chars)
    return l


class Limite(Gtk.Widget):
    """Contenedor de un hijo con ANCHO MÁXIMO, centrado, y sin ancho mínimo propio.

    `set_size_request(640, -1)` fijaba un MÍNIMO: la ventana ya no podía bajar de 640 y a
    420 px el panel se recortaba por la derecha. Aquí el hijo mide lo que pida, pero nunca
    más de `maximo`, y en ventanas angostas ocupa todo el ancho que haya.
    """
    __gtype_name__ = "CoachLimite"

    def __init__(self, hijo=None, maximo=640):
        super().__init__()
        self.maximo = int(maximo)
        self._hijo = None
        self.set_hexpand(True)
        self.set_vexpand(True)
        if hijo is not None:
            self.poner(hijo)

    def poner(self, hijo):
        self._hijo = hijo
        hijo.set_parent(self)

    def set_maximo(self, maximo):
        if int(maximo) != self.maximo:
            self.maximo = int(maximo)
            self.queue_resize()

    def do_measure(self, orientacion, para):
        if self._hijo is None or not self._hijo.should_layout():
            return 0, 0, -1, -1
        if orientacion == Gtk.Orientation.VERTICAL and para >= 0:
            para = min(para, self.maximo)
        elif orientacion == Gtk.Orientation.HORIZONTAL:
            # El ancho NO depende del alto: un Box horizontal pregunta «cuánto ancho para
            # este alto» y los textos con salto de línea contestaban con más ancho del que
            # había, empujando la columna de al lado fuera de la ventana.
            para = -1
        minimo, natural, mb, nb = self._hijo.measure(orientacion, para)
        if orientacion == Gtk.Orientation.HORIZONTAL:
            natural = max(minimo, min(natural, self.maximo))
        return minimo, natural, mb, nb

    def do_size_allocate(self, ancho, alto, linea_base):
        if self._hijo is None:
            return
        util = max(1, min(ancho, self.maximo))
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = (ancho - util) // 2, 0, util, alto
        self._hijo.size_allocate(rect, linea_base)

    def do_dispose(self):
        if self._hijo is not None:
            self._hijo.unparent()
            self._hijo = None


def elipse(l, ancho_chars=24):
    l.set_ellipsize(Pango.EllipsizeMode.END)
    l.set_max_width_chars(ancho_chars)
    l.set_tooltip_text(l.get_text() or None)
    return l


def envolver(l, chars=42):
    l.set_wrap(True)
    l.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    l.set_max_width_chars(chars)
    return l


def tarjeta(vertical=True, spacing=8, clase="tarjeta"):
    caja = Gtk.Box(orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
                   spacing=spacing)
    for c in clase.split():
        caja.add_css_class(c)
    return caja


def fila(spacing=8):
    return Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=spacing)


def vaciar(contenedor):
    """Quita todos los hijos de un Gtk.Box/FlowBox."""
    hijo = contenedor.get_first_child()
    while hijo:
        sig = hijo.get_next_sibling()
        contenedor.remove(hijo)
        hijo = sig


def imagen(ident, tipo="items", lado=48):
    from ..iconos import pixbuf
    pb = pixbuf(ident, tipo, lado)
    img = Gtk.Image.new_from_pixbuf(pb) if pb else Gtk.Image.new_from_icon_name("image-missing")
    if not pb:
        img.set_pixel_size(int(lado * 0.6))
    return img


def clase_unica(widget, clases, nueva):
    """Deja una sola clase de un grupo (chips de estado, insignias)."""
    for c in clases:
        widget.remove_css_class(c)
    if nueva:
        widget.add_css_class(nueva)


def nombre_heroe(heroe):
    """Id de héroe ('mo_&_krill') al nombre que se lee ('Mo & Krill')."""
    return str(heroe or "?").replace("_", " ").title()


def fmt_num(valor):
    """Número con separador de miles; None -> raya."""
    if valor is None:
        return "—"
    try:
        return f"{int(valor):,}"
    except (TypeError, ValueError):
        return "—"


def reloj(segundos):
    if segundos is None:
        return "--:--"
    s = int(segundos)
    return f"{s//60}:{s%60:02d}"


def desacoplar(widget):
    """Saca el widget de su padre actual.

    Los componentes se mueven entre columnas al cambiar de breakpoint: si un widget ya
    tiene padre, `append()` provoca un aviso de GTK y el widget se queda duplicado.
    """
    while widget.get_parent() is not None:
        widget.unparent()
    return widget
