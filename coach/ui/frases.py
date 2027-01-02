"""Los textos del motor, escritos para quien juega.

El motor explica sus decisiones con frases de trabajo («mejor compra ahora (core)», «(n=5,926)», «3 enemigo(s) lo
justifican (fuente: https://…)»). Sirven para depurar y para las pruebas, no para leerse en medio de una partida. Aquí se
convierten en oraciones normales, una sola vez y para todas las pantallas: `/api/estado` ya sale así.
"""
import re

SLOTS = {"weapon": "arma", "vitality": "vitalidad", "spirit": "espíritu"}
HEROES = {"mo_krill": "Mo & Krill", "mo_&_krill": "Mo & Krill", "mc_ginnis": "McGinnis"}
_SLOT = r"(weapon|vitality|spirit|arma|vitalidad|espíritu)"


def _segundos(m):
    s = int(m[1])
    if s <= 0:
        return ""
    if s == 1:
        return "1 segundo"
    return f"unos {s} segundos" if s < 90 else f"unos {round(s / 60)} minutos"


def _veces(n, uno, varios):
    return f"1 {uno}" if str(n) == "1" else f"{n} {varios}"


# (patrón, reemplazo), en orden. Lo que no coincide se queda como está y solo se acomoda al final.
REGLAS = [(re.compile(p), r) for p, r in (
    # fuera lo que es para el desarrollador
    (r"\s*\((?:investigación, )?fuente: [^)]*\)", ""),
    (r"\s*\(WPA de la API, encogido\)", ""),
    (r"\s*\(por almas, no por minuto\)", ""),
    (r"^(mejor compra ahora|siguiente paso del camino) \((?:[^)]*)\)", r"\1"),
    # compra
    (r"^mejor compra ahora", "Es tu mejor compra ahora"),
    (r"^siguiente paso del camino", "Es el siguiente paso de tu build"),
    (r"^componente de (.+?): se absorbe al comprarlo y pagas ([\d,]+) ahora", r"Es parte de \1: pagas \2 ahora y te lo descuenta después"),
    (r"; pagas ([\d,]+) (?:con|por) lo que ya llevas(?: \(lista ([\d,]+)\))?", r". Solo pagas \1 por las piezas que ya tienes"),
    (r"^aprovecha lo que ya llevas \((.+?)\): pagas ([\d,]+) en vez de ([\d,]+)", r"Con \1, que ya tienes, pagas \2 en vez de \3"),
    (r"^farmea ([\d,]+) almas para (.+?) \(ETA (\d+) s\); no gastes en un 800 suelto",
     lambda m: f"Junta {m[1]} almas más para {m[2]}" + (f", {_segundos({1: m[3]})}" if int(m[3]) > 0 else "") + ". No gastes en otra cosa"),
    (r"^faltan ([\d,]+) almas; a tu ritmo son (\d+) s",
     lambda m: f"Te faltan {m[1]} almas" + (f", {_segundos({1: m[2]})} a tu ritmo" if int(m[2]) > 0 else "")),
    (r"^rush a (.+?) \([\d,]+\): faltan ([\d,]+) y llegas en (\d+) s",
     lambda m: f"Ve directo por {m[1]}: te faltan {m[2]} almas" + (f", {_segundos({1: m[3]})}" if int(m[3]) > 0 else "")),
    (r"; al llegar, vende (.+?) \([^)]*\) para hacer sitio", r". Cuando llegues, vende \1 para hacer espacio"),
    (r" · a ([\d,]+) del bonus de " + _SLOT, lambda m: f". Te faltan {m[1]} para el bono de {SLOTS.get(m[2], m[2])}"),
    # venta
    (r"(?:slot )?" + _SLOT + r" lleno: vende (.+?) \((?:te )?devuelve ([\d,]+)\) y entra ([^;·.(]+)",
     lambda m: f"Ya no caben más objetos de {SLOTS.get(m[1], m[1])}. Vende {m[2]} (recuperas {m[3]}) y compra {m[4].strip()}"),
    (r"(?:slot )?" + _SLOT + r" lleno: vende (.+?) (?:y compra|para meter) ([^;·.(]+)",
     lambda m: f"Ya no caben más objetos de {SLOTS.get(m[1], m[1])}. Vende {m[2]} y compra {m[3].strip()}"),
    (r"(?:slot )?" + _SLOT + r" lleno: cuando juntes lo de (.+?), vende (.+?) \(devuelve ([\d,]+)\)",
     lambda m: f"Cuando juntes para {m[2]}, vende {m[3]} (recuperas {m[4]})"),
    (r"(?:slot )?" + _SLOT + r" lleno: para (.+?) \(paso \d+ del camino\) saldrá (.+?) \(devuelve ([\d,]+)\)",
     lambda m: f"Para comprar {m[2]} más adelante, saldrá {m[3]} (recuperas {m[4]})"),
    (r"(?:slot )?" + _SLOT + r" lleno: el más flojo \([^,)]*(?:, se vende en (\d+)% de las partidas)?\)",
     lambda m: "Es el más débil de " + SLOTS.get(m[1], m[1]) + (f"; se vende en {m[2]}% de las partidas" if m[2] else "")),
    (r"(?:slot )?" + _SLOT + r" lleno: (.+?) supera a (.+?) por \+?([\d.]+)pp",
     lambda m: f"{m[2]} rinde más que {m[3]}"),
    (r"^candidato del slot de " + _SLOT + r" \([^)]*\)", lambda m: f"Se puede vender de {SLOTS.get(m[1], m[1])}"),
    (r"^vende (.+?) \([^)]*\): te devuelve ([\d,]+) y entras ya a (.+)", r"Vende \1: recuperas \2 y ya alcanzas \3"),
    (r"^necesita vender algo del slot " + _SLOT, lambda m: f"Tienes que vender algo de {SLOTS.get(m[1], m[1])}"),
    (r"^slot lleno y no hay candidato claro a vender; revisa el inventario antes de comprar (.+)",
     r"Ya no tienes espacio. Revisa tu inventario antes de comprar \1"),
    (r"^build completo: no queda nada del camino", "Ya completaste tu build"),
    (r"^build completo: lo primero que sale es (.+?) \([^)]*\)", r"Ya completaste tu build. Lo primero que puedes vender es \1"),
    (r"^camino completo: la siguiente pieza sale del ranking y cuesta", "Ya completaste tu build. La siguiente opción cuesta"),
    # datos
    (r"^([+-])([\d.]+)pp mejor de lo esperado para su minuto de compra",
     lambda m: f"Rinde {'más' if m[1] == '+' else 'menos'} de lo esperado a esta hora ({m[1]}{m[2]} puntos)"),
    (r"^([+-])([\d.]+)pp en este matchup \(datos de 1\.9 M de partidas\)",
     lambda m: f"{'Funciona bien' if m[1] == '+' else 'Rinde peor'} contra este equipo ({m[1]}{m[2]} puntos)"),
    (r"^combo con lo que ya tienes \(\+([\d.]+)pp\)", r"Combina con lo que ya tienes (+\1 puntos)"),
    (r"^se compra en esta fase y gana ([\d.]+)% \(n=([\d,]+)\)", r"Quien lo compra ahora gana el \1% de las veces (\2 partidas)"),
    (r"^lo compra el (\d+)% de las partidas(?: de (.+?) en esta fase)?", r"Lo compran en el \1% de las partidas"),
    (r"^suele ser la compra siguiente \((\d+)% de las veces\)", r"Suele ser la siguiente compra (\1% de las veces)"),
    (r"^estás en su ventana de compra \(minuto (\d+) de partida\)", r"Es buen momento para comprarlo"),
    (r"^lo mejor disponible ahora en " + _SLOT + r".*", lambda m: f"Lo mejor que hay ahora de {SLOTS.get(m[1], m[1])}"),
    (r"^fase de build \w+: faltan ([\d,]+) almas para el siguiente hito", r"Te faltan \1 almas para la siguiente etapa"),
    (r"^fase de build \w+$", ""),
    (r"^cabe en lo que falta para el hito de ([\d,]+) almas", r"Te acerca a las \1 almas"),
    (r"^(\S+) pp frente a otras compras del mismo tier a esta hora", r"Rinde \1 puntos frente a otras compras de su precio"),
    # rivales y estado
    (r"([^:]+): (\d+) enemigo\(s\) lo justifican(?: y los datos del matchup lo apoyan)?",
     lambda m: f"{m[1]}. Sirve contra {_veces(m[2], 'enemigo', 'enemigos')}"),
    (r"^(\d+) enemigo\(s\) lo justifican(?: y los datos del matchup lo apoyan)?",
     lambda m: f"Sirve contra {_veces(m[1], 'enemigo', 'enemigos')}"),
    (r"(\d+) enemigo\(s\) con esa amenaza", lambda m: f"Sirve contra {_veces(m[1], 'enemigo', 'enemigos')}"),
    (r"; (\S+) va \+?(-?\d+)% en almas sobre tu equipo y es a quien hay que frenar", r". \1 es a quien hay que frenar: va \2% arriba"),
    (r"^(\S+) va \+?(-?\d+)% en almas sobre tu equipo: el siguiente hueco del camino va a lo que lo frena",
     r"\1 va \2% arriba: lo siguiente es frenarlo"),
    (r"^(\S+) va \+?(-?\d+)% sobre tu equipo, pero no hay counter suyo que pague esta fase: build corto y a farmear",
     r"\1 va \2% arriba. Compra barato y junta almas"),
    (r"vas (\d+)% atrás en almas: .*", r"Vas \1% abajo en almas: compra barato por ahora"),
    (r"vas (\d+)% arriba en almas: .*", r"Vas \1% arriba en almas: puedes adelantar tu compra fuerte"),
    (r"vas (\d+)% atrás en almas", r"Vas \1% abajo en almas"),
    (r"^counter de (\S+)", r"Sirve contra \1"),
    (r"^no busques a (\S+) solo: va (-?\d+)% en almas sobre tu equipo", r"No busques a \1 solo: va \2% arriba"),
    (r"^sin desviación: la partida va pareja", "La partida va pareja"),
    (r"\blos spikes\b", "las compras fuertes"),
    (r"\bunos spikes\b", "unas compras fuertes"),
    (r"\bspikes\b", "compras fuertes"),
    (r"\bel spike\b", "la compra fuerte"),
    (r"\bun spike\b", "una compra fuerte"),
    (r"\bspike\b", "compra fuerte"),
    (r"\bel slow\b", "la ralentización"),
    (r"\bun slow\b", "una ralentización"),
    (r"\bslow\b", "ralentización"),
    (r"\b(resistencia|daño) spirit\b", r"\1 espiritual"),
    (r"\bslot (?:de )?" + _SLOT, lambda m: f"espacio de {SLOTS.get(m[1], m[1])}"),
    (r"\(n=([\d,]+)\)", r"(\1 partidas)"),
    (r"(\d)pp\b", r"\1 puntos"),
)]
_NOMBRES: dict = {}


