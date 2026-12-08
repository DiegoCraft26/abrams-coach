# Decisión: dejar el coach 100 % API (sin visión)

- **Fecha:** 2026-11-29
- **Estado:** **propuesta, no aprobada**
- **Motivo:** rendimiento
- **Informe completo:** `informes/AUDIT-RENDIMIENTO-2026-11-29.md`

## Decisión propuesta

Migrar `abrams-coach` a un modo **100 % API**: apagar la visión (OCR del HUD y visión-LLM sobre
imágenes) y quedarse con el broadcast de `api.deadlock-api.com` más el `console.log` del juego como
fuente de identidad.

## Por qué

La hipótesis de partida era que la captura + OCR del HUD era el cuello de botella. **Los datos no la
sostienen:**

- Ninguna de las 36 637 filas de `salida/decisiones.jsonl` viene de la ruta OCR (todas `fuente:
  "en_vivo"`).
- Con el broadcast fresco, el hilo del HUD **no captura** (`coach/nucleo_vivo.py:119`).
- Una lectura de HUD cuesta **112 ms** y corre como mucho **0.5 veces por segundo** (≤5.6 % de un
  núcleo); el motor de decisión son **8 ms**.
- El **85.1 %** del tiempo de escucha activa (26.2 h de 30.8 h) es la espera deliberada de **3 s** del
  grifo de la API (`coach/en_vivo.py:45`).

## Lo que hay que resolver ANTES de aprobarla

Quitar la visión **no ahorra carga y sí quita cobertura**: en las últimas dos semanas, **1 943 de 1 943**
descubrimientos del `match_id` salieron del HUD o del `console.log` que él alimenta, y **680 de ellos
(35 %)** no tenían `console.log` que los respaldara. El OCR además falla el **34.5 %** de las lecturas
del id (caja de 140 px para ids de 9 dígitos), y cada fallo dispara un ciclo de sondeo de ~21 s.

Por eso la propuesta va **condicionada** a los pasos 0–3 del plan (§10 del informe): instrumentar,
apagar primero la visión-LLM (la que sí cuesta ~23 s por cuadro), promover `log_juego` a capa 1 y
arreglar la caja del `match_id`. Sólo después tiene sentido `--sin-hud` por defecto.

## Restricción vigente (no negociable en esta decisión)

La **resolución de captura es fija**: no se puede bajar, ni reducir los fps de la fuente, ni cambiar el
formato de los cuadros. La migración **no se apoya en nada de eso**. La ganancia que sí existe sin tocar
la fuente está medida en §12.3 del informe: **un solo `tesseract` para reloj y oro = −55 % de CPU** de la
etapa (262 → 117 ms), y el recorte por ROI ya está implementado.

Sobre el impacto en el juego (§13 del informe): con broadcast sano el coach **no captura ni hace OCR**
(0 capturas, 0 `tesseract`); consume 0.27 % de un hilo de CPU y no escribe en disco más que ~100 B/s de
JSONL. **Los 5 GB de `grabaciones/` no los escribe el coach**, sino un grabador externo.

## Qué NO se aprueba con esto

- No se toca código de producción en esta decisión: es una propuesta escrita.
- No se sube la cadencia del grifo de 3 s: la cuota es de 6 espectáculos/hora por IP y ya se agotó una
  vez (125.7 min de espera forzada el 2026-11-18).
- No se borra nada de `grabaciones/` ni de `datos/`.
