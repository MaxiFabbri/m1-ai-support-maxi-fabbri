class ModelOrder:
    """Mantiene la prioridad de los modelos configurados, uno por proveedor."""

    SUPPORTED_PROVIDERS = ("gemini", "openai", "nvidia")

    def __init__(self, providers: list[str]):
        if not isinstance(providers, list) or not providers:
            raise ValueError("LLM_PROVIDERS debe ser una lista no vacía en config.toml.")
        self.providers = [self._normalize(provider) for provider in providers]
        if len(set(self.providers)) != len(self.providers):
            raise ValueError("LLM_PROVIDERS no puede contener proveedores repetidos.")

    def _normalize(self, provider: str) -> str:
        if not isinstance(provider, str) or not provider.strip():
            raise ValueError("Cada proveedor debe ser un texto no vacío.")
        provider = provider.strip().lower()
        if provider not in self.SUPPORTED_PROVIDERS:
            raise ValueError(f"El proveedor '{provider}' todavía no está implementado.")
        return provider

    def ordered(self, preferred: str | None = None) -> list[str]:
        """Devuelve una copia del orden y permite priorizar un proveedor explícito."""
        if preferred is None:
            return self.providers.copy()
        preferred = self._normalize(preferred)
        return [preferred] + [provider for provider in self.providers if provider != preferred]
