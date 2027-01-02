"""Lo que lee quien juega: oraciones normales, sin la jerga del motor."""
import re

import pytest

from coach.ui.frases import frase, heroe, pulir

CASOS = {
    "mejor compra ahora (core)": "Es tu mejor compra ahora.",
    "farmea 680 almas para Melee Lifesteal (ETA 136 s); no gastes en un 800 suelto":
        "Junta 680 almas más para Melee Lifesteal, unos 2 minutos. No gastes en otra cosa.",
    "+30% resistencia spirit: 4 enemigo(s) lo justifican (investigación, fuente: https://denypick.com/items/, 2026-11-07)":
        "+30% resistencia espiritual. Sirve contra 4 enemigos.",
    "se compra en esta fase y gana 55.2% (n=5,926)": "Quien lo compra ahora gana el 55.2% de las veces (5,926 partidas).",
    "slot weapon lleno: vende Monster Rounds (te devuelve 400) y entra Melee Charge":
        "Ya no caben más objetos de arma. Vende Monster Rounds (recuperas 400) y compra Melee Charge.",
    "counter de rat_king": "Sirve contra Rat King.",
    "faltan 500 almas; a tu ritmo son 1 s": "Te faltan 500 almas, 1 segundo a tu ritmo.",
    "faltan 500 almas; a tu ritmo son 120 s": "Te faltan 500 almas, unos 2 minutos a tu ritmo.",
    "farmea 500 almas para Colossus (ETA 0 s); no gastes en un 800 suelto":
        "Junta 500 almas más para Colossus. No gastes en otra cosa.",
    "faltan 500 almas; a tu ritmo son 0 s": "Te faltan 500 almas.",
    "-3.5pp en este matchup (datos de 1.9 M de partidas)":
        "Rinde peor contra este equipo (-3.5 puntos).",
    "+2.5pp en este matchup (datos de 1.9 M de partidas)":
        "Funciona bien contra este equipo (+2.5 puntos).",
    "3 enemigo(s) lo justifican (fuente: https://deadlock-api.com)": "Sirve contra 3 enemigos.",
    "1 enemigo(s) lo justifican": "Sirve contra 1 enemigo.",
    "los spikes de wraith": "Las compras fuertes de Wraith.",
    "el slow de wraith": "La ralentización de Wraith.",
    "": "",
}


def test_heroe_espacios_y_mc_ginnis():
    assert heroe("  abrams  ") == "Abrams"
    assert heroe("mc_ginnis") == "McGinnis"


@pytest.mark.parametrize("crudo, claro", CASOS.items())
def test_frase(crudo, claro):
    assert frase(crudo) == claro


def test_pulir_no_cambia_cifras_ni_el_original():
    estado = {"almas": 100, "recomendaciones": [{"id": 1, "costo": 800, "razones": ["mejor compra ahora (core)", "fase de build MID"]}]}
    salida = pulir(estado)
    assert salida["almas"] == 100 and salida["recomendaciones"][0]["costo"] == 800
    assert salida["recomendaciones"][0]["razones"] == ["Es tu mejor compra ahora."]
    assert estado["recomendaciones"][0]["razones"][0] == "mejor compra ahora (core)"


def test_la_demo_no_ensena_jerga():
    """Ningún texto del motor en toda una partida de ejemplo llega con jerga a la pantalla."""
    from coach import nucleo_demo
    from coach.ui.frases import LISTAS, TEXTOS

    def textos(d):
        if isinstance(d, dict):
            for k, v in d.items():
                if k in TEXTOS and isinstance(v, str):
                    yield v
                elif k in LISTAS and isinstance(v, list):
                    yield from (x for x in v if isinstance(x, str))
                else:
                    yield from textos(v)
        elif isinstance(d, list):
            for x in d:
                yield from textos(x)
    estados = getattr(nucleo_demo, "estados_de_prueba", lambda: [])()
    malos = [t for e in estados for t in textos(pulir(e)) if re.search(r"https?:|\(n=|\bpp\b|enemigo\(s\)|\bslot\b|ETA |^[a-z]", t)]
    assert not malos, malos[:5]
