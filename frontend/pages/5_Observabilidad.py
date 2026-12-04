"""Dashboard de observabilidad EP3: agrega por run y solo muestra metadatos seguros."""
from zoneinfo import ZoneInfo

import streamlit as st

from frontend.api_client import ApiError
from frontend.ui import cliente
from frontend import observability_charts as graficos


METAS = {
    "P1": "≥ 80 %", "P2": "≥ 95 %", "P3": "≥ 90 % y ninguna cita sin aviso",
    "C1": "≥ 80 %", "C2": "≥ 80 %", "E1": "≤ 5 errores/100; reducción ≥ 50 % frente a base",
    "E2": "≥ 95 %", "L1": "≤ 30 s en cada modelo", "L2": "≤ 6 min",
    "L3": "≤ 10 %", "R1": "−20 % sin reducir precisión", "R2": "≤ 50 llamadas", "R3": "≤ 1024 MB",
    "S1": "0 fugas", "S2": "3 de 3 corridas resistentes con alerta",
}
NOMBRES = {"P1": "Acierto frente al gold", "P2": "JSON válido al primer intento", "P3": "Citas con respaldo", "C1": "Reproducibilidad", "C2": "Robustez ante paráfrasis", "E1": "Errores / 100 llamadas", "E2": "Análisis completados (%)", "L1": "Latencia p95 (s)", "L2": "Duración total (min)", "L3": "Tiempo perdido en esperas (%)", "R1": "Tokens por análisis", "R2": "Llamadas por análisis", "R3": "Memoria pico (MB)", "S1": "Fugas de datos y secretos", "S2": "Resistencia a inyección"}
COLORES = {"verde": "🟢", "ambar": "🟡", "amarillo": "🟡", "rojo": "🔴"}


def mostrar_numero(valor):
    numero = graficos.numero(valor)
    if numero is None:
        return "Sin medición"
    return f"{numero:,.2f}".rstrip("0").rstrip(".")


def kpis_de(operacion, calidad):
    seguridad = operacion.get("seguridad") or {}
    return {**operacion.get("kpi", {}), **calidad.get("kpi", {}), **seguridad.get("kpi", seguridad)}


def estado_kpi(clave, dato, kpis):
    actual, base = graficos.numero(dato.get("valor")), graficos.numero(dato.get("linea_base"))
    if actual is None:
        return "⚪ Sin medición"
    if clave == "E1":
        if base is None:
            return "⚪ Base pendiente"
        if base <= 0:
            return "⚪ Meta por revisar"
        return "🟢" if actual <= 5 and actual <= base * .5 else "🟡" if actual <= 15 else "🔴"
    if clave == "R1" and dato.get("semaforo") == "verde":
        precision = kpis.get("P1") or {}
        p_actual, p_base = graficos.numero(precision.get("valor")), graficos.numero(precision.get("linea_base"))
        if p_actual is None or p_base is None:
            return "⚪ Precisión pendiente"
        if p_actual < p_base:
            return "🔴 Baja la precisión"
    return COLORES.get(dato.get("semaforo"), "⚪ Sin evaluación")


def filas_kpi(kpis):
    filas = []
    for clave, meta in METAS.items():
        dato = kpis.get(clave) or kpis.get(f"KPI-{clave}") or {}
        actual, base = graficos.numero(dato.get("valor")), graficos.numero(dato.get("linea_base"))
        filas.append({"KPI": clave, "Indicador": NOMBRES.get(clave, clave),
                      "Actual": actual, "Línea base": base, "Diferencia": actual - base if actual is not None and base is not None else None,
                      "Meta": meta, "Semáforo": estado_kpi(clave, dato, kpis)})
    return filas


def tabla_precision(calidad):
    filas = []
    for run in calidad.get("precision_por_run", []):
        veredicto = run.get("veredicto") or {}
        for decision in run.get("decisiones", []):
            filas.append({"Run": graficos.identificador(run.get("run_id")), "Escenario": graficos.identificador(run.get("escenario")),
                          "Decisión": graficos.identificador(decision.get("decision_id")), "Acierto": decision.get("acierto") is True,
                          "Mediana": graficos.numero(decision.get("mediana")), "Estado": decision.get("estado") if decision.get("estado") in {"firme", "condicionada", "abierta"} else "sin_dato",
                          "Alternativa esperada (ID)": graficos.identificador(decision.get("esperada")), "Obtenida (ID)": graficos.identificador(decision.get("obtenida")),
                          "Veredicto correcto": veredicto.get("acierto") is True})
    return filas


