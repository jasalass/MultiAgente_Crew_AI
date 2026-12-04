"""RunStore: estado, eventos e informe de cada run en outputs/runs/<run_id>/ (README §1.7).

  estado.json    EstadoRun (incluye la ConfigRun)
  eventos.jsonl  un EventoDelphi por línea, en el orden en que llegan
  informe.*, adr/, rondas.json   al finalizar (report.guardar_resultados)
  metricas.jsonl telemetría del run (observabilidad.py)
  etiquetas.json escenario de prueba, si el run lo trae (scripts/correr_escenarios.py)

Al iniciar se cargan los runs del disco para el historial. Un run que quedó en cola o
ejecutándose cuando se detuvo el servidor se marca como error: su hilo ya no existe.
Thread-safe: la API escribe desde el hilo del motor y lee desde las peticiones HTTP.
"""
from __future__ import annotations

import io
import json
import math
import re
import shutil
import threading
import uuid
import zipfile
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend.delphi import observabilidad
from backend.delphi.models import ConfigRun, EstadoRun, EventoDelphi, InformeDelphi
from backend.delphi.privacidad import sanear_datos
from backend.delphi.report import guardar_resultados

ACTIVOS = {"en_cola", "ejecutando"}


def _ahora() -> datetime:
    return datetime.now(timezone.utc)


