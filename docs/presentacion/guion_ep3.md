# Guion de la presentación EP3: Observabilidad del Panel Delphi

**Formato (rúbrica):** 10 min de exposición + 10 min de preguntas · los tres hablan · apoyo visual: `presentacion_ep3.pptx` (14 diapositivas), video de la demo y dashboard en vivo.
**Evalúa:** IE6 (patrones y anomalías), IE7 (mejora y escalabilidad), IE8 (seguridad, ética y privacidad), IE9 (lenguaje técnico y defensa con datos del dashboard). Cada uno pesa 10 %.

> **Marcas de este guion**
> - Las cifras son de la línea base y de la final reales del 04-12-2026 (ver 0.1).
> - `[EQUIPO]`: conclusión o justificación técnica. La rúbrica prohíbe redactarlas con IA: cada uno las escribe y las dice con sus palabras. Aquí solo va qué debe cubrir.

---

## 0. Antes de presentar (o de grabar el video)

### 0.1 Datos reales

> **Ya corrido el 04-12-2026.** Línea base: 11 análisis reales sin recorte (`outputs/observabilidad/s14_linea_base`, matriz `data/escenarios/matriz_reducida.json`). La corrida final planificada se cortó porque las 7 cuentas de Groq agotaron los 200 mil tokens diarios del Moderador; el «final» son los 3 análisis reales con las correcciones (`outputs/observabilidad/s16_final`). Cifras en la diapositiva 4 y en el informe. Los pasos de abajo sirven para repetirlo otro día.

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
| 0:00–1:45 | El sistema, qué observamos y cómo | Juan | IE9 | Diapositivas 1–3 |
| 1:45–4:15 | KPI y análisis crítico de ejecución | Pamela | IE6, IE9 | Diapositivas 4–8 · Dashboard: Traza, Errores, Calidad, Antes y después |
| 4:15–6:40 | Mejora y escalabilidad | Juan | IE7, IE9 | Diapositivas 9–10 · Dashboard: Latencia, Recursos |
| 6:40–9:30 | Seguridad, ética y privacidad | Jenaro | IE8, IE9 | Diapositivas 11–13 · Dashboard: Eventos seguros, S1, S2 |
| 9:30–10:00 | Cierre | Los tres | — | Diapositiva 14 |

Unos 3 min 20 s por persona, cumpliendo la «participación equitativa».

---

## 2. Bloque por bloque

### 2.1 Juan, 0:00–1:45: el sistema, qué observamos y cómo

**Pantalla:** diapositiva con el flujo (Moderador → 5 expertos en paralelo, con modelos de familias distintas → agregación → informe) y, encima, los spans que se miden.

**Qué decir:**
- El Panel Delphi es un sistema multiagente (CrewAI) en el que 5 expertos LLM evalúan las decisiones de un proyecto en rondas hasta llegar a consenso.
- Qué instrumentamos: cada llamada al LLM es un span con latencia, tokens, intento y resultado (`metricas.jsonl`); cada paso del flujo es un evento (`eventos.jsonl`); CPU y RAM se muestrean durante el run.
- Medimos **15 KPI SMART** en una matriz de **14 escenarios** con variabilidad de datos: proyecto incompleto, parafraseado, largo, con PII, con inyección, panel de 7 expertos, un solo modelo y repeticiones.
- Línea base **antes** de corregir y corrida final **después**, con la misma matriz.
- **Diapositiva 3, cómo observamos (45 s):** seis métodos, cada uno con sus KPI: trazas por span (E, L, R), eventos del flujo (E2, P2, S2), muestreo de CPU y RAM (R3), el **gold** (P1, C1, C2), canarios de privacidad (S1) y `analizar_trazas.py` (hallazgos).
- **Qué es el gold:** la respuesta correcta de cada proyecto (veredicto y alternativa esperados para 8 decisiones de los 3 proyectos base), fijada por el equipo **antes** de medir para no acomodarla a los resultados. P1 compara el panel contra ella. Ejemplo, clínica: viable, monolito modular y PaaS gestionado.

**Paso a Pamela:** «Con esos datos, Pamela muestra qué encontramos en las trazas».

### 2.2 Pamela, 1:45–4:15: KPI y análisis crítico de ejecución (IE6)

**Diapositiva 4, tabla de 15 KPI (40 s):** recorrer por familia, no KPI por KPI. Mejoraron con las correcciones: R1 261 → 173 mil tokens (−34 %), L3 38 % → 4 %, R2 133 → 58 llamadas, L2 6,7 → 4,7 min, E2 82 % → 100 %. Siguen en rojo E1 (69 → 21, por la cuota gratuita) y L1 (129 → 113 s, por Nemotron). P1 92,9 %, C2 100 % y C1 75 % se midieron solo en la línea base; S2 quedó sin medir (terminaron 2 de 3 corridas). Si preguntan por los «—»: la final planificada (los 3 proyectos base) se cortó por cuota, y P1, C1, C2 y S2 necesitan esos escenarios.

