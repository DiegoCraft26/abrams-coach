"""Mejoras de presentación del 2026-12-05 (ver informes/ui/MEJORAS-UI-2026-12-05.md)."""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach.ui import tarjeta           # noqa: E402
from coach.ui.web import PAGINA        # noqa: E402


def test_sin_datos_de_ahora_no_quedan_chips_de_partida():
    """La amenaza y la ventaja de almas se apagan igual que ya lo hacía el riesgo."""
    assert "const evitar = vivo && peor.evitar_solo" in PAGINA
    assert "const dp = vivo ? (d.economia || {}).delta_pct : null;" in PAGINA
    caida = PAGINA.split("} catch (e) {", 1)[1].split("latir();", 1)[0]
    assert '["amenaza", "delta", "riesgo"]' in caida
    assert "_firma = null;" in caida


def test_el_titulo_dice_en_texto_si_la_compra_no_es_de_ahora():
    """No depender solo de la opacidad."""
    assert '<h2 id="titulo">' in PAGINA
    assert PAGINA.count("Última compra leída · no es de ahora") == 2


def test_el_mensaje_de_espera_no_se_atenua():
    assert "body.sin-vivo .rec > :not(.vacio)" in PAGINA
    assert "body.sin-vivo .rec, " not in PAGINA


def test_la_edad_se_lee_en_unidades_humanas():
    casos = {23: "23 s", 119: "119 s", 120: "2 min", 7199: "119 min", 7200: "2 h",
             172799: "47 h", 172800: "2 días", 31536000: "365 días"}
    for segundos, texto in casos.items():
        assert tarjeta._edad(segundos) == texto, segundos
    html = tarjeta.pagina({"listo": True, "rancio": True, "edad_s": 93600}, 93600)
    assert "datos de hace 26 h" in html
    assert "edadTexto" in html and "edadTexto" in PAGINA


def test_la_tarjeta_no_baja_de_10_px_en_estados():
    html = tarjeta.pagina(None, None)
    aviso = html.split(".aviso{", 1)[1].split("}", 1)[0]
    estado = html.split(".tile .s{", 1)[1].split("}", 1)[0]
    assert "font-size:11px" in aviso
    assert "font-size:10px" in estado
