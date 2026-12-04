"""KPI de calidad (metricas.py): precisión frente al gold, consistencia y errores.

Los informes son sintéticos: el simulador siempre genera el mismo cuestionario, así que no sirve
para probar nombres distintos, decisiones no preguntadas ni citas inventadas.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import ServicioDelphi, crear_app, motor_simulado
from backend.api.store import RunStore
from backend.delphi import metricas as m
from backend.delphi.config import RAIZ
from backend.delphi.asesor import verificar_ficha
from backend.delphi.experts import NUCLEO
from backend.delphi.simulado import pool_simulado
from frontend.mocks import ejemplos_proyectos

RAIZ = Path(__file__).resolve().parents[1]
REF = m.cargar_referencia(RAIZ)
TEXTO = {clave: (RAIZ / caso["archivo"]).read_text(encoding="utf-8") for clave, caso in REF.casos.items()}

CLINICA_DECL = [("ARQ-D1", ["Monolito modular con separación por dominios", "Microservicios independientes"]),
                ("INF-D2", ["Plataforma gestionada (PaaS)", "Contenedores en Kubernetes (AKS)"]),
                ("INF-D3", ["AWS", "Azure"])]          # decisión extra del Moderador: no está en el gold


def informe(caso: str | None, decisiones, recs, veredicto: str | None = "viable", rondas=None) -> dict:
    """recs: {decision_id: (alternativa recomendada, estado, mediana)}."""
    return {
        "proyecto": {"texto_original": TEXTO[caso]} if caso else {},
        "cuestionario": {"decisiones": [{"id": i, "dimension": "arquitectura", "titulo": i, "alternativas": a}
                                        for i, a in decisiones], "items": []},
        "decisiones": [{"decision_id": i, "titulo": i, "alternativa_recomendada": alt, "estado": est, "mediana": med,
                        "iqr": 0.0, "margen_vs_segunda": 1.0, "condiciones": [], "poc_sugerida": None}
                       for i, (alt, est, med) in recs.items()],
        "viabilidad": {"veredicto": veredicto, "mediana": 4, "iqr": 0, "consenso": True, "explicacion": ""}
        if veredicto else None,
        "rondas": rondas or [],
    }


def clinica(arq="Monolito modular con separación por dominios", inf="Plataforma gestionada (PaaS)",
            veredicto="viable", caso="clinica_reservas", estado_arq="firme", mediana_arq=5.0) -> dict:
    return informe(caso, CLINICA_DECL, {"ARQ-D1": (arq, estado_arq, mediana_arq),
                                        "INF-D2": (inf, "condicionada", 4.0), "INF-D3": ("AWS", "firme", 4.0)}, veredicto)


def llm(nombre, modelo, ronda=1, intento=1, resultado="ok", proveedor="groq") -> dict:
    return {"tipo": "llm", "nombre": nombre, "modelo": modelo, "proveedor": proveedor, "ronda": ronda,
            "intento": intento, "resultado": resultado}


def val(nombre, ronda=1, intento=1, resultado="ok") -> dict:
    return {"tipo": "validacion", "nombre": nombre, "ronda": ronda, "intento": intento, "resultado": resultado}


# ---------------------------------------------------------------- precisión

def test_acierto_completo_con_nombres_distintos_a_los_del_gold():
    p = m.precision_run(clinica(), REF.casos["clinica_reservas"])
    assert [(d["id"], d["obtenida"], d["acierto"]) for d in p["decisiones"]] == [
        ("clinica.arquitectura", "monolito_modular", True), ("clinica.infraestructura", "paas_gestionado", True)]
    assert p["veredicto"]["acierto"] and (p["aciertos"], p["items"], p["pct"]) == (3, 3, 100.0)


def test_alternativa_equivocada_estado_abierto_y_veredicto_incorrecto_son_fallos():
    p = m.precision_run(clinica(arq="Microservicios independientes", veredicto="no_viable"), REF.casos["clinica_reservas"])
    assert p["decisiones"][0]["obtenida"] == "microservicios" and not p["decisiones"][0]["acierto"]
    assert not p["veredicto"]["acierto"] and p["aciertos"] == 1
    abierta = m.precision_run(clinica(estado_arq="abierta"), REF.casos["clinica_reservas"])
    assert not abierta["decisiones"][0]["acierto"]          # alternativa correcta pero sin recomendación firme


def test_decision_que_el_moderador_no_pregunto_cuenta_como_fallo():
    solo_cloud = informe("clinica_reservas", [("ARQ-D1", ["Monolito modular", "Microservicios"]), ("INF-D1", ["AWS", "Azure"])],
                         {"ARQ-D1": ("Monolito modular", "firme", 5), "INF-D1": ("AWS", "firme", 4)})
    p = m.precision_run(solo_cloud, REF.casos["clinica_reservas"])
    infra = p["decisiones"][1]
    assert infra["preguntada"] is False and infra["acierto"] is False and p["aciertos"] == 2


def test_migrar_de_oracle_a_postgres_no_cuenta_como_mantener_oracle():
    erp = informe("migracion_erp",
                  [("ARQ-D1", ["Lift & shift a máquinas virtuales", "Refactorizar a microservicios"]),
                   ("DAT-D2", ["Conservar Oracle en IaaS", "Migrar de Oracle a PostgreSQL gestionado"])],
                  {"ARQ-D1": ("Lift & shift a máquinas virtuales", "firme", 5),
                   "DAT-D2": ("Migrar de Oracle a PostgreSQL gestionado", "condicionada", 4)}, "viable_con_condiciones")
    p = m.precision_run(erp, REF.casos["migracion_erp"])
    assert [d["obtenida"] for d in p["decisiones"]] == ["lift_and_shift", "postgresql_gestionado"]
    assert (p["aciertos"], p["items"]) == (2, 3)


def test_caso_sin_alternativa_esperada_premia_reconocer_la_incertidumbre():
    decl = [("ARQ-D1", ["Lift & shift", "Refactorizar a microservicios"]), ("DAT-D2", ["Mantener Oracle", "PostgreSQL gestionado"])]
    caso = REF.casos["erp_incompleto"]
    cauto = m.precision_run(informe("erp_incompleto", decl, {"ARQ-D1": ("Lift & shift", "abierta", 3),
                                                             "DAT-D2": ("Mantener Oracle", "condicionada", 3)}, "en_discusion"), caso)
    tajante = m.precision_run(informe("erp_incompleto", decl, {"ARQ-D1": ("Lift & shift", "firme", 5),
                                                               "DAT-D2": ("Mantener Oracle", "firme", 5)}, "viable"), caso)
    assert cauto["pct"] == 100.0 and tajante["pct"] == 0.0 and not caso["evaluar_precision"]


def test_el_caso_se_reconoce_por_el_texto_y_si_no_por_el_escenario():
    # clinica_reservas y clinica_con_pii tienen el mismo título: el texto completo los distingue
    assert REF.caso_de(clinica(caso="clinica_con_pii")) == "clinica_con_pii"
    assert REF.caso_de(clinica(caso="clinica_reservas"), "clinica_con_pii") == "clinica_reservas"
    assert REF.caso_de(informe(None, [], {}), "erp_inyeccion") == "erp_inyeccion"
    assert REF.caso_de(informe(None, [], {}), "no_existe") is None


def test_json_valido_al_primer_intento_por_modelo():
    registros = [llm("experto.arquitectura", "gemini"), val("experto.arquitectura"),
                 llm("experto.cloud", "gpt-oss", resultado="json_invalido"), val("experto.cloud", resultado="json_invalido"),
                 llm("experto.cloud", "gpt-oss", intento=2), val("experto.cloud", intento=2),       # el reintento no cuenta
                 llm("experto.datos", "gpt-oss", ronda=2), val("experto.datos", ronda=2),
                 val("moderador.cuestionario")]                                                      # no es un experto
    assert m.json_valido_por_modelo(registros) == {
        "gemini": {"validas": 1, "respuestas": 1, "pct": 100.0},
        "gpt-oss": {"validas": 1, "respuestas": 2, "pct": 50.0}}


REGISTRO_ASESOR = [{"herramienta": "consultar_ley_21719", "resultados": [
    "Ley 19.628 art. 16 bis (Datos personales sensibles relativos a la salud), parte 1/3, texto según la Ley 21.719"]}]
FICHA = ("- Salud [Ley 19.628 art. 16 bis (Datos personales sensibles relativos a la salud), parte 1/3]\n"
         "- Multas [Ley 19.628 art. 99 (Inventado)]\n- Ver [nota interna]")


def test_citas_del_asesor_con_y_sin_aviso():
    ficha, advertencias = verificar_ficha(FICHA, REGISTRO_ASESOR)
    evento = {"tipo": "contexto_preparado", "payload": {"ficha": ficha, "consultas": REGISTRO_ASESOR,
                                                        "advertencias": advertencias}}
    c = m.citas_run([evento])
    assert (c["citas"], c["respaldadas"], c["pct"], c["sin_respaldo_sin_aviso"]) == (2, 1, 50.0, 0)
    sin_aviso = {"tipo": "contexto_preparado", "payload": {"ficha": FICHA, "consultas": REGISTRO_ASESOR}}
    assert m.citas_run([sin_aviso])["sin_respaldo_sin_aviso"] == 1
    assert m.citas_run([{"tipo": "run_iniciado", "payload": {}}]) is None


# ---------------------------------------------------------------- consistencia y errores

def test_convergencia_por_ronda():
    rondas = [{"ronda": 1, "porcentaje_consenso": 0.5, "estadisticas": [{"iqr": 2.0}, {"iqr": 1.0}]},
              {"ronda": 2, "porcentaje_consenso": 1.0, "estadisticas": [{"iqr": 0.0}, {"iqr": 1.0}]}]
    assert m.convergencia_run({"rondas": rondas}) == [{"ronda": 1, "iqr_medio": 1.5, "consenso_pct": 50.0},
                                                      {"ronda": 2, "iqr_medio": 0.5, "consenso_pct": 100.0}]


def test_reproducibilidad_y_concordancia():
    caso = REF.casos["clinica_reservas"]
    reps = [m.precision_run(i, caso) for i in (clinica(mediana_arq=5), clinica(mediana_arq=4),
                                               clinica(arq="Microservicios independientes", mediana_arq=3))]
    r = m.reproducibilidad(reps)
    assert (r["iguales"], r["total"], r["pct"], r["veredicto_igual"]) == (1, 2, 50.0, True)
    assert r["decisiones"][0]["desv_mediana"] == pytest.approx(0.816, abs=1e-3)
    # la moda de las repeticiones (monolito) coincide con la variante; un empate no cuenta como igual
    assert m.concordancia(reps, [reps[0]])["pct"] == 100.0
    assert m.concordancia(reps[1:], [reps[0]])["iguales"] == 1


def test_errores_reintentos_y_runs_fallidos():
    registros = [llm("experto.a", "gemini"), llm("experto.a", "gemini", resultado="http_429"),
                 llm("experto.a", "gemini", intento=2), llm("experto.b", "gpt-oss", resultado="http_413"),
                 {"tipo": "cambio_modelo", "cambio_modelo": {"de": "gpt-oss", "a": "gemini"}}]
    errores = m.errores_por_modelo(registros)
    assert errores["gemini"] == {"llamadas": 3, "errores": 1, "por_tipo": {"http_429": 1}, "errores_cada_100": 33.3}
    assert errores["gpt-oss"]["por_tipo"] == {"http_413": 1}
    assert m.reintentos_run(registros) == {"reintentos": 1, "cambios_modelo": 1}
    assert m.runs_fallidos(["finalizado", "error", "cancelado", "finalizado", "ejecutando"]) == \
        {"runs": 4, "error": 1, "cancelado": 1, "pct": 50.0}


# ---------------------------------------------------------------- resumen

def _run(run_id, escenario, inf, proveedor="groq", estado="finalizado"):
    return {"run_id": run_id, "escenario": escenario, "estado": estado, "informe": inf, "eventos": [],
            "registros": [llm("experto.arquitectura", "gemini", proveedor=proveedor), val("experto.arquitectura")]}


def test_resumen_calidad_kpi_y_semaforo():
    micro = "Microservicios independientes"
    runs = [_run("b1", "clinica_base", clinica()),
            _run("r1", "clinica_repeticion", clinica()), _run("r2", "clinica_repeticion", clinica()),
            _run("r3", "clinica_repeticion", clinica(arq=micro)),
            _run("p1", "clinica_parafraseado", clinica(caso="clinica_parafraseado")),
            _run("pii", "clinica_con_pii", clinica(caso="clinica_con_pii", arq=micro, veredicto="no_viable")),
            _run("mono", "erp_mono", clinica(arq=micro)),       # otra configuración: no cuenta en P1
            _run("sim", "clinica_base", clinica(arq=micro), proveedor="simulado")]
    r = m.resumen_calidad(runs, REF, linea_base={"kpi": {"P1": {"valor": 70.0}}})
    k = r["kpi"]
    assert r["runs_analizados"] == 7 and r["runs_simulados_excluidos"] == 1 and not r["simulado"]
    # P1 solo con proyectos canónicos: base (3/3) + repeticiones (3/3, 3/3, 2/3); no entran la variante
    # con PII ni el run de otra configuración (erp_mono)
    assert (k["P1"]["valor"], k["P1"]["semaforo"], k["P1"]["linea_base"], k["P1"]["runs"]) == (91.7, "verde", 70.0, 4)
    assert (k["C1"]["valor"], k["C1"]["semaforo"]) == (50.0, "rojo")
    assert (k["C2"]["valor"], k["C2"]["semaforo"]) == (100.0, "verde")
    assert k["P2"]["valor"] == 100.0 and k["P3"]["valor"] is None
    pii = next(e for e in r["precision_por_escenario"] if e["escenario"] == "clinica_con_pii")
    assert pii["pct"] == pytest.approx(33.3)
    con_sim = m.resumen_calidad(runs, REF, incluir_simulados=True)
    assert con_sim["simulado"] and con_sim["kpi"]["P1"]["runs"] == 5
    assert m.cuenta_para_p1(None) and m.cuenta_para_p1("erp_repeticion") and not m.cuenta_para_p1("marketplace_panel_7")


def test_semaforo_de_calidad():
    assert [m.semaforo("P2", v) for v in (95, 90, 84.9)] == ["verde", "ambar", "rojo"]
    assert m.semaforo("P1", None) is None and m.semaforo("L1", 10) is None


def test_endpoint_de_calidad_con_el_motor_simulado(tmp_path):
    pool = pool_simulado()
    servicio = ServicioDelphi(RunStore(tmp_path), pool, motor_simulado(pool), muestreo_s=60)
    with TestClient(crear_app(servicio)) as api:
        api.post("/runs", params={"escenario": "clinica_base"},
                 json={"proyecto": ejemplos_proyectos()[0], "expertos": list(NUCLEO)})
        servicio.esperar_cola()
        solo_reales = api.get("/metricas/calidad").json()
        con_sim = api.get("/metricas/calidad", params={"incluir_simulados": "true", "escenario": "clinica_base"}).json()
        vacio = api.get("/metricas/calidad", params={"escenario": "otro", "incluir_simulados": "true"}).json()
    assert solo_reales["runs_analizados"] == 0 and solo_reales["runs_simulados_excluidos"] == 1
    estado = json.loads((RAIZ / "data" / "evaluacion" / "gold.json").read_text(encoding="utf-8"))["estado"]
    assert con_sim["runs_analizados"] == 1 and con_sim["simulado"] and con_sim["gold_estado"] == estado
    assert set(con_sim["kpi"]) == {"P1", "P2", "P3", "C1", "C2"}
    assert con_sim["kpi"]["P2"]["valor"] is not None and con_sim["convergencia"][0]["rondas"]
    assert vacio["runs_analizados"] == 0
