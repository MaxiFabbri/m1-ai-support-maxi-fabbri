import os

from llm.call_handler import CallHandler
from errors import (
    ContratoInvalidoError, RespuestaVaciaError, CredencialesInvalidasError,
    PermisoDenegadoError, LimiteSolicitudesError, ErrorConfiguracion,
    ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
)
from guardrails.moderation_response import ModerationResponse
from llm.prompt_builder import PromptBuilder
from llm.response_validator import ResponseValidator
from llm.router import Router


class InputModerator:
    """Usa la moderación principal y una alternativa ante fallos técnicos."""

    def __init__(self, config):
        self.config = config
        self.calls = CallHandler(config)

    def moderate(self, texto, primary_request, query_log=None):
        try:
            return self.calls.llamar(lambda: ResponseValidator.validate(
                primary_request(texto), ModerationResponse,
            ))
        except (
            CredencialesInvalidasError, PermisoDenegadoError,
            LimiteSolicitudesError, ProveedorNoDisponibleError,
            TiempoEsperaAgotadoError, RespuestaVaciaError,
            ContratoInvalidoError, ErrorConfiguracion,
        ) as error:
            if query_log is not None:
                query_log.record_input_fallback(self.config.input_moderation_provider, error)
            return self.moderar_alternativa(texto)

    def moderar_alternativa(self, texto):
        provider = self.config.input_moderation_provider
        model_id = os.getenv("INPUT_MODERATION_MODEL_ID", "").strip() or None
        builder = PromptBuilder(texto, self.config.input_moderation_prompt_path)
        router = Router(self.config, provider, model_id=model_id)
        return self.calls.llamar(lambda: ResponseValidator.validate(
            router.ask(builder.build_messages(), builder.parameters), ModerationResponse,
        ))
