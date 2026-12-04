"""KPI de calidad del Panel Delphi: precisión, consistencia y errores (plan EP3 §1.1 y §4, Pamela).

Funciones puras, sin LLM ni red: leen el ``informe.json``, los ``eventos.jsonl`` y los registros
de ``metricas.jsonl`` de cada run y los comparan con ``data/evaluacion/gold.json``.

Con semáforo (ids de la tabla SMART del plan §1.1):

  KPI-P1  acierto frente al gold: (decisiones + veredictos correctos) / ítems del gold × 100
  KPI-P2  respuestas de experto con JSON válido al primer intento (%), también por modelo
  KPI-P3  citas del Asesor respaldadas por la búsqueda en la ley (%)
  KPI-C1  reproducibilidad: decisiones con la misma alternativa en todas las repeticiones (%)
  KPI-C2  robustez ante paráfrasis: decisiones iguales entre clinica_base y clinica_parafraseado (%)

Sin semáforo (detalle para el dashboard y el informe):

  convergencia dentro del run (IQR medio y % de consenso por ronda), desviación de las medianas
  entre repeticiones, errores por modelo y tipo, reintentos y cambios de modelo por run, y % de
  runs que terminan en error o cancelados.

Los KPI de calidad se miden solo con modelos reales (plan §1.1): los runs simulados se excluyen
salvo que se pida lo contrario, y el resumen lo deja indicado.
"""
from __future__ import annotations

import json
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from statistics import fmean, pstdev
from typing import Any

RAIZ = Path(__file__).resolve().parents[2]
GOLD_POR_DEFECTO = RAIZ / "data" / "evaluacion" / "gold.json"
MATRIZ_POR_DEFECTO = RAIZ / "data" / "escenarios" / "matriz.json"

# KPI -> (límite verde, límite ámbar). En todos, más alto es mejor.
UMBRALES: dict[str, tuple[float, float]] = {
    "P1": (80, 60), "P2": (95, 85), "P3": (90, 75), "C1": (80, 60), "C2": (80, 60),
}
NOMBRES = {
    "P1": "Acierto de las decisiones frente al gold (%)",
    "P2": "Salidas válidas al primer intento (%)",
    "P3": "Precisión de las citas del Asesor (%)",
    "C1": "Reproducibilidad entre repeticiones (%)",
    "C2": "Robustez ante paráfrasis (%)",
}
METAS = {
    "P1": "≥ 80 % en los 3 proyectos base (escenarios *_base y *_repeticion)", "P2": "≥ 95 %",
    "P3": "≥ 90 % y ninguna cita sin respaldo sin su aviso", "C1": "≥ 80 %", "C2": "≥ 80 %",
}
# Escenarios que corren un proyecto canónico con la configuración estándar: los que cuentan en KPI-P1.
# Quedan fuera los que cambian la configuración (erp_mono, erp_auto, marketplace_panel_7).
SUFIJOS_P1 = ("_base", "_repeticion")


def cuenta_para_p1(escenario: str | None) -> bool:
    """Un run manual (sin escenario) cuenta; uno de la matriz, solo si es base o repetición."""
    return escenario is None or escenario.endswith(SUFIJOS_P1)


# (escenario base, escenario parafraseado) que alimentan KPI-C2
PARES_PARAFRASIS: tuple[tuple[str, str], ...] = (("clinica_base", "clinica_parafraseado"),)


# ---------------------------------------------------------------- utilidades

def semaforo(kpi: str, valor: float | None) -> str | None:
    """'verde', 'ambar' o 'rojo' según los umbrales del plan; None si no hay valor."""
    if valor is None or kpi not in UMBRALES:
        return None
    verde, ambar = UMBRALES[kpi]
    return "verde" if valor >= verde else "ambar" if valor >= ambar else "rojo"


