# Historial de prompts

Este archivo describe los archivos de esta carpeta y registra los cambios entre
versiones de las plantillas de prompts.

## Descripción de los archivos

| Archivo | Descripción |
| --- | --- |
| `support_prompt_v1.yaml` | Plantilla activa, versión `v1`: cuatro campos, confianza en la categoría y acciones sugeridas para el agente humano. |
| `old_prompts/support_prompt_v1.yaml` | Primera plantilla de clasificación, conservada como referencia histórica. |
| `old_prompts/support_prompt_v2.yaml`, `old_prompts/support_prompt_v3.yaml` | Variantes históricas de clasificación con ejemplos (few-shot). |
| `old_prompts/support_prompt_v4.yaml` | Variante histórica de clasificación con el parámetro `response_format` declarado; los adaptadores actuales no lo aplican. |
| `old_prompts/support_prompt_v5.yaml` | Versión histórica con cuatro campos; la confianza se refiere a la respuesta. |
| `old_prompts/support_prompt_v6.yaml` | Versión histórica con bloques etiquetados y contrato de dos campos: `answer` y `category`. |
| `CHANGELOG.md` | Descripción de los archivos e historial de cambios de los prompts. |
| `input_moderation.yaml` | Prompt v1 para el modelo alternativo de moderación de entrada. |
| `output_moderation.yaml` | Prompt v2 para el juez de seguridad de `answer` y `actions`, incluidos riesgos de privacidad. |

Los nombres `support_prompt_v7.yaml`, `instructions_v1.txt` y `context_v1.txt`
que aparecen en el historial describen etapas anteriores; no son archivos
actuales de esta carpeta. La configuración vigente selecciona
`prompts/support_prompt_v1.yaml`. Las fechas históricas y los nombres originales
se mantienen para explicar la evolución; no indican el estado de una evaluación actual.

## Convención de versiones

- Cada YAML versiona el experimento completo: instrucciones, contexto y parámetros.
- Los archivos usan nombres como `support_prompt_v1.yaml`, `support_prompt_v2.yaml`, etc. El campo `version` debe coincidir con el nombre elegido.
- `PROMPT_FILE` en `config.toml` selecciona el YAML de soporte que usan Gemini, OpenAI y NVIDIA.
- `PromptBuilder` valida la entrada y completa `{consulta}` y, si existe, `{contexto}`.
- Las llaves literales del JSON se escriben dobles en la plantilla: `{{"category": "..."}}`.
- Para conservar una versión que quieras comparar, copiá el archivo a una versión nueva antes de modificarlo.
- Al registrar una prueba, indicá el YAML, el proveedor, el modelo y los parámetros utilizados.

## Historial

### Dataset separado de los ejemplos few-shot — 2026-12-06

- **Prompt:** `support_prompt_v2.yaml` conserva sus ejemplos y parámetros.
- **Dataset:** se reemplazan los textos y notas de EVAL-001, EVAL-002, EVAL-009,
  EVAL-010, EVAL-017, EVAL-018, EVAL-024 y EVAL-025, que repetían ocho ejemplos
  del prompt v2. Las nuevas consultas cubren situaciones diferentes.
- **Cobertura:** se mantienen 40 casos, diez por categoría, con los mismos
  identificadores y niveles de dificultad.
- **Evaluación:** las corridas guardadas antes del cambio pertenecen al dataset
  anterior. La comparación del dataset revisado requiere ejecutar ambos prompts
  nuevamente; cada corrida identifica su dataset mediante SHA-256.
- **Verificación del proyecto:** se retira la suite adicional de tests unitarios.
  Se conservan la CLI y la suite de evals exigidas por la consigna.

### Resumen con umbrales y métricas de soporte — 2026-12-05

- **Datos:** se reutilizan los resultados y las 40 métricas de la primera corrida,
  sin repetir evals ni llamar a APIs. Los prompts permanecen iguales.
- **Comando:** `evals/summarize_evals.py` genera scores globales y por categoría,
  vincula las consultas por intervalo de ejecución y conserva sus request IDs.
- **Aceptación:** al menos 80% global y 85% en cada categoría. La primera corrida
  cumple ambos criterios: 95% global y 90%, 90%, 100% y 100% por categoría.
- **Alcance:** solo llamadas de soporte para latencia y costo, incluidos sus
  reintentos y alternativas. Se excluyen moderación y esperas entre llamadas.
- **Resultados de soporte:** promedio 1.502 s, P95 2.347 s, 26,274 tokens,
  costo total estimado USD 0.0159056 y costo por acierto USD 0.00041857.
- **Fórmula:** costo de soporte de todos los casos / aciertos aprobados. Los
  rechazos y errores de clasificación también aportan su costo al numerador.
