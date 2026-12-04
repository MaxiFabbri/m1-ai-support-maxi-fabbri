from llm.call_handler import CallHandler
from errors import (
    ContratoInvalidoError, RespuestaVaciaError, SolicitudFallidaError,
    CredencialesInvalidasError, PermisoDenegadoError, LimiteSolicitudesError,
    ErrorConfiguracion, ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
)
from llm.response_validator import ResponseValidator
from llm.support_response import SupportResponse


class ResponseHandler:
    """Valida cada respuesta y pasa al siguiente proveedor ante fallos técnicos."""

    def __init__(self, router, max_intentos: int = 3, retry_base_seconds: float = 1, retry_max_seconds: float = 8, query_log=None):
        self.router = router
        self.max_intentos = max_intentos
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        self.query_log = query_log
        self.calls = CallHandler(router.config)

    def obtener_respuesta_validada(self, messages, parameters) -> SupportResponse:
        validator = ResponseValidator(self.max_intentos, self.retry_base_seconds, self.retry_max_seconds)
        for provider in self.router.provider_order:
            self.router.seleccionar_proveedor(provider)
            try:
                response = validator.request_and_validate(
                    lambda current_messages: self.router.ask(current_messages, parameters),
                    messages, SupportResponse, call_handler=self.calls,
                )
            except (
                CredencialesInvalidasError, PermisoDenegadoError,
                LimiteSolicitudesError, ErrorConfiguracion,
                ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
                RespuestaVaciaError, ContratoInvalidoError, SolicitudFallidaError,
            ) as error:
                self.registrar_proveedor(provider, error)
                if provider == self.router.provider_order[-1]:
                    raise
            else:
                self.registrar_proveedor(provider)
                return response

    def registrar_proveedor(self, provider, error=None) -> None:
        if self.query_log is not None:
            model = self.router.adapters[provider].model
            self.query_log.record_support_model(provider, model, error)
