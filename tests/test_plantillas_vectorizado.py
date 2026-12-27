"""`Banco.costo` y `Banco.mejor` con matriz por clase dan lo mismo que la versión anterior.

La referencia es la fórmula original, ejemplo por ejemplo con `distancia()`. Se compara
con `==`, sin tolerancia: un último bit distinto puede cambiar un desempate y, con él, el
dígito que se lee.
"""
import os
import sys

import numpy as np
import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import plantillas as P  # noqa: E402


def costo_ref(banco, mask, clase):
    ej = banco.ejemplos.get(clase)
    if not ej:
        return 1.0
    return min(float(np.abs(mask - e).mean()) for e in ej)


def mejor_ref(banco, mask, clases=None):
    mejor, costo = None, 9.9
    for c in clases or sorted(banco.ejemplos):
        d = costo_ref(banco, mask, c)
        if d < costo:
            mejor, costo = c, d
    return mejor, costo


def comprobar(banco, mask):
    for c in banco.clases() + ["no-existe"]:
        assert banco.costo(mask, c) == costo_ref(banco, mask, c), c
    assert banco.mejor(mask) == mejor_ref(banco, mask)


def azar(rng, forma=P.FORMA):
    return rng.random(forma, dtype=np.float32)


def banco_azar(rng, por_clase=(1, 2, 3, 7, 8, 9, 40)):
    banco = P.Banco()
    for i, n in enumerate(por_clase):
        for _ in range(n):
            banco.agregar(str(i), azar(rng, (11, 7)))
    return banco


def test_entradas_aleatorias_dan_el_mismo_costo_exacto():
    rng = np.random.default_rng(7)
    banco = banco_azar(rng)
    for _ in range(200):
        alto, ancho = int(rng.integers(1, 30)), int(rng.integers(1, 30))
        comprobar(banco, P.normalizar(azar(rng, (alto, ancho))))
        comprobar(banco, P.normalizar(rng.random((alto, ancho)) > 0.5))


def test_otros_tipos_y_ordenes_en_memoria_dan_lo_mismo():
    rng = np.random.default_rng(8)
    normal = banco_azar(rng)
    raro = P.Banco({
        "F": [np.asfortranarray(azar(rng)) for _ in range(3)],
        "f64": [rng.random(P.FORMA) for _ in range(3)],
        "vista": [azar(rng, (16, 48))[:, ::2] for _ in range(3)],
        "mezcla": [azar(rng), rng.random(P.FORMA)],
    })
    for _ in range(50):
        for mask in (azar(rng), np.asfortranarray(azar(rng)), rng.random(P.FORMA),
                     azar(rng, (16, 48))[:, ::2], azar(rng, (24, 16)).T):
            comprobar(normal, mask)
            comprobar(raro, mask)


def test_el_banco_real_usa_la_matriz_y_no_el_respaldo(monkeypatch):
    """`normalizar` da orden Fortran: si solo se apilara orden C, no se aceleraría nada."""
    banco = P.Banco.cargar()
    if banco is None:
        pytest.skip("falta coach/plantillas_digitos.npz")
    mask = P.normalizar(azar(np.random.default_rng(16), (11, 7)))
    esperado = mejor_ref(banco, mask)

    def no_llamar(*_):
        raise AssertionError("fue ejemplo por ejemplo")

    monkeypatch.setattr(P, "distancia", no_llamar)
    assert banco.mejor(mask) == esperado


def test_clases_vacias_y_banco_vacio():
    mask = np.zeros(P.FORMA, dtype=np.float32)
    assert P.Banco().costo(mask, "0") == 1.0
    assert P.Banco().mejor(mask) == (None, 9.9)

    banco = P.Banco({"0": [], "1": [np.ones(P.FORMA, dtype=np.float32) / 2]})
    assert banco.costo(mask, "0") == 1.0
    assert banco.mejor(mask) == ("1", 0.5)
    assert banco.mejor(mask, ["0"]) == ("0", 1.0)
    assert banco.mejor(mask, []) == ("1", 0.5)       # lista vacía = todas las clases


