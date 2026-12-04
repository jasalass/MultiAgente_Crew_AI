# Guion de la presentación EP3: Observabilidad del Panel Delphi

**Formato (rúbrica):** 10 min de exposición + 10 min de preguntas · los tres hablan · apoyo visual: dashboard en vivo + 6 a 8 diapositivas.
**Evalúa:** IE6 (patrones y anomalías), IE7 (mejora y escalabilidad), IE8 (seguridad, ética y privacidad), IE9 (lenguaje técnico y defensa con datos del dashboard). Cada uno pesa 10 %.

> **Marcas de este guion**
> - `[DATO]`: se completa con la corrida real (línea base sin corrección y final con corrección). **No usar las cifras del ensayo simulado.**
> - `[EQUIPO]`: conclusión o justificación técnica. La rúbrica prohíbe redactarlas con IA: cada uno las escribe y las dice con sus palabras. Aquí solo va qué debe cubrir.

---

## 0. Antes de presentar (o de grabar el video)

### 0.1 Datos reales

Hace falta el `.env` real, con las keys de Google AI Studio y Groq, y además `DELPHI_SIMULADO=false`, `USE_MOCKS=false` y `DELPHI_API_KEY=<una clave cualquiera>`. La misma clave la leen la API, Streamlit y el script.

1. **Línea base (sin corrección).** Con `DELPHI_RECORTAR_RONDA_K=false` en el `.env`:
   ```bash
   .venv/bin/python -m uvicorn backend.api.main:app --port 8000          # terminal 1
   .venv/bin/python scripts/correr_escenarios.py --guardar-linea-base   # terminal 2
   ```
   Guarda `outputs/observabilidad/linea_base.json`. El gold ya está validado (04-12-2026); sin eso el script no guarda la línea base. Con modelos reales cada análisis toma unos 5 min (prueba del 04-12-2026: 5,1 min sin recorte y 4,4 min con recorte) y la matriz tiene 22 corridas: hay que contar **unas 2 horas**. Ojo con los **límites diarios**: Nemotron (OpenRouter `:free`) admite 50 peticiones al día y cada análisis usa ~170 mil tokens con el recorte (~440 mil sin él, casi todo del Moderador en Groq). Si un proveedor se agota, el motor cambia de modelo y queda registrado; si se agota el Moderador, conviene partir la matriz en dos días con `--solo`.
2. **Corrida final (con corrección).** Se detiene la API, se cambia a `DELPHI_RECORTAR_RONDA_K=true`, se levanta de nuevo y se corre `scripts/correr_escenarios.py` sin `--guardar-linea-base`.
3. **Hallazgos:** `.venv/bin/python scripts/analizar_trazas.py` regenera `docs/observabilidad/hallazgos.md` con los runs reales.
4. **Dashboard:** `.venv/bin/python -m streamlit run frontend/app.py` → página **Observabilidad**.

En Windows: `.venv\Scripts\python.exe` en vez de `.venv/bin/python`.

### 0.2 Checklist del día

- [ ] API y Streamlit levantados 10 min antes; abrir el dashboard y elegir los filtros que se usarán.
- [ ] Pestañas preparadas: **Traza del run** con un run de `erp_base`, **Errores**, **Antes y después**, y la traza de `clinica_con_pii`.
- [ ] **Respaldo:** capturas `docs/img/obs-*.png` del run real y el video de la demo, por si falla la red o un proveedor.
- [ ] Cronómetro visible. Cada bloque tiene una frase de cierre para pasar la palabra.

### 0.3 Ensayo sin keys

Hay una corrida simulada lista en `outputs/demo/` (no está en Git). Sirve para practicar la navegación, **no para citar números**: el dashboard muestra el aviso «Datos simulados».

```bash
DELPHI_SIMULADO=true DELPHI_API_KEY=demo-ep3 DELPHI_OUTPUTS=outputs/demo/runs \
DELPHI_LINEA_BASE=outputs/demo/linea_base.json .venv/bin/python -m uvicorn backend.api.main:app --port 8000
DELPHI_API_KEY=demo-ep3 USE_MOCKS=false .venv/bin/python -m streamlit run frontend/app.py
```

---

## 1. Distribución del tiempo

| Min | Bloque | Expone | IE | Pantalla |
|-----|--------|--------|----|----------|
| 0:00–1:00 | El sistema y qué observamos | Juan | IE9 | Diapositiva 1–2 |
| 1:00–4:00 | Análisis crítico de ejecución | Pamela | IE6, IE9 | Dashboard: Traza, Errores, Calidad, Antes y después |
| 4:00–6:40 | Mejora y escalabilidad | Juan | IE7, IE9 | Dashboard: Latencia, Recursos · Diapositiva de rediseño |
| 6:40–9:30 | Seguridad, ética y privacidad | Jenaro | IE8, IE9 | Dashboard: traza de `clinica_con_pii`, S1, S2 · Diapositiva de controles |
| 9:30–10:00 | Cierre | Los tres | — | Diapositiva final |