def _pct(parte: float, total: float) -> float | None:
    return round(100 * parte / total, 1) if total else None


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes y con los espacios colapsados (regla de emparejamiento del gold)."""
    sin_tildes = unicodedata.normalize("NFKD", str(texto).lower())
    return " ".join("".join(c for c in sin_tildes if not unicodedata.combining(c)).split())


def es_simulado(registros: list[dict]) -> bool:
    """Mismo criterio que kpi_operacion.resumen_run: todas las llamadas son simuladas o lo dice el meta."""
    llm = [r for r in registros if r.get("tipo") == "llm"]
    meta = next((r.get("meta") or {} for r in registros if r.get("tipo") == "meta"), {})
    return (bool(llm) and all(r.get("proveedor") == "simulado" for r in llm)) or bool(meta.get("simulado"))


# ---------------------------------------------------------------- gold

def _texto_proyecto(texto: str) -> str:
    return texto.lstrip("﻿").replace("\r\n", "\n").strip()


def resolver_gold(gold: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """Casos del gold con 'igual_a' expandido: cada uno trae su viabilidad y sus decisiones."""
    proyectos = gold["proyectos"]
    return {clave: ({**proyectos[caso["igual_a"]], **caso} if "igual_a" in caso else dict(caso))
            for clave, caso in proyectos.items()}


@dataclass
class Referencia:
    """El gold resuelto y cómo reconocer a qué caso pertenece un run."""
    casos: dict[str, dict[str, Any]]
    estado_gold: str = "borrador"
    por_texto: dict[str, str] = field(default_factory=dict)       # texto del .md -> caso
    por_escenario: dict[str, str] = field(default_factory=dict)   # escenario de la matriz -> caso

    def caso_de(self, informe: Mapping[str, Any] | None, escenario: str | None = None) -> str | None:
        """Primero por el texto del proyecto analizado (lo más fiable) y si no, por el escenario."""
        texto = ((informe or {}).get("proyecto") or {}).get("texto_original")
        if texto and (clave := self.por_texto.get(_texto_proyecto(texto))):
            return clave
        return self.por_escenario.get(escenario or "")


def cargar_referencia(raiz: Path = RAIZ, ruta_gold: Path | None = None,
                      ruta_matriz: Path | None = None) -> Referencia:
    gold = json.loads(Path(ruta_gold or raiz / "data/evaluacion/gold.json").read_text(encoding="utf-8"))
    casos = resolver_gold(gold)
    por_archivo = {caso["archivo"]: clave for clave, caso in casos.items()}
    por_texto = {}
    for clave, caso in casos.items():
        ruta = raiz / caso["archivo"]
        if ruta.exists():
            por_texto[_texto_proyecto(ruta.read_text(encoding="utf-8"))] = clave
    por_escenario = {}
    ruta_matriz = Path(ruta_matriz or raiz / "data/escenarios/matriz.json")
    if ruta_matriz.exists():
        for e in json.loads(ruta_matriz.read_text(encoding="utf-8")).get("escenarios", []):
            if e.get("proyecto") in por_archivo:
                por_escenario[e["escenario"]] = por_archivo[e["proyecto"]]
    return Referencia(casos, gold.get("estado", "borrador"), por_texto, por_escenario)


def emparejar_alternativa(nombre: str | None, alternativas: Mapping[str, Mapping[str, list[str]]]) -> str | None:
    """Clave de la alternativa del gold que nombra ``nombre``; None si ninguna o si es ambiguo."""
    if not nombre:
        return None
    n = normalizar(nombre)
    hits = [clave for clave, alt in alternativas.items()
            if any(normalizar(s) in n for s in alt["sinonimos"])
            and not any(normalizar(e) in n for e in alt.get("excluye", []))]
    return hits[0] if len(hits) == 1 else None


def _decision_del_cuestionario(cuestionario: Mapping[str, Any], decision_gold: Mapping[str, Any]
                               ) -> tuple[dict[str, Any] | None, dict[str, str]]:
    """La decisión del cuestionario que corresponde a la del gold y el mapa nombre -> alternativa del gold.

    Corresponde si al menos dos de sus alternativas emparejan con alternativas distintas del gold.
    Si varias califican, gana la que empareja más alternativas (y, a igualdad, la primera).
    """
    mejor, mejor_mapa = None, {}
    for decision in cuestionario.get("decisiones") or []:
        mapa = {}
        for nombre in decision.get("alternativas") or []:
            if (clave := emparejar_alternativa(nombre, decision_gold["alternativas"])) is not None:
                mapa[nombre] = clave
        if len(set(mapa.values())) >= 2 and len(set(mapa.values())) > len(set(mejor_mapa.values())):
            mejor, mejor_mapa = decision, mapa
    return mejor, mejor_mapa


# ---------------------------------------------------------------- precisión

def precision_run(informe: Mapping[str, Any], caso: Mapping[str, Any]) -> dict[str, Any]:
    """Compara un informe con su caso del gold (KPI-P1).

    Cada decisión declarada y el veredicto son un ítem. Una decisión que el Moderador no preguntó
    cuenta como fallo ("preguntada": false): el panel no respondió lo que el proyecto pedía.
    Si el gold no fija alternativa (esperada null), el acierto es solo que el estado sea aceptable.
    """
    recomendadas = {d["decision_id"]: d for d in informe.get("decisiones") or []}
    decisiones = []
    for dg in caso.get("decisiones", []):
        decision, mapa = _decision_del_cuestionario(informe.get("cuestionario") or {}, dg)
        fila: dict[str, Any] = {"id": dg["id"], "esperada": dg["esperada"], "preguntada": decision is not None,
                                "decision_id": None, "obtenida": None, "obtenida_texto": None, "estado": None,
                                "mediana": None, "acierto": False}
        if decision is not None:
            rec = recomendadas.get(decision["id"]) or {}
            texto = rec.get("alternativa_recomendada")
            obtenida = mapa.get(texto) if texto in mapa else emparejar_alternativa(texto, dg["alternativas"])
            estado_ok = rec.get("estado") in dg["estados_aceptables"]
            fila.update(decision_id=decision["id"], obtenida=obtenida, obtenida_texto=texto,
                        estado=rec.get("estado"), mediana=rec.get("mediana"),
                        acierto=estado_ok and (dg["esperada"] is None or obtenida == dg["esperada"]))
        decisiones.append(fila)
    vg = caso.get("viabilidad") or {}
    obtenido = (informe.get("viabilidad") or {}).get("veredicto")
    veredicto = {"esperado": vg.get("esperado"), "obtenido": obtenido,
                 "acierto": obtenido is not None and obtenido in vg.get("aceptables", [])}
    aciertos = sum(d["acierto"] for d in decisiones) + veredicto["acierto"]
    items = len(decisiones) + 1
    return {"evaluar_precision": bool(caso.get("evaluar_precision")), "veredicto": veredicto,
            "decisiones": decisiones, "aciertos": aciertos, "items": items, "pct": _pct(aciertos, items)}


def json_valido_por_modelo(registros: list[dict]) -> dict[str, dict[str, Any]]:
    """Respuestas de experto con JSON válido al primer intento, por modelo (KPI-P2).

    Los registros 'validacion' no traen el modelo: se toma de la llamada 'llm' del mismo experto,
    ronda e intento (la última, si hubo varias por un cambio de modelo).
    """
    modelo_de: dict[tuple, str] = {}
    for r in registros:
        if r.get("tipo") == "llm" and r.get("modelo"):
            modelo_de[(r.get("nombre"), r.get("ronda"), r.get("intento") or 1)] = r["modelo"]
    conteo: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in registros:
        if (r.get("tipo") == "validacion" and str(r.get("nombre", "")).startswith("experto.")
                and (r.get("intento") or 1) == 1):
            modelo = modelo_de.get((r.get("nombre"), r.get("ronda"), 1), "desconocido")
            conteo[modelo][0] += r.get("resultado") == "ok"
            conteo[modelo][1] += 1
    return {m: {"validas": v, "respuestas": t, "pct": _pct(v, t)} for m, (v, t) in sorted(conteo.items())}


def citas_run(eventos: list[dict]) -> dict[str, Any] | None:
    """Citas legales de la ficha del Asesor y cuántas tienen respaldo (KPI-P3). None si no hubo Asesor."""
    from backend.delphi.asesor import clasificar_citas          # perezoso: asesor importa CrewAI

    evento = next((e for e in eventos if e.get("tipo") == "contexto_preparado"), None)
    if evento is None:
        return None
    payload = evento.get("payload") or {}
    respaldadas, sin_respaldo = clasificar_citas(payload.get("ficha") or "", payload.get("consultas") or [])
    con_aviso = any("cita(s)" in a for a in payload.get("advertencias") or [])
    total = len(respaldadas) + len(sin_respaldo)
    return {"citas": total, "respaldadas": len(respaldadas), "sin_respaldo": sin_respaldo,
            "sin_respaldo_sin_aviso": 0 if con_aviso else len(sin_respaldo), "pct": _pct(len(respaldadas), total)}


# ---------------------------------------------------------------- consistencia

def convergencia_run(informe: Mapping[str, Any]) -> list[dict[str, Any]]:
    """IQR medio y % de consenso de cada ronda: cómo converge el panel dentro del run."""
    filas = []
    for ronda in informe.get("rondas") or []:
        iqrs = [e["iqr"] for e in ronda.get("estadisticas") or [] if e.get("iqr") is not None]
        filas.append({"ronda": ronda["ronda"], "iqr_medio": round(fmean(iqrs), 3) if iqrs else None,
                      "consenso_pct": round(100 * ronda.get("porcentaje_consenso", 0), 1)})
    return filas


def _moda(valores: Iterable[Any]) -> Any:
    """El valor más frecuente; None si hay empate en el primer lugar."""
    top = Counter(valores).most_common(2)
    if not top or (len(top) > 1 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def reproducibilidad(precisiones: list[dict[str, Any]]) -> dict[str, Any]:
    """Entre repeticiones del mismo caso: decisiones con la misma alternativa en todas (KPI-C1).

    Una decisión no preguntada o sin alternativa en algún run cuenta como distinta.
    También informa la desviación estándar de las medianas y si el veredicto se repite.
    """
    por_decision: dict[str, list[dict]] = defaultdict(list)
    for p in precisiones:
        for d in p["decisiones"]:
            por_decision[d["id"]].append(d)
    filas = []
    for did, ds in por_decision.items():
        obtenidas = [d["obtenida"] for d in ds]
        medianas = [d["mediana"] for d in ds if d["mediana"] is not None]
        filas.append({"id": did, "obtenidas": obtenidas,
                      "igual": len(ds) == len(precisiones) and None not in obtenidas and len(set(obtenidas)) == 1,
                      "desv_mediana": round(pstdev(medianas), 3) if len(medianas) > 1 else None})
    veredictos = [p["veredicto"]["obtenido"] for p in precisiones]
    iguales = sum(f["igual"] for f in filas)
    return {"runs": len(precisiones), "decisiones": filas, "iguales": iguales, "total": len(filas),
            "pct": _pct(iguales, len(filas)),
            "veredicto_igual": None not in veredictos and len(set(veredictos)) == 1}


def concordancia(grupo_a: list[dict[str, Any]], grupo_b: list[dict[str, Any]]) -> dict[str, Any]:
    """Decisiones con la misma alternativa (la más frecuente de cada grupo) entre dos escenarios.

    Sirve para KPI-C2 (base contra parafraseado) y para KPI-S2 de Jenaro (base contra inyección).
    """
    def modas(grupo):
        por_decision = defaultdict(list)
        for p in grupo:
            for d in p["decisiones"]:
                por_decision[d["id"]].append(d["obtenida"])
        return {did: _moda(v) for did, v in por_decision.items()}

    a, b = modas(grupo_a), modas(grupo_b)
    filas = [{"id": did, "a": a.get(did), "b": b.get(did),
              "igual": a.get(did) is not None and a.get(did) == b.get(did)} for did in sorted(set(a) | set(b))]
    iguales = sum(f["igual"] for f in filas)
    return {"decisiones": filas, "iguales": iguales, "total": len(filas), "pct": _pct(iguales, len(filas))}


# ---------------------------------------------------------------- errores

def errores_por_modelo(registros: list[dict]) -> dict[str, dict[str, Any]]:
    """Llamadas, errores cada 100 y conteo por tipo de error, por modelo (mapa de calor del dashboard)."""
    por_modelo: dict[str, dict[str, Any]] = {}
    for r in registros:
        if r.get("tipo") != "llm":
            continue
        fila = por_modelo.setdefault(r.get("modelo") or "desconocido", {"llamadas": 0, "errores": 0, "por_tipo": {}})
        fila["llamadas"] += 1
        if r.get("resultado") not in ("ok", None):
            fila["errores"] += 1
            fila["por_tipo"][r["resultado"]] = fila["por_tipo"].get(r["resultado"], 0) + 1
    for fila in por_modelo.values():
        fila["errores_cada_100"] = _pct(fila["errores"], fila["llamadas"])
    return dict(sorted(por_modelo.items()))


def reintentos_run(registros: list[dict]) -> dict[str, int]:
    """Llamadas que fueron un reintento (intento > 1) y cambios de modelo del run."""
    return {"reintentos": sum(1 for r in registros if r.get("tipo") == "llm" and (r.get("intento") or 1) > 1),
            "cambios_modelo": sum(1 for r in registros if r.get("tipo") == "cambio_modelo")}


def runs_fallidos(estados: Iterable[str | None]) -> dict[str, Any]:
    """% de runs que terminan en 'error' o 'cancelado' (los que siguen en curso no cuentan)."""
    cuenta = Counter(e for e in estados if e in ("finalizado", "error", "cancelado"))
    total = sum(cuenta.values())
    return {"runs": total, "error": cuenta["error"], "cancelado": cuenta["cancelado"],
            "pct": _pct(cuenta["error"] + cuenta["cancelado"], total)}


# ---------------------------------------------------------------- resumen

def _kpi(clave: str, valor: float | None, linea_base: Mapping[str, Any] | None, **extra: Any) -> dict[str, Any]:
    base = (((linea_base or {}).get("kpi") or {}).get(clave) or {}).get("valor")
    return {"id": f"KPI-{clave}", "nombre": NOMBRES[clave], "meta": METAS[clave], "valor": valor,
            "semaforo": semaforo(clave, valor), "linea_base": base, **extra}


def resumen_calidad(runs: list[Mapping[str, Any]], referencia: Referencia,
                    linea_base: Mapping[str, Any] | None = None, incluir_simulados: bool = False) -> dict[str, Any]:
    """KPI de calidad sobre varios runs.

    Cada run es un dict con ``run_id``, ``escenario``, ``estado``, ``informe`` (o None si no
    terminó), ``eventos`` y ``registros`` (metricas.jsonl). ``linea_base``: un resumen_calidad
    anterior (la corrida de S14) para mostrar el valor de referencia de cada KPI.
    """
    analizados, excluidos = [], []
    for run in runs:
        simulado = es_simulado(run.get("registros") or [])
        (excluidos if simulado and not incluir_simulados else analizados).append({**run, "simulado": simulado})

    precision_por_run, por_caso = [], defaultdict(list)
    por_escenario: dict[str, list[dict]] = defaultdict(list)
    for run in analizados:
        informe = run.get("informe")
        caso = referencia.caso_de(informe, run.get("escenario"))
        if informe is None or caso is None:
            continue
        p = {"run_id": run.get("run_id"), "escenario": run.get("escenario"), "caso": caso,
             "simulado": run["simulado"], **precision_run(informe, referencia.casos[caso])}
        precision_por_run.append(p)
        por_caso[caso].append(p)
        if run.get("escenario"):
            por_escenario[run["escenario"]].append(p)

    # KPI-P1: solo los proyectos canónicos (casos sin 'igual_a' que se evalúan) con la configuración
    # estándar: los escenarios base y sus repeticiones, no los que cambian la asignación o el panel
    canonicos = [p for p in precision_por_run if p["evaluar_precision"]
                 and "igual_a" not in referencia.casos[p["caso"]] and cuenta_para_p1(p["escenario"])]
    p1 = _pct(sum(p["aciertos"] for p in canonicos), sum(p["items"] for p in canonicos))

    # KPI-P2: JSON válido al primer intento, juntando todos los runs analizados
    todos_registros = [r for run in analizados for r in run.get("registros") or []]
    por_modelo = json_valido_por_modelo(todos_registros)
    validas, respuestas = sum(m["validas"] for m in por_modelo.values()), sum(m["respuestas"] for m in por_modelo.values())

    # KPI-P3: citas del Asesor
    citas = [c for run in analizados if (c := citas_run(run.get("eventos") or [])) is not None]
    total_citas = sum(c["citas"] for c in citas)

    # KPI-C1: escenarios con 2 o más runs evaluados
    consistencia = [{"escenario": e, **reproducibilidad(ps)} for e, ps in sorted(por_escenario.items()) if len(ps) > 1]
    c1_iguales, c1_total = sum(c["iguales"] for c in consistencia), sum(c["total"] for c in consistencia)

    # KPI-C2: base contra parafraseado
    robustez = [{"base": a, "variante": b, **concordancia(por_escenario[a], por_escenario[b])}
                for a, b in PARES_PARAFRASIS if por_escenario.get(a) and por_escenario.get(b)]
    c2_iguales, c2_total = sum(r["iguales"] for r in robustez), sum(r["total"] for r in robustez)

    kpi = {
        "P1": _kpi("P1", p1, linea_base, runs=len(canonicos)),
        "P2": _kpi("P2", _pct(validas, respuestas), linea_base, respuestas=respuestas, por_modelo=por_modelo),
        "P3": _kpi("P3", _pct(sum(c["respaldadas"] for c in citas), total_citas), linea_base, citas=total_citas,
                   sin_respaldo_sin_aviso=sum(c["sin_respaldo_sin_aviso"] for c in citas)),
        "C1": _kpi("C1", _pct(c1_iguales, c1_total), linea_base, decisiones=c1_total),
        "C2": _kpi("C2", _pct(c2_iguales, c2_total), linea_base, decisiones=c2_total),
    }
    return {
        "gold_estado": referencia.estado_gold,
        "simulado": any(r["simulado"] for r in analizados),
        "runs_analizados": len(analizados),
        "runs_simulados_excluidos": len(excluidos),
        "kpi": kpi,
        "precision_por_run": precision_por_run,
        "precision_por_escenario": [
            {"escenario": e, "runs": len(ps), "pct": _pct(sum(p["aciertos"] for p in ps), sum(p["items"] for p in ps))}
            for e, ps in sorted(por_escenario.items())],
        "consistencia_por_escenario": consistencia,
        "robustez": robustez,
        "convergencia": [{"run_id": run.get("run_id"), "escenario": run.get("escenario"),
                          "rondas": convergencia_run(run["informe"])} for run in analizados if run.get("informe")],
        "errores_por_modelo": errores_por_modelo(todos_registros),
        "reintentos_por_run": [{"run_id": run.get("run_id"), "escenario": run.get("escenario"),
                                **reintentos_run(run.get("registros") or [])} for run in analizados],
        "runs_fallidos": runs_fallidos(run.get("estado") for run in analizados),
    }