class RunStore:
    def __init__(self, raiz: Path):
        self._raiz = Path(raiz)
        self._raiz.mkdir(parents=True, exist_ok=True)
        self._raiz = self._raiz.resolve()
        self._lock = threading.RLock()
        self._estados: dict[str, EstadoRun] = {}
        self._eventos: dict[str, list[EventoDelphi]] = {}
        self._cargar()

    def _dir(self, run_id: str) -> Path:
        if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", run_id):
            raise ValueError("Identificador de análisis inválido.")
        ruta = self._raiz / run_id
        if ruta.is_symlink() or (hasattr(ruta, "is_junction") and ruta.is_junction()):
            raise ValueError("La carpeta del análisis no puede ser un enlace.")
        if ruta.resolve().parent != self._raiz:
            raise ValueError("La carpeta del análisis debe ser hija directa del almacén.")
        return ruta

    def _cargar(self) -> None:
        for archivo in sorted(self._raiz.glob("*/estado.json")):
            try:
                estado = EstadoRun.model_validate_json(archivo.read_text(encoding="utf-8"))
                if archivo.parent.name != estado.run_id or self._dir(estado.run_id) != archivo.parent:
                    continue
            except ValueError:
                continue                                  # carpeta ajena o corrupta: se ignora
            ruta = archivo.parent / "eventos.jsonl"
            lineas = ruta.read_text(encoding="utf-8").splitlines() if ruta.exists() else []
            # Lo que viene de disco puede ser anterior a la redacción: se sanea una vez, al cargar.
            # Lo que se escribe después ya entra saneado, así que las lecturas no repiten el trabajo.
            self._eventos[estado.run_id] = [EventoDelphi.model_validate(sanear_datos(EventoDelphi.model_validate_json(l)))
                                            for l in lineas if l.strip()]
            self._estados[estado.run_id] = EstadoRun.model_validate(sanear_datos(estado))
            if estado.estado in ACTIVOS:
                self.registrar_evento(estado.run_id, "error",
                                     {"mensaje": "El servidor se detuvo durante la ejecución."})
                self.actualizar(estado.run_id, estado="error", finalizado=_ahora())

    def _guardar_estado(self, estado: EstadoRun) -> None:
        estado = EstadoRun.model_validate(sanear_datos(estado))
        directorio = self._dir(estado.run_id)
        directorio.mkdir(parents=True, exist_ok=True)
        (directorio / "estado.json").write_text(estado.model_dump_json(indent=2), encoding="utf-8")
        self._estados[estado.run_id] = estado

    # ----- runs -----
    def crear(self, config: ConfigRun, escenario: str | None = None) -> EstadoRun:
        with self._lock:
            run_id = f"{_ahora():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
            estado = EstadoRun(run_id=run_id, estado="en_cola", ronda_actual=0, config=config, creado=_ahora())
            self._estados[run_id], self._eventos[run_id] = estado, []
            self._guardar_estado(estado)
            if escenario:
                (self._dir(run_id) / "etiquetas.json").write_text(
                    json.dumps({"escenario": escenario}, ensure_ascii=False), encoding="utf-8")
            return self._estados[run_id]

    def escenario(self, run_id: str) -> str | None:
        """Escenario de prueba con el que se lanzó el run (None si se lanzó a mano)."""
        with self._lock:
            self.obtener(run_id)
            ruta = self._dir(run_id) / "etiquetas.json"
            if not ruta.exists():
                return None
            try:
                return sanear_datos(json.loads(ruta.read_text(encoding="utf-8")).get("escenario"))
            except ValueError:
                return None

    def obtener(self, run_id: str) -> EstadoRun:
        with self._lock:
            if run_id not in self._estados:
                raise KeyError(run_id)
            return self._estados[run_id].model_copy(deep=True)

    def listar(self) -> list[EstadoRun]:
        """Historial, del más reciente al más antiguo."""
        with self._lock:
            return [self.obtener(e.run_id) for e in sorted(self._estados.values(), key=lambda e: e.creado, reverse=True)]

    def actualizar(self, run_id: str, **campos) -> EstadoRun:
        with self._lock:
            estado = self.obtener(run_id).model_copy(update=campos)
            self._estados[run_id] = estado
            self._guardar_estado(estado)
            return self._estados[run_id]

    def eliminar(self, run_id: str, olvidar: Callable[[str], object] | None = None) -> None:
        """Suprime un run terminal y su memoria, con errores recuperables por reintento.

        ``KeyError`` indica que no existe; ``ValueError`` rechaza un run activo o
        una ruta insegura. El servicio debe coordinar la cola y sus transiciones.
        Si falla ``olvidar`` o la eliminación en disco, se conserva el estado en
        el almacén y se propaga el error: nunca se anuncia éxito parcial. El
        callback debe ser idempotente y no efectuar llamadas de embeddings.
        """
        with self._lock:
            estado = self.obtener(run_id)
            if estado.estado in ACTIVOS:
                raise ValueError("No se puede eliminar un análisis activo; cancélalo primero.")
            ruta = self._dir(run_id)       # validar antes de borrar incluso la memoria
            if olvidar is not None:
                olvidar(run_id)
            if ruta.exists():
                shutil.rmtree(ruta)
            del self._estados[run_id]
            self._eventos.pop(run_id, None)

    def purgar_expirados(self, dias: float, ahora: datetime | None = None,
                        olvidar: Callable[[str], object] | None = None) -> list[str]:
        """Suprime terminales vencidos; no reescribe los runs retenidos ni toca activos.

        El plazo empieza al finalizar; para estados antiguos sin fecha de cierre
        se utiliza ``creado``. Una fecha sin zona se interpreta como UTC.
        """
        if isinstance(dias, bool) or not isinstance(dias, (int, float)) or not math.isfinite(dias) or dias <= 0:
            raise ValueError("El plazo de retención debe ser un número positivo de días.")
        actual = ahora or _ahora()
        if actual.tzinfo is None:
            actual = actual.replace(tzinfo=timezone.utc)
        limite = actual - timedelta(days=dias)
        eliminados = []
        with self._lock:
            for run_id, estado in list(self._estados.items()):
                fecha = estado.finalizado or estado.creado
                if fecha.tzinfo is None:
                    fecha = fecha.replace(tzinfo=timezone.utc)
                if estado.estado not in ACTIVOS and fecha <= limite:
                    self.eliminar(run_id, olvidar)
                    eliminados.append(run_id)
        return eliminados

    # ----- eventos -----
    def agregar_evento(self, evento: EventoDelphi) -> None:
        with self._lock:
            evento = EventoDelphi.model_validate(sanear_datos(evento))
            self._eventos[evento.run_id].append(evento)
            with open(self._dir(evento.run_id) / "eventos.jsonl", "a", encoding="utf-8") as archivo:
                archivo.write(evento.model_dump_json() + "\n")
            if evento.ronda is not None:
                self.actualizar(evento.run_id, ronda_actual=evento.ronda)

    def registrar_evento(self, run_id: str, tipo: str, payload: dict) -> None:
        """Evento generado por la API (no por el motor), con el siguiente seq."""
        with self._lock:
            seq = max((e.seq for e in self._eventos.get(run_id, [])), default=0) + 1
            self.agregar_evento(EventoDelphi(run_id=run_id, seq=seq, timestamp=_ahora(), tipo=tipo,
                                             ronda=None, payload=payload))

    def eventos(self, run_id: str, desde: int = 0) -> list[EventoDelphi]:
        """Eventos con seq > desde (cursor exclusivo)."""
        with self._lock:
            self.obtener(run_id)
            return [e.model_copy(deep=True) for e in self._eventos[run_id] if e.seq > desde]

    # ----- telemetría -----
    def ruta_metricas(self, run_id: str) -> Path:
        with self._lock:
            self.obtener(run_id)
            return self._dir(run_id) / observabilidad.ARCHIVO

    def metricas(self, run_id: str) -> list[dict]:
        """Registros de metricas.jsonl del run (vacío si se ejecutó antes de la telemetría)."""
        with self._lock:
            self.obtener(run_id)
            return observabilidad.leer(self.ruta_metricas(run_id))

    def textos_persistidos(self, run_id: str) -> list[str]:
        """Contenido CRUDO de todo lo que el run dejó en disco, para auditar KPI-S1.

        No pasa por sanear_datos a propósito: la auditoría debe ver lo mismo que vería
        alguien con acceso a la carpeta. El resultado nunca se devuelve por la API.
        """
        with self._lock:
            self.obtener(run_id)
            textos = []
            for ruta in sorted(self._dir(run_id).rglob("*")):
                if ruta.is_file() and not ruta.is_symlink() and ruta.suffix in {".json", ".jsonl", ".md", ".txt", ".log"}:
                    try:
                        textos.append(ruta.read_text(encoding="utf-8", errors="replace"))
                    except OSError:
                        continue
            return textos

    # ----- resultados -----
    def guardar_informe(self, run_id: str, informe: InformeDelphi) -> None:
        with self._lock:
            self.obtener(run_id)
            guardar_resultados(self._dir(run_id), InformeDelphi.model_validate(sanear_datos(informe)))

    def informe(self, run_id: str) -> InformeDelphi:
        with self._lock:
            self.obtener(run_id)
            informe = InformeDelphi.model_validate_json((self._dir(run_id) / "informe.json").read_text(encoding="utf-8"))
            return InformeDelphi.model_validate(sanear_datos(informe))

    def informe_md(self, run_id: str) -> str:
        with self._lock:
            self.obtener(run_id)
            return sanear_datos((self._dir(run_id) / "informe.md").read_text(encoding="utf-8"))

    def adr_zip(self, run_id: str) -> bytes:
        with self._lock:
            self.obtener(run_id)
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archivo:
                for ruta in sorted((self._dir(run_id) / "adr").glob("*.md")):
                    archivo.writestr(sanear_datos(ruta.name), sanear_datos(ruta.read_text(encoding="utf-8")))
            return buffer.getvalue()
