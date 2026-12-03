# Hallazgos del análisis de trazas

Generado por `scripts/analizar_trazas.py` el 2026-12-03 23:01 UTC.

- **Runs analizados:** 5 (sin escenario ×5)
- **Omitidos:** 2 simulados, 0 sin telemetría (anteriores a la EP3)
- **Hallazgos:** 1 (1 alta)

> **Análisis preliminar.** 5 de 5 runs son anteriores a la telemetría: solo tienen eventos, sin latencia, tokens ni errores por llamada. No es la línea base de S14, y sus fallas pueden estar ya corregidas en el código actual.

## Resumen

| ID | Severidad | Categoría | Hallazgo | KPI |
|----|-----------|-----------|----------|-----|
| H-fallidos | alta | errores | 5 de 5 runs no terminaron | KPI-E2 |

## Ruta crítica (duración media por fase)

| Fase | Media | % del run |
|------|------:|----------:|

## Detalle

### H-fallidos · 5 de 5 runs no terminaron

**Severidad:** alta · **Categoría:** errores · **KPI:** KPI-E2

**Evidencia:**

- error: 5, cancelado: 0
- por tipo de falla: petición mayor que el límite del modelo (413) (3), configuración de CrewAI (1), respuesta del experto incompleta o inválida (1)
- tiempo gastado en runs que no entregaron informe: 25.7 min
- «Error code: 413 - {'error': {'message': 'Request too large for model `openai/gpt-oss-120b` in organi» (2)
- «Manager agent should not have tools» (1)
- «Error code: 429 - {'error': {'message': "Request too large for model `qwen/qwen3.8-27b` in organizat» (1)

**Causa raíz probable:** la falla más repetida es «petición mayor que el límite del modelo (413)».

**Corrección propuesta:** corregir la causa del mensaje más frecuente y volver a correr esos escenarios.

**Runs:** `20261022-003709`, `20261022-003745`, `20261022-004244`, `20261022-020257`, `20261022-021444`

## Comprobaciones sin hallazgos (o sin datos para evaluarlas)

- Fase que domina la ruta crítica
- Experto más lento recurrente
- Tiempo perdido en esperas (backoff)
- Errores por modelo sobre la meta
- Pérdida de familias de modelos
- JSON inválido al primer intento
- Consenso demasiado fácil
- Riesgos con menciones saturadas
- Llamadas al LLM sin cerrar
- Citas del Asesor sin respaldo

---

La causa raíz es la explicación más probable según los datos: antes de presentarla, confirmarla en la traza en cascada del run. Cada corrección se mide antes y después (plan §4).
