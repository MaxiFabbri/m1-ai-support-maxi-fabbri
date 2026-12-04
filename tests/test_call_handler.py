import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx2
from google.genai.errors import APIError as GeminiAPIError
from openai import APIStatusError, APITimeoutError, APIConnectionError
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from llm.call_handler import CallHandler
from errors import (
    ConsultaInvalidaError, ContratoInvalidoError, CredencialesInvalidasError,
    PermisoDenegadoError, LimiteSolicitudesError, ErrorConfiguracion,
    ProveedorNoDisponibleError, TiempoEsperaAgotadoError, RespuestaVaciaError,
)
from guardrails.moderation_response import ModerationResponse


def api_error(status, code=None, headers=None):
    response = httpx2.Response(
        status, headers=headers, request=httpx2.Request("POST", "https://example.invalid/v1"),
    )
    return APIStatusError("Detalle privado del proveedor", response=response, body={"code": code})


class CallHandlerTests(unittest.TestCase):
    def setUp(self):
        self.config = SimpleNamespace(max_intentos=3, retry_base_seconds=1, retry_max_seconds=8)
        self.handler = CallHandler(self.config)
        sleep_patch = patch("llm.call_handler.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def test_success_does_not_retry(self):
        request = Mock(return_value={"resultado": "ok"})
        self.assertEqual(self.handler.llamar(request), {"resultado": "ok"})
        request.assert_called_once()
        self.sleep.assert_not_called()

    def test_permanent_errors_are_typed_without_retry_or_private_details(self):
        for status, expected in (
            (401, CredencialesInvalidasError), (403, PermisoDenegadoError),
            (400, ConsultaInvalidaError), (422, ConsultaInvalidaError),
            (404, ErrorConfiguracion),
        ):
            with self.subTest(status=status):
                request = Mock(side_effect=api_error(status))
                with self.assertRaises(expected) as raised:
                    self.handler.llamar(request)
                request.assert_called_once()
                self.assertNotIn("Detalle privado", str(raised.exception))
        self.sleep.assert_not_called()

    def test_transient_errors_can_recover_on_the_next_attempt(self):
        errors = (
            api_error(429), api_error(503), api_error(504),
            APITimeoutError(request=httpx2.Request("POST", "https://example.invalid/v1")),
            APIConnectionError(request=httpx2.Request("POST", "https://example.invalid/v1")),
            httpx2.ReadTimeout("Timeout"), TimeoutError("Timeout"),
            GeminiAPIError(429, {}), GeminiAPIError(503, {}), RespuestaVaciaError("Sin texto"),
        )
        for error in errors:
            with self.subTest(error=type(error).__name__):
                self.sleep.reset_mock()
                request = Mock(side_effect=[error, "ok"])
                self.assertEqual(self.handler.llamar(request), "ok")
                self.assertEqual(request.call_count, 2)
                self.sleep.assert_called_once()

    def test_exhaustion_preserves_the_last_error_type_and_stops_sleeping(self):
        request = Mock(side_effect=TimeoutError("Detalle privado"))
        with self.assertRaises(TiempoEsperaAgotadoError):
            self.handler.llamar(request)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(self.sleep.call_count, 2)

    def test_quota_exhaustion_does_not_retry(self):
        request = Mock(side_effect=api_error(429, code="insufficient_quota"))
        with self.assertRaises(LimiteSolicitudesError):
            self.handler.llamar(request)
        request.assert_called_once()
        self.sleep.assert_not_called()

    def test_gemini_bad_key_reported_as_400_is_a_non_retryable_credentials_error(self):
        error = GeminiAPIError(400, {"error": {
            "message": "API key not valid. Please pass a valid API key.",
            "status": "INVALID_ARGUMENT",
        }})
        request = Mock(side_effect=error)
        with self.assertRaises(CredencialesInvalidasError):
            self.handler.llamar(request)
        request.assert_called_once()
        self.sleep.assert_not_called()

    def test_retry_after_is_respected(self):
        request = Mock(side_effect=[api_error(429, headers={"Retry-After": "7"}), "ok"])
        self.assertEqual(self.handler.llamar(request), "ok")
        self.sleep.assert_called_once_with(7)

    def test_invalid_scores_are_retried_without_exposing_the_response(self):
        try:
            ModerationResponse.model_validate({"scores": {"violence": "Dato privado"}})
        except ValidationError as error:
            invalid = error
        request = Mock(side_effect=invalid)
        with self.assertRaises(ContratoInvalidoError) as raised:
            self.handler.llamar(request)
        self.assertEqual(request.call_count, 3)
        self.assertNotIn("Dato privado", str(raised.exception))

    def test_one_attempt_disables_retries(self):
        self.config.max_intentos = 1
        request = Mock(side_effect=api_error(503))
        with self.assertRaises(ProveedorNoDisponibleError):
            self.handler.llamar(request)
        request.assert_called_once()
        self.sleep.assert_not_called()

    def test_configuration_error_does_not_expose_its_raw_message(self):
        request = Mock(side_effect=ValueError("Clave privada del SDK"))
        with self.assertRaises(ErrorConfiguracion) as raised:
            self.handler.llamar(request)
        self.assertNotIn("Clave privada", str(raised.exception))
        request.assert_called_once()

    def test_unknown_programming_error_is_not_retried_or_reclassified(self):
        error = TypeError("Error del programa")
        request = Mock(side_effect=error)
        with self.assertRaises(TypeError) as raised:
            self.handler.llamar(request)
        self.assertIs(raised.exception, error)
        request.assert_called_once()
        self.sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
