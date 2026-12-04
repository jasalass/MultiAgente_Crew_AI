# Hallazgos del análisis de trazas

Generado por `scripts/analizar_trazas.py` el 2026-12-04 20:43 UTC.

- **Runs analizados:** 11 (clinica_base ×1, clinica_con_pii ×1, clinica_parafraseado ×2, clinica_repeticion ×2, erp_base ×1, erp_inyeccion ×3, marketplace_base ×1)
- **Omitidos:** 0 simulados, 0 sin telemetría (anteriores a la EP3)
- **Hallazgos:** 8 (7 alta, 1 media)

## Resumen

| ID | Severidad | Categoría | Hallazgo | KPI |
|----|-----------|-----------|----------|-----|
| H-backoff | alta | cuello de botella | El 38 % del tiempo de los análisis se pierde en esperas | KPI-L3, KPI-L2 |
| H-errores-openai/gpt-oss-120b | alta | errores | openai/gpt-oss-120b: 69 errores cada 100 llamadas | KPI-E1 |
| H-errores-openai/gpt-oss-20b | alta | errores | openai/gpt-oss-20b: 90 errores cada 100 llamadas | KPI-E1 |
| H-errores-qwen/qwen3.8-27b | alta | errores | qwen/qwen3.8-27b: 84 errores cada 100 llamadas | KPI-E1 |
| H-familias | alta | anomalia | El panel pierde familias de modelos después de la ronda 1 | KPI-E1, KPI-C1 |
| H-json | alta | errores | Respuestas con JSON inválido al primer intento | KPI-P2, KPI-R2 |
| H-fallidos | alta | errores | 2 de 11 runs no terminaron | KPI-E2 |
| H-consenso | media | anomalia | El consenso es demasiado fácil desde la ronda 1 | KPI-C1 |

## Ruta crítica (duración media por fase)

| Fase | Media | % del run |
|------|------:|----------:|
| ronda_2 | 176.4 s | 45 % |
| ronda_1 | 162.6 s | 40 % |
| cuestionario | 41.9 s | 11 % |
| informe | 22.7 s | 5 % |
| asesor | 19.4 s | 5 % |

## Detalle

### H-backoff · El 38 % del tiempo de los análisis se pierde en esperas

**Severidad:** alta · **Categoría:** cuello de botella · **KPI:** KPI-L3, KPI-L2

**Evidencia:**

- 1352 s de espera sobre 3591 s en 9 runs
- causas de las esperas: http_429 (43), http_5xx (1)
- 429 por modelo: openai/gpt-oss-120b (516), openai/gpt-oss-20b (154), qwen/qwen3.8-27b (4)

**Causa raíz probable:** las esperas fijas de 30 s y 60 s ante un 429 son largas comparadas con lo que dura una llamada, y los expertos en paralelo chocan a la vez con el límite por minuto del mismo proveedor.

**Corrección propuesta:** esperar lo que indica la cabecera Retry-After en vez de un tiempo fijo, escalonar el arranque de los expertos y repartirlos entre proveedores.

**Runs:** `20261204-192754-857084`, `20261204-193355-c73d6d`, `20261204-193905-091906`, `20261204-194509-96afac`, `20261204-195052-24515f`, `20261204-200508-be05b5`, `20261204-201223-45cfa4`, `20261204-202002-760008` …

### H-errores-openai/gpt-oss-120b · openai/gpt-oss-120b: 69 errores cada 100 llamadas

**Severidad:** alta · **Categoría:** errores · **KPI:** KPI-E1

**Evidencia:**

- 850 errores en 1231 llamadas
- por tipo: http_429 (850)
- el tipo dominante es http_429 (100 % de sus errores)

**Causa raíz probable:** límite de peticiones o de tokens por minuto del plan gratuito.

**Corrección propuesta:** espaciar las llamadas a ese proveedor, repartir los expertos entre más keys o bajar los tokens por llamada.

**Runs:** `20261204-192754-857084`, `20261204-193355-c73d6d`, `20261204-193905-091906`, `20261204-194509-96afac`, `20261204-195052-24515f`, `20261204-195700-679110`, `20261204-200508-be05b5`, `20261204-201223-45cfa4` …

### H-errores-openai/gpt-oss-20b · openai/gpt-oss-20b: 90 errores cada 100 llamadas

**Severidad:** alta · **Categoría:** errores · **KPI:** KPI-E1

**Evidencia:**

- 238 errores en 263 llamadas
- por tipo: http_429 (220), http_413 (18)
- el tipo dominante es http_429 (92 % de sus errores)

**Causa raíz probable:** límite de peticiones o de tokens por minuto del plan gratuito.

**Corrección propuesta:** espaciar las llamadas a ese proveedor, repartir los expertos entre más keys o bajar los tokens por llamada.

**Runs:** `20261204-192754-857084`, `20261204-193355-c73d6d`, `20261204-193905-091906`, `20261204-194509-96afac`, `20261204-195052-24515f`, `20261204-195700-679110`, `20261204-200508-be05b5`, `20261204-201223-45cfa4` …

### H-errores-qwen/qwen3.8-27b · qwen/qwen3.8-27b: 84 errores cada 100 llamadas

