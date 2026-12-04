# Marketplace con IA generativa

## Objetivo y contexto
Una startup quiere lanzar un marketplace para pequeños comercios en el que un LLM genere automáticamente las descripciones de los productos y recomiende productos a los compradores. Buscan financiamiento y necesitan mostrar el producto funcionando en una feria de inversionistas.
Los fundadores detectaron que muchos almacenes, tiendas de ropa, artesanos y emprendimientos de barrio venden solo por redes sociales o por mensajería, sin un catálogo ordenado ni fotos y textos consistentes. Su hipótesis es que escribir buenas descripciones es la barrera principal para que esos comercios vendan en línea, y que un modelo de lenguaje puede eliminarla: el comerciante sube una foto y algunos datos básicos (precio, talla, material, stock) y el sistema propone el título, la descripción, las etiquetas y la categoría.
Para el comprador, la propuesta de valor es descubrir productos locales con recomendaciones personalizadas según lo que ha visto, guardado o comprado. La startup también quiere cobrar una comisión por venta y, más adelante, un plan pagado para comercios con funciones avanzadas, aunque ese modelo de negocio todavía no está definido en detalle.
La feria de inversionistas es el hito que ordena todo el proyecto: si no hay una demostración funcional y convincente en esa fecha, la startup pierde la ventana de financiamiento de este año.

## Usuarios y volumen
Meta de 10.000 usuarios registrados en el primer año. La demanda no está validada: no hay usuarios piloto ni lista de espera. Se esperan picos durante campañas en redes sociales.
Se estima que, de esa meta, alrededor de un 10 % serían comercios y el resto compradores, pero la proporción es una suposición de los fundadores y no se basa en datos. Tampoco se sabe cuántos productos publicaría cada comercio: podrían ser desde unos pocos hasta varios cientos, lo que cambia mucho el volumen de llamadas al modelo para generar descripciones.
Las campañas en redes sociales podrían concentrar en pocas horas una cantidad de visitas muy superior a la habitual, y no hay mediciones previas que permitan dimensionar esos picos. Durante la feria de inversionistas se espera además una demostración en vivo, con varias personas usando el sistema al mismo tiempo desde sus teléfonos.

## Requisitos funcionales
- Registro de comercios y publicación de productos
- Generación automática de descripciones con IA
- Recomendaciones personalizadas de productos
- Carrito de compras y pagos en línea
- Moderación del contenido generado y publicado
- Seguimiento de despachos
- El comerciante debe poder revisar, editar y aprobar la descripción generada antes de publicarla
- Carga de fotos desde el teléfono, con recorte y compresión básicos
- Búsqueda del catálogo por texto, categoría, precio y comuna
- Perfil público de cada comercio con sus productos y su reputación
- Calificaciones y comentarios de los compradores sobre los productos y los comercios
- Notificaciones al comercio por cada venta y al comprador por cada cambio en el estado del despacho
- Panel básico para el comercio con ventas, productos más vistos y stock disponible

## Requisitos no funcionales
- Protección de los datos personales y de pago
- Control del gasto en inferencia de IA
- Disponibilidad durante las campañas
- Tiempo de carga del catálogo menor a 3 segundos
- Los textos generados no deben inventar características que el comerciante no indicó
- La interfaz debe funcionar bien en teléfonos de gama baja y con conexiones móviles lentas
- Registro de las descripciones generadas y de quién las aprobó, para responder ante reclamos
- Posibilidad de cambiar de proveedor de LLM sin reescribir la aplicación

## Restricciones
- Plazo de 3 meses hasta la feria de inversionistas
- Presupuesto mínimo: créditos gratuitos de la nube y de la API de IA
- Dependencia de APIs externas de IA con precios variables
- Los créditos gratuitos de la nube vencen en un año y no hay presupuesto comprometido para después
- Los fundadores no pueden contratar personal adicional antes de conseguir financiamiento
- Los datos de los compradores y de los pagos quedan sujetos a la Ley 21.719 de protección de datos personales

## Equipo
2 desarrolladores junior recién egresados, sin experiencia en sistemas en producción, pagos ni modelos de IA. Sin diseñador ni QA.
Ambos conocen JavaScript y han hecho proyectos universitarios con React y Node.js, además de algo de Python. Ninguno ha operado un servidor en producción, configurado monitoreo ni respondido a un incidente. Los fundadores no son técnicos: uno viene del área comercial y el otro de marketing digital, y dedican su tiempo a buscar inversionistas y comercios interesados. No hay un mentor técnico ni un asesor externo con experiencia en comercio electrónico.

## Integraciones
- Pasarela de pagos
- API de un proveedor de LLM
- Empresa de logística para los despachos
- Inicio de sesión con cuentas de redes sociales para reducir la fricción del registro
- Servicio de almacenamiento de imágenes con entrega por CDN
- Servicio de correo transaccional para confirmaciones y notificaciones

## Decisiones a evaluar
- Alcance: marketplace completo vs MVP de catálogo con IA y pagos de terceros
