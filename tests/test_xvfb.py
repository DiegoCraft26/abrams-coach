"""El aviso de Xvfb por -displayfd termina en un salto de línea."""
import os
from types import SimpleNamespace

import pytest

import conftest


@pytest.mark.skipif(os.name != "posix", reason="select sobre una tubería de Xvfb")
@pytest.mark.parametrize("aviso, listo", [(b"90\n", True), (b"90", False), (b"91\n", False)])
def test_xvfb_espera_la_linea_completa(monkeypatch, aviso, listo):
    def lanzar(*args, pass_fds, **kwargs):
        os.write(pass_fds[0], aviso)
        return SimpleNamespace(poll=lambda: 0)

    # La prueba no debe cerrar el Xvfb que usa la sesión de pytest.
    monkeypatch.setattr(conftest, "_xvfb", None)
    monkeypatch.setattr(conftest.subprocess, "Popen", lanzar)
    assert conftest._arrancar_xvfb(90) is listo
