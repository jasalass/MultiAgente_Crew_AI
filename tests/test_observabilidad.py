"""Telemetría (observabilidad.py), KPI de operación, endpoints de métricas y script de escenarios.

Sin keys ni red: las llamadas "reales" de CrewAI van a un servidor local compatible con OpenAI.
"""
import io
import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import ServicioDelphi, crear_app, motor_simulado
from backend.api.store import RunStore
from backend.delphi import kpi_operacion as kpi
from backend.delphi import observabilidad as obs
from backend.delphi.engine import con_reintentos
from backend.delphi.experts import NUCLEO
from backend.delphi.moderador_prompts import ROLE
from backend.delphi.simulado import pool_simulado
from frontend.mocks import ejemplos_proyectos

RAIZ = Path(__file__).resolve().parents[1]


def _leer(ruta):
    return obs.leer(ruta)


@pytest.fixture
def tel(tmp_path):
    return obs.Telemetria(tmp_path / "metricas.jsonl", "run-1", "clinica_base", {"modelo-x": "Groq"},
                          {"paralelo": 5}, muestreo_s=60)


# ----- spans, contexto y registros -------------------------------------------------------

def test_sin_run_activo_no_se_escribe_nada(tmp_path):
    with obs.span("ronda_1", ronda=1) as span_id:
        obs.registrar_llm("experto.cloud", "m", "prompt", "respuesta", 10)
        obs.registrar_validacion(True)
        obs.registrar_espera(30, "http_429")
    assert span_id is None and not list(tmp_path.iterdir())


def test_spans_anidados_arman_el_arbol_con_ronda_latencia_y_resultado(tel):
    with tel.activa():
        with obs.span("run"):
            with obs.span("ronda_1", ronda=1):
                with obs.span("delegacion.cloud", agente="experto.cloud"):
                    obs.registrar_llm(obs.agente_actual(), "modelo-x", "p" * 400, "r" * 40, 1200)
            with pytest.raises(RuntimeError):
                with obs.span("informe"):
                    raise RuntimeError("Error code: 429 rate limit")
    registros = {r["nombre"]: r for r in _leer(tel.ruta) if r["tipo"] != "meta"}
    assert [r for r in _leer(tel.ruta) if r["tipo"] == "meta"][0]["meta"] == {"paralelo": 5}
    raiz = next(r for r in _leer(tel.ruta) if r["tipo"] == "fase" and r["nombre"] == "run")
    ronda, delegacion, llm = registros["ronda_1"], registros["delegacion.cloud"], registros["experto.cloud"]
    assert raiz["padre"] is None and ronda["padre"] == raiz["span_id"] and delegacion["padre"] == ronda["span_id"]
    assert llm["padre"] == delegacion["span_id"] and llm["ronda"] == 1 and delegacion["ronda"] == 1
    assert llm["proveedor"] == "Groq" and llm["latencia_ms"] == 1200 and llm["tokens_estimados"] is True
    assert (llm["tokens_entrada"], llm["tokens_salida"]) == (100, 10) and llm["escenario"] == "clinica_base"
    assert registros["informe"]["resultado"] == "http_429"


def test_los_hilos_con_copy_context_heredan_el_run_y_escriben_lineas_validas(tel):
    with tel.activa():
        with obs.span("ronda_2", ronda=2) as ronda:
            with ThreadPoolExecutor(max_workers=8) as hilos:
                for n in range(40):
                    hilos.submit(copy_context().run, obs.registrar_llm, f"experto.e{n}", "modelo-x", "x", "y", 5)
    llm = [r for r in _leer(tel.ruta) if r["tipo"] == "llm"]
    assert len(llm) == 40 and {r["padre"] for r in llm} == {ronda} and {r["ronda"] for r in llm} == {2}
    assert len({r["span_id"] for r in _leer(tel.ruta)}) == len(_leer(tel.ruta))      # ids únicos


