# Reunión gold (30 min): Juan, Pamela y Jenaro

**Objetivo:** validar `data/evaluacion/gold.json` y congelarlo **antes** de la línea base. Si se ajusta después de ver los resultados, KPI-P1 deja de medir algo.

## Antes de la reunión (10 min cada uno, sin abrir gold.json ni runs anteriores)

Leer los 3 proyectos de `data/proyectos/` y `variantes/erp_incompleto.md`, y completar la hoja por separado.

| Ítem | Opciones | Mi respuesta | Hecho del proyecto que la respalda |
|---|---|---|---|
| Clínica: viabilidad | viable / viable_con_condiciones / en_discusion / no_viable | | |
| Clínica: arquitectura | monolito modular / microservicios | | |
| Clínica: infraestructura | PaaS gestionado / Kubernetes | | |
| ERP: viabilidad | (las 4 de viabilidad) | | |
| ERP: migración | lift & shift / refactorizar a microservicios | | |
| ERP: base de datos | mantener Oracle / PostgreSQL gestionado | | |
| Marketplace: viabilidad | (las 4 de viabilidad) | | |
| Marketplace: alcance | completo / MVP | | |
| ERP incompleto: viabilidad | (las 4 de viabilidad) | | |

## Agenda

| Min | Tema |
|---|---|
| 0–10 | Comparar las tres hojas con el borrador. Discutir solo las diferencias. |
| 10–22 | Preguntas abiertas |
| 22–27 | Reglas de emparejamiento y variantes |
| 27–30 | Cierre y registro |

## Preguntas abiertas

1. **¿El gold es independiente del sistema?** Varias justificaciones del borrador citan lo que respondió el panel en la EP2. ¿Se sostiene cada respuesta solo con los hechos del proyecto? Si no, se corrige.
2. **ERP, viabilidad:** hoy aciertan `viable_con_condiciones` y `viable`. ¿Debe contar `viable`?
3. **Marketplace, viabilidad:** solo acierta `no_viable`. ¿Es justo ser más estrictos aquí que en el ERP?
4. **Estado de las decisiones:** una alternativa correcta cuenta si queda `firme` o `condicionada`. ¿Vale igual una condicionada?
5. **ERP, base de datos:** `mantener_oracle` tiene confianza media. ¿Se queda en KPI-P1 o sale por discutible?
6. **ERP incompleto:** no entra en KPI-P1 y espera cautela (`en_discusion` o `viable_con_condiciones`). ¿Estamos de acuerdo?
7. **Meta:** los 3 proyectos base suman 8 ítems (3 veredictos y 5 decisiones), así que cada fallo resta 12,5 puntos y la meta de 80 % exige al menos 7 de 8. ¿La mantenemos?

## Reglas y variantes

- Solo se evalúan las decisiones declaradas en el proyecto, no las que agregue el Moderador.
- Un nombre de alternativa que empareja con dos opciones no cuenta como acierto.
- Paráfrasis, PII, inyección y proyecto largo usan el gold de su proyecto base.

## Cierre

- [x] Anotar cada cambio y su motivo: `registro_validacion` en `gold.json`. Revisarlo y, si hace falta, reescribirlo con nuestras palabras.
- [x] En `gold.json`: `estado` = `validado`, `validado_por` y `fecha_validacion` (04-12-2026, Juan). Pamela y Jenaro se suman a `validado_por` si están de acuerdo.
- [ ] Commit antes de que Juan lance la línea base.

**Resultado (04-12-2026):** ninguna respuesta esperada cambió. Se quitaron de las justificaciones las referencias a lo que respondió el panel en la EP2 (pregunta 1) y se respondieron las preguntas 2 a 7 sin cambios en el borrador.