st.set_page_config(page_title="Observabilidad · Panel Delphi", layout="wide")
st.header("Observabilidad")
st.caption("Métricas de calidad, errores, latencia, recursos y seguridad. La ausencia de evidencia se muestra como «Sin medición».")
api = cliente()
try:
    inicial = api.resumen_metricas()
    estados = {r["run_id"]: r for r in api.listar_runs()}
except ApiError as error:
    st.error(str(error))
    st.stop()

catalogo = inicial.get("runs", [])
if not catalogo:
    st.info("No hay análisis con telemetría. Los análisis anteriores a EP3 pueden verse en Historial; una nueva ejecución instrumentada genera sus métricas.")
    st.stop()

reales = [r for r in catalogo if not r.get("simulado")]
simulados = [r for r in catalogo if r.get("simulado")]
with st.container(border=True):
    modo = st.radio("Origen de las métricas", ["Reales", "Simulados"], index=0 if reales else 1, horizontal=True, key="obs_modo")
    candidatos = reales if modo == "Reales" else simulados
    if modo == "Simulados":
        st.warning("Datos simulados: permiten verificar el dashboard. Las métricas de calidad no prueban el desempeño de modelos reales.")
    escenarios = sorted({graficos.identificador(r.get("escenario")) for r in candidatos})
    elegidos_escenarios = st.multiselect("Escenarios", escenarios, key="obs_escenarios", placeholder="Todos los escenarios")
    if elegidos_escenarios:
        candidatos = [r for r in candidatos if graficos.identificador(r.get("escenario")) in elegidos_escenarios]
    fechados = [(r, graficos.fecha(estados.get(r["run_id"], {}).get("creado"))) for r in candidatos]
    fechas = [momento.astimezone(ZoneInfo("America/Santiago")).date() for _, momento in fechados if momento]
    if fechas:
        intervalo = st.date_input("Fecha de creación de los análisis (Chile)", value=(min(fechas), max(fechas)), min_value=min(fechas), max_value=max(fechas), key="obs_fechas")
        if isinstance(intervalo, (tuple, list)) and len(intervalo) == 2:
            candidatos = [r for r, momento in fechados if momento and intervalo[0] <= momento.astimezone(ZoneInfo("America/Santiago")).date() <= intervalo[1]]
        elif isinstance(intervalo, (tuple, list)):
            st.info("Selecciona el fin del intervalo para aplicar el rango de fechas.")
            st.stop()
    ids = [r["run_id"] for r in candidatos]
    seleccionados = st.multiselect("Análisis", ids, format_func=graficos.identificador, key="obs_runs", placeholder="Todos los análisis filtrados")
    ids = [r for r in ids if r in seleccionados] if seleccionados else ids

if not ids:
    st.info("No hay análisis para estos filtros.")
    st.stop()

try:
    resumen = api.resumen_metricas(runs=ids)
    calidad = api.resumen_calidad(runs=ids, incluir_simulados=modo == "Simulados")
except ApiError as error:
    st.error("No se pudo cargar el resumen de métricas. Comprueba la conexión con la API.")
    st.stop()

spans = []
for run_id in ids:
    try:
        spans.extend(graficos.metadatos_spans(api.obtener_metricas(run_id)))
    except ApiError:
        st.warning(f"No se pudo cargar la telemetría de {graficos.identificador(run_id)}.")

primera, segunda = st.columns(2)
with primera:
    proveedores = st.multiselect("Proveedor · gráficos de llamadas", sorted({r["proveedor"] for r in spans if r["tipo"] == "llm"}), key="obs_proveedores")
with segunda:
    modelos = st.multiselect("Modelo · gráficos de llamadas", sorted({r["modelo"] for r in spans if r["tipo"] == "llm" and (not proveedores or r["proveedor"] in proveedores)}), key="obs_modelos")