def test_los_eventos_de_inicio_y_fin_se_juntan_en_cualquier_orden(tel):
    from datetime import datetime, timedelta, timezone
    t0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
    fin = {"momento": t0 + timedelta(seconds=2), "nombre": "experto.qa", "modelo": "modelo-x", "padre": None,
           "ronda": 1, "intento": 1, "resultado": "ok", "uso": (50, 20), "chars_entrada": 0, "chars_salida": 0}
    with tel.activa():
        tel.evento_llm("c1", "fin", fin)                       # el fin llega antes que el inicio
        tel.evento_llm("c1", "inicio", {"momento": t0, "chars_entrada": 200})
        tel.evento_llm("c2", "inicio", {"momento": t0, "chars_entrada": 10})   # nunca termina
    llm = [r for r in _leer(tel.ruta) if r["tipo"] == "llm"]
    completa = next(r for r in llm if r["nombre"] == "experto.qa")
    assert completa["latencia_ms"] == 2000 and (completa["tokens_entrada"], completa["tokens_salida"]) == (50, 20)
    assert completa["tokens_estimados"] is False and completa["chars_entrada"] == 200
    assert any(r["resultado"] == "incompleto" for r in llm)


def test_con_reintentos_numera_los_intentos_y_registra_la_espera(tel):
    llamadas = []

    def accion():
        llamadas.append(obs.intento_actual())
        if len(llamadas) < 3:
            raise RuntimeError("Error code: 429 - rate limit")
        return "ok"

    with tel.activa(), obs.etiqueta("experto.cloud"):
        assert con_reintentos(accion, dormir=lambda s: None) == "ok"
    esperas = [r for r in _leer(tel.ruta) if r["tipo"] == "espera"]
    assert llamadas == [1, 2, 3]
    assert [r["espera_backoff_ms"] for r in esperas] == [30_000, 60_000]
    assert {r["nombre"] for r in esperas} == {"backoff.experto.cloud"} and {r["resultado"] for r in esperas} == {"http_429"}


def test_la_telemetria_no_guarda_prompts_ni_respuestas(tel):
    with tel.activa():
        obs.registrar_llm("experto.seguridad", "modelo-x", "RUT 12.345.678-5 de Juana", "respuesta secreta", 3)
    texto = tel.ruta.read_text(encoding="utf-8")
    assert "12.345.678-5" not in texto and "secreta" not in texto
    llm = next(r for r in _leer(tel.ruta) if r["tipo"] == "llm")
    assert llm["chars_entrada"] == len("RUT 12.345.678-5 de Juana") and len(llm["sha256_entrada"]) == 16


def test_el_muestreo_de_recursos_escribe_cpu_y_ram(tmp_path):
    tel = obs.Telemetria(tmp_path / "m.jsonl", "r", muestreo_s=0.02)
    with tel.activa():
        threading.Event().wait(0.15)
    recursos = [r for r in _leer(tel.ruta) if r["tipo"] == "recurso"]
    assert recursos and all(r["rss_mb"] > 0 for r in recursos)


@pytest.mark.parametrize("mensaje, resultado", [
    ("Error code: 429 - Rate limit reached", "http_429"),
    ("Request too large for model", "http_413"),
    # el 413 de Groq trae code "rate_limit_exceeded": no debe confundirse con un 429
    ("Error code: 413 - {'error': {'message': 'Request too large for model `openai/gpt-oss-20b` ... tokens per "
     "minute (TPM): Limit 8000, Requested 9120', 'type': 'tokens', 'code': 'rate_limit_exceeded'}}", "http_413"),
    ("Error code: 404 - model not found", "http_404"),
    ("Error code: 503 - overloaded", "http_5xx"),
    ("Request timed out", "timeout"),
    ("algo raro", "error"),
])
def test_clasificar_error(mensaje, resultado):
    assert obs.clasificar_error(RuntimeError(mensaje)) == resultado
    assert obs.clasificar_error(ValueError("Respuesta inválida")) == "json_invalido"


