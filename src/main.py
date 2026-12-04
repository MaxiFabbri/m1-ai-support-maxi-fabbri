from support_flow import SupportFlow


def main() -> None:
    """Coordina los pasos para responder una consulta desde la terminal."""
    flow = SupportFlow()
    try:
        flow.recolectar_datos()
        flow.guardrail_entrada()
        if not flow.solo_moderacion:
            flow.consultar_modelo()
            flow.guardrail_salida()
    except Exception as error:
        flow.mostrar_error(error)
    finally:
        flow.guardar_log()

    flow.mostrar_resultados()


if __name__ == "__main__":
    main()
