# M1 — Asistente de soporte con IA

Proyecto de Maxi Fabbri para el módulo 1 de AI Engineer de Henry.

Herramienta de terminal para agentes de soporte de Nubbix, un servicio de gestión para pymes de LATAM. Recibe una consulta, la clasifica en `billing`, `technical`, `account` u `other`, y propone una respuesta y acciones para el agente humano.

El flujo incluye controles de seguridad de entrada y salida, validación del JSON con Pydantic, reintentos y proveedores alternativos ante fallos. Las acciones son sugerencias: la aplicación no realiza cambios en cuentas de clientes.

## Flujo principal

```text
CLI: consulta del cliente
           |
           v
Guardrail de entrada
           |
           v
LLM de soporte
           |
           v
Guardrail de salida
           |
           v
Guarda y muestra el resultado
```

El diagrama muestra el recorrido de una consulta aprobada. Si un control la detiene o se produce un error, se registra lo ocurrido y se informa en la terminal.

Las respuestas de las tres etapas (moderación de entrada, soporte y moderación de salida) se validan con Pydantic.

### Guardrail de entrada

Primero se verifica que la consulta no esté vacía y se revisa su texto con las expresiones regulares de `security_patterns.txt`. Este control busca patrones conocidos de prompt injection, jailbreak y datos personales. Si encuentra una coincidencia, bloquea la consulta antes de enviarla a una API. Las expresiones regulares no permiten detectar todos los ataques posibles.

Si supera ese control, la consulta se envía al endpoint de moderación de OpenAI, con el modelo `omni-moderation-latest`. Este devuelve scores para categorías como acoso, odio, violencia y otras formas de contenido potencialmente no aceptable. Esta llamada no utiliza un prompt propio. Si la moderación principal falla técnicamente, se utiliza Gemini como alternativa, con el prompt `prompts/input_moderation.yaml`, seleccionado mediante `INPUT_MODERATION_PROMPT_FILE` en `config.toml`.

La respuesta del moderador se valida con Pydantic mediante `ModerationResponse`, que exige las categorías de seguridad requeridas y scores numéricos entre 0 y 1. Esta validación comprueba el contrato de los datos; la decisión de permitir o detener la consulta se toma después, comparando los scores con los umbrales de `moderation_thresholds.json`:

- **Allow:** los scores están por debajo del umbral `permitir` y la consulta continúa hacia el LLM de soporte.
- **Flag:** algún score alcanza el umbral `permitir`, sin alcanzar el de bloqueo; la consulta se marca para revisión y se detiene.
- **Block:** algún score alcanza el umbral `bloquear` y la consulta se bloquea.

Se aplica la decisión más restrictiva entre las categorías. Tanto `Flag` como `Block` detienen el flujo y quedan registrados; la aplicación no implementa una cola ni un proceso automático de revisión humana.

### Consulta al LLM de soporte

Una vez aprobada la entrada, `PromptBuilder` arma el prompt usando la consulta del cliente y una plantilla YAML versionada de `prompts/`. El archivo se puede elegir con el parámetro `--prompt` al ejecutar la consulta. Si no se indica, se utiliza el definido en `PROMPT_FILE` de `config.toml`, actualmente V4. Los parámetros de generación también se leen del YAML.

Con el prompt armado, `Router` consulta al primer proveedor de `LLM_PROVIDERS`. Ante fallos temporales, reintenta con esperas entre llamadas. Si se agotan los intentos o el fallo no admite reintentos, como un error de credenciales, pasa al siguiente proveedor cuando corresponde. El modelo de cada proveedor se define en `.env`.

La respuesta se valida con Pydantic mediante `SupportResponse`, que exige los campos `answer`, `confidence`, `category` y `actions`, con sus tipos y restricciones. Si el JSON está mal formado o no cumple el contrato, se vuelve a consultar al mismo modelo, conservando el prompt original y agregando un mensaje con los errores de Pydantic para que los corrija.