def test_en_empate_exacto_gana_la_primera_clase_consultada():
    rng = np.random.default_rng(9)
    glifo = azar(rng)
    banco = P.Banco()
    for clase in ("7", "1", "4"):
        banco.agregar(clase, glifo.copy())
    mask = azar(rng)
    assert banco.costo(mask, "1") == banco.costo(mask, "4") == banco.costo(mask, "7")
    assert banco.mejor(mask)[0] == "1"
    assert banco.mejor(mask, ["7", "4", "1"])[0] == "7"
    assert banco.mejor(mask, ["4", "7"]) == mejor_ref(banco, mask, ["4", "7"])


def test_agregar_despues_de_leer_se_nota():
    rng = np.random.default_rng(10)
    banco = banco_azar(rng, (2, 2))
    mask = azar(rng)
    assert banco.costo(mask, "0") > 0
    banco.agregar("0", mask)
    assert banco.mejor(mask) == ("0", 0.0)
    banco.agregar("nueva", azar(rng))
    comprobar(banco, mask)


def test_tocar_ejemplos_desde_fuera_no_deja_una_matriz_vieja():
    rng = np.random.default_rng(11)
    banco = banco_azar(rng, (3, 3))
    mask = azar(rng)
    comprobar(banco, mask)

    banco.ejemplos["0"].append(mask)                 # añadir a la lista
    assert banco.costo(mask, "0") == 0.0
    banco.ejemplos["0"][-1] = azar(rng)              # reemplazar: misma longitud
    assert banco.costo(mask, "0") == costo_ref(banco, mask, "0") > 0
    banco.ejemplos["1"] = [mask]                     # otra lista
    assert banco.costo(mask, "1") == 0.0
    del banco.ejemplos["1"]
    assert banco.costo(mask, "1") == 1.0
    banco.ejemplos = {"9": [mask]}                   # otro diccionario
    assert banco.mejor(mask) == ("9", 0.0)


def test_editar_pixeles_en_el_sitio_requiere_invalidar():
    rng = np.random.default_rng(12)
    banco = banco_azar(rng, (2, 2))
    mask = azar(rng)
    comprobar(banco, mask)
    for clase in ("0", "1"):
        banco.ejemplos[clase][0][:] = mask
    banco.invalidar("0")
    assert banco.costo(mask, "0") == 0.0
    banco.invalidar()
    comprobar(banco, mask)


def test_guardar_y_cargar_conserva_los_costos(tmp_path):
    rng = np.random.default_rng(13)
    banco = banco_azar(rng)
    mask = azar(rng)
    antes = banco.mejor(mask)                        # con la matriz ya armada
    ruta = str(tmp_path / "banco.npz")
    assert banco.guardar(ruta) == ruta

    otro = P.Banco.cargar(ruta)
    assert otro.resumen() == banco.resumen()
    assert otro.mejor(mask) == antes
    comprobar(otro, mask)
    otro.agregar("0", mask)
    assert otro.costo(mask, "0") == 0.0


def test_banco_real_da_lo_mismo_que_la_referencia():
    banco = P.Banco.cargar()
    if banco is None:
        pytest.skip("falta coach/plantillas_digitos.npz")
    rng = np.random.default_rng(14)
    for lista in banco.ejemplos.values():
        for glifo in lista:
            comprobar(banco, glifo)
            comprobar(banco, P.normalizar(glifo[:, 3:17] > 0.5))
    for _ in range(100):
        comprobar(banco, azar(rng))


def test_leer_trozo_lee_lo_mismo_con_el_banco_real():
    banco = P.Banco.cargar()
    if banco is None:
        pytest.skip("falta coach/plantillas_digitos.npz")

    class Referencia(P.Banco):
        costo = costo_ref

    referencia = Referencia(banco.ejemplos)
    rng = np.random.default_rng(15)
    glifos = [g for lista in banco.ejemplos.values() for g in lista]
    for _ in range(8):
        tira = np.hstack([glifos[i][:, ::3] for i in rng.integers(0, len(glifos), 3)])
        assert P.leer_trozo(tira, banco) == P.leer_trozo(tira, referencia)
