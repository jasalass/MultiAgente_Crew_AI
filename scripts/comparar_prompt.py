"""Corrección 3: tamaño del prompt de la ronda k con y sin recorte, sobre runs guardados.

Reconstruye los prompts desde eventos.jsonl y rondas.json, sin llamar a ningún LLM. No incluye
la ficha del Asesor ni lo que agrega CrewAI, que no cambian con el recorte. Uso:

    python -m scripts.comparar_prompt [--runs outputs/runs]
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from backend.delphi import prompts, recorte

RAIZ = Path(__file__).resolve().parents[1]


def tamanos(carpeta: Path) -> list[tuple[int, str, int, int]]:
    """(ronda, experto, caracteres antes, caracteres después) de cada prompt posterior a la ronda 1."""
    eventos = [json.loads(l) for l in (carpeta / "eventos.jsonl").read_text(encoding="utf-8").splitlines() if l]
    rondas = {r["ronda"]: r for r in json.loads((carpeta / "rondas.json").read_text(encoding="utf-8"))}
    cuestionario = next(e["payload"] for e in eventos if e["tipo"] == "cuestionario_generado")
    cuestionario = cuestionario.get("cuestionario", cuestionario)
    filas = []
    for e in eventos:
        r = e.get("payload", {})
        if e["tipo"] != "respuesta_experto" or r["ronda"] + 1 not in rondas:
            continue
        anterior = prompts._anterior(r)
        feedback = prompts._feedback({k: rondas[r["ronda"]][k]
                                      for k in ("ronda", "estadisticas", "porcentaje_consenso")})
        # solo cambian estos dos bloques: el resto del prompt es idéntico
        antes = len(prompts._json(anterior)) + len(prompts._json(feedback))
        a, f = recorte.recortar(anterior, feedback)
        despues = len(prompts._json(a)) + len(prompts._json(f))
        fijo = len(prompts._json(prompts._cuestionario(cuestionario)))
        filas.append((r["ronda"] + 1, r["experto_id"], antes + fijo, despues + fijo))
    return filas


def main(argv: list[str] | None = None) -> int:
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--runs", type=Path, default=RAIZ / "outputs/runs")
    runs = args.parse_args(argv).runs
    print("| Run | Ronda | Experto | Antes | Después | Ahorro |\n|---|---|---|---|---|---|")
    total_antes = total_despues = 0
    for carpeta in sorted(runs.glob("*")):
        if not (carpeta / "rondas.json").exists() or not (carpeta / "eventos.jsonl").exists():
            continue
        for ronda, experto, antes, despues in tamanos(carpeta):
            total_antes, total_despues = total_antes + antes, total_despues + despues
            print(f"| {carpeta.name} | {ronda} | {experto} | {antes} | {despues} | {1 - despues / antes:.0%} |")
    if not total_antes:
        print("\nNo hay runs con ronda 2 o posterior.")
        return 0
    print(f"\nCuestionario + respuesta propia + feedback: {1 - total_despues / total_antes:.0%} menos caracteres.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
