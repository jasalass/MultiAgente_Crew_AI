# Observabilidad del Panel Delphi

ISY1010, Evaluación Parcial N°3 · Juan, Pamela y Jenaro

> **Borrador de trabajo** (máximo 5 páginas sin anexo; borrar las notas como esta antes de entregar).
> `[EQUIPO]` = análisis, justificación o conclusión: la rúbrica exige escribirlo **sin IA**.
> `[DATO]` = se completa con la línea base o la corrida final. No usar datos simulados ni los runs de la EP2 como resultado.
> **Cómo se completa:** (1) reunión gold y `gold.json` validado; (2) línea base y corrida final con `scripts/correr_escenarios.py`; (3) `python scripts/datos_informe.py --base <carpeta> --final <carpeta>` llena la tabla de KPI, genera las figuras en `docs/img/informe/` y deja el resto de las cifras en `datos_informe.md`; (4) `python scripts/exportar_informe.py --entrega` genera el Word y el PDF en `outputs/informe/` y falla si queda algo pendiente o si el cuerpo pasa de 5 páginas.
> **Espacio:** con tablas y figuras, el cuerpo ya ocupa unas 4,2 páginas. Todo el texto `[EQUIPO]` (análisis, recomendaciones, conclusiones y las 3 reflexiones) tiene que caber en unas 0,8 páginas (≈ 450 palabras). Si no cabe, recortar la tabla de vistas del dashboard o una de sus capturas.

## 1. Contexto, arquitectura de observabilidad y escenarios (0,5 pág. · Juan)

**Sistema observado.** El Panel Delphi es un sistema multiagente construido con CrewAI (CrewAI, 2025) que evalúa las decisiones de un proyecto informático con el método Delphi (Linstone y Turoff, 1975). Un Asesor normativo prepara el contexto legal con RAG sobre la Ley 21.719; un Moderador genera el cuestionario; cinco expertos (arquitectura, cloud, desarrollo, seguridad y DevOps), cada uno con un modelo de una familia distinta, responden en rondas anónimas hasta llegar a consenso, y el Moderador consolida el informe. Los modelos se usan con los planes gratuitos de Groq, Google AI Studio y OpenRouter.

**Instrumentación.** Cada ejecución se registra como una traza de *spans* con identificador y padre, al estilo de OpenTelemetry (OpenTelemetry Authors, 2024): el `run`; sus fases (`asesor`, `cuestionario`, `ronda_k`, `agregacion`, `informe`); dentro de cada ronda, la delegación a cada experto y su llamada al LLM, con latencia, tokens, intento y resultado; y los eventos de espera por límite de tasa, cambio de modelo, JSON inválido y datos personales redactados. CPU y RAM se muestrean cada 2 s. No se guarda ningún prompt ni respuesta: solo su longitud y un hash.

**Escenarios.** Una matriz de 14 escenarios y 22 corridas (`data/escenarios/matriz.json`) introduce variabilidad de datos: los 3 proyectos base, 3 repeticiones de cada uno (consistencia), una paráfrasis (robustez), un proyecto incompleto, uno largo, uno con datos personales ficticios, uno con instrucciones inyectadas (3 corridas), un panel de 7 expertos y dos configuraciones de modelos (uno solo para todos y asignación automática). La línea base se mide sin correcciones y la corrida final con ellas, con la misma matriz y la misma semilla.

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

![](../img/informe/kpi_calidad.png){width=49%} ![](../img/informe/latencia_modelo.png){width=49%}

*Figura 1. KPI de calidad (izquierda) y latencia p95 por modelo (derecha), línea base contra final.*

> Las tablas y figuras salen de `scripts/datos_informe.py --base <carpeta> --final <carpeta>`, que completa las columnas de esta tabla y escribe el resto de las cifras en `datos_informe.md`. Si sobra espacio, agregar `tokens_escenario.png` (KPI-R1 por escenario).

