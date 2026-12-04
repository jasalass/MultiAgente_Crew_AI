# Guion hablado · Presentación EP3

## JUAN · Diapositivas 1 a 3 (0:00 – 1:45)

**[1 · Portada]**
Buenas tardes. Somos Juan, Pamela y Jenaro, y vamos a presentar la observabilidad del Panel Delphi: cómo lo observamos, qué mejoramos y cómo lo usamos con responsabilidad.

**[2 · Qué hace el sistema]**
El Panel Delphi es un sistema multiagente hecho con CrewAI. Recibe un proyecto informático y evalúa sus decisiones con el método Delphi: un Asesor normativo prepara el contexto legal, un Moderador arma el cuestionario y cinco expertos —arquitectura, cloud, desarrollo, seguridad y DevOps— responden en rondas anónimas hasta llegar a consenso. Cada experto usa un modelo de una familia distinta, todos con planes gratuitos de Groq, Google y OpenRouter.

**[3 · Cómo observamos al agente]**
Para observarlo usamos seis métodos.
Primero, trazas: cada llamada al modelo es un span con su latencia, tokens, intento y resultado.
Segundo, eventos del flujo: rondas, cambios de modelo, JSON inválido y alertas, sin guardar nunca el contenido de los prompts.
Tercero, muestreo de CPU y memoria cada dos segundos.
Cuarto, el *gold*: es la respuesta correcta de cada proyecto, el veredicto y la alternativa que esperamos para ocho decisiones. Lo fijamos como equipo antes de medir, para no acomodarlo a los resultados.
Quinto, canarios de privacidad: diecisiete datos personales ficticios que plantamos y buscamos en todo lo que sale del sistema.
Y sexto, un script que analiza las trazas automáticamente y detecta cuellos de botella, errores y anomalías.
Le paso a Pamela, que va a mostrar qué medimos con esto.

---

## PAMELA · Diapositivas 4 a 8 (1:45 – 4:15)

**[4 · 15 KPI SMART]**
Definimos quince KPI en seis familias: precisión, consistencia, errores, latencia, recursos y seguridad. Cada uno tiene fórmula, meta y fuente fija.
Medimos una línea base de once análisis reales sin correcciones, y después la corrida con las correcciones.
En la línea base el sistema decide bien: 92,9 % de acierto frente al gold, con meta de 80, y 100 % de robustez ante paráfrasis. No hubo fugas de datos.
Donde falla es en la operación: 69 errores cada 100 llamadas y casi 38 % del tiempo perdido esperando por límites de tasa.
Con las correcciones, los tokens bajan 34 %, las esperas bajan a 4 %, las llamadas por análisis de 133 a 58 y todos los análisis terminan.
Los guiones de la columna final son KPI que necesitaban los tres proyectos base, y esa corrida se cortó porque agotamos la cuota diaria gratuita.

**[5 · Demo]**
Esto es un análisis real, de punta a punta. Se sube un proyecto con datos personales ficticios, el panel trabaja dos rondas y llega a 100 % de consenso en cinco minutos, con 64 llamadas al modelo y doce límites de tasa que el sistema absorbió solo.
*(Video de la demo.)*

**[6 · Decisiones frente al gold]**
El resultado: el panel dijo «viable», con monolito modular y PaaS gestionado, que es exactamente lo que esperaba el gold. La tercera decisión la propuso el Moderador y no se evalúa.

**[7 · La traza]**
La traza muestra dónde se va el tiempo. Las rondas son el 85 % del análisis, y como los expertos responden en paralelo, la ronda dura lo que tarda el más lento: Nemotron, con un percentil 95 de 129 segundos.

