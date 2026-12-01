"""Coherencia de data/evaluacion/gold.json con los proyectos, la matriz y los modelos.

La regla de emparejamiento de alternativas se prueba con nombres reales que generó el
Moderador en la EP2; metricas.py la implementará igual (gold.json, 'reglas_de_emparejamiento').
"""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path
from typing import get_args

import pytest

from backend.delphi.models import DecisionRecomendada, Viabilidad
from backend.delphi.project_loader import cargar_proyecto

RAIZ = Path(__file__).resolve().parents[1]
GOLD = json.loads((RAIZ / "data/evaluacion/gold.json").read_text(encoding="utf-8"))
PROYECTOS = GOLD["proyectos"]
VEREDICTOS = set(get_args(Viabilidad.model_fields["veredicto"].annotation))
ESTADOS = set(get_args(DecisionRecomendada.model_fields["estado"].annotation))


def _norm(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto.lower())
    return " ".join("".join(c for c in sin_tildes if not unicodedata.combining(c)).split())


def emparejar(nombre: str, alternativas: dict) -> str | None:
    n = _norm(nombre)
    hits = [clave for clave, alt in alternativas.items()
            if any(_norm(s) in n for s in alt["sinonimos"]) and not any(_norm(e) in n for e in alt["excluye"])]
    return hits[0] if len(hits) == 1 else None


def _resuelto(clave: str) -> dict:
    caso = PROYECTOS[clave]
    return {**PROYECTOS[caso["igual_a"]], **caso} if "igual_a" in caso else caso


CON_DECISIONES = [(clave, d) for clave in PROYECTOS for d in _resuelto(clave)["decisiones"]]


@pytest.mark.parametrize("clave", PROYECTOS)
def test_cada_caso_apunta_a_un_proyecto_que_existe(clave):
    caso = PROYECTOS[clave]
    assert (RAIZ / caso["archivo"]).exists()
    assert caso.get("igual_a") is None or "igual_a" not in PROYECTOS[caso["igual_a"]]
    assert isinstance(caso["evaluar_precision"], bool)


@pytest.mark.parametrize("clave", PROYECTOS)
def test_las_decisiones_del_gold_son_las_declaradas_en_el_proyecto(clave):
    caso = _resuelto(clave)
    declaradas = cargar_proyecto(RAIZ / caso["archivo"]).decisiones_a_evaluar
    assert [d["declarada"] for d in caso["decisiones"]] == declaradas


@pytest.mark.parametrize("clave", PROYECTOS)
def test_veredictos_validos(clave):
    v = _resuelto(clave)["viabilidad"]
    assert v["esperado"] in v["aceptables"] and set(v["aceptables"]) <= VEREDICTOS


@pytest.mark.parametrize("clave,decision", CON_DECISIONES, ids=[f"{c}:{d['id']}" for c, d in CON_DECISIONES])
def test_decisiones_validas_y_sinonimos_sin_ambiguedad(clave, decision):
    alts = decision["alternativas"]
    assert len(alts) >= 2 and set(decision["estados_aceptables"]) <= ESTADOS
    assert decision["esperada"] is None or decision["esperada"] in alts
    if _resuelto(clave)["evaluar_precision"]:
        assert decision["esperada"] is not None
    # la propia frase declarada ("A vs B") nombra a cada alternativa una sola vez
    partes = decision["declarada"].split(":", 1)[1].split(" vs ")
    assert [emparejar(p, alts) for p in partes] == list(alts)


@pytest.mark.parametrize("nombre,clave,esperada", [
    # nombres que escribió el Moderador en runs de la EP2 (outputs/runs y README §8)
    ("Monolito modular", "clinica_reservas", "monolito_modular"),
    ("Monolito modular con separación interna de objetivos (Reservas, Recordatorios, Integración Legado)",
     "clinica_reservas", "monolito_modular"),
    ("Microservicios independientes para cada dominio funcional", "clinica_reservas", "microservicios"),
    ("Plataforma gestionada", "clinica_reservas", "paas_gestionado"),
    ("PaaS gestionado (Azure App Service)", "clinica_reservas", "paas_gestionado"),
    ("Contenedores en Kubernetes (AKS) gestionado", "clinica_reservas", "kubernetes"),
    ("Lift & shift a máquinas virtuales", "migracion_erp", "lift_and_shift"),
    ("Rehost (lift-and-shift)", "migracion_erp", "lift_and_shift"),
    ("Refactorizar a microservicios", "migracion_erp", "refactorizar_microservicios"),
    ("Mantener Oracle", "migracion_erp", "mantener_oracle"),
    ("Conservar Oracle en IaaS", "migracion_erp", "mantener_oracle"),
    ("Migrar de Oracle a PostgreSQL gestionado", "migracion_erp", "postgresql_gestionado"),
    ("Marketplace completo", "marketplace_ia", "marketplace_completo"),
    ("MVP de catálogo con IA y pagos de terceros", "marketplace_ia", "mvp_catalogo"),
])
def test_emparejamiento_con_nombres_reales_del_moderador(nombre, clave, esperada):
    candidatas = [d["alternativas"] for d in PROYECTOS[clave]["decisiones"]]
    assert [emparejar(nombre, alts) for alts in candidatas if emparejar(nombre, alts)] == [esperada]


def test_cada_escenario_de_la_matriz_tiene_gold():
    matriz = json.loads((RAIZ / "data/escenarios/matriz.json").read_text(encoding="utf-8"))
    archivos = {caso["archivo"] for caso in PROYECTOS.values()}
    sin_gold = [e["escenario"] for e in matriz["escenarios"] if e["proyecto"] not in archivos]
    assert sin_gold == []