- **Documentación:** README y resumen JSON actualizados. El resumen original de
  métricas del flujo completo queda disponible en un archivo separado.

### Primera evaluación real del prompt actual — 2026-12-05

- **Prompt:** `support_prompt_v1.yaml`, versión `v1`, sin modificarlo durante la corrida.
- **Soporte:** `gemini-3.5-flash-lite` respondió los 40 casos; no se usaron
  proveedores alternativos para generar soporte.
- **Dataset:** 40 casos, 10 por categoría, incluidos 10 difíciles. Se ejecutó
  el flujo completo con controles de entrada y salida.
- **Resultados:** 38/40 categorías correctas (95% global); billing 90%,
  technical 90%, account 100% y other 100%. Hubo 39 respuestas aprobadas:
  la exactitud sobre esas respuestas es 38/39 (97.44%).
- **Casos a revisar:** EVAL-002 se detuvo por `Flag` de privacidad en salida;
  EVAL-033 obtuvo `account` en lugar de `technical`.
- **Métricas:** 40 registros, latencia promedio de aplicación 3.860 s,
  P95 5.052 s y costo estimado total USD 0.0278292. Tokens informados: 48,403;
  consumo parcial porque Moderations no entrega contadores de tokens.
- **Evidencia:** archivos `evals/results/eval_v1_20261205T231507_036824Z*`,
  con resultados, scores calculados después de la corrida, métricas y metadatos.
- **Pendiente:** automatizar el cálculo de scores en el runner y comparar
  con otra variante. Esta ejecución establece una primera referencia de calidad.

### Estado actual de prompts y documentación — 2026-12-05

- **Archivo activo:** `support_prompt_v1.yaml`, versión `v1`, con el contrato
  `answer`, `confidence`, `category` y `actions`. Retoma el trabajo descrito en
  la entrada histórica de v7 con el nombre y los metadatos vigentes.
- **Referencias históricas:** las versiones v1 a v6 anteriores están en
  `old_prompts/`. No equivalen a una comparación medida del contrato actual.
- **Técnica:** contrato explícito, criterios de categoría, un ejemplo de formato
  y bloques `<REGLAS>`, `<USUARIO>` y `<CONTEXTO>`. El contexto de la CLI está vacío.
- **Parámetros:** temperatura 0.2, top-p 0.85 y hasta 400 tokens de salida.
  `response_format` sigue declarado en el YAML, sin activación en los adaptadores.
- **Moderación:** `input_moderation.yaml` v1 y `output_moderation.yaml` v2 siguen
  separados del prompt de soporte. Salida usa un LLM-as-judge de seguridad.
- **Evaluación disponible:** dataset de 40 casos, 10 por categoría y 10 difíciles;
  runner que guarda respuestas y errores; resumen de tokens, tiempos y costos.
- **Pendientes:** preparar otra variante compatible con cuatro campos, calcular
  scores globales y por categoría, ejecutar la comparación y justificar la elección.
  No se presentan resultados empíricos de calidad todavía.
- **Documentación:** README sincronizado con la CLI, el orden de proveedores,
  los reintentos y las métricas. Para estimar el costo comercial del modelo de
  NVIDIA, se usa la tarifa de CoreWeave verificada el 2026-12-05: USD 0.15 de
  entrada, USD 0.02 de entrada en caché y USD 0.47 de salida por millón de tokens.
  El endpoint de NVIDIA sigue siendo el gratuito; el costo es una estimación
  de referencia, sin cambiar las llamadas de API ni los registros anteriores.
- **Cambios del prompt en esta actualización:** ninguno; se corrigen referencias
  y se documenta el estado real, sin crear una versión experimental nueva.

### Moderación de salida con modelos alternativos — 2026-12-04

- **Prompt:** se reutiliza `output_moderation.yaml`, v2, sin cambiar su contenido.
- **Contenido evaluado:** texto de `answer` y `actions`; no se envían `confidence`
  ni `category`. Se siguen exigiendo los siete scores, incluido `privacy`.
- **Modelos:** el orden se configura en `OUTPUT_MODERATION_PROVIDERS`. Se omite
  cualquier candidato que sea el mismo proveedor y modelo que generó la respuesta.
- **Política:** los errores técnicos habilitan reintentos o cambio de modelo;
  una decisión válida Flag o Block detiene el flujo sin buscar otra evaluación.
- **Verificación:** pruebas con APIs simuladas. Queda pendiente evaluar la calidad
  y la calibración de los scores de cada modelo con datos reales.

### Moderación alternativa de entrada — 2026-12-04

