from config import AppConfig
from llm.providers import GeminiProvider, NvidiaProvider, OpenAIProvider


class Router:
    """Selecciona un proveedor y le delega los mensajes ya preparados."""

    def __init__(self, config: AppConfig, provider=None, *, model_id: str | None = None):
        self.config = config
        self.adapters = self._crear_adaptadores()
        self.provider_order = config.model_order.ordered(provider)
        self.primary = self.provider_order[0]
        self._validar_proveedor()
        if model_id is not None:
            self.adapters[self.primary].model_override = model_id

    def _crear_adaptadores(self) -> dict:
        return {
            "gemini": GeminiProvider(),
            "openai": OpenAIProvider(),
            "nvidia": NvidiaProvider(),
        }

    def _validar_proveedor(self) -> None:
        if self.primary not in self.adapters:
            raise ValueError(f"El proveedor '{self.primary}' todavía no está implementado.")

    def ask(self, messages, parameters) -> str:
        return self.adapters[self.primary].ask(messages, parameters)

    def seleccionar_proveedor(self, provider: str) -> None:
        if provider not in self.provider_order:
            raise ValueError("El proveedor no forma parte del orden configurado.")
        self.primary = provider

    def obtener_usage(self):
        return self.adapters[self.primary].last_usage
