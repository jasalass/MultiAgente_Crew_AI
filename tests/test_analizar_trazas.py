"""Detectores de scripts/analizar_trazas.py con trazas sintéticas.

Cada detector tiene un caso que lo dispara y otro que no (para no inventar hallazgos). Los
problemas conocidos de la EP2 (README §9) se reproducen con datos de la misma forma.
"""
from __future__ import annotations

import json
from pathlib import Path

from backend.delphi import kpi_operacion as kpi
from backend.delphi.asesor import verificar_ficha
from scripts import analizar_trazas as at

T0 = "2026-11-24T15:00:00+00:00"


def llm(nombre="experto.arquitectura", modelo="gemini", ronda=1, resultado="ok", latencia_ms=5000, chars=1000,
        proveedor="google", intento=1):
    return {"tipo": "llm", "nombre": nombre, "modelo": modelo, "proveedor": proveedor, "ronda": ronda,
            "resultado": resultado, "latencia_ms": latencia_ms, "chars_entrada": chars, "intento": intento}


def fase(nombre, segundos, ronda=None):
    return {"tipo": "fase", "nombre": nombre, "latencia_ms": segundos * 1000, "ronda": ronda, "resultado": "ok"}


def eventos_de(duracion_s=100, extra=()):
    fin = f"2026-11-24T15:{duracion_s // 60:02d}:{duracion_s % 60:02d}+00:00"
    return [{"tipo": "run_iniciado", "timestamp": T0, "payload": {}}, *extra,
            {"tipo": "run_finalizado", "timestamp": fin, "payload": {}}]


def run(registros, eventos=None, estado="finalizado", informe=None, escenario=None, run_id="r1"):
    eventos = eventos_de() if eventos is None else eventos
    return {"run_id": run_id, "escenario": escenario, "estado": estado, "informe": informe, "eventos": eventos,
            "registros": registros, "simulado": False,
            "kpi": kpi.resumen_run(registros, eventos, {"run_id": run_id, "estado": estado})}


def ids(hallazgos):
    return [h.id for h in hallazgos]


# ---------------------------------------------------------------- problemas conocidos de la EP2

def test_backoff_que_infla_la_duracion():
    registros = [llm(), llm(resultado="http_429"), {"tipo": "espera", "espera_backoff_ms": 30000, "resultado": "http_429"}]
    [h] = at.detectar_backoff([run(registros)])
    assert h.severidad == "alta" and "30 %" in h.titulo and "http_429 (1)" in h.evidencia[1] and "gemini (1)" in h.evidencia[2]
    poco = [llm(), {"tipo": "espera", "espera_backoff_ms": 5000, "resultado": "http_429"}]
    assert at.detectar_backoff([run(poco)]) == []


def test_perdida_de_familia_por_413_desde_la_ronda_2():
    r1 = [llm("experto.a", "gemini", 1, proveedor="google"), llm("experto.b", "gpt-oss", 1, proveedor="groq"),
          llm("experto.c", "llama", 1, proveedor="meta")]
    r2 = [llm("experto.a", "gemini", 2, proveedor="google", chars=1800),
          llm("experto.b", "gpt-oss", 2, resultado="http_413", proveedor="groq", chars=1800),
          {"tipo": "cambio_modelo", "cambio_modelo": {"de": "gpt-oss", "a": "gemini", "motivo": "http_413"}},
          llm("experto.b", "gemini", 2, proveedor="google", chars=1800), llm("experto.c", "llama", 2, proveedor="meta", chars=1800)]
    [h] = at.detectar_perdida_de_familia([run(r1 + r2)])
    assert "3 → 2 familias" in h.evidencia[0] and "http_413 (1)" in h.evidencia[1] and "×1.80" in h.evidencia[2]
    assert "413" in h.causa_raiz
    sin_perdida = r1 + [llm("experto.a", "gemini", 2), llm("experto.b", "gpt-oss", 2, proveedor="groq"),
                        llm("experto.c", "llama", 2, proveedor="meta")]
    assert at.detectar_perdida_de_familia([run(sin_perdida)]) == []


def _informe_con_consenso(*consensos):
    return {"rondas": [{"ronda": i + 1, "porcentaje_consenso": c, "estadisticas": []} for i, c in enumerate(consensos)]}


