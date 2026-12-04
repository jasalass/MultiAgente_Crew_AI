"""Antes y después de la corrección 1 (plan EP3 §4): conteo de menciones de riesgos.

Recalcula las menciones de los riesgos guardados en cada informe.json con el método anterior
(una palabra en común) y con el nuevo (bigramas, por experto). Usa las mismas respuestas, así que
la comparación no depende de volver a llamar a ningún LLM.

    python -m scripts.comparar_riesgos [--runs outputs/runs]
"""
from __future__ import annotations

import argparse
from pathlib import Path

from backend.delphi.decisiones import _normalizar, contar_menciones, textos_de_riesgo
from backend.delphi.models import InformeDelphi

RAIZ = Path(__file__).resolve().parents[1]


def menciones_antes(descripcion: str, textos: list[str], n_expertos: int) -> int:
    """El método de la EP2, conservado solo para esta comparación."""
    palabras = {w for w in _normalizar(descripcion).split() if len(w) > 3}
    n = sum(1 for t in textos if palabras & {w for w in _normalizar(t).split() if len(w) > 3}) or 1
    return min(n, n_expertos)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Menciones de riesgos antes y después")
    ap.add_argument("--runs", type=Path, default=RAIZ / "outputs" / "runs")
    args = ap.parse_args(argv)

    filas = []
    for ruta in sorted(args.runs.glob("*/informe.json")):
        informe = InformeDelphi.model_validate_json(ruta.read_text(encoding="utf-8"))
        por_experto = textos_de_riesgo(informe.respuestas)
        textos = [t for propios in por_experto.values() for t in propios]
        n = len(informe.panel)
        for r in informe.riesgos:
            filas.append((ruta.parent.name, n, menciones_antes(r.descripcion, textos, n),
                          min(contar_menciones(r.descripcion, por_experto), n), r.descripcion))
    if not filas:
        print(f"No hay informe.json en {args.runs}: corre primero los escenarios.")
        return 1

    print("| Run | Riesgo | Antes | Después |\n|-----|--------|------:|--------:|")
    for run, n, antes, despues, descripcion in filas:
        print(f"| {run} | {descripcion[:70]} | {antes}/{n} | {despues}/{n} |")
    for nombre, i in (("Antes", 2), ("Después", 3)):
        saturados = sum(1 for f in filas if f[i] >= f[1])
        print(f"\n{nombre}: {saturados} de {len(filas)} riesgos ({100 * saturados / len(filas):.0f} %) "
              "mencionados por todo el panel.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