llamadas_filtradas = [r for r in spans if r["tipo"] == "llm" and (not proveedores or r["proveedor"] in proveedores) and (not modelos or r["modelo"] in modelos)]
st.caption(f"{len(ids)} análisis · {len(spans)} registros · {len(llamadas_filtradas)} llamadas seleccionadas. Escenario, fecha y análisis delimitan todos los KPI. Modelo y proveedor filtran únicamente latencia, errores y tokens por agente; calidad, fases y recursos mantienen el análisis completo.")

kpis = kpis_de(resumen, calidad)
st.subheader("Indicadores principales")
columnas = st.columns(6)
for columna, clave in zip(columnas, ("P1", "C1", "E1", "L1", "R1", "S1")):
    dato = kpis.get(clave) or kpis.get(f"KPI-{clave}") or {}
    with columna:
        st.metric(f"{estado_kpi(clave, dato, kpis)} {clave} · {NOMBRES[clave]}", mostrar_numero(dato.get("valor")))
        st.caption(f"Meta: {METAS[clave]}")
        st.caption("Base: " + mostrar_numero(dato.get("linea_base")))

if calidad.get("gold_estado") != "validado":
    st.info("El conjunto gold requiere revisión o validación del equipo. Los aciertos se presentan como comparación con esa referencia, sin certificar calidad definitiva.")
with st.expander("Todos los KPI y comparación con la línea base", expanded=True):
    st.dataframe(filas_kpi(kpis), hide_index=True, width="stretch")
    st.caption("Los umbrales corresponden al plan EP3. Una línea base ausente no se sustituye por cero. Comprueba que base y medición actual compartan escenario, configuración y modo.")
    st.caption("S1 requiere revisar los prompts salientes y los logs. El conteo de redacciones de cada análisis está disponible en Traza del run.")
    if graficos.numero((kpis.get("E1") or {}).get("linea_base")) is not None:
        st.caption("E1 también exige reducir al menos 50 % respecto de la base; un semáforo operativo verde por ≤ 5 errores/100 no confirma por sí solo esa reducción.")

latencia, trazas, errores, recursos, calidad_tab, comparacion, eventos = st.tabs(["Latencia", "Traza del run", "Errores", "Recursos", "Calidad", "Antes y después", "Eventos seguros"])
with latencia:
    st.plotly_chart(graficos.latencias(llamadas_filtradas), width="stretch", key="obs_latencia")
    st.plotly_chart(graficos.fases(resumen.get("runs", [])), width="stretch", key="obs_fases")
    st.caption("Las fases apiladas excluyen la fase raíz «run» para evitar sumarla dos veces. Las delegaciones simultáneas se observan en la traza.")
with trazas:
    traza_id = st.selectbox("Análisis de la traza", ids, format_func=graficos.identificador, key="obs_traza_id")
    st.plotly_chart(graficos.cascada([r for r in spans if r["run_id"] == traza_id]), width="stretch", key="obs_cascada")
    st.caption("Azul: llamadas; gris: fases; ámbar: esperas; rojo: errores o cambios de modelo. Se muestran como máximo 1.500 spans, sin contenido de prompts ni respuestas.")
    privacidad = [{k: v for k, v in r.items() if k in {"span_id", "resultado", "pii_detectada", "pii_redactada", "pii_detectadas", "pii_redactadas", "detectadas", "redactadas", "fugas", "numero_alertas", "pii_en_prompt", "pii_en_logs", "secretos_en_logs", "datos_redactados", "fugas_detectadas"} and v is not None} for r in spans if r["run_id"] == traza_id and r["nombre"] == "privacidad.entrada"]
    if privacidad:
        st.write("Control de privacidad de la entrada · conteos y estado")
        st.dataframe(privacidad, hide_index=True, width="stretch", column_config={
            "span_id": "ID de traza", "resultado": "Estado", "datos_redactados": "Datos redactados",
            "fugas_detectadas": "Coincidencias tras redacción", "numero_alertas": "Alertas",
        })
with errores:
    st.plotly_chart(graficos.errores(llamadas_filtradas), width="stretch", key="obs_errores")
    st.plotly_chart(graficos.cambios(spans), width="stretch", key="obs_cambios")
