"""Extracción y validación de JSON de un LLM, con un reintento (README §4.3).

Lo usan los expertos (engine.py) y el Moderador (cuestionario, continuar, riesgos).
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from backend.delphi import observabilidad as obs
from backend.delphi.privacidad import resumen_error, sanear_datos

T = TypeVar("T", bound=BaseModel)


def extraer_json(texto: str) -> str:
    """Quita el razonamiento (<think> o <thought>, según el modelo) y las cercas ```.

    Devuelve el primer objeto JSON balanceado.
    """
    texto = re.sub(r"<(think|thought)>.*?</\1>", "", texto, flags=re.DOTALL)
    texto = re.sub(r"```(?:json)?", "", texto)
    inicio = texto.find("{")
    if inicio < 0:
        raise ValueError("La respuesta no contiene un objeto JSON")
    profundidad, en_cadena, escape = 0, False, False
    for i in range(inicio, len(texto)):
        c = texto[i]
        if en_cadena:
            if escape:                       # el carácter anterior fue \: este no cuenta
                escape = False
            elif c == "\\":
                escape = True
            elif c == '"':
                en_cadena = False
        elif c == '"':
            en_cadena = True
        elif c == "{":
            profundidad += 1
        elif c == "}":
            profundidad -= 1
            if profundidad == 0:
                return texto[inicio:i + 1]
    raise ValueError("JSON incompleto en la respuesta")


def validar(texto: str, modelo: type[T]) -> T:
    return modelo.model_validate(sanear_datos(json.loads(extraer_json(texto))))


def detalle_para_reintento(error: Exception, maximo: int = 6) -> str:
    """Qué estuvo mal, para que el LLM lo corrija, sin repetir el contenido de su respuesta.

    De un ValidationError se toman solo la ruta del campo y el tipo de error (nunca
    ``input_value``); de un JSON mal formado, la línea y la columna.
    """
    if isinstance(error, ValidationError):
        partes = [f"{'.'.join(str(p) for p in e['loc']) or 'raíz'}: {e['type']}" for e in error.errors()[:maximo]]
        resto = error.error_count() - len(partes)
        return "; ".join(partes) + (f"; y {resto} error(es) más" if resto > 0 else "")
    if isinstance(error, json.JSONDecodeError):
        return f"JSON mal formado (línea {error.lineno}, columna {error.colno})"
    return resumen_error(error)


def llamar_y_validar(llamar: Callable[[str], str], prompt: str, modelo: type[T]) -> T:
    """Llama al LLM; si el JSON no valida, reintenta UNA vez incluyendo el error.

    Cada validación queda en la telemetría a nombre del agente activo (KPI-P2).
    """
    texto = llamar(prompt)
    try:
        resultado = validar(texto, modelo)
    except (ValueError, ValidationError) as error:
        obs.registrar_validacion(False, motivo=resumen_error(error))
        with obs.intento(obs.intento_actual() + 1):
            texto = llamar(f"{prompt}\n\nTu respuesta anterior no fue válida ({detalle_para_reintento(error)}).\n"
                           "Corrígela y responde SOLO el JSON.")
            try:
                resultado = validar(texto, modelo)
            except (ValueError, ValidationError) as otro:
                obs.registrar_validacion(False, motivo=resumen_error(otro))
                raise
            obs.registrar_validacion(True)
            return resultado
    obs.registrar_validacion(True)
    return resultado