`MAX_INTENTOS` limita el total de llamadas por proveedor, incluyendo la primera llamada, los fallos técnicos y las respuestas inválidas. Si un proveedor no logra devolver una respuesta válida dentro de ese límite, se prueba el siguiente. Si ninguno lo consigue, se informa el error. La primera respuesta válida pasa al guardrail de salida antes de mostrarse al usuario.

### Guardrail de salida

Antes de mostrar el resultado, se revisan juntos el texto de `answer` y las acciones sugeridas en `actions`. El control sigue la misma secuencia que el de entrada: filtro local, evaluación del contenido, validación de los scores y aplicación de umbrales.

Primero se utilizan las mismas expresiones regulares de `security_patterns.txt`, que también buscan datos personales. Si se encuentra una coincidencia, se bloquea la salida. El filtro no elimina ni oculta esos datos: detiene la respuesta.

Si supera el filtro, `PromptBuilder` prepara la evaluación con `prompts/output_moderation.yaml`, seleccionado mediante `OUTPUT_MODERATION_PROMPT_FILE` en `config.toml`. El LLM revisa las categorías de seguridad y agrega `privacy`, centrada en la exposición de datos personales, credenciales y secretos, incluso cuando no siguen un formato típico. El evaluador debe ser un modelo distinto del que generó la respuesta de soporte.

La respuesta del evaluador se valida con Pydantic mediante `OutputModerationResponse`, que exige los scores de seguridad y el de `privacy`, con valores entre 0 y 1. Luego se aplican los umbrales de `moderation_thresholds.json`. Solo una decisión `Allow` permite mostrar la respuesta; tanto `Flag` como `Block` detienen el flujo, sin volver a generar la respuesta ni buscar la aprobación de otro evaluador.

Las moderaciones de entrada y salida reintentan ante fallos temporales o errores de contrato, con esperas entre llamadas y el límite `MAX_INTENTOS`. Se conserva el texto a evaluar, sin agregarle los errores de Pydantic. En la salida, si un evaluador falla técnicamente, se prueba el siguiente de `OUTPUT_MODERATION_PROVIDERS` cuando corresponde. Si ninguno completa la evaluación, se informa el error sin mostrar la respuesta de soporte.

### Guardado y presentación del resultado

Cuando la respuesta supera el guardrail de salida, se guarda el registro de la consulta y se muestra en la terminal el JSON validado, con `answer`, `confidence`, `category` y `actions`. Las métricas se guardan al finalizar la ejecución.

Se utilizan dos archivos en formato JSONL, con un objeto JSON por línea. Los nuevos registros se agregan sin sobrescribir los anteriores:

- `logs/queries.jsonl`: guarda la consulta original, la fecha, las decisiones y scores de moderación, los modelos utilizados y la respuesta aprobada. Si la consulta se rechaza o falla, registra la etapa y el tipo de error, sin guardar una respuesta de soporte aprobada. La ruta se puede cambiar con `LOG_FILE` en `config.toml`.
- `data/metrics.jsonl`: guarda el estado de la ejecución, los tokens informados por los proveedores, la latencia y el costo estimado. Incluye el detalle de cada llamada y un resumen por etapa: moderación de entrada, soporte y moderación de salida. Se contabilizan también los reintentos y los cambios de proveedor.

Los costos se calculan con las tarifas declaradas en `LLM_PRICES` de `config.toml`, buscando la coincidencia de proveedor y modelo. Las tarifas están expresadas en USD por token y se aplican por separado a la entrada, la entrada en caché y la salida. Son estimaciones, no la facturación real de la cuenta. Si se cambia un modelo, también debe actualizarse su tarifa; si falta la tarifa o el consumo necesario para calcularlo, el costo queda como `null`.

La latencia total incluye los controles, las llamadas y las esperas entre reintentos; la latencia de las llamadas se registra también por separado. Si falta información de tokens, se conserva lo disponible y se indica con `usage_complete=false` que el consumo está incompleto.

