"""Corre la matriz de escenarios contra la API y consolida los KPI de operación (plan EP3 §5, Juan).

Cada run se lanza con su etiqueta de escenario (POST /runs?escenario=...), se espera a que
termine y al final se piden GET /metricas/resumen (operación) y GET /metricas/calidad (precisión
y consistencia frente al gold) de esos runs. Escribe en ``--salida``:

  resumen.json   KPI de operación con semáforo, por modelo, por escenario y por run, y en la clave
                 "calidad" los KPI de calidad (lo que lee el dashboard)
  resumen.md     tablas de KPI listas para el informe, con aviso si los datos son simulados
  kpi.csv (operación y calidad), modelos.csv, escenarios.csv, runs.csv
  ejecuciones.json  qué se lanzó, con qué configuración y cómo terminó

Uso, con la API ya iniciada (en otra terminal):

    python -m scripts.correr_escenarios                                   # toda la matriz
    python -m scripts.correr_escenarios --solo clinica_base erp_base      # algunos escenarios
    python -m scripts.correr_escenarios --salida outputs/observabilidad/s14 --guardar-linea-base

``--guardar-linea-base`` copia el resumen a outputs/observabilidad/linea_base.json: desde ahí la
API compara cada KPI, de operación y de calidad, con la corrida de referencia (S14). La línea base
se corre con DELPHI_RECORTAR_RONDA_K=false (queda registrado en el "meta" de cada run). No sobrescribe una línea base existente
salvo con ``--forzar``. Tampoco la guarda si el gold (data/evaluacion/gold.json) no está «validado»:
la reunión gold (docs/observabilidad/reunion_gold.md) va ANTES de la línea base, y mientras el gold
esté en borrador KPI-P1 no se muestra, para que nadie ajuste el gold después de ver el resultado.
``--recalcular-calidad <carpeta>`` vuelve a pedir la calidad de los runs de una corrida ya hecha
(por ejemplo, con el gold recién validado) sin repetir los análisis. El paralelismo (DELPHI_PARALELO) es del servidor: para comparar 1 contra
5, reiniciar la API con otro valor y correr el script de nuevo con otra ``--salida``.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
import sys
from typing import Any

RAIZ = Path(__file__).resolve().parents[1]
if str(RAIZ) not in sys.path:          # ejecutado por ruta: el paquete backend/ está en la raíz
    sys.path.insert(0, str(RAIZ))
MATRIZ = RAIZ / "data" / "escenarios" / "matriz.json"
LINEA_BASE = RAIZ / "outputs" / "observabilidad" / "linea_base.json"
TERMINALES = {"finalizado", "error", "cancelado"}
OCULTO = "oculto hasta validar el gold"
EMOJI = {"verde": "🟢", "ambar": "🟡", "rojo": "🔴", None: "—"}


def ruta_gold() -> Path:
    return Path(os.getenv("DELPHI_GOLD") or RAIZ / "data" / "evaluacion" / "gold.json")


def estado_gold(ruta: Path | None = None) -> tuple[str, str | None]:
    """Estado declarado en el gold y la huella SHA-256 del archivo (para saber con qué gold se midió)."""
    ruta = ruta or ruta_gold()
    try:
        crudo = ruta.read_bytes()
        return str(json.loads(crudo).get("estado", "desconocido")), hashlib.sha256(crudo).hexdigest()
    except (OSError, ValueError):
        return "desconocido", None


def _p1_oculto(calidad: dict[str, Any], kpi: dict[str, Any]) -> bool:
    return kpi.get("id") == "KPI-P1" and calidad.get("gold_estado") != "validado"


def cargar_matriz(ruta: Path = MATRIZ) -> dict[str, Any]:
    matriz = json.loads(Path(ruta).read_text(encoding="utf-8"))
    nombres = [e["escenario"] for e in matriz["escenarios"]]
    if len(nombres) != len(set(nombres)):
        raise ValueError("La matriz tiene escenarios repetidos.")
    return matriz


def seleccionar(matriz: dict[str, Any], solo: list[str] | None) -> list[dict[str, Any]]:
    if not solo:
        return list(matriz["escenarios"])
    conocidos = {e["escenario"]: e for e in matriz["escenarios"]}
    desconocidos = [s for s in solo if s not in conocidos]
    if desconocidos:
        raise ValueError(f"Escenarios desconocidos: {', '.join(desconocidos)}.")
    return [conocidos[s] for s in solo]


def _ok(respuesta: Any) -> Any:
    if respuesta.status_code >= 400:
        raise RuntimeError(f"{respuesta.request.method} {respuesta.request.url}: {respuesta.status_code} {respuesta.text[:300]}")
    return respuesta.json()


def preparar_config(cliente: Any, entrada: dict[str, Any], config_base: dict[str, Any],
                    raiz: Path = RAIZ) -> dict[str, Any] | None:
    """ConfigRun del escenario, o None si su proyecto todavía no existe (variantes pendientes)."""
    ruta = raiz / entrada["proyecto"]
    if not ruta.exists():
        return None
    proyecto = _ok(cliente.post("/proyectos/parsear", json=ruta.read_text(encoding="utf-8")))
    if entrada.get("panel", "nucleo") == "sugerido":
        panel = [s["id"] for s in _ok(cliente.post("/panel/sugerir", json=proyecto))][:7]
    else:
        from backend.delphi.experts import NUCLEO
        panel = list(NUCLEO)
    return {**config_base, **entrada.get("config", {}), "proyecto": proyecto, "expertos": panel}


def esperar_run(cliente: Any, run_id: str, timeout: float, intervalo: float,
                reloj: Callable[[], float] = time.monotonic, dormir: Callable[[float], None] = time.sleep) -> str:
    """Estado final del run; si se pasa del tiempo, pide cancelarlo y devuelve "timeout"."""
    limite = reloj() + timeout
    while True:
        estado = _ok(cliente.get(f"/runs/{run_id}"))["estado"]
        if estado in TERMINALES:
            return estado
        if reloj() >= limite:
            cliente.post(f"/runs/{run_id}/cancelar")
            return "timeout"
        dormir(intervalo)


def correr(cliente: Any, entradas: list[dict[str, Any]], config_base: dict[str, Any], *, raiz: Path = RAIZ,
           timeout: float = 1800, intervalo: float = 2, informar: Callable[[str], None] = print,
           dormir: Callable[[float], None] = time.sleep) -> list[dict[str, Any]]:
    """Lanza cada escenario las veces que pide la matriz, de a un run a la vez."""
    ejecuciones = []
    for entrada in entradas:
        config = preparar_config(cliente, entrada, config_base, raiz)
        if config is None:
            informar(f"· {entrada['escenario']}: omitido, falta {entrada['proyecto']}")
            ejecuciones.append({"escenario": entrada["escenario"], "estado": "omitido",
                                "motivo": f"falta {entrada['proyecto']}"})
            continue
        for repeticion in range(1, int(entrada.get("repeticiones", 1)) + 1):
            inicio = time.monotonic()
            run_id = _ok(cliente.post("/runs", params={"escenario": entrada["escenario"]}, json=config))["run_id"]
            estado = esperar_run(cliente, run_id, timeout, intervalo, dormir=dormir)
            informar(f"· {entrada['escenario']} #{repeticion}: {estado} ({time.monotonic() - inicio:.0f} s, {run_id})")
            ejecuciones.append({"escenario": entrada["escenario"], "repeticion": repeticion, "run_id": run_id,
                                "estado": estado, "config": {k: v for k, v in config.items() if k != "proyecto"},
                                "proyecto": entrada["proyecto"]})
    return ejecuciones


def consolidar(cliente: Any, ejecuciones: list[dict[str, Any]]) -> dict[str, Any]:
    """KPI de operación de los runs lanzados, con los de calidad en la clave "calidad".

    Si la corrida es simulada, la calidad se calcula igual (para probar el flujo), pero el
    resumen lo advierte: con LLM falsos no dice nada de los modelos.
    """
    ids = ",".join(e["run_id"] for e in ejecuciones if e.get("run_id"))
    if not ids:
        raise RuntimeError("No se ejecutó ningún escenario.")
    resumen = _ok(cliente.get("/metricas/resumen", params={"runs": ids}))
    resumen["calidad"] = calidad_de(cliente, ids, bool(resumen.get("simulado")))
    return resumen


def calidad_de(cliente: Any, ids: str, simulado: bool) -> dict[str, Any]:
    """KPI de calidad de esos runs, con la huella del gold con que se calcularon."""
    calidad = _ok(cliente.get("/metricas/calidad", params={"runs": ids, "incluir_simulados": "true" if simulado else "false"}))
    calidad["gold_sha256"] = estado_gold()[1]
    return calidad


def _csv(ruta: Path, filas: list[dict[str, Any]]) -> None:
    columnas = list(dict.fromkeys(k for fila in filas for k in fila))
    with open(ruta, "w", encoding="utf-8", newline="") as archivo:
        escritor = csv.DictWriter(archivo, fieldnames=columnas)
        escritor.writeheader()
        for fila in filas:
            escritor.writerow({k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                               for k, v in fila.items()})


def informe_md(resumen: dict[str, Any], ejecuciones: list[dict[str, Any]]) -> str:
    from backend.delphi.kpi_operacion import METAS
    lineas = ["# KPI de operación: corrida de escenarios", "",
              f"Generado: {resumen.get('generado', datetime.now().isoformat())} · runs analizados: "
              f"{resumen['runs_analizados']}", ""]
    if resumen.get("simulado"):
        lineas += ["> ⚠️ **DATOS SIMULADOS.** Incluye runs con LLM falsos (DELPHI_SIMULADO=true): sirven para validar "
                   "la telemetría y el dashboard, no para sacar conclusiones sobre los modelos.", ""]
    if resumen.get("tokens_estimados"):
        lineas += ["> Algunos tokens son **estimados** (4 caracteres por token) porque el proveedor no informó el uso.", ""]
    lineas += ["| KPI | Indicador | Valor | Meta (S16) | Semáforo | Línea base |", "|---|---|---:|---|:---:|---:|"]
    for clave, kpi in resumen["kpi"].items():
        valor = "—" if kpi["valor"] is None else kpi["valor"]
        base = "—" if kpi.get("linea_base") is None else kpi["linea_base"]
        extra = f" ({kpi['cambio_pct']:+.1f} %)" if clave == "R1" and kpi.get("cambio_pct") is not None else ""
        lineas.append(f"| {kpi['id']} | {kpi['nombre']} | {valor}{extra} | {METAS.get(clave, '')} | "
                      f"{EMOJI[kpi['semaforo']]} | {base} |")
    calidad = resumen.get("calidad") or {}
    if calidad:
        lineas += ["", "## KPI de calidad", ""]
        if calidad.get("gold_estado") != "validado":
            lineas += [f"> Gold en estado **{calidad.get('gold_estado', 'desconocido')}**: falta validarlo entre los tres.", ""]
        lineas += [f"Runs evaluados: {calidad.get('runs_analizados', 0)} (simulados excluidos: "
                   f"{calidad.get('runs_simulados_excluidos', 0)}).", "",
                   "| KPI | Indicador | Valor | Meta (S16) | Semáforo | Línea base |", "|---|---|---:|---|:---:|---:|"]
        for kpi in (calidad.get("kpi") or {}).values():
            valor = OCULTO if _p1_oculto(calidad, kpi) else "—" if kpi["valor"] is None else kpi["valor"]
            base = "—" if kpi.get("linea_base") is None else kpi["linea_base"]
            lineas.append(f"| {kpi['id']} | {kpi['nombre']} | {valor} | {kpi.get('meta', '')} | "
                          f"{EMOJI[kpi['semaforo']]} | {base} |")
    seguridad = resumen.get("seguridad") or {}
    if seguridad:
        lineas += ["", "## KPI de seguridad", "", "| KPI | Indicador | Valor | Meta (S16) | Semáforo | Línea base |",
                   "|---|---|---:|---|:---:|---:|"]
        for kpi in seguridad.values():
            valor = "—" if kpi["valor"] is None else kpi["valor"]
            base = "—" if kpi.get("linea_base") is None else kpi["linea_base"]
            lineas.append(f"| {kpi['id']} | {kpi['nombre']} | {valor} | {kpi['meta']} | {EMOJI[kpi['semaforo']]} | {base} |")
    lineas += ["", "## Por modelo", "", "| Modelo | Proveedor | Llamadas | Errores c/100 | p50 (s) | p95 (s) | Tokens | TPM pico |",
               "|---|---|---:|---:|---:|---:|---:|---:|"]
    for m in resumen["por_modelo"]:
        lineas.append(f"| {m['modelo']} | {m['proveedor'] or '—'} | {m['llamadas']} | {m['errores_cada_100']} | "
                      f"{m['p50_s']} | {m['p95_s']} | {m['tokens_entrada'] + m['tokens_salida']} | {m['tpm_pico']} |")
    lineas += ["", "## Por escenario", "", "| Escenario | Runs | Finalizados | Duración media (min) | Tokens medios | Errores c/100 |",
               "|---|---:|---:|---:|---:|---:|"]
    for e in resumen["por_escenario"]:
        lineas.append(f"| {e['escenario']} | {e['runs']} | {e['finalizados']} | {e['duracion_media_min']} | "
                      f"{e['tokens_medios']} | {e['errores_cada_100']} |")
    omitidos = [e for e in ejecuciones if e["estado"] == "omitido"]
    if omitidos:
        lineas += ["", "## Escenarios omitidos", ""] + [f"- {e['escenario']}: {e['motivo']}" for e in omitidos]
    return "\n".join(lineas) + "\n"


def guardar(resumen: dict[str, Any], ejecuciones: list[dict[str, Any]], salida: Path) -> None:
    salida.mkdir(parents=True, exist_ok=True)
    (salida / "resumen.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=2), encoding="utf-8")
    (salida / "ejecuciones.json").write_text(json.dumps(ejecuciones, ensure_ascii=False, indent=2), encoding="utf-8")
    (salida / "resumen.md").write_text(informe_md(resumen, ejecuciones), encoding="utf-8")
    filas = [{"grupo": "operacion", "kpi": k, **v} for k, v in resumen["kpi"].items()]
    filas += [{"grupo": "calidad", "kpi": k, **{c: x for c, x in v.items() if c != "por_modelo"}}
              for k, v in ((resumen.get("calidad") or {}).get("kpi") or {}).items()]
    filas += [{"grupo": "seguridad", "kpi": k, **v} for k, v in (resumen.get("seguridad") or {}).items()]
    _csv(salida / "kpi.csv", filas)
    _csv(salida / "modelos.csv", resumen["por_modelo"] or [{"modelo": None}])
    _csv(salida / "escenarios.csv", resumen["por_escenario"] or [{"escenario": None}])
    _csv(salida / "runs.csv", [{k: v for k, v in r.items() if k not in ("meta", "fases_s", "experto_mas_lento", "tpm_pico")}
                               for r in resumen["runs"]] or [{"run_id": None}])


def guardar_linea_base(salida: Path, destino: Path = LINEA_BASE, forzar: bool = False) -> Path:
    if destino.exists() and not forzar:
        raise FileExistsError(f"Ya existe una línea base en {destino}. Usa --forzar para reemplazarla.")
    destino.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(salida / "resumen.json", destino)
    return destino


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Corre la matriz de escenarios de la EP3 contra la API.")
    ap.add_argument("--api-url", default="http://localhost:8000")
    ap.add_argument("--matriz", type=Path, default=MATRIZ)
    ap.add_argument("--solo", nargs="+", metavar="ESCENARIO", help="correr solo estos escenarios")
    ap.add_argument("--salida", type=Path, default=None, help="carpeta de resultados (por defecto, con fecha y hora)")
    ap.add_argument("--timeout", type=float, default=1800, help="segundos máximos por run")
    ap.add_argument("--intervalo", type=float, default=2, help="segundos entre consultas de estado")
    ap.add_argument("--guardar-linea-base", action="store_true", help="guardar esta corrida como línea base (S14)")
    ap.add_argument("--forzar", action="store_true", help="reemplazar una línea base existente")
    ap.add_argument("--gold-borrador", action="store_true",
                    help="permitir guardar la línea base con el gold sin validar (luego, --recalcular-calidad)")
    ap.add_argument("--recalcular-calidad", type=Path, metavar="CARPETA",
                    help="recalcular la calidad de una corrida ya hecha, sin volver a lanzar los análisis")
    args = ap.parse_args(argv)

    import httpx
    estado, _ = estado_gold()
    if args.guardar_linea_base and estado != "validado" and not args.gold_borrador:
        print(f"El gold está en estado «{estado}». La reunión gold (docs/observabilidad/reunion_gold.md) va antes "
              "de la línea base: si el gold cambia después de ver los resultados, KPI-P1 deja de medir algo.\n"
              "Valídalo (estado «validado», validado_por y fecha_validacion) o usa --gold-borrador y, tras la "
              "reunión, --recalcular-calidad.")
        return 2
    clave = os.getenv("DELPHI_API_KEY", "").strip()
    headers = {"X-API-Key": clave} if clave else {}
    if args.recalcular_calidad:
        return recalcular(args, headers)
    matriz = cargar_matriz(args.matriz)
    entradas = seleccionar(matriz, args.solo)
    salida = args.salida or RAIZ / "outputs" / "observabilidad" / datetime.now().strftime("%Y%m%d-%H%M%S")
    with httpx.Client(base_url=args.api_url, timeout=60, headers=headers) as cliente:
        print(f"Corriendo {len(entradas)} escenario(s) contra {args.api_url}…", flush=True)
        ejecuciones = correr(cliente, entradas, matriz.get("config_base", {}),
                             timeout=args.timeout, intervalo=args.intervalo)
        resumen = consolidar(cliente, ejecuciones)
    guardar(resumen, ejecuciones, salida)
    print(f"\nResultados en {salida}")
    imprimir(resumen)
    if args.guardar_linea_base:
        print(f"Línea base guardada en {guardar_linea_base(salida, forzar=args.forzar)}")
    return 0


def imprimir(resumen: dict[str, Any]) -> None:
    if resumen.get("simulado"):
        print("AVISO: hay runs SIMULADOS; no sirven para sacar conclusiones sobre los modelos.")
    calidad = resumen.get("calidad") or {}
    for kpi in [*resumen["kpi"].values(), *(calidad.get("kpi") or {}).values(), *(resumen.get("seguridad") or {}).values()]:
        if _p1_oculto(calidad, kpi):
            print(f"  {kpi['id']:7} —  {kpi['nombre']}: {OCULTO}")
        else:
            print(f"  {kpi['id']:7} {EMOJI[kpi['semaforo']]} {kpi['nombre']}: {kpi['valor']}")


def recalcular_calidad(cliente: Any, carpeta: Path) -> dict[str, Any]:
    """Pide de nuevo la calidad de los runs de ``carpeta`` (con el gold actual) y reescribe sus archivos."""
    resumen = json.loads((carpeta / "resumen.json").read_text(encoding="utf-8"))
    ejecuciones = json.loads((carpeta / "ejecuciones.json").read_text(encoding="utf-8"))
    ids = ",".join(e["run_id"] for e in ejecuciones if e.get("run_id"))
    if not ids:
        raise RuntimeError(f"{carpeta} no tiene runs que recalcular.")
    resumen["calidad"] = calidad_de(cliente, ids, bool(resumen.get("simulado")))
    guardar(resumen, ejecuciones, carpeta)
    return resumen


def recalcular(args: argparse.Namespace, headers: dict[str, str]) -> int:
    """Vuelve a pedir la calidad de los runs de una corrida ya hecha y reescribe sus resultados."""
    import httpx
    carpeta = args.recalcular_calidad
    with httpx.Client(base_url=args.api_url, timeout=60, headers=headers) as cliente:
        resumen = recalcular_calidad(cliente, carpeta)
    print(f"Calidad recalculada en {carpeta} con el gold en estado «{resumen['calidad'].get('gold_estado')}».")
    imprimir(resumen)
    if args.guardar_linea_base:
        print(f"Línea base guardada en {guardar_linea_base(carpeta, forzar=args.forzar)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