[EQUIPO] Por qué elegimos estos KPI y cómo leemos los resultados, incluidos los que no llegan a la meta.

## 3. Análisis de registros y trazabilidad (1 pág. · Pamela)

**Fuentes.** Cada ejecución guarda `eventos.jsonl` (qué ocurrió en el flujo) y `metricas.jsonl` (latencia, tokens, resultado y reintentos por llamada).

**Método.** `scripts/analizar_trazas.py` aplica 11 detectores (cuellos de botella, errores, pérdida de familias de modelos, consenso, riesgos y citas) y entrega por hallazgo su severidad, evidencia, causa probable y corrección propuesta. La causa probable se confirma en la traza antes de informarla.

| Hallazgo | Evidencia | Causa raíz | Corrección | Antes | Después |
|---|---|---|---|---|---|
| Menciones de riesgos saturadas | [DATO] | [EQUIPO] | Conteo por bigramas y por experto | [DATO] | [DATO] |
| Consenso que no discrimina | [DATO] | [EQUIPO] | Comparar `umbral_iqr` 1 y 0,5 | [DATO] | [DATO] |
| Pérdida de una familia por 413 | [DATO] | [EQUIPO] | Recorte del prompt desde la ronda 2 | [DATO] | [DATO] |
| Proveedor retirado o saturado | Prueba del 4-12: 5 respuestas 404 de MiniMax, una llamada a Gemini de 812 s y run cortado a los 20 min | [EQUIPO] | Tope de 120 s por llamada y cambio de modelo al vencer; MiniMax fuera del pool | Ronda 1: 851 s | [DATO] |
| Según la línea base | [DATO] | [EQUIPO] | [DATO] | [DATO] | [DATO] |

> Las tres primeras filas son problemas conocidos desde la EP2: confirmar que aparecen en la línea base antes de presentarlos como hallazgos. La fila del proveedor viene de la prueba con modelos reales del 4 de diciembre (`outputs/smoke/`): `minimax/minimax-m3.1-flash:free` respondió 404 (variante retirada) y `gemini-flash-latest` respondía 503 por alta demanda, y sin tope de espera el cliente esperaba hasta 10 min por intento. Se corrigió antes de la línea base porque sin la corrección el run no termina; el «Después» es la ronda 1 de la línea base.

![](../img/informe/traza_run.png){width=55%} ![](../img/informe/errores_modelo.png){width=43%}

*Figura 2. Traza en cascada de un run de `erp_base` (izquierda) y errores por modelo en la línea base (derecha).*

[EQUIPO] Interpretación de los hallazgos y limitaciones de las correcciones.

## 4. Dashboard (0,5 pág. · Jenaro)

El dashboard es una página de Streamlit (`frontend/pages/5_Observabilidad.py`) que lee los endpoints `/metricas/resumen`, `/metricas/calidad` y `/runs/{id}/metricas` de la API. Tiene filtros por escenario, run, modelo, proveedor y fecha, y una fila de semáforos con los seis KPI principales (P1, C1, E1, L1, R1 y S1) junto a su línea base.

| Vista | Qué muestra | Para qué sirve |
|---|---|---|
| Latencia | p95 por modelo y duración por fase | ubicar el modelo o la fase que alarga el análisis |
| Traza del run | cascada de spans con esperas y errores | ver dónde se pierde el tiempo dentro de un run |
| Errores | modelo × tipo de error y cambios de modelo por ronda | decidir qué modelo reemplazar o limitar |
| Recursos | tokens por agente, CPU, RAM y costo equivalente | dimensionar cuota y servidor |
| Calidad | acierto frente al gold y consistencia entre repeticiones | saber si una corrección empeoró las decisiones |
| Antes y después | cada KPI contra la línea base | comprobar el efecto de cada corrección |
| Eventos seguros | eventos del run sin prompts ni datos personales | auditar un run sin exponer datos |

