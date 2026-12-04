"""KPI de operación del Panel Delphi: errores, latencia y recursos (plan EP3 §1.1, Juan).

Funciones puras, sin LLM ni red: reciben los registros de ``metricas.jsonl`` (observabilidad.py),
los eventos de ``eventos.jsonl`` y el estado de cada run, y devuelven los KPI con su semáforo.

  E1  errores del LLM cada 100 llamadas           E2  % de análisis completados
  L1  latencia p95 por llamada de experto (s)     L2  duración total del análisis (min)
  L3  % del tiempo perdido en backoff             R1  tokens por análisis
  R2  llamadas al LLM por análisis                R3  memoria pico del backend (MB)

Los KPI de calidad (precisión y consistencia, P y C) los calcula metricas.py (Pamela).
Además se informan, sin semáforo, la duración por fase, el experto más lento de cada ronda,
el pico de tokens por minuto por modelo (R4, en % si se conoce el límite) y el costo
equivalente en USD si se conocen los precios.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from datetime import datetime
from statistics import fmean
from typing import Any

# KPI -> (límite verde, límite ámbar, sentido). "menor": más bajo es mejor.
UMBRALES: dict[str, tuple[float, float, str]] = {
    "E1": (5, 15, "menor"),
    "E2": (95, 80, "mayor"),
    "L1": (30, 60, "menor"),
    "L2": (6, 10, "menor"),
    "L3": (10, 25, "menor"),
    "R2": (50, 65, "menor"),
    "R3": (1024, 2048, "menor"),
}
NOMBRES = {
    "E1": "Errores del LLM cada 100 llamadas", "E2": "Análisis completados (%)",
    "L1": "Latencia p95 por llamada de experto (s)", "L2": "Duración total del análisis (min)",
    "L3": "Tiempo perdido en esperas (%)", "R1": "Tokens por análisis",
    "R2": "Llamadas al LLM por análisis", "R3": "Memoria pico del backend (MB)",
}
META_R1 = -20.0          # % de cambio respecto de la línea base
METAS = {                # texto de la meta al cierre de S16 (plan §1.1), para informes y dashboard
    "E1": "≤ 5", "E2": "≥ 95 %", "L1": "≤ 30 s en cada modelo", "L2": "≤ 6 min", "L3": "≤ 10 %",
    "R1": "−20 % respecto de la línea base", "R2": "≤ 50", "R3": "≤ 1024 MB",
}


def semaforo(kpi: str, valor: float | None) -> str | None:
    """'verde', 'ambar' o 'rojo' según los umbrales del plan; None si no hay valor o umbral."""
    if valor is None or kpi not in UMBRALES:
        return None
    verde, ambar, sentido = UMBRALES[kpi]
    if sentido == "menor":
        return "verde" if valor <= verde else "ambar" if valor <= ambar else "rojo"
    return "verde" if valor >= verde else "ambar" if valor >= ambar else "rojo"


def semaforo_r1(cambio_pct: float | None) -> str | None:
    """R1 se mide contra la línea base: verde si bajó al menos 20 %, ámbar si bajó algo."""
    if cambio_pct is None:
        return None
    return "verde" if cambio_pct <= META_R1 else "ambar" if cambio_pct < 0 else "rojo"


def percentil(valores: Iterable[float], p: float) -> float | None:
    """Percentil con interpolación lineal (como numpy por defecto)."""
    datos = sorted(valores)
    if not datos:
        return None
    k = (len(datos) - 1) * p / 100
    piso = int(k)
    techo = min(piso + 1, len(datos) - 1)
    return datos[piso] + (datos[techo] - datos[piso]) * (k - piso)


def _fecha(texto: str | None) -> datetime | None:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(str(texto).replace("Z", "+00:00"))
    except ValueError:
        return None


def _redondear(valor: float | None, decimales: int = 2) -> float | None:
    return None if valor is None else round(valor, decimales)


def _llm(registros: list[dict]) -> list[dict]:
    return [r for r in registros if r.get("tipo") == "llm"]


def _es_error(r: dict) -> bool:
    return r.get("resultado") not in ("ok", None)


def _tokens(r: dict) -> int:
    return int(r.get("tokens_entrada") or 0) + int(r.get("tokens_salida") or 0)


def _costo(registros: list[dict], precios: Mapping[str, Mapping[str, float]]) -> float | None:
    """USD equivalentes con los precios por millón de tokens de cada modelo (si se conocen todos)."""
    total, conocido = 0.0, False
    for r in _llm(registros):
        precio = precios.get(r.get("modelo") or "")
        if not precio:
            continue
        conocido = True
        total += (int(r.get("tokens_entrada") or 0) * precio.get("usd_millon_entrada", 0)
                  + int(r.get("tokens_salida") or 0) * precio.get("usd_millon_salida", 0)) / 1e6
    return round(total, 4) if conocido else None


def tpm_pico(registros: list[dict]) -> dict[str, int]:
    """Máximo de tokens enviados a cada modelo dentro de una ventana de 60 s (R4)."""
    por_modelo: dict[str, list[tuple[datetime, int]]] = defaultdict(list)
    for r in _llm(registros):
        momento = _fecha(r.get("inicio"))
        if momento is not None and r.get("modelo"):
            por_modelo[r["modelo"]].append((momento, _tokens(r)))
    picos = {}
    for modelo, puntos in por_modelo.items():
        puntos.sort()
        pico, inicio, suma = 0, 0, 0
        for fin, (momento, tokens) in enumerate(puntos):
            suma += tokens
            while (momento - puntos[inicio][0]).total_seconds() >= 60:
                suma -= puntos[inicio][1]
                inicio += 1
            pico = max(pico, suma)
        picos[modelo] = pico
    return picos


def tiempo_en_espera_s(registros: list[dict]) -> tuple[float, float]:
    """(tiempo de reloj con al menos una espera en curso, suma de todas las esperas), en segundos.

    Con los expertos en paralelo varias esperas ocurren a la vez: sumarlas puede superar la duración
    del run. KPI-L3 usa la unión de los intervalos; la suma se informa aparte.
    """
    intervalos, suma, sin_hora = [], 0.0, 0.0
    for r in registros:
        if r.get("tipo") != "espera":
            continue
        segundos = (r.get("espera_backoff_ms") or 0) / 1000
        suma += segundos
        inicio = _fecha(r.get("inicio"))
        if inicio is None:                       # sin hora no se puede solapar: cuenta entera
            sin_hora += segundos
        else:
            intervalos.append((inicio.timestamp(), inicio.timestamp() + segundos))
    union, fin_actual = sin_hora, None
    for inicio, fin in sorted(intervalos):
        if fin_actual is None or inicio > fin_actual:
            union += fin - inicio
            fin_actual = fin
        elif fin > fin_actual:
            union += fin - fin_actual
            fin_actual = fin
    return union, suma


def duracion_s(eventos: list[dict]) -> float | None:
    """De run_iniciado a run_finalizado, según eventos.jsonl. None si el run no terminó bien."""
    inicio = next((_fecha(e.get("timestamp")) for e in eventos if e.get("tipo") == "run_iniciado"), None)
    fin = next((_fecha(e.get("timestamp")) for e in eventos if e.get("tipo") == "run_finalizado"), None)
    if inicio is None or fin is None:
        return None
    return (fin - inicio).total_seconds()


def experto_mas_lento(registros: list[dict]) -> dict[int, dict[str, Any]]:
    """Por ronda, la delegación más lenta: es la que fija la duración de la ronda en paralelo."""
    lentos: dict[int, dict[str, Any]] = {}
    for r in registros:
        if r.get("tipo") == "fase" and str(r.get("nombre", "")).startswith("delegacion.") and r.get("ronda"):
            ronda, latencia = int(r["ronda"]), r.get("latencia_ms") or 0
            if ronda not in lentos or latencia > lentos[ronda]["latencia_s"] * 1000:
                lentos[ronda] = {"experto": r["nombre"].removeprefix("delegacion."),
                                 "latencia_s": round(latencia / 1000, 2)}
    return dict(sorted(lentos.items()))


def resumen_run(registros: list[dict], eventos: list[dict] | None = None, estado: Mapping[str, Any] | None = None,
                precios: Mapping[str, Mapping[str, float]] | None = None) -> dict[str, Any]:
    """KPI de un run."""
    eventos = eventos or []
    meta = next((r.get("meta", {}) for r in registros if r.get("tipo") == "meta"), {})
    llm = _llm(registros)
    errores = sum(1 for r in llm if _es_error(r))
    expertos_ok = [r["latencia_ms"] / 1000 for r in llm
                   if str(r.get("nombre", "")).startswith("experto.") and not _es_error(r) and r.get("latencia_ms") is not None]
    duracion = duracion_s(eventos)
    backoff_s, espera_acumulada_s = tiempo_en_espera_s(registros)
    rss = [r["rss_mb"] for r in registros if r.get("rss_mb") is not None]
    cpu = [r["cpu_pct"] for r in registros if r.get("tipo") == "recurso" and r.get("cpu_pct") is not None]
    validaciones = [r for r in registros if r.get("tipo") == "validacion" and str(r.get("nombre", "")).startswith("experto.")]
    primeras = [r for r in validaciones if (r.get("intento") or 1) == 1]
    fases = {r["nombre"]: round((r.get("latencia_ms") or 0) / 1000, 2) for r in registros
             if r.get("tipo") == "fase" and (r.get("nombre") in ("run", "asesor", "cuestionario", "informe")
                                             or str(r.get("nombre", "")).startswith("ronda_"))}
    errores_por_tipo: dict[str, int] = defaultdict(int)
    for r in llm:
        if _es_error(r):
            errores_por_tipo[r["resultado"]] += 1
    escenario = next((r.get("escenario") for r in registros if r.get("escenario")), None)
    return {
        "run_id": (estado or {}).get("run_id") or next((r.get("run_id") for r in registros), None),
        "escenario": escenario,
        "estado": (estado or {}).get("estado"),
        "simulado": bool(llm) and all(r.get("proveedor") == "simulado" for r in llm) or bool(meta.get("simulado")),
        "meta": meta,
        "llamadas": len(llm),
        "errores": errores,
        "errores_por_tipo": dict(errores_por_tipo),
        "cambios_modelo": sum(1 for r in registros if r.get("tipo") == "cambio_modelo"),
        "tokens_entrada": sum(int(r.get("tokens_entrada") or 0) for r in llm),
        "tokens_salida": sum(int(r.get("tokens_salida") or 0) for r in llm),
        "tokens_estimados": any(r.get("tokens_estimados") for r in llm),
        "duracion_s": _redondear(duracion, 1),
        "backoff_s": round(backoff_s, 1),                       # unión de las esperas (KPI-L3)
        "espera_acumulada_s": round(espera_acumulada_s, 1),     # suma de las esperas de todos los hilos
        "fases_s": fases,
        "experto_mas_lento": experto_mas_lento(registros),
        "latencia_experto_s": {"p50": _redondear(percentil(expertos_ok, 50)), "p95": _redondear(percentil(expertos_ok, 95)),
                               "max": _redondear(max(expertos_ok, default=None))},
        "rss_pico_mb": max(rss, default=None),
        "cpu_media_pct": _redondear(fmean(cpu), 1) if cpu else None,
        "json_valido_primer_intento_pct": _redondear(100 * sum(1 for r in primeras if r.get("resultado") == "ok")
                                                     / len(primeras), 1) if primeras else None,
        "tpm_pico": tpm_pico(registros),
        "costo_usd": _costo(registros, precios or {}),
    }


def _kpi(clave: str, valor: float | None, base: Mapping[str, Any] | None = None, **extra: Any) -> dict[str, Any]:
    valor = _redondear(valor)
    datos = {"id": f"KPI-{clave}", "nombre": NOMBRES[clave], "valor": valor, "semaforo": semaforo(clave, valor),
             "linea_base": None, **extra}
    if base:
        datos["linea_base"] = (base.get("kpi", {}).get(clave) or {}).get("valor")
    return datos


def resumen_global(runs: list[dict[str, Any]], registros_por_run: Mapping[str, list[dict]],
                   linea_base: Mapping[str, Any] | None = None,
                   limites_tpm: Mapping[str, int] | None = None,
                   proveedores: Mapping[str, str] | None = None) -> dict[str, Any]:
    """KPI agregados sobre varios runs (resúmenes de ``resumen_run``), con su semáforo.

    ``linea_base``: un resumen_global anterior (la corrida de S14), para comparar y para R1.
    ``limites_tpm``: tokens por minuto permitidos por modelo, para expresar R4 en %.
    """
    todos = [r for registros in registros_por_run.values() for r in registros]
    llm = _llm(todos)
    expertos_ok = [r for r in llm if str(r.get("nombre", "")).startswith("experto.") and not _es_error(r)
                   and r.get("latencia_ms") is not None]
    completos = [r for r in runs if r.get("duracion_s") is not None]
    lanzados = [r for r in runs if r.get("estado") != "cancelado"]

    # L1: el peor modelo manda en el semáforo (la meta es "≤ 30 s en cada modelo")
    por_modelo: dict[str, list[float]] = defaultdict(list)
    for r in expertos_ok:
        por_modelo[r["modelo"]].append(r["latencia_ms"] / 1000)
    p95_por_modelo = {m: percentil(v, 95) for m, v in por_modelo.items()}
    peor = max(p95_por_modelo.items(), key=lambda kv: kv[1], default=(None, None))

    duracion_total = sum(r["duracion_s"] for r in completos)
    tokens_por_run = [r["tokens_entrada"] + r["tokens_salida"] for r in completos]
    r1 = fmean(tokens_por_run) if tokens_por_run else None
    base_r1 = ((linea_base or {}).get("kpi", {}).get("R1") or {}).get("valor")
    cambio_r1 = round(100 * (r1 - base_r1) / base_r1, 1) if r1 is not None and base_r1 else None

    kpi = {
        "E1": _kpi("E1", 100 * sum(1 for r in llm if _es_error(r)) / len(llm) if llm else None, linea_base,
                   llamadas=len(llm)),
        "E2": _kpi("E2", 100 * sum(1 for r in lanzados if r.get("estado") == "finalizado") / len(lanzados)
                   if lanzados else None, linea_base, runs=len(lanzados)),
        "L1": _kpi("L1", peor[1], linea_base, modelo=peor[0],
                   por_modelo={m: _redondear(v) for m, v in sorted(p95_por_modelo.items())}),
        "L2": _kpi("L2", fmean(r["duracion_s"] for r in completos) / 60 if completos else None, linea_base,
                   maximo=_redondear(max((r["duracion_s"] for r in completos), default=0) / 60) if completos else None),
        "L3": _kpi("L3", 100 * sum(r["backoff_s"] for r in completos) / duracion_total if duracion_total else None,
                   linea_base),
        "R1": {**_kpi("R1", r1, linea_base), "cambio_pct": cambio_r1, "semaforo": semaforo_r1(cambio_r1),
               "estimado": any(r.get("tokens_estimados") for r in completos)},
        "R2": _kpi("R2", fmean(r["llamadas"] for r in completos) if completos else None, linea_base),
        "R3": _kpi("R3", max((r["rss_pico_mb"] for r in runs if r.get("rss_pico_mb") is not None), default=None),
                   linea_base),
    }

    modelos = []
    picos = tpm_pico(todos)
    for modelo in sorted({r["modelo"] for r in llm if r.get("modelo")}):
        propias = [r for r in llm if r.get("modelo") == modelo]
        lat = [r["latencia_ms"] / 1000 for r in propias if not _es_error(r) and r.get("latencia_ms") is not None]
        limite = (limites_tpm or {}).get(modelo)
        modelos.append({
            "modelo": modelo,
            "proveedor": next((r.get("proveedor") for r in propias if r.get("proveedor")), None)
                         or (proveedores or {}).get(modelo),
            "llamadas": len(propias),
            "errores": sum(1 for r in propias if _es_error(r)),
            "errores_cada_100": _redondear(100 * sum(1 for r in propias if _es_error(r)) / len(propias)),
            "p50_s": _redondear(percentil(lat, 50)), "p95_s": _redondear(percentil(lat, 95)),
            "max_s": _redondear(max(lat, default=None)),
            "tokens_entrada": sum(int(r.get("tokens_entrada") or 0) for r in propias),
            "tokens_salida": sum(int(r.get("tokens_salida") or 0) for r in propias),
            "tpm_pico": picos.get(modelo),
            "tpm_pct_limite": _redondear(100 * picos.get(modelo, 0) / limite, 1) if limite else None,
        })

    escenarios = []
    for escenario in sorted({r.get("escenario") or "sin_escenario" for r in runs}):
        propios = [r for r in runs if (r.get("escenario") or "sin_escenario") == escenario]
        terminados = [r for r in propios if r.get("duracion_s") is not None]
        llamadas = sum(r["llamadas"] for r in propios)
        escenarios.append({
            "escenario": escenario, "runs": len(propios), "finalizados": len(terminados),
            "duracion_media_min": _redondear(fmean(r["duracion_s"] for r in terminados) / 60) if terminados else None,
            "tokens_medios": round(fmean(r["tokens_entrada"] + r["tokens_salida"] for r in terminados)) if terminados else None,
            "errores_cada_100": _redondear(100 * sum(r["errores"] for r in propios) / llamadas) if llamadas else None,
            "backoff_medio_s": _redondear(fmean(r["backoff_s"] for r in terminados), 1) if terminados else None,
        })

    return {
        "simulado": any(r.get("simulado") for r in runs),
        "tokens_estimados": any(r.get("tokens_estimados") for r in runs),
        "runs_analizados": len(runs),
        "kpi": kpi,
        "por_modelo": modelos,
        "por_escenario": escenarios,
        "runs": runs,
    }