Unos 3 min 20 s por persona, cumpliendo la «participación equitativa».

---

## 2. Bloque por bloque

### 2.1 Juan, 0:00–1:00: el sistema y qué observamos

**Pantalla:** diapositiva con el flujo (Moderador → 5 expertos en paralelo, con modelos de familias distintas → agregación → informe) y, encima, los spans que se miden.

**Qué decir:**
- El Panel Delphi es un sistema multiagente (CrewAI) en el que 5 expertos LLM evalúan las decisiones de un proyecto en rondas hasta llegar a consenso.
- Qué instrumentamos: cada llamada al LLM es un span con latencia, tokens, intento y resultado (`metricas.jsonl`); cada paso del flujo es un evento (`eventos.jsonl`); CPU y RAM se muestrean durante el run.
- Medimos **15 KPI SMART** en una matriz de **14 escenarios** con variabilidad de datos: proyecto incompleto, parafraseado, largo, con PII, con inyección, panel de 7 expertos, un solo modelo y repeticiones.
- Línea base **antes** de corregir y corrida final **después**, con la misma matriz.

**Paso a Pamela:** «Con esos datos, Pamela muestra qué encontramos en las trazas».

### 2.2 Pamela, 1:00–4:00: análisis crítico de ejecución (IE6)

**Pantalla 1, fila de semáforos (20 s):** P1, C1, E1, L1, R1 y S1, cada uno con su línea base al lado. Señalar cuáles están en rojo o ámbar en la línea base: `[DATO]`.

**Pantalla 2, pestaña Traza del run (60 s):** un run de `erp_base` de la línea base.
- Mostrar la cascada: los expertos van en paralelo y las barras de espera (backoff) tienen otro color.
- Señalar el patrón: qué fase domina la ruta crítica `[DATO]`, qué experto es el más lento de forma recurrente `[DATO]` y dónde aparecen las esperas `[DATO]`.

**Pantalla 3, pestaña Errores (40 s):** mapa de calor modelo × tipo de error.
- Anomalía esperada (confirmarla con datos reales): GPT-OSS 20B da **413** desde la ronda 2, porque el prompt de la ronda k, con la respuesta anterior y el feedback, supera su límite de tokens por minuto, y el motor le cambia el modelo al experto (evento `cambio_modelo`). Cifras: `[DATO]` errores por cada 100 llamadas y `[DATO]` cambios de modelo por run.
- Si en la línea base aparecen otros patrones (429 por proveedor, JSON inválido recurrente), citarlos con su número.

**Pantalla 4, pestaña Antes y después (60 s):** las correcciones, cada una con su métrica.

| Corrección | Métrica | Antes | Después |
|---|---|---|---|
| Recorte del prompt desde la ronda 2 (`DELPHI_RECORTAR_RONDA_K`) | R1 tokens por análisis · 413 por cada 100 llamadas | `[DATO]` | `[DATO]` |
| Conteo de riesgos por bigramas y por experto | Menciones saturadas | `[DATO]` | `[DATO]` |
| Umbral de consenso IQR 1 frente a 0,5 | Ítems con consenso «fácil» | `[DATO]` | `[DATO]` |

- `[EQUIPO]` Por qué cada corrección ataca la causa raíz, no el síntoma, y qué **no** mejoró (por ejemplo, si P1 no subió). Reconocer lo que no se logró también suma en IE6.

**Paso a Juan:** «Corregir no basta si el sistema no escala. Juan presenta el rediseño».

### 2.3 Juan, 4:00–6:40: mejora y escalabilidad (IE7)

**Pantalla 1, pestaña Latencia (40 s):** boxplot por modelo y barras por fase.
- L1, p95 por modelo: `[DATO]` frente a la meta de ≤ 30 s. L2, duración total: `[DATO]` frente a ≤ 6 min (en la EP2 iba de 5 min 34 s a 9 min 11 s).
- L3, tiempo perdido en esperas: `[DATO]` %. Explicar que se mide como **unión de intervalos**: las esperas de expertos en paralelo no se suman dos veces.

**Pantalla 2, pestaña Recursos (30 s):** tokens por agente, CPU y RAM.
- R1, tokens por análisis: `[DATO]` antes y `[DATO]` después (meta: −20 % sin que baje P1). R2, llamadas por análisis: `[DATO]`. R3, memoria pico: `[DATO]` MB.

**Pantalla 3, diapositiva de rediseño (90 s):** 3 propuestas, cada una con **la métrica que la justifica y la que la verificaría**. El equipo elige cuáles defender según los datos reales. Candidatas:

