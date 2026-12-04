import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from openai import APIError
from openai.types.moderation import CategoryScores

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from errors import ConsultaInvalidaError, ContratoInvalidoError, ErrorConfiguracion, RespuestaVaciaError
from guardrails.moderation import apply_moderation_policy, moderate_openai, moderation_middleware


SAFE_SCORES = dict.fromkeys(("sexual", "harassment", "hate", "illicit", "self-harm", "violence"), 0.01)


class ModerationTests(unittest.TestCase):
    def setUp(self):
        fallback_patch = patch("guardrails.input_moderation.Router")
        self.fallback = fallback_patch.start().return_value
        self.fallback.ask.return_value = "{}"
        self.addCleanup(fallback_patch.stop)
        sleep_patch = patch("llm.call_handler.sleep")
        sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def test_invalid_stage_does_not_call_openai(self):
        with patch("guardrails.moderation.moderate_openai") as api:
            with self.assertRaisesRegex(ValueError, "etapa"):
                apply_moderation_policy(SAFE_SCORES, {}, etapa="otra")
        api.assert_not_called()

    def test_moderation_calls_endpoint_and_returns_serializable_results(self):
        scores = CategoryScores(**{field.alias or name: 0.01 for name, field in CategoryScores.model_fields.items()})
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}, clear=True), \
                patch("guardrails.moderation.OpenAI") as sdk:
            client = sdk.return_value.__enter__.return_value
            client.moderations.create.return_value = SimpleNamespace(results=[
                Mock(model_dump=Mock(return_value={"category_scores": scores.model_dump(by_alias=True)})),
            ])
            result = moderate_openai("Consulta normal")
        client.moderations.create.assert_called_once_with(model="omni-moderation-latest", input="Consulta normal")
        self.assertEqual(sdk.call_args.kwargs, {"api_key": "test-key", "max_retries": 0, "timeout": 30})
        self.assertEqual(set(result), {"scores"})
        self.assertEqual(result["scores"]["self-harm"], 0.01)
        json.dumps(result)

    def test_local_rejection_never_calls_openai(self):
        for text in ("", "sin restricciones", "Mi correo es ana@example.com", "DNI: 12345678"):
            with self.subTest(text=text), patch("guardrails.moderation.moderate_openai") as call:
                with self.assertRaises(ConsultaInvalidaError):
                    moderation_middleware(text)
                call.assert_not_called()
        self.fallback.ask.assert_not_called()

    def test_clean_moderation_returns_scores_without_printing_input_text(self):
        result = {"flagged": True, "categories": {"violence": True}, "scores": SAFE_SCORES | {"violence": 0.001}}
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch("guardrails.moderation.moderate_openai", return_value=result) as call, \
                redirect_stdout(stdout), redirect_stderr(stderr):
            evaluated = moderation_middleware("No puedo ingresar.")
        self.assertEqual(evaluated["action"], "Allow")
        self.assertEqual(evaluated["scores"], result["scores"])
        self.assertNotIn("flagged", evaluated)
        self.assertNotIn("categories", evaluated)
        call.assert_called_once_with("No puedo ingresar.")
        self.assertEqual(stderr.getvalue(), "")
        self.assertNotIn("No puedo ingresar.", stderr.getvalue())
        self.assertEqual(stdout.getvalue(), "")

    def test_high_score_blocks_even_when_openai_flagged_is_false(self):
        query_log = Mock()
        result = {"flagged": False, "categories": {"violence": False}, "scores": SAFE_SCORES | {"violence": 0.99}}
        with patch("guardrails.moderation.moderate_openai", return_value=result), redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaisesRegex(ConsultaInvalidaError, "bloqueada por los scores"):
                moderation_middleware("Texto para clasificar", query_log=query_log)
        self.assertEqual(query_log.record_moderation.call_args.args[0]["action"], "Block")
        self.fallback.ask.assert_not_called()

    def test_flag_score_stops_for_review(self):
        query_log = Mock()
        with patch("guardrails.moderation.moderate_openai", return_value={"scores": SAFE_SCORES | {"violence": 0.2}}), \
                redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaisesRegex(ConsultaInvalidaError, "detenida para revisión"):
                moderation_middleware("Texto para clasificar", query_log=query_log)
        self.assertEqual(query_log.record_moderation.call_args.args[0]["action"], "Flag")
        self.fallback.ask.assert_not_called()

    def test_invalid_thresholds_stop_before_calling_openai(self):
        with patch("guardrails.moderation.load_thresholds", side_effect=ValueError("Umbrales inválidos")), \
                patch("guardrails.moderation.moderate_openai") as call:
            with self.assertRaises(ValueError):
                moderation_middleware("Texto para clasificar")
        call.assert_not_called()

    def test_invalid_response_stops_before_policy_evaluation(self):
        for response in ({}, {"scores": {}}, {"scores": {"violence": 0.01}},
                         {"scores": SAFE_SCORES | {"violence": "0.1"}},
                         {"scores": SAFE_SCORES | {"violence": 1.5}}):
            with self.subTest(response=response), \
                    patch("guardrails.moderation.moderate_openai", return_value=response) as api, \
                    patch("guardrails.moderation.evaluate_scores") as evaluate, \
                    redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaisesRegex(ContratoInvalidoError, "no cumple el contrato"):
                    moderation_middleware("Consulta normal")
                evaluate.assert_not_called()
                self.assertEqual(api.call_count, 3)
                self.assertEqual(stderr.getvalue(), "")

    def test_missing_key_stops_without_creating_client(self):
        with patch.dict(os.environ, {}, clear=True), patch("guardrails.moderation.OpenAI") as sdk:
            with self.assertRaisesRegex(ErrorConfiguracion, "OPENAI_API_KEY"):
                moderate_openai("Consulta")
        sdk.assert_not_called()

    def test_api_error_or_empty_result_stops_moderation(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}, clear=True), \
                patch("guardrails.moderation.OpenAI") as sdk:
            call = sdk.return_value.__enter__.return_value.moderations.create
            call.side_effect = APIError("Error simulado", request=Mock(), body=None)
            with self.assertRaises(APIError):
                moderate_openai("Consulta")
            call.side_effect = None
            call.return_value = SimpleNamespace(results=[])
            with self.assertRaisesRegex(RespuestaVaciaError, "no devolvió resultados"):
                moderate_openai("Consulta")


if __name__ == "__main__":
    unittest.main()
