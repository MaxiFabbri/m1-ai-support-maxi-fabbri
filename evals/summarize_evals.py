"""Genera un único informe de calidad, costos y latencia por corrida, sin usar APIs."""

import argparse
import json
import math
from hashlib import sha256
from datetime import datetime
from pathlib import Path

from eval_data import (
    DEFAULT_STORE, metadatos_compactos, generar_resumen,
    metrica_ausente, resumir, validar_metrica,
)
from eval_report import etiqueta_corrida, filas_comparacion, render_informe


CATEGORIES = ("billing", "technical", "account", "other")


def cargar_resultados(path: Path, run_id: str | None = None) -> list[dict]:
    records = []
    ids = set()
    with path.open(encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                if not isinstance(record, dict) or not isinstance(record.get("id"), str):
                    raise ValueError("falta el ID del caso")
                key = (record.get("run_id"), record["id"])
                if (
                    not isinstance(record["run_id"], str) or not record["run_id"].strip()
                ):
                    raise ValueError("run_id inválido")
                if not isinstance(record.get("run"), dict) or "metrics" not in record:
                    raise ValueError("se esperaba un registro unificado con run y metrics")
                if key in ids or record.get("categoria_esperada") not in CATEGORIES:
                    raise ValueError("ID duplicado o categoría esperada inválida")
                if record.get("error") is None and record.get("categoria_obtenida") not in CATEGORIES:
                    raise ValueError("falta la categoría obtenida de una respuesta aprobada")
                start = datetime.fromisoformat(record["fecha"])
                duration = record["latency_s"]
                if start.tzinfo is None or type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0:
                    raise ValueError("fecha sin zona horaria o duración inválida")
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError(f"Resultado inválido en línea {number}: {error}") from error
            ids.add(key)
            records.append(record)
    if run_id is not None:
        records = [record for record in records if record.get("run_id") == run_id]
    if not records:
        raise ValueError("No se encontraron resultados para la selección indicada.")
    return records


def vincular_metricas(results: list[dict]) -> list[dict]:
    """Lee las métricas embebidas de cada caso y verifica su request_id."""
    rows = []
    used_ids = set()
    for result in results:
        metric = result["metrics"] if result["metrics"] is not None else metrica_ausente(result)
        validar_metrica(metric)
        request_id = metric.get("request_id")
        if metric["status"] != "missing":
            if not isinstance(request_id, str) or request_id in used_ids:
                raise ValueError(f"{result['id']}: request_id ausente o duplicado.")
            if result.get("request_id") is not None and result["request_id"] != request_id:
                raise ValueError(f"{result['id']}: la métrica pertenece a otra consulta.")
            used_ids.add(request_id)
        calls = [call for call in metric["calls"] if call["stage"] == "support"]
        support = resumir(calls)
        if any(call.get("latency_s") is None for call in calls):
            raise ValueError(f"{result['id']}: hay llamadas de soporte sin latencia.")
        rows.append({
            "result": result,
            "metric": metric,
            "request_id": request_id,
            "support": {
                "status": metric["status"],
                "latency_s": support["latency_s"]["total"] if metric["status"] != "missing" else None,
                "cost_usd": support["cost_usd"] if metric["status"] != "missing" else None,
                "prompt_tokens": support["prompt_tokens"] if metric["status"] != "missing" else None,
                "completion_tokens": support["completion_tokens"] if metric["status"] != "missing" else None,
                "total_tokens": support["total_tokens"] if metric["status"] != "missing" else None,
                "usage_complete": support["usage_complete"] and metric["status"] != "missing",
                "calls": calls,
            },
        })
    return rows


def resumir_casos(rows: list[dict], threshold: float | None = None) -> dict:
    results = [row["result"] for row in rows]
    valid = [result for result in results if result["error"] is None]
    correct = sum(result["categoria_obtenida"] == result["categoria_esperada"] for result in valid)
    accuracy = correct / len(rows) if rows else None
    support = resumir([row["support"] for row in rows])
    support.pop("statuses")  # Los errores de consulta se informan fuera de las métricas de soporte.
    support["calls_count"] = sum(len(row["support"]["calls"]) for row in rows)
    support["cost_per_correct_usd"] = (
        round(support["cost_usd"] / correct, 12)
        if correct and support["cost_usd"] is not None else None
    )
    full_flow = resumir([row["metric"] for row in rows])
    full_flow["latency_s"] = resumir([
        {"status": "error" if result["error"] else "success", "latency_s": result["latency_s"]}
        for result in results
    ])["latency_s"]
    full_flow["cost_per_correct_usd"] = (
        round(full_flow["cost_usd"] / correct, 12)
        if correct and full_flow["cost_usd"] is not None else None
    )
    return {
        "cases": len(rows), "valid_responses": len(valid), "errors": len(rows) - len(valid),
        "correct": correct, "accuracy": accuracy,
        "accuracy_on_valid_responses": correct / len(valid) if valid else None,
        **({"accuracy_threshold": threshold,
            "passed": accuracy is not None and correct >= threshold * len(rows)}
           if threshold is not None else {}),
        "support": support,
        "full_flow": full_flow,
    }


def generar_resumen_evals(results, global_threshold=0.80, category_threshold=0.85):
    for threshold in (global_threshold, category_threshold):
        if type(threshold) not in (int, float) or not 0 <= threshold <= 1:
            raise ValueError("Los umbrales deben estar entre 0 y 1.")
    if len({result.get("run_id") for result in results}) > 1:
        raise ValueError("El resumen individual debe contener una sola corrida.")
    rows = vincular_metricas(results)
    overall = resumir_casos(rows, global_threshold)
    categories = {category: resumir_casos(
        [row for row in rows if row["result"]["categoria_esperada"] == category], category_threshold,
    ) for category in CATEGORIES}
    run_metrics = [row["metric"] for row in rows if row["metric"]["status"] != "missing"]
    report = {
        "acceptance": {
            "global_threshold": global_threshold, "category_threshold": category_threshold,
            "global_passed": overall["passed"],
            "categories_passed": all(group["passed"] for group in categories.values()),
            "passed": overall["passed"] and all(group["passed"] for group in categories.values()),
        },
        "overall": overall, "by_category": categories,
        "by_difficulty": {
            difficulty: resumir_casos([row for row in rows
                                      if row["result"].get("dificultad", "sin_especificar") == difficulty])
            for difficulty in sorted({row["result"].get("dificultad", "sin_especificar") for row in rows})
        },
        "metrics_scope": "support",
        "metrics_records": len(run_metrics),
        "missing_metrics": [{"id": row["result"]["id"], "error": row["result"].get("metrics_error")}
                            for row in rows if row["metric"]["status"] == "missing"],
        "metrics": overall["support"],
        "cases": results,
        "raw_metrics": run_metrics,
        "full_flow_metrics": generar_resumen([row["metric"] for row in rows]),
        "case_metrics": [{"id": row["result"]["id"], "request_id": row["request_id"],
                          "support_latency_s": row["support"]["latency_s"],
                          "support_cost_usd": row["support"]["cost_usd"]} for row in rows],
        "errors": [{"id": result["id"], "category": result["categoria_esperada"],
                    "error": result["error"]} for result in results if result["error"] is not None],
        "misclassifications": [{"id": result["id"], "expected": result["categoria_esperada"],
                                "obtained": result["categoria_obtenida"]} for result in results
                               if result["error"] is None and result["categoria_esperada"] != result["categoria_obtenida"]],
    }
    if results and "run" in results[0]:
        metadata = results[0]["run"]
        if not isinstance(metadata, dict) or any(result.get("run") != metadata for result in results):
            raise ValueError("Los metadatos de la corrida deben ser consistentes en todos sus casos.")
        metadata = metadatos_compactos({**metadata, "run_id": results[0]["run_id"]})
        metadata.update(executed_cases=len(results), errors=overall["errors"],
                        completed=len(results) == metadata.get("dataset", {}).get("cases"))
        report["metadata"] = metadata
    report["summary"] = resumen_corrida(report)
    return report


def resumen_corrida(report: dict) -> dict:
    """Reúne la identidad de la corrida y los indicadores de calidad y operación."""
    metadata = report.get("metadata", {})
    overall = report["overall"]
    support = overall["support"]
    cost = support["cost_usd"]
    correct = overall["correct"]
    latency = support["latency_s"]
    return {
        **metadata,
        "cases": overall["cases"], "correct": correct, "accuracy": overall["accuracy"],
        "errors": overall["errors"], "misclassifications": len(report["misclassifications"]),
        "cost_usd": cost, "known_cost_usd": support["known_cost_usd"],
        "cost_per_correct_usd": round(cost / correct, 12) if correct and cost is not None else None,
        "mean_cost_usd": support["mean_cost_usd"], "unknown_cost_count": support["unknown_cost_count"],
        "latency_s": latency, "total_tokens": support["total_tokens"], "usage_complete": support["usage_complete"],
        "metrics_records": report["metrics_records"], "missing_metrics_count": len(report["missing_metrics"]),
        "calls_count": support["calls_count"],
        "passed": report["acceptance"]["passed"],
        "cost_scope": "support", "latency_scope": "support_per_case",
    }


def mostrar_comparacion(reports):
    def number(value, decimals=6):
        return "N/D" if value is None else f"{value:.{decimals}f}"

    headers = [etiqueta_corrida(i) for i in range(len(reports))]
    for label, report in zip(headers, reports):
        metadata = report["summary"]
        prompt = metadata.get("prompt") or {}
        order = " -> ".join(item["provider"] for item in metadata.get("model_order") or [])
        print(f"{label}: {prompt.get('name', 'Sin registrar')} / {prompt.get('version', 'N/D')}")
        print(f"  Orden: {order or 'Sin registrar'} | ID: {metadata.get('run_id', 'Sin registrar')}")
    width = 24
    print("\n" + "Categoría / indicador".ljust(28) + "".join(label.rjust(width) for label in headers))
    for category, groups in filas_comparacion(reports):
        print(category)
        values = []
        for group in groups:
            if group is None:
                values.append(("Sin casos", "N/D", "N/D", "N/D", "N/D"))
                continue
            accuracy = group["accuracy"]
            values.append((f"{group['correct']}/{group['cases']}",
                           "N/D" if accuracy is None else f"{accuracy:.2%}",
                           number(group["support"]["cost_per_correct_usd"], 8),
                           number(group["support"]["total_tokens"], 0) if group["support"]["usage_complete"] else "N/D",
                           number(group["support"]["latency_s"]["mean"], 3)))
        for index, label in enumerate(("Aciertos", "% aciertos", "USD/acierto support",
                                       "Tokens support (total)", "Latencia support (s)")):
            print(f"  {label}".ljust(28) + "".join(value[index].rjust(width) for value in values))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", default=DEFAULT_STORE, type=Path, help="Historial unificado JSONL.")
    parser.add_argument("--run-id", help="Resumir solo esta corrida; por defecto resume todas por separado.")
    parser.add_argument("--list-runs", action="store_true", help="Mostrar las corridas disponibles sin guardar un resumen.")
    parser.add_argument("--output", type=Path, help="Informe Markdown .md (por defecto) o exportación .json.")
    parser.add_argument("--monthly-queries", type=int, default=12000,
                        help="Consultas mensuales supuestas para proyectar costo (12000: 400/día por 30 días).")
    parser.add_argument("--global-threshold", type=float, default=0.80)
    parser.add_argument("--category-threshold", type=float, default=0.85)
    args = parser.parse_args(argv)
    if args.monthly_queries < 0:
        parser.error("--monthly-queries debe ser un entero no negativo.")
    output_path = args.output or args.results.with_name(args.results.stem + "_report.md")
    if output_path.suffix.lower() not in (".md", ".json"):
        parser.error("--output debe tener extensión .md o .json.")
    if output_path.resolve() == args.results.resolve():
        parser.error("El informe no puede sobrescribir el historial original.")
    try:
        results = cargar_resultados(args.results, args.run_id)
        groups = {}
        for result in results:
            groups.setdefault(result["run_id"], []).append(result)
        if args.list_runs:
            for run_id, cases in groups.items():
                metadata = cases[0].get("run", {})
                prompt = metadata.get("prompt") or {}
                print(f"{run_id} | {metadata.get('run_name', '')} | "
                      f"{prompt.get('name', '')} {prompt.get('version', '')} | {len(cases)} casos")
            return 0
        reports = {run_id: generar_resumen_evals(cases, args.global_threshold, args.category_threshold)
                   for run_id, cases in groups.items()}
        for item in reports.values():
            summary = item["summary"]
            summary["monthly_queries"] = args.monthly_queries
            summary["projected_monthly_cost_usd"] = (
                round(summary["mean_cost_usd"] * args.monthly_queries, 8)
                if summary["mean_cost_usd"] is not None else None
            )
        report = next(iter(reports.values())) if len(reports) == 1 else {
            "runs_count": len(reports), "runs": reports,
            "acceptance": {"passed": all(item["acceptance"]["passed"] for item in reports.values())},
        }
        report["results_file"] = args.results.as_posix()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        reference_dataset = Path(__file__).resolve().parent / "dataset.jsonl"
        reference_hash = sha256(reference_dataset.read_bytes()).hexdigest() if reference_dataset.exists() else None
        contents = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                    if output_path.suffix.lower() == ".json" else render_informe(
                        list(reports.values()), source=args.results, monthly_queries=args.monthly_queries,
                        current_dataset_hash=reference_hash,
                    ))
        output_path.write_text(contents, encoding="utf-8")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(2, f"No se pudo generar el resumen: {error}\n")
    mostrar_comparacion(list(reports.values()))
    print(f"Informe unificado: {output_path.resolve()}")
    return 0 if report["acceptance"]["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
