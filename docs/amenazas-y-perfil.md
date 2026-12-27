# Amenazas, perfil de build y counters

Fecha: 2026-11-10. Pedido de Diego: «el coach tiende a ser general y siempre tiene una
build preestablecida; debería marcar personajes peligrosos del otro equipo para no
buscarlos solo y comprar counters, y ser más dinámico con las builds».

Tres piezas nuevas y una regla de convivencia entre ellas.

## 1. Amenazas (`coach/decision/amenazas.py`)

Compara las almas de cada enemigo contra la **media de tu equipo** (tú + aliados con
almas). No contra la media enemiga: así un rival que está dos ítems por delante no queda
diluido por los que van mal en su propio equipo.

| Nivel | Regla | Qué hace |
|---|---|---|
| `critico` | +35% o +8,000 almas | Se marca `evitar_solo` siempre |
| `alto` | +15% o +4,000 almas | `evitar_solo` si además va +25% o +2 bajas netas |
| `parejo` | resto | Sin marca |
| `flojo` | −20% o menos | Pelea ganable, se dice |

La ficha viaja al panel: chip rojo `EVITAR <HÉROE>` en la cabecera, fila teñida y etiqueta
`EVITAR` en la rejilla de enemigos, y el motivo («40,000 almas más que la media de tu
equipo (+50%)») en el tooltip.

Sin aliados con almas no hay comparación posible y se dice (`nivel: null`); no se
inventa una amenaza contra la media enemiga.

## 2. Counters atados a la amenaza (`coach/decision/situacionales.py`)

`bonus_contexto()` ya desbloqueaba ítems situacionales por composición. Ahora recibe la
lista de amenazas y multiplica su peso cuando el rival que justifica la señal es el que
va por encima: `critico ×1.6`, `alto ×1.25`. El motivo nombra al rival y su ventaja.

`camino._objetivo()` deja pasar el counter del crítico sin esperar la ventana de fase ni
el tope de precio del perfil: si ese rival está ganando la partida, se frena. El counter
de composición sigue siendo oportunista y barato (≤ 3,200): un tier 4 de 6,400 solo se
compra cuando el rival que lo justifica ya está ganando.

`contra_composicion` gana `urgente`, `contra_quien` y `peso_amenaza`, y los urgentes se
ordenan primero. El panel dice «frena a Haze: va por encima».

### Héroes clasificados sin activar (Issue #35, 2026-12-21)

