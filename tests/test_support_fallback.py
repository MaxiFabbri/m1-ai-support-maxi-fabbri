import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from google.genai.errors import APIError as GeminiAPIError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from errors import (
    ConsultaInvalidaError, ContratoInvalidoError, PermisoDenegadoError,
)
from llm.model_order import ModelOrder
from registros.query_log import QueryLog
from llm.response_handler import ResponseHandler
from llm.router import Router
from support_flow import SupportFlow
from test_call_handler import api_error


RESPONSE = {
    "answer": "Necesitamos conocer el mensaje de error.", "confidence": 0.85,
    "category": "account", "actions": ["Solicitar el mensaje de error sin datos personales."],
}


class SupportFallbackTests(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(
            model_order=ModelOrder(["gemini", "nvidia", "openai"]),
            max_intentos=3, retry_base_seconds=0, retry_max_seconds=0,
            prompt_path=Path("unused.yaml"),
        )
        self.adapters = {
            provider: Mock(model=f"{provider}-test", last_usage={"proveedor": provider})
            for provider in ("gemini", "nvidia", "openai")
        }
        for adapter in self.adapters.values():
            adapter.ask.return_value = json.dumps(RESPONSE)
        with patch.object(Router, "_crear_adaptadores", return_value=self.adapters):
            self.router = Router(self.config)
        self.log = QueryLog("No puedo ingresar.", Path("unused.jsonl"))
        self.handler = ResponseHandler(
            self.router, max_intentos=3, retry_base_seconds=0, retry_max_seconds=0,
            query_log=self.log,
        )
        self.messages = [{"role": "user", "content": "No puedo ingresar."}]
        self.parameters = {"temperature": 0.2, "top_p": 0.85, "max_output_tokens": 400}
        sleep_patch = patch("llm.response_validator.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def consultar(self):
        return self.handler.obtener_respuesta_validada(self.messages, self.parameters)

    def test_bad_credentials_or_permissions_skip_retries_and_select_the_next_provider(self):
        for status in (401, 403):
            self.adapters["gemini"].ask.reset_mock()
            self.adapters["nvidia"].ask.reset_mock()
            self.adapters["gemini"].ask.side_effect = api_error(status)
            with self.subTest(status=status):
                result = self.consultar()
                self.assertEqual(result.model_dump(), RESPONSE)
                self.adapters["gemini"].ask.assert_called_once()
                self.adapters["nvidia"].ask.assert_called_once()
                self.adapters["openai"].ask.assert_not_called()
                self.sleep.assert_not_called()
                self.assertEqual(self.router.primary, "nvidia")

    def test_transient_failure_can_recover_without_changing_models(self):
        self.adapters["gemini"].ask.side_effect = [TimeoutError("Temporal"), json.dumps(RESPONSE)]
        self.consultar()
        self.assertEqual(self.adapters["gemini"].ask.call_count, 2)
        self.adapters["nvidia"].ask.assert_not_called()
        self.assertEqual(self.router.primary, "gemini")
        self.sleep.assert_called_once()

    def test_gemini_invalid_key_uses_the_next_model_even_when_reported_as_400(self):
        self.adapters["gemini"].ask.side_effect = GeminiAPIError(400, {"error": {
            "message": "API key not valid. Please pass a valid API key.",
            "status": "INVALID_ARGUMENT",
        }})
        self.consultar()
        self.adapters["gemini"].ask.assert_called_once()
        self.adapters["nvidia"].ask.assert_called_once()
        self.sleep.assert_not_called()

    def test_timeout_exhaustion_moves_to_the_next_provider_without_an_extra_sleep(self):
        self.adapters["gemini"].ask.side_effect = TimeoutError("Detalle privado")
        self.consultar()
        self.assertEqual(self.adapters["gemini"].ask.call_count, 3)
        self.adapters["nvidia"].ask.assert_called_once()
        self.assertEqual(self.sleep.call_count, 2)
        self.assertEqual(self.log.support_models[0]["tipo_error"], "TiempoEsperaAgotadoError")

    def test_rate_limit_respects_retry_after_before_trying_again(self):
        self.adapters["gemini"].ask.side_effect = [
            api_error(429, headers={"Retry-After": "7"}), json.dumps(RESPONSE),
        ]
        self.consultar()
        self.sleep.assert_called_once_with(7)
        self.adapters["nvidia"].ask.assert_not_called()

    def test_exhausted_quota_switches_without_waiting(self):
        self.adapters["gemini"].ask.side_effect = api_error(429, code="insufficient_quota")
        self.consultar()
        self.adapters["gemini"].ask.assert_called_once()
        self.adapters["nvidia"].ask.assert_called_once()
        self.sleep.assert_not_called()

    def test_configuration_failure_can_use_another_provider(self):
        self.adapters["gemini"].ask.side_effect = ValueError("Falta una clave privada")
        self.consultar()
        self.adapters["gemini"].ask.assert_called_once()
        self.assertEqual(self.log.support_models[0]["tipo_error"], "ErrorConfiguracion")
        self.assertNotIn("clave privada", str(self.log.support_models))

    def test_invalid_contract_uses_feedback_then_starts_the_next_model_with_original_messages(self):
        self.adapters["gemini"].ask.return_value = '{"answer":"Dato privado"}'
        self.consultar()
        self.assertEqual(self.adapters["gemini"].ask.call_count, 3)
        self.assertIn("confidence", self.adapters["gemini"].ask.call_args.args[0][-1]["content"])
        self.adapters["nvidia"].ask.assert_called_once_with(self.messages, self.parameters)
        self.assertEqual(self.messages, [{"role": "user", "content": "No puedo ingresar."}])
        self.assertNotIn("Dato privado", str(self.adapters["nvidia"].ask.call_args))

    def test_transport_and_validation_errors_share_one_budget_per_provider(self):
        self.adapters["gemini"].ask.side_effect = ["No es JSON", TimeoutError("Temporal"), "{}"]
        self.consultar()
        self.assertEqual(self.adapters["gemini"].ask.call_count, 3)
        self.adapters["nvidia"].ask.assert_called_once()
        self.assertEqual(self.sleep.call_count, 2)

    def test_all_models_failing_returns_the_last_typed_error(self):
        self.adapters["gemini"].ask.side_effect = api_error(401)
        self.adapters["nvidia"].ask.side_effect = TimeoutError("Detalle privado")
        self.adapters["openai"].ask.side_effect = api_error(403)
        with self.assertRaises(PermisoDenegadoError):
            self.consultar()
        self.assertEqual([adapter.ask.call_count for adapter in self.adapters.values()], [1, 3, 1])
        self.assertEqual(len(self.log.support_models), 3)
        self.assertNotIn("Detalle privado", str(self.log.support_models))

    def test_invalid_responses_cannot_multiply_the_attempt_budget(self):
        for adapter in self.adapters.values():
            adapter.ask.return_value = "No es JSON"
        with self.assertRaises(ContratoInvalidoError):
            self.consultar()
        self.assertEqual([adapter.ask.call_count for adapter in self.adapters.values()], [3, 3, 3])
        self.assertEqual(self.sleep.call_count, 6)

    def test_usage_and_provider_identity_follow_the_model_that_succeeded(self):
        self.adapters["gemini"].ask.side_effect = api_error(401)
        self.consultar()
        self.assertIs(self.router.obtener_usage(), self.adapters["nvidia"].last_usage)
        self.assertEqual(self.config.model_order.ordered(), ["gemini", "nvidia", "openai"])
        self.assertEqual(self.log.support_models[-1], {
            "proveedor": "nvidia", "modelo": "nvidia-test", "tipo_error": None,
        })

    def test_invalid_requests_and_programming_errors_do_not_trigger_fallback(self):
        for error, expected in ((api_error(400), ConsultaInvalidaError), (TypeError("Error del programa"), TypeError)):
            self.adapters["gemini"].ask.reset_mock()
            self.adapters["gemini"].ask.side_effect = error
            with self.subTest(error=type(error).__name__), self.assertRaises(expected):
                self.consultar()
            self.adapters["gemini"].ask.assert_called_once()
            self.adapters["nvidia"].ask.assert_not_called()

    def test_output_rejection_does_not_restart_generation_with_another_provider(self):
        self.adapters["gemini"].ask.side_effect = api_error(401)
        flow = SupportFlow()
        flow.config = self.config
        flow.consulta = "No puedo ingresar."
        flow.query_log = self.log
        flow.thresholds = {"default": {"permitir": 0.2, "bloquear": 0.8}}
        with patch("support_flow.Router", return_value=self.router), \
                patch("support_flow.PromptBuilder") as builder, \
                patch("support_flow.OutputModerator") as moderator:
            builder.return_value.build_messages.return_value = self.messages
            builder.return_value.parameters = self.parameters
            flow.consultar_modelo()
            moderator.return_value.moderate.side_effect = RuntimeError("Respuesta bloqueada")
            with self.assertRaisesRegex(RuntimeError, "bloqueada"):
                flow.guardrail_salida()
        self.adapters["gemini"].ask.assert_called_once()
        self.adapters["nvidia"].ask.assert_called_once()
        self.adapters["openai"].ask.assert_not_called()
        moderator.assert_called_once_with(self.config, self.router, flow.metrics)


if __name__ == "__main__":
    unittest.main()
