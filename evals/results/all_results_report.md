# Reporte de evaluación · Triage Nubbix

## 1. Qué se evaluó

- Fuente: `evals/results/all_results.jsonl`.
- Dataset: `evals/dataset.jsonl` · 40 casos medidos · 19 ambiguos o difíciles · billing: 10, technical: 10, account: 10, other: 10.
  - SHA-256: `c18338a8df0f877a791bbabd56fbc72a372bf1659938298b83f05a5a1116884e`.
- Umbrales técnicos de clasificación: **80% global** y **85% en cada categoría**.
- La nota del proyecto se evalúa con la rúbrica de la sección 5: **70/100** para aprobar y **81–100** para superar lo esperado. El porcentaje de aciertos no equivale a esa nota.
- Escenario de escala: **12,000 consultas/mes**. El valor predeterminado es 400 tickets/día × 30 días, suponiendo que todos pasan por el flujo.

| Corrida | Prompt | Orden de proveedores | Temperature | Support observado |
| --- | --- | --- | ---: | --- |
| Corrida A · v1 | support_full_zero_shot | gemini → nvidia → openai | 0.2 | gemini/gemini-3.5-flash-lite |
| Corrida B · v2 | support_full_few_shots | gemini → nvidia → openai | 0.2 | gemini/gemini-3.5-flash-lite |
| Corrida C · v3 | support_simple_zero_shot | gemini → nvidia → openai | 0.1 | gemini/gemini-3.5-flash-lite |
| Corrida D · v4 | support_simple_few_shots | gemini → nvidia → openai | 0.1 | gemini/gemini-3.5-flash-lite |

N/D significa que el dato no se registró. Los parámetros históricos no se reconstruyen leyendo el YAML actual.

## 2. Score por categoría (exact match)

Se compara la categoría obtenida con la esperada. Los errores y rechazos cuentan como casos no acertados.

| Corrida | billing | technical | account | other | Total |
| --- | ---: | ---: | ---: | ---: | ---: |
| Corrida A · v1 | 100% | 90% | 100% | 100% | **97.5%** |
| Corrida B · v2 | 90% | 100% | 100% | 100% | **97.5%** |
| Corrida C · v3 | 100% | 90% | 100% | 90% | **95%** |
| Corrida D · v4 | 100% | 90% | 100% | 100% | **97.5%** |

## 3. Umbral, costo y latencia

| Corrida | Aciertos | Categorías bajo umbral | Tokens support (total) | Costo support USD | USD support por acierto | USD support/mes estimados | Latencia support (s/caso) | Estado |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| Corrida A · v1 | 39/40 | Ninguna | 26324 | 0.01584580 | 0.00040630 | 4.75 | 1.172 | Cumple |
| Corrida B · v2 | 39/40 | Ninguna | 36813 | 0.01910030 | 0.00048975 | 5.73 | 1.757 | Cumple |
| Corrida C · v3 | 38/40 | Ninguna | 15543 | 0.01353330 | 0.00035614 | 4.06 | 1.362 | Cumple |
| Corrida D · v4 | 39/40 | Ninguna | 21647 | 0.01524130 | 0.00039080 | 4.57 | 1.285 | Cumple |

- **Tokens support (total):** suma de entrada, razonamiento/proceso y salida de todas las llamadas de `stage: support` de la corrida, incluidos reintentos y casos fallidos. Se usa el total informado por el proveedor; si faltan contadores se muestra N/D.
- **Razonamiento:** en Gemini se suma `thoughts_token_count` a los tokens de salida. En el formato de OpenAI los tokens de razonamiento ya forman parte de `completion_tokens`; no se vuelven a sumar al total.
- **Costo support:** suma del costo de cada llamada de soporte, calculado con sus tokens y tarifas registradas. Entrada sin caché × tarifa de entrada + entrada en caché × tarifa de caché + salida (incluye razonamiento) × tarifa de salida. Las tarifas dependen del proveedor/modelo.
- **Costo por acierto:** costo de soporte de todos los casos / aciertos. Los costos de moderación se conservan en los registros y no se incluyen en esta tabla.
- **Costo mensual:** costo medio de soporte por caso × volumen mensual supuesto. Es una proyección con las tarifas registradas, no una factura.
- **Latencia:** suma de las llamadas de `stage: support` por caso y luego promedio. Excluye moderación, arranque de Python y esperas entre llamadas; incluye intentos adicionales de soporte.

## 4. Trazabilidad y calidad de datos

