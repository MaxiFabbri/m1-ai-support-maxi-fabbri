import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone, timedelta
from email.utils import format_datetime
from unittest.mock import Mock, patch

import httpx
import httpx2
from google.genai.errors import APIError as GeminiAPIError
from openai import APIConnectionError, APIStatusError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import AppConfig
from errors import RespuestaVaciaError, SolicitudFallidaError
from llm.model_order import ModelOrder
from llm.response_handler import ResponseHandler
from llm.response_validator import ResponseValidator
from llm.retry import is_transient_error, jitter
from llm.router import Router
from llm.support_response import SupportResponse


VALID_RESPONSE = json.dumps({
    "answer": "Necesitamos conocer el mensaje de error.", "confidence": 0.85,
    "category": "account", "actions": ["Solicitar el mensaje de error sin datos personales."],
})


class JitterTests(unittest.TestCase):
    def test_exponential_backoff_adds_small_jitter_and_respects_cap(self):
        with patch("llm.retry.random.uniform", return_value=0.25) as random:
            self.assertEqual([jitter(attempt, 1, 8) for attempt in range(1, 7)], [1.25, 2.25, 4.25, 8, 8, 8])
            self.assertTrue(all(call.args == (0, 1) for call in random.call_args_list))
        with patch("llm.retry.random.uniform", return_value=0):
            self.assertEqual(jitter(3), 4)
        self.assertEqual(jitter(5, 0, 0), 0)

    def test_retry_after_attribute_has_priority_including_zero_and_values_above_cap(self):
        for value in (0, "0", 0.5, "12.5"):
            error = TimeoutError("Temporal")
            error.retry_after = value
            error.response = SimpleNamespace(headers={"retry-after": "50"})
            with self.subTest(value=value), patch("llm.retry.random.uniform") as random:
                self.assertEqual(jitter(1, 1, 8, error=error), float(value))
                random.assert_not_called()

    def test_retry_after_http_header_has_priority_for_both_sdks(self):
        request = httpx2.Request("POST", "https://example.invalid")
        response = httpx2.Response(429, headers={"Retry-After": "12"}, request=request)
        errors = (APIStatusError("Limitado", response=response, body=None),
                  GeminiAPIError(429, {"error": {"code": 429}}, response=response))
        for error in errors:
            with self.subTest(sdk=type(error).__module__), patch("llm.retry.random.uniform") as random:
                self.assertEqual(jitter(1, 1, 8, error=error), 12)
                random.assert_not_called()

    def test_retry_after_accepts_http_dates_and_past_dates_mean_zero(self):
        now = datetime(2026, 11, 27, 12, 0, tzinfo=timezone.utc)
        for offset, expected in ((30, 30), (-30, 0)):
            error = TimeoutError("Temporal")
            error.response = SimpleNamespace(headers={"Retry-After": format_datetime(now + timedelta(seconds=offset), usegmt=True)})
            with self.subTest(offset=offset), patch("llm.retry.datetime") as clock, patch("llm.retry.random.uniform") as random:
                clock.now.return_value = now
                self.assertEqual(jitter(1, error=error), expected)
                random.assert_not_called()

    def test_invalid_retry_after_falls_back_to_calculated_delay(self):
        for value in ("inválido", -1, True, "nan", "inf", "-2", None):
            error = TimeoutError("Temporal")
            error.retry_after = value
            with self.subTest(value=value), patch("llm.retry.random.uniform", return_value=0.5):
                self.assertEqual(jitter(2, error=error), 2.5)

    def test_invalid_jitter_parameters_are_rejected(self):
        for attempt, base, maximum in ((0, 1, 8), (True, 1, 8), (1, -1, 8), (1, 5, 2),
                                       (1, True, 8), (1, "1", 8), (1, float("nan"), 8),
                                       (1, 1, float("inf"))):
            with self.subTest(attempt=attempt, base=base, maximum=maximum), self.assertRaises(ValueError):
                jitter(attempt, base, maximum)

    def test_config_loads_delay_values_and_rejects_invalid_values(self):
        settings = {"LLM_PROVIDERS": ["gemini"], "PROMPT_FILE": "prompt.yaml",
                    "RETRY_BASE_SECONDS": 0.5, "RETRY_MAX_SECONDS": 4}
        with patch.object(AppConfig, "_leer_configuracion", return_value=settings):
            config = AppConfig(Path("config.toml"))
        self.assertEqual((config.retry_base_seconds, config.retry_max_seconds), (0.5, 4))
        for extra in ({"RETRY_BASE_SECONDS": -1}, {"RETRY_MAX_SECONDS": 0.1},
                      {"RETRY_MAX_SECONDS": True}, {"RETRY_BASE_SECONDS": "0.5"}):
            with self.subTest(extra=extra), \
                    patch.object(AppConfig, "_leer_configuracion", return_value=settings | extra):
                with self.assertRaises(ValueError):
                    AppConfig(Path("config.toml"))

    def test_sdk_statuses_and_connection_errors_are_classified(self):
        request = httpx2.Request("POST", "https://example.invalid")
        for status in (400, 401, 403, 404, 408, 409, 422, 429, 500, 503):
            expected = status in (408, 409, 429, 500, 503)
            errors = (
                APIStatusError("Error simulado", response=httpx2.Response(status, request=request), body=None),
                GeminiAPIError(status, {"error": {"code": status, "message": "Error simulado"}}),
            )
            for error in errors:
                with self.subTest(status=status, sdk=type(error).__module__):
                    self.assertEqual(is_transient_error(error), expected)
        for error in (APIConnectionError(request=request), TimeoutError(), ConnectionError(),
                      httpx.ReadTimeout("Timeout"), httpx2.ReadTimeout("Timeout"), RespuestaVaciaError("Sin texto")):
            self.assertTrue(is_transient_error(error))
        for error in (ValueError("Configuración inválida"), RuntimeError("Otro error")):
            self.assertFalse(is_transient_error(error))


