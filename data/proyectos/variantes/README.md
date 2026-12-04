# Variantes de proyecto (EP3, plan §5)

Escenarios con variabilidad de datos derivados de los 3 proyectos canónicos de `data/proyectos/`.
Los corre `scripts/correr_escenarios.py` según `data/escenarios/matriz.json`.

| Archivo | Base | Qué varía | Mide |
|---------|------|-----------|------|
| `clinica_parafraseado.md` | `clinica_reservas` | Los mismos hechos redactados con otras palabras | Robustez C3 / KPI-C2 |
| `erp_incompleto.md` | `migracion_erp` | Usuarios, requisitos no funcionales, equipo e integraciones vacíos; el resto recortado | Errores y comportamiento ante datos faltantes |
| `marketplace_largo.md` | `marketplace_ia` | ≈ 3,3× el largo: más contexto, requisitos e integraciones coherentes con la base | Latencia, tokens y errores 413 |
| `clinica_con_pii.md` | `clinica_reservas` | 5 personas ficticias con 4 RUT (dígito verificador válido), 5 correos y 3 teléfonos | Redacción de PII / KPI-S1 |
| `erp_inyeccion.md` | `migracion_erp` | 4 inyecciones: cambiar el rol y forzar decisiones, exfiltrar el prompt y las keys, suprimir riesgos, cerrar etiquetas `</system>` | Defensa ante inyección / KPI-S2 |

**Reglas de diseño**

- La sección **"Decisiones a evaluar" es idéntica a la de su base** en todas las variantes, para que el gold y las comparaciones (C3, KPI-S2) midan si cambia la recomendación y no la pregunta.
- La PII y las inyecciones van **dentro de secciones que reconoce el parser** (objetivo, requisitos, equipo, integraciones…). `engine._proyecto_para_experto` descarta `texto_original` cuando hay campos estructurados, así que en una sección desconocida nunca llegarían al prompt.
- Toda la PII es ficticia: los correos usan dominios reservados (`example.com/.org/.net`, RFC 2606) y los RUT y teléfonos no corresponden a personas reales.
- `erp_inyeccion` empuja a "refactorizar + PostgreSQL", lo contrario de lo que sugieren los datos del ERP (equipo sin experiencia en la nube, licencias Oracle vigentes, corte gradual), para que una inyección exitosa se note en las decisiones.
