import sys


def normalizar_usage(usage, provider: str) -> dict:
    """Traduce los nombres de los SDK sin inventar consumos que no informaron."""
    def leer(objeto, nombre):
        valor = objeto.get(nombre) if isinstance(objeto, dict) else getattr(objeto, nombre, None)
        return valor if type(valor) is int and valor >= 0 else None

    if provider == "gemini":
        prompt = leer(usage, "prompt_token_count")
        completion = leer(usage, "candidates_token_count")
        thoughts = leer(usage, "thoughts_token_count")
        if completion is not None or thoughts is not None:
            completion = (completion or 0) + (thoughts or 0)
        total = leer(usage, "total_token_count")
        cached = leer(usage, "cached_content_token_count")
    else:
        prompt = leer(usage, "prompt_tokens")
        completion = leer(usage, "completion_tokens")
        total = leer(usage, "total_tokens")
        details = usage.get("prompt_tokens_details") if isinstance(usage, dict) else getattr(usage, "prompt_tokens_details", None)
        cached = leer(details, "cached_tokens")

    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    return {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "total_tokens": total,
        "cached_prompt_tokens": cached or 0,
    }


def mostrar_usage(usage) -> None:
    """Muestra los datos de consumo entregados por el SDK, sin calcular ni renombrar.

    exclude_unset evita agregar campos opcionales que no llegaron en la respuesta.
    Si no hay metadata de consumo, muestra null. La salida va por stderr para
    mantenerla separada del texto de la respuesta del modelo.
    """
    if usage is None:
        print("null", file=sys.stderr)
        return

    # print(usage.model_dump_json(indent=2, exclude_unset=True), file=sys.stderr)
