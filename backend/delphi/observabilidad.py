"""Telemetría del Panel Delphi: spans, llamadas a LLM, recursos y logs estructurados (EP3, Juan).

Cada run escribe una línea JSON por registro en ``outputs/runs/<run_id>/metricas.jsonl``
(contrato del plan EP3, §3). Tipos de registro:

  meta           configuración del run (escenario, paralelismo, modelos)
  fase           una etapa del motor: run, asesor, cuestionario, ronda_k, delegacion.<experto>,
                 agregacion, informe…; ``padre`` arma el árbol (la traza en cascada del dashboard)
  llm            una llamada a un LLM, con latencia, tokens, intento y resultado
  herramienta    una herramienta de CrewAI (las consultas del Asesor normativo)
  validacion     si la salida de un LLM pasó la validación de JSON (``json_invalido`` si no)
  espera         el backoff ante un 429 o un error pasajero del proveedor
  cambio_modelo  un experto que pasa a otro modelo
  recurso        muestra periódica de CPU y RAM del proceso

Las llamadas reales se capturan con el bus de eventos de CrewAI (LLMCall*Event): incluye a
los expertos, al Moderador dentro de cada Crew, al Asesor y las llamadas directas ``llm.call``.
Los handlers del bus corren en otro hilo, pero CrewAI les copia el contexto (``contextvars``),
así que ven el run, el span padre y el agente activos al momento de la llamada.

Privacidad: nunca se guarda un prompt ni una respuesta, solo su largo y un hash SHA-256.
Sin un run activo (``Telemetria.activa``), todas las funciones de este módulo no hacen nada.
"""
from __future__ import annotations

import contextvars
import hashlib
import itertools
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.delphi.privacidad import canarios_de, contar_canarios, redactar_texto, resumen_error, sanear_datos

log = logging.getLogger("delphi")

ARCHIVO = "metricas.jsonl"

_telemetria: contextvars.ContextVar["Telemetria | None"] = contextvars.ContextVar("delphi_telemetria", default=None)
_span_actual: contextvars.ContextVar[str | None] = contextvars.ContextVar("delphi_span", default=None)
_agente: contextvars.ContextVar[str | None] = contextvars.ContextVar("delphi_agente", default=None)
_ronda: contextvars.ContextVar[int | None] = contextvars.ContextVar("delphi_ronda", default=None)
_intento: contextvars.ContextVar[int] = contextvars.ContextVar("delphi_intento", default=1)


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