- Corrida A · v1: temperature 0.2, top_p 0.85, max_output_tokens 400.
- Corrida B · v2: temperature 0.2, top_p 0.85, max_output_tokens 400.
- Corrida C · v3: temperature 0.1, top_p 0.9, max_output_tokens 300.
- Corrida D · v4: temperature 0.1, top_p 0.9, max_output_tokens 300.

| Corrida | run_id | Inicio (ISO 8601) | Errores/rechazos | Categorías equivocadas | Casos sin métricas | Costo support USD |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| Corrida A · v1 | 64aaf133-2b51-4983-b341-ae85b463140c | 2026-12-06T19:42:23.351090+00:00 | 0 | 1 | 0 | 0.01584580 |
| Corrida B · v2 | 8d91725d-f332-4f91-93f8-a1c397456acd | 2026-12-06T19:45:58.361063+00:00 | 1 | 0 | 0 | 0.01910030 |
| Corrida C · v3 | b3778ae4-0d48-4b13-b6a7-7d0fb8738a6e | 2026-12-06T19:49:52.941315+00:00 | 0 | 2 | 0 | 0.01353330 |
| Corrida D · v4 | f29c2940-9bcd-473c-b39d-ab202a8413ff | 2026-12-06T19:53:28.653228+00:00 | 0 | 1 | 0 | 0.01524130 |

## 5. Rúbrica de evaluación del proyecto

La corrección contempla seis categorías. En cada una corresponde asignar un nivel: **Excelente / Satisfactorio / Insuficiente**. Las categorías de esta rúbrica son aspectos del proyecto; billing, technical, account y other son categorías de tickets.

La consigna no especifica ponderaciones, puntos por nivel ni una fórmula para calcular la nota a partir de las evals. Los niveles y el puntaje final quedan pendientes de corrección; las evidencias siguientes orientan esa revisión.

| Categoría de la rúbrica | Evidencia y revisión requerida | Nivel (completar) |
| --- | --- | --- |
| Funcionalidad y contrato JSON | src/main.py, src/schemas.py y src/llm/: revisar al menos dos proveedores configurables, contrato, reintentos y casos borde. La sección 4 registra errores y rechazos. | Pendiente |
| Suite de evals y dataset | evals/dataset.jsonl, evals/runner.py y secciones 1–3: revisar al menos 30 casos etiquetados, cobertura, automatización y claridad del informe. | Pendiente |
| Context engineering y prompting | prompts/*.yaml, prompts/CHANGELOG.md y secciones 1–3: comparar versiones y completar la decisión final con evidencia de las corridas. | Pendiente |
| Seguridad y guardrails | src/guardrails/ y prompts de moderación: revisar entrada, salida y mitigación de injection/jailbreak. Si se aborda el bonus, aportar los 10 casos adversariales y su efecto medido. | Pendiente |
| Observabilidad y métricas | data/metrics.jsonl, historial unificado y secciones 3 y 4: revisar tokens, latencia y costo por request, trazabilidad y datos faltantes. | Pendiente |
| Repositorio, README y extra credits | README.md, .env.example, requirements.txt y código: revisar instalación, documentación, modularidad y evidencia del extra credit elegido. | Pendiente |

**Puntaje final de la rúbrica (completar por la corrección):** ___ / 100.

| Puntaje final | Resultado según la consigna |
| --- | --- |
| Menor que 70/100 | No alcanza el mínimo de aprobación |
| Desde 70/100 y menor que 81/100 | Aprueba |
| De 81/100 a 100/100 | Supera lo esperado |

Los estados Cumple/No cumple y las marcas de la sección 2 se refieren exclusivamente a los umbrales técnicos de clasificación. La nota de la rúbrica requiere además evaluar los restantes aspectos del proyecto.

## Conclusión

- Cumplen umbrales y tienen la corrida completa: Corrida A · v1, Corrida B · v2, Corrida C · v3, Corrida D · v4.
- Mejor score observado: **Corrida A · v1, Corrida B · v2, Corrida D · v4** con **97.5%**.
- Menor costo por acierto entre las corridas que cumplen: **Corrida C · v3**, **USD 0.00035614**.
- Pasar de Corrida C · v3 a Corrida D · v4 cambia el costo mensual estimado en **+USD 0.51** y el score en **+2.50 puntos porcentuales**, para 12,000 consultas/mes.

**Decisión (completar a mano):** qué versión queda vigente y por qué, citando score, categorías bajo umbral, costo por acierto y latencia de support.
