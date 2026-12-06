"""Formato común para guardar un caso, su corrida y sus métricas en una línea."""

from datetime import datetime, timedelta
from pathlib import Path


DEFAULT_STORE = Path(__file__).resolve().parents[1] / "evals" / "results" / "all_results.jsonl"
RUN_FIELDS = ("run_id", "run_name", "prompt", "model_order", "dataset", "started_at", "finished_at",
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
