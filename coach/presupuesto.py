"""Presupuesto de lectura de la API: el techo lo pone el costo, no el número de llamadas.

Por qué existe. El 2026-11-19 `deadlock-api` cambió `/v1/matches/metadata` de límite por
peticiones a límite por **bytes leídos de la base**: 10 GB/hora y 1 GB/minuto por IP
(150 GB/hora por API key). Cobra lo que la consulta hace leer, no lo que devuelve.

Eso rompe la intuición con la que estaba escrito el ingestor: contar llamadas ya no dice
nada. Medido contra la API ese mismo día, con el `X-CH-Read-Bytes` real:

- `hero_ids=6` + parche, `limit=250` .............. 1,183 MB leídos  (una sola llamada
  se comía el presupuesto del minuto entero y devolvía 429 al acto)
- la misma consulta sin `include_player_items` .... 1,171 MB  (los items NO eran el gasto)
- ventana de `match_id`, `limit=250`, con items ... 7.2 MB
- una partida por id ............................. 0.041 MB

Moraleja: el filtro decide el costo, no el payload. Este módulo pone el freno del lado de
casa, igual que `coach/cuota.py` hace con la cuota de espectador: se reserva **antes** de
llamar y se ajusta con el número real que trae la respuesta.Antes del contador, el primer
aviso de haberse pasado era el 429 — y con la ventana ya gastada.

Reglas de diseño (las mismas que `cuota.py`, por la misma razón):

- Nunca lanza. Un archivo corrupto o un disco lleno no pueden tumbar una corrida.
- Reserva y asiento: se estima al pedir y se corrige con lo que diga el servidor, que es
  la única fuente de verdad. Si la llamada falló antes de leer nada, se devuelve.
- Dos ventanas a la vez, porque el límite también es doble: la de minuto salta primero en
  una ráfaga aunque el total de la hora sobre de sobra.
- Escritura atómica: si el proceso muere a media escritura, el conteo anterior sigue vivo
  (perderlo equivale a regalar el presupuesto).
- Todo se puede pisar por entorno para auditar sin tocar código.

Uso:
    from coach import presupuesto
    if presupuesto.reservar():
        datos, leidos = pedir(url)
        presupuesto.asentar(leidos)
    else:
        esperar(presupuesto.faltan_s())
"""
import contextlib
import email.utils
import json
import os
import threading
import time

GB = 1e9

RUTA = os.path.expanduser(os.environ.get(
    "ABRAMS_PRESUPUESTO", "~/.cache/abrams-coach/presupuesto.json"))

# Presupuesto publicado (2026-11-19) para /v1/matches/metadata por IP.
# capacidad: lo que se puede gastar de golpe. por_hora: la tasa de recarga.
VENTANAS = {
    "minuto": {"capacidad": 1 * GB, "por_hora": 60 * GB},
    "hora": {"capacidad": 10 * GB, "por_hora": 10 * GB},
}

# Lo que cuesta una llamada típica de ventana de 250 partidas (medido: 7.2 MB).
# Se reserva esto antes de llamar y se corrige con el `X-CH-Read-Bytes` real.
ESTIMADO = 8 * 1024 * 1024

_lock = threading.Lock()
_baldes = {}
_cargado = False
_ultima_reserva = 0.0      # lo reservado para la llamada en curso
_ultimo_fallo = None


def _ajuste(nombre):
    """Capacidad y tasa de la ventana, con override por entorno (en bytes)."""
    base = dict(VENTANAS.get(nombre) or {"capacidad": GB, "por_hora": GB})
    prefijo = f"ABRAMS_PRESUPUESTO_{nombre.upper()}"
    try:
        if os.environ.get(prefijo):
            base["capacidad"] = float(os.environ[prefijo])
            base["por_hora"] = float(os.environ[prefijo])
        if os.environ.get(prefijo + "_TASA"):
            base["por_hora"] = float(os.environ[prefijo + "_TASA"])
    except (TypeError, ValueError):
        pass
    return base


