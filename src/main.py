from pathlib import Path

from dotenv import load_dotenv

from cli import SupportCLI
from config import AppConfig
from errors import ConsultaInvalidaError, ContratoInvalidoError
from moderation import moderation_middleware
from moderation_policy import load_thresholds
from output_moderation import OutputModerator
from prompt_builder import PromptBuilder
from query_log import QueryLog
from response_handler import ResponseHandler
from router import Router


def main() -> None:
    """Coordina los pasos para responder una consulta desde la terminal."""
    cli = SupportCLI()
    project_dir = Path(__file__).resolve().parent.parent
    query_log = None

    try:
        args = cli.read_arguments()
        query_log = QueryLog(args.consulta, project_dir / "logs" / "queries.jsonl", only_moderation=args.solo_moderacion)
        query_log.set_stage("configuracion")
        config = AppConfig(project_dir / "config.toml")
        query_log.path = config.log_path
        load_dotenv(project_dir / ".env")
        thresholds = load_thresholds()

        moderation_middleware(args.consulta, thresholds, query_log=query_log)
        if args.solo_moderacion:
            query_log.approve()
            return
            
        query_log.set_stage("configuracion")
        builder = PromptBuilder(args.consulta, config.prompt_path)
        messages = builder.build_messages()
        router = Router(config)
        query_log.set_stage("falla_modelo")
        handler = ResponseHandler(
            router, max_intentos=config.max_intentos,
            retry_base_seconds=config.retry_base_seconds, retry_max_seconds=config.retry_max_seconds,
        )
        response = handler.obtener_respuesta_validada(messages, builder.parameters)
        output_text = "\n".join([response.answer] + response.actions)
        OutputModerator(config, router).moderate(output_text, thresholds, query_log=query_log)
        query_log.approve(response)
    except ConsultaInvalidaError as error:
        if query_log is not None:
            query_log.reject(error)
        cli.show_error(f"ConsultaInvalidaError: {error}")
    except ContratoInvalidoError as error:
        if query_log is not None:
            query_log.reject(error)
        cli.show_error(f"ContratoInvalidoError: {error}")
    except (ValueError, RuntimeError) as error:
        if query_log is not None:
            query_log.reject(error)
        cli.show_error(str(error))
    except Exception as error:
        if query_log is not None:
            query_log.reject(error)
        cli.show_error("No se pudo completar la consulta.")
    finally:
        if query_log is not None:
            try:
                query_log.save()
            except (OSError, ValueError, TypeError):
                cli.show_error("No se pudo guardar el log de la consulta.")

    cli.show_response(response.model_dump_json(), router.obtener_usage())


if __name__ == "__main__":
    main()