def _iso(momento: datetime) -> str:
    return momento.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _hash(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8", "replace")).hexdigest()[:16]


def estimar_tokens(caracteres: int) -> int:
    """Aproximación de 4 caracteres por token, solo cuando el proveedor no informa el uso."""
    return max(0, round(caracteres / 4))


def _texto(valor: Any) -> str:
    if valor is None:
        return ""
    return valor if isinstance(valor, str) else json.dumps(valor, ensure_ascii=False, default=str)


def clasificar_error(error: Any) -> str:
    """Resultado de un span a partir del mensaje de error (mismos criterios que engine.py)."""
    if type(error).__name__ == "RunCancelado":
        return "cancelado"
    texto = str(error).lower()
    # El 413 va primero: Groq lo informa con el código "rate_limit_exceeded" aunque no sea un 429.
    if "error code: 413" in texto or "request too large" in texto:
        return "http_413"
    if "429" in texto or "rate limit" in texto or "rate_limit" in texto:
        return "http_429"
    if "404" in texto or "not found" in texto or "does not exist" in texto or "decommissioned" in texto:
        return "http_404"
    if any(s in texto for s in ("error code: 500", "error code: 502", "error code: 503", "internal error",
                                "overloaded", "unavailable")):
        return "http_5xx"
    if "timeout" in texto or "timed out" in texto:
        return "timeout"
    if isinstance(error, ValueError) or "json" in texto:
        return "json_invalido"
    return "error"


# ----- recursos del proceso --------------------------------------------------------------

try:                                                    # psutil es opcional: sin él no hay CPU/RAM
    import psutil
    _PROCESO = psutil.Process()
    _PROCESO.cpu_percent(None)                          # la primera lectura siempre es 0
except Exception:                                       # pragma: no cover - depende del entorno
    _PROCESO = None


def recursos() -> tuple[float | None, float | None]:
    """(CPU % del proceso desde la lectura anterior, RAM residente en MB)."""
    if _PROCESO is None:
        return None, None
    try:
        return round(_PROCESO.cpu_percent(None), 1), round(_PROCESO.memory_info().rss / 2 ** 20, 1)
    except Exception:                                   # pragma: no cover
        return None, None


# ----- el run activo ----------------------------------------------------------------------

class Telemetria:
    """Escritor de ``metricas.jsonl`` para UN run. Thread-safe."""

    def __init__(self, ruta: Path, run_id: str, escenario: str | None = None,
                 proveedores: Mapping[str, str] | None = None, meta: Mapping[str, Any] | None = None,
                 muestreo_s: float = 2.0):
        self.ruta = Path(ruta)
        self.run_id = run_id
        self.escenario = escenario
        self.canarios = canarios_de(escenario)          # KPI-S1: solo el escenario con PII plantada
        self.proveedores = dict(proveedores or {})
        self._meta = dict(meta or {})
        self._muestreo = muestreo_s
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._llamadas: dict[str, dict[str, Any]] = {}   # call_id -> partes del evento ya recibidas
        self._detener = threading.Event()

    # --- escritura ---
    def nuevo_id(self) -> str:
        with self._lock:
            return f"s-{next(self._ids):04d}"

    def escribir(self, tipo: str, nombre: str, **campos: Any) -> dict[str, Any]:
        cpu, rss = recursos()
        registro = {"run_id": self.run_id, "span_id": campos.pop("span_id", None) or self.nuevo_id(),
                    "padre": campos.pop("padre", _span_actual.get()), "tipo": tipo, "nombre": nombre,
                    "ronda": campos.pop("ronda", _ronda.get()), "escenario": self.escenario,
                    "modelo": None, "proveedor": None, "inicio": _iso(_ahora()), "latencia_ms": None,
                    "tokens_entrada": None, "tokens_salida": None, "tokens_estimados": None,
                    "intento": None, "resultado": "ok", "espera_backoff_ms": 0, "cambio_modelo": None,
                    "cpu_pct": cpu, "rss_mb": rss}
        registro.update(campos)
        registro = _minimizar_registro(registro)
        linea = json.dumps(registro, ensure_ascii=False, default=str)
        with self._lock:
            self.ruta.parent.mkdir(parents=True, exist_ok=True)
            with open(self.ruta, "a", encoding="utf-8") as archivo:
                archivo.write(linea + "\n")
        return registro

    def proveedor(self, modelo: str | None) -> str:
        return self.proveedores.get(modelo or "", "desconocido")

    def modelo(self, crudo: Any) -> str:
        """Nombre del modelo tal como está en el .env.

        CrewAI informa el modelo sin el prefijo de protocolo "openai/" que agrega crear_llm, pero un
        modelo cuyo nombre ya empieza con "openai/" (GPT-OSS en Groq) lo conserva: se busca primero
        el nombre tal cual y después sin el prefijo.
        """
        nombre = str(crudo or "desconocido")
        if nombre in self.proveedores:
            return nombre
        sin_prefijo = nombre.removeprefix("openai/")
        return sin_prefijo if sin_prefijo in self.proveedores or not self.proveedores else nombre

    # --- ciclo de vida ---
    @contextmanager
    def activa(self) -> Iterator["Telemetria"]:
        """Activa la telemetría en este contexto mientras corre el run."""
        instalar_listener_crewai()
        token = _telemetria.set(self)
        self.escribir("meta", "run", padre=None, **{"meta": self._meta})
        muestreador = threading.Thread(target=self._muestrear, daemon=True, name=f"recursos-{self.run_id}")
        muestreador.start()
        try:
            yield self
        finally:
            _vaciar_bus_crewai()
            self._cerrar_llamadas_pendientes()
            self._detener.set()
            muestreador.join(timeout=self._muestreo + 1)
            _telemetria.reset(token)

    def _muestrear(self) -> None:
        while not self._detener.wait(self._muestreo):
            self.escribir("recurso", "proceso", padre=None, ronda=None)

    # --- llamadas a LLM desde el bus de CrewAI ---
    def evento_llm(self, call_id: str, parte: str, datos: dict[str, Any]) -> None:
        """Junta el evento de inicio con el de fin o falla (pueden llegar en cualquier orden)."""
        with self._lock:
            partes = self._llamadas.setdefault(call_id, {})
            partes[parte] = datos
            completa = "inicio" in partes and ("fin" in partes)
            if completa:
                del self._llamadas[call_id]
        if completa:
            self._escribir_llm(partes["inicio"], partes["fin"])

    def _escribir_llm(self, inicio: dict[str, Any] | None, fin: dict[str, Any]) -> None:
        latencia = None
        if inicio is not None:
            latencia = round((fin["momento"] - inicio["momento"]).total_seconds() * 1000)
        chars_entrada = fin.get("chars_entrada") or (inicio or {}).get("chars_entrada") or 0
        uso = fin.get("uso")
        estimados = uso is None
        modelo = self.modelo(fin.get("modelo"))
        self.escribir(
            "llm", fin.get("nombre") or "llm", padre=fin.get("padre"), ronda=fin.get("ronda"),
            modelo=modelo, proveedor=self.proveedor(modelo),
            inicio=_iso((inicio or fin)["momento"]), latencia_ms=latencia,
            tokens_entrada=uso[0] if uso else estimar_tokens(chars_entrada),
            tokens_salida=uso[1] if uso else estimar_tokens(fin.get("chars_salida", 0)),
            tokens_estimados=estimados, intento=fin.get("intento"), resultado=fin.get("resultado", "error"),
            chars_entrada=chars_entrada, chars_salida=fin.get("chars_salida", 0),
            pii_en_prompt=max(fin.get("pii_en_prompt") or 0, (inicio or {}).get("pii_en_prompt") or 0)
            if self.canarios else None,
            sha256_entrada=fin.get("sha256_entrada") or (inicio or {}).get("sha256_entrada"))

    def _cerrar_llamadas_pendientes(self) -> None:
        with self._lock:
            pendientes, self._llamadas = self._llamadas, {}
        for partes in pendientes.values():
            if "fin" in partes:                         # llegó el fin sin el inicio
                self._escribir_llm(None, partes["fin"])
            else:                                       # empezó y nunca terminó (run cancelado o caído)
                inicio = partes["inicio"]
                self._escribir_llm(inicio, {**inicio, "resultado": "incompleto", "uso": None,
                                            "momento": _ahora(), "chars_salida": 0})


def actual() -> Telemetria | None:
    return _telemetria.get()


# ----- spans y etiquetas -------------------------------------------------------------------

@contextmanager
def span(nombre: str, tipo: str = "fase", *, agente: str | None = None, ronda: int | None = None,
         **atributos: Any) -> Iterator[str | None]:
    """Mide una etapa. Los spans y llamadas a LLM dentro de ella la tendrán como ``padre``.

    ``agente`` etiqueta las llamadas a LLM que ocurran dentro (p. ej. "moderador.cuestionario").
    """
    tel = _telemetria.get()
    tokens = []
    if agente is not None:
        tokens.append((_agente, _agente.set(agente)))
    if ronda is not None:
        tokens.append((_ronda, _ronda.set(ronda)))
    if tel is None:
        try:
            yield None
        finally:
            for var, token in reversed(tokens):
                var.reset(token)
        return
    span_id, padre = tel.nuevo_id(), _span_actual.get()
    tokens.append((_span_actual, _span_actual.set(span_id)))
    inicio, t0 = _ahora(), time.perf_counter()
    resultado = "ok"
    try:
        yield span_id
    except BaseException as error:
        resultado = clasificar_error(error)
        raise
    finally:
        for var, token in reversed(tokens):
            var.reset(token)
        tel.escribir(tipo, nombre, span_id=span_id, padre=padre, ronda=ronda if ronda is not None else _ronda.get(),
                     inicio=_iso(inicio), latencia_ms=round((time.perf_counter() - t0) * 1000),
                     resultado=resultado, **atributos)


@contextmanager
def etiqueta(agente: str) -> Iterator[None]:
    """Etiqueta las llamadas a LLM de este bloque sin abrir un span."""
    token = _agente.set(agente)
    try:
        yield
    finally:
        _agente.reset(token)


@contextmanager
def intento(numero: int) -> Iterator[None]:
    """Número de intento de las llamadas a LLM de este bloque (2 = reintento por JSON inválido)."""
    token = _intento.set(numero)
    try:
        yield
    finally:
        _intento.reset(token)


def intento_actual() -> int:
    return _intento.get()


def agente_actual() -> str | None:
    return _agente.get()


# ----- registros puntuales -----------------------------------------------------------------

def registrar_validacion(valido: bool, nombre: str | None = None, motivo: str = "") -> None:
    """Resultado de validar la salida de un LLM (KPI-P2: JSON válido al primer intento)."""
    tel = _telemetria.get()
    if tel is not None:
        tel.escribir("validacion", nombre or _agente.get() or "llm", intento=_intento.get(),
                     resultado="ok" if valido else "json_invalido", motivo=resumen_error(motivo) if motivo else None)


def registrar_espera(segundos: float, motivo: str) -> None:
    """Backoff ante un límite de tasa: tiempo perdido esperando (KPI-L3)."""
    tel = _telemetria.get()
    if tel is not None:
        ms = round(segundos * 1000)
        tel.escribir("espera", f"backoff.{_agente.get() or 'llm'}", latencia_ms=ms, espera_backoff_ms=ms,
                     intento=_intento.get(), resultado=motivo)


def registrar_cambio_modelo(experto: str, anterior: str, nuevo: str, motivo: str) -> None:
    tel = _telemetria.get()
    if tel is not None:
        tel.escribir("cambio_modelo", f"experto.{experto}", modelo=nuevo, proveedor=tel.proveedor(nuevo),
                     cambio_modelo={"de": anterior, "a": nuevo, "motivo": motivo})


def registrar_llm(nombre: str, modelo: str, prompt: str, respuesta: str, latencia_ms: float,
                  resultado: str = "ok", uso: tuple[int, int] | None = None) -> None:
    """Una llamada a LLM registrada a mano (modo simulado o clientes que no pasan por CrewAI)."""
    tel = _telemetria.get()
    if tel is None:
        return
    momento = _ahora()
    datos = {"momento": momento, "nombre": nombre, "modelo": modelo, "padre": _span_actual.get(),
             "ronda": _ronda.get(), "intento": _intento.get(), "resultado": resultado, "uso": uso,
             "chars_entrada": len(prompt), "chars_salida": len(respuesta), "sha256_entrada": _hash(prompt),
             "pii_en_prompt": contar_canarios(prompt, tel.canarios)}
    inicio = {**datos, "momento": datetime.fromtimestamp(momento.timestamp() - latencia_ms / 1000, timezone.utc)}
    tel._escribir_llm(inicio, datos)


# ----- bus de eventos de CrewAI ------------------------------------------------------------

_instalado = False
_candado_instalacion = threading.Lock()


def nombre_llm(agente: str | None, rol: str | None) -> str:
    """Nombre del span de una llamada según la etiqueta activa y el rol del agente de CrewAI.

    Dentro de la delegación a un experto llaman dos agentes: el Moderador (manager) y el experto.
    """
    from backend.delphi.moderador_prompts import ROLE
    if rol and rol == ROLE:
        return "moderador.delegar" if not agente or agente.startswith("experto.") else agente
    if agente == "asesor" and rol:
        return "asesor.redactor" if "redactor" in rol.lower() else "asesor.investigador"
    return agente or "llm"


def _uso(usage: Any) -> tuple[int, int] | None:
    if not usage:
        return None
    try:
        from crewai.types.usage_metrics import UsageMetrics
        metricas = UsageMetrics.from_provider_dict(usage)
        if metricas is not None:
            return metricas.prompt_tokens, metricas.completion_tokens
    except Exception:                                   # pragma: no cover - versión distinta de CrewAI
        pass
    entrada = usage.get("prompt_tokens") or usage.get("input_tokens")
    salida = usage.get("completion_tokens") or usage.get("output_tokens")
    return (int(entrada), int(salida)) if entrada is not None and salida is not None else None


def _datos_fin(evento: Any, resultado: str, mensajes: Any = None, respuesta: Any = None,
               usage: Any = None) -> dict[str, Any]:
    texto = _texto(mensajes)
    tel = _telemetria.get()
    return {"momento": evento.timestamp, "nombre": nombre_llm(_agente.get(), getattr(evento, "agent_role", None)),
            "modelo": evento.model, "padre": _span_actual.get(), "ronda": _ronda.get(),
            "intento": _intento.get(), "resultado": resultado, "uso": _uso(usage),
            "chars_entrada": len(texto), "chars_salida": len(_texto(respuesta)),
            "sha256_entrada": _hash(texto) if texto else None,
            "pii_en_prompt": contar_canarios(texto, tel.canarios) if tel is not None else 0}


def instalar_listener_crewai() -> bool:
    """Registra (una sola vez por proceso) los handlers del bus de eventos de CrewAI."""
    global _instalado
    with _candado_instalacion:
        if _instalado:
            return True
        try:
            from crewai.events import (
                LLMCallCompletedEvent, LLMCallFailedEvent, LLMCallStartedEvent,
                ToolUsageErrorEvent, ToolUsageFinishedEvent, crewai_event_bus,
            )
        except Exception:                               # CrewAI ausente o con otra API
            return False

        @crewai_event_bus.on(LLMCallStartedEvent)
        def _inicio(_fuente: Any, evento: Any) -> None:
            tel = _telemetria.get()
            if tel is not None:                         # con el contexto completo, por si nunca termina
                tel.evento_llm(evento.call_id, "inicio", _datos_fin(evento, "incompleto", evento.messages))

        @crewai_event_bus.on(LLMCallCompletedEvent)
        def _fin(_fuente: Any, evento: Any) -> None:
            tel = _telemetria.get()
            if tel is not None:
                tel.evento_llm(evento.call_id, "fin", _datos_fin(evento, "ok", evento.messages,
                                                                 evento.response, evento.usage))

        @crewai_event_bus.on(LLMCallFailedEvent)
        def _falla(_fuente: Any, evento: Any) -> None:
            tel = _telemetria.get()
            if tel is not None:
                tel.evento_llm(evento.call_id, "fin", _datos_fin(evento, clasificar_error(evento.error)))

        @crewai_event_bus.on(ToolUsageFinishedEvent)
        def _herramienta(_fuente: Any, evento: Any) -> None:
            tel = _telemetria.get()
            if tel is not None:
                tel.escribir("herramienta", evento.tool_name, inicio=_iso(evento.started_at),
                             latencia_ms=round((evento.finished_at - evento.started_at).total_seconds() * 1000),
                             resultado="error" if evento.failure else "ok", agente=_agente.get())

        @crewai_event_bus.on(ToolUsageErrorEvent)
        def _herramienta_error(_fuente: Any, evento: Any) -> None:
            tel = _telemetria.get()
            if tel is not None:
                tel.escribir("herramienta", evento.tool_name, resultado=clasificar_error(evento.error),
                             agente=_agente.get())

        _instalado = True
        return True


def _vaciar_bus_crewai() -> None:
    """Espera a que los handlers pendientes del bus terminen de escribir."""
    if not _instalado:
        return
    try:
        from crewai.events import crewai_event_bus
        crewai_event_bus.flush(timeout=10)
    except Exception:                                   # pragma: no cover
        pass


def proveedores_de(pool: Any) -> dict[str, str]:
    """modelo -> proveedor, a partir de los bloques de un ModelPool ("simulado" en modo simulado)."""
    bloques = [*getattr(pool, "expertos", []), *getattr(pool, "moderadores", []), *getattr(pool, "puntuales", [])]
    return {b.modelo: "simulado" if "simulado" in b.base_url else b.proveedor for b in bloques}


# ----- logs estructurados ------------------------------------------------------------------

# La redacción de PII es una capa distinta de la minimización: una respuesta
# puede ser confidencial sin contener un correo o un RUT reconocible. Por eso
# la telemetría exporta únicamente este contrato de metadatos operacionales.
_CAMPOS_METRICA = {
    "run_id", "span_id", "padre", "tipo", "nombre", "ronda", "escenario", "modelo", "proveedor",
    "inicio", "latencia_ms", "tokens_entrada", "tokens_salida", "tokens_estimados", "intento", "resultado",
    "espera_backoff_ms", "cambio_modelo", "cpu_pct", "rss_mb", "chars_entrada", "chars_salida", "sha256_entrada",
    "meta", "motivo", "agente", "datos_redactados", "alertas", "fugas_detectadas", "pii_en_prompt",
}
_CAMPOS_META = {"simulado", "paralelo", "pausa_s", "expertos", "asignacion", "min_rondas", "max_rondas",
                "umbral_iqr", "umbral_consenso_global", "modelos", "origen", "recortar_ronda_k", "seed"}
_MOTIVOS_CAMBIO = {"límite de tasa persistente", "respuesta inválida", "modelo no disponible", "modelo lento"}
_RESULTADOS = {"ok", "error", "incompleto", "cancelado", "http_413", "http_429", "http_404", "http_5xx", "timeout", "json_invalido"}


def _minimizar_registro(registro: Mapping[str, Any]) -> dict[str, Any]:
    datos = {k: v for k, v in registro.items() if k in _CAMPOS_METRICA}
    if isinstance(datos.get("meta"), Mapping):
        datos["meta"] = {k: v for k, v in datos["meta"].items() if k in _CAMPOS_META}
    if datos.get("motivo"):
        datos["motivo"] = resumen_error(datos["motivo"])
    if isinstance(datos.get("cambio_modelo"), Mapping):
        cambio = datos["cambio_modelo"]
        motivo = cambio.get("motivo")
        datos["cambio_modelo"] = {"de": cambio.get("de"), "a": cambio.get("a"),
                                  "motivo": motivo if motivo in _MOTIVOS_CAMBIO else resumen_error(motivo)}
    if datos.get("resultado") not in _RESULTADOS:
        datos["resultado"] = "error"
    if "alertas" in datos:
        alertas = datos["alertas"]
        datos["alertas"] = [a for a in alertas if isinstance(a, str) and re.fullmatch(r"[a-z_]{1,80}", a)] if isinstance(alertas, list) else []
    return sanear_datos(datos)


def _mensaje_log(record: logging.LogRecord) -> str:
    if record.levelno <= logging.DEBUG:
        return "Diagnóstico de depuración: contenido omitido."
    # No se serializan excepciones pasadas como argumentos de un mensaje.
    argumentos = record.args
    if isinstance(argumentos, tuple):
        argumentos = tuple(resumen_error(v) if isinstance(v, BaseException) else v for v in argumentos)
    elif isinstance(argumentos, Mapping):
        argumentos = {k: resumen_error(v) if isinstance(v, BaseException) else v for k, v in argumentos.items()}
    try:
        mensaje = str(record.msg) % argumentos if argumentos else str(record.msg)
    except (TypeError, ValueError):
        mensaje = "Registro de operación: detalle omitido."
    # Última barrera para los productores anteriores que todavía incluyan un
    # fragmento de respuesta o el detalle input_value de Pydantic.
    if re.search(r"(?i)\b(?:input_value|traceback|prompt|payload|headers|cabeceras)\b|\|\s*(?:inicio|fin):", mensaje):
        return "Registro de operación: contenido omitido."
    return redactar_texto(mensaje).replace("\r", " ").replace("\n", " ")[:1000]


def _datos_log(record: logging.LogRecord) -> dict[str, Any]:
    tel = _telemetria.get()
    datos = {"ts": _iso(datetime.fromtimestamp(record.created, timezone.utc)), "nivel": record.levelname,
             "logger": record.name, "mensaje": _mensaje_log(record),
             "run_id": tel.run_id if tel else None, "span_id": _span_actual.get(), "agente": _agente.get()}
    if record.exc_info:
        datos["excepcion"] = resumen_error(record.exc_info[1])
    elif record.exc_text or record.stack_info:
        datos["excepcion"] = "error: detalle de excepción omitido"
    return sanear_datos(datos)

class FormatoJSON(logging.Formatter):
    """Una línea JSON por log, con el run y el span activos para cruzarla con metricas.jsonl."""

    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(_datos_log(record), ensure_ascii=False)


class FormatoTexto(logging.Formatter):
    """Los mismos metadatos mínimos que JSON, sin traceback ni cuerpos."""

    def format(self, record: logging.LogRecord) -> str:
        datos = _datos_log(record)
        texto = f"{datos['ts']} {datos['logger']} {datos['nivel']} {datos['mensaje']}"
        return texto + (f" | {datos['excepcion']}" if datos.get("excepcion") else "")


def configurar_logging(formato: str = "json", nivel: int = logging.INFO) -> logging.Logger:
    """Logger "delphi" con salida JSON (por defecto) o texto. Idempotente."""
    registro = logging.getLogger("delphi")
    debug = os.getenv("DELPHI_LOG_DEBUG", "false").strip().lower() in {"1", "true", "yes", "si", "sí"}
    registro.setLevel(logging.DEBUG if debug else nivel)
    manejador = next((h for h in registro.handlers if getattr(h, "_delphi", False)), None)
    if manejador is None:
        manejador = logging.StreamHandler()
        manejador._delphi = True                        # type: ignore[attr-defined]
        registro.addHandler(manejador)
    manejador.setFormatter(FormatoJSON() if formato == "json" else FormatoTexto())
    registro.propagate = False                          # sin esto, uvicorn lo repite
    return registro


def leer(ruta: Path) -> list[dict[str, Any]]:
    """Registros de un metricas.jsonl (ignora líneas cortadas por un corte abrupto)."""
    if not ruta.exists():
        return []
    registros = []
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        if linea.strip():
            try:
                registro = json.loads(linea)
            except json.JSONDecodeError:
                continue
            if isinstance(registro, dict):
                registros.append(_minimizar_registro(registro))
    return registros
