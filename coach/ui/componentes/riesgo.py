"""Riesgo: las dos reglas de partida con efecto medido (muertes vs meta, participación vs meta).

El motor manda `riesgo` solo cuando la partida lo sostiene (reloj ≥ 5 min, con KDA y datos
frescos); sin eso este componente no se pinta. Es contexto histórico, no una predicción:
el detalle con su muestra va en el tooltip.
"""
from gi.repository import Gtk

from .base import clase_unica, envolver_libre, etiqueta, sin_foco, vaciar

ESTADOS = ("riesgo-ok", "riesgo-aviso", "riesgo-alto")
MUERTES_ALTO = 8      # mismo corte que el panel web: pasar de la meta avisa, pasar de 8 alarma


def chips_riesgo(r):
    """[(texto, estado)] de las dos reglas; [] si no hay riesgo. Aislado para probarlo."""
    if not isinstance(r, dict):
        return []
    muertes = int(r.get("muertes") or 0)
    meta_m = r.get("muertes_meta", 6)
    part = float(r.get("participacion") or 0.0)
    meta_p = float(r.get("part_meta", 0.40))
    est_m = ("riesgo-alto" if muertes > MUERTES_ALTO
             else "riesgo-aviso" if r.get("cruza_muertes") else "riesgo-ok")
    est_p = "riesgo-aviso" if r.get("bajo_participacion") else "riesgo-ok"
    return [(f"{muertes} muertes · meta ≤{meta_m}", est_m),
            (f"participación {part:.2f} · meta ≥{meta_p:.2f}", est_p)]


class Riesgo(Gtk.FlowBox):
    def __init__(self):
        super().__init__()
        self.set_selection_mode(Gtk.SelectionMode.NONE)
        self.set_focusable(False)
        self.set_homogeneous(False)
        self.set_column_spacing(6)
        self.set_row_spacing(4)
        self.set_min_children_per_line(1)
        self.set_max_children_per_line(2)
        self._firma = None

    def actualizar(self, d):
        r = (d or {}).get("riesgo")
        chips = chips_riesgo(r)
        if chips == self._firma:
            return
        self._firma = chips
        vaciar(self)
        for texto, estado in chips:
            lbl = etiqueta(texto, "chip-riesgo")
            envolver_libre(lbl, 30)
            clase_unica(lbl, ESTADOS, estado)
            lbl.set_tooltip_text(r.get("contexto") or None)
            lbl.set_halign(Gtk.Align.START)
            self.append(lbl)
        sin_foco(self)
