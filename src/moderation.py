import json
import os
import sys

from openai import APIError, OpenAI
from pydantic import ValidationError

from errors import ConsultaInvalidaError
from moderation_policy import evaluate_scores, load_thresholds
from moderation_response import ModerationResponse
from response_validator import ResponseValidator
from query_log import QueryLog
from sanitizer import sanitize_user


def moderate_openai(texto: str) -> dict:
    """Obtiene la clasificación de OpenAI sin generar una respuesta de soporte."""
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ValueError("Completá OPENAI_API_KEY en el archivo .env para usar la moderación.")

    try:
        with OpenAI(api_key=api_key, max_retries=0, timeout=30) as client:
            resp = client.moderations.create(model="omni-moderation-latest", input=texto)
    except APIError as error:
        raise RuntimeError("No se pudo completar la moderación de OpenAI. El contenido no se mostrará.") from error

    if not resp.results:
        raise RuntimeError("OpenAI no devolvió resultados de moderación. El flujo se detuvo.")
    result = resp.results[0].model_dump(by_alias=True)
    return {
        "scores": result.get("category_scores"),
    }


def moderation_middleware(texto: str, thresholds: dict | None = None, *, query_log: QueryLog | None = None) -> dict:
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
    raw_response = moderate_openai(texto)
    try:
        validated_response = ResponseValidator.validate(raw_response, ModerationResponse)
    except ValidationError as error:
        raise RuntimeError(
            "La respuesta del moderador de entrada no cumple el contrato de scores. El flujo se detuvo."
        ) from error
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
    # Se imprimen solo los resultados del control, sin repetir el texto recibido.
    # print(json.dumps({"moderation": result}, ensure_ascii=False), file=sys.stderr)
    if result["action"] == "Block":
        raise error_type(f"{subject} bloqueada por los scores de moderación.")
    if result["action"] == "Flag":
        raise error_type(f"{subject} detenida para revisión: decisión Flag de moderación.")
    return result