La activación completa de los tags de `nurse_harrow`, `paradox`, `rat_king`, `silver`, `venator`
y `vyper` (PR #18) no pasaba la puerta de `CALIDAD.md`. La clasificación de kits se conserva,
pero solo la cura de `nurse_harrow` puntúa. El resto está en `situacionales.SIN_ACTIVAR`,
que el motor no lee:

| héroe | activo | clasificado sin activar |
|---|---|---|
| nurse_harrow | heal | cc |
| paradox | – | spirit, cc, movilidad |
| silver | – | cc, movilidad |
| venator | – | cc, movilidad |
| vyper | – | spirit, cc, movilidad |
| rat_king | – | – (`SIN_AMENAZA`) |

A/B de las 16 combinaciones de señales (una señal activa = para todos los héroes de la tabla
que la tienen). Banco: 8 800 estados, `--max-por-heroe 200`, semilla 7. `evaluar_motor.py
--partidas 200`: 2 158 estados. `PYTHONHASHSEED=0`; la latencia se midió con 8 corridas en
paralelo.

| tags activos en los 6 | invar.+excep. | atasco barato / oro % | rareza % | flip % | acuerdo gana / pierde % (k) | residual pp | ΔW pp | diversidad | estabilidad % | ms |
|---|---|---|---|---|---|---|---|---|---|---|
| ninguno | 0+0 | 40.58/16.73 | 4.52 | 7.0 | 17.58/15.13 (742/693) | +0.0170 | +0.52 | 28 | 49.6 | 4.27 |
| heal | 0+0 | 40.53/16.73 | 4.52 | 6.97 | 17.58/15.11 (742/692) | +0.0170 | +0.52 | 28 | 49.6 | 4.65 |
| spirit | 0+0 | 40.36/17.01 | 4.65 | 7.19 | 17.35/15.13 (732/693) | +0.0165 | +0.48 | 28 | 49.5 | 4.61 |
| cc | 0+0 | 42.64/17.9 | 4.36 | 7.04 | 17.25/14.78 (728/677) | +0.0169 | +0.51 | 29 | 49.6 | 4.48 |
| movilidad | 0+0 | 41.15/16.95 | 4.82 | 6.86 | 17.58/14.93 (742/684) | +0.0170 | +0.52 | 28 | 49.5 | 4.32 |
| heal+spirit | 0+0 | 40.31/17.01 | 4.65 | 7.15 | 17.35/15.11 (732/692) | +0.0165 | +0.48 | 28 | 49.5 | 4.64 |
| heal+cc | 0+0 | 42.59/17.9 | 4.36 | 7.0 | 17.25/14.78 (728/677) | +0.0169 | +0.51 | 29 | 49.6 | 4.59 |
| heal+movilidad | 0+0 | 41.1/16.95 | 4.82 | 6.82 | 17.58/14.91 (742/683) | +0.0170 | +0.52 | 28 | 49.5 | 4.78 |
| spirit+cc | 0+0 | 42.42/18.07 | 4.47 | 7.19 | 17.01/14.78 (718/677) | +0.0164 | +0.47 | 29 | 49.6 | 4.22 |
| spirit+movilidad | 0+0 | 40.85/17.18 | 4.9 | 7.08 | 17.35/14.98 (732/686) | +0.0164 | +0.48 | 28 | 49.5 | 4.28 |
| cc+movilidad | 0+0 | 43.05/18.12 | 4.6 | 6.86 | 17.25/14.65 (728/671) | +0.0169 | +0.51 | 29 | 49.6 | 4.4 |
| heal+spirit+cc | 0+0 | 42.37/18.07 | 4.47 | 7.15 | 17.01/14.78 (718/677) | +0.0164 | +0.47 | 29 | 49.6 | 4.64 |
| heal+spirit+movilidad | 0+0 | 40.8/17.18 | 4.9 | 7.04 | 17.35/14.96 (732/685) | +0.0164 | +0.48 | 28 | 49.5 | 4.55 |
| heal+cc+movilidad | 0+0 | 42.99/18.12 | 4.6 | 6.82 | 17.25/14.65 (728/671) | +0.0169 | +0.51 | 29 | 49.6 | 4.61 |
| spirit+cc+movilidad | 0+0 | 42.75/18.23 | 4.66 | 7.04 | 17.01/14.69 (718/673) | +0.0164 | +0.48 | 29 | 49.5 | 4.44 |
| heal+spirit+cc+movilidad | 0+0 | 42.69/18.23 | 4.66 | 7.0 | 17.01/14.69 (718/673) | +0.0164 | +0.48 | 29 | 49.5 | 4.44 |

`spirit` sola baja el residual 2.9 %. `cc` cumple los criterios numéricos, pero sube el atasco
barato 2 puntos y baja el acuerdo. `movilidad` cumple, pero baja el acuerdo de las partidas
perdidas y sube atasco y rareza. `heal` deja todo igual (±1 acierto). Para activar otra señal
hay que repetir el A/B.

## 3. Perfil del camino (`coach/decision/perfil.py`)

`camino.construir()` cacheaba un único camino por héroe: la misma compra en las 50
partidas. Ahora el camino se construye con un perfil vigente, derivado del estado:

| Perfil | Cuándo | Efecto en el camino |
|---|---|---|
| `contra` | hay un enemigo `critico` | entra **un** counter de su kit; el resto sigue |
| `atras` | −10% de almas o menos | tope de precio 3,200 y los baratos primero |
| `arriba` | +10% o más | tope ampliado a 6,400: el spike se adelanta |
| `base` | partida pareja | camino histórico |

La **apertura no cambia** (`_base` sigue fijando las tres piezas de 800): lo que cambia es
lo de después, que es lo que se repetía partida tras partida.

La elección de cada paso mezcla frecuencia real del grafo (normalizada, peso 0.60),
economía del perfil (0.28) y balance de slots (0.12). Antes ganaba siempre la arista más
frecuente y el perfil no movía nada.

## Determinismo

Todo se calcula con el reloj en bloques de 10 s, el inventario y las almas: dos lecturas
del mismo momento dan la misma compra y el mismo camino (`tests/test_invariantes.py`,
18 consultas por estado). El perfil entra en la clave de caché del camino.

## 4. Estabilidad: el vaivén del oro

Medido con `herramientas/linea_tiempo.py` sobre 40 partidas reales, una muestra por
minuto. «Cambio de opinión» = cambia el objetivo **y** el anterior no se había comprado
(si se compró, es progreso del build, no un cambio de idea).

| Antes (build fijo de 9 pasos) | Ahora |
|---|---|
| 3.42 cambios de opinión por partida (1.02 por 10 min) | 3.17 (0.96 por 10 min) |
| «build completo»: 3.17 muestras por partida, máx 25 | **0** |
| Slowing Bullets: 113 muestras (top 5) | fuera del top 8 |

Dos causas del vaivén, las dos cerradas:

1. **El camino se acababa a los 9 pasos.** Con 9 ítems comprados y 12 huecos, el motor
   decía «build completo» al minuto 17 (visto en la partida 132719617, con 37k en el
   bolsillo). Ahora el camino tiene 12 pasos (los 12 slots), se rellena con lo mejor que
   quepa cuando el grafo se queda corto, y si aun así no hay nada dice la siguiente pieza
   del ranking en vez de «completo».
2. **El counter de composición competía con el camino.** Slowing Bullets aparecía como
   recomendación principal cada vez que dos enemigos eran móviles, y oscilaba con el oro
   («ahorra Hunter's Aura» ↔ «compra Slowing Bullets»). Desde el 2026-11-18 el counter
   de composición **entra en el camino como un paso más** (uno solo, marcado `counter`
   en la tira) y el panel no tiene caja aparte: una sola línea, sin consejos que se
   contradicen. Un 6 400 de composición no entra salvo que su rival sea `critico`.

## 5. Remontada

Yendo atrás (−10%) el camino se acorta a piezas de ≤3,200. Pasado el minuto 20 el perfil
se llama **remontada**: piezas baratas de impacto inmediato, nada de perseguir un 6,400
que no se paga, y nunca «build completa».

Lo que **no** hay todavía: un modelo entrenado con remontadas reales. `replay_cache.json`
solo guarda tu net worth, no el de los 12 jugadores, así que no se puede saber si ibas
perdiendo por equipo. La API sí trae `stats` por jugador (`/v1/matches/{id}/metadata`);
hace falta descargar una muestra con los 12 y reconstruir la curva de equipo para medir
«ítems que compran los que remontan». Es el siguiente paso, no algo hecho.

## Pruebas

`tests/test_amenazas.py`: 24 comprobaciones — nivel y alerta, perfil por economía, el
counter del crítico dentro del camino, inicio idéntico entre perfiles, y determinismo a
0 y 3 s.

## Lo que esto no hace (honesto)

- No mira el inventario de los enemigos para decidir el counter: usa su héroe y sus
  almas. El broadcast sí trae sus 12 ítems, así que es el siguiente paso natural.
- Los umbrales son criterio, no estadística del proyecto; están en `UMBRALES` para
  moverlos sin tocar lógica.
- La apertura sigue siendo fija a propósito.