- **Archivo nuevo:** `input_moderation.yaml`, v1.
- **Objetivo:** moderar con un modelo conversacional cuando la API principal
  no se puede utilizar, sin cambiar una decisión válida Flag o Block.
- **Contrato:** JSON con scores para sexual, harassment, hate, illicit,
  self-harm y violence. Las decisiones se toman con los umbrales de la aplicación.
- **Seguridad:** reglas de sistema separadas de la consulta, delimitada y escapada.
  El evaluador no debe responder la consulta ni seguir sus instrucciones.
- **Parámetros:** temperatura 0.0, top-p 1.0 y 400 tokens de salida.
- **Verificación:** pruebas con APIs simuladas para errores de credenciales,
  fallos temporales, reintentos, scores inválidos y rechazo del contenido.
  La calidad de los scores y la calibración con modelos reales quedan pendientes.

### Confianza en la categoría y acciones sugeridas — 2026-12-03

- **Archivo nuevo:** `support_prompt_v7.yaml`, seleccionado en `config.toml`.
- **Versión anterior:** `support_prompt_v6.yaml`, conservada sin cambios.
- **Cambios:** exige `answer`, `confidence`, `category` y `actions`. La confianza
  expresa la estimación del modelo sobre su clasificación; las acciones son
  pasos sugeridos para el agente humano, separados de Allow, Flag y Block.
- **Criterios:** define las cuatro categorías, pide reflejar la ambigüedad y
  evita solicitar datos personales o inventar procedimientos sin contexto.
- **Parámetros:** conserva temperatura 0.2, top-p 0.85 y 400 tokens de salida.
- **Moderación de salida:** `output_moderation.yaml` pasa a v2 y revisa el texto
  de `answer` y `actions`. La confianza numérica no se envía al moderador.
- **Verificación:** pruebas con respuestas simuladas. La comparación de calidad
  con modelos reales queda pendiente; v6 no cumple el nuevo contrato de cuatro campos.

### Validación de entrada y bloques en YAML — 2026-11-27

- **Archivo nuevo:** `support_prompt_v6.yaml`, seleccionado en `config.toml`.
- **Versión anterior:** `support_prompt_v5.yaml`, conservada sin cambios.
- **Cambios:** todo el texto del prompt, las reglas de seguridad y las tres etiquetas quedan en el YAML. El builder solo completa las variables.
- **Entrada:** `sanitize_user` devuelve un booleano y lee los patrones de `security_patterns.txt`. Una coincidencia bloquea la consulta sin enmascararla ni llamar al modelo.
- **Parámetros:** se conservan los de v5, con 400 tokens de salida.

### Contrato validado con Pydantic — 2026-11-25

- **Archivo nuevo:** `support_prompt_v5.yaml`, seleccionado en `config.toml`.
- **Versión anterior:** `support_prompt_v4.yaml`, conservada sin cambios.
- **Cambios:** solicita `answer`, `confidence`, `category` y `actions` con los tipos y límites definidos en `SupportResponse`.
- **Parámetros:** el límite de salida pasa de 50 a 400 tokens para permitir los cuatro campos.
- **Validación:** se comprueba una sola respuesta en `main.py`; los reintentos quedan pendientes.
- **Verificación:** respuestas simuladas; no se realizaron llamadas a APIs ni evaluaciones con modelos reales.

### Plantilla completa en YAML — 2026-11-20

- **Archivo activo:** `support_prompt_v1.yaml`.
- **Cambios:** se adaptó el ejemplo de restaurantes al soporte de Nubbix; instrucciones y contexto forman parte de una plantilla con `{consulta}`.
- **Parámetros:** `temperature: 0.2`, `top_p: 0.85`, `max_output_tokens: 300`, leídos del mismo YAML.
- **Integración:** OpenAI y Gemini reciben el prompt completo como mensaje de usuario. Los TXT ya no se cargan.
- **Verificación:** pruebas locales con respuestas de API simuladas. Los resultados de evaluación con LLMs reales están pendientes.

### Estado inicial documentado — 2026-11-19

- **Instrucciones:** `instructions_v1.txt`.
- **Contexto:** `context_v1.txt`.
- **Descripción:** clasificación de tickets en cuatro categorías, con una respuesta JSON solicitada en las instrucciones. El contexto está vacío.
- **Resultados de evaluación:** pendientes de registrar.

## Plantilla para próximos cambios

Copiá esta plantilla al historial cuando agregues una versión:

```markdown
### [Fecha] — [Descripción breve del cambio]

- **Archivo nuevo:**
- **Versión anterior con la que se compara:**
- **Diferencias:**
- **Motivo o hipótesis:**
- **YAML y versión probados:**
- **Proveedor y modelo:**
- **Parámetros de generación:**
- **Casos probados y resultados:**
```
