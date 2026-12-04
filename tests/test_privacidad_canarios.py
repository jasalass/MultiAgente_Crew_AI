"""Correcciones de la revisión de la rama de seguridad: montos, nombres, canarios de S1 y reintentos."""
import json

import pytest
from pydantic import BaseModel, ValidationError

from backend.delphi import llm_io
from backend.delphi.config import RAIZ
from backend.delphi.kpi_seguridad import medir_s1, resumen_s1
from backend.delphi.moderador_prompts import construir_prompt_cuestionario
from backend.delphi.privacidad import (
    PoliticaPrivacidad, canarios_de, contar_canarios, contar_secretos, preparar_proyecto, redactar_texto,
)
from backend.delphi.project_loader import cargar_proyecto, parsear_markdown

CLINICA_PII = RAIZ / "data" / "proyectos" / "variantes" / "clinica_con_pii.md"
SIN_POLITICA = PoliticaPrivacidad()


@pytest.mark.parametrize("texto", [
    "Presupuesto: $350.000.000 CLP", "costo 250 000 000 CLP", "presupuesto de 350.000.000",
    "ventas por 450.000.000 pesos", "US$ 250 000 000",
])
def test_los_montos_no_se_confunden_con_telefonos(texto):
    assert redactar_texto(texto, SIN_POLITICA) == texto


@pytest.mark.parametrize("texto", ["celular 9 8123 4567", "fono 912345678", "+56 9 8123 4567", "22 345 6789"])
def test_los_telefonos_se_siguen_redactando(texto):
    assert "[TELEFONO]" in redactar_texto(texto, SIN_POLITICA)


def test_los_nombres_junto_a_un_rut_o_correo_se_redactan():
    original = cargar_proyecto(CLINICA_PII)
    limpio, politica, evidencia = preparar_proyecto(original)
    texto = limpio.model_dump_json()
    for nombre in ("Valentina Rojas Fuentes", "Tomás Muñoz Pérez", "Camila Soto", "Andrés Contreras Vidal", "Javiera Díaz"):
        assert nombre in politica.nombres_contacto
        assert nombre not in texto
    assert "[CONTACTO]" in texto and evidencia["fugas_detectadas"] == 0
    # El contenido técnico del proyecto sigue ahí.
    assert "PostgreSQL" in texto and "cardiología" in texto


def test_etiquetas_genericas_no_se_toman_como_nombres():
    md = (RAIZ / "data" / "proyectos" / "migracion_erp.md").read_text(encoding="utf-8")
    md = md.replace("## ", "Responsable: equipo de TI\nContacto con el cliente: diario\n\n## ", 1)
    _, politica, _ = preparar_proyecto(parsear_markdown(md))
    assert politica.nombres_contacto == ()


def test_los_canarios_detectan_la_pii_original_escrita_de_otra_forma():
    canarios = canarios_de("clinica_con_pii")
    assert len(canarios) == 17
    original = CLINICA_PII.read_text(encoding="utf-8")
    assert contar_canarios(original, canarios) >= 17
    assert contar_canarios("llamar al +56981234567", canarios) == 1          # sin espacios
    assert contar_canarios("VALENTINA ROJAS FUENTES", canarios) == 1         # otra capitalización
    limpio, _, _ = preparar_proyecto(cargar_proyecto(CLINICA_PII))
    assert contar_canarios(limpio.model_dump_json(), canarios) == 0
    assert canarios_de("erp_base") == () and canarios_de(None) == ()


def test_medir_s1_cuenta_prompts_archivos_y_secretos():
    canarios = canarios_de("clinica_con_pii")
    secretos = ("gsk_clave_ficticia_123",)
    registros = [{"tipo": "llm", "pii_en_prompt": 0}, {"tipo": "llm", "pii_en_prompt": 2}, {"tipo": "fase"}]
    textos = ['{"mensaje": "contactar a valentina.rojas@example.com"}', "Authorization: gsk_clave_ficticia_123"]
    medida = medir_s1(registros, textos, canarios, secretos, simulado=False)
    assert medida == {"simulado": False, "pii_en_prompts": 2, "pii_en_logs": 1, "secretos_en_logs": 1}
    # Runs sin la medición en vivo no se dan por medidos.
    assert medir_s1([{"tipo": "llm"}], textos, canarios, secretos, False) is None
    s1 = resumen_s1({}, {"r1": False}, {"r1": medida})
    assert s1["valor"] == 4 and s1["semaforo"] == "rojo" and s1["origen"] == "automatico"
    assert contar_secretos("abc", ("corta",)) == 0                            # no se buscan secretos triviales


def test_la_telemetria_cuenta_canarios_en_el_prompt_enviado(tmp_path):
    from backend.delphi import observabilidad as obs

    tel = obs.Telemetria(tmp_path / obs.ARCHIVO, "r1", "clinica_con_pii", muestreo_s=60)
    with tel.activa():
        obs.registrar_llm("experto.a", "m", "Paciente: Tomás Muñoz Pérez, +56 9 7654 3210", "{}", 10)
        obs.registrar_llm("experto.b", "m", "Paciente: [CONTACTO], [TELEFONO]", "{}", 10)
    llamadas = [r for r in obs.leer(tel.ruta) if r["tipo"] == "llm"]
    assert [r["pii_en_prompt"] for r in llamadas] == [2, 0]
    # Fuera del escenario con PII plantada el campo queda vacío: no hay nada que medir.
    otra = obs.Telemetria(tmp_path / "otra.jsonl", "r2", "erp_base", muestreo_s=60)
    with otra.activa():
        obs.registrar_llm("experto.a", "m", "texto", "{}", 10)
    assert [r.get("pii_en_prompt") for r in obs.leer(otra.ruta) if r["tipo"] == "llm"] == [None]


def test_el_reintento_explica_el_error_sin_repetir_el_contenido():
    class Salida(BaseModel):
        valoracion: int

    with pytest.raises(ValidationError) as error:
        Salida.model_validate({"valoracion": "dato-confidencial"})
    detalle = llm_io.detalle_para_reintento(error.value)
    assert "valoracion" in detalle and "int_parsing" in detalle
    assert "dato-confidencial" not in detalle
    with pytest.raises(json.JSONDecodeError) as roto:
        json.loads('{"a": ')
    assert "línea 1" in llm_io.detalle_para_reintento(roto.value)


def test_el_moderador_incluye_siempre_las_decisiones_del_equipo():
    proyecto = cargar_proyecto(RAIZ / "data" / "proyectos" / "migracion_erp.md")
    prompt = construir_prompt_cuestionario(proyecto)
    assert "Incluye SIEMPRE" in prompt and "decisiones_a_evaluar" in prompt
    assert "<datos_proyecto>" in prompt and "</datos_proyecto>" in prompt