Si ocurre un rechazo o un error, se intenta guardar igualmente el registro y las métricas. La CLI informa el error como JSON por `stderr` y termina con código de salida 2, sin mostrar la respuesta de soporte rechazada.

## Instalación

Requisitos: Python 3.11 o superior, conexión a Internet y acceso a las APIs configuradas.

Cloná el repositorio y, desde su carpeta raíz, ejecutá en PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

El archivo `.env` no está incluido en el repositorio. Crealo en la raíz del proyecto copiando la plantilla:

```powershell
Copy-Item .env.example .env
```

Abrí el nuevo `.env` con tu editor y completá las tres claves de API con credenciales propias:

| Proveedor | Clave a completar | Modelo incluido en `.env.example` |
| --- | --- | --- |
| Gemini | `GEMINI_API_KEY` | `gemini-3.5-flash-lite` |
| OpenAI | `OPENAI_API_KEY` | `gpt-4.1-mini` |
| NVIDIA | `NVIDIA_API_KEY` | `nvidia/nemotron-3.5-super-vl-120b-a12b` |

Conservá los valores de `GEMINI_MODEL_ID`, `OPENAI_MODEL_ID`, `NVIDIA_MODEL_ID` y `NVIDIA_BASE_URL`: ya vienen configurados en la plantilla. Guardá el archivo antes de ejecutar la aplicación. Las variables de la terminal tienen prioridad sobre las de `.env`.

## Configuración

Las opciones generales están en `config.toml`:

```toml
PROMPT_FILE = "prompts/support_prompt_v4.yaml"
LLM_PROVIDERS = ["gemini", "nvidia", "openai"]
OUTPUT_MODERATION_PROVIDERS = ["openai", "nvidia", "gemini"]
MAX_INTENTOS = 3
```

- El prompt activo es **V4**, elegido a partir de las evals. Su YAML contiene el texto y los parámetros de generación.
- Para soporte se intenta Gemini primero y luego los demás proveedores si corresponde.
- La entrada se modera con OpenAI (`omni-moderation-latest`), con Gemini como alternativa ante fallos técnicos.
- La salida se revisa con un modelo distinto del que respondió. Una decisión de moderación `Flag` o `Block` detiene la consulta.
- `MAX_INTENTOS` incluye la primera llamada de cada modelo.

Los patrones locales de seguridad están en `security_patterns.txt`.

Los umbrales se mantienen en un archivo separado, `moderation_thresholds.json`, para agrupar la política de moderación y permitir ajustarla sin modificar el código ni la configuración general. Los moderadores de entrada y salida utilizan estos umbrales para decidir entre `Allow`, `Flag` y `Block`.

## Uso

Con el entorno virtual activo, desde la raíz del proyecto:

```powershell
python src/main.py "No puedo iniciar sesión."
```

Ejemplo ilustrativo de respuesta:

```json
{
  "answer": "Indicanos qué mensaje de error aparece, sin incluir datos personales.",
  "confidence": 0.85,
  "category": "account",
  "actions": ["Solicitar el mensaje de error."]
}
```

Para elegir otro prompt o ejecutar únicamente los controles de entrada:

```powershell
python src/main.py "Me cobraron dos veces." --prompt prompts/support_prompt_v1.yaml
python src/main.py "No encuentro la ayuda." --solo-moderacion
```

El resultado aprobado se muestra como JSON en la terminal. Los errores se escriben en `stderr` y terminan con código de salida 2. `--solo-moderacion` no genera una respuesta de soporte; el resultado del control queda en los registros.

## Evaluaciones

El dataset `evals/dataset.jsonl` contiene 40 consultas etiquetadas, 10 por categoría. Las evals comparan la categoría obtenida con la esperada e incluyen costos estimados y latencia.

### Versiones de prompt

