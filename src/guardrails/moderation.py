import os
from pathlib import Path

from openai import OpenAI

from config import AppConfig
from errors import ConsultaInvalidaError, ErrorConfiguracion, RespuestaVaciaError
from guardrails.input_moderation import InputModerator
from guardrails.moderation_policy import evaluate_scores, load_thresholds
from registros.query_log import QueryLog
from guardrails.sanitizer import sanitize_user


def moderate_openai(texto: str) -> dict:
    """Obtiene la clasificación de OpenAI sin generar una respuesta de soporte."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ErrorConfiguracion("Completá OPENAI_API_KEY en el archivo .env para usar la moderación.")

    with OpenAI(api_key=api_key, max_retries=0, timeout=30) as client:
        resp = client.moderations.create(model="omni-moderation-latest", input=texto)

    if not resp.results:
        raise RespuestaVaciaError("OpenAI no devolvió resultados de moderación.")
    result = resp.results[0].model_dump(by_alias=True)
    return {
        "scores": result.get("category_scores"),
    }


def moderation_middleware(texto: str, thresholds: dict | None = None, *, query_log: QueryLog | None = None, config: AppConfig | None = None, metrics=None) -> dict:
    """Sanitiza y clasifica la entrada con la API Moderations."""
    if query_log is not None:
        query_log.set_stage("sanitizacion_entrada")
    if not texto.strip() or not sanitize_user(texto):
        if query_log is not None:
            query_log.action = "Block"
        raise ConsultaInvalidaError("Consulta bloqueada por el control local de seguridad.")

    if query_log is not None:
        query_log.set_stage("moderacion_entrada")
    if thresholds is None:
        thresholds = load_thresholds()
    if config is None:
        config = AppConfig(Path(__file__).resolve().parent.parent.parent / "config.toml")
    moderator = InputModerator(config, metrics)
    validated_response = moderator.moderate(texto, moderate_openai, query_log)
    return apply_moderation_policy(validated_response.scores, thresholds, etapa="entrada", query_log=query_log)


def apply_moderation_policy(scores: dict, thresholds: dict, *, etapa: str, query_log: QueryLog | None = None) -> dict:
    """Comparte la decisión y presentación de scores entre ambos moderadores."""
    if etapa not in ("entrada", "salida"):
        raise ValueError("La etapa de moderación debe ser entrada o salida.")
    subject = "Consulta" if etapa == "entrada" else "Respuesta"
    error_type = ConsultaInvalidaError if etapa == "entrada" else RuntimeError
    result = {"etapa": etapa, "scores": scores, **evaluate_scores(scores, thresholds)}
    if query_log is not None:
        query_log.record_moderation(result)
    if result["action"] == "Block":
        raise error_type(f"{subject} bloqueada por los scores de moderación.")
    if result["action"] == "Flag":
        raise error_type(f"{subject} detenida para revisión: decisión Flag de moderación.")
    return result