def test_consenso_demasiado_facil():
    altos = [run([llm()], informe=_informe_con_consenso(1.0, 1.0), escenario="clinica_base", run_id="a"),
             run([llm()], informe=_informe_con_consenso(0.96), escenario="erp_base", run_id="b")]
    [h] = at.detectar_consenso_facil(altos)
    assert "2 de 2" in h.evidencia[0] and "4 puntos" in h.evidencia[2] and "umbral_iqr" in h.correccion
    discrimina = [run([llm()], informe=_informe_con_consenso(c), run_id=str(c)) for c in (0.6, 0.7, 0.96)]
    assert at.detectar_consenso_facil(discrimina) == []


def test_riesgos_con_menciones_saturadas():
    def con_riesgos(*menciones):
        return run([llm()], informe={"panel": ["a", "b", "c", "d", "e"],
                                     "riesgos": [{"descripcion": "x", "menciones": m} for m in menciones]})
    [h] = at.detectar_riesgos_saturados([con_riesgos(5, 5, 5, 5)])
    assert "4 de 4" in h.evidencia[0] and "bigramas" in h.correccion
    assert at.detectar_riesgos_saturados([con_riesgos(5, 5, 5, 2)]) == []


# ---------------------------------------------------------------- cuellos de botella y errores

def _rondas_con_lento(lento_s, otros_s, chars_lento=1000):
    registros = []
    for ronda in (1, 2, 3):
        registros += [fase("delegacion.seguridad", lento_s, ronda), fase("delegacion.cloud", otros_s, ronda),
                      llm("experto.seguridad", "llama", ronda, latencia_ms=lento_s * 1000, chars=chars_lento),
                      llm("experto.cloud", "gemini", ronda, latencia_ms=otros_s * 1000)]
    return registros


def test_experto_mas_lento_por_modelo_o_por_prompt():
    [h] = at.detectar_experto_lento([run(_rondas_con_lento(20, 5))])
    assert "3 de 3" in h.evidencia[0] and "llama" in h.causa_raiz
    [h] = at.detectar_experto_lento([run(_rondas_con_lento(20, 5, chars_lento=3000))])
    assert "prompt" in h.causa_raiz and "3000" in h.evidencia[-1]


def test_latencias_empatadas_no_inventan_un_experto_lento():
    # en modo simulado todo dura 0 s y experto_mas_lento se queda con el primero
    assert at.detectar_experto_lento([run(_rondas_con_lento(0, 0))]) == []
    assert at.detectar_experto_lento([run(_rondas_con_lento(5.5, 5))]) == []      # 10 % más lento: no basta


def test_fase_dominante():
    registros = [llm(), fase("run", 100), fase("asesor", 45), fase("ronda_1", 50)]
    [h] = at.detectar_fase_dominante([run(registros)])
    assert h.id == "H-fase-asesor" and h.severidad == "alta"
    assert at.detectar_fase_dominante([run([llm(), fase("run", 100), fase("asesor", 10), fase("ronda_1", 85)])]) == []


def test_errores_por_modelo_con_causa_segun_el_tipo():
    registros = [llm(modelo="gpt-oss")] * 6 + [llm(modelo="gpt-oss", resultado="http_413")] * 4 + [llm()] * 10
    [h] = at.detectar_errores_por_modelo([run(registros)])
    assert h.id == "H-errores-gpt-oss" and h.severidad == "alta" and "tokens por minuto" in h.causa_raiz


def test_json_invalido_por_modelo():
    registros = []
    for i in range(6):
        registros += [llm(f"experto.e{i}", "gemma", 1), {"tipo": "validacion", "nombre": f"experto.e{i}", "ronda": 1,
                                                          "intento": 1, "resultado": "ok" if i < 4 else "json_invalido"}]
    [h] = at.detectar_json_invalido([run(registros)])
    assert "gemma: 67 %" in h.evidencia[0] and h.severidad == "alta"


def test_runs_fallidos_e_incompletos():
    error = run([llm(resultado="incompleto")], estado="error", run_id="x",
                eventos=[{"tipo": "error", "payload": {"mensaje": "Timeout del proveedor"}}])
    [h] = at.detectar_runs_fallidos([error, run([llm()])])
    assert "1 de 2" in h.titulo and any("Timeout del proveedor" in e for e in h.evidencia)
    [h] = at.detectar_llamadas_incompletas([error])
    assert h.runs == ["x"]