def test_el_modelo_se_registra_con_el_nombre_del_env(tmp_path):
    tel = obs.Telemetria(tmp_path / "m.jsonl", "r", proveedores={"openai/gpt-oss-20b": "Groq", "gemini-2.5-flash": "Google"})
    assert tel.modelo("openai/gpt-oss-20b") == "openai/gpt-oss-20b"         # GPT-OSS conserva su prefijo
    assert tel.modelo("openai/gemini-2.5-flash") == "gemini-2.5-flash"      # el prefijo de protocolo se quita
    assert tel.modelo("gemini-2.5-flash") == "gemini-2.5-flash"
    assert obs.Telemetria(tmp_path / "x.jsonl", "r").modelo("openai/otro") == "otro"


def test_nombre_de_la_llamada_segun_agente_y_rol():
    assert obs.nombre_llm("experto.cloud", "Arquitecto cloud") == "experto.cloud"
    assert obs.nombre_llm("experto.cloud", ROLE) == "moderador.delegar"
    assert obs.nombre_llm("moderador.continuar", None) == "moderador.continuar"
    assert obs.nombre_llm("asesor", "Redactor de la ficha de contexto") == "asesor.redactor"
    assert obs.nombre_llm("asesor", "Investigador normativo") == "asesor.investigador"
    assert obs.nombre_llm(None, None) == "llm"


def test_logs_json_con_run_y_span(tel):
    registro = obs.configurar_logging("json")
    manejador = next(h for h in registro.handlers if getattr(h, "_delphi", False))
    salida = io.StringIO()
    anterior = manejador.setStream(salida)
    try:
        with tel.activa(), obs.span("ronda_1", ronda=1) as span_id:
            logging.getLogger("delphi").warning("Límite de tasa: espero %d s", 30)
    finally:
        manejador.setStream(anterior)
        obs.configurar_logging("texto")
    linea = json.loads(salida.getvalue().strip().splitlines()[-1])
    assert linea["mensaje"] == "Límite de tasa: espero 30 s" and linea["nivel"] == "WARNING"
    assert linea["run_id"] == "run-1" and linea["span_id"] == span_id


# ----- llamadas reales de CrewAI contra un servidor local ------------------------------

class _OpenAIFalso(BaseHTTPRequestHandler):
    def do_POST(self):
        cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if "caido" in cuerpo.get("model", ""):
            self._json(404, {"error": {"message": "The model `caido` does not exist", "type": "not_found"}})
            return
        self._json(200, {"id": "c1", "object": "chat.completion", "created": 0, "model": cuerpo.get("model"),
                         "choices": [{"index": 0, "finish_reason": "stop",
                                      "message": {"role": "assistant", "content": '{"continuar": false}'}}],
                         "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}})

    def _json(self, codigo, datos):
        texto = json.dumps(datos).encode()
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(texto)))
        self.end_headers()
        self.wfile.write(texto)

    def log_message(self, *_):
        pass


@pytest.fixture
def servidor_openai():
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), _OpenAIFalso)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{servidor.server_address[1]}/v1"
    servidor.shutdown()


def test_el_bus_de_crewai_registra_latencia_tokens_y_fallas(tmp_path, servidor_openai):
    from crewai import LLM
    tel = obs.Telemetria(tmp_path / "m.jsonl", "r", muestreo_s=60,
                         proveedores={"modelo-sano": "Local", "openai/gpt-oss-20b": "Groq"})
    sano = LLM(model="openai/modelo-sano", api_key="no-se-usa", base_url=servidor_openai, max_retries=0)
    gpt_oss = LLM(model="openai/openai/gpt-oss-20b", api_key="no-se-usa", base_url=servidor_openai, max_retries=0)
    caido = LLM(model="openai/modelo-caido", api_key="no-se-usa", base_url=servidor_openai, max_retries=0)
    with tel.activa():
        with obs.span("decision_moderador", agente="moderador.continuar") as padre:
            assert "continuar" in str(sano.call("¿Seguimos?"))
            gpt_oss.call("¿Seguimos?")
            with pytest.raises(Exception):
                caido.call("¿Seguimos?")
    llm = [r for r in _leer(tel.ruta) if r["tipo"] == "llm"]
    ok = next(r for r in llm if r["resultado"] == "ok")
    assert ok["nombre"] == "moderador.continuar" and ok["modelo"] == "modelo-sano" and ok["proveedor"] == "Local"
    assert (ok["tokens_entrada"], ok["tokens_salida"], ok["tokens_estimados"]) == (11, 7, False)
    assert ok["padre"] == padre and ok["latencia_ms"] is not None and ok["latencia_ms"] >= 0
    assert next(r for r in llm if r["modelo"] == "modelo-caido")["resultado"] == "http_404"
    assert next(r for r in llm if "gpt-oss" in r["modelo"])["proveedor"] == "Groq"
    assert {r["modelo"] for r in llm} == {"modelo-sano", "openai/gpt-oss-20b", "modelo-caido"}


