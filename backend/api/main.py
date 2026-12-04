"""API FastAPI del Panel Delphi (README §4.2).

    uvicorn backend.api.main:app --reload          # LLM reales según el .env
    DELPHI_SIMULADO=true uvicorn backend.api.main:app   # LLM falsos: demo sin keys

Ejecuta un análisis a la vez: los runs nuevos esperan en cola y un hilo trabajador los
corre con DelphiEngine. La cancelación es por bandera: el motor la revisa entre pasos.
Variables opcionales: DELPHI_OUTPUTS (carpeta de runs), DELPHI_PARALELO (expertos que responden
a la vez, 5 por defecto), DELPHI_PAUSA (segundos entre el inicio de un experto y el siguiente,
5 por defecto) y DELPHI_PAUSA_SIMULADO (latencia ficticia por experto).

Observabilidad (EP3): cada run escribe su telemetría en metricas.jsonl y la API la expone en
GET /runs/{id}/metricas, GET /metricas/resumen (operación) y GET /metricas/calidad (precisión y
consistencia frente a data/evaluacion/gold.json, o DELPHI_GOLD). Variables: DELPHI_LOG_FORMATO (json | texto,
json por defecto), DELPHI_MUESTREO (segundos entre muestras de CPU y RAM, 2 por defecto),
DELPHI_SIMULADO_ERRORES (probabilidad de un 429 simulado por experto, 0 por defecto),
DELPHI_LINEA_BASE (resumen JSON de la corrida de referencia; por defecto
outputs/observabilidad/linea_base.json si existe) y DELPHI_MODELOS_INFO (JSON con límites de
tokens por minuto y precios por modelo; por defecto data/escenarios/modelos.json si existe).
"""
from __future__ import annotations

import json
import logging
import os
import queue
import re
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse, Response

from backend.api.store import RunStore
from backend.delphi import kpi_operacion, metricas as calidad, recorte
from backend.delphi import observabilidad as obs
from backend.delphi.asesor import asesor_simulado, preparar_ficha
from backend.delphi.config import RAIZ, ModelPool
from backend.delphi.conocimiento import BaseConocimiento, EmbedderOpenAI
from backend.delphi.engine import DelphiEngine, RunCancelado, RunError, elegir_moderador
from backend.delphi.experts import NUCLEO, listar_expertos, sugerir_panel
from backend.delphi.models import ConfigRun, EstadoRun, EventoDelphi, InformeDelphi, Proyecto
from backend.delphi.project_loader import parsear_markdown
from backend.delphi.simulado import crear_simulacion, pool_simulado

AVISO_SIMULADO = "Ejecución simulada: LLM falsos, los resultados son ficticios."
PATRON_ESCENARIO = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,59}$")


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def asesor_real(pool: ModelPool, base: BaseConocimiento, dir_runs: Path) -> Callable[[Any, str], dict]:
    """El Asesor normativo con el modelo del Moderador; guarda la ficha en la carpeta del run."""
    def preparar(proyecto: Any, run_id: str) -> dict:
        moderadores = pool.get_llm("moderador")            # una key para cada agente del Asesor
        return preparar_ficha(proyecto, elegir_moderador(moderadores, 0), base,
                              dir_runs / run_id / "ficha_contexto.md", run_id, elegir_moderador(moderadores, 1))
    return preparar


def motor_real(pool: ModelPool, pausa: float, paralelo: int = 1,
               asesor: Callable[[Any, str], dict] | None = None) -> Callable[[ConfigRun], DelphiEngine]:
    def crear(config: ConfigRun) -> DelphiEngine:
        llm_para = pool.para_run(config)
        return DelphiEngine(llm_para, pausa_entre_expertos=pausa, paralelo=paralelo,
                            modelo_alternativo=pool.alternativo, avisos=pool.avisos, asesor=asesor)
    return crear


def motor_simulado(pool: ModelPool, pausa: float = 0.0,
                   asesor: Callable[[Any, str], dict] | None = None,
                   tasa_error: float = 0.0) -> Callable[[ConfigRun], DelphiEngine]:
    def crear(config: ConfigRun) -> DelphiEngine:
        llm_para = pool.para_run(config)
        ejecutar, moderador = crear_simulacion(semilla=config.seed or 7, pausa=pausa, tasa_error=tasa_error)
        return DelphiEngine(llm_para, ejecutar, moderador, avisos=[AVISO_SIMULADO, *pool.avisos], asesor=asesor)
    return crear


