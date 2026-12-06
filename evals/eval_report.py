"""Presenta la evaluación y la comparación de corridas en Markdown."""

from collections import Counter
from html import escape
from pathlib import Path


def numero(value, decimals=3):
    return "N/D" if value is None else f"{value:.{decimals}f}"


def porcentaje(value):
    return "N/D" if value is None else f"{value * 100:.2f}".rstrip("0").rstrip(".") + "%"


def celda(value):
    text = "N/D" if value is None else str(value)
    return escape(text, quote=False).replace("|", "\\|").replace("\r", " ").replace("\n", "; ")


def tabla(headers, rows, numeric=()):
    lines = ["| " + " | ".join(celda(value) for value in headers) + " |",
             "| " + " | ".join("---:" if i in numeric else "---" for i in range(len(headers))) + " |"]
    lines.extend("| " + " | ".join(celda(value) for value in row) + " |" for row in rows)
    return "\n".join(lines)


def etiqueta_corrida(index: int) -> str:
    letters = ""
    number = index + 1
    while number:
        number, remainder = divmod(number - 1, 26)
        letters = chr(65 + remainder) + letters
    return f"Corrida {letters}"


def filas_comparacion(reports: list[dict]) -> list[tuple]:
    categories = dict.fromkeys(category for report in reports for category in report["by_category"])
    return [(category, [report["by_category"].get(category) for report in reports])
            for category in categories] + [("Total", [report["overall"] for report in reports])]


def ruta_relativa(value):
    if not value:
        return "no registrada"
    path = Path(value)
    try:
        return path.resolve().relative_to(Path(__file__).resolve().parents[1]).as_posix()
    except ValueError:
        return path.as_posix()


def modelos_stage(report, stage):
    return sorted({f"{call['provider']}/{call['model']}"
                   for metric in report["raw_metrics"] for call in metric["calls"] if call["stage"] == stage})


