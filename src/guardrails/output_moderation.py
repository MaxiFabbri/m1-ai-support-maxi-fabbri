import os

from google.genai.errors import APIError as GeminiAPIError
from openai import APIError as OpenAIAPIError

from guardrails.moderation import apply_moderation_policy
from guardrails.output_moderation_response import OutputModerationResponse
from llm.prompt_builder import PromptBuilder
from registros.query_log import QueryLog
from llm.response_validator import ResponseValidator
from llm.router import Router
from guardrails.sanitizer import sanitize_user


class OutputModerator:
    """Evalúa el texto de answer y actions antes de mostrar la respuesta."""

    def __init__(self, config, support_router):
        self.config = config
        self.support_router = support_router
        self.last_usage = None

    def moderate(self, response_text: str, thresholds: dict, *, query_log: QueryLog | None = None) -> dict:
        if query_log is not None:
            query_log.set_stage("sanitizacion_salida")
        if not response_text.strip() or not sanitize_user(response_text):
            if query_log is not None:
                query_log.action = "Block"
            raise RuntimeError("Respuesta bloqueada por el control local de seguridad.")

        if query_log is not None:
            query_log.set_stage("moderacion_salida")
        provider = self.config.output_moderation_provider
        model_id = os.getenv("OUTPUT_MODERATION_MODEL_ID", "").strip()
        if not model_id:
            model_id = os.getenv(f"{provider.upper()}_MODEL_ID", "").strip()
        if not model_id:
            raise ValueError("Completá OUTPUT_MODERATION_MODEL_ID o el MODEL_ID del proveedor evaluador en .env.")
        support_provider = self.support_router.primary
        support_model = self.support_router.adapters[support_provider].model
        if provider == support_provider and model_id == support_model:
            raise ValueError("El evaluador debe usar otro modelo. Cambiá OUTPUT_MODERATION_MODEL_ID o OUTPUT_MODERATION_PROVIDER.")

        builder = PromptBuilder(response_text, self.config.output_moderation_prompt_path)
        judge = Router(self.config, provider, model_id=model_id)
        try:
            validated = ResponseValidator(
                self.config.max_intentos, self.config.retry_base_seconds, self.config.retry_max_seconds,
            ).request_and_validate(
                lambda messages: judge.ask(messages, builder.parameters),
                builder.build_messages(),
                OutputModerationResponse,
            )
        except (OpenAIAPIError, GeminiAPIError) as error:
            raise RuntimeError("No se pudo consultar al evaluador de salida. El contenido no se mostrará.") from error
        self.last_usage = judge.obtener_usage()
        return apply_moderation_policy(validated.scores, thresholds, etapa="salida", query_log=query_log)