class ServicioDelphi:
    """Cola de análisis: valida, encola, ejecuta de a uno y registra todo en el RunStore."""

    def __init__(self, store: RunStore, pool: ModelPool, crear_motor: Callable[[ConfigRun], DelphiEngine],
                 memoria: BaseConocimiento | None = None, muestreo_s: float = 2.0,
                 linea_base: Path | None = None, modelos_info: Path | None = None):
        """`memoria`: donde se recuerda cada análisis terminado (memoria institucional de largo plazo).

        `muestreo_s`: cada cuánto se mide CPU y RAM durante un run. `linea_base` y `modelos_info`
        son JSON opcionales para el resumen de métricas (ver el docstring del módulo).
        """
        self.store, self.pool = store, pool
        self._crear_motor = crear_motor
        self._memoria = memoria
        self._muestreo = muestreo_s
        self._linea_base = linea_base
        self._modelos_info = modelos_info
        self._cola: queue.Queue[str] = queue.Queue()
        self._cancelados: set[str] = set()
        self._lock = threading.Lock()
        threading.Thread(target=self._trabajar, daemon=True, name="delphi-motor").start()

    # ----- peticiones -----
    def validar(self, config: ConfigRun) -> None:
        """Reglas Delphi del README §1.5 que Pydantic no expresa. Lanza ValueError."""
        validos = {e["id"] for e in listar_expertos()}
        panel = config.expertos
        if len(set(panel)) != len(panel) or not set(panel) <= validos:
            raise ValueError("El panel tiene expertos repetidos o desconocidos.")
        if not set(NUCLEO) <= set(panel) or not 5 <= len(panel) <= 7:
            raise ValueError("El panel debe incluir los cinco expertos del núcleo y hasta dos opcionales.")
        if not 2 <= config.min_rondas <= config.max_rondas <= 3:
            raise ValueError("Las rondas deben cumplir 2 ≤ mínimo ≤ máximo ≤ 3.")
        if not 0 <= config.umbral_iqr <= 4 or not 0 < config.umbral_consenso_global <= 1:
            raise ValueError("Revisa los umbrales: IQR entre 0 y 4, consenso global mayor que 0 y hasta 1.")
        self.pool.planificar(panel, config.asignacion_modelos, config.seed, config.modelos_manual)

    def crear(self, config: ConfigRun, escenario: str | None = None) -> EstadoRun:
        self.validar(config)
        if escenario is not None and not PATRON_ESCENARIO.match(escenario):
            raise ValueError("El escenario solo admite minúsculas, números, guiones y guiones bajos (máx. 60).")
        estado = self.store.crear(config, escenario)
        self._cola.put(estado.run_id)
        return estado

    def cancelar(self, run_id: str) -> EstadoRun:
        estado = self.store.obtener(run_id)
        if estado.estado in ("en_cola", "ejecutando"):
            with self._lock:
                self._cancelados.add(run_id)
        if estado.estado == "en_cola":       # aún no empezó: se cancela aquí mismo
            self.store.registrar_evento(run_id, "run_cancelado", {"motivo": "Cancelado antes de empezar."})
            return self.store.actualizar(run_id, estado="cancelado", finalizado=_ahora())
        return estado

    def _cancelado(self, run_id: str) -> bool:
        with self._lock:
            return run_id in self._cancelados

    def _meta(self, motor: DelphiEngine, config: ConfigRun) -> dict[str, Any]:
        """Configuración del run que explica sus métricas (registro "meta" de metricas.jsonl)."""
        proveedores = set(obs.proveedores_de(self.pool).values())
        modelos = {}
        for experto in config.expertos:
            try:
                modelos[experto] = str(getattr(motor._llm_para(experto), "model", "desconocido"))
            except Exception:
                modelos[experto] = None
        return {"simulado": proveedores == {"simulado"}, "paralelo": getattr(motor, "_paralelo", None),
                "pausa_s": getattr(motor, "_pausa", None), "expertos": len(config.expertos),
                "asignacion": config.asignacion_modelos, "min_rondas": config.min_rondas,
                "max_rondas": config.max_rondas, "umbral_iqr": config.umbral_iqr, "modelos": modelos,
                "recortar_ronda_k": recorte.activo()}   # la línea base se mide sin el recorte

    # ----- métricas -----
    def _json_opcional(self, ruta: Path | None) -> dict:
        if ruta is None or not ruta.exists():
            return {}
        try:
            return json.loads(ruta.read_text(encoding="utf-8"))
        except ValueError:
            logging.getLogger("delphi").warning("No se pudo leer %s", ruta)
            return {}

    def resumen_metricas(self, escenarios: set[str] | None = None, run_ids: set[str] | None = None) -> dict[str, Any]:
        """KPI de operación de los runs del historial (filtrados por escenario o por id)."""
        info = self._json_opcional(self._modelos_info)
        precios = {m: d for m, d in info.items() if isinstance(d, dict)}
        limites = {m: d["tpm"] for m, d in precios.items() if d.get("tpm")}
        runs, registros_por_run = [], {}
        for estado in self.store.listar():
            if run_ids and estado.run_id not in run_ids:
                continue
            escenario = self.store.escenario(estado.run_id)
            if escenarios and escenario not in escenarios:
                continue
            registros = self.store.metricas(estado.run_id)
            if not registros:
                continue                                # run anterior a la telemetría
            eventos = [e.model_dump(mode="json") for e in self.store.eventos(estado.run_id)]
            runs.append(kpi_operacion.resumen_run(registros, eventos, estado.model_dump(mode="json"), precios))
            registros_por_run[estado.run_id] = registros
        resumen = kpi_operacion.resumen_global(runs, registros_por_run, self._json_opcional(self._linea_base) or None,
                                               limites, obs.proveedores_de(self.pool))
        return {"generado": _ahora().isoformat(), **resumen}

    def resumen_calidad(self, escenarios: set[str] | None = None, run_ids: set[str] | None = None,
                        incluir_simulados: bool = False) -> dict[str, Any]:
        """KPI de calidad (P1-P3, C1-C2) frente al gold. La línea base sale de la clave 'calidad' del
        mismo JSON de línea base que usa el resumen de operación."""
        ruta_gold = os.environ.get("DELPHI_GOLD")
        referencia = calidad.cargar_referencia(RAIZ, Path(ruta_gold) if ruta_gold else None)
        runs = []
        for estado in self.store.listar():
            escenario = self.store.escenario(estado.run_id)
            if (run_ids and estado.run_id not in run_ids) or (escenarios and escenario not in escenarios):
                continue
            registros = self.store.metricas(estado.run_id)
            if not registros:
                continue                                # run anterior a la telemetría
            informe = None
            if estado.estado == "finalizado":
                try:
                    informe = self.store.informe(estado.run_id).model_dump(mode="json")
                except (OSError, ValueError):       # informe ausente o corrupto: el run cuenta sin precisión
                    logging.getLogger("delphi").warning("Run %s finalizado sin informe legible", estado.run_id)
            runs.append({"run_id": estado.run_id, "escenario": escenario, "estado": estado.estado, "informe": informe,
                         "registros": registros,
                         "eventos": [e.model_dump(mode="json") for e in self.store.eventos(estado.run_id)]})
        base = self._json_opcional(self._linea_base).get("calidad") or None
        resumen = calidad.resumen_calidad(runs, referencia, base, incluir_simulados)
        return {"generado": _ahora().isoformat(), **resumen}

    # ----- hilo trabajador -----
    def _trabajar(self) -> None:
        while True:
            run_id = self._cola.get()
            try:
                self._ejecutar(run_id)
            finally:
                self._cola.task_done()

    def esperar_cola(self) -> None:
        """Bloquea hasta que no queden runs pendientes (para tests y scripts)."""
        self._cola.join()

    def _ejecutar(self, run_id: str) -> None:
        estado = self.store.obtener(run_id)
        if estado.estado != "en_cola":
            return
        self.store.actualizar(run_id, estado="ejecutando")
        try:
            motor = self._crear_motor(estado.config)
            telemetria = obs.Telemetria(self.store.ruta_metricas(run_id), run_id, self.store.escenario(run_id),
                                        obs.proveedores_de(self.pool), self._meta(motor, estado.config),
                                        self._muestreo)
            with telemetria.activa():
                informe = motor.run(run_id, estado.config, self.store.agregar_evento,
                                    lambda: self._cancelado(run_id))
            self.store.guardar_informe(run_id, informe)
            if self._memoria is not None:
                try:
                    self._memoria.recordar(informe, run_id)
                except Exception as error:      # la memoria no debe hacer fallar un análisis terminado
                    logging.getLogger("delphi").warning("No se pudo guardar en la memoria: %s", error)
            self.store.actualizar(run_id, estado="finalizado", finalizado=_ahora())
        except RunCancelado:
            self.store.actualizar(run_id, estado="cancelado", finalizado=_ahora())
        except Exception as error:
            if not isinstance(error, RunError):      # RunError ya emitió su evento
                self.store.registrar_evento(run_id, "error", {"mensaje": str(error)})
            self.store.actualizar(run_id, estado="error", finalizado=_ahora())


