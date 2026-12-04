# Historial de prompts

Este archivo describe los archivos de esta carpeta y registra los cambios entre
versiones de las plantillas de prompts.

## Descripción de los archivos

| Archivo | Descripción |
| --- | --- |
| `support_prompt_v1.yaml` | Plantilla inicial para Nubbix, conservada como referencia. |
| `support_prompt_v6.yaml` | Versión anterior con respuesta de dos campos, conservada como referencia. |
| `support_prompt_v7.yaml` | Plantilla activa: cuatro campos, confianza en la categoría y acciones sugeridas para el agente humano. |
| `instructions_v1.txt` | Instrucciones de la etapa anterior. Se conservan como referencia; la aplicación ahora utiliza el YAML. |
| `context_v1.txt` | Contexto de la etapa anterior, vacío. Se conserva como referencia; la aplicación ahora utiliza el YAML. |
| `CHANGELOG.md` | Descripción de los archivos e historial de cambios de los prompts. |
| `input_moderation.yaml` | Prompt v1 para el modelo alternativo de moderación de entrada. |

## Convención de versiones

- Cada YAML versiona el experimento completo: instrucciones, contexto y parámetros.
- Los archivos usan nombres como `support_prompt_v1.yaml`, `support_prompt_v2.yaml`, etc. El campo `version` debe coincidir con el nombre elegido.
- `PROMPT_FILE` en `config.toml` selecciona el YAML que usarán ambos proveedores.
- `PromptBuilder` valida la entrada y completa `{consulta}` y, si existe, `{contexto}`.
- Las llaves literales del JSON se escriben dobles en la plantilla: `{{"category": "..."}}`.
- Para conservar una versión que quieras comparar, copiá el archivo a una versión nueva antes de modificarlo.
- Al registrar una prueba, indicá el YAML, el proveedor, el modelo y los parámetros utilizados.

## Historial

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
