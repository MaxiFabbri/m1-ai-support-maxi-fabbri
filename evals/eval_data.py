"""Formato del historial y cálculos de métricas para evaluaciones, sin APIs."""

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean, median


DEFAULT_STORE = Path(__file__).resolve().parents[1] / "evals" / "results" / "all_results.jsonl"
RUN_FIELDS = ("run_id", "run_name", "prompt", "generation_parameters", "model_order", "dataset", "started_at", "finished_at",
              "timeout_s", "executed_cases", "errors", "completed")


def metadatos_compactos(metadata: dict) -> dict:
    # Conserva únicamente la identidad y las opciones de ejecución de la corrida.
    return {key: metadata[key] for key in RUN_FIELDS if key in metadata}


def encontrar_metrica(result: dict, metrics: list[dict]) -> dict:
    """Encuentra la métrica recién registrada por request_id o intervalo del caso."""
    if result.get("request_id"):
        matches = [metric for metric in metrics if metric.get("request_id") == result["request_id"]]
    else:
        start = datetime.fromisoformat(result["fecha"])
        end = start + timedelta(seconds=result["latency_s"])
        matches = [metric for metric in metrics
                   if start <= datetime.fromisoformat(metric["timestamp"]) <= end]
    if len(matches) != 1 or not isinstance(matches[0].get("request_id"), str):
        raise ValueError(f"{result['id']}: se esperaba una métrica única; se encontraron {len(matches)}.")
    return matches[0]


def unificar_caso(result: dict, metadata: dict, metric: dict | None) -> dict:
    metadata = metadatos_compactos(metadata)
    return {
        **result,
        "run_id": metadata["run_id"],
        "run": {key: value for key, value in metadata.items() if key != "run_id"},
        "request_id": metric["request_id"] if metric is not None else result.get("request_id"),
        "metrics": metric,
    }


TOKEN_FIELDS = ("prompt_tokens", "completion_tokens", "total_tokens")


def validar_metrica(record: dict) -> None:
    if not isinstance(record, dict) or not isinstance(record.get("calls"), list):
        raise ValueError("se esperaba una consulta con una lista calls")
    for item in [record, *record["calls"]]:
        if not isinstance(item, dict) or not isinstance(item.get("status"), str):
            raise ValueError("falta un status válido")
        for field in ("latency_s", "cost_usd", *TOKEN_FIELDS):
            value = item.get(field)
            if value is not None and (
                type(value) not in (int, float) or not math.isfinite(value) or value < 0
            ):
                raise ValueError(f"{field} debe ser un número no negativo o null")
        if item is not record and any(
            not isinstance(item.get(field), str) for field in ("stage", "provider", "model")
        ):
            raise ValueError("falta la etapa, el proveedor o el modelo de una llamada")


def metrica_ausente(result: dict) -> dict:
    return {"request_id": result.get("request_id"), "timestamp": result["fecha"],
            "status": "missing", "calls": [], "usage_complete": False,
            **{field: None for field in ("latency_s", "cost_usd", *TOKEN_FIELDS)}}


def resumir(items: list[dict]) -> dict:
    """Agrega valores disponibles, conservando la diferencia entre cero y null."""
    latencies = sorted(item["latency_s"] for item in items if item.get("latency_s") is not None)
    costs = [item["cost_usd"] for item in items if item.get("cost_usd") is not None]
    # Una consulta puede tener costo total desconocido y llamadas con costo conocido.
    partial_costs = [call["cost_usd"] for item in items if item.get("cost_usd") is None
                     for call in item.get("calls", []) if call.get("cost_usd") is not None]
    known_cost = round(sum(costs) + sum(partial_costs), 12)
    unknown_costs = len(items) - len(costs)
    tokens = {}
    for field in TOKEN_FIELDS:
        values = [item[field] for item in items if item.get(field) is not None]
        tokens[field] = sum(values) if values or not items else None
    return {
        "count": len(items),
        "statuses": dict(Counter(item["status"] for item in items)),
        "latency_s": {
            "measured_count": len(latencies),
            "total": round(sum(latencies), 6),
            "mean": round(mean(latencies), 6) if latencies else None,
            "median": round(median(latencies), 6) if latencies else None,
            # Percentil por rango más cercano; funciona también con una sola consulta.
            "p95": latencies[math.ceil(0.95 * len(latencies)) - 1] if latencies else None,
            "min": latencies[0] if latencies else None,
            "max": latencies[-1] if latencies else None,
        },
        **tokens,
        "usage_complete": all(item.get("usage_complete", True)
                              and all(item.get(field) is not None for field in TOKEN_FIELDS)
                              for item in items),
        "known_cost_usd": known_cost,
        "cost_usd": None if unknown_costs else known_cost,
        "unknown_cost_count": unknown_costs,
        "mean_cost_usd": round(known_cost / len(items), 12) if items and not unknown_costs else None,
    }


def generar_resumen(records: list[dict]) -> dict:
    """Separa las consultas de sus llamadas para no duplicar tokens ni costos."""
    stages = defaultdict(list)
    models = defaultdict(list)
    for record in records:
        for call in record["calls"]:
            stages[call["stage"]].append(call)
            models[(call["provider"], call["model"])].append(call)
    return {
        "queries": resumir(records),
        "by_stage": {stage: resumir(calls) for stage, calls in sorted(stages.items())},
        "by_model": [{"provider": provider, "model": model, **resumir(calls)}
                     for (provider, model), calls in sorted(models.items())],
    }