# ----- KPI de operación ------------------------------------------------------------------

def _r(tipo, nombre, **campos):
    return {"tipo": tipo, "nombre": nombre, "run_id": "r1", "escenario": "erp_base", **campos}


def _run_sintetico():
    registros = [_r("meta", "run", meta={"paralelo": 5})]
    for n, latencia in enumerate([10_000, 20_000, 40_000, 25_000]):
        registros.append(_r("llm", "experto.cloud", modelo="m1", proveedor="Groq", latencia_ms=latencia,
                            tokens_entrada=1000, tokens_salida=200, resultado="ok", ronda=1,
                            inicio=f"2026-12-01T10:00:{n * 10:02d}Z"))
    registros += [
        _r("llm", "experto.qa", modelo="m2", proveedor="Google", latencia_ms=500, tokens_entrada=0,
           tokens_salida=0, resultado="http_429", ronda=1, inicio="2026-12-01T10:00:05Z"),
        _r("espera", "backoff.experto.qa", espera_backoff_ms=30_000),
        _r("fase", "delegacion.cloud", ronda=1, latencia_ms=45_000),
        _r("fase", "delegacion.qa", ronda=1, latencia_ms=60_000),
        _r("fase", "ronda_1", ronda=1, latencia_ms=61_000),
        _r("validacion", "experto.cloud", intento=1, resultado="ok"),
        _r("validacion", "experto.qa", intento=1, resultado="json_invalido"),
        _r("validacion", "experto.qa", intento=2, resultado="ok"),
        _r("cambio_modelo", "experto.qa", cambio_modelo={"de": "m2", "a": "m1"}),
        _r("recurso", "proceso", cpu_pct=20.0, rss_mb=300.0),
        _r("recurso", "proceso", cpu_pct=40.0, rss_mb=512.0),
    ]
    eventos = [{"tipo": "run_iniciado", "timestamp": "2026-12-01T10:00:00Z"},
               {"tipo": "run_finalizado", "timestamp": "2026-12-01T10:05:00Z"}]
    return registros, eventos


def test_resumen_de_un_run():
    registros, eventos = _run_sintetico()
    r = kpi.resumen_run(registros, eventos, {"run_id": "r1", "estado": "finalizado"},
                        {"m1": {"usd_millon_entrada": 1.0, "usd_millon_salida": 2.0}})
    assert r["llamadas"] == 5 and r["errores"] == 1 and r["errores_por_tipo"] == {"http_429": 1}
    assert r["duracion_s"] == 300 and r["backoff_s"] == 30 and r["cambios_modelo"] == 1
    assert r["latencia_experto_s"]["p95"] == pytest.approx(37.75) and r["latencia_experto_s"]["p50"] == 22.5
    assert r["experto_mas_lento"] == {1: {"experto": "qa", "latencia_s": 60.0}}
    assert r["json_valido_primer_intento_pct"] == 50.0 and r["rss_pico_mb"] == 512.0 and r["cpu_media_pct"] == 30.0
    assert r["tpm_pico"] == {"m1": 4800, "m2": 0} and r["costo_usd"] == pytest.approx(0.0056)
    assert r["fases_s"] == {"ronda_1": 61.0} and r["simulado"] is False