def _verdadero(nombre: str) -> bool:
    return os.getenv(nombre, "false").strip().lower() in {"1", "true", "yes", "si", "sí"}


def servicio_por_defecto() -> ServicioDelphi:
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ / ".env")
    except ModuleNotFoundError:
        pass
    # Qué experto responde, los reintentos y las esperas; en JSON, con el run y el span activos.
    obs.configurar_logging(os.getenv("DELPHI_LOG_FORMATO", "json").strip().lower())
    dir_runs = Path(os.getenv("DELPHI_OUTPUTS", RAIZ / "outputs" / "runs"))
    store = RunStore(dir_runs)
    observacion = {"muestreo_s": float(os.getenv("DELPHI_MUESTREO", "2")),
                   "linea_base": Path(os.getenv("DELPHI_LINEA_BASE", RAIZ / "outputs" / "observabilidad" / "linea_base.json")),
                   "modelos_info": Path(os.getenv("DELPHI_MODELOS_INFO", RAIZ / "data" / "escenarios" / "modelos.json"))}
    con_asesor = os.getenv("DELPHI_ASESOR", "true").strip().lower() not in {"0", "false", "no"}
    if _verdadero("DELPHI_SIMULADO"):
        pool = pool_simulado()
        # Sin embeddings (búsqueda por palabras, sin red) y con memoria aparte: los análisis ficticios
        # no deben aparecer como "lecciones" en la memoria real.
        base = BaseConocimiento(None, dir_memoria=RAIZ / "outputs" / "memoria_simulada")
        return ServicioDelphi(store, pool, motor_simulado(pool, float(os.getenv("DELPHI_PAUSA_SIMULADO", "0.3")),
                                                          asesor_simulado(base) if con_asesor else None,
                                                          float(os.getenv("DELPHI_SIMULADO_ERRORES", "0"))),
                              base, **observacion)
    pool = ModelPool.desde_env()
    base = BaseConocimiento(EmbedderOpenAI.desde_env())
    return ServicioDelphi(store, pool, motor_real(pool, float(os.getenv("DELPHI_PAUSA", "5")),
                                                  int(os.getenv("DELPHI_PARALELO", "5")),
                                                  asesor_real(pool, base, dir_runs) if con_asesor else None),
                          base, **observacion)


