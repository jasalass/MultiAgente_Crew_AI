"""Antes y después de la corrección 2 (plan EP3 §4): umbral de consenso IQR 1 contra 0,5.

Con los informe.json guardados recalcula, para cada umbral, qué ítems habrían tenido consenso
(el IQR de cada ítem ya está guardado) y qué cambia: el % de consenso en la ronda 1, el estado de
las decisiones y el veredicto. La "discriminación" es la diferencia de consenso de la ronda 1 entre
el proyecto con más y con menos consenso: cuanto mayor, mejor distingue proyectos.

Límite: usa las mismas respuestas. No muestra cómo habría respondido el panel en las rondas
siguientes ni cuántas habría hecho falta; para eso hay que correr con umbral_iqr = 0.5.

Con 5 expertos y notas enteras el IQR solo toma valores enteros, así que 0,5 equivale a exigir
IQR = 0. Con 7 expertos puede tomar medios puntos.

    python -m scripts.comparar_umbral [--runs outputs/runs] [--umbrales 1 0.5]
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import fmean

from backend.delphi import stats
from backend.delphi.decisiones import ITEM_VIABILIDAD, recomendar_decisiones
from backend.delphi.metricas import cargar_referencia
from backend.delphi.models import InformeDelphi, ResumenRonda

RAIZ = Path(__file__).resolve().parents[1]


def con_umbral(ronda: ResumenRonda, umbral: float) -> ResumenRonda:
    """La misma ronda con el consenso recalculado para otro umbral."""
    items = [e.model_copy(update={"consenso": e.iqr <= umbral}) for e in ronda.estadisticas]
    return ronda.model_copy(update={"estadisticas": items,
                                    "porcentaje_consenso": stats.porcentaje_consenso(e.consenso for e in items)})


def medir(informe: InformeDelphi, umbral: float) -> dict:
    primera = con_umbral(informe.rondas[0], umbral)
    ultima = con_umbral(informe.rondas[-1], umbral)
    via = next((e for e in ultima.estadisticas if e.item_id == ITEM_VIABILIDAD), None)
    return {"consenso_r1": 100 * primera.porcentaje_consenso,
            "estados": {d.decision_id: d.estado for d in recomendar_decisiones(informe.cuestionario, ultima)},
            "veredicto": stats.veredicto_viabilidad(via.consenso, via.mediana) if via else None}


def _es_simulado(informe: InformeDelphi) -> bool:
    return all(r.modelo.startswith(("mock", "simulado")) for r in informe.respuestas)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Consenso con distintos umbrales de IQR")
    ap.add_argument("--runs", type=Path, default=RAIZ / "outputs" / "runs")
    ap.add_argument("--umbrales", type=float, nargs=2, default=[1.0, 0.5], metavar=("ANTES", "DESPUES"))
    ap.add_argument("--incluir-simulados", action="store_true")
    args = ap.parse_args(argv)
    antes, despues = args.umbrales

    referencia = cargar_referencia(RAIZ)
    filas = []
    for ruta in sorted(args.runs.glob("*/informe.json")):
        informe = InformeDelphi.model_validate_json(ruta.read_text(encoding="utf-8"))
        if not informe.rondas or (_es_simulado(informe) and not args.incluir_simulados):
            continue
        caso = referencia.caso_de(informe.model_dump(mode="json")) or informe.proyecto.nombre
        filas.append((ruta.parent.name, caso, medir(informe, antes), medir(informe, despues)))
    if not filas:
        print(f"No hay informes de modelos reales en {args.runs}: corre primero los escenarios.")
        return 1

    if args.incluir_simulados:
        print("AVISO: incluye datos simulados; no sirven para sacar conclusiones.\n")
    print(f"| Run | Proyecto | Consenso R1 (IQR ≤ {antes:g}) | Consenso R1 (IQR ≤ {despues:g}) | "
          "Decisiones que cambian | Veredicto |\n|-----|----------|---:|---:|---|---|")
    for run, caso, a, d in filas:
        cambios = ", ".join(f"{k}: {v} → {d['estados'][k]}" for k, v in a["estados"].items() if v != d["estados"][k])
        veredicto = a["veredicto"] if a["veredicto"] == d["veredicto"] else f"{a['veredicto']} → {d['veredicto']}"
        print(f"| {run} | {caso} | {a['consenso_r1']:.0f} % | {d['consenso_r1']:.0f} % | {cambios or '—'} | {veredicto or '—'} |")

    for umbral, i in ((antes, 2), (despues, 3)):
        por_proyecto = defaultdict(list)
        for fila in filas:
            por_proyecto[fila[1]].append(fila[i]["consenso_r1"])
        medias = [fmean(v) for v in por_proyecto.values()]
        print(f"\nIQR ≤ {umbral:g}: consenso medio en la ronda 1 {fmean(medias):.0f} %, discriminación entre "
              f"{len(medias)} proyectos {max(medias) - min(medias):.0f} puntos.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