def test_citas_sin_respaldo():
    registro = [{"herramienta": "consultar_ley_21719", "resultados": [
        "Ley 19.628 art. 16 bis (Datos personales sensibles relativos a la salud), parte 1/3, texto según la Ley 21.719"]}]
    ficha, avisos = verificar_ficha("- [Ley 19.628 art. 16 bis (Datos personales sensibles relativos a la salud)]\n"
                                    "- [Ley 19.628 art. 99 (Inventado)]", registro)
    evento = {"tipo": "contexto_preparado", "payload": {"ficha": ficha, "consultas": registro, "advertencias": avisos}}
    [h] = at.detectar_citas_sin_respaldo([run([llm()], eventos=[evento])])
    assert "1 de 2" in h.titulo and h.severidad == "media"


# ---------------------------------------------------------------- informe, carga y CLI

def test_analizar_ordena_por_severidad_y_lista_lo_que_no_encontro():
    registros = [llm(modelo="gpt-oss")] * 6 + [llm(modelo="gpt-oss", resultado="http_429")] * 4 \
        + [{"tipo": "espera", "espera_backoff_ms": 15000, "resultado": "http_429"}]
    hallazgos, sin = at.analizar([run(registros)])
    assert [h.severidad for h in hallazgos] == sorted((h.severidad for h in hallazgos), key=at.SEVERIDADES.index)
    assert "Consenso demasiado fácil" in sin and len(hallazgos) + len(sin) >= len(at.DETECTORES)
    md = at.a_markdown(hallazgos, sin, [run(registros)], 0, 0)
    assert "## Resumen" in md and "H-backoff" in md and "DATOS SIMULADOS" not in md
    assert "No hay runs" in at.a_markdown([], [], [], 3, 7)


def _carpeta(raiz: Path, nombre: str, estado: str, registros: list[dict] | None):
    d = raiz / nombre
    d.mkdir(parents=True)
    (d / "estado.json").write_text(json.dumps({"run_id": nombre, "estado": estado}), encoding="utf-8")
    (d / "etiquetas.json").write_text(json.dumps({"escenario": "clinica_base"}), encoding="utf-8")
    if registros is not None:
        (d / "metricas.jsonl").write_text("\n".join(json.dumps(r) for r in registros) + "\n{cortada", encoding="utf-8")
    return d


def test_la_carga_es_de_solo_lectura_y_omite_runs_sin_telemetria(tmp_path):
    en_curso = _carpeta(tmp_path, "en_curso", "ejecutando", [llm(proveedor="simulado")])
    _carpeta(tmp_path, "viejo", "finalizado", None)
    antes = (en_curso / "estado.json").read_text(encoding="utf-8")
    runs, sin_telemetria = at.cargar_runs(tmp_path)
    assert sin_telemetria == 1 and [r["run_id"] for r in runs] == ["en_curso"]
    assert runs[0]["simulado"] and runs[0]["escenario"] == "clinica_base"
    assert (en_curso / "estado.json").read_text(encoding="utf-8") == antes    # RunStore lo marcaría como error


def test_cli_excluye_simulados_y_escribe_md_y_json(tmp_path):
    _carpeta(tmp_path / "runs", "sim", "finalizado", [llm(proveedor="simulado")])
    _carpeta(tmp_path / "runs", "real", "error", [llm()])
    md, js = tmp_path / "h.md", tmp_path / "h.json"
    assert at.main(["--runs", str(tmp_path / "runs"), "--salida", str(md), "--json", str(js)]) == 0
    datos = json.loads(js.read_text(encoding="utf-8"))
    assert datos["runs"] == ["real"] and not datos["simulado"]
    assert "H-fallidos" in [h["id"] for h in datos["hallazgos"]] and "1 simulados" in md.read_text(encoding="utf-8")
    at.main(["--runs", str(tmp_path / "runs"), "--salida", str(md), "--incluir-simulados"])
    assert "DATOS SIMULADOS" in md.read_text(encoding="utf-8")
