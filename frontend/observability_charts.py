"""Gráficos de telemetría y proyecciones seguras para la página de observabilidad.

Los textos libres de prompts, respuestas, errores y eventos nunca se proyectan.
Los gráficos reciben metadatos estructurados; los eventos usan una lista cerrada.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from math import isfinite
import re

import plotly.graph_objects as go
from plotly.subplots import make_subplots


RESULTADOS = {"ok", "json_invalido", "http_429", "http_413", "http_404", "http_5xx", "timeout", "error", "cancelado", "incompleto"}
TIPOS = {"meta", "fase", "llm", "herramienta", "validacion", "espera", "cambio_modelo", "recurso"}
EVENTOS = {"run_iniciado", "panel_confirmado", "contexto_preparado", "cuestionario_generado", "ronda_iniciada", "respuesta_experto", "ronda_agregada", "decision_moderador", "cambio_modelo", "run_finalizado", "run_cancelado", "error", "alerta_privacidad", "alerta_inyeccion"}
ROLES = {"arquitectura", "cloud", "desarrollo", "seguridad", "devops", "datos", "qa", "ux", "gestion", "ia"}
_IDENTIFICADOR = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./:-]{0,95}\Z")
_SENSIBLE = re.compile(r"@|(?:\d[ .-]?){8,}|\b(?:sk-|AIza|Bearer)|api[_-]?key|password|secret", re.I)


def numero(valor):
    """Número finito; no convierte texto arbitrario ni booleanos en medidas."""
    try:
        return valor if isinstance(valor, (int, float)) and not isinstance(valor, bool) and isfinite(valor) else None
    except OverflowError:
        return None


def enum_seguro(valor, permitidos, defecto):
    return valor if isinstance(valor, str) and valor in permitidos else defecto


def identificador(valor, defecto="sin_dato"):
    texto = str(valor or "")
    # Los IDs del almacén incluyen una fecha compacta; son identificadores estructurados.
    if re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{6}", texto):
        return texto
    return texto if _IDENTIFICADOR.fullmatch(texto) and not _SENSIBLE.search(texto) else defecto


def fecha(valor):
    try:
        instante = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
        return instante.replace(tzinfo=timezone.utc) if instante.tzinfo is None else instante
    except (ValueError, TypeError, OverflowError):
        return None


def nombre_span(valor):
    texto = str(valor or "")
    if texto in {"run", "asesor", "cuestionario", "informe", "riesgos", "agregacion", "decision_moderador", "proceso", "llm", "validacion", "consultar_ley_21719", "buscar_analisis_anteriores", "guardar_ficha"}:
        return texto
    if re.fullmatch(r"ronda_\d{1,2}", texto):
        return texto
    if texto == "privacidad.entrada":
        return texto
    if texto.startswith("backoff.") and not texto.removeprefix("backoff.").startswith("backoff.") and nombre_span(texto.removeprefix("backoff.")) != "otro_span":
        return texto
    partes = texto.split(".")
    if len(partes) == 2 and (partes[0] in {"experto", "delegacion"} and partes[1] in ROLES or partes[0] == "moderador" and partes[1] in {"delegar", "cerrar", "cuestionario", "continuar", "riesgos"} or partes[0] == "asesor" and partes[1] in {"investigar", "investigador", "redactar", "redactor"}):
        return texto
    return "otro_span"


def metadatos_spans(registros):
    """Descarta cualquier campo no documentado, incluido texto libre heredado."""
    campos_numericos = ("ronda", "latencia_ms", "tokens_entrada", "tokens_salida", "intento", "espera_backoff_ms", "cpu_pct", "rss_mb", "chars_entrada", "chars_salida", "pii_detectada", "pii_redactada", "pii_detectadas", "pii_redactadas", "detectadas", "redactadas", "fugas", "pii_en_prompt", "pii_en_logs", "secretos_en_logs", "datos_redactados", "fugas_detectadas")
    resultado = []
    for registro in registros:
        if not isinstance(registro, dict):
            continue
        tipo = registro.get("tipo")
        if not isinstance(tipo, str) or tipo not in TIPOS:
            continue
        fila = {"tipo": tipo, "nombre": nombre_span(registro.get("nombre")),
                **{clave: identificador(registro.get(clave)) for clave in ("run_id", "span_id", "padre", "modelo", "proveedor", "escenario")},
                **{clave: numero(registro.get(clave)) for clave in campos_numericos},
                "resultado": enum_seguro(registro.get("resultado"), RESULTADOS, "error"),
                "tokens_estimados": registro.get("tokens_estimados") is True}
        if isinstance(registro.get("alertas"), list):
            fila["numero_alertas"] = len(registro["alertas"])
        momento = fecha(registro.get("inicio"))
        fila["inicio"] = momento.isoformat() if momento else None
        resultado.append(fila)
    return resultado


def metadatos_eventos(eventos):
    """Proyección cerrada: ningún mensaje, respuesta, ficha o payload completo llega a UI."""
    filas = []
    for evento in eventos:
        if not isinstance(evento, dict):
            continue
        momento = fecha(evento.get("timestamp"))
        fila = {"seq": numero(evento.get("seq")), "ronda": numero(evento.get("ronda")),
                "tipo": enum_seguro(evento.get("tipo"), EVENTOS, "otro_evento"),
                "timestamp": momento.isoformat() if momento else None}
        payload = evento.get("payload")
        if isinstance(payload, dict):
            for clave in ("porcentaje_consenso", "latencia_ms", "tokens_entrada", "tokens_salida", "intento", "pii_detectada", "pii_redactada", "fugas", "alertas_inyeccion"):
                if numero(payload.get(clave)) is not None:
                    fila[clave] = payload[clave]
            for clave in ("continuar", "simulado", "valido", "inyeccion_detectada"):
                if isinstance(payload.get(clave), bool):
                    fila[clave] = payload[clave]
            if enum_seguro(payload.get("motivo"), {"consenso", "estabilidad", "max_rondas", "moderador", "min_rondas"}, None):
                fila["motivo"] = payload["motivo"]
            respuesta = payload.get("respuesta", payload)
            if isinstance(respuesta, dict) and re.fullmatch(r"E[1-7]", str(respuesta.get("experto_id", ""))):
                fila["experto_id"] = respuesta["experto_id"]
        filas.append(fila)
    return filas


def vacio(titulo, mensaje="Sin datos para los filtros seleccionados"):
    figura = go.Figure()
    figura.add_annotation(text=mensaje, x=.5, y=.5, xref="paper", yref="paper", showarrow=False)
    figura.update_layout(title=titulo, height=300, xaxis={"visible": False}, yaxis={"visible": False})
    return figura


def latencias(registros):
    propios = [r for r in registros if r["tipo"] == "llm" and r["nombre"].startswith("experto.") and r["resultado"] == "ok" and r["latencia_ms"] is not None]
    if not propios:
        return vacio("Latencia de expertos por modelo")
    figura = go.Figure()
    for modelo in sorted({r["modelo"] for r in propios}):
        figura.add_trace(go.Box(name=modelo, y=[r["latencia_ms"] / 1000 for r in propios if r["modelo"] == modelo], boxpoints="all", jitter=.2))
    figura.update_layout(title="Latencia de expertos por modelo", yaxis_title="Segundos · llamadas exitosas", showlegend=False)
    return figura


def fases(runs):
    nombres = sorted({nombre_span(n) for run in runs for n in run.get("fases_s", {}) if n != "run"})
    if not nombres:
        return vacio("Duración por fase")
    figura = go.Figure()
    for nombre in nombres:
        figura.add_trace(go.Bar(name=nombre, x=[identificador(r.get("run_id")) for r in runs], y=[numero(r.get("fases_s", {}).get(nombre)) for r in runs]))
    figura.update_layout(title="Duración por fase", barmode="stack", yaxis_title="Segundos", xaxis_title="Run", legend={"orientation": "h"})
    return figura


def cascada(registros):
    spans = [r for r in registros if r["tipo"] not in {"meta", "recurso"} and r["inicio"] and (r["latencia_ms"] is not None or r["espera_backoff_ms"])]
    spans.sort(key=lambda r: r["inicio"])
    if not spans:
        return vacio("Traza temporal del análisis")
    figura = go.Figure()
    colores = {"fase": "#64748b", "llm": "#2563eb", "herramienta": "#059669", "validacion": "#8b5cf6", "espera": "#f59e0b", "cambio_modelo": "#dc2626"}
    nombres = {"fase": "Fase", "llm": "Llamada", "herramienta": "Herramienta", "validacion": "Validación",
               "espera": "Espera", "cambio_modelo": "Cambio de modelo", "fallo": "Error"}
    vistos = set()
    for registro in spans[:1500]:
        tipo = registro["tipo"]
        grupo = "fallo" if registro["resultado"] != "ok" and tipo not in {"espera", "cambio_modelo"} else tipo
        duracion = max(1, (registro["espera_backoff_ms"] if tipo == "espera" else registro["latencia_ms"]) or 0)
        etiqueta = f"{registro['span_id']} · {registro['nombre']}"
        figura.add_trace(go.Bar(x=[duracion], base=[registro["inicio"]], y=[etiqueta], orientation="h", name=nombres[grupo],
                                legendgroup=grupo, showlegend=grupo not in vistos,
                                marker_color=colores.get(grupo, "#dc2626"),
                                customdata=[[registro["modelo"], registro["resultado"], duracion / 1000, registro["padre"]]],
                                hovertemplate="%{y}<br>Modelo: %{customdata[0]}<br>Resultado: %{customdata[1]}<br>Duración: %{customdata[2]:.3f} s<br>Padre: %{customdata[3]}<extra></extra>"))
        vistos.add(grupo)
    figura.update_layout(title="Traza temporal · las barras simultáneas muestran paralelismo", barmode="overlay", xaxis={"type": "date", "title": "Tiempo (UTC)"},
                         yaxis={"autorange": "reversed", "title": "Span y fase"}, height=min(1400, max(420, len(spans[:1500]) * 23)), legend={"orientation": "h"}, margin={"l": 10})
    return figura


def errores(registros):
    fallos = [r for r in registros if r["tipo"] == "llm" and r["resultado"] != "ok"]
    if not fallos:
        return vacio("Errores por modelo y tipo", "Sin errores LLM registrados para esta selección")
    modelos, tipos = sorted({r["modelo"] for r in fallos}), sorted({r["resultado"] for r in fallos})
    figura = go.Figure(go.Heatmap(x=tipos, y=modelos, z=[[sum(r["modelo"] == m and r["resultado"] == t for r in fallos) for t in tipos] for m in modelos], colorscale="Reds", colorbar={"title": "Llamadas"}))
    figura.update_layout(title="Errores por modelo y tipo", xaxis_title="Resultado", yaxis_title="Modelo")
    return figura


def cambios(registros):
    puntos = defaultdict(int)
    for r in registros:
        if r["tipo"] == "cambio_modelo":
            puntos[r["ronda"] or 0] += 1
    if not puntos:
        return vacio("Cambios de modelo por ronda", "Sin cambios de modelo registrados")
    rondas = sorted(puntos)
    figura = go.Figure(go.Scatter(x=rondas, y=[puntos[r] for r in rondas], mode="lines+markers"))
    figura.update_layout(title="Cambios de modelo por ronda", xaxis={"title": "Ronda (0 = preparación)", "dtick": 1}, yaxis={"title": "Cambios", "dtick": 1})
    return figura


def tokens(registros):
    grupos = defaultdict(lambda: [0, 0])
    for r in registros:
        if r["tipo"] == "llm":
            grupos[r["nombre"]][0] += r["tokens_entrada"] or 0
            grupos[r["nombre"]][1] += r["tokens_salida"] or 0
    if not grupos:
        return vacio("Tokens por agente")
    figura = go.Figure()
    for indice, nombre in enumerate(("Entrada", "Salida")):
        figura.add_trace(go.Bar(name=nombre, x=list(grupos), y=[v[indice] for v in grupos.values()]))
    figura.update_layout(title="Tokens por agente", barmode="stack", yaxis_title="Tokens", xaxis_title="Agente")
    return figura


def recursos(registros):
    puntos = sorted((r for r in registros if r["tipo"] == "recurso" and r["inicio"]), key=lambda r: r["inicio"])
    if not puntos:
        return vacio("CPU y memoria del proceso")
    figura = make_subplots(specs=[[{"secondary_y": True}]])
    for campo, nombre, secundario in (("cpu_pct", "CPU (%)", False), ("rss_mb", "RAM (MB)", True)):
        for run_id in sorted({r["run_id"] for r in puntos}):
            propios = [r for r in puntos if r["run_id"] == run_id and r[campo] is not None]
            figura.add_trace(go.Scatter(x=[r["inicio"] for r in propios], y=[r[campo] for r in propios], name=f"{nombre} · {run_id}", mode="lines"), secondary_y=secundario)
    figura.update_yaxes(title_text="CPU del proceso (%)", secondary_y=False)
    figura.update_yaxes(title_text="Memoria RSS (MB)", secondary_y=True)
    figura.update_layout(title="CPU y memoria del proceso", xaxis_title="Tiempo (UTC)", legend={"orientation": "h"})
    return figura


def consistencia(resumen):
    filas = resumen.get("consistencia_por_escenario", [])
    if not filas:
        return vacio("Consistencia entre repeticiones", "Se requieren varias ejecuciones comparables del mismo escenario")
    figura = go.Figure(go.Bar(x=[identificador(f.get("escenario")) for f in filas], y=[numero(f.get("pct")) for f in filas]))
    figura.update_layout(title="Consistencia entre repeticiones", yaxis={"title": "Decisiones iguales (%)", "range": [0, 100]})
    return figura


def convergencia_calidad(resumen):
    figura = make_subplots(specs=[[{"secondary_y": True}]])
    for run in resumen.get("convergencia", []):
        rondas = run.get("rondas", [])
        etiqueta = identificador(run.get("run_id"))
        figura.add_trace(go.Scatter(x=[r.get("ronda") for r in rondas], y=[numero(r.get("consenso_pct")) for r in rondas], name=f"Consenso · {etiqueta}", mode="lines+markers"), secondary_y=False)
        figura.add_trace(go.Scatter(x=[r.get("ronda") for r in rondas], y=[numero(r.get("iqr_medio")) for r in rondas], name=f"IQR · {etiqueta}", mode="lines+markers", line={"dash": "dot"}), secondary_y=True)
    if not figura.data:
        return vacio("Convergencia dentro de cada run")
    figura.update_yaxes(title_text="Consenso (%)", range=[0, 100], secondary_y=False)
    figura.update_yaxes(title_text="IQR medio", range=[0, 4], secondary_y=True)
    figura.update_layout(title="Convergencia dentro de cada run", xaxis={"title": "Ronda", "dtick": 1}, legend={"orientation": "h"})
    return figura