def crear_app(servicio: ServicioDelphi | None = None) -> FastAPI:
    @asynccontextmanager
    async def ciclo(app: FastAPI):
        if app.state.servicio is None:
            app.state.servicio = servicio_por_defecto()
        yield

    app = FastAPI(title="Panel Delphi API", version="1.0", lifespan=ciclo)
    app.state.servicio = servicio

    def srv(request: Request) -> ServicioDelphi:
        return request.app.state.servicio

    def run_o_404(request: Request, run_id: str) -> EstadoRun:
        try:
            return srv(request).store.obtener(run_id)
        except KeyError:
            raise HTTPException(404, "No se encontró la ejecución solicitada.") from None

    def finalizado(request: Request, run_id: str) -> None:
        if run_o_404(request, run_id).estado != "finalizado":
            raise HTTPException(409, "El informe estará disponible cuando la ejecución termine correctamente.")

    @app.get("/modelos")
    def modelos(request: Request) -> list[dict[str, str]]:
        return srv(request).pool.listar_modelos()

    @app.get("/expertos")
    def expertos() -> list[dict[str, Any]]:
        return listar_expertos()

    @app.post("/panel/sugerir")
    def panel_sugerido(proyecto: dict[str, Any] = Body(...)) -> list[dict[str, str]]:
        try:
            return sugerir_panel(proyecto)
        except (ValueError, TypeError) as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/proyectos/parsear")
    def parsear(texto: str = Body(..., media_type="application/json")) -> Proyecto:
        try:
            return parsear_markdown(texto)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/runs")
    def crear_run(request: Request, config: ConfigRun,
                  escenario: str | None = Query(None, description="Etiqueta del escenario de prueba (EP3)")
                  ) -> dict[str, str]:
        try:
            return {"run_id": srv(request).crear(config, escenario).run_id}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/runs")
    def listar_runs(request: Request) -> list[EstadoRun]:
        return srv(request).store.listar()

    @app.get("/runs/{run_id}")
    def obtener_run(request: Request, run_id: str) -> EstadoRun:
        return run_o_404(request, run_id)

    @app.get("/runs/{run_id}/eventos")
    def eventos(request: Request, run_id: str, desde: int = 0) -> list[EventoDelphi]:
        run_o_404(request, run_id)
        return srv(request).store.eventos(run_id, desde)

    @app.post("/runs/{run_id}/cancelar")
    def cancelar(request: Request, run_id: str) -> EstadoRun:
        run_o_404(request, run_id)
        return srv(request).cancelar(run_id)

    @app.get("/runs/{run_id}/informe", response_model=None)
    def informe(request: Request, run_id: str,
                formato: Literal["json", "md"] = "json") -> InformeDelphi | PlainTextResponse:
        finalizado(request, run_id)
        if formato == "md":
            return PlainTextResponse(srv(request).store.informe_md(run_id), media_type="text/markdown; charset=utf-8")
        return srv(request).store.informe(run_id)

    @app.get("/runs/{run_id}/metricas")
    def metricas(request: Request, run_id: str, tipo: str | None = None) -> list[dict[str, Any]]:
        """Telemetría del run (metricas.jsonl), opcionalmente de un solo tipo: llm, fase, espera…"""
        run_o_404(request, run_id)
        registros = srv(request).store.metricas(run_id)
        return [r for r in registros if r.get("tipo") == tipo] if tipo else registros

    @app.get("/metricas/resumen")
    def resumen_metricas(request: Request, escenario: str | None = None, runs: str | None = None) -> dict[str, Any]:
        """KPI de operación (E1-E2, L1-L3, R1-R3) con su semáforo, por modelo y por escenario.

        `escenario` y `runs` aceptan varios valores separados por coma.
        """
        separar = lambda texto: {v.strip() for v in texto.split(",") if v.strip()} if texto else None
        return srv(request).resumen_metricas(separar(escenario), separar(runs))

    @app.get("/metricas/calidad")
    def resumen_calidad(request: Request, escenario: str | None = None, runs: str | None = None,
                        incluir_simulados: bool = False) -> dict[str, Any]:
        """KPI de calidad (P1-P3, C1-C2) frente al gold, con detalle de precisión, consistencia y errores.

        Por defecto excluye los runs simulados (los KPI de calidad se miden con modelos reales);
        `incluir_simulados=true` los suma para probar el dashboard.
        """
        separar = lambda texto: {v.strip() for v in texto.split(",") if v.strip()} if texto else None
        return srv(request).resumen_calidad(separar(escenario), separar(runs), incluir_simulados)

    @app.get("/runs/{run_id}/adr.zip")
    def adr_zip(request: Request, run_id: str) -> Response:
        finalizado(request, run_id)
        return Response(srv(request).store.adr_zip(run_id), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="adr-{run_id}.zip"'})

    return app


app = crear_app()