def render_informe(reports: list[dict], source: Path | None = None, monthly_queries: int = 12000,
                   current_dataset_hash: str | None = None) -> str:
    entries = []
    datasets = {}
    for index, report in enumerate(reports):
        summary = report["summary"]
        version = (summary.get("prompt") or {}).get("version", "sin versión")
        label = f"{etiqueta_corrida(index)} · {version}"
        entry = (label, report)
        entries.append(entry)
        fingerprint = (summary.get("dataset") or {}).get("sha256")
        # Sin huella no se puede asegurar que dos corridas midan el mismo dataset.
        key = fingerprint or f"sin-huella-{index}"
        datasets.setdefault(key, []).append(entry)

    lines = ["# Reporte de evaluación · Triage Nubbix", "", "## 1. Qué se evaluó", "",
             f"- Fuente: `{celda(ruta_relativa(source))}`."]
    for group in datasets.values():
        representative = group[0][1]
        cases = representative["cases"]
        dataset = representative["summary"].get("dataset") or {}
        counts = Counter(case["categoria_esperada"] for case in cases)
        difficult = sum(case.get("dificultad") in ("ambiguo", "dificil") for case in cases)
        balance = ", ".join(f"{name}: {count}" for name, count in counts.items())
        lines.append(f"- Dataset: `{celda(ruta_relativa(dataset.get('file')))}` · {len(cases)} casos medidos · "
                     f"{difficult} ambiguos o difíciles · {balance}.")
        lines.append(f"  - SHA-256: `{celda(dataset.get('sha256') or 'no registrado')}`.")
    acceptance = reports[0]["acceptance"]
    lines.extend([
        f"- Umbrales técnicos de clasificación: **{porcentaje(acceptance['global_threshold'])} global** y "
        f"**{porcentaje(acceptance['category_threshold'])} en cada categoría**.",
        f"- Escenario de escala: **{monthly_queries:,} consultas/mes**. El valor predeterminado es "
        "400 tickets/día × 30 días, suponiendo que todos pasan por el flujo.",
    ])
    if len(datasets) > 1:
        lines.extend(["", "> Las corridas pertenecen a datasets diferentes o sin huella. "
                      "Los scores se agrupan por dataset para compararlos."])
    if current_dataset_hash and any(
        report["summary"].get("dataset", {}).get("sha256") != current_dataset_hash for report in reports
    ):
        lines.extend(["", "> Hay corridas cuyo dataset difiere de `evals/dataset.jsonl` actual. "
                      "Sus cifras describen las consultas guardadas, anteriores o distintas a la revisión actual."])

    config_rows = []
    for label, report in entries:
        summary = report["summary"]
        order = " → ".join(item["provider"] for item in summary.get("model_order") or []) or "No registrado"
        parameters = summary.get("generation_parameters") or {}
        config_rows.append([label, (summary.get("prompt") or {}).get("name"), order,
                            parameters.get("temperature"), ", ".join(modelos_stage(report, "support")) or "Sin llamadas"])
    lines.extend(["", tabla(["Corrida", "Prompt", "Orden de proveedores", "Temperature", "Support observado"],
                             config_rows, numeric=(3,)), "",
                  "N/D significa que el dato no se registró. Los parámetros históricos no se reconstruyen leyendo el YAML actual.",
                  "", "## 2. Score por categoría (exact match)", "",
                  "Se compara la categoría obtenida con la esperada. Los errores y rechazos cuentan como casos no acertados.", ""])
    for fingerprint, group in datasets.items():
        if len(datasets) > 1:
            lines.extend([f"### Dataset `{celda(fingerprint[:12])}`", ""])
        categories = list(group[0][1]["by_category"])
        rows = []
        for label, report in group:
            scores = []
            for category in categories:
                result = report["by_category"][category]
                scores.append(porcentaje(result["accuracy"]) + (" ⚠" if not result["passed"] else ""))
            total = porcentaje(report["summary"]["accuracy"])
            if not report["acceptance"]["global_passed"]:
                total += " ⚠"
            rows.append([label, *scores, f"**{total}**"])
        lines.extend([tabla(["Corrida", *categories, "Total"], rows, numeric=range(1, len(categories) + 2)), ""])

    lines.extend(["## 3. Umbral, costo y latencia", ""])
    operational_rows = []
    for label, report in entries:
        summary = report["summary"]
        below = [f"{name} ({porcentaje(result['accuracy'])})" for name, result in report["by_category"].items()
                 if not result["passed"]]
        support = report["metrics"]
        tokens = support["total_tokens"] if support["usage_complete"] else None
        monthly_cost = summary["mean_cost_usd"] * monthly_queries if summary["mean_cost_usd"] is not None else None
        state = "Incompleta" if summary.get("completed") is False else "Cumple" if summary["passed"] else "No cumple"
        operational_rows.append([
            label, f"{summary['correct']}/{summary['cases']}", ", ".join(below) or "Ninguna",
            numero(tokens, 0), numero(summary["cost_usd"], 8),
            numero(summary["cost_per_correct_usd"], 8), numero(monthly_cost, 2),
            numero(summary["latency_s"]["mean"]), state,
        ])
    lines.extend([tabla(["Corrida", "Aciertos", "Categorías bajo umbral", "Tokens support (total)",
                         "Costo support USD", "USD support por acierto", "USD support/mes estimados",
                         "Latencia support (s/caso)", "Estado"],
                        operational_rows, numeric=(1, 3, 4, 5, 6, 7)), "",
                  "- **Tokens support (total):** suma de entrada, razonamiento/proceso y salida de todas las llamadas "
                  "de `stage: support` de la corrida, incluidos reintentos y casos fallidos. "
                  "Se usa el total informado por el proveedor; si faltan contadores se muestra N/D.",
                  "- **Razonamiento:** en Gemini se suma `thoughts_token_count` a los tokens de salida. "
                  "En el formato de OpenAI los tokens de razonamiento ya forman parte de `completion_tokens`; "
                  "no se vuelven a sumar al total.",
                  "- **Costo support:** suma del costo de cada llamada de soporte, calculado con sus tokens y tarifas registradas. "
                  "Entrada sin caché × tarifa de entrada + entrada en caché × tarifa de caché + "
                  "salida (incluye razonamiento) × tarifa de salida. Las tarifas dependen del proveedor/modelo.",
                  "- **Costo por acierto:** costo de soporte de todos los casos / aciertos. "
                  "Los costos de moderación se conservan en los registros y no se incluyen en esta tabla.",
                  "- **Costo mensual:** costo medio de soporte por caso × volumen mensual supuesto. "
                  "Es una proyección con las tarifas registradas, no una factura.",
                  "- **Latencia:** suma de las llamadas de `stage: support` por caso y luego promedio. "
                  "Excluye moderación, arranque de Python y esperas entre llamadas; incluye intentos adicionales de soporte.",
                  "", "## 4. Trazabilidad y calidad de datos", ""])
    trace_rows = []
    for label, report in entries:
        summary = report["summary"]
        parameters = summary.get("generation_parameters") or {}
        trace_rows.append([label, summary.get("run_id"), summary.get("started_at"), summary["errors"],
                           summary["misclassifications"], summary["missing_metrics_count"],
                           numero(summary["cost_usd"], 8)])
        below_tokens = not summary["usage_complete"]
        if summary["unknown_cost_count"]:
            lines.append(f"- {label}: costo de soporte incompleto en {summary['unknown_cost_count']} casos. "
                         f"Subtotal conocido: USD {numero(summary['known_cost_usd'], 8)}; total y costo por acierto: N/D.")
        if below_tokens:
            lines.append(f"- {label}: el consumo de tokens de soporte es parcial; faltan contadores informados por la API.")
        if summary.get("generation_parameters"):
            lines.append(f"- {label}: temperature {celda(parameters.get('temperature'))}, "
                         f"top_p {celda(parameters.get('top_p'))}, "
                         f"max_output_tokens {celda(parameters.get('max_output_tokens'))}.")
    lines.extend(["", tabla(["Corrida", "run_id", "Inicio (ISO 8601)", "Errores/rechazos", "Categorías equivocadas",
                             "Casos sin métricas", "Costo support USD"], trace_rows, numeric=(3, 4, 5, 6)),
                  ""])
    return "\n".join(lines)