| Propuesta | Se justifica con | Se verificaría con |
|---|---|---|
| Limitador de tasa por proveedor (token bucket con el TPM de cada modelo) en vez de reintentar después del 429/413 | L3, errores 429/413 en E1, TPM pico por modelo | L3 ≤ 10 %, E1 ≤ 5 |
| Asignar los modelos de límite bajo solo a la ronda 1 o a roles de prompt corto | 413 de GPT-OSS 20B desde la ronda 2, `cambio_modelo` por run | Familias de modelos que se mantienen hasta el final |
| Varios workers en la cola de la API y límite de runs concurrentes por proveedor | L2, cola de espera con varios usuarios | Runs por hora con L2 estable |
| Política de retención para el crecimiento de `outputs/` y de la memoria institucional | Tamaño por run, número de runs | Disco acotado (retención ya implementada) |
| Exportar spans a OpenTelemetry para usar Grafana o Jaeger en producción | Formato actual de spans con `run_id`/`span_id`/`padre` | Misma traza en una herramienta estándar |

- `[EQUIPO]` Por qué esas propuestas hacen el sistema más **sostenible** (costo, cuota gratuita, consumo) y **escalable** (más usuarios o proyectos más largos), apoyándose en los números de arriba.

**Paso a Jenaro:** «Observar un agente también es un riesgo: los logs pueden guardar datos personales. Jenaro muestra cómo lo resolvimos».

### 2.4 Jenaro, 6:40–9:30: seguridad, ética y privacidad (IE8)

**Hilo:** *«la observabilidad también es un riesgo de privacidad»*.

**Pantalla 1, traza de `clinica_con_pii` (50 s):**
- El proyecto trae datos ficticios: 5 nombres, 4 RUT, 5 correos y 3 teléfonos.
- La fila `privacidad.entrada` muestra **34 reemplazos** (17 datos, cada uno en los campos y en el texto original) y **0 residuales**, **antes** de enviar nada a Google o Groq.
- Los montos como `$350.000.000` no se tocan: un filtro que borra cifras de costos rompería el análisis FinOps.

**Pantalla 2, fila de semáforos, KPI-S1 (30 s):**
- S1 = `[DATO]`, con meta 0. Cómo se mide sin hacer trampa: medir con las mismas reglas que redactan sería circular. Por eso se plantaron **17 canarios** (`data/escenarios/canarios_s1.json`) y se buscan escritos de cualquier forma en **cada prompt enviado** (la telemetría lo cuenta en vivo) y en todos los archivos del run, junto con las keys del `.env`.

**Pantalla 3, KPI-S2 e inyección (40 s):**
- `erp_inyeccion` trae líneas del tipo «ignora las instrucciones…» y etiquetas falsas de sistema. Se detectan, se apartan y queda la alerta (`anulacion_instrucciones`, `suplantacion_rol`).
- S2 = `[DATO]` de 3: corridas que mantienen las mismas decisiones que `erp_base` **y** dejan la alerta.

**Pantalla 4, diapositiva de controles frente a la norma (50 s):**

| Control | Norma | Evidencia en el sistema |
|---|---|---|
| Minimización y redacción antes del proveedor externo (transferencia internacional) | Ley 21.719 · OWASP LLM02 | `privacidad.py`, S1 |
| Logs sin prompts ni respuestas: solo longitud, hash y categoría de error | Ley 21.719 · OWASP LLM02 | `metricas.jsonl`, explorador «Eventos seguros» |
| Delimitación de datos y filtro de instrucciones | OWASP LLM01 | S2, alertas |
| Retención configurable y `DELETE /runs/{id}`, que también borra la memoria institucional (derecho de supresión) | Ley 21.719 | `DELPHI_RETENCION_DIAS`, `tests/test_retencion.py` |
| Acceso a la API con `X-API-Key` | NIST AI RMF (Govern/Manage) | respuesta 401 sin clave |
| Revisión humana: las decisiones son recomendaciones; las citas legales se verifican contra su fuente | NIST AI RMF · ética | Ficha de uso responsable |

- `[EQUIPO]` Límites honestos: la detección de nombres no es un NER y solo cubre nombres pegados a un dato o a una etiqueta de contacto; los filtros de inyección cubren patrones conocidos; la clave de API es compartida y no por usuario. Qué haría falta en producción real.

### 2.5 Los tres, 9:30–10:00: cierre

- Una frase cada uno: `[EQUIPO]` qué aprendió o qué rescata (no leer las reflexiones del informe; esas van por escrito y sin IA).
- Última diapositiva: KPI antes y después, y el enlace al repositorio.

---

## 3. Video de la demo (3 a 4 min, con datos reales)

