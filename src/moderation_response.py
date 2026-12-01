from typing import Annotated

from pydantic import BaseModel, Field, field_validator


class ModerationResponse(BaseModel):
    """Valida los scores recibidos antes de aplicar la política de umbrales."""

    scores: dict[str, Annotated[float, Field(ge=0, le=1, strict=True, allow_inf_nan=False)]] = Field(min_length=1)

    @field_validator("scores")
    @classmethod
    def validar_categorias(cls, scores: dict[str, float]) -> dict[str, float]:
        principales = {"sexual", "harassment", "hate", "illicit", "self-harm", "violence"}
        faltantes = principales - scores.keys()
        if faltantes:
            raise ValueError(f"Faltan categorías principales: {', '.join(sorted(faltantes))}.")
        if any(not category.strip() for category in scores):
            raise ValueError("Las categorías deben tener un nombre no vacío.")
        return scores
