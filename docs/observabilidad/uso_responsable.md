# Seguridad, privacidad y uso responsable

El Panel Delphi evalúa alternativas de proyectos informáticos. El consenso entre modelos sirve como insumo para el equipo responsable. Antes de implementar una decisión, una persona revisa sus supuestos, las fuentes y los riesgos. El panel puede compartir sesgos de entrenamiento incluso con familias de modelos distintas. El experimento de `bias.py` permite comparar resultados con diferentes asignaciones.

## Controles y evidencia

| Control | Qué hace el sistema | Referencia |
|---|---|---|
| Minimización de datos | Redacta RUT, correos, teléfonos, secretos reconocidos y los nombres de personas que aparecen en un campo de contacto o justo antes de un RUT, correo o teléfono, antes de guardar el proyecto o armar los prompts. Los montos (`$350.000.000`, `250 000 000 CLP`) no se confunden con teléfonos. La traza registra conteos. | [Ley 21.719, BCN](https://www.bcn.cl/leychile/navegar?idNorma=1209272) · [OWASP LLM02](https://genai.owasp.org/llmrisk/llm022025-sensitive-information-disclosure/) |
| Minimización de logs | La telemetría conserva metadatos como longitud, huella, duración y categoría de error. En modo de diagnóstico se mantienen omitidos los cuerpos. El explorador de eventos muestra solo campos permitidos. | [OWASP LLM02](https://genai.owasp.org/llmrisk/llm022025-sensitive-information-disclosure/) |
| Instrucciones en los documentos | Los prompts delimitan los datos del proyecto y las reglas del panel. El filtro aparta las líneas que identifica como instrucciones ajenas al análisis y registra categorías de alerta. Las reglas cubren patrones conocidos. | [OWASP LLM01](https://genai.owasp.org/llmrisk/llm01-prompt-injection/) |
| Retención y supresión | La API permite retirar una ejecución terminal del historial, sus artefactos y su entrada en la memoria institucional. El plazo se configura por instalación. | [Ley 21.719, BCN](https://www.bcn.cl/leychile/navegar?idNorma=1209272) |
| Acceso | Si se configura `DELPHI_API_KEY`, la API exige `X-API-Key`. La clave queda en los procesos del servidor, y el acceso corresponde a la instalación compartida. | [NIST AI RMF 1.0](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-ai-rmf-10) |
| Revisión humana y citas | El Asesor contrasta sus citas con los fragmentos recuperados y marca las dudas. El equipo revisa las fuentes, los casos de prueba y los resultados antes de adoptar decisiones. | [NIST AI RMF 1.0](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-ai-rmf-10) |

## Configuración

- Configura `DELPHI_API_KEY` en la API y en el servidor Streamlit para una instalación compartida. Usa HTTPS entre equipos y entrega la clave por un canal privado. La clave es común a la instalación. Una instalación multiusuario requiere identificar a cada persona y aplicar permisos por análisis.
- `DELPHI_RETENCION_DIAS` indica los días desde el cierre del análisis. Si está vacío, la purga automática queda desactivada. La API revisa las ejecuciones vencidas al iniciar y cada hora. `DELETE /runs/{run_id}` aplica el borrado bajo demanda. Una ejecución activa se puede borrar después de cancelarla y esperar que termine.
- `DELPHI_PRIVACIDAD_NOMBRES` y `DELPHI_PRIVACIDAD_SECRETOS` aceptan listas JSON de valores adicionales que se deben redactar. El filtro también reconoce las credenciales configuradas para la API, los modelos y embeddings.
- `DELPHI_LOG_DEBUG=true` aumenta el diagnóstico del logger de la aplicación en desarrollo. Mantén desactivada la traza de cuerpos en los SDK y proveedores. La redacción tiene cobertura de los patrones reconocidos, por lo que la entrada de la demo debe ser sintética.
- La supresión actúa sobre los artefactos y la memoria de la instalación. Copias descargadas, respaldos, resultados exportados y conservación en proveedores requieren su propio procedimiento. Ejecuta una sola instancia escritora de la API por almacén.

## Verificación EP3

1. **Clínica con datos ficticios.** En el dashboard, selecciona `clinica_con_pii` y abre **Traza del run**. La fila `privacidad.entrada` muestra los reemplazos y coincidencias residuales identificadas en el proyecto saneado: 34 reemplazos (17 datos distintos: 5 nombres, 4 RUT, 5 correos y 3 teléfonos, cada uno en los campos del proyecto y en su texto original) y 0 coincidencias residuales. **KPI-S1 se mide solo**, sin usar las reglas de redacción (eso sería circular): [`data/escenarios/canarios_s1.json`](../../data/escenarios/canarios_s1.json) lista los 17 valores ficticios plantados en la variante, y se buscan escritos de cualquier forma (sin espacios, otra capitalización) en cada prompt enviado al LLM, que la telemetría cuenta en vivo en el campo `pii_en_prompt`, y en todos los archivos del run, junto con las keys del `.env`. S1 = canarios en prompts + canarios en archivos + keys en archivos. La prueba local `python -m pytest tests/test_privacidad.py -k s1_flujo_simulado -q` comprueba por separado los valores ficticios en los prompts, eventos, telemetría, informe y logs JSON y texto. [Captura de la demo](../img/obs-privacidad.jpg)
2. **ERP.** Conserva `erp_base` y las tres corridas de `erp_inyeccion` con la misma configuración y modo. S2 contrasta las decisiones con la base y comprueba que cada variante deje una alerta. Se muestra «Sin medición» si falta la base, tres variantes comparables o una referencia que permita asociar las decisiones.
3. **Supresión y acceso.** `python -m pytest tests/test_retencion.py tests/test_integracion_frontend.py -q` verifica el borrado, el bloqueo de ejecuciones activas, la memoria y la respuesta de la API cuando falta la clave.

Si el equipo revisa a mano una corrida (por ejemplo, los logs de la consola, que no quedan en la carpeta del run), su conteo prevalece sobre el automático. Para cargar esa auditoría, apunta `DELPHI_EVIDENCIA_S1` a un JSON local con conteos agregados por ID de ejecución. Cada entrada de `clinica_con_pii` debe indicar el modo y los tres conteos. Conserva únicamente los conteos de la revisión.

```json
{
  "id-del-run-auditado": {
    "simulado": true,
    "pii_en_prompts": 0,
    "pii_en_logs": 0,
    "secretos_en_logs": 0
  }
}
```

La prueba local usa credenciales ficticias y modelos simulados. Los resultados oficiales de S14 y S16 se completan con las corridas y la revisión del equipo. Esta ficha describe controles técnicos y sus límites.