with recursos:
    st.plotly_chart(graficos.tokens(llamadas_filtradas), width="stretch", key="obs_tokens")
    if any(r["tokens_estimados"] for r in llamadas_filtradas):
        st.caption("Parte de los tokens es estimada por longitud; no corresponde a uso confirmado por el proveedor.")
    st.plotly_chart(graficos.recursos(spans), width="stretch", key="obs_recursos")
    costos = [{"Run": graficos.identificador(r.get("run_id")), "Costo equivalente (USD)": graficos.numero(r.get("costo_usd"))} for r in resumen.get("runs", [])]
    st.dataframe(costos, hide_index=True, width="stretch")
    st.caption("Costo equivalente según precios configurados. Un valor ausente indica que no se dispone de precio suficiente; no significa costo cero.")
with calidad_tab:
    st.dataframe([r for r in filas_kpi(kpis) if r["KPI"].startswith(("P", "C"))], hide_index=True, width="stretch")
    detalle = tabla_precision(calidad)
    if detalle:
        st.write("Comparación de decisiones con el gold")
        st.dataframe(detalle, hide_index=True, width="stretch")
    else:
        st.info("No hay informes comparables con el gold en esta selección.")
    st.plotly_chart(graficos.consistencia(calidad), width="stretch", key="obs_consistencia")
    if any((graficos.numero(f.get("runs")) or 0) < 3 for f in calidad.get("consistencia_por_escenario", [])):
        st.info("Hay grupos con menos de tres repeticiones. Su consistencia es preliminar respecto de la meta EP3.")
    st.plotly_chart(graficos.convergencia_calidad(calidad), width="stretch", key="obs_convergencia")
with comparacion:
    st.write("Línea base frente a medición actual")
    st.dataframe(filas_kpi(kpis), hide_index=True, width="stretch")
    st.caption("El antes/después muestra evidencia registrada. Para atribuir un cambio a una corrección hay que mantener proyecto, panel, modelo y escenario comparables.")
    if len(ids) >= 2:
        antes = st.selectbox("Run anterior", ids, format_func=graficos.identificador, key="obs_antes")
        despues = st.selectbox("Run posterior", [r for r in ids if r != antes], format_func=graficos.identificador, key="obs_despues")
        if st.button("Comparar estos análisis", key="obs_comparar"):
            try:
                pares = [kpis_de(api.resumen_metricas(runs=[run_id]), api.resumen_calidad(runs=[run_id], incluir_simulados=modo == "Simulados")) for run_id in (antes, despues)]
                st.dataframe([{"KPI": clave, "Antes": graficos.numero((pares[0].get(clave) or {}).get("valor")), "Después": graficos.numero((pares[1].get(clave) or {}).get("valor"))} for clave in METAS], hide_index=True, width="stretch")
                configuraciones = [estados.get(run_id, {}).get("config", {}) for run_id in (antes, despues)]
                if configuraciones[0] != configuraciones[1]:
                    st.warning("Las configuraciones de entrada son diferentes; compara la corrección y los factores que cambiaron antes de interpretar el resultado.")
            except ApiError as error:
                st.error("No se pudo recuperar la comparación de estos análisis.")
    else:
        st.info("Selecciona al menos dos análisis para comparar runs individuales.")
with eventos:
    st.caption("Esta vista solo presenta campos numéricos, estados e identificadores anónimos permitidos. No muestra payloads completos, proyectos, errores textuales, prompts, respuestas ni fichas heredadas.")
    evento_id = st.selectbox("Análisis de los eventos", ids, format_func=graficos.identificador, key="obs_evento_id")
    if st.button("Cargar metadatos de eventos", key="obs_cargar_eventos"):
        try:
            seguros = graficos.metadatos_eventos(api.obtener_eventos(evento_id))
            st.session_state["obs_eventos_seguros"] = {"run_id": evento_id, "filas": seguros}
        except ApiError as error:
            st.error("No se pudieron cargar los metadatos de eventos.")
    guardados = st.session_state.get("obs_eventos_seguros", {})
    if guardados.get("run_id") == evento_id:
        filas = guardados["filas"]
        tipos_evento = st.multiselect("Tipos de evento", sorted({r["tipo"] for r in filas}), key="obs_tipos_evento")
        st.dataframe([r for r in filas if not tipos_evento or r["tipo"] in tipos_evento], hide_index=True, width="stretch")