class RetryPolicyTests(unittest.TestCase):
    def setUp(self):
        sleep_patch = patch("llm.response_validator.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)
        jitter_patch = patch("llm.response_validator.jitter", return_value=0.25)
        self.jitter = jitter_patch.start()
        self.addCleanup(jitter_patch.stop)
        self.messages = [{"role": "user", "content": "Consulta original"}]

    def test_transient_failure_retries_same_request_after_jitter(self):
        error = TimeoutError("Timeout")
        request = Mock(side_effect=[error, VALID_RESPONSE])
        result = ResponseValidator(3, 0.5, 4).request_and_validate(request, self.messages, SupportResponse)
        self.assertEqual(result.category, "account")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[0], request.call_args_list[1])
        self.jitter.assert_called_once_with(1, 0.5, 4, error=error)
        self.sleep.assert_called_once_with(0.25)

    def test_server_retry_after_is_used_before_reconsulting_the_model(self):
        http_request = httpx2.Request("POST", "https://example.invalid")
        response = httpx2.Response(429, headers={"Retry-After": "12"}, request=http_request)
        error = APIStatusError("Limitado", response=response, body=None)
        request = Mock(side_effect=[error, VALID_RESPONSE])
        with patch("llm.response_validator.jitter", wraps=jitter), patch("llm.retry.random.uniform") as random:
            result = ResponseValidator(2).request_and_validate(request, self.messages, SupportResponse)
        self.assertEqual(result.category, "account")
        self.assertEqual(request.call_count, 2)
        self.sleep.assert_called_once_with(12)
        random.assert_not_called()

    def test_exhaustion_has_no_final_sleep_and_does_not_echo_api_details(self):
        request = Mock(side_effect=TimeoutError("ana@example.com"))
        with self.assertRaises(SolicitudFallidaError) as raised:
            ResponseValidator(3).request_and_validate(request, self.messages, SupportResponse)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertNotIn("ana@example.com", str(raised.exception))

    def test_authentication_failure_stops_without_sleep_or_retry(self):
        http_request = httpx2.Request("POST", "https://example.invalid")
        error = APIStatusError("Credenciales inválidas", response=httpx2.Response(401, request=http_request), body=None)
        request = Mock(side_effect=error)
        with self.assertRaises(APIStatusError) as raised:
            ResponseValidator(3).request_and_validate(request, self.messages, SupportResponse)
        self.assertIs(raised.exception, error)
        request.assert_called_once()
        self.sleep.assert_not_called()

    def test_network_failures_and_pydantic_errors_share_a_single_attempt_budget(self):
        request = Mock(side_effect=["No es JSON", TimeoutError("Temporal"), VALID_RESPONSE])
        result = ResponseValidator(3).request_and_validate(request, self.messages, SupportResponse)
        self.assertEqual(result.category, "account")
        self.assertEqual(request.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertIn("json_invalid", request.call_args.args[0][-1]["content"])
        self.assertNotIn("Temporal", request.call_args.args[0][-1]["content"])
        self.assertEqual(self.messages, [{"role": "user", "content": "Consulta original"}])

    def test_empty_response_is_retryable_and_success_has_no_extra_sleep(self):
        request = Mock(side_effect=[RespuestaVaciaError("Sin texto"), VALID_RESPONSE])
        ResponseValidator(3).request_and_validate(request, self.messages, SupportResponse)
        self.assertEqual(request.call_count, 2)
        self.sleep.assert_called_once()
        self.sleep.reset_mock()
        ResponseValidator(3).request_and_validate(Mock(return_value=VALID_RESPONSE), self.messages, SupportResponse)
        self.sleep.assert_not_called()

    def test_handler_retries_only_the_selected_model_without_fallback(self):
        first, second = Mock(), Mock()
        first.ask.side_effect = [TimeoutError("Temporal"), VALID_RESPONSE]
        config = SimpleNamespace(model_order=ModelOrder(["gemini", "openai"]))
        with patch("llm.router.GeminiProvider", return_value=first), patch("llm.router.OpenAIProvider", return_value=second):
            router = Router(config)
            result = ResponseHandler(router, max_intentos=3).obtener_respuesta_validada(self.messages, {})
        self.assertEqual(result.category, "account")
        self.assertEqual(router.primary, "gemini")
        self.assertEqual(first.ask.call_count, 2)
        second.ask.assert_not_called()
