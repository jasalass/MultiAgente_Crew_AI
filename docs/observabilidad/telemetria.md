# Telemetría del Panel Delphi (EP3, parte de Juan)

Cómo se mide cada análisis, dónde quedan los datos y cómo leerlos. Sirve a Jenaro para el dashboard y a Pamela para los KPI de calidad.

## Qué se registra

Cada run escribe `outputs/runs/<run_id>/metricas.jsonl`: una línea JSON por registro. Lo escribe [`backend/delphi/observabilidad.py`](../../backend/delphi/observabilidad.py).

| `tipo` | Qué es | Campos clave |
|--------|--------|--------------|
| `meta` | Configuración del run (la primera línea) | `meta`: `simulado`, `paralelo`, `pausa_s`, `expertos`, `asignacion`, `max_rondas`, `umbral_iqr`, `modelos` |
| `fase` | Una etapa del motor | `nombre`: `run`, `asesor`, `cuestionario`, `ronda_<k>`, `delegacion.<experto>`, `agregacion`, `decision_moderador`, `informe`, `riesgos`; `latencia_ms`, `resultado` |
| `llm` | Una llamada a un LLM | `nombre` (quién llama, ver abajo), `modelo`, `proveedor`, `latencia_ms`, `tokens_entrada`, `tokens_salida`, `tokens_estimados`, `intento`, `resultado` |
| `herramienta` | Una herramienta de CrewAI (consultas del Asesor) | `nombre` (la herramienta), `latencia_ms`, `resultado` |
| `validacion` | Si la salida de un LLM pasó la validación del JSON | `nombre`, `intento`, `resultado` (`ok` o `json_invalido`), `motivo` |
| `espera` | Backoff ante un 429 o un error pasajero | `espera_backoff_ms`, `resultado` (la causa: `http_429`, `http_5xx`) |
| `cambio_modelo` | Un experto que pasa a otro modelo | `cambio_modelo`: `{"de", "a", "motivo"}` |
| `recurso` | Muestra periódica del proceso | `cpu_pct`, `rss_mb` |

**Campos comunes:** `run_id`, `span_id`, `padre`, `ronda`, `escenario`, `inicio` (UTC), `cpu_pct` y `rss_mb` al escribir.

**Árbol de la traza:** `padre` apunta al `span_id` de la fase que contiene el registro. Con eso se arma la vista en cascada: `run` → `ronda_2` → `delegacion.seguridad` → las llamadas `llm` del Moderador y del experto.

**Nombres de las llamadas `llm`:**

- `experto.<id>`: el experto respondiendo (o reintentando).
- `moderador.delegar`: el Moderador dentro del Crew de un experto.
- `moderador.cuestionario`, `moderador.continuar` y `moderador.riesgos`: las llamadas directas del Moderador o del modelo puntual.
- `asesor.investigador` y `asesor.redactor`: los agentes del Asesor normativo.

**`resultado`:** `ok`, `http_429`, `http_413`, `http_404`, `http_5xx`, `timeout`, `json_invalido`, `error`, `cancelado` o `incompleto` (la llamada empezó y no terminó).

**Privacidad:** nunca se guarda un prompt ni una respuesta. Solo `chars_entrada`, `chars_salida` y `sha256_entrada` (los primeros 16 caracteres del hash). Hay un test que lo verifica. En el escenario `clinica_con_pii`, cada span `llm` trae además `pii_en_prompt`: cuántos de los valores ficticios plantados (canarios) iban en el prompt enviado. Es la entrada de KPI-S1; en los demás escenarios queda en `null`.

**Modelo:** se registra con el mismo nombre que tiene en el `.env` (por ejemplo `openai/gpt-oss-20b`), así coincide con el proveedor y con el modelo del informe.

**Tokens:** salen del `usage` que informa el proveedor. Si no lo informa, se estiman con 4 caracteres por token y `tokens_estimados` queda en `true`. En modo simulado siempre son estimados.

### Cómo se capturan

