"""Los iconos del primer arranque: el que se pide se baja en ese momento, y una sola vez."""
import threading

from coach import iconos


def _preparar(monkeypatch, tmp_path, falla=False):
    pedidos = []

    def bajar(url, destino, intentos=3):
        pedidos.append(url)
        if falla:
            return False
        open(destino, "wb").write(b"x")
        return True
    monkeypatch.setattr(iconos, "SALIDA", str(tmp_path))
    monkeypatch.setattr(iconos, "_catalogo", {"1": {"icono": "http://x/a.webp"}, "2": {"icono": "http://x/b.png"}, "3": {}})
    monkeypatch.setattr(iconos, "_bajar", bajar)
    monkeypatch.setattr(iconos, "normalizar", lambda ruta: True)
    return pedidos


def test_pedir_baja_solo_ese(monkeypatch, tmp_path):
    pedidos = _preparar(monkeypatch, tmp_path)
    assert iconos.pedir(1) == str(tmp_path / "items" / "1.webp")
    assert pedidos == ["http://x/a.webp"]


def test_sin_icono_o_sin_red(monkeypatch, tmp_path):
    _preparar(monkeypatch, tmp_path, falla=True)
    assert iconos.pedir("3") is None
    assert iconos.pedir("no-existe") is None
    assert iconos.pedir("1") is None


def test_items_baja_todos(monkeypatch, tmp_path):
    _preparar(monkeypatch, tmp_path)
    assert iconos.items() == 2


def test_dos_a_la_vez_no_chocan(monkeypatch, tmp_path):
    _preparar(monkeypatch, tmp_path)
    salida = []
    hilos = [threading.Thread(target=lambda: salida.append(iconos.pedir("2"))) for _ in range(6)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert set(salida) == {str(tmp_path / "items" / "2.png")}
