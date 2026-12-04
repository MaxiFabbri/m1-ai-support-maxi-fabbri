from pydantic import field_validator

from guardrails.moderation_response import ModerationResponse


class OutputModerationResponse(ModerationResponse):
    """Exige también el score de privacidad al modelo evaluador de salida."""

    @field_validator("scores")
    @classmethod
    def validar_privacidad(cls, scores: dict[str, float]) -> dict[str, float]:
        if "privacy" not in scores:
            raise ValueError("Falta la categoría privacy.")
        return scores
