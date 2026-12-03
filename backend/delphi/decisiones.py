"""Resultados del Delphi a partir de la última ronda (README §1.2 y §5, Pamela).

Funciones puras, salvo `consolidar_riesgos`, que usa al Moderador con un
respaldo determinista. La clasificación firme / condicionada / abierta la
decide el código, nunca el LLM.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import defaultdict
from collections.abc import Callable
from statistics import median

from pydantic import BaseModel, Field

from backend.delphi import llm_io, stats
from backend.delphi.models import (
    Cuestionario, Decision, DecisionRecomendada, EstadisticaItem,
    RespuestaExperto, Riesgo, ResumenRonda, Viabilidad,
)

DIMENSIONES = ("arquitectura", "infraestructura", "stack", "datos",
               "seguridad", "calidad", "operacion", "gestion")


# --- Regla de recomendación (§1.2) ---------------------------------------------------

def clasificar_decision(decision: Decision, cuestionario: Cuestionario,
                        estadisticas: dict[str, EstadisticaItem]) -> DecisionRecomendada:
    """Elige la mejor alternativa y la clasifica con la regla de stats.estado_decision.

    Aquí solo se agregan las condiciones (si es condicionada) o la PoC sugerida (si es abierta).
    """
    candidatas = [(i.alternativa, estadisticas[i.id]) for i in cuestionario.items
                  if i.tipo == "alternativa" and i.decision_id == decision.id and i.id in estadisticas]
    if not candidatas:
        raise ValueError(f"La decisión {decision.id} no tiene alternativas con respuestas")
    # Mayor mediana; a igualdad, menor IQR (más consenso).
    candidatas.sort(key=lambda c: (-c[1].mediana, c[1].iqr))
    mejor_nombre, mejor = candidatas[0]
    margen = mejor.mediana - candidatas[1][1].mediana if len(candidatas) > 1 else mejor.mediana
    segunda = candidatas[1][0] if len(candidatas) > 1 else None

    estado = stats.estado_decision(mejor.consenso, mejor.mediana, margen)
    condiciones: list[str] = []
    poc = None
    if estado == "condicionada":
        if margen < 1 and segunda:
            condiciones.append(f"La ventaja sobre «{segunda}» es de {margen:g} punto(s): "
                               "revisar la decisión en un hito definido.")
        if mejor.mediana == 3:
            condiciones.append("La adecuación es solo intermedia (mediana 3): "
                               "validar los supuestos antes de comprometerse.")
    elif estado == "abierta":
        rivales = " vs ".join(f"«{n}»" for n, _ in candidatas[:2])
        poc = f"PoC o spike comparando {rivales} antes de decidir."
    return DecisionRecomendada(
        decision_id=decision.id, titulo=decision.titulo,
        alternativa_recomendada=None if estado == "abierta" else mejor_nombre,
        estado=estado, mediana=mejor.mediana, iqr=mejor.iqr, margen_vs_segunda=margen,
        condiciones=condiciones, poc_sugerida=poc)


def recomendar_decisiones(cuestionario: Cuestionario, ultima: ResumenRonda) -> list[DecisionRecomendada]:
    por_item = {e.item_id: e for e in ultima.estadisticas}
    return [clasificar_decision(d, cuestionario, por_item) for d in cuestionario.decisiones]


# --- Evaluación, disensos y recomendaciones -----------------------------------------

def evaluacion_por_dimension(cuestionario: Cuestionario, ultima: ResumenRonda) -> dict[str, float]:
    """Mediana final de los ítems de evaluación de cada dimensión."""
    por_item = {e.item_id: e.mediana for e in ultima.estadisticas}
    grupos: dict[str, list[float]] = defaultdict(list)
    for item in cuestionario.items:
        if item.tipo == "evaluacion" and item.id in por_item:
            grupos[item.dimension].append(por_item[item.id])
    return {dim: float(median(v)) for dim, v in grupos.items()}


def detectar_disensos(cuestionario: Cuestionario, ultima: ResumenRonda) -> list[str]:
    """Ítems que terminaron sin consenso, con su IQR final."""
    textos = {i.id: (f"{i.pregunta} — «{i.alternativa}»" if i.alternativa else i.pregunta)
              for i in cuestionario.items}
    return [f"{textos.get(e.item_id, e.item_id)}: sin consenso (IQR {e.iqr:g}, mediana {e.mediana:g})"
            for e in ultima.estadisticas if not e.consenso]


def generar_recomendaciones(decisiones: list[DecisionRecomendada]) -> list[str]:
    salida = []
    for d in decisiones:
        if d.estado == "firme":
            salida.append(f"Adoptar «{d.alternativa_recomendada}» para «{d.titulo}».")
        elif d.estado == "condicionada":
            salida.append(f"Adoptar «{d.alternativa_recomendada}» para «{d.titulo}» con condiciones: "
                          + " ".join(d.condiciones))
        else:
            salida.append(f"«{d.titulo}» sigue abierta. {d.poc_sugerida}")
    return salida


# --- Riesgos --------------------------------------------------------------------------

class _RiesgosLLM(BaseModel):
    riesgos: list[Riesgo] = Field(default_factory=list)


def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9 ]", "", sin_tildes.lower()).strip()


def _riesgos_respaldo(menciones: dict[str, int]) -> list[Riesgo]:
    """Sin LLM: agrupa por texto idéntico normalizado. Probabilidad según menciones."""
    maximo = max(menciones.values(), default=1)
    return [Riesgo(descripcion=texto, dimension="gestion",
                   probabilidad=max(1, min(5, round(5 * n / maximo))), impacto=3,
                   mitigacion="Evaluar con el equipo y definir una acción de mitigación.", menciones=n)
            for texto, n in sorted(menciones.items(), key=lambda kv: -kv[1])]


# Palabras que aparecen en casi cualquier riesgo y no dicen de qué trata
_VACIAS = frozenset("""a al ante como con de del el en entre es la las lo los o para por que se sin su sus un una y
    puede pueden podria falta riesgo riesgos posible debido durante proyecto sistema""".split())


def _bigramas(texto: str) -> set[frozenset[str]]:
    """Pares de palabras con contenido seguidas, sin importar el orden.

    Cada palabra se recorta a 6 letras para juntar variantes ("migrar" y "migración").
    """
    raices = [w[:6] for w in _normalizar(texto).split() if w not in _VACIAS]
    return {frozenset(par) for par in zip(raices, raices[1:]) if par[0] != par[1]}


def contar_menciones(descripcion: str, textos_por_experto: dict[str, list[str]]) -> int:
    """Cuántos expertos señalaron el riesgo: alguno de sus textos comparte un bigrama con la descripción.

    Antes bastaba una palabra suelta en común y casi todo riesgo salía mencionado por todo el panel.
    Mínimo 1: el grupo salió de algún texto aunque el Moderador lo haya reescrito por completo.
    """
    clave = _bigramas(descripcion)
    exacto = _normalizar(descripcion)
    return sum(1 for textos in textos_por_experto.values()
               if any(_normalizar(t) == exacto or clave & _bigramas(t) for t in textos)) or 1


def textos_de_riesgo(respuestas: list[RespuestaExperto]) -> dict[str, list[str]]:
    """experto -> riesgos que señaló en la última ronda."""
    ultima = max((r.ronda for r in respuestas), default=0)
    por_experto: dict[str, list[str]] = defaultdict(list)
    for r in respuestas:
        if r.ronda == ultima:
            por_experto[r.experto_id] += [t.strip() for t in r.riesgos_detectados if t.strip()]
    return dict(por_experto)


def consolidar_riesgos(respuestas: list[RespuestaExperto], llamar_moderador: Callable[[str], str],
                       n_expertos: int) -> list[Riesgo]:
    """Une los riesgos duplicados de la última ronda y estima probabilidad e impacto.

    El Moderador agrupa y estima; si falla o devuelve algo inválido, se usa el
    respaldo determinista. Las `menciones` se recalculan en el código a partir
    de los textos originales (contar_menciones): el LLM no puede inflarlas.
    """
    por_experto = textos_de_riesgo(respuestas)
    textos = [t for propios in por_experto.values() for t in propios]
    if not textos:
        return []
    conteo: dict[str, int] = defaultdict(int)
    for t in textos:
        conteo[t] += 1
    prompt = (
        "Eres el Moderador Delphi. Estos son riesgos técnicos señalados por el panel (puede haber "
        "duplicados con otras palabras). Agrúpalos, y para cada grupo da una descripción, la dimensión "
        f"({', '.join(DIMENSIONES)}), probabilidad 1-5, impacto 1-5 y una mitigación concreta.\n\n"
        f"RIESGOS:\n{json.dumps(sorted(set(textos)), ensure_ascii=False, indent=2)}\n\n"
        'Responde SOLO un JSON: {"riesgos": [{"descripcion": "...", "dimension": "seguridad", '
        '"probabilidad": 3, "impacto": 4, "mitigacion": "...", "menciones": 1}]}')
    try:
        grupos = llm_io.llamar_y_validar(llamar_moderador, prompt, _RiesgosLLM).riesgos
        if not grupos:
            raise ValueError("sin riesgos")
    except Exception:
        return _riesgos_respaldo(conteo)
    resultado = [g.model_copy(update={"menciones": min(contar_menciones(g.descripcion, por_experto), n_expertos)})
                 for g in grupos]
    return sorted(resultado, key=lambda r: (-r.probabilidad * r.impacto, -r.menciones))


def resumen_final(cuestionario: Cuestionario, rondas: list[ResumenRonda]):
    """Atajo para el motor: decisiones, evaluación, disensos y recomendaciones."""
    ultima = rondas[-1]
    decisiones = recomendar_decisiones(cuestionario, ultima)
    return (decisiones, evaluacion_por_dimension(cuestionario, ultima),
            detectar_disensos(cuestionario, ultima), generar_recomendaciones(decisiones))


# --- Viabilidad global (ítem VIA-E1, lo agrega el motor) -------------------------------

ITEM_VIABILIDAD = "VIA-E1"
TEXTO_VEREDICTO = {
    "viable": "El proyecto es VIABLE tal como está planteado",
    "viable_con_condiciones": "El proyecto es VIABLE CON CONDICIONES: requiere ajustes antes de comprometerse",
    "no_viable": "El proyecto NO ES VIABLE tal como está planteado",
    "en_discusion": "El panel NO LLEGÓ A ACUERDO sobre la viabilidad del proyecto",
}


def evaluar_viabilidad(ultima: ResumenRonda, decisiones: list[DecisionRecomendada],
                       riesgos: list[Riesgo]) -> Viabilidad | None:
    """Veredicto explícito a partir de la mediana final del ítem de viabilidad (regla en stats.py).

    La explicación junta lo que el panel dijo en contra (o a favor), los riesgos más graves y
    las decisiones que piden cambiar el plan (abiertas o condicionadas). Todo es anónimo.
    """
    item = next((e for e in ultima.estadisticas if e.item_id == ITEM_VIABILIDAD), None)
    if item is None:
        return None
    veredicto = stats.veredicto_viabilidad(item.consenso, item.mediana)
    partes = [f"{TEXTO_VEREDICTO[veredicto]} (mediana {item.mediana:g} de 5, IQR {item.iqr:g})."]
    argumentos = item.argumentos_en_contra if veredicto != "viable" else item.argumentos_a_favor
    if argumentos:
        partes.append("Argumentos del panel: " + " ".join(argumentos[:3]))
    graves = sorted(riesgos, key=lambda r: -r.probabilidad * r.impacto)[:2]
    if graves and veredicto != "viable":
        partes.append("Riesgos más graves: " + "; ".join(r.descripcion for r in graves) + ".")
    cambios = [d.titulo for d in decisiones if d.estado != "firme"]
    if cambios and veredicto != "viable":
        partes.append("Decisiones sin cerrar: " + ", ".join(cambios) + ".")
    return Viabilidad(veredicto=veredicto, mediana=item.mediana, iqr=item.iqr,
                      consenso=item.consenso, explicacion=" ".join(partes))
