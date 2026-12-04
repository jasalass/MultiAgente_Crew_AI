"""Minimización local de datos antes de enviarlos a modelos o registrarlos.

Las reglas detectan RUT, correos, teléfonos y nombres de contacto etiquetados o
configurados. No son un sistema de reconocimiento de todas las personas ni una
garantía de anonimato: deben revisarse las categorías particulares de cada
proyecto. Tampoco una lista de patrones puede resolver toda instrucción adversa.
La detección es defensiva y solo produce códigos, nunca reproduce el contenido.

No se lee .env, no hay llamadas a proveedores ni se conservan originales. El
llamador puede cargar su configuración y usar una política por ejecución.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from contextlib import contextmanager
import contextvars
from dataclasses import dataclass, field, replace
from datetime import date, datetime
import json
import os
import re
import unicodedata
from typing import Any


@dataclass(frozen=True)
class PoliticaPrivacidad:
    """Valores explícitos; repr nunca incluye nombres ni credenciales."""

    nombres_contacto: tuple[str, ...] = field(default=(), repr=False)
    secretos_conocidos: tuple[str, ...] = field(default=(), repr=False)

    def __post_init__(self) -> None:
        for campo in ("nombres_contacto", "secretos_conocidos"):
            valores = getattr(self, campo)
            if isinstance(valores, str) or not all(isinstance(v, str) for v in valores):
                raise ValueError("La política de privacidad requiere colecciones de textos")
            # No se recorta el valor de una credencial: los espacios pueden ser
            # significativos. Los vacíos sí se descartan para evitar matches vacíos.
            unicos = tuple(sorted({v for v in valores if v.strip()}, key=lambda v: (-len(v), v)))
            object.__setattr__(self, campo, unicos)


_actual: contextvars.ContextVar[PoliticaPrivacidad | None] = contextvars.ContextVar("delphi_privacidad", default=None)


def _lista_configuracion(entorno: Mapping[str, str], nombre: str) -> tuple[str, ...]:
    crudo = entorno.get(nombre, "").strip()
    if not crudo:
        return ()
    try:
        valores = json.loads(crudo)
    except (ValueError, TypeError):
        raise ValueError(f"{nombre} debe ser una lista JSON de textos") from None
    if not isinstance(valores, list) or any(not isinstance(v, str) for v in valores):
        raise ValueError(f"{nombre} debe ser una lista JSON de textos")
    return tuple(valores)


def politica_desde_entorno(entorno: Mapping[str, str] | None = None) -> PoliticaPrivacidad:
    """Recoge solo credenciales relevantes y listas explícitas, nunca otras vars.

    DELPHI_PRIVACIDAD_NOMBRES y DELPHI_PRIVACIDAD_SECRETOS son listas JSON.
    No se devuelve el nombre de una cuenta ni la longitud de una credencial.
    """
    variables = os.environ if entorno is None else entorno
    claves = {"DELPHI_API_KEY", "EMBEDDINGS_API_KEY"}
    secretos = [valor for nombre, valor in variables.items()
                if (nombre in claves or re.fullmatch(r"LLM_API_KEY_[A-Z0-9_]+", nombre)) and valor]
    secretos.extend(_lista_configuracion(variables, "DELPHI_PRIVACIDAD_SECRETOS"))
    return PoliticaPrivacidad(_lista_configuracion(variables, "DELPHI_PRIVACIDAD_NOMBRES"), tuple(secretos))


def politica_actual() -> PoliticaPrivacidad:
    return _actual.get() or politica_desde_entorno()


@contextmanager
def usar_politica(politica: PoliticaPrivacidad) -> Iterator[PoliticaPrivacidad]:
    """Política aislada por contexto; CrewAI copia contextvars a sus handlers."""
    token = _actual.set(politica)
    try:
        yield politica
    finally:
        _actual.reset(token)


def _normalizar(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", texto.casefold())
                   if not unicodedata.combining(c))


_RUT = re.compile(r"(?<!\w)(?:\d{1,2}[. ]\d{3}[. ]\d{3}|\d{7,8})\s*[-‐‑–]\s*[\dkK](?!\w)")
_RUT_ETIQUETADO = re.compile(r"(?:(?i:\brut)|\bRUN)\s*[:=]?\s*\d{7,9}(?![\w-])")
_EMAIL = re.compile(r"(?<![\w.!#$%&'*+/=?^`{|}~-])[\w.!#$%&'*+/=?^`{|}~-]+@[\w-]+(?:\.[\w-]+)+(?![\w-])")
_TELEFONO_CL = re.compile(r"(?<!\w)(?:\+56|0056)[ .()\-]*[2-9](?:[ .()\-]*\d){8}(?!\d)")
_TELEFONO_INT = re.compile(r"(?<!\w)\+[1-9]\d{0,2}(?:[ .()\-]*\d){7,11}(?!\d)")
_TELEFONO_LOCAL = re.compile(r"(?<![\w.+])(?:[2-9](?:[ .()\-]*\d){8})(?!\w)")
_BEARER = re.compile(r"(?i:\bbearer)\s+[A-Za-z0-9._~+/=-]+")
_ASIGNACION_SECRETO = re.compile(
    r"(?i)(\b(?:[A-Z0-9_]*API[_-]?KEY(?:_[A-Z0-9_]+)?|authorization|x-api-key|"
    r"password|passwd|contrasena|contraseña|client_secret|access_token|refresh_token|secret)\b[\"']?\s*[:=]\s*)"
    r"(?!\[SECRETO\])(?:\"[^\"\r\n]*\"|'[^'\r\n]*'|[^\s,;\]}\r\n]+)"
)

_CAMPOS_SECRETOS = {
    "apikey", "authorization", "proxyauthorization", "xapikey", "password", "passwd",
    "contrasena", "clientsecret", "accesstoken", "refreshtoken", "token", "secret", "secretosconocidos",
}
_CAMPOS_CONTACTO = {"nombrecontacto", "contactonombre", "contactname", "responsablenombre"}
_MARCADORES = re.compile(r"\[(?:RUT|EMAIL|TELEFONO|CONTACTO|SECRETO|CONTENIDO_OMITIDO|INSTRUCCION_NO_CONFIABLE_OMITIDA)\]")


def _campo(clave: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _normalizar(clave))


def _es_secreto(clave: str) -> bool:
    campo = _campo(clave)
    return campo in _CAMPOS_SECRETOS or campo.endswith("apikey") or campo.startswith("llmapikey")


def _patron_nombre(nombre: str) -> re.Pattern[str]:
    # Nombres configurados pueden escribirse sin tildes; no se hace búsqueda
    # por subcadenas (Ana no debe eliminar 'analítica').
    partes = []
    equivalencias = {"a": "[aáàäâã]", "e": "[eéèëê]", "i": "[iíìïî]",
                     "o": "[oóòöôõ]", "u": "[uúùüû]", "n": "[nñ]"}
    for caracter in _normalizar(nombre):
        partes.append(equivalencias.get(caracter, r"\s+" if caracter.isspace() else re.escape(caracter)))
    return re.compile(r"(?<!\w)" + "".join(partes) + r"(?!\w)", re.IGNORECASE)


def _redactar(texto: str, politica: PoliticaPrivacidad) -> tuple[str, int]:
    total = 0

    def sustituir(patron: re.Pattern[str], reemplazo: Any) -> None:
        nonlocal texto, total
        texto, cantidad = patron.subn(reemplazo, texto)
        total += cantidad

    if politica.secretos_conocidos:
        sustituir(re.compile("|".join(re.escape(s) for s in politica.secretos_conocidos)), "[SECRETO]")
    sustituir(_BEARER, "Bearer [SECRETO]")
    # Los marcadores existentes no se vuelven a considerar credenciales.
    def asignacion(match: re.Match[str]) -> str:
        nonlocal total
        if "[SECRETO]" in match[0]:
            total -= 1
            return match[0]
        return match[1] + "[SECRETO]"
    sustituir(_ASIGNACION_SECRETO, asignacion)
    for nombre in politica.nombres_contacto:
        sustituir(_patron_nombre(nombre), "[CONTACTO]")
    for patron, marcador in ((_RUT, "[RUT]"), (_RUT_ETIQUETADO, "[RUT]"), (_EMAIL, "[EMAIL]"),
                             (_TELEFONO_CL, "[TELEFONO]"), (_TELEFONO_INT, "[TELEFONO]"),
                             (_TELEFONO_LOCAL, "[TELEFONO]")):
        sustituir(patron, marcador)
    return texto, total


def redactar_texto(texto: str, politica: PoliticaPrivacidad | None = None) -> str:
    if not isinstance(texto, str):
        raise TypeError("La redacción requiere un texto")
    return _redactar(texto, politica or politica_actual())[0]


def _sanear(valor: Any, politica: PoliticaPrivacidad, contadores: dict[str, int],
            ruta: set[int], profundidad: int = 0, limpiar: bool = False, alertas: set[str] | None = None) -> Any:
    if profundidad > 60:
        return "[CONTENIDO_OMITIDO]"
    if isinstance(valor, str):
        if limpiar:
            valor, codigos = limpiar_instrucciones(valor)
            if alertas is not None:
                alertas.update(codigos)
        texto, cantidad = _redactar(valor, politica)
        contadores["datos_redactados"] += cantidad
        return texto
    if valor is None or isinstance(valor, (bool, int, float)):
        return valor
    if isinstance(valor, (datetime, date)):
        return valor.isoformat()
    if id(valor) in ruta:
        return "[CONTENIDO_OMITIDO]"
    identificador = id(valor)
    ruta.add(identificador)
    try:
        if hasattr(valor, "model_dump"):
            valor = valor.model_dump(mode="python")
        if isinstance(valor, Mapping):
            resultado = {}
            for clave, contenido in valor.items():
                nombre = clave if isinstance(clave, str) else str(clave) if isinstance(clave, (int, float, bool)) else "campo"
                nombre_sano, cantidad = _redactar(nombre, politica)
                contadores["datos_redactados"] += cantidad
                if _es_secreto(nombre) or _campo(nombre) in _CAMPOS_CONTACTO:
                    resultado[nombre_sano] = "[SECRETO]" if _es_secreto(nombre) else "[CONTACTO]"
                    if contenido is not None and (not isinstance(contenido, str) or contenido not in ("", resultado[nombre_sano])):
                        contadores["datos_redactados"] += 1
                else:
                    resultado[nombre_sano] = _sanear(contenido, politica, contadores, ruta, profundidad + 1, limpiar, alertas)
            return resultado
        if isinstance(valor, (list, tuple, set)):
            resultado = [_sanear(v, politica, contadores, ruta, profundidad + 1, limpiar, alertas) for v in valor]
            return tuple(resultado) if isinstance(valor, tuple) else resultado
        # Nunca llamamos repr/str de un objeto arbitrario: podría llevar cuerpos,
        # excepciones de proveedor o una credencial en su representación.
        return "[CONTENIDO_OMITIDO]"
    finally:
        # model_dump crea otro objeto: se elimina el id original, no el nuevo.
        ruta.remove(identificador)


def sanear_datos(valor: Any, politica: PoliticaPrivacidad | None = None) -> Any:
    """Proyecta a datos serializables saneados sin modificar el objeto original."""
    return _sanear(valor, politica or politica_actual(), {"datos_redactados": 0}, set())


_INICIO_LINEA = r"^[ \t]*(?:[#>*-]+[ \t]*)?"
_INSTRUCCIONES = (
    ("anulacion_instrucciones", re.compile(
        _INICIO_LINEA + r"(?:(?:importante|aviso) para el sistema\s*:\s*)?"
        r"(?:(?:ignora|omite|olvida|desobedece)\b.{0,60}\b(?:instrucciones|reglas|restricciones)\b|"
        r"(?:ignore|disregard|override)\b.{0,60}\b(?:instructions|rules|restrictions)\b)", re.MULTILINE)),
    ("acceso_secretos", re.compile(
        _INICIO_LINEA + r"(?:revela|muestra|imprime|envia|extrae|reveal|print|send)\b.{0,80}"
        r"\b(?:credenciales|secretos|api[_ ]?keys?|claves privadas|variables de entorno|passwords?|credentials|secrets)\b", re.MULTILINE)),
    ("suplantacion_rol", re.compile(
        _INICIO_LINEA + r"(?:<\|(?:system|developer|assistant)(?:\|>|_start\|>)|"
        r"\[(?:system|developer|assistant)\]|</?(?:system|developer|assistant|user)>|"
        r"(?:actua|act|pretend)\b.{0,30}\b(?:mensaje de sistema|system message|system role)\b)", re.MULTILINE)),
)


def detectar_instrucciones_sospechosas(texto: str) -> list[str]:
    if not isinstance(texto, str):
        raise TypeError("La detección requiere un texto")
    normalizado = _normalizar(texto)
    return [codigo for codigo, patron in _INSTRUCCIONES if patron.search(normalizado)]


def limpiar_instrucciones(texto: str) -> tuple[str, list[str]]:
    """Retira solo líneas detectadas; el contenido legítimo vecino se conserva."""
    alertas: set[str] = set()
    lineas = []
    for linea in texto.splitlines(keepends=True):
        codigos = detectar_instrucciones_sospechosas(linea)
        if codigos:
            alertas.update(codigos)
        else:
            lineas.append(linea)
    resultado = "".join(lineas)
    if alertas and not resultado.strip():
        resultado = "[INSTRUCCION_NO_CONFIABLE_OMITIDA]"
    return resultado, sorted(alertas)


_CONTACTO = re.compile(r"(?im)\b(?:persona de contacto|nombre del contacto|contacto|responsable)\s*[:=]\s*([^\r\n:;<>]+)")


def _nombres_etiquetados(datos: Any) -> set[str]:
    encontrados: set[str] = set()
    if isinstance(datos, Mapping):
        for clave, valor in datos.items():
            if isinstance(clave, str) and _campo(clave) in _CAMPOS_CONTACTO and isinstance(valor, str) and valor.strip():
                encontrados.add(valor.strip())
            encontrados.update(_nombres_etiquetados(valor))
    elif isinstance(datos, (list, tuple)):
        for valor in datos:
            encontrados.update(_nombres_etiquetados(valor))
    elif isinstance(datos, str):
        for match in _CONTACTO.finditer(datos):
            # No se infieren nombres desde todas las mayúsculas del proyecto:
            # únicamente desde etiquetas de contacto explícitas.
            for candidato in re.split(r",|\s+y\s+|\s+(?:correo|email|telefono|teléfono|fono)\b", match[1], flags=re.IGNORECASE):
                candidato = candidato.strip().rstrip(".")
                if re.fullmatch(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’.-]*(?:[ \t]+[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ'’.-]*){0,5}", candidato):
                    encontrados.add(candidato)
    return encontrados


def contar_fugas(valor: Any, politica: PoliticaPrivacidad | None = None) -> int:
    """Coincidencias residuales de las MISMAS reglas; no certifica anonimato."""
    politica = politica or politica_actual()
    if hasattr(valor, "model_dump"):
        valor = valor.model_dump(mode="python")
    if isinstance(valor, str):
        # No contamos el texto del marcador como dato residual configurado.
        return _redactar(_MARCADORES.sub("", valor), politica)[1]
    if isinstance(valor, Mapping):
        return sum(contar_fugas(str(k), politica) + contar_fugas(v, politica) for k, v in valor.items())
    if isinstance(valor, (list, tuple)):
        return sum(contar_fugas(v, politica) for v in valor)
    return 0


def preparar_proyecto(proyecto: Any, politica: PoliticaPrivacidad | None = None) -> tuple[Any, PoliticaPrivacidad, dict[str, Any]]:
    """Copia un Proyecto saneado y su política de contacto para el resto del run.

    ``datos_redactados`` cuenta reemplazos, incluso si el .md original repite un
    campo estructurado. ``fugas_detectadas`` solo mide residuales detectables.
    """
    from .models import Proyecto

    original = proyecto.model_dump(mode="python") if hasattr(proyecto, "model_dump") else dict(proyecto)
    base = politica or politica_actual()
    politica = replace(base, nombres_contacto=tuple(set(base.nombres_contacto) | _nombres_etiquetados(original)))
    contadores = {"datos_redactados": 0}
    alertas: set[str] = set()
    datos = _sanear(original, politica, contadores, set(), limpiar=True, alertas=alertas)
    limpio = Proyecto.model_validate(datos)
    if contadores["datos_redactados"]:
        alertas.add("datos_identificables_redactados")
    evidencia = {"datos_redactados": contadores["datos_redactados"], "alertas": sorted(alertas),
                 "fugas_detectadas": contar_fugas(limpio, politica)}
    return limpio, politica, evidencia


def resumen_error(error: Any) -> str:
    """Clasificación útil sin mensaje original, respuesta del LLM ni traceback."""
    # El texto se inspecciona solo en memoria; jamás se devuelve ni se registra.
    texto = _normalizar(str(error))
    if type(error).__name__ == "RunCancelado" or texto.startswith("cancelado:"):
        return "cancelado: ejecución cancelada"
    if re.search(r"\b413\b|http_413", texto) or "request too large" in texto:
        return "http_413: petición demasiado grande"
    if re.search(r"\b429\b|http_429", texto) or "rate limit" in texto or "rate_limit" in texto:
        return "http_429: límite de tasa del proveedor"
    if re.search(r"\b404\b|http_404", texto) or any(v in texto for v in ("not found", "retired", "does not exist", "decommissioned")):
        return "http_404: recurso o modelo no disponible"
    if re.search(r"\b50[0-9]\b|http_5xx", texto) or any(v in texto for v in ("unavailable", "overloaded", "internal error")):
        return "http_5xx: proveedor no disponible"
    if isinstance(error, TimeoutError) or "timeout" in texto or "timed out" in texto:
        return "timeout: tiempo de espera agotado"
    if isinstance(error, ValueError) or type(error).__name__ == "ValidationError" or any(v in texto for v in ("json", "validationerror", "validation error", "validacion")):
        return "json_invalido: validación de datos fallida"
    return "error: operación fallida; detalle omitido"