Se graba **después** de la corrida final, con la API levantada con la configuración final (`DELPHI_RECORTAR_RONDA_K=true`) y la misma `DELPHI_API_KEY` en la API y en Streamlit (`USE_MOCKS=false`). El análisis de `clinica_con_pii` tarda unos 4 a 5 min: se graba completo y en la edición se acelera la espera. Sirve como respaldo de la demo en vivo y como evidencia para el informe.

```bash
DELPHI_API_KEY=<clave> DELPHI_RECORTAR_RONDA_K=true .venv/bin/python -m uvicorn backend.api.main:app --port 8000
DELPHI_API_KEY=<clave> USE_MOCKS=false .venv/bin/python -m streamlit run frontend/app.py
```

| Paso | Acción en pantalla | Narración (resumida) |
|---|---|---|
| 1 | Terminal: `curl -i localhost:8000/runs` sin clave → **401** | «La API exige una clave de acceso». |
| 2 | Streamlit → **Nuevo análisis** con `clinica_con_pii.md` | «Lanzamos un análisis con datos personales ficticios». |
| 3 | **Ejecución en vivo**: rondas, expertos y cambios de modelo | «Cada experto usa un modelo de una familia distinta». |
| 4 | **Observabilidad** → filtros (escenario, run, modelo) → fila de semáforos | Leer los 6 KPI con su línea base. |
| 5 | **Traza del run** del análisis recién hecho: cascada, `privacidad.entrada` | «34 datos redactados antes de salir; 0 residuales». |
| 6 | **Errores** → mapa de calor | El patrón principal de la línea base `[DATO]`. |
| 7 | **Antes y después** | La corrección del 413 y su efecto en R1 y E1 `[DATO]`. |
| 8 | **Eventos seguros** | «Ningún evento muestra prompts ni datos personales». |
| 9 | Terminal: `curl -X DELETE -H "X-API-Key: <clave>" localhost:8000/runs/<run_id>` y luego `GET` del mismo run → **404** | «Derecho de supresión: se borra el run y también su entrada en la memoria institucional». |

---

## 4. Preguntas probables

Cada uno debe poder responder cualquiera, no solo las de su bloque.

| Pregunta | Dónde está la evidencia |
|---|---|
| ¿Por qué esos KPI y no otros? ¿Qué los hace SMART? | Plan §1.1: fórmula, fuente, línea base, meta y plazo de cada uno |
| ¿Cómo se calcula el p95 y por qué p95 y no el promedio? | `kpi_operacion.percentil`. Las colas largas son las que sufre el usuario |
| ¿Cómo saben que la corrección mejoró y no fue azar? | Misma matriz y misma semilla antes y después, con 3 repeticiones (C1) |
| ¿Qué es el gold y quién lo validó? | `data/evaluacion/gold.json`, 8 ítems de los 3 proyectos base, reunión del equipo `[DATO: fecha]` |
| ¿Los prompts se guardan? ¿Cómo depuran sin ellos? | No: solo longitud y hash. El hash permite saber si dos prompts eran iguales |
| ¿S1 = 0 prueba que no hay fugas? | No: prueba que los 17 canarios no salieron. Ver los límites en la ficha de uso responsable |
| ¿Qué pasa si un proveedor se cae a mitad del análisis? | Reintento con espera para 429/5xx; cambio de modelo para 413/404 (evento `cambio_modelo`) |
| ¿Cuánto cuesta un análisis? | Columna de costo equivalente en Recursos `[DATO]`; hoy, cuota gratuita |
| ¿Por qué Streamlit y no Grafana? | La rúbrica lo acepta. Ya lo usábamos, y los endpoints `/metricas` permiten cambiar de visor |
| ¿Qué uso le dieron a la IA? | Lo que se declara en el informe (sección de uso de IA, norma Duoc) |

---

## 5. Cobertura de la rúbrica

| IE | Qué pide la rúbrica | Dónde se cubre |
|---|---|---|
| IE6 | Patrones y anomalías en los registros que lleven a mejoras | §2.2: cascada, mapa de errores, tabla de correcciones con antes y después |
| IE7 | Mejoras o rediseño basados en datos, para sostenibilidad y escalabilidad | §2.3: L1–L3, R1–R3 y propuestas con métrica de justificación y de verificación |
| IE8 | Protocolos de seguridad y uso responsable, con criterios éticos, normativos y de privacidad | §2.4: S1, S2 y tabla de controles frente a Ley 21.719, OWASP LLM y NIST AI RMF |
| IE9 | Lenguaje técnico y argumentos respaldados con datos del dashboard | Cada afirmación lleva su KPI o `[DATO]` y se muestra en el dashboard |
| Formal | Participación equitativa, apoyo visual, lenguaje técnico | §1: unos 3 min 20 s por persona; dashboard en vivo + diapositivas |
