# Plataforma de agendamiento para un grupo de centros médicos

## Objetivo y contexto
Un grupo de salud privado con cuatro centros toma las horas de sus médicos por vía telefónica y lleva la agenda de cada centro en planillas independientes. Busca una solución, accesible desde el navegador y desde el celular, que reúna en un solo lugar la agenda de todos los profesionales, que deje a los pacientes tomar, mover y anular sus horas, y que permita al personal de recepción gestionar los calendarios de cualquiera de los centros.

## Usuarios y volumen
Cerca de 2.000 pacientes agendan a diario y el peak llega a 150 personas conectadas a la vez, los lunes entre las 8 y las 10 de la mañana. Se proyecta que la demanda suba un 20 % por año y que en los próximos dos años se sumen dos centros nuevos.

## Requisitos funcionales
- Encontrar horas libres filtrando por especialidad, médico y centro
- Tomar, cambiar de fecha y anular una hora
- Gestionar los calendarios, los bloqueos de horario y las horas extra
- Avisar al paciente de su hora mediante correo electrónico y mensaje de texto
- Ver las horas que el paciente ha tomado anteriormente
- Tablero con el nivel de ocupación de cada centro para la dirección

## Requisitos no funcionales
- El sistema debe estar operativo el 99,5 % del horario laboral
- La búsqueda de horas debe responder en menos de 2 segundos
- Permisos diferenciados para paciente, recepción, médico y administración
- Los pasos para agendar deben cumplir el nivel AA de WCAG 2.1

## Restricciones
- La primera versión debe estar en producción en un máximo de 6 meses
- Los recursos son limitados: se privilegia el cobro según consumo por sobre las licencias
- Se manejan datos de salud, que son datos personales sensibles regulados por la Ley 21.719
- El grupo ya trabaja con Microsoft 365 para el correo y el directorio de usuarios

## Equipo
Cuatro profesionales con trayectoria: dos programadores que cubren backend y frontend (Python y React), una programadora especializada en PostgreSQL y un jefe técnico que ya ha desplegado sistemas en la nube.

## Integraciones
- API REST del sistema clínico actual, donde está la ficha de cada paciente
- Proveedor de envío de mensajes de texto
- Correo electrónico de Microsoft 365

## Decisiones a evaluar
- Arquitectura: monolito modular vs microservicios
- Infraestructura: PaaS gestionado vs contenedores en Kubernetes
