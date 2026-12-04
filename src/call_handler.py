from time import sleep

from google.genai.errors import APIError as GeminiAPIError
from openai import APIError, APIStatusError, APITimeoutError
from pydantic import ValidationError

from errors import (
    ErrorAplicacion, ConsultaInvalidaError, ContratoInvalidoError,
    CredencialesInvalidasError, PermisoDenegadoError, LimiteSolicitudesError,
    ErrorConfiguracion, ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
)
from retry import is_transient_error, jitter, TIMEOUT_ERRORS, TRANSPORT_ERRORS


class CallHandler:
    """Reintenta una llamada cuando tiene sentido y traduce sus errores."""

    def __init__(self, config):
        self.config = config

    def llamar(self, request):
        for intento in range(1, self.config.max_intentos + 1):
            try:
                return request()
            except Exception as error:
                typed_error = self.traducir_error(error)
                if typed_error is None:
                    raise
                reintentar = is_transient_error(error) or isinstance(error, (
                    ValidationError, LimiteSolicitudesError,
                    ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
                ))
                # Esperar no recupera una cuota agotada ni un límite de facturación.
                if isinstance(error, APIStatusError) and error.code in ("insufficient_quota", "billing_hard_limit_reached"):
                    reintentar = False
                if not reintentar or intento == self.config.max_intentos:
                    if typed_error is error:
                        raise
                    raise typed_error from error
                sleep(jitter(
                    intento, self.config.retry_base_seconds,
                    self.config.retry_max_seconds, error=error,
                ))

    def traducir_error(self, error):
        """Conserva el tipo del problema sin publicar mensajes privados del SDK."""
        if isinstance(error, ErrorAplicacion):
            return error
        if isinstance(error, ValidationError):
            return ContratoInvalidoError("El moderador no cumple el contrato de scores.")
        if isinstance(error, (APITimeoutError, TimeoutError) + TIMEOUT_ERRORS):
            return TiempoEsperaAgotadoError("Se agotó el tiempo de espera del proveedor.")

        status = None
        if isinstance(error, APIStatusError):
            status = error.status_code
        elif isinstance(error, GeminiAPIError):
            status = error.code
        if status == 401:
            return CredencialesInvalidasError("El proveedor rechazó las credenciales configuradas.")
        if status == 403:
            return PermisoDenegadoError("Las credenciales no permiten usar el modelo solicitado.")
        if status == 429:
            return LimiteSolicitudesError("Se alcanzó un límite de uso del proveedor.")
        if status in (408, 504):
            return TiempoEsperaAgotadoError("Se agotó el tiempo de espera del proveedor.")
        if status in (400, 422):
            return ConsultaInvalidaError("El proveedor rechazó la solicitud de moderación.")
        if status == 404:
            return ErrorConfiguracion("El modelo o endpoint configurado no fue encontrado.")
        if isinstance(error, (APIError, GeminiAPIError, ConnectionError) + TRANSPORT_ERRORS):
            return ProveedorNoDisponibleError("No se pudo acceder al servicio del proveedor.")
        if isinstance(error, ValueError):
            return ErrorConfiguracion("No se pudo configurar el proveedor de moderación.")
        return None