def test_resumen_global_con_semaforos_y_linea_base():
    registros, eventos = _run_sintetico()
    run = kpi.resumen_run(registros, eventos, {"run_id": "r1", "estado": "finalizado"})
    cancelado = {**kpi.resumen_run([], [], {"run_id": "r2", "estado": "cancelado"}), "escenario": "erp_base"}
    fallido = {**kpi.resumen_run([], [], {"run_id": "r3", "estado": "error"}), "escenario": "erp_base"}
    base = {"kpi": {"R1": {"valor": 8000}, "L2": {"valor": 9.0}}}
    g = kpi.resumen_global([run, cancelado, fallido], {"r1": registros}, base, {"m1": 6000})
    k = g["kpi"]
    assert k["E1"]["valor"] == 20.0 and k["E1"]["semaforo"] == "rojo"
    assert k["E2"]["valor"] == 50.0 and k["E2"]["semaforo"] == "rojo"            # el cancelado no cuenta
    assert k["L1"]["valor"] == pytest.approx(37.75) and k["L1"]["semaforo"] == "ambar" and k["L1"]["modelo"] == "m1"
    assert k["L2"]["valor"] == 5.0 and k["L2"]["semaforo"] == "verde" and k["L2"]["linea_base"] == 9.0
    assert k["L3"]["valor"] == 10.0 and k["L3"]["semaforo"] == "verde"
    assert k["R1"]["valor"] == 4800 and k["R1"]["cambio_pct"] == -40.0 and k["R1"]["semaforo"] == "verde"
    assert k["R2"]["valor"] == 5 and k["R3"]["valor"] == 512.0
    m1 = next(m for m in g["por_modelo"] if m["modelo"] == "m1")
    assert m1["tpm_pct_limite"] == 80.0 and m1["proveedor"] == "Groq"
    assert g["por_escenario"][0]["runs"] == 3 and g["por_escenario"][0]["finalizados"] == 1


def test_l3_no_suma_las_esperas_en_paralelo():
    # 5 expertos esperan 60 s a la vez y uno más espera 30 s después: 90 s de reloj, no 330 s
    registros = [_r("espera", "backoff", espera_backoff_ms=60_000, inicio="2026-12-01T10:00:10Z") for _ in range(5)]
    registros.append(_r("espera", "backoff", espera_backoff_ms=30_000, inicio="2026-12-01T10:01:30Z"))
    eventos = [{"tipo": "run_iniciado", "timestamp": "2026-12-01T10:00:00Z"},
               {"tipo": "run_finalizado", "timestamp": "2026-12-01T10:03:00Z"}]
    run = kpi.resumen_run(registros, eventos, {"run_id": "r1", "estado": "finalizado"})
    assert (run["backoff_s"], run["espera_acumulada_s"]) == (90.0, 330.0)
    assert kpi.resumen_global([run], {"r1": registros})["kpi"]["L3"]["valor"] == 50.0
    assert kpi.tiempo_en_espera_s([_r("espera", "b", espera_backoff_ms=5000)]) == (5.0, 5.0)   # sin hora


def test_semaforos_y_percentil():
    assert [kpi.semaforo("E1", v) for v in (5, 6, 15, 16)] == ["verde", "ambar", "ambar", "rojo"]
    assert [kpi.semaforo("E2", v) for v in (95, 80, 79)] == ["verde", "ambar", "rojo"]
    assert kpi.semaforo("R1", 100) is None and kpi.semaforo("E1", None) is None
    assert [kpi.semaforo_r1(v) for v in (-25, -5, 0, None)] == ["verde", "ambar", "rojo", None]
    assert kpi.percentil([1, 2, 3, 4], 50) == 2.5 and kpi.percentil([], 95) is None
    assert set(kpi.METAS) == set(kpi.NOMBRES)


# ----- API ---------------------------------------------------------------------------------

