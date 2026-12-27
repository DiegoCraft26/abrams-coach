"""`heroe_desde_db.py --guardar` no pisa lo que ya tenía el JSON del héroe (Issue #25)."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herramientas" / "lab"))

import heroe_desde_db as H  # noqa: E402


def test_guardar_solo_reemplaza_la_apertura(tmp_path, monkeypatch):
    ruta = tmp_path / "haze.json"
    ruta.write_text(json.dumps({"clave": "haze", "apertura": {"items": ["1"]},
                                "hitos_almas": [1], "medido": {"x": 1}}), encoding="utf-8")
    monkeypatch.setattr(H, "SALIDA", str(tmp_path))
    monkeypatch.setattr(H, "construir", lambda *a, **k: {
        "id": 13, "nombre": "Haze", "clave": "haze",
        "apertura": {"items": ["2"], "fuente": "f"}})
    assert H.main(["--heroe", "13", "--guardar"]) == 0
    d = json.loads(ruta.read_text(encoding="utf-8"))
    assert d["apertura"]["items"] == ["2"]
    assert d["hitos_almas"] == [1] and d["medido"] == {"x": 1}
