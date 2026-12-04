from time import perf_counter

from support_flow import SupportFlow


def main() -> None:
    """Coordina los pasos para responder una consulta desde la terminal."""
    started = perf_counter()
    flow = SupportFlow()
    try:
        flow.recolectar_datos()
        flow.guardrail_entrada()
        if not flow.solo_moderacion:
            flow.consultar_modelo()
            flow.guardrail_salida()
        flow.metrics.status = "success"
    except Exception as error:
        flow.mostrar_error(error)
    finally:
        flow.finalizar(started)


if __name__ == "__main__":
    main()