def _heroes():
    """{«wraith»: «Wraith»}: el motor los nombra por su clave interna."""
    if not _NOMBRES:
        try:
            import json
            import os

            from coach import rutas
            with open(os.path.join(str(rutas.raiz_datos()), "data", "heroes.json"), encoding="utf-8") as f:
                crudo = json.load(f)
            filas = crudo.values() if isinstance(crudo, dict) else crudo
            for h in filas:
                nombre = h.get("nombre") or h.get("name") if isinstance(h, dict) else None
                if nombre:
                    _NOMBRES[nombre.lower().replace(" ", "_")] = nombre
        except (OSError, ValueError):
            pass
        _NOMBRES.update(HEROES)
    return _NOMBRES


def heroe(clave):
    """«rat_king» -> «Rat King»."""
    clave = str(clave or "").strip()
    return _heroes().get(clave.lower()) or " ".join(p.capitalize() for p in clave.split("_"))


def frase(texto):
    """Una razón del motor como oración: con mayúscula, sin jerga y con punto final."""
    t = " ".join(str(texto or "").split())
    if not t:
        return ""
    partes = []
    for trozo in t.split(" · "):  # cada añadido del motor es otra oración
        trozo = trozo.strip()
        if re.match(r"a [\d,]+ del bonus de ", trozo):
            trozo = " · " + trozo
        for patron, nuevo in REGLAS:
            trozo = patron.sub(nuevo, trozo)
        trozo = trozo.strip(" .;·")
        if trozo:
            partes.append(trozo)
    t = ". ".join(partes)
    t = re.sub(r"\b([a-z]+(?:_[a-z]+)+)\b", lambda m: heroe(m[1]), t)
    for clave, nombre in _heroes().items():
        if "_" not in clave and clave in t:
            t = re.sub(rf"(?<![\w]){re.escape(clave)}(?![\w])", nombre, t)
    t = re.sub(r"\s*;\s*", ". ", t)
    t = re.sub(r"(^|[.!?]\s+)([a-záéíóúñ])", lambda m: m[1] + m[2].upper(), t)
    return t if not t or t[-1] in ".!?…" else t + "."


TEXTOS = {"motivo", "vende_motivo", "contra", "para", "perfil_motivo", "motivo_ajuste", "razon"}
LISTAS = {"razones", "notas"}


def pulir(dato):
    """Una copia del estado con sus textos escritos para leerse. No cambia ninguna cifra ni decisión."""
    if isinstance(dato, list):
        return [pulir(x) for x in dato]
    if not isinstance(dato, dict):
        return dato
    salida = {}
    for k, v in dato.items():
        if k in TEXTOS and isinstance(v, str):
            salida[k] = frase(v)
        elif k in LISTAS and isinstance(v, list):
            salida[k] = [x for x in (frase(y) if isinstance(y, str) else pulir(y) for y in v) if x]
        else:
            salida[k] = pulir(v)
    return salida