- **Llamadas reales:** con el bus de eventos de CrewAI (`LLMCallStartedEvent`, `LLMCallCompletedEvent`, `LLMCallFailedEvent`). Eso incluye a los expertos, al Moderador dentro de cada Crew, al Asesor y las llamadas directas `llm.call`. CrewAI corre los handlers en otro hilo, pero les copia el contexto, así que saben a qué run, ronda y fase pertenece cada llamada.
- **Expertos en paralelo:** cada hilo arranca con `contextvars.copy_context()`, así hereda el run y la ronda.
- **Modo simulado:** `simulado.py` registra llamadas con `proveedor: "simulado"`. Con `DELPHI_SIMULADO_ERRORES=0.2`, el 20 % de los expertos choca primero con un 429 simulado, con su espera y su reintento (útil para probar el dashboard).

## Endpoints

| Método y ruta | Devuelve |
|---------------|----------|
| `POST /runs?escenario=clinica_base` | Igual que antes; la etiqueta opcional queda en `etiquetas.json` y en cada registro |
| `GET /runs/{id}/metricas` | Todos los registros del run; `?tipo=llm` filtra por tipo |
| `GET /metricas/resumen` | KPI de operación con semáforo, por modelo, por escenario y por run. Filtros: `?escenario=a,b` y `?runs=id1,id2` |

Los runs anteriores a la telemetría no tienen `metricas.jsonl` y no aparecen en el resumen.

## Abrir el dashboard de observabilidad

Inicia FastAPI y luego Streamlit con `USE_MOCKS=false` y `API_BASE_URL` apuntando a la API. Abre **Observabilidad** en el menú lateral. Para poblar la pantalla durante el desarrollo, inicia la API con `DELPHI_SIMULADO=true` y ejecuta la matriz de escenarios. `DELPHI_SIMULADO_ERRORES=0.2` agrega errores y reintentos a la muestra. La pantalla separa estas corridas de las mediciones con proveedores reales.

Con acceso protegido, configura `DELPHI_API_KEY` también en Streamlit y en el entorno de la terminal que ejecuta la matriz. El resumen de métricas incluye los KPI S1 y S2 en la sección `seguridad`. Revisa cómo se cargan las auditorías de S1 y cuándo se puede calcular S2 en la [ficha de uso responsable](uso_responsable.md).

El resumen de operación y el de calidad se consultan con las ejecuciones seleccionadas. Los filtros de modelo y proveedor permiten explorar las llamadas dentro de ese conjunto. La traza usa la hora de inicio y duración de cada span para mostrar fases, expertos y esperas. El explorador muestra metadatos de eventos mediante una lista de campos permitidos.

Los KPI comparan contra el `resumen.json` configurado como línea base. Los valores faltantes se muestran como **Sin medición**. Conserva las configuraciones de la matriz y la procedencia de la línea base al comparar corridas. Las métricas de calidad de una corrida simulada sirven para comprobar la pantalla y los cálculos.

Capturas de la prueba con FastAPI y modelos simulados: [filtros del dashboard](../img/obs-dashboard.jpg), [traza con llamadas y esperas](../img/obs-traza.jpg) y [conteos de redacción del caso clínica](../img/obs-privacidad.jpg).

## KPI de operación (plan §1.1)

Los calcula [`backend/delphi/kpi_operacion.py`](../../backend/delphi/kpi_operacion.py), con funciones puras.

| KPI | Cálculo | Meta | 🟢 / 🟡 / 🔴 |
|-----|---------|------|--------------|
| E1 | llamadas `llm` con `resultado ≠ ok` / llamadas × 100 | ≤ 5 | ≤ 5 / ≤ 15 / > 15 |
| E2 | runs `finalizado` / runs lanzados (sin los cancelados) × 100 | ≥ 95 % | ≥ 95 / ≥ 80 / < 80 |
| L1 | p95 de `latencia_ms` de las llamadas `experto.*` exitosas, **por modelo**; el semáforo usa el peor modelo | ≤ 30 s | ≤ 30 / ≤ 60 / > 60 |
| L2 | media de `run_finalizado − run_iniciado` (de `eventos.jsonl`), en minutos | ≤ 6 min | ≤ 6 / ≤ 10 / > 10 |
| L3 | tiempo de reloj con al menos una espera en curso (unión de los intervalos de espera, porque los expertos esperan en paralelo) / Σ duración de los runs × 100. La suma simple va en `espera_acumulada_s` | ≤ 10 % | ≤ 10 / ≤ 25 / > 25 |
| R1 | media de tokens (entrada + salida) por run terminado; el semáforo compara con la línea base | −20 % | ≤ −20 % / < 0 % / ≥ 0 % |
| R2 | media de llamadas `llm` por run terminado | ≤ 50 | ≤ 50 / ≤ 65 / > 65 |
| R3 | máximo de `rss_mb` | ≤ 1024 MB | ≤ 1024 / ≤ 2048 / > 2048 |

