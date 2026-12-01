from response_validator import ResponseValidator
from support_response import SupportResponse


class ResponseHandler:
    """Conecta el router de soporte con el validador compartido."""

    def __init__(self, router, max_intentos: int = 3, retry_base_seconds: float = 1, retry_max_seconds: float = 8):
        self.router = router
        self.max_intentos = max_intentos
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds

    def obtener_respuesta_validada(self, messages, parameters) -> SupportResponse:
        validator = ResponseValidator(self.max_intentos, self.retry_base_seconds, self.retry_max_seconds)
        return validator.request_and_validate(
            lambda current_messages: self.router.ask(current_messages, parameters),
            messages,
            SupportResponse,
        )
