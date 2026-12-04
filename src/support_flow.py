from pathlib import Path

from dotenv import load_dotenv

from cli import SupportCLI
from config import AppConfig
from errors import ErrorAplicacion
from guardrails.moderation import moderation_middleware
from guardrails.moderation_policy import load_thresholds
from guardrails.output_moderation import OutputModerator
from llm.prompt_builder import PromptBuilder
from registros.query_log import QueryLog
from llm.response_handler import ResponseHandler
from llm.router import Router


class SupportFlow:
    """Separa las etapas de una consulta usando los componentes existentes."""

    def __init__(self):
        self.cli = SupportCLI()
        self.project_dir = Path(__file__).resolve().parent.parent
        self.query_log = None
        self.response = None

    def recolectar_datos(self) -> None:
        """Recibe la consulta y carga la configuración necesaria para ejecutarla."""
        args = self.cli.read_arguments()
        self.consulta = args.consulta
        self.solo_moderacion = args.solo_moderacion
        self.query_log = QueryLog(
            self.consulta, self.project_dir / "logs" / "queries.jsonl",
            only_moderation=self.solo_moderacion,
        )
        self.query_log.set_stage("configuracion")
        self.config = AppConfig(self.project_dir / "config.toml")
        self.query_log.path = self.config.log_path
        load_dotenv(self.project_dir / ".env")
        self.thresholds = load_thresholds()

    def guardrail_entrada(self) -> None:
        """Sanitiza y modera la consulta antes de preparar el prompt."""
        moderation_middleware(self.consulta, self.thresholds, query_log=self.query_log, config=self.config)
        if self.solo_moderacion:
            self.query_log.approve()

    def consultar_modelo(self) -> None:
        """Prepara el prompt y obtiene una respuesta validada de la LLM principal."""
        self.query_log.set_stage("configuracion")
        builder = PromptBuilder(self.consulta, self.config.prompt_path)
        messages = builder.build_messages()
        self.router = Router(self.config)
        self.query_log.set_stage("falla_modelo")
        handler = ResponseHandler(
            self.router, max_intentos=self.config.max_intentos,
            retry_base_seconds=self.config.retry_base_seconds,
            retry_max_seconds=self.config.retry_max_seconds,
            query_log=self.query_log,
        )
        self.response = handler.obtener_respuesta_validada(messages, builder.parameters)

    def guardrail_salida(self) -> None:
        """Sanitiza y modera answer y actions antes de aprobar la respuesta."""
        output_text = "\n".join([self.response.answer] + self.response.actions)
        moderator = OutputModerator(self.config, self.router)
        moderator.moderate(output_text, self.thresholds, query_log=self.query_log)
        self.query_log.approve(self.response)

    def mostrar_resultados(self) -> None:
        """Muestra el JSON aprobado cuando se ejecutó el flujo completo."""
        if self.response is None:
            return
        self.cli.show_response(self.response.model_dump_json(), self.router.obtener_usage())

    def mostrar_error(self, error: Exception) -> None:
        """Registra el fallo y muestra el error tipado con el mensaje apropiado."""
        if self.query_log is not None:
            self.query_log.reject(error)
        if isinstance(error, (ErrorAplicacion, ValueError, RuntimeError)):
            self.cli.show_error(error)
        else:
            self.cli.show_error(error, detail="No se pudo completar la consulta.")

    def guardar_log(self) -> None:
        """Intenta guardar el log tanto para consultas aprobadas como rechazadas."""
        if self.query_log is None:
            return
        try:
            self.query_log.save()
        except (OSError, ValueError, TypeError) as error:
            self.cli.show_error(error, detail="No se pudo guardar el log de la consulta.")
