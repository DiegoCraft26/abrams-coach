"""El término counter mide matchup, no el lift global del ítem ni la línea base del enemigo.

Historia real (2026-12-05): sobre las 4 426 celdas de `conocimiento.json`, el 81 % de la
varianza del `delta` de counters era el lift global del ítem y, contra el héroe 66, *todos*
los ítems salían +7.5 pp. «Counter de 43 héroes a la vez» eran los T4 de 6 400 que solo
compra quien ya va ganando. Estas pruebas fijan que el motor usa la interacción pura.
"""
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)

from coach import motor as M  # noqa: E402

ENEMIGOS = [str(i) for i in range(1, 25)]


def _conoc():
    """24 enemigos x 3 ítems, n=10 000 por celda.

    A: ítem universal, +0.06 contra todos (efecto principal, no matchup).
    B: neutro (0) salvo contra el héroe 5, donde rinde +0.03 de verdad.
    C: ligeramente malo, -0.02 contra todos.
    El enemigo 7 suma +0.075 a todos los ítems (línea base del matchup inflada).
    """
    base = {"A": 0.06, "B": 0.0, "C": -0.02}
    # 27 ítems de relleno neutros: con pocos ítems el ajuste aditivo absorbe parte de la
    # celda perturbada (el real tiene 78 x 43 y la absorción es ~1 %).
    base.update({f"R{i}": 0.0 for i in range(27)})
    counters = {}
    for e in ENEMIGOS:
        fila = {}
        for item, delta in base.items():
            d = delta + (0.03 if (item, e) == ("B", "5") else 0.0) + (0.075 if e == "7" else 0.0)
            fila[item] = {"n": 10000, "winrate": 0.5 + d, "delta": d}
        counters[e] = fila
    return {"counters": counters, "items": {}}


def test_un_item_universal_no_es_counter_de_nadie():
    conoc = _conoc()
    for enemigo in ("1", "12", "24"):
        assert abs(M._bonus_counter("A", [enemigo], conoc, M.CFG_DEFECTO)) < 0.002


def test_la_linea_base_inflada_de_un_enemigo_no_cuenta():
    conoc = _conoc()
    # Contra el héroe 7 todos los ítems traen +0.075 crudo: sin centrar, el techo (0.04)
    # lo convertía en «counter» de cualquier cosa.
    for item in ("A", "B", "C"):
        assert abs(M._bonus_counter(item, ["7"], conoc, M.CFG_DEFECTO)) < 0.002


def test_una_interaccion_real_sobrevive():
    conoc = _conoc()
    contra_5 = M._bonus_counter("B", ["5"], conoc, M.CFG_DEFECTO)
    contra_otro = M._bonus_counter("B", ["9"], conoc, M.CFG_DEFECTO)
    # El ajuste aditivo absorbe un poco de la celda: 0.03 * (1 - 1/24 - 1/30) ≈ 0.028.
    assert contra_5 > 0.02, contra_5
    assert contra_5 > contra_otro + 0.02
    # y no es cosa de B: A contra el mismo héroe sigue sin ser counter
    assert abs(M._bonus_counter("A", ["5"], conoc, M.CFG_DEFECTO)) < 0.002


def test_un_item_sin_datos_suficientes_vale_cero():
    conoc = _conoc()
    # D solo aparece contra 3 héroes: no alcanza para separar su efecto del enemigo.
    for e in ("1", "2", "3"):
        conoc["counters"][e]["D"] = {"n": 10000, "winrate": 0.6, "delta": 0.1}
    assert M._bonus_counter("D", ["1", "2", "3"], conoc, M.CFG_DEFECTO) == 0.0


def test_con_el_conocimiento_real_el_counter_deja_de_ser_el_lift_global():
    import json
    ruta = os.path.join(RAIZ, "data", "conocimiento.json")
    with open(ruta, encoding="utf-8") as f:
        conoc = json.load(f)
    inter = M.interaccion_counters(conoc)
    crudo, nuevo = [], []
    for eid, por_item in conoc["counters"].items():
        for iid, v in por_item.items():
            if (v.get("n") or 0) >= 3000 and iid in inter.get(eid, {}):
                crudo.append(abs(v["delta"]))
                nuevo.append(abs(inter[eid][iid]))
    assert len(nuevo) > 1000, "el conocimiento real debe traer miles de celdas"
    crudo.sort()
    nuevo.sort()
    def mediana(xs):
        return xs[len(xs) // 2]

    # Medido: 2.6 pp -> 0.3 pp. Se exige que baje al menos a la mitad.
    assert mediana(nuevo) < 0.5 * mediana(crudo), (mediana(nuevo), mediana(crudo))
