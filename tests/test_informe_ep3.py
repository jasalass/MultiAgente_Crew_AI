"""Informe EP3: reunión gold antes de la línea base, datos y figuras del informe, y exportación."""
import json
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.api.main import ServicioDelphi, crear_app, motor_simulado
from backend.api.store import RunStore
from backend.delphi.config import RAIZ
from backend.delphi.simulado import pool_simulado
from scripts import correr_escenarios as ce
from scripts import datos_informe as di
from scripts import exportar_informe as ei


# ----- reunión gold antes de la línea base -----------------------------------------------------

def _gold(tmp_path, estado):
    gold = json.loads((RAIZ / "data" / "evaluacion" / "gold.json").read_text(encoding="utf-8"))
    gold["estado"] = estado
    ruta = tmp_path / f"gold_{estado}.json"
    ruta.write_text(json.dumps(gold, ensure_ascii=False), encoding="utf-8")
    return ruta


def test_la_linea_base_exige_el_gold_validado(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("DELPHI_GOLD", str(_gold(tmp_path, "borrador")))
    assert ce.main(["--guardar-linea-base"]) == 2
    assert "reunión gold" in capsys.readouterr().out
    estado, huella = ce.estado_gold()
    assert estado == "borrador" and len(huella) == 64
    monkeypatch.setenv("DELPHI_GOLD", str(_gold(tmp_path, "validado")))
    assert ce.estado_gold()[0] == "validado" and ce.estado_gold()[1] != huella


def test_p1_queda_oculto_mientras_el_gold_esta_en_borrador(capsys):
    calidad = {"gold_estado": "borrador", "kpi": {
        "P1": {"id": "KPI-P1", "nombre": "Acierto", "valor": 25.0, "semaforo": "rojo"},
        "P2": {"id": "KPI-P2", "nombre": "JSON", "valor": 100.0, "semaforo": "verde"}}}
    resumen = {"runs_analizados": 0, "kpi": {}, "calidad": calidad, "por_modelo": [], "por_escenario": [], "runs": []}
    md = ce.informe_md(resumen, [])
    assert ce.OCULTO in md and "| KPI-P1 | Acierto | 25.0" not in md and "| KPI-P2 | JSON | 100.0" in md
    ce.imprimir(resumen)
    salida = capsys.readouterr().out
    assert ce.OCULTO in salida and "25.0" not in salida
    calidad["gold_estado"] = "validado"
    assert "| KPI-P1 | Acierto | 25.0" in ce.informe_md(resumen, [])


def test_recalcular_calidad_con_el_gold_validado_sin_repetir_los_analisis(tmp_path, monkeypatch):
    pool = pool_simulado()
    servicio = ServicioDelphi(RunStore(tmp_path / "runs"), pool, motor_simulado(pool), muestreo_s=60)
    monkeypatch.setenv("DELPHI_GOLD", str(_gold(tmp_path, "borrador")))
    matriz = ce.cargar_matriz()
    with TestClient(crear_app(servicio, api_key="")) as api:
        ejecuciones = ce.correr(api, ce.seleccionar(matriz, ["erp_base"]), matriz["config_base"], raiz=RAIZ,
                                intervalo=0, informar=lambda _m: None, dormir=lambda _s: servicio.esperar_cola())
        resumen = ce.consolidar(api, ejecuciones)
        salida = tmp_path / "s14"
        ce.guardar(resumen, ejecuciones, salida)
        assert resumen["calidad"]["gold_estado"] == "borrador"
        monkeypatch.setenv("DELPHI_GOLD", str(_gold(tmp_path, "validado")))
        recalculado = ce.recalcular_calidad(api, salida)
    assert recalculado["calidad"]["gold_estado"] == "validado"
    assert recalculado["calidad"]["gold_sha256"] != resumen["calidad"]["gold_sha256"]
    guardado = json.loads((salida / "resumen.json").read_text(encoding="utf-8"))
    assert guardado["calidad"]["gold_estado"] == "validado" and guardado["kpi"] == resumen["kpi"]


# ----- datos y figuras del informe ---------------------------------------------------------------

def _corrida(carpeta: Path, runs: Path, run_id: str, *, p1: float, tokens: int, simulado: bool = False,
             gold: str = "a" * 64) -> Path:
    carpeta.mkdir(parents=True)
    kpi = {"E1": {"id": "KPI-E1", "nombre": "Errores", "valor": 12.0, "semaforo": "ambar"},
           "R1": {"id": "KPI-R1", "nombre": "Tokens", "valor": tokens, "semaforo": None}}
    resumen = {"simulado": simulado, "runs_analizados": 1, "kpi": kpi,
               "por_modelo": [{"modelo": "openai/gpt-oss-20b", "proveedor": "Groq", "llamadas": 10,
                               "errores_cada_100": 10.0, "p95_s": 35.0, "tokens_entrada": tokens, "tokens_salida": 0}],
               "por_escenario": [{"escenario": "erp_base", "runs": 1, "finalizados": 1, "duracion_media_min": 7.5,
                                  "tokens_medios": tokens, "errores_cada_100": 12.0, "backoff_medio_s": 3.0}],
               "runs": [{"run_id": run_id, "errores_por_tipo": {"http_413": 2}, "cambios_modelo": 1}],
               "seguridad": {"S1": {"id": "KPI-S1", "nombre": "Fugas", "valor": 0, "semaforo": "verde"}},
               "calidad": {"gold_estado": "validado", "gold_sha256": gold, "simulado": simulado,
                           "kpi": {"P1": {"id": "KPI-P1", "nombre": "Acierto", "valor": p1, "semaforo": "rojo"}}}}
    (carpeta / "resumen.json").write_text(json.dumps(resumen), encoding="utf-8")
    (carpeta / "ejecuciones.json").write_text(json.dumps(
        [{"escenario": "erp_base", "estado": "finalizado", "run_id": run_id}]), encoding="utf-8")
    registros = [
        {"tipo": "fase", "nombre": "ronda_1", "inicio": "2026-12-04T10:00:00.000Z", "latencia_ms": 60000},
        {"tipo": "llm", "nombre": "experto.cloud", "modelo": "openai/gpt-oss-20b", "resultado": "ok",
         "inicio": "2026-12-04T10:00:01.000Z", "latencia_ms": 30000},
        {"tipo": "llm", "nombre": "experto.devops", "modelo": "openai/gpt-oss-20b", "resultado": "http_413",
         "inicio": "2026-12-04T10:00:02.000Z", "latencia_ms": 1000},
        {"tipo": "espera", "nombre": "backoff.experto.devops", "inicio": "2026-12-04T10:00:03.000Z", "latencia_ms": 5000},
    ]
    (runs / run_id).mkdir(parents=True)
    (runs / run_id / "metricas.jsonl").write_text("\n".join(json.dumps(r) for r in registros), encoding="utf-8")
    return carpeta


def test_datos_informe_completa_la_tabla_y_genera_las_figuras(tmp_path):
    runs = tmp_path / "runs"
    base = _corrida(tmp_path / "s14", runs, "r-base", p1=50.0, tokens=100_000)
    final = _corrida(tmp_path / "s16", runs, "r-final", p1=87.5, tokens=75_000)
    informe = tmp_path / "informe.md"
    shutil.copy(RAIZ / "docs" / "observabilidad" / "informe.md", informe)
    original = informe.read_text(encoding="utf-8")
    r = di.generar(base, final, runs=runs, informe=informe, datos=tmp_path / "datos.md", figuras=tmp_path / "fig")
    texto = informe.read_text(encoding="utf-8")
    assert r["filas_kpi"] == 15
    fila_p1 = next(l for l in texto.splitlines() if l.startswith("| P1 |"))
    assert "50,0 % (rojo)" in fila_p1 and "87,5 % (rojo)" in fila_p1          # texto, no emoji (PDF)
    assert "| R1 |" in texto and "100.000" in texto and "75.000" in texto
    assert "sin medición" in next(l for l in texto.splitlines() if l.startswith("| C1 |"))
    # Solo cambian las filas de KPI: el resto del informe, con sus [EQUIPO], queda igual.
    distintas = [a for a, b in zip(original.splitlines(), texto.splitlines()) if a != b]
    assert len(distintas) == 15 and all(l.split("|")[1].strip() in di.ORDEN for l in distintas)
    # Idempotente: volver a correrlo no cambia nada.
    di.generar(base, final, runs=runs, informe=informe, datos=tmp_path / "datos.md", figuras=tmp_path / "fig")
    assert informe.read_text(encoding="utf-8") == texto
    nombres = {f.name for f in r["figuras"]}
    assert nombres == {"kpi_calidad.png", "latencia_modelo.png", "tokens_escenario.png", "traza_run.png", "errores_modelo.png"}
    assert all((tmp_path / "fig" / n).stat().st_size > 5000 for n in nombres)
    datos = (tmp_path / "datos.md").read_text(encoding="utf-8")
    assert "| R1 | Tokens | −20 % | 100.000 | 75.000 | −25 % |" in datos
    assert "| http_413 | 2 | 2 |" in datos and not r["avisos"]


def test_datos_informe_rechaza_datos_simulados_y_avisa_si_cambio_el_gold(tmp_path):
    runs = tmp_path / "runs"
    base = _corrida(tmp_path / "s14", runs, "r-base", p1=50.0, tokens=100_000, gold="a" * 64)
    final = _corrida(tmp_path / "s16", runs, "r-final", p1=87.5, tokens=75_000, gold="b" * 64)
    simulada = _corrida(tmp_path / "sim", runs, "r-sim", p1=10.0, tokens=1, simulado=True)
    with pytest.raises(SystemExit):
        di.generar(base, simulada, runs=runs, informe=tmp_path / "no.md", datos=tmp_path / "d.md", figuras=tmp_path / "f")
    r = di.generar(base, final, runs=runs, informe=tmp_path / "no.md", datos=tmp_path / "d.md", figuras=tmp_path / "f")
    assert any("versiones distintas del gold" in a for a in r["avisos"])


# ----- exportación a Word/PDF -----------------------------------------------------------------

def test_anchos_de_tabla_proporcionales_y_notas_fuera_en_la_entrega():
    md = "> nota de trabajo\n\n| A | Descripción larga |\n|---|---|\n| x | " + "y" * 40 + " |\n"
    entrega = ei.preparar(md, entrega=True)
    assert "nota de trabajo" not in entrega
    separador = next(l for l in entrega.splitlines() if l.startswith("|") and set(l) <= set("|-:"))
    columnas = [c for c in separador.strip("|").split("|")]
    assert len(columnas[1]) > len(columnas[0])                 # la columna larga recibe más ancho
    assert "nota de trabajo" in ei.preparar(md, entrega=False)


def test_pendientes_y_cuerpo_sin_anexos(tmp_path):
    texto = "# T\n\n[DATO] y [EQUIPO: algo]\n\n![](no_existe.png)\n\n## Anexo A. Referencias\n\nx\n"
    problemas = ei.pendientes(texto, tmp_path)
    assert "marcas sin completar: 1 [DATO], 1 [EQUIPO]" in problemas
    assert "imagen inexistente: no_existe.png" in problemas
    assert "Anexo" not in ei.cuerpo(texto)


@pytest.mark.skipif(not (shutil.which("pandoc") and (shutil.which("soffice") or shutil.which("libreoffice"))
                         and shutil.which("pdfinfo")), reason="requiere pandoc, LibreOffice y pdfinfo")
def test_exportar_informe_a_word_y_pdf(tmp_path):
    informe = tmp_path / "informe.md"
    informe.write_text("# Informe\n\nTexto.\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n## Anexo A. Referencias\n\nR.\n",
                       encoding="utf-8")
    r = ei.exportar(informe, tmp_path / "salida", entrega=True)
    assert r["docx"].exists() and r["pdf"].exists()
    assert r["paginas_cuerpo"] == 1 and r["paginas_total"] >= 1 and r["problemas"] == []