@pytest.fixture
def servicio(tmp_path):
    pool = pool_simulado()
    return ServicioDelphi(RunStore(tmp_path), pool, motor_simulado(pool, tasa_error=0.5), muestreo_s=60)


def _config(**extra):
    return {"proyecto": ejemplos_proyectos()[0], "expertos": list(NUCLEO), **extra}


def test_endpoints_de_metricas_con_el_motor_simulado(servicio):
    with TestClient(crear_app(servicio)) as api:
        base = api.post("/runs", params={"escenario": "clinica_base"}, json=_config()).json()["run_id"]
        otro = api.post("/runs", json=_config()).json()["run_id"]
        assert api.post("/runs", params={"escenario": "Con Espacios"}, json=_config()).status_code == 422
        servicio.esperar_cola()

        registros = api.get(f"/runs/{base}/metricas").json()
        tipos = {r["tipo"] for r in registros}
        assert {"meta", "fase", "llm", "validacion"} <= tipos
        assert registros[0]["meta"]["simulado"] is True and registros[0]["escenario"] == "clinica_base"
        assert registros[0]["meta"]["recortar_ronda_k"] is False
        nombres = {r["nombre"] for r in registros if r["tipo"] == "fase"}
        assert {"run", "cuestionario", "ronda_1", "ronda_2", "agregacion", "informe", "delegacion.cloud"} <= nombres
        llm = api.get(f"/runs/{base}/metricas", params={"tipo": "llm"}).json()
        assert llm and {r["tipo"] for r in llm} == {"llm"} and {r["proveedor"] for r in llm} == {"simulado"}
        assert any(r["resultado"] == "http_429" for r in llm) and any(r["intento"] == 2 for r in llm)
        assert api.get("/runs/no-existe/metricas").status_code == 404

        resumen = api.get("/metricas/resumen", params={"escenario": "clinica_base"}).json()
        assert resumen["runs_analizados"] == 1 and resumen["simulado"] is True
        assert set(resumen["kpi"]) == {"E1", "E2", "L1", "L2", "L3", "R1", "R2", "R3"}
        assert resumen["kpi"]["E2"]["valor"] == 100.0 and resumen["kpi"]["E1"]["valor"] > 0
        todos = api.get("/metricas/resumen").json()
        assert {r["run_id"] for r in todos["runs"]} == {base, otro}
        assert api.get("/metricas/resumen", params={"runs": otro}).json()["runs"][0]["escenario"] is None


def test_el_resumen_compara_con_la_linea_base(tmp_path):
    base = tmp_path / "linea_base.json"
    base.write_text(json.dumps({"kpi": {"R1": {"valor": 1_000_000}}}), encoding="utf-8")
    pool = pool_simulado()
    servicio = ServicioDelphi(RunStore(tmp_path / "runs"), pool, motor_simulado(pool), muestreo_s=60, linea_base=base)
    with TestClient(crear_app(servicio)) as api:
        api.post("/runs", json=_config())
        servicio.esperar_cola()
        r1 = api.get("/metricas/resumen").json()["kpi"]["R1"]
    assert r1["linea_base"] == 1_000_000 and r1["cambio_pct"] < -20 and r1["semaforo"] == "verde"


# ----- script de escenarios ----------------------------------------------------------------

