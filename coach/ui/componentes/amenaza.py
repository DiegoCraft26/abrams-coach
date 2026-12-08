"""Amenaza: el peor rival, en una línea. La rejilla de enemigos completa vive en «Más».

Solo se pinta cuando el motor ya lo marcó (nivel alto/crítico o «evitar solo»): un rival
parejo no es una amenaza y no merece renglón.
"""
from gi.repository import Gtk

from ..iconos import pixbuf
from .base import envolver_libre, etiqueta, nombre_heroe

NIVELES = ("alto", "critico")


def peor_amenaza(d):
    """El `peor` de `amenazas` si de verdad es una amenaza; si no, None."""
    peor = ((d or {}).get("amenazas") or {}).get("peor")
    if not isinstance(peor, dict) or not peor.get("heroe"):
        return None
    if peor.get("evitar_solo") or peor.get("nivel") in NIVELES:
        return peor
    return None


class Amenaza(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.img = Gtk.Image()
        self.img.set_valign(Gtk.Align.CENTER)
        self.append(self.img)
        self.lbl = etiqueta("", "t13 fuerte")
        envolver_libre(self.lbl, 40)
        self.lbl.set_hexpand(True)
        self.lbl.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl)
        self._firma = None

    def actualizar(self, d):
        peor = peor_amenaza(d)
        firma = None if not peor else (peor.get("heroe"), peor.get("delta_pct"),
                                      peor.get("nivel"), peor.get("evitar_solo"))
        if firma == self._firma:
            return
        self._firma = firma
        if not peor:
            return
        nombre = nombre_heroe(peor.get("heroe"))
        clave = str(peor.get("heroe")).lower().replace(" ", "_").replace("-", "_")
        pb = pixbuf(clave, "heroes", 24)
        if pb:
            self.img.set_from_pixbuf(pb)
        else:
            self.img.set_from_icon_name("avatar-default")
        dp = peor.get("delta_pct")
        texto = nombre
        if isinstance(dp, (int, float)):
            texto += f" · {dp * 100:+.0f}% almas vs tu equipo"
        if peor.get("evitar_solo"):
            texto = f"No lo busques solo: {texto}"
        self.lbl.set_label(texto)
        self.lbl.set_tooltip_text(peor.get("motivo") or None)
        self.lbl.remove_css_class("error")
        if peor.get("evitar_solo") or peor.get("nivel") == "critico":
            self.lbl.add_css_class("error")
