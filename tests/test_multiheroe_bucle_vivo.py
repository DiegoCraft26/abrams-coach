"""El bucle vivo de `run.py` decide por héroe con `camino_heroe.ajustar_por_heroe` (#13).

`tests/test_multiheroe_vivo.py` prueba la función; esto prueba que `run.bucle_vivo` la
usa de verdad. Con la ruta vieja («motor solo Abrams» para todo héroe que no sea Abrams)
Haze saldría con aviso y sin las recomendaciones del motor; si la llamada desapareciera,
un héroe desconocido saldría sin aviso. Cualquiera de los dos cambios hace fallar esto.

Corre en un SUBPROCESO, como `test_vivo_congelado.py`: `bucle_vivo` es un bucle infinito
y dentro del mismo proceso deja hilos vivos. `registro.anotar` se anula para no escribir
en `salida/decisiones.jsonl`, y la URL del TV es falsa para que el bucle abra la escucha
(falsa también) sin red.
"""
import json
import os
import subprocess
import sys

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HIJO = r"""
import json, sys, threading, time
sys.path.insert(0, %r)
import run as R
from coach import en_vivo as EV
from coach import registro
from coach import servidor as S

HEROE = sys.argv[1]
registro.anotar = lambda *a, **k: None


class EscuchaFalsa:
    def __init__(self, *a, **k):
        def jugador(c, e, h, al):
            return {"cuenta": c, "equipo": e, "heroe": h, "almas": al,
                    "neto": al + 300, "bajas": 1, "muertes": 0, "asistencias": 2}
        yo = jugador(1, 2, HEROE, 9000)
        self._tick = 1000
        self.base = {"t": 900.0, "jugadores": [yo, jugador(2, 3, "Abrams", 8000)],
                     "yo": yo, "aliados": [yo],
                     "enemigos": [jugador(2, 3, "Abrams", 8000)]}
        self.error = None
        self.filas = 0

    @property
    def estado(self):
        self._tick += 1
        return dict(self.base, tick=self._tick)

    def arrancar(self): return self
    def parar(self, espera=1.0): return self
    def vivo(self): return True


class Args:
    match = None
    cuenta = 1
    intervalo = 1.0


def analizar(d):
    return {"t": d["t"], "almas": d["yo"].get("almas"), "listo": True,
            "fuente": "en_vivo",
            "recomendaciones": [{"id": "777", "nombre": "Del motor"}],
            "plan": [{"id": "777", "nombre": "Del motor"}],
            "estado": {"estado": "EQUILIBRIO", "motivo": "motor v2"}}


EV.partida_activa = lambda cuenta, timeout=20, unico=False: 111
# Sin URL del TV el bucle no abre el stream (cuidado de la cuota): se da una falsa.
R._resolver_url_tv = lambda match: "http://127.0.0.1:9/tv/111"
EV.Escucha = EscuchaFalsa
threading.Thread(target=R.bucle_vivo, args=(Args(), analizar), daemon=True).start()
fin = time.time() + 20
ultimo = None
while time.time() < fin:
    ultimo, _, _ = S.EST.encuesta()
    if isinstance(ultimo, dict) and ultimo.get("listo") and "recomendaciones" in ultimo:
        break
    time.sleep(0.1)
ultimo = ultimo if isinstance(ultimo, dict) else {}
print(json.dumps({"aviso": ultimo.get("aviso_heroe"),
                  "recs": [r.get("nombre") for r in ultimo.get("recomendaciones") or []],
                  "listo": ultimo.get("listo")}))
sys.stdout.flush()
import os as _os
_os._exit(0)
""" % RAIZ


def _bucle(heroe):
    r = subprocess.run([sys.executable, "-u", "-c", HIJO, heroe],
                       capture_output=True, text=True, timeout=60, cwd=RAIZ)
    lineas = [x for x in (r.stdout or "").splitlines() if x.startswith("{")]
    assert lineas, (r.stderr or r.stdout or "")[-400:]
    datos = json.loads(lineas[-1])
    assert datos["listo"], datos
    return datos


def test_bucle_vivo_con_heroe_con_conocimiento_conserva_el_motor():
    datos = _bucle("Haze")
    assert datos["aviso"] is None
    assert datos["recs"] == ["Del motor"]


def test_bucle_vivo_con_heroe_desconocido_avisa():
    datos = _bucle("NoExiste")
    assert datos["aviso"] == "motor solo Abrams · juegas NoExiste"


def test_bucle_vivo_con_abrams_no_cambia():
    datos = _bucle("Abrams")
    assert datos["aviso"] is None
    assert datos["recs"] == ["Del motor"]
