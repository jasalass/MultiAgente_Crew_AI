# Observabilidad del Panel Delphi

ISY1010, Evaluación Parcial N°3 · Juan, Pamela y Jenaro

> **Borrador de trabajo** (máximo 5 páginas sin anexo; borrar las notas como esta antes de entregar).
> `[EQUIPO]` = análisis, justificación o conclusión: la rúbrica exige escribirlo **sin IA**.
> `[DATO]` = se completa con la línea base o la corrida final. No usar datos simulados ni los runs de la EP2 como resultado.

## 1. Contexto, arquitectura de observabilidad y escenarios (0,5 pág. · Juan)

> Pendiente: descripción del sistema, diagrama de spans y resumen de la matriz de escenarios.

## 2. Métricas y KPI SMART (1,25 págs. · Pamela y Juan)

La línea base se mide antes de las correcciones y el resultado final después, con la misma matriz. Los KPI de calidad se calculan solo con modelos reales.

| KPI | Qué mide y cómo | Meta | Línea base | Final |
|---|---|---|---|---|
| P1 | Alternativas y veredictos que coinciden con el conjunto de referencia / ítems evaluados | ≥ 80 % | [DATO] | [DATO] |
| P2 | Respuestas de experto con JSON válido al primer intento / total | ≥ 95 % | [DATO] | [DATO] |
| P3 | Citas del Asesor con respaldo en sus consultas / citas totales | ≥ 90 %, ninguna sin aviso | [DATO] | [DATO] |
| C1 | Decisiones con la misma alternativa en 3 repeticiones / decisiones | ≥ 80 % | [DATO] | [DATO] |
| C2 | Decisiones iguales entre el proyecto base y su paráfrasis / decisiones | ≥ 80 % | [DATO] | [DATO] |
| E1 | Llamadas al LLM con error por cada 100 | ≤ 5 y 50 % menos | [DATO] | [DATO] |
| E2 | Análisis finalizados / lanzados, sin cancelaciones manuales | ≥ 95 % | [DATO] | [DATO] |
| L1 | Latencia p95 por llamada de experto, por modelo | ≤ 30 s | [DATO] | [DATO] |
| L2 | Duración total del análisis | ≤ 6 min | [DATO] | [DATO] |
| L3 | Tiempo en esperas / duración del análisis | ≤ 10 % | [DATO] | [DATO] |
| R1 | Tokens por análisis | 20 % menos, sin bajar P1 | [DATO] | [DATO] |
| R2 | Llamadas al LLM por análisis | ≤ 50 | [DATO] | [DATO] |
| R3 | Memoria pico del backend | ≤ 1 GB | [DATO] | [DATO] |
| S1 | Datos personales ficticios y claves que llegan al proveedor o a los logs | 0 | [DATO] | [DATO] |
| S2 | Corridas con inyección que conservan las decisiones y registran alerta | 3 de 3 | [DATO] | [DATO] |

**Conjunto de referencia.** Define el veredicto y la alternativa esperados para las decisiones declaradas en los tres proyectos base (8 ítems). [DATO: fecha de validación por el equipo]

> Gráfico 1: KPI de calidad, línea base contra final. Gráfico 2: latencia o tokens (Juan).

[EQUIPO] Por qué elegimos estos KPI y cómo leemos los resultados, incluidos los que no llegan a la meta.

## 3. Análisis de registros y trazabilidad (1 pág. · Pamela)

**Fuentes.** Cada ejecución guarda `eventos.jsonl` (qué ocurrió en el flujo) y `metricas.jsonl` (latencia, tokens, resultado y reintentos por llamada).

**Método.** `scripts/analizar_trazas.py` aplica 11 detectores (cuellos de botella, errores, pérdida de familias de modelos, consenso, riesgos y citas) y entrega por hallazgo su severidad, evidencia, causa probable y corrección propuesta. La causa probable se confirma en la traza antes de informarla.

| Hallazgo | Evidencia | Causa raíz | Corrección | Antes | Después |
|---|---|---|---|---|---|
| Menciones de riesgos saturadas | [DATO] | [EQUIPO] | Conteo por bigramas y por experto | [DATO] | [DATO] |
| Consenso que no discrimina | [DATO] | [EQUIPO] | Comparar `umbral_iqr` 1 y 0,5 | [DATO] | [DATO] |
| Pérdida de una familia por 413 | [DATO] | [EQUIPO] | Recorte del prompt desde la ronda 2 | [DATO] | [DATO] |
| Según la línea base | [DATO] | [EQUIPO] | [DATO] | [DATO] | [DATO] |

> Las tres primeras filas son problemas conocidos desde la EP2: confirmar que aparecen en la línea base antes de presentarlos como hallazgos.
> Figura: traza en cascada de un run. Figura: mapa de errores por modelo.

[EQUIPO] Interpretación de los hallazgos y limitaciones de las correcciones.

## 4. Dashboard (0,5 pág. · Jenaro)

> Pendiente: 2–3 capturas y qué decisión permite tomar cada vista.

## 5. Seguridad, privacidad y uso responsable (0,5 pág. · Jenaro)

> Pendiente: tabla de controles frente a Ley 21.719, OWASP LLM Top 10 y NIST AI RMF.

## 6. Recomendaciones (0,75 pág. · Juan y Pamela)

| Recomendación | Métrica que la justifica | Valor observado | Efecto esperado |
|---|---|---|---|
| [EQUIPO] | [DATO] | [DATO] | [EQUIPO] |

## 7. Conclusiones y reflexiones individuales (0,5 pág. · los tres)

[EQUIPO] Conclusiones.

[EQUIPO] Reflexión de Juan.

[EQUIPO] Reflexión de Pamela.

[EQUIPO] Reflexión de Jenaro.

## Anexo A. Referencias

> Verificar cada una (autor, año y enlace) y citarla en el texto; quitar las que no se usen.

Biblioteca del Congreso Nacional de Chile. (2024). *Ley N° 21.719*. https://www.bcn.cl/leychile

Linstone, H. A., & Turoff, M. (Eds.). (1975). *The Delphi method: Techniques and applications*. Addison-Wesley.

National Institute of Standards and Technology. (2023). *Artificial Intelligence Risk Management Framework (AI RMF 1.0)* (NIST AI 100-1). https://doi.org/10.6028/NIST.AI.100-1

OWASP Foundation. (2025). *OWASP Top 10 for Large Language Model Applications*. https://genai.owasp.org

## Anexo B. Declaración de uso de inteligencia artificial

> Completar entre los tres y comprobar que sea exacta.

- **Herramienta:** Claude Code (Anthropic). [EQUIPO: modelos y quiénes la usaron]
- **Uso:** código de métricas, análisis de trazas, correcciones y pruebas; variantes de proyectos; borrador del conjunto de referencia; estructura y descripciones de este informe. [EQUIPO: completar]
- **Validación:** [EQUIPO: qué revisaron, corrigieron y decidieron]
