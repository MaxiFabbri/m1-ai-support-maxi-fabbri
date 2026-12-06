"""Presenta calidad, costo y latencia de todas las corridas en un solo HTML."""

from html import escape


def numero(value, decimals=3):
    return "N/D" if value is None else f"{value:.{decimals}f}"


def porcentaje(value):
    return "N/D" if value is None else f"{value:.2%}"


def tabla(headers, rows):
    head = "".join(f'<th scope="col">{escape(str(cell))}</th>' for cell in headers)
    body = "".join("<tr>" + "".join(f"<td>{escape(str(cell))}</td>" for cell in row) + "</tr>" for row in rows)
    return f'<div class="table-scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def estado(summary):
    if summary.get("completed") is False:
        return "Incompleta"
    return "Cumple" if summary["passed"] else "No cumple"


def render_informe(reports: list[dict]) -> str:
    overview = []
    sections = []
    datasets = {report["summary"].get("dataset", {}).get("sha256") for report in reports}
    comparison_note = ""
    if len(reports) > 1 and (None in datasets or len(datasets) > 1):
        comparison_note = ('<p class="notice">Las corridas tienen datasets diferentes o sin identificación. '
                           'Revisá ese dato antes de comparar sus porcentajes.</p>')
    for report in reports:
        summary = report["summary"]
        prompt = summary.get("prompt") or {}
        title = summary.get("run_name") or summary.get("run_id") or "Corrida"
        prompt_label = f"{prompt.get('name') or 'Sin registrar'} / {prompt.get('version') or 'N/D'}"
        models = summary.get("model_order") or []
        order = " → ".join(item["provider"] for item in models) or "Sin registrar"
        overview.append([
            f"{title}\n{prompt_label}", order, f"{summary['correct']}/{summary['cases']}",
            porcentaje(summary["accuracy"]), summary["errors"], numero(summary["cost_usd"], 8),
            numero(summary["cost_per_correct_usd"], 8), numero(summary["latency_s"]["mean"]),
            numero(summary["latency_s"]["p95"]), estado(summary),
        ])
        configured_models = "\n".join(
            f"{i}. {item['provider']} / {item.get('model') or 'ID no registrado'}"
            for i, item in enumerate(models, 1)
        ) or "Sin registrar"
        dataset = summary.get("dataset") or {}
        metadata = tabla(["Dato de la corrida", "Valor"], [
            ["ID", summary.get("run_id") or "Sin registrar"],
            ["Inicio", summary.get("started_at") or "Sin registrar"],
            ["Prompt y versión", prompt_label], ["Orden de modelos configurado", configured_models],
            ["Casos ejecutados / previstos", f"{summary['cases']} / {dataset.get('cases', 'N/D')}"],
            ["Dataset SHA-256", dataset.get("sha256") or "Sin registrar"],
        ])
        scope_table = tabla([
            "Alcance", "Costo total USD", "USD por acierto", "Latencia media s", "P95 s",
        ], [
            ["Flujo completo", numero(summary["cost_usd"], 8), numero(summary["cost_per_correct_usd"], 8),
             numero(summary["latency_s"]["mean"]), numero(summary["latency_s"]["p95"])],
            ["Solo llamadas de soporte", numero(report["metrics"]["cost_usd"], 8),
             numero(report["metrics"]["cost_per_correct_usd"], 8),
             numero(report["metrics"]["latency_s"]["mean"]), numero(report["metrics"]["latency_s"]["p95"])],
        ])
        operations = tabla(["Indicador", "Valor"], [
            ["Clasificaciones equivocadas", summary["misclassifications"]],
            ["Errores o rechazos", summary["errors"]],
            ["Costo medio por caso USD", numero(summary["mean_cost_usd"], 8)],
            ["Latencia mediana / máxima s",
             f"{numero(summary['latency_s']['median'])} / {numero(summary['latency_s']['max'])}"],
            ["Llamadas a modelos, incluidos reintentos", summary["calls_count"]],
            ["Tokens informados", summary["total_tokens"] if summary["total_tokens"] is not None else "N/D"],
            ["Consumo de tokens completo", "Sí" if summary["usage_complete"] else "No; se muestra el consumo informado"],
            ["Casos sin métricas", summary["missing_metrics_count"]],
            ["Casos con costo desconocido", summary["unknown_cost_count"]],
        ])
        categories = tabla(["Categoría", "Aciertos", "Accuracy", "Errores", "Umbral", "Resultado"], [
            [name, f"{group['correct']}/{group['cases']}", porcentaje(group["accuracy"]), group["errors"],
             porcentaje(group["accuracy_threshold"]), "Cumple" if group["passed"] else "No cumple"]
            for name, group in report["by_category"].items()
        ])
        stages = tabla(["Etapa", "Llamadas", "Costo USD", "Latencia acumulada de llamadas s"], [
            [name, group["count"], numero(group["cost_usd"], 8), numero(group["latency_s"]["total"])]
            for name, group in report["full_flow_metrics"]["by_stage"].items()
        ])
        failures = [
            [case["id"], case["categoria_esperada"], case.get("categoria_obtenida") or "Sin respuesta",
             case.get("error") or "Categoría equivocada"]
            for case in report["cases"]
            if case.get("error") is not None or case.get("categoria_obtenida") != case["categoria_esperada"]
        ]
        failures_html = (f'<details><summary>Casos fallidos ({len(failures)})</summary>'
                         + tabla(["Caso", "Esperada", "Obtenida", "Motivo"], failures) + "</details>"
                         if failures else "<p>Todos los casos fueron clasificados correctamente.</p>")
        notice = ""
        if summary["unknown_cost_count"]:
            notice = (f'<p class="notice">Costo incompleto: {summary["unknown_cost_count"]} casos con costo desconocido. '
                      f'Subtotal conocido: {numero(summary["known_cost_usd"], 8)} USD. '
                      'El costo total y el costo por acierto se muestran como N/D.</p>')
        sections.append(
            f'<section><h2>{escape(title)}</h2>{metadata}{notice}<h3>Calidad y operación</h3>'
            f'{scope_table}{operations}<h3>Aciertos por categoría</h3>{categories}'
            f'<details><summary>Desglose de llamadas por etapa</summary>{stages}</details>{failures_html}</section>'
        )
    comparison = tabla([
        "Corrida / prompt", "Orden de proveedores", "Aciertos", "Accuracy", "Errores",
        "Costo total USD", "USD por acierto", "Latencia media s", "P95 s", "Resultado",
    ], overview)
    return '''<!doctype html>
<html lang="es"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Informe de evaluaciones</title><style>
:root { color-scheme: light; font-family: system-ui, sans-serif; color: #17243b; background: #f3f5f9; }
body { margin: 0; } main { max-width: 1440px; margin: auto; padding: 32px 24px 64px; }
h1 { font-size: 32px; margin-bottom: 8px; } h2 { font-size: 22px; overflow-wrap: anywhere; }
h3 { margin-top: 28px; } p { line-height: 1.6; } .intro { color: #425570; max-width: 1000px; }
section, .overview { background: white; border: 1px solid #dfe5ee; border-radius: 12px; padding: 24px; margin-top: 24px; }
.table-scroll { overflow-x: auto; margin: 16px 0; } table { width: 100%; border-collapse: collapse; font-size: 14px; }
th { background: #eaf0f8; text-align: left; } td, th { padding: 11px 12px; border-bottom: 1px solid #e5eaf1; vertical-align: top; }
td { white-space: pre-line; overflow-wrap: anywhere; } tbody tr:hover { background: #f8faff; }
.notice { border-left: 4px solid #bd7d10; padding: 12px 16px; background: #fff7e7; }
details { margin-top: 20px; } summary { cursor: pointer; font-weight: 600; }
@media print { body { background: white; } main { padding: 0; } section { break-inside: avoid; } }
</style></head><body><main><h1>Informe de evaluaciones</h1>
<p class="intro">Calidad, costo y latencia por corrida. El costo principal incluye todo el flujo: soporte,
moderación y reintentos, también los casos fallidos. USD por acierto = costo total / clasificaciones correctas.
La latencia principal mide el caso completo, incluido el arranque de Python y las esperas.
P95 es el tiempo dentro del cual termina aproximadamente el 95% de los casos.
El detalle de soporte mide solo sus llamadas. N/D indica un dato desconocido o sin aciertos.</p>
''' + f'<div class="overview"><h2>Comparación de corridas ({len(reports)})</h2>{comparison_note}{comparison}</div>' + "".join(sections) + "</main></body></html>\n"