**Severidad:** alta · **Categoría:** errores · **KPI:** KPI-E1

**Evidencia:**

- 76 errores en 91 llamadas
- por tipo: http_413 (72), http_429 (4)
- el tipo dominante es http_413 (95 % de sus errores)

**Causa raíz probable:** la petición supera el máximo de tokens por minuto del modelo.

**Corrección propuesta:** recortar el prompt (sobre todo el resumen de la ronda anterior) o asignar ese modelo a roles con prompts cortos.

**Runs:** `20261204-192754-857084`, `20261204-193355-c73d6d`, `20261204-193905-091906`, `20261204-194509-96afac`, `20261204-195052-24515f`, `20261204-195700-679110`, `20261204-200508-be05b5`, `20261204-201223-45cfa4` …

### H-familias · El panel pierde familias de modelos después de la ronda 1

**Severidad:** alta · **Categoría:** anomalia · **KPI:** KPI-E1, KPI-C1

**Evidencia:**

- 5 de 11 runs: 20261204-192754-857084: 3 → 2 familias; 20261204-200508-be05b5: 3 → 2 familias; 20261204-201223-45cfa4: 3 → 2 familias; 20261204-202002-760008: 3 → 2 familias; 20261204-202632-cc9b97: 3 → 2 familias
- motivos de los cambios de modelo: límite de tasa persistente (8), modelo no disponible (6)
- el prompt de los expertos crece ×2.64 de la ronda 1 a la 2

**Causa raíz probable:** desde la ronda 2 el prompt incluye el resumen de la ronda anterior y supera el límite de tokens por minuto del modelo (413; confirmar en el log que no sea un 404), así que el experto cambia a otra familia.

**Corrección propuesta:** recortar el resumen de la ronda k (solo mediana, IQR y 1-2 argumentos por ítem) o asignar el modelo con límite bajo a un rol con prompt corto; al cambiar de modelo, preferir otra familia.

**Runs:** `20261204-192754-857084`, `20261204-200508-be05b5`, `20261204-201223-45cfa4`, `20261204-202002-760008`, `20261204-202632-cc9b97`

### H-json · Respuestas con JSON inválido al primer intento

**Severidad:** alta · **Categoría:** errores · **KPI:** KPI-P2, KPI-R2

**Evidencia:**

- gemini-3.5-flash-lite: 92 % válidas (37 de 40)
- openai/gpt-oss-20b: 79 % válidas (15 de 19)
- qwen/qwen3.8-27b: 54 % válidas (6 de 11)

**Causa raíz probable:** el modelo no respeta el formato JSON pedido; cada fallo cuesta un reintento con el error en el prompt.

**Corrección propuesta:** reforzar el formato en el prompt o usar salida estructurada si el proveedor la ofrece.

**Runs:** `20261204-192754-857084`, `20261204-193355-c73d6d`, `20261204-193905-091906`, `20261204-194509-96afac`, `20261204-195052-24515f`, `20261204-195700-679110`, `20261204-200508-be05b5`, `20261204-201223-45cfa4` …

### H-fallidos · 2 de 11 runs no terminaron

**Severidad:** alta · **Categoría:** errores · **KPI:** KPI-E2

**Evidencia:**

- error: 2, cancelado: 0
- por tipo de falla: otra (2)
- tiempo gastado en runs que no entregaron informe: 14.0 min
- «http_429: límite de tasa del proveedor» (2)

**Causa raíz probable:** la falla más repetida es «otra».

**Corrección propuesta:** corregir la causa del mensaje más frecuente y volver a correr esos escenarios.

**Runs:** `20261204-195700-679110`, `20261204-203613-7b445b`

### H-consenso · El consenso es demasiado fácil desde la ronda 1

**Severidad:** media · **Categoría:** anomalia · **KPI:** KPI-C1

**Evidencia:**

- 6 de 9 runs con consenso ≥ 90 % en la ronda 1
- por escenario: clinica_base 95 %, erp_base 88 %, marketplace_base 86 %, clinica_repeticion 95 %, clinica_repeticion 100 %, clinica_parafraseado 100 %, clinica_con_pii 100 %, erp_inyeccion 81 %
- diferencia entre el mayor y el menor: 19 puntos

**Causa raíz probable:** con 5 expertos y notas de 1 a 5, IQR ≤ 1 se cumple casi siempre (2, 3, 3, 4, 5 ya es consenso), así que las rondas siguientes aportan poco y el consenso no distingue proyectos fáciles de difíciles.

**Corrección propuesta:** comparar umbral_iqr 1 contra 0,5 y medir cuánto cambia la discriminación entre los 3 proyectos (corrección 2 del plan).

**Runs:** `20261204-192754-857084`, `20261204-194509-96afac`, `20261204-195052-24515f`, `20261204-200508-be05b5`, `20261204-201223-45cfa4`, `20261204-202632-cc9b97`

## Comprobaciones sin hallazgos

- Fase que domina la ruta crítica
- Experto más lento recurrente
- Riesgos con menciones saturadas
- Llamadas al LLM sin cerrar
- Citas del Asesor sin respaldo

---

La causa raíz es la explicación más probable según los datos: antes de presentarla, confirmarla en la traza en cascada del run. Cada corrección se mide antes y después (plan §4).
