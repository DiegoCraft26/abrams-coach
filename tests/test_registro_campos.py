"""Campos de auditoría en `salida/decisiones.jsonl` (auditoría 2026-12-09, P4).

La forense del 2026-12-09 no pudo confirmar por línea la tasa de almas del ETA, si la
lectura era dudosa ni el atraso del broadcast: no se guardaban. Se añaden SOLO claves
nuevas al final; las anteriores siguen iguales (las leen archivar/mi_camino/resumen).
"""
import json
import os
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "tests"))

import run as R  # noqa: E402
from coach import registro  # noqa: E402
from coach.motor_api import Motor  # noqa: E402

CLAVES_ANTIGUAS = ["ts", "t", "heroe", "almas", "estado", "recomendado", "venta", "ms",
                   "fuente", "items", "venta_id", "oro", "camino", "version"]
CLAVES_NUEVAS = ["tasa_s", "tasa_medida_s", "lectura_dudosa", "atraso_s",
                 "t_motor", "desfase_hud_s",          # Issue #4: reloj del motor
                 "notas", "broadcast_s"]              # auditoría 2026-12-09, #8


def _linea(tmp_path, monkeypatch, crudo, atraso=None):
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "decisiones.jsonl"))
    analizar = R.crear_analizador(Motor())
    salida = analizar(crudo)
    if atraso is not None:
        salida["atraso_s"] = atraso          # lo que pone run.bucle_vivo (P2)
    registro.anotar(salida, crudo)
    with open(registro.RUTA, encoding="utf-8") as f:
        lineas = [json.loads(x) for x in f if x.strip()]
    assert len(lineas) == 1
    return lineas[0]


def test_campos_nuevos_al_final_sin_tocar_los_antiguos(tmp_path, monkeypatch):
    from test_politica import _estado_151347617
    fila = _linea(tmp_path, monkeypatch, _estado_151347617(), atraso=1140.0)
    assert list(fila) == CLAVES_ANTIGUAS + CLAVES_NUEVAS
    # Sin tasa medida (almas planas): la usada es la de la referencia, no el piso de 4/s.
    assert fila["tasa_medida_s"] is None
    assert fila["tasa_s"] is not None and fila["tasa_s"] > 10, fila["tasa_s"]
    assert fila["lectura_dudosa"] is False
    assert fila["atraso_s"] == 1140.0
    assert isinstance(fila["notas"], list)
    assert fila["broadcast_s"] is None


def test_fuera_del_modo_en_vivo_el_atraso_es_none(tmp_path, monkeypatch):
    crudo = {"t": 300.0, "yo": {"heroe": "Abrams", "almas": 1500, "items": []},
             "aliados": [{"almas": 1500}], "enemigos": [{"heroe": "haze", "almas": 1500}],
             "confianza": 1.0, "fuente": "ocr"}
    fila = _linea(tmp_path, monkeypatch, crudo)
    assert fila["atraso_s"] is None
    assert isinstance(fila["lectura_dudosa"], bool)
    assert fila["tasa_s"] is not None and fila["tasa_s"] >= 4.0


def test_notas_y_latencia_del_broadcast(tmp_path, monkeypatch):
    monkeypatch.setattr(registro, "RUTA", str(tmp_path / "decisiones.jsonl"))
    fila = registro.anotar({"notas": ["el reloj retrocedió"],
                            "latencia": {"broadcast_s": 42.0}}, {"yo": {}})
    assert fila["notas"] == ["el reloj retrocedió"]
    assert fila["broadcast_s"] == 42.0
