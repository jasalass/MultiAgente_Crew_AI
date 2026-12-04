"""Recorte del prompt de la ronda k (corrección 3 de EP3: pérdida de familia por 413).

En el plan gratuito de Groq la entrada más `max_tokens` no puede pasar de 8000 tokens por
minuto, y desde la ronda 2 el prompt de GPT-OSS no cabe. Se recorta solo lo que menos pesa en
la revisión, sin salir del contrato de `guard_independencia`:

  - ítems con consenso: sin temas de argumentos (quedan mediana, Q1, Q3 e IQR);
  - ítems sin consenso: los `MAX_TEMAS` temas más mencionados por lado;
  - justificación propia: completa si el puntaje quedó fuera de [Q1, Q3] (hay que defenderla o
    cambiarla); si quedó dentro, solo su primera frase.

Se activa con DELPHI_RECORTAR_RONDA_K=true y vale para todos los expertos, para que reciban la
misma información. Apagado por defecto: la línea base se mide sin él.
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

MAX_TEMAS = 2
MAX_JUSTIFICACION = 120
_MENCIONES = re.compile(r"\((\d+) menciones\)\.$")


def activo(entorno: Mapping[str, str] = os.environ) -> bool:
    return entorno.get("DELPHI_RECORTAR_RONDA_K", "").strip().lower() == "true"


def _principales(temas: list[str]) -> list[str]:
    def menciones(texto: str) -> int:
        hallado = _MENCIONES.search(texto)
        return int(hallado[1]) if hallado else 0
    elegidos = sorted(temas, key=lambda t: (-menciones(t), t))[:MAX_TEMAS]
    return sorted(elegidos)                    # guard_independencia exige orden lexical


def _primera_frase(texto: str) -> str:
    frase = re.split(r"(?<=[.!?])\s+", texto.strip(), maxsplit=1)[0]
    if len(frase) <= MAX_JUSTIFICACION:
        return frase
    return frase[:MAX_JUSTIFICACION].rsplit(" ", 1)[0] + "…"


def recortar(anterior: dict[str, Any], feedback: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """(respuesta_anterior, feedback) recortados. No modifica los originales (van al informe)."""
    estadisticas = {e["item_id"]: e for e in feedback["estadisticas"]}
    nuevas = []
    for e in feedback["estadisticas"]:
        e = dict(e)
        for campo in ("argumentos_a_favor", "argumentos_en_contra"):
            e[campo] = [] if e["consenso"] else _principales(e.get(campo, []))
        nuevas.append(e)
    respuestas = []
    for r in anterior["respuestas"]:
        e = estadisticas.get(r["item_id"])
        if e and e["q1"] <= r["puntaje"] <= e["q3"]:
            r = {**r, "justificacion": _primera_frase(r["justificacion"])}
        respuestas.append(r)
    return {**anterior, "respuestas": respuestas}, {**feedback, "estadisticas": nuevas}