def _recargar(balde, ahora):
    """Rellena el balde según el tiempo pasado. Devuelve los bytes disponibles."""
    ajuste = _ajuste(balde["nombre"])
    capacidad = max(1.0, float(ajuste["capacidad"]))
    tasa_s = max(1e-6, float(ajuste["por_hora"]) / 3600.0)
    pasado = max(0.0, min(ahora - float(balde["ts"]), 7 * 24 * 3600.0))
    bytes_ = min(capacidad, float(balde["fichas"]) + pasado * tasa_s)
    balde["fichas"] = bytes_
    balde["ts"] = ahora
    return bytes_


def _leer_disco():
    """Carga el estado guardado una vez. Un archivo roto se ignora, no se propaga."""
    global _cargado
    if _cargado:
        return
    _cargado = True
    try:
        with open(RUTA, encoding="utf-8") as f:
            crudo = json.load(f)
    except (OSError, ValueError, TypeError):
        return
    if not isinstance(crudo, dict):
        return
    ahora = time.time()
    for nombre, datos in crudo.items():
        if not isinstance(datos, dict):
            continue
        try:
            fichas = float(datos.get("fichas", 0.0))
            ts = float(datos.get("ts", ahora))
        except (TypeError, ValueError):
            continue
        if not (0.0 <= fichas <= 1e15) or ts <= 0:
            continue
        if ts > ahora:
            ts = ahora
        _baldes[nombre] = {"nombre": nombre, "fichas": fichas, "ts": ts}


