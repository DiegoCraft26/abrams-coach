"""Header: estado de la conexión, reloj, oro y fase. Es lo primero que se mira.

48 px de alto, reloj y oro a 20 px, el resto a 12. Dos tamaños nada más: la cabecera
se lee de un vistazo y no compite con la tarjeta de acción.
"""
from gi.repository import Gtk, Pango

from .base import clase_unica, etiqueta, fmt_num, reloj, sin_foco

INSIGNIAS = ("insignia-vivo", "insignia-rancio", "insignia-offline")
CHIPS = ("chip-farm", "chip-pelear", "chip-equilibrio", "chip-inicio")


class Header(Gtk.FlowBox):
    """FlowBox: en ventanas angostas las piezas bajan de línea en vez de salirse."""

    def __init__(self):
        super().__init__()
        self.set_selection_mode(Gtk.SelectionMode.NONE)
        self.set_focusable(False)
        self.set_homogeneous(False)
        self.set_min_children_per_line(1)
        self.set_max_children_per_line(10)
        self.set_column_spacing(12)
        self.set_row_spacing(2)
        self.add_css_class("cabecera")
        self.set_size_request(-1, 48)
        self.compacto = False

        self.lbl_conexion = etiqueta("● conectando", "insignia insignia-rancio")
        self.lbl_conexion.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl_conexion)

        self.lbl_reloj = etiqueta("--:--", "reloj num fuerte")
        self.lbl_reloj.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl_reloj)

        caja_oro = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        caja_oro.set_valign(Gtk.Align.CENTER)
        self.lbl_oro = etiqueta("—", "oro num fuerte")
        caja_oro.append(self.lbl_oro)
        self.lbl_oro_sub = etiqueta("almas", "t12 tenue")
        self.lbl_oro_sub.set_valign(Gtk.Align.END)
        caja_oro.append(self.lbl_oro_sub)
        self.append(caja_oro)

        self.lbl_patrimonio = etiqueta("", "t12 meta")
        self.lbl_patrimonio.set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl_patrimonio.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl_patrimonio)

        self.lbl_delta = etiqueta("", "t12 meta")
        self.lbl_delta.set_ellipsize(Pango.EllipsizeMode.END)
        self.lbl_delta.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl_delta)

        # Amenaza: el rival que no se busca solo. Va en la cabecera porque es lo único
        # que hay que ver sin abrir ninguna sección.
        self.lbl_amenaza = etiqueta("", "chip chip-evitar")
        self.lbl_amenaza.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl_amenaza)
        self._ver(self.lbl_amenaza, False)

        self.lbl_chiip = etiqueta("—", "chip chip-inicio")
        self.lbl_chiip.set_valign(Gtk.Align.CENTER)
        # Nace oculto: sin partida no hay fase, y "INICIO" al lado de "sin partida"
        # se leía como un estado contradictorio.
        self.append(self.lbl_chiip)
        self._ver(self.lbl_chiip, False)
        # Aviso de héroe: sale solo si el héroe que juegas no tiene conocimiento propio
        # (el motor caería a los datos de Abrams). El panel lo dice en vez de darte
        # ítems de Abrams como si fueran tuyos.
        self.lbl_aviso = etiqueta("", "chip")
        self.lbl_aviso.set_valign(Gtk.Align.CENTER)
        self.append(self.lbl_aviso)
        self._ver(self.lbl_aviso, False)
        sin_foco(self)

    @staticmethod
    def _ver(widget, visible):
        """Un hijo del FlowBox vive dentro de un FlowBoxChild: si solo se oculta el
        contenido, la celda vacía sigue gastando el espacio entre columnas."""
        widget.set_visible(bool(visible))
        padre = widget.get_parent()
        if isinstance(padre, Gtk.FlowBoxChild):
            padre.set_visible(bool(visible))

    def set_compacto(self, compacto):
        """Ventana angosta: sin patrimonio, sin delta y sin la amenaza (va en su fila);
        lo que se quita queda en el tooltip del oro."""
        self.compacto = bool(compacto)
        self.set_column_spacing(8 if compacto else 12)

    def actualizar(self, d):
        if not d:
            self.lbl_conexion.set_label("● sin conexión")
            clase_unica(self.lbl_conexion, INSIGNIAS, "insignia-offline")
            self._ver(self.lbl_chiip, False)
            self._ver(self.lbl_amenaza, False)
            return
        aviso = str(d.get("aviso_heroe") or "")
        self.lbl_aviso.set_label(aviso)
        self._ver(self.lbl_aviso, aviso)
        fuente = str(d.get("fuente") or "")
        fase_juego = str(d.get("fase_juego") or "")
        if d.get("listo") is False:
            # El menú, la cola y el fin de partida no son fallos: el console.log del
            # juego lo dice gratis. Antes todo caía en «sin partida», que se lee como
            # avería (visto 2026-11-15 al abrir la app antes de entrar a la partida).
            if fase_juego == "menu":
                self.lbl_conexion.set_label("● en el menú")
            elif fase_juego == "partida":
                self.lbl_conexion.set_label("● en partida · abre Tab")
            else:
                self.lbl_conexion.set_label("● sin partida")
            clase_unica(self.lbl_conexion, INSIGNIAS, "insignia-offline")
        elif d.get("rancio"):
            edad = d.get("edad_s")
            self.lbl_conexion.set_label(
                "● datos congelados" + (f" · hace {round(edad)} s" if edad is not None else ""))
            clase_unica(self.lbl_conexion, INSIGNIAS, "insignia-rancio")
        elif fuente == "simulado":
            self.lbl_conexion.set_label("● demo")
            clase_unica(self.lbl_conexion, INSIGNIAS, "insignia-vivo")
        elif fuente == "pantalla":
            edad = d.get("edad_s")
            etiqueta_lat = f" · hace {round(edad)} s" if edad not in (None, 0) else ""
            self.lbl_conexion.set_label(f"● pantalla{etiqueta_lat}")
            clase_unica(self.lbl_conexion, INSIGNIAS, "insignia-vivo")
        else:
            # La latencia del broadcast se muestra, no se esconde: es un dato del panel.
            edad = d.get("edad_s")
            etiqueta_lat = f" · datos de hace {round(edad)} s" if edad not in (None, 0) else ""
            self.lbl_conexion.set_label(f"● en vivo{etiqueta_lat}")
            clase_unica(self.lbl_conexion, INSIGNIAS, "insignia-vivo")

        if self.compacto:
            # «● en vivo · datos de hace 3 s» no cabe a 320 px: se recorta a la marca y la
            # edad pasa al tooltip (que es donde se consulta, no donde se lee en 1 s).
            largo = self.lbl_conexion.get_label()
            corto = largo.split(" · ")[0]
            self.lbl_conexion.set_tooltip_text(largo if corto != largo else None)
            self.lbl_conexion.set_label(corto)
        else:
            self.lbl_conexion.set_tooltip_text(None)
        self.lbl_reloj.set_label(reloj(d.get("t")))
        oro = d.get("oro")
        almas = d.get("almas")
        valor = oro if oro is not None else almas
        self.lbl_oro.set_label(fmt_num(valor))
        self.lbl_oro_sub.set_label("sin gastar" if oro is not None else "almas")
        patrimonio = (f"{fmt_num(almas)} patrimonio"
                      if oro is not None and almas is not None else "")
        dp = (d.get("economia") or {}).get("delta_pct")
        delta = f"{dp*100:+.0f}% vs enemigos" if dp is not None else ""
        self.lbl_patrimonio.set_label(f"· {patrimonio}" if patrimonio else "")
        self.lbl_delta.set_label(f"· {delta}" if delta else "")
        self._ver(self.lbl_patrimonio, patrimonio and not self.compacto)
        self._ver(self.lbl_delta, delta and not self.compacto)
        self._ver(self.lbl_oro_sub, not self.compacto)
        self.lbl_oro.set_tooltip_text(" · ".join(x for x in (
            "sin gastar" if oro is not None else "almas", patrimonio, delta) if x) or None)

        amen = (d.get("amenazas") or {}).get("peor") or {}
        if amen.get("evitar_solo") and amen.get("heroe"):
            self.lbl_amenaza.set_label(f"EVITAR {str(amen['heroe']).upper()}")
            self.lbl_amenaza.set_tooltip_text(amen.get("motivo") or "")
            self._ver(self.lbl_amenaza, not self.compacto)
        else:
            self._ver(self.lbl_amenaza, False)

        est = (d.get("estado") or {}).get("estado")
        self._ver(self.lbl_chiip, bool(est) and d.get("listo") is not False)
        if est:
            self.lbl_chiip.set_label(est)
            clase_unica(self.lbl_chiip, CHIPS, "chip-" + est.lower())
