import os
from time import perf_counter

from config import AppConfig
from llm.providers import GeminiProvider, NvidiaProvider, OpenAIProvider


class Router:
    """Selecciona un proveedor y le delega los mensajes ya preparados."""

    def __init__(self, config: AppConfig, provider=None, *, model_id: str | None = None):
        self.config = config
        self.metrics = None
        self.stage = "support"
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
        adapter = self.adapters[self.primary]
        # Evita reutilizar el usage del intento anterior si este falla.
        adapter.last_usage = None
        started = perf_counter()
        error = None
        try:
            return adapter.ask(messages, parameters)
        except Exception as caught:
            error = caught
            raise
        finally:
            if self.metrics is not None:
                model = adapter.model_override or os.getenv(f"{self.primary.upper()}_MODEL_ID", "").strip() or adapter.model
                self.metrics.record_call(
                    self.stage, self.primary, model, adapter.last_usage,
                    perf_counter() - started, error,
                )

    def seleccionar_proveedor(self, provider: str) -> None:
        if provider not in self.provider_order:
            raise ValueError("El proveedor no forma parte del orden configurado.")
        self.primary = provider

    def obtener_usage(self):
        return self.adapters[self.primary].last_usage