def test_script_de_escenarios_corre_omite_y_consolida(servicio, tmp_path):
    from scripts import correr_escenarios as ce
    matriz = ce.cargar_matriz()
    entradas = ce.seleccionar(matriz, ["clinica_base", "erp_mono", "clinica_con_pii"])
    mensajes = []
    with TestClient(crear_app(servicio)) as api:
        def esperar(_s):
            servicio.esperar_cola()
        ejecuciones = ce.correr(api, entradas, matriz["config_base"], raiz=RAIZ,
                                intervalo=0, informar=mensajes.append, dormir=esperar)
        resumen = ce.consolidar(api, ejecuciones)
    estados = {e["escenario"]: e["estado"] for e in ejecuciones}
    pii_existe = (RAIZ / "data/proyectos/variantes/clinica_con_pii.md").exists()
    assert estados["clinica_base"] == "finalizado" and estados["erp_mono"] == "finalizado"
    assert estados["clinica_con_pii"] == ("finalizado" if pii_existe else "omitido")
    assert next(e for e in ejecuciones if e["escenario"] == "erp_mono")["config"]["asignacion_modelos"] == "mono"
    assert {e["escenario"] for e in resumen["por_escenario"]} >= {"clinica_base", "erp_mono"}

    salida = tmp_path / "salida"
    ce.guardar(resumen, ejecuciones, salida)
    for archivo in ("resumen.json", "resumen.md", "kpi.csv", "modelos.csv", "escenarios.csv", "runs.csv", "ejecuciones.json"):
        assert (salida / archivo).exists()
    md = (salida / "resumen.md").read_text(encoding="utf-8")
    assert "DATOS SIMULADOS" in md and "KPI-L2" in md and "KPI de calidad" in md and "KPI-P1" in md
    assert set(resumen["calidad"]["kpi"]) == {"P1", "P2", "P3", "C1", "C2"} and resumen["calidad"]["runs_analizados"] >= 2
    assert "calidad" in (salida / "kpi.csv").read_text(encoding="utf-8")
    destino = tmp_path / "linea_base.json"
    assert ce.guardar_linea_base(salida, destino) == destino
    assert "P1" in json.loads(destino.read_text(encoding="utf-8"))["calidad"]["kpi"]   # lo que lee /metricas/calidad
    with pytest.raises(FileExistsError):
        ce.guardar_linea_base(salida, destino)
    with pytest.raises(ValueError):
        ce.seleccionar(matriz, ["no_existe"])


# ----- intentos tras un cambio de modelo (KPI-P2) ------------------------------------------

def test_tras_un_cambio_de_modelo_la_respuesta_de_respaldo_no_es_primer_intento(tmp_path):
    from types import SimpleNamespace

    from backend.delphi.engine import DelphiEngine
    from backend.delphi.models import ConfigRun
    from backend.delphi.simulado import BASE, crear_simulacion

    valido = json.dumps({"respuestas": [{"item_id": i, "puntaje": v, "justificacion": "Razonable."}
                                        for i, v in BASE.items()], "riesgos_detectados": ["Plazo ajustado"]})
    malo = SimpleNamespace(model="modelo-malo", call=lambda prompt: "no es JSON")
    bueno = SimpleNamespace(model="modelo-bueno", call=lambda prompt: valido)
    llms = {"cloud": malo}
    _, moderador = crear_simulacion()

    def ejecutar(moderador_llm, expertos, llms_ronda, prompts, al_responder=None, **_):
        salida = {e["id"]: (valido if llms_ronda[e["id"]] is not malo else "no es JSON") for e in expertos}
        for e in expertos:
            al_responder(e["id"], salida[e["id"]])
        return salida

    motor = DelphiEngine(lambda i: llms.get(i, bueno), ejecutar, moderador,
                         modelo_alternativo=lambda i, caido=False: bueno)
    config = ConfigRun(proyecto=ejemplos_proyectos()[0], expertos=list(NUCLEO), min_rondas=2, max_rondas=2)
    tel = obs.Telemetria(tmp_path / "m.jsonl", "r", muestreo_s=60)
    with tel.activa():
        motor.run("r", config, lambda e: None, lambda: False)

    validaciones = [(r["ronda"], r["intento"], r["resultado"]) for r in _leer(tel.ruta)
                    if r["tipo"] == "validacion" and r["nombre"] == "experto.cloud"]
    # ronda 1: el modelo malo falla al primer intento y en su reintento; el de respaldo responde en el 3.º
    assert validaciones == [(1, 1, "json_invalido"), (1, 2, "json_invalido"), (1, 3, "ok"), (2, 1, "ok")]
    resumen = kpi.resumen_run(_leer(tel.ruta))
    assert resumen["json_valido_primer_intento_pct"] == 90.0          # 9 de 10 primeras respuestas válidas
