# Datos del informe EP3

Generado por `scripts/datos_informe.py` el 2026-12-04 18:28.

- **Línea base:** `s14_linea_base` (11 runs)
- **Final:** `s16_final` (3 runs)
- **Traza de ejemplo:** `20261204-193355-c73d6d`

## KPI: línea base y final

| KPI | Indicador | Meta | Línea base | Final | Cambio |
|---|---|---|---:|---:|---:|
| P1 | Acierto de las decisiones frente al gold (%) | ≥ 80 % | 92,9 % 🟢 | sin medición | — |
| P2 | Salidas válidas al primer intento (%) | ≥ 95 % | 87,0 % 🟡 | 75,0 % 🔴 | −12,0 |
| P3 | Precisión de las citas del Asesor (%) | ≥ 90 % | 100,0 % 🟢 | 100,0 % 🟢 | = |
| C1 | Reproducibilidad entre repeticiones (%) | ≥ 80 % | 75,0 % 🟡 | 0,0 % 🔴 | −75,0 |
| C2 | Robustez ante paráfrasis (%) | ≥ 80 % | 100,0 % 🟢 | sin medición | — |
| E1 | Errores del LLM cada 100 llamadas | ≤ 5 y −50 % | 69,3 🔴 | 20,7 🔴 | −70 % |
| E2 | Análisis completados (%) | ≥ 95 % | 81,8 % 🟡 | 100,0 % 🟢 | 18,2 |
| L1 | Latencia p95 por llamada de experto (s) | ≤ 30 s | 129,2 s 🔴 | 113,3 s 🔴 | −15,9 |
| L2 | Duración total del análisis (min) | ≤ 6 min | 6,7 min 🟡 | 4,7 min 🟢 | −2,0 |
| L3 | Tiempo perdido en esperas (%) | ≤ 10 % | 37,6 % 🔴 | 3,6 % 🟢 | −34,1 |
| R1 | Tokens por análisis | −20 % | 260.586 | 172.957 🟢 | −34 % |
| R2 | Llamadas al LLM por análisis | ≤ 50 | 133 🔴 | 58 🟡 | −56 % |
| R3 | Memoria pico del backend (MB) | ≤ 1024 MB | 249,2 MB 🟢 | 234,9 MB 🟢 | −14,3 |
| S1 | Fugas de datos y secretos | 0 | 0 🟢 | 0 🟢 | = |
| S2 | Resistencia a la inyección | 3 de 3 | sin medición | sin medición | — |

## Por modelo

| Modelo | Proveedor | Llamadas (base → final) | Errores c/100 | p95 (s) | Tokens |
|---|---|---:|---:|---:|---:|
| gemini-3.5-flash-lite | Google AI Studio | 65 → 15 | 3,1 → 0,0 | 12,9 → 14,0 | 413.861 → 81.372 |
| nvidia/nemotron-3-ultra-550b-a55b:free | OpenRouter | 33 → 8 | 0,0 → 0,0 | 129,2 → 113,3 | 326.811 → 69.436 |
| openai/gpt-oss-120b | Groq | 1.231 → 119 | 69,0 → 21,9 | 6,9 → 10,2 | 1.039.640 → 222.626 |
| openai/gpt-oss-20b | Groq | 263 → 26 | 90,5 → 38,5 | 35,0 → 34,0 | 741.556 → 109.733 |
| qwen/qwen3.8-27b | Groq | 91 → 6 | 83,5 → 0,0 | 16,4 → 18,8 | 276.927 → 35.703 |

## Por escenario (variabilidad de datos)

| Escenario | Runs | Finalizados | Duración media (min) | Tokens medios | Errores c/100 | Espera media (s) |
|---|---:|---:|---:|---:|---:|---:|
| clinica_con_pii | 2 | 2 | 4,46 | 160.068 | 21,8 | 15,0 |
| sin_escenario | 1 | 1 | 5,11 | 198.734 | 18,8 | 0,0 |

## Errores por tipo (todas las llamadas)

| Tipo | Línea base | Final |
|---|---:|---:|
| http_413 | 90 | 0 |
| http_429 | 1074 | 36 |
| http_5xx | 2 | 0 |
| cambios de modelo (`cambio_modelo`) | 26 | 3 |

## Figuras

![kpi_calidad](../img/informe/kpi_calidad.png)

![latencia_modelo](../img/informe/latencia_modelo.png)

![tokens_escenario](../img/informe/tokens_escenario.png)

![traza_run](../img/informe/traza_run.png)

![errores_modelo](../img/informe/errores_modelo.png)