Cada KPI trae `valor`, `semaforo`, `linea_base` y extras: `L1.por_modelo`, `L2.maximo`, `R1.cambio_pct`.

**Datos extra por run** (`runs[]`, sin semáforo):

- `fases_s`: duración de cada fase.
- `experto_mas_lento` por ronda: es el que fija la duración de la ronda cuando los expertos van en paralelo.
- `errores_por_tipo` y `cambios_modelo`.
- `meta.recortar_ronda_k`: si el run usó el recorte de la ronda k (la línea base se mide sin él).
- `json_valido_primer_intento_pct`: el insumo de KPI-P2 de Pamela.
- `tpm_pico`: pico de tokens por minuto por modelo (R4).
- `costo_usd`: costo equivalente.

**Datos opcionales:**

- `data/escenarios/modelos.json` (o `DELPHI_MODELOS_INFO`) da los límites y precios por modelo. Sin ese archivo, `tpm_pct_limite` y `costo_usd` quedan en `null`. No se inventan valores: hay que copiarlos de la documentación de cada proveedor.

  ```json
  {"openai/gpt-oss-20b": {"tpm": 8000, "usd_millon_entrada": 0.0, "usd_millon_salida": 0.0}}
  ```

- `outputs/observabilidad/linea_base.json` (o `DELPHI_LINEA_BASE`): un `resumen.json` de la corrida de S14, con los KPI de operación y, en la clave `calidad`, los de calidad. Con él, cada KPI muestra su línea base y R1 calcula su cambio.

## Correr los escenarios

La matriz está en [`data/escenarios/matriz.json`](../../data/escenarios/matriz.json): los 3 proyectos base, repeticiones, variantes, panel de 7 y mono contra auto. Las variantes de `data/proyectos/variantes/` las crea Pamela; mientras no existan, el script las omite y lo avisa.

```powershell
# Terminal 1: la API (DELPHI_SIMULADO=true para probar sin gastar cuota)
.venv\Scripts\python.exe -m uvicorn backend.api.main:app
# Terminal 2
.venv\Scripts\python.exe -m scripts.correr_escenarios --solo clinica_base erp_base marketplace_base
.venv\Scripts\python.exe -m scripts.correr_escenarios --salida outputs/observabilidad/s14 --guardar-linea-base
```

El script escribe en `--salida` los archivos `resumen.json` (operación y calidad), `resumen.md` (las tablas para el informe), `kpi.csv`, `modelos.csv`, `escenarios.csv`, `runs.csv` y `ejecuciones.json`. Si hay runs simulados, lo advierte en la consola y en `resumen.md`.

**Paralelismo (escenario `paralelo_1`):** `DELPHI_PARALELO` es del servidor. Para compararlo, reiniciar la API con `DELPHI_PARALELO=1`, correr el script con otra `--salida` y comparar ambos `resumen.json`.

## Variables de entorno

| Variable | Por defecto | Para qué |
|----------|-------------|----------|
| `DELPHI_LOG_FORMATO` | `json` en la API, `texto` en la CLI | Logs como una línea JSON con `run_id`, `span_id` y `agente` |
| `DELPHI_MUESTREO` | `2` | Segundos entre muestras de CPU y RAM |
| `DELPHI_SIMULADO_ERRORES` | `0` | Probabilidad de un 429 simulado por experto |
| `DELPHI_LINEA_BASE` | `outputs/observabilidad/linea_base.json` | Resumen de la corrida de referencia |
| `DELPHI_MODELOS_INFO` | `data/escenarios/modelos.json` | Límites de tokens por minuto y precios por modelo |

La CLI también deja `metricas.jsonl`, y con `--escenario` se puede etiquetar el run.