def _guardar_disco():
    """Escribe el estado de forma atómica. Si falla, se anota y se sigue."""
    global _ultimo_fallo
    carpeta = os.path.dirname(RUTA)
    temporal = RUTA + ".tmp"
    try:
        os.makedirs(carpeta, exist_ok=True)
        texto = json.dumps({n: {"fichas": round(b["fichas"], 3),
                                "ts": round(b["ts"], 3)}
                            for n, b in _baldes.items()})
        with open(temporal, "w", encoding="utf-8") as f:
            f.write(texto)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporal, RUTA)
        try:
            dfd = os.open(carpeta, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
        except OSError:
            pass
    except (OSError, TypeError, ValueError) as exc:
        _ultimo_fallo = f"{type(exc).__name__}: {exc}"[:200]
        with contextlib.suppress(OSError):
            os.unlink(temporal)


def _balde(nombre):
    _leer_disco()
    balde = _baldes.get(nombre)
    if balde is None:
        balde = {"nombre": nombre, "fichas": float(_ajuste(nombre)["capacidad"]),
                 "ts": time.time()}
        _baldes[nombre] = balde
    return balde


def disponible(nombre="hora"):
    """Bytes que quedan en esa ventana ahora mismo, sin consumir nada."""
    with _lock:
        return _recargar(_balde(nombre), time.time())


def cabe(cantidad=ESTIMADO):
    """True si la cantidad cabe en TODAS las ventanas. No consume."""
    with _lock:
        ahora = time.time()
        return all(_recargar(_balde(v), ahora) >= cantidad for v in VENTANAS)


def faltan_s(cantidad=ESTIMADO):
    """Segundos hasta que `cantidad` vuelva a caber. 0.0 si ya cabe."""
    with _lock:
        ahora = time.time()
        mayor = 0.0
        for nombre in VENTANAS:
            balde = _balde(nombre)
            bytes_ = _recargar(balde, ahora)
            if bytes_ >= cantidad:
                continue
            tasa_s = max(1e-6, float(_ajuste(nombre)["por_hora"]) / 3600.0)
            mayor = max(mayor, (cantidad - bytes_) / tasa_s)
        return round(mayor, 1)


def reservar(cantidad=ESTIMADO):
    """Aparta `cantidad` antes de la llamada. False si no cabe en alguna ventana."""
    global _ultima_reserva
    with _lock:
        ahora = time.time()
        if any(_recargar(_balde(v), ahora) < cantidad for v in VENTANAS):
            return False
        for nombre in VENTANAS:
            balde = _balde(nombre)
            balde["fichas"] = float(balde["fichas"]) - cantidad
            balde["ts"] = ahora
        _ultima_reserva = float(cantidad)
        _guardar_disco()
        return True


def asentar(real):
    """Corrige la reserva con lo que de verdad se leyó (`X-CH-Read-Bytes`).

    `real` puede ser mayor o menor que lo reservado; el delta se aplica a las dos
    ventanas. Nunca deja un balde por encima de su capacidad ni por debajo de cero.
    """
    global _ultima_reserva
    try:
        real = float(real)
    except (TypeError, ValueError):
        return
    if real < 0:
        return
    with _lock:
        delta = real - _ultima_reserva
        ahora = time.time()
        for nombre in VENTANAS:
            balde = _balde(nombre)
            tope = max(1.0, float(_ajuste(nombre)["capacidad"]))
            balde["fichas"] = min(tope, max(0.0, float(balde["fichas"]) - delta))
            balde["ts"] = ahora
        _ultima_reserva = 0.0
        _guardar_disco()


def devolver():
    """Devuelve la reserva entera: la llamada falló antes de que el servidor leyera."""
    global _ultima_reserva
    with _lock:
        ahora = time.time()
        for nombre in VENTANAS:
            balde = _balde(nombre)
            tope = max(1.0, float(_ajuste(nombre)["capacidad"]))
            balde["fichas"] = min(tope, float(balde["fichas"]) + _ultima_reserva)
            balde["ts"] = ahora
        _ultima_reserva = 0.0
        _guardar_disco()


def retry_s(cabeceras, por_defecto=30.0):
    """Segundos que pide el servidor en `Retry-After`. Nunca lanza, nunca es negativo.

    Acepta las dos formas del estándar: segundos (`Retry-After: 51`) o fecha HTTP.
    """
    try:
        crudo = cabeceras.get("Retry-After") or cabeceras.get("retry-after")
    except AttributeError:
        return por_defecto
    if crudo is None:
        return por_defecto
    texto = str(crudo).strip()
    try:
        return max(0.0, min(float(texto), 3600.0))
    except (TypeError, ValueError):
        pass
    try:
        cuando = email.utils.parsedate_to_datetime(texto)
        return max(0.0, min(cuando.timestamp() - time.time(), 3600.0))
    except (TypeError, ValueError, OverflowError, IndexError):
        return por_defecto


def estado():
    """Foto para diagnóstico: bytes libres, porcentaje usado y cuánto falta."""
    with _lock:
        ahora = time.time()
        foto = {}
        for nombre in VENTANAS:
            balde = _balde(nombre)
            bytes_ = _recargar(balde, ahora)
            tope = max(1.0, float(_ajuste(nombre)["capacidad"]))
            foto[nombre] = {"libres": round(bytes_, 1), "tope": tope,
                            "usado_pct": round(100.0 * (1.0 - bytes_ / tope), 1)}
    if _ultimo_fallo:
        foto["_escritura"] = _ultimo_fallo
    return foto


def resumen():
    """Línea corta para imprimir al final de una corrida."""
    e = estado()
    hora, minuto = e["hora"], e["minuto"]
    return (f"presupuesto: hora {hora['usado_pct']:.0f}% gastado "
            f"({hora['libres'] / GB:.2f} GB libres) · "
            f"minuto {minuto['usado_pct']:.0f}% ({minuto['libres'] / 1e6:.0f} MB libres)")


def reiniciar():
    """Borra el estado en memoria y en disco. Solo para pruebas y reset manual."""
    global _baldes, _cargado, _ultima_reserva
    with _lock:
        _baldes = {}
        _cargado = True
        _ultima_reserva = 0.0
        _guardar_disco()
