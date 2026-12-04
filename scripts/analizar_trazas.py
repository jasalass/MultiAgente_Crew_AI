"""Análisis de trazas de la EP3 (plan §4, Pamela; IE3 e IE6): puntos críticos con su causa raíz.

Recorre ``eventos.jsonl``, ``metricas.jsonl``, ``estado.json`` e ``informe.json`` de cada run y
corre una batería de detectores. Cada hallazgo trae su evidencia en números, la causa raíz
probable, la corrección propuesta y los KPI que afecta. Escribe ``docs/observabilidad/hallazgos.md``
(y, si se pide, un JSON para el dashboard).

    python -m scripts.analizar_trazas                                  # runs reales de outputs/runs
    python -m scripts.analizar_trazas --escenario clinica_base erp_base
    python -m scripts.analizar_trazas --solo-eventos                   # suma los runs de la EP2 (sin metricas.jsonl)
    python -m scripts.analizar_trazas --incluir-simulados --salida outputs/observabilidad/hallazgos_sim.md
    python -m scripts.analizar_trazas --json outputs/observabilidad/hallazgos.json

Solo lee: no usa RunStore, que al cargar marca como "error" los runs en curso y los reescribe.
Los runs simulados se excluyen por defecto: con el simulador no se sacan conclusiones sobre los
modelos (plan §5). La causa raíz es la explicación más probable según los datos; antes de
presentarla hay que confirmarla mirando la traza del run en el dashboard.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import sys
from statistics import fmean, median
from typing import Any, Callable

# Ejecutado por ruta (python scripts/...), Python no ve el paquete backend/ sin la raíz del repo.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.delphi import kpi_operacion as kpi  # noqa: E402
from backend.delphi import metricas

RAIZ = Path(__file__).resolve().parents[1]
SEVERIDADES = ("alta", "media", "baja")

# Causa raíz probable de cada tipo de error de una llamada al LLM
CAUSA_ERROR = {
    "http_429": ("límite de peticiones o de tokens por minuto del plan gratuito",
                 "espaciar las llamadas a ese proveedor, repartir los expertos entre más keys o bajar los tokens por llamada"),
    "http_413": ("la petición supera el máximo de tokens por minuto del modelo",
                 "recortar el prompt (sobre todo el resumen de la ronda anterior) o asignar ese modelo a roles con prompts cortos"),
    "http_404": ("el modelo fue retirado o el nombre está mal configurado",
                 "actualizar el nombre del modelo en la configuración"),
    "http_5xx": ("caídas pasajeras del proveedor", "mantener el reintento con espera y vigilar si se concentra en un horario"),
    "timeout": ("el proveedor tarda más que el tiempo máximo configurado",
                "subir el timeout para ese modelo o moverlo a roles menos críticos"),
    "json_invalido": ("el modelo no respeta el formato JSON pedido",
                      "reforzar el formato en el prompt o usar salida estructurada si el proveedor la ofrece"),
    "error": ("errores no clasificados", "revisar el log del run para clasificarlos"),
}


@dataclass
class Hallazgo:
    id: str
    categoria: str              # cuello_de_botella | errores | anomalia | calidad
    severidad: str              # alta | media | baja
    titulo: str
    evidencia: list[str]
    causa_raiz: str
    correccion: str
    kpi: list[str] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)


# ---------------------------------------------------------------- carga (solo lectura)

def _json(ruta: Path) -> Any:
    try:
        return json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _jsonl(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    filas = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        try:
            filas.append(json.loads(linea))
        except ValueError:
            continue                                   # línea cortada por un corte del servidor
    return filas


def _estado_por_eventos(eventos: list[dict]) -> str | None:
    """Los runs de la EP2 no guardaban estado.json: se deduce del evento final."""
    tipos = {e.get("tipo") for e in eventos}
    return next((estado for tipo, estado in (("run_finalizado", "finalizado"), ("run_cancelado", "cancelado"),
                                            ("error", "error")) if tipo in tipos), None)


def _modelos_falsos(eventos: list[dict]) -> bool:
    modelos = [str(e.get("payload", {}).get("modelo", "")) for e in eventos if e.get("tipo") == "respuesta_experto"]
    return bool(modelos) and all(m.startswith(("mock", "simulado")) for m in modelos)


def cargar_runs(dir_runs: Path, solo_eventos: bool = False) -> tuple[list[dict[str, Any]], int]:
    """Runs con telemetría de ``dir_runs`` y cuántas carpetas se omitieron por no tenerla."""
    runs, sin_telemetria = [], 0
    for carpeta in sorted(p for p in Path(dir_runs).iterdir() if p.is_dir()):
        registros = _jsonl(carpeta / "metricas.jsonl")
        eventos = _jsonl(carpeta / "eventos.jsonl")
        if not registros and not (solo_eventos and eventos):
            sin_telemetria += 1
            continue
        estado = _json(carpeta / "estado.json") or {}
        etiquetas = _json(carpeta / "etiquetas.json") or {}
        estado.setdefault("estado", _estado_por_eventos(eventos))
        runs.append({
            "run_id": estado.get("run_id") or carpeta.name,
            "escenario": etiquetas.get("escenario") or next((r.get("escenario") for r in registros if r.get("escenario")), None),
            "estado": estado.get("estado"),
            "informe": _json(carpeta / "informe.json"),
            "eventos": eventos,
            "registros": registros,
            "simulado": metricas.es_simulado(registros) or (not registros and _modelos_falsos(eventos)),
            "solo_eventos": not registros,
            "kpi": kpi.resumen_run(registros, eventos, estado),
        })
    return runs, sin_telemetria


# ---------------------------------------------------------------- detectores

def _expertos_llm(run: dict) -> list[dict]:
    return [r for r in run["registros"] if r.get("tipo") == "llm" and str(r.get("nombre", "")).startswith("experto.")]


def _seg(valor: float | None) -> str:
    return "—" if valor is None else f"{valor:.1f} s"


def detectar_fase_dominante(runs: list[dict]) -> list[Hallazgo]:
    """Una fase fuera de las rondas (Asesor, cuestionario, informe) que se come gran parte del run."""
    partes: dict[str, list[float]] = defaultdict(list)
    for run in runs:
        fases = run["kpi"]["fases_s"]
        total = fases.get("run")
        if not total:
            continue
        for fase, segundos in fases.items():
            if fase != "run" and not fase.startswith("ronda_"):
                partes[fase].append(100 * segundos / total)
    hallazgos = []
    for fase, pcts in sorted(partes.items()):
        media = fmean(pcts)
        if media >= 25:
            hallazgos.append(Hallazgo(
                f"H-fase-{fase}", "cuello_de_botella", "alta" if media >= 40 else "media",
                f"La fase «{fase}» ocupa en promedio el {media:.0f} % del análisis",
                [f"{len(pcts)} runs; participación media {media:.1f} %, máxima {max(pcts):.1f} %"],
                f"«{fase}» corre en serie antes o después de las rondas, así que todo su tiempo está en la ruta crítica",
                "medir sus llamadas en la traza en cascada; si son llamadas al LLM, cachear su resultado por hash del "
                "proyecto o reducir sus pasos", ["KPI-L2"], [r["run_id"] for r in runs]))
    return hallazgos


def detectar_experto_lento(runs: list[dict]) -> list[Hallazgo]:
    """El mismo experto es el más lento en la mayoría de las rondas: con expertos en paralelo, fija la duración."""
    lentos = [(run["run_id"], ronda, d["experto"], d["latencia_s"])
              for run in runs for ronda, d in run["kpi"]["experto_mas_lento"].items()]
    if len(lentos) < 3:
        return []
    experto, veces = Counter(e for _, _, e, _ in lentos).most_common(1)[0]
    if veces / len(lentos) < 0.5:
        return []
    propios = [r for run in runs for r in _expertos_llm(run) if r["nombre"] == f"experto.{experto}"]
    otros = [r for run in runs for r in _expertos_llm(run) if r["nombre"] != f"experto.{experto}"]
    lat = lambda rs: [r["latencia_ms"] / 1000 for r in rs if r.get("latencia_ms") is not None and r.get("resultado") == "ok"]
    chars = lambda rs: [r["chars_entrada"] for r in rs if r.get("chars_entrada")]
    lat_p, lat_o, ch_p, ch_o = lat(propios), lat(otros), chars(propios), chars(otros)
    prompt_largo = bool(ch_p and ch_o) and fmean(ch_p) > 1.3 * fmean(ch_o)
    # Sin una diferencia real no hay hallazgo: con latencias empatadas (p. ej., simuladas en 0 s)
    # experto_mas_lento se queda con el primero y el "más lento" sería un artefacto.
    if not prompt_largo and not (lat_p and lat_o and median(lat_p) >= 1.2 * median(lat_o) and median(lat_p) > 0):
        return []
    modelos = Counter(r.get("modelo") for r in propios).most_common(2)
    evidencia = [f"«{experto}» fue el más lento en {veces} de {len(lentos)} rondas ({100 * veces / len(lentos):.0f} %)",
                 f"latencia mediana por llamada: {_seg(median(lat_p) if lat_p else None)} contra "
                 f"{_seg(median(lat_o) if lat_o else None)} del resto",
                 "modelos usados: " + ", ".join(f"{m} ({n})" for m, n in modelos)]
    if prompt_largo:
        evidencia.append(f"su prompt mide {fmean(ch_p):.0f} caracteres en promedio, contra {fmean(ch_o):.0f} del resto")
        causa = "su prompt es bastante más largo que el de los demás (más contexto o más ítems de su dimensión)"
        correccion = "acortar su backstory o el contexto que recibe, o repartir sus ítems con otro experto"
    else:
        causa = f"el modelo que tiene asignado ({modelos[0][0]}) responde más lento que los del resto del panel"
        correccion = "asignarle un modelo con menor p95 (enrutar por latencia observada, propuesta IE7)"
    return [Hallazgo("H-experto-lento", "cuello_de_botella", "media", f"«{experto}» fija la duración de las rondas",
                     evidencia, causa, correccion, ["KPI-L1", "KPI-L2"],
                     sorted({rid for rid, _, e, _ in lentos if e == experto}))]


def detectar_backoff(runs: list[dict]) -> list[Hallazgo]:
    """Tiempo perdido esperando por límites del proveedor (KPI-L3)."""
    terminados = [r for r in runs if r["kpi"]["duracion_s"]]
    total = sum(r["kpi"]["duracion_s"] for r in terminados)
    espera = sum(r["kpi"]["backoff_s"] for r in terminados)
    if not total or 100 * espera / total <= 10:
        return []
    pct = 100 * espera / total
    causas = Counter(e.get("resultado") for r in terminados for e in r["registros"] if e.get("tipo") == "espera")
    con_429 = Counter(e.get("modelo") for r in terminados for e in r["registros"]
                      if e.get("tipo") == "llm" and e.get("resultado") == "http_429")
    return [Hallazgo(
        "H-backoff", "cuello_de_botella", "alta" if pct > 25 else "media",
        f"El {pct:.0f} % del tiempo de los análisis se pierde en esperas",
        [f"{espera:.0f} s de espera sobre {total:.0f} s en {len(terminados)} runs",
         "causas de las esperas: " + ", ".join(f"{c} ({n})" for c, n in causas.most_common()),
         "429 por modelo: " + (", ".join(f"{m} ({n})" for m, n in con_429.most_common()) or "—")],
        "las esperas fijas de 30 s y 60 s ante un 429 son largas comparadas con lo que dura una llamada, y los "
        "expertos en paralelo chocan a la vez con el límite por minuto del mismo proveedor",
        "esperar lo que indica la cabecera Retry-After en vez de un tiempo fijo, escalonar el arranque de los "
        "expertos y repartirlos entre proveedores", ["KPI-L3", "KPI-L2"],
        [r["run_id"] for r in terminados if r["kpi"]["backoff_s"]])]


def detectar_errores_por_modelo(runs: list[dict]) -> list[Hallazgo]:
    """Modelos con más errores que la meta de KPI-E1 (5 cada 100 llamadas)."""
    registros = [r for run in runs for r in run["registros"]]
    hallazgos = []
    for modelo, fila in metricas.errores_por_modelo(registros).items():
        if fila["llamadas"] < 5 or (fila["errores_cada_100"] or 0) <= 5:
            continue
        tipo, n = Counter(fila["por_tipo"]).most_common(1)[0]
        causa, correccion = CAUSA_ERROR.get(tipo, CAUSA_ERROR["error"])
        afectados = [run["run_id"] for run in runs
                     if any(r.get("modelo") == modelo and r.get("tipo") == "llm" and r.get("resultado") not in ("ok", None)
                            for r in run["registros"])]
        hallazgos.append(Hallazgo(
            f"H-errores-{modelo}", "errores", "alta" if fila["errores_cada_100"] > 15 else "media",
            f"{modelo}: {fila['errores_cada_100']:.0f} errores cada 100 llamadas",
            [f"{fila['errores']} errores en {fila['llamadas']} llamadas",
             "por tipo: " + ", ".join(f"{t} ({c})" for t, c in Counter(fila["por_tipo"]).most_common()),
             f"el tipo dominante es {tipo} ({100 * n / fila['errores']:.0f} % de sus errores)"],
            causa, correccion, ["KPI-E1"], afectados))
    return hallazgos


def detectar_perdida_de_familia(runs: list[dict]) -> list[Hallazgo]:
    """El panel termina con menos familias de modelos que en la ronda 1 (falso consenso, README §5)."""
    afectados, motivos, crecimiento = [], Counter(), []
    for run in runs:
        familias: dict[int, set[str]] = defaultdict(set)
        chars: dict[int, list[int]] = defaultdict(list)
        for r in _expertos_llm(run):
            if r.get("resultado") == "ok" and r.get("ronda"):
                familias[r["ronda"]].add(r.get("proveedor") or r.get("modelo"))
                if r.get("chars_entrada"):
                    chars[r["ronda"]].append(r["chars_entrada"])
        if 1 not in familias or len(familias) < 2:
            continue
        if min(len(f) for k, f in familias.items() if k > 1) < len(familias[1]):
            afectados.append((run["run_id"], len(familias[1]), min(len(f) for k, f in familias.items() if k > 1)))
            motivos.update(str((r.get("cambio_modelo") or {}).get("motivo", "?"))[:40]
                           for r in run["registros"] if r.get("tipo") == "cambio_modelo")
            if chars.get(1) and chars.get(2):
                crecimiento.append(fmean(chars[2]) / fmean(chars[1]))
    if not afectados:
        return []
    evidencia = [f"{len(afectados)} de {len(runs)} runs: " + "; ".join(f"{rid}: {a} → {b} familias" for rid, a, b in afectados[:5]),
                 "motivos de los cambios de modelo: " + (", ".join(f"{m} ({n})" for m, n in motivos.most_common()) or "—")]
    if crecimiento:
        evidencia.append(f"el prompt de los expertos crece ×{fmean(crecimiento):.2f} de la ronda 1 a la 2")
    # El motor anota "modelo no disponible" tanto para un 413 como para un modelo retirado (404)
    hay_413 = any("no disponible" in m or "413" in m for m in motivos)
    causa = ("desde la ronda 2 el prompt incluye el resumen de la ronda anterior y supera el límite de tokens por "
             "minuto del modelo (413; confirmar en el log que no sea un 404), así que el experto cambia a otra familia" if hay_413 else
             "los cambios de modelo por errores persistentes reemplazan a un experto por un modelo de una familia "
             "que ya estaba en el panel")
    return [Hallazgo("H-familias", "anomalia", "alta",
                     "El panel pierde familias de modelos después de la ronda 1", evidencia, causa,
                     "recortar el resumen de la ronda k (solo mediana, IQR y 1-2 argumentos por ítem) o asignar el modelo "
                     "con límite bajo a un rol con prompt corto; al cambiar de modelo, preferir otra familia",
                     ["KPI-E1", "KPI-C1"], [rid for rid, _, _ in afectados])]


def detectar_json_invalido(runs: list[dict]) -> list[Hallazgo]:
    """Modelos que fallan el formato al primer intento por debajo de la meta de KPI-P2."""
    por_modelo = metricas.json_valido_por_modelo([r for run in runs for r in run["registros"]])
    malos = {m: d for m, d in por_modelo.items() if d["respuestas"] >= 5 and (d["pct"] or 0) < 95}
    if not malos:
        return []
    causa, correccion = CAUSA_ERROR["json_invalido"]
    peor = min(d["pct"] for d in malos.values())
    return [Hallazgo("H-json", "errores", "alta" if peor < 85 else "media",
                     "Respuestas con JSON inválido al primer intento",
                     [f"{m}: {d['pct']:.0f} % válidas ({d['validas']} de {d['respuestas']})" for m, d in malos.items()],
                     causa + "; cada fallo cuesta un reintento con el error en el prompt", correccion, ["KPI-P2", "KPI-R2"],
                     [run["run_id"] for run in runs])]


def detectar_consenso_facil(runs: list[dict]) -> list[Hallazgo]:
    """Consenso ≥ 90 % desde la ronda 1: el umbral no discrimina entre proyectos (README §9)."""
    r1 = [(run["run_id"], run.get("escenario") or "—", ronda["porcentaje_consenso"])
          for run in runs if run.get("informe") for ronda in run["informe"].get("rondas", [])[:1]]
    altos = [x for x in r1 if x[2] >= 0.9]
    if not r1 or len(altos) / len(r1) < 0.5:
        return []
    valores = [c for _, _, c in r1]
    evidencia = [f"{len(altos)} de {len(r1)} runs con consenso ≥ 90 % en la ronda 1",
                 "por escenario: " + ", ".join(f"{e} {100 * c:.0f} %" for _, e, c in r1[:8])]
    if len(r1) > 1:
        evidencia.append(f"diferencia entre el mayor y el menor: {100 * (max(valores) - min(valores)):.0f} puntos")
    return [Hallazgo("H-consenso", "anomalia", "media", "El consenso es demasiado fácil desde la ronda 1", evidencia,
                     "con 5 expertos y notas de 1 a 5, IQR ≤ 1 se cumple casi siempre (2, 3, 3, 4, 5 ya es consenso), "
                     "así que las rondas siguientes aportan poco y el consenso no distingue proyectos fáciles de difíciles",
                     "comparar umbral_iqr 1 contra 0,5 y medir cuánto cambia la discriminación entre los 3 proyectos "
                     "(corrección 2 del plan)", ["KPI-C1"], [rid for rid, _, _ in altos])]


def detectar_riesgos_saturados(runs: list[dict]) -> list[Hallazgo]:
    """Casi todos los riesgos con tantas menciones como expertos: el conteo no discrimina (README §9)."""
    saturados, total, afectados = 0, 0, []
    for run in runs:
        informe = run.get("informe") or {}
        panel = len(informe.get("panel") or [])
        riesgos = informe.get("riesgos") or []
        if not panel or not riesgos:
            continue
        propios = sum(1 for r in riesgos if r.get("menciones", 0) >= panel)
        saturados, total = saturados + propios, total + len(riesgos)
        if propios:
            afectados.append(run["run_id"])
    if total < 3 or saturados / total < 0.8:
        return []
    return [Hallazgo("H-riesgos", "anomalia", "media", "Los riesgos aparecen mencionados por todo el panel",
                     [f"{saturados} de {total} riesgos ({100 * saturados / total:.0f} %) tienen tantas menciones como expertos"],
                     "consolidar_riesgos cuenta como la misma mención dos riesgos que comparten palabras sueltas; con "
                     "descripciones largas casi todo coincide",
                     "comparar los riesgos por bigramas o por similitud de embeddings con un umbral (corrección 1 del plan)",
                     [], afectados)]


def _causa_de_mensaje(mensaje: str) -> str:
    """Tipo de falla según el texto del error. "Too large" va primero: el 413 de Groq también dice rate limit."""
    m = mensaje.lower()
    for tipo, señales in (("petición mayor que el límite del modelo (413)", ("request too large",)),
                          ("límite de tasa (429)", ("error code: 429", "rate limit")),
                          ("respuesta del experto incompleta o inválida", ("no respondió", "json")),
                          ("configuración de CrewAI", ("manager agent",))):
        if any(s in m for s in señales):
            return tipo
    return "otra"


def detectar_runs_fallidos(runs: list[dict]) -> list[Hallazgo]:
    fallidos = [r for r in runs if r.get("estado") in ("error", "cancelado")]
    if not fallidos:
        return []
    mensajes = Counter(str(e.get("payload", {}).get("mensaje", "sin mensaje"))[:100]
                       for r in fallidos for e in r["eventos"] if e.get("tipo") == "error")
    errores = sum(1 for r in fallidos if r["estado"] == "error")
    tipos = Counter(_causa_de_mensaje(str(e.get("payload", {}).get("mensaje", "")))
                    for r in fallidos for e in r["eventos"] if e.get("tipo") == "error")
    perdidos = [(t[-1] - t[0]).total_seconds() / 60 for r in fallidos
                if len(t := [f for e in r["eventos"] if (f := kpi._fecha(e.get("timestamp")))]) > 1]
    return [Hallazgo("H-fallidos", "errores", "alta" if errores else "baja",
                     f"{len(fallidos)} de {len(runs)} runs no terminaron",
                     [f"error: {errores}, cancelado: {len(fallidos) - errores}",
                      "por tipo de falla: " + (", ".join(f"{c} ({n})" for c, n in tipos.most_common()) or "—"),
                      f"tiempo gastado en runs que no entregaron informe: {sum(perdidos):.1f} min"]
                     + [f"«{m}» ({n})" for m, n in mensajes.most_common(3)],
                     (f"la falla más repetida es «{tipos.most_common(1)[0][0]}»" if tipos
                      else "sin mensajes de error registrados"),
                     "corregir la causa del mensaje más frecuente y volver a correr esos escenarios",
                     ["KPI-E2"], [r["run_id"] for r in fallidos])]


def detectar_llamadas_incompletas(runs: list[dict]) -> list[Hallazgo]:
    incompletas = [(run["run_id"], r) for run in runs for r in run["registros"]
                   if r.get("tipo") == "llm" and r.get("resultado") == "incompleto"]
    if not incompletas:
        return []
    return [Hallazgo("H-incompletas", "anomalia", "baja", f"{len(incompletas)} llamadas al LLM quedaron sin cerrar",
                     ["por quién llama: " + ", ".join(f"{n} ({c})" for n, c in Counter(r.get("nombre") for _, r in incompletas).most_common())],
                     "la llamada empezó y no se registró su fin: el run se canceló o el servidor se detuvo a mitad de la llamada",
                     "cruzar con los runs cancelados; si no coinciden, revisar el listener de eventos de CrewAI",
                     ["KPI-E1"], sorted({rid for rid, _ in incompletas}))]


def detectar_citas_sin_respaldo(runs: list[dict]) -> list[Hallazgo]:
    resultados = [(run["run_id"], c) for run in runs if (c := metricas.citas_run(run["eventos"])) is not None]
    con_problema = [(rid, c) for rid, c in resultados if c["sin_respaldo"]]
    if not con_problema:
        return []
    sin_aviso = sum(c["sin_respaldo_sin_aviso"] for _, c in con_problema)
    total = sum(c["citas"] for _, c in resultados)
    malas = sum(len(c["sin_respaldo"]) for _, c in con_problema)
    return [Hallazgo("H-citas", "calidad", "alta" if sin_aviso else "media",
                     f"{malas} de {total} citas del Asesor no vienen de la búsqueda en la ley",
                     [f"{len(con_problema)} de {len(resultados)} fichas con citas sin respaldo; {sin_aviso} sin aviso",
                      "ejemplos: " + "; ".join(c["sin_respaldo"][0] for _, c in con_problema[:3])],
                     "el Redactor completa con artículos que recuerda de su entrenamiento en vez de limitarse a los "
                     "fragmentos que devolvió la búsqueda",
                     "pedir en el prompt del Redactor que cite solo los fragmentos entregados y, si falta un artículo, que "
                     "el Investigador haga otra consulta", ["KPI-P3"], [rid for rid, _ in con_problema])]


DETECTORES: list[tuple[str, Callable[[list[dict]], list[Hallazgo]]]] = [
    ("Fase que domina la ruta crítica", detectar_fase_dominante),
    ("Experto más lento recurrente", detectar_experto_lento),
    ("Tiempo perdido en esperas (backoff)", detectar_backoff),
    ("Errores por modelo sobre la meta", detectar_errores_por_modelo),
    ("Pérdida de familias de modelos", detectar_perdida_de_familia),
    ("JSON inválido al primer intento", detectar_json_invalido),
    ("Consenso demasiado fácil", detectar_consenso_facil),
    ("Riesgos con menciones saturadas", detectar_riesgos_saturados),
    ("Runs que no terminaron", detectar_runs_fallidos),
    ("Llamadas al LLM sin cerrar", detectar_llamadas_incompletas),
    ("Citas del Asesor sin respaldo", detectar_citas_sin_respaldo),
]


def analizar(runs: list[dict]) -> tuple[list[Hallazgo], list[str]]:
    """Hallazgos ordenados por severidad y los nombres de las comprobaciones que no encontraron nada."""
    hallazgos, sin_hallazgos = [], []
    for nombre, detector in DETECTORES:
        encontrados = detector(runs)
        hallazgos += encontrados
        if not encontrados:
            sin_hallazgos.append(nombre)
    hallazgos.sort(key=lambda h: SEVERIDADES.index(h.severidad))
    return hallazgos, sin_hallazgos


# ---------------------------------------------------------------- informe

def ruta_critica(runs: list[dict]) -> list[tuple[str, float, float]]:
    """(fase, segundos medios, % medio del run), de la fase más larga a la más corta."""
    partes: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for run in runs:
        fases = run["kpi"]["fases_s"]
        if fases.get("run"):
            for fase, s in fases.items():
                if fase != "run":
                    partes[fase].append((s, 100 * s / fases["run"]))
    filas = [(f, fmean(s for s, _ in v), fmean(p for _, p in v)) for f, v in partes.items()]
    return sorted(filas, key=lambda f: f[1], reverse=True)


def a_markdown(hallazgos: list[Hallazgo], sin_hallazgos: list[str], runs: list[dict], excluidos: int,
               sin_telemetria: int, generado: datetime | None = None) -> str:
    generado = generado or datetime.now(timezone.utc)
    escenarios = Counter(r.get("escenario") or "sin escenario" for r in runs)
    simulado = any(r["simulado"] for r in runs)
    lineas = ["# Hallazgos del análisis de trazas", "",
              f"Generado por `scripts/analizar_trazas.py` el {generado:%Y-%m-%d %H:%M} UTC.", ""]
    if simulado:
        lineas += ["> ⚠️ **DATOS SIMULADOS.** Incluye runs con LLM falsos: sirven para probar el análisis, "
                   "no para sacar conclusiones sobre los modelos.", ""]
    lineas += [f"- **Runs analizados:** {len(runs)} "
               f"({', '.join(f'{e} ×{n}' for e, n in sorted(escenarios.items())) or '—'})",
               f"- **Omitidos:** {excluidos} simulados, {sin_telemetria} sin telemetría (anteriores a la EP3)",
               f"- **Hallazgos:** {len(hallazgos)} "
               f"({', '.join(f'{n} {s}' for s, n in Counter(h.severidad for h in hallazgos).items()) or 'ninguno'})", ""]
    previos = sum(1 for r in runs if r.get("solo_eventos"))
    if previos:
        lineas += [f"> **Análisis preliminar.** {previos} de {len(runs)} runs son anteriores a la telemetría: solo tienen "
                   "eventos, sin latencia, tokens ni errores por llamada. No es la línea base de S14, y sus fallas pueden "
                   "estar ya corregidas en el código actual.", ""]
    if not runs:
        lineas += ["No hay runs para analizar. Corre los escenarios con `scripts/correr_escenarios.py` o usa "
                   "`--incluir-simulados`.", ""]
        return "\n".join(lineas)

    lineas += ["## Resumen", "", "| ID | Severidad | Categoría | Hallazgo | KPI |", "|----|-----------|-----------|----------|-----|"]
    lineas += [f"| {h.id} | {h.severidad} | {h.categoria.replace('_', ' ')} | {h.titulo} | {', '.join(h.kpi) or '—'} |"
               for h in hallazgos]
    lineas += ["", "## Ruta crítica (duración media por fase)", "", "| Fase | Media | % del run |", "|------|------:|----------:|"]
    lineas += [f"| {f} | {_seg(s)} | {p:.0f} % |" for f, s, p in ruta_critica(runs)]
    lineas += ["", "## Detalle", ""]
    for h in hallazgos:
        lineas += [f"### {h.id} · {h.titulo}", "", f"**Severidad:** {h.severidad} · **Categoría:** "
                   f"{h.categoria.replace('_', ' ')} · **KPI:** {', '.join(h.kpi) or '—'}", "", "**Evidencia:**", ""]
        lineas += [f"- {e}" for e in h.evidencia]
        lineas += ["", f"**Causa raíz probable:** {h.causa_raiz}.", "", f"**Corrección propuesta:** {h.correccion}.", "",
                   f"**Runs:** {', '.join(f'`{r}`' for r in h.runs[:8])}{' …' if len(h.runs) > 8 else ''}", ""]
    lineas += ["## Comprobaciones sin hallazgos" + (" (o sin datos para evaluarlas)" if previos else ""), ""] + [f"- {n}" for n in sin_hallazgos] + [""]
    lineas += ["---", "", "La causa raíz es la explicación más probable según los datos: antes de presentarla, "
               "confirmarla en la traza en cascada del run. Cada corrección se mide antes y después (plan §4).", ""]
    return "\n".join(lineas)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Puntos críticos de las trazas de los runs (EP3, IE3)")
    ap.add_argument("--runs", type=Path, default=RAIZ / "outputs" / "runs", help="carpeta de los runs")
    ap.add_argument("--escenario", nargs="+", help="analizar solo estos escenarios")
    ap.add_argument("--salida", type=Path, default=RAIZ / "docs" / "observabilidad" / "hallazgos.md")
    ap.add_argument("--json", type=Path, help="además, guardar los hallazgos en JSON (para el dashboard)")
    ap.add_argument("--solo-eventos", action="store_true",
                    help="incluir runs sin metricas.jsonl (anteriores a la telemetría), solo con sus eventos")
    ap.add_argument("--incluir-simulados", action="store_true", help="incluir los runs con LLM simulados")
    args = ap.parse_args(argv)

    if not args.runs.is_dir():
        ap.error(f"no existe la carpeta {args.runs}")
    todos, sin_telemetria = cargar_runs(args.runs, args.solo_eventos)
    if args.escenario:
        todos = [r for r in todos if r.get("escenario") in set(args.escenario)]
    runs = [r for r in todos if args.incluir_simulados or not r["simulado"]]
    hallazgos, sin_hallazgos = analizar(runs)

    args.salida.parent.mkdir(parents=True, exist_ok=True)
    args.salida.write_text(a_markdown(hallazgos, sin_hallazgos, runs, len(todos) - len(runs), sin_telemetria),
                           encoding="utf-8")
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(json.dumps({"runs": [r["run_id"] for r in runs], "simulado": any(r["simulado"] for r in runs),
                                         "hallazgos": [asdict(h) for h in hallazgos], "sin_hallazgos": sin_hallazgos},
                                        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{len(runs)} runs analizados, {len(hallazgos)} hallazgos -> {args.salida}")
    for h in hallazgos:
        print(f"  [{h.severidad}] {h.id}: {h.titulo}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