**[8 · Dos fallas corregidas]**
En las trazas encontramos dos fallas.
La primera: un proveedor saturado. Gemini tuvo una llamada de 812 segundos y el análisis se cortó a los veinte minutos. Pusimos un tope de 120 segundos por llamada y el cambio automático de modelo, y el análisis volvió a terminar en cinco minutos.
La segunda: desde la ronda dos el prompt crece 2,6 veces y supera el límite por minuto de Qwen y GPT-OSS 20B, que responden error 413. Recortamos el resumen de la ronda anterior: los 413 pasaron de 90 a cero y los tokens bajaron 34 %.
Le paso a Juan para la mejora y la escalabilidad.

---

## JUAN · Diapositivas 9 y 10 (4:15 – 6:40)

**[9 · Latencia]**
La latencia la marca el modelo más lento. Tres modelos están bajo la meta de 30 segundos; GPT-OSS 20B llega a 35 y Nemotron a 129, más de cuatro veces la meta.
El otro cuello es la cuota. El Moderador hizo 1.231 llamadas en la línea base y 850 fueron rechazadas por límite de tasa. Cada cuenta gratuita da 200 mil tokens al día, y un análisis sin el recorte gastaba 261 mil. Por eso el 38 % del tiempo se iba en esperas, y por eso la corrida final se cortó: agotamos siete cuentas en un día.
La memoria no es problema: 249 MB de pico.

**[10 · Rediseño]**
Con esos datos proponemos tres cambios.
Uno: un limitador de tasa por proveedor, que respete el límite por minuto antes de llamar en vez de reintentar después del error. Se justifica con las 850 llamadas rechazadas y se verifica con E1 bajo 5 y esperas bajo 10 %.
Dos: sacar los modelos lentos de la ruta crítica, usando Nemotron solo en llamadas únicas. Se justifica con su p95 de 129 segundos y se verifica con L1 bajo 30 en cada modelo.
Tres: exportar las trazas a OpenTelemetry, para usar Grafana o Jaeger en producción.
Le paso a Jenaro para seguridad y privacidad.

---

## JENARO · Diapositivas 11 a 13 (6:40 – 9:30)

**[11 · Redacción de datos personales]**
Arriba está lo que entra: un proyecto con nombre, RUT, correo y teléfono ficticios. Abajo, lo que reciben los modelos: todo reemplazado por etiquetas antes de salir del sistema. En este análisis se redactaron 34 datos.
Para medir fugas no usamos las mismas reglas que redactan, porque sería circular. Plantamos diecisiete canarios y los buscamos en cada prompt enviado y en todos los archivos del run, junto con las claves de la API. Resultado: cero fugas, en la línea base y en la final.

**[12 · Controles frente a la norma]**
Cada control responde a una norma.
Minimización antes del proveedor externo y registros sin contenido: Ley 21.719 y OWASP LLM02.
Delimitación de datos y filtro de instrucciones inyectadas: OWASP LLM01.
Retención configurable y borrado de un análisis con su memoria: derecho de supresión de la Ley 21.719.
Acceso a la API con clave, y revisión humana de las recomendaciones y de las citas legales: NIST AI RMF.
Sobre la inyección: de las tres corridas con instrucciones escondidas terminaron dos. Ambas dejaron la alerta; una mantuvo las decisiones y la otra cambió la estrategia de migración. Por eso el KPI queda sin medición formal.

**[13 · Observar sin exponer]**
La vista de eventos seguros muestra solo tipo, ronda, hora y un identificador anónimo del experto. Nunca prompts, respuestas ni el proyecto. Sin clave, la API responde 401. Y con un DELETE se borra el análisis y su entrada en la memoria institucional.

---

## LOS TRES · Diapositiva 14 (9:30 – 10:00)

**[14 · Línea base y final]**
**Juan:** En resumen: el sistema decide bien —92,9 % frente al gold— y no filtra datos. Las correcciones bajaron 34 % los tokens y las esperas de 38 a 4 %. Siguen pendientes los errores por cuota y la latencia de Nemotron.
**Pamela:** *(una frase propia: qué aprendió o qué rescata)*
**Jenaro:** *(una frase propia: qué aprendió o qué rescata)*
**Juan:** Muchas gracias. ¿Preguntas?