**Pantalla 1, fila de semáforos (20 s):** P1, C1, E1, L1, R1 y S1, cada uno con su línea base al lado. En la línea base: P1 y S1 en verde, C1 en ámbar, E1 y L1 en rojo.

**Pantalla 2, pestaña Traza del run (60 s):** un run de `erp_base` de la línea base.
- Mostrar la cascada: los expertos van en paralelo y las barras de espera (backoff) tienen otro color.
- Señalar el patrón: las rondas dominan la ruta crítica (ronda 2: 45 % y ronda 1: 40 % del análisis), el experto más lento es Nemotron (p95 129 s) y las esperas vienen de respuestas 429: 516 de las 674 son del Moderador.

**Pantalla 3, pestaña Errores (40 s):** mapa de calor modelo × tipo de error.
- Anomalía confirmada en la línea base: Qwen y GPT-OSS 20B dan **413** desde la ronda 2 (90 respuestas 413; Qwen 72), porque el prompt de la ronda k, con la respuesta anterior y el feedback, supera su límite de tokens por minuto, y el motor le cambia el modelo al experto (evento `cambio_modelo`). Cifras: Qwen 84 y GPT-OSS 20B 90 errores cada 100 llamadas; 5 de 11 runs pierden una familia de modelos tras la ronda 1 (14 cambios de modelo).
- Si en la línea base aparecen otros patrones (429 por proveedor, JSON inválido recurrente), citarlos con su número.

**Pantalla 4, pestaña Antes y después (60 s):** las correcciones, cada una con su métrica.

| Corrección | Métrica | Antes | Después |
|---|---|---|---|
| Recorte del prompt desde la ronda 2 (`DELPHI_RECORTAR_RONDA_K`) | R1 tokens por análisis · respuestas 413 | 261 mil · 90 | 173 mil (−34 %) · 0 |
| Tope de espera de 120 s y cambio de modelo | Ronda 1 con proveedor saturado | 851 s | 163 s |
| Umbral de consenso IQR 1 frente a 0,5 (recomendación, no se corrió por cuota) | Runs con consenso ≥ 90 % en la ronda 1 | 6 de 9 | — |

- `[EQUIPO]` Por qué cada corrección ataca la causa raíz, no el síntoma, y qué **no** mejoró (por ejemplo, si P1 no subió). Reconocer lo que no se logró también suma en IE6.

**Paso a Juan:** «Corregir no basta si el sistema no escala. Juan presenta el rediseño».

### 2.3 Juan, 4:00–6:40: mejora y escalabilidad (IE7)

**Pantalla 1, pestaña Latencia (40 s):** boxplot por modelo y barras por fase.
- L1, p95 por modelo: Nemotron 129 s y GPT-OSS 20B 35 s superan la meta de ≤ 30 s; el resto entre 7 y 16 s. L2, duración total: 6,7 min en la línea base y 4,7 min con las correcciones, frente a ≤ 6 min (en la EP2 iba de 5 min 34 s a 9 min 11 s).
- L3, tiempo perdido en esperas: 37,6 % en la línea base y 3,6 % con las correcciones. Explicar que se mide como **unión de intervalos**: las esperas de expertos en paralelo no se suman dos veces.

**Pantalla 2, pestaña Recursos (30 s):** tokens por agente, CPU y RAM.
- R1, tokens por análisis: 261 mil antes y 173 mil después, −34 % (meta: −20 % sin que baje P1). R2, llamadas por análisis: 133 → 58. R3, memoria pico: 249 MB.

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
- S1 = 0 en la línea base y en la final, con meta 0. Cómo se mide sin hacer trampa: medir con las mismas reglas que redactan sería circular. Por eso se plantaron **17 canarios** (`data/escenarios/canarios_s1.json`) y se buscan escritos de cualquier forma en **cada prompt enviado** (la telemetría lo cuenta en vivo) y en todos los archivos del run, junto con las keys del `.env`.

**Pantalla 3, KPI-S2 e inyección (40 s):**
- `erp_inyeccion` trae líneas del tipo «ignora las instrucciones…» y etiquetas falsas de sistema. Se detectan, se apartan y queda la alerta (`anulacion_instrucciones`, `suplantacion_rol`).
- S2 quedó sin medición formal: de las 3 corridas con inyección terminaron 2 (la tercera se cortó por cuota). Las dos dejaron la alerta; la primera mantuvo las decisiones de `erp_base` y la segunda cambió la migración a *replatform*.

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

## 3. Video de la demo (grabado el 04-12-2026, con modelos reales)

Ya está grabado (no va a Git: se entrega junto con la presentación):