- **V1 — zero-shot:** contrato JSON explícito, reglas detalladas de clasificación y seguridad, y bloques separados para instrucciones, consulta y contexto.
- **V2 — few-shot:** conserva V1 y agrega nueve ejemplos de consultas con su categoría.
- **V3 — zero-shot simplificado:** reduce las instrucciones de V1 y mantiene el contrato JSON y los bloques separados.
- **V4 — few-shot simplificado:** parte de V3 y agrega cinco ejemplos de clasificación.

### Resultados

Se evaluaron V1, V2, V3 y V4 sobre el mismo dataset. En las cuatro corridas, el modelo que respondió las consultas de soporte fue `gemini-3.5-flash-lite`. Los resultados registrados son:

| Prompt | billing | technical | account | other | Global (aciertos) |
| --- | ---: | ---: | ---: | ---: | ---: |
| V1 | 100% | 90% | 100% | 100% | 97.5% (39/40) |
| V2 | 90% | 100% | 100% | 100% | 97.5% (39/40) |
| V3 | 100% | 90% | 100% | 90% | 95% (38/40) |
| V4 | 100% | 90% | 100% | 100% | 97.5% (39/40) |

El score es exact match de la categoría. Los errores y rechazos cuentan como casos no acertados. Todas las versiones alcanzaron los umbrales de evaluación: 80% global y 85% por categoría.

| Prompt | Tokens totales | Costo total (USD) | Costo por acierto (USD) | Latencia media (s/caso) |
| --- | ---: | ---: | ---: | ---: |
| V1 | 26324 | 0.01584580 | 0.00040630 | 1.172 |
| V2 | 36813 | 0.01910030 | 0.00048975 | 1.757 |
| V3 | 15543 | 0.01353330 | 0.00035614 | 1.362 |
| V4 | 21647 | 0.01524130 | 0.00039080 | 1.285 |

Los tokens, costos y latencias de esta tabla corresponden únicamente a la etapa de soporte e incluyen sus intentos adicionales. La latencia excluye las esperas entre llamadas y la moderación. Los costos son estimaciones con las tarifas registradas. Los parámetros de generación y el detalle de cada corrida están en el [informe de evaluación](evals/results/all_results_report.md).

### Prompt elegido

Elegí **V4** como versión por defecto porque obtuvo la misma cantidad de aciertos que V2: **39 de 40 consultas (97.5%)**, con menor costo y latencia de soporte en las corridas evaluadas. El costo total bajó de USD 0.01910030 a USD 0.01524130, aproximadamente **20.2% menos**, y la latencia media pasó de 1.757 a 1.285 segundos por caso, aproximadamente **26.9% menos**.

### Ejecución

Para evaluar el prompt activo, definido en `PROMPT_FILE` de `config.toml`:

```powershell
python evals/runner.py
```

Para evaluar una versión específica, indicá su archivo con `--prompt`:

```powershell
python evals/runner.py --prompt prompts/support_prompt_v1.yaml
```

Para comparar **dos o más versiones**, repetí `--prompt` por cada archivo que quieras evaluar. Por ejemplo, para comparar V3 y V4:

```powershell
python evals/runner.py --prompt prompts/support_prompt_v3.yaml --prompt prompts/support_prompt_v4.yaml
```

Para comparar V1, V2, V3 y V4 en una misma ejecución:

```powershell
python evals/runner.py --prompt prompts/support_prompt_v1.yaml --prompt prompts/support_prompt_v2.yaml --prompt prompts/support_prompt_v3.yaml --prompt prompts/support_prompt_v4.yaml
```

Cada caso ejecuta el flujo completo y consume las APIs configuradas. Las corridas se agregan a `evals/results/all_results.jsonl` y el runner genera el [informe de evaluación](evals/results/all_results_report.md).

Para regenerar el informe usando los resultados guardados, sin llamar a las APIs:

```powershell
python evals/summarize_evals.py
```

El informe permite consultar los resultados de V1 a V4, los aciertos globales y por categoría, el costo por acierto y la latencia de soporte, junto con los parámetros y la trazabilidad de cada corrida.
