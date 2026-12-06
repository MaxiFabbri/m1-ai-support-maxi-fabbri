"""Funciones de métricas utilizadas por el informe unificado de evaluaciones."""

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median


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


def cargar_metricas(path: Path, run_id: str | None = None) -> list[dict]:
    """Lee el JSONL y señala la línea inválida sin omitir consultas."""
    records = []
    with path.open(encoding="utf-8") as archivo:
        for numero, linea in enumerate(archivo, 1):
            if not linea.strip():
                continue
            try:
                record = json.loads(linea)
                if not isinstance(record, dict):
                    raise ValueError("se esperaba un objeto JSON")
                if run_id is not None and record.get("run_id") != run_id:
                    continue
                if "metrics" in record:
                    record = record["metrics"] if record["metrics"] is not None else metrica_ausente(record)
                validar_metrica(record)
            except (ValueError, KeyError, TypeError) as error:
                raise ValueError(f"Línea {numero}: {error}") from error
            records.append(record)
    if run_id is not None and not records:
        raise ValueError(f"No se encontraron métricas para la corrida {run_id}.")
    return records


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