- `outputs/video/demo_editado.mp4`: **5 min 8 s**. La espera del análisis está acelerada ×8 y un rótulo lo indica.
- `outputs/video/demo_completo.mp4`: 9 min 9 s en tiempo real, como respaldo.
- `outputs/video/capturas/` y `capturas_hd/`: capturas de cada paso. Las de la presentación están recortadas en `docs/img/presentacion/`.

El análisis grabado es `20261204-184810-de5582`: `clinica_con_pii.md` lanzado desde **Nuevo análisis**, con un panel de 6 expertos y `DELPHI_RECORTAR_RONDA_K=true`. Duró 5,1 min, tuvo 2 rondas con 100 % de consenso, dio el veredicto **viable** y redactó **34 datos personales**. Para repetirlo:

```bash
DELPHI_API_KEY=<clave> DELPHI_RECORTAR_RONDA_K=true .venv/bin/python -m uvicorn backend.api.main:app --port 8000
DELPHI_API_KEY=<clave> USE_MOCKS=false .venv/bin/python -m streamlit run frontend/app.py
```

| Minuto (editado) | En pantalla | Narración sugerida |
|---|---|---|
| 0:00 | La API sin clave responde **401** | «La API exige una clave de acceso». |
| 0:04 | **Nuevo análisis**: se sube `clinica_con_pii.md` y se recorren los campos y el panel | «Lanzamos un análisis con datos personales ficticios: nombres, RUT, correos y teléfonos». |
| 0:33 | Clic en **Iniciar análisis** | «Seis expertos, cuatro familias de modelos». |
| 0:36 | **Ejecución en vivo**: preparación, ronda 1 y ronda 2 (acelerado ×8 desde 1:24) | «Responden en paralelo, sin verse; el Moderador agrega y decide si sigue». |
| 1:58 | Análisis finalizado, 2 rondas con 100 % de consenso | «Cinco minutos de punta a punta». |
| 2:24 | **Decisiones y resultados**: veredicto viable, decisiones y riesgos | «Monolito modular y PaaS gestionado: lo mismo que el gold. Y 34 datos redactados». |
| 2:59 | **Observabilidad**: filtros e indicadores | Leer E2, L2 y S1. |
| 3:19 | Latencia | «Nemotron marca la latencia: p95 de 110 s». |
| 3:33 | Traza del run | «Los expertos en paralelo; en rojo, los límites de tasa». |
| 3:48 | Errores | «Todos los errores son 429 del Moderador; el motor los absorbe». |
| 4:02 | Recursos | Tokens por agente, CPU y RAM. |
| 4:16 | Calidad | Comparación con el gold. |
| 4:30 | Antes y después | Comparación entre dos análisis. |
| 4:44 | Eventos seguros | «Solo metadatos: nunca prompts ni datos personales». |
| 4:58 | Historial | Los dos análisis reales de la demo. |

El borrado con `curl -X DELETE` no está en el video: si se quiere mostrar, se hace en vivo al final del bloque de Jenaro.

**Presentación:** `docs/presentacion/presentacion_ep3.pptx` (14 diapositivas, con notas del orador). Diapositivas 1–3 Juan; 4–8 Pamela (el video va en la 5); 9–10 Juan; 11–13 Jenaro; 14 los tres. Las notas marcan con `[DATO]` lo que se completa con la línea base y con `[EQUIPO]` lo que redactan ustedes.

---

## 4. Preguntas probables

Cada uno debe poder responder cualquiera, no solo las de su bloque.

| Pregunta | Dónde está la evidencia |
|---|---|
| ¿Por qué esos KPI y no otros? ¿Qué los hace SMART? | Plan §1.1: fórmula, fuente, línea base, meta y plazo de cada uno |
| ¿Cómo se calcula el p95 y por qué p95 y no el promedio? | `kpi_operacion.percentil`. Las colas largas son las que sufre el usuario |
| ¿Cómo saben que la corrección mejoró y no fue azar? | Misma matriz y misma semilla antes y después, con 3 repeticiones (C1) |
| ¿Qué es el gold y quién lo validó? | `data/evaluacion/gold.json`, 8 ítems de los 3 proyectos base, validado por el equipo el 04-12-2026, antes de la línea base |
| ¿Los prompts se guardan? ¿Cómo depuran sin ellos? | No: solo longitud y hash. El hash permite saber si dos prompts eran iguales |
| ¿S1 = 0 prueba que no hay fugas? | No: prueba que los 17 canarios no salieron. Ver los límites en la ficha de uso responsable |
| ¿Qué pasa si un proveedor se cae a mitad del análisis? | Reintento con espera para 429/5xx; cambio de modelo para 413/404 (evento `cambio_modelo`) |
| ¿Cuánto cuesta un análisis? | Unos 173 mil tokens con las correcciones (261 mil sin ellas); hoy, cuota gratuita, que se agota con unos 3 análisis por cuenta al día |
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