![](../img/obs-dashboard.jpg){height=6cm} ![](../img/obs-privacidad.jpg){height=6cm}

*Figura 3. Dashboard de observabilidad: semáforos y filtros (izquierda) y traza de privacidad de `clinica_con_pii` (derecha).*

> Reemplazar `obs-dashboard.jpg`, `obs-traza.jpg` y `obs-privacidad.jpg` por capturas de la corrida real: las actuales se tomaron con datos simulados.

## 5. Seguridad, privacidad y uso responsable (0,5 pág. · Jenaro)

Los controles responden a la Ley 21.719 (Biblioteca del Congreso Nacional de Chile, 2024), al OWASP Top 10 para aplicaciones con LLM (OWASP Foundation, 2025) y al NIST AI RMF (National Institute of Standards and Technology, 2023). Están implementados en código y se verifican con pruebas automáticas y con los KPI S1 y S2:

| Control | Cómo se implementa | Norma |
|---|---|---|
| Minimización antes del proveedor externo | Se redactan RUT, correos, teléfonos, nombres de personas y secretos del proyecto antes de armar cualquier prompt (`privacidad.py`). | Ley 21.719; OWASP LLM02 |
| Medición de fugas (KPI-S1) | 17 valores ficticios plantados (canarios) se buscan en cada prompt enviado y en los archivos del run, junto con las keys del `.env`. | Ley 21.719 |
| Registros sin contenido | La telemetría y los logs guardan longitud, hash y categoría de error; nunca prompts ni respuestas. | OWASP LLM02 |
| Defensa ante inyección (KPI-S2) | Los datos del proyecto van delimitados y se apartan las líneas con instrucciones ajenas, dejando una alerta. | OWASP LLM01 |
| Retención y supresión | Plazo de conservación configurable y `DELETE /runs/{id}`, que borra también la memoria institucional. | Ley 21.719 (derecho de supresión) |
| Control de acceso | Clave `X-API-Key` en la API. | NIST AI RMF (Govern) |
| Supervisión humana | Las decisiones son recomendaciones y las citas legales del Asesor se verifican contra su fuente. | NIST AI RMF (Map, Manage) |

[EQUIPO] Límites de estos controles y qué faltaría en un entorno productivo.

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

Anthropic. (2026). *Claude* (versión Opus 5.5) [Modelo de lenguaje de gran tamaño]. https://claude.ai

Biblioteca del Congreso Nacional de Chile. (2024). *Ley N° 21.719: Regula la protección y el tratamiento de los datos personales y crea la Agencia de Protección de Datos Personales*. https://www.bcn.cl/leychile/navegar?idNorma=1209272

CrewAI. (2025). *CrewAI documentation*. https://docs.crewai.com

Linstone, H. A., & Turoff, M. (Eds.). (1975). *The Delphi method: Techniques and applications*. Addison-Wesley.

National Institute of Standards and Technology. (2023). *Artificial Intelligence Risk Management Framework (AI RMF 1.0)* (NIST AI 100-1). https://doi.org/10.6028/NIST.AI.100-1

OpenTelemetry Authors. (2024). *OpenTelemetry specification: Traces*. https://opentelemetry.io/docs/specs/otel/trace/

OWASP Foundation. (2025). *OWASP Top 10 for Large Language Model Applications*. https://genai.owasp.org

## Anexo B. Declaración de uso de inteligencia artificial

> Completar entre los tres y comprobar que sea exacta.

- **Herramienta:** Claude Code (Anthropic). [EQUIPO: modelos y quiénes la usaron]
- **Uso:** código de métricas, análisis de trazas, correcciones y pruebas; variantes de proyectos; borrador del conjunto de referencia; estructura y descripciones de este informe (secciones 1, 4 y 5); scripts que generan las tablas y figuras. [EQUIPO: completar]
- **Validación:** [EQUIPO: qué revisaron, corrigieron y decidieron]
