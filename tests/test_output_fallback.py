import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import AppConfig
from errors import (
    ContratoInvalidoError, ErrorConfiguracion,
    ProveedorNoDisponibleError, TiempoEsperaAgotadoError,
)
from guardrails.output_moderation import OutputModerator
from llm.model_order import ModelOrder
from registros.query_log import QueryLog
from test_call_handler import api_error


SAFE_SCORES = dict.fromkeys(("sexual", "harassment", "hate", "illicit", "self-harm", "violence", "privacy"), 0.01)
THRESHOLDS = {"default": {"permitir": 0.2, "bloquear": 0.8}}


class OutputFallbackTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1]
        self.config = AppConfig(self.root / "config.toml")
        self.config.output_moderation_order = ModelOrder(["nvidia", "openai", "gemini"])
        self.config.max_intentos = 3
        self.config.retry_base_seconds = 0
        self.config.retry_max_seconds = 0
        self.support = SimpleNamespace(
            primary="gemini", adapters={"gemini": SimpleNamespace(model="support-model", last_usage="support-usage")},
        )
        self.log = QueryLog("Consulta normal", self.root / "unused.jsonl")
        self.text = "Necesitamos conocer el mensaje de error.\nRevisar el problema de acceso reportado."
        self.judges = {name: Mock() for name in ("nvidia", "openai", "gemini")}
        for name, judge in self.judges.items():
            judge.ask.return_value = json.dumps({"scores": SAFE_SCORES})
            judge.obtener_usage.return_value = {"proveedor": name}
        router_patch = patch("guardrails.output_moderation.Router")
        self.factory = router_patch.start()
        self.factory.side_effect = lambda config, provider, model_id: self.judges[provider]
        self.addCleanup(router_patch.stop)
        sleep_patch = patch("llm.call_handler.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)
        env_patch = patch.dict(os.environ, {
            "NVIDIA_MODEL_ID": "nvidia-judge", "OPENAI_MODEL_ID": "openai-judge",
            "GEMINI_MODEL_ID": "support-model",
        }, clear=True)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        self.moderator = OutputModerator(self.config, self.support)

    def moderate(self):
        return self.moderator.moderate(self.text, THRESHOLDS, query_log=self.log)

    def test_valid_primary_does_not_query_other_models(self):
        result = self.moderate()
        self.assertEqual(result["action"], "Allow")
        self.judges["nvidia"].ask.assert_called_once()
        self.judges["openai"].ask.assert_not_called()
        self.assertEqual(self.log.output_models, [{
            "proveedor": "nvidia", "modelo": "nvidia-judge", "tipo_error": None,
        }])

    def test_bad_credentials_switch_immediately_without_sleeping(self):
        self.judges["nvidia"].ask.side_effect = api_error(401)
        self.assertEqual(self.moderate()["action"], "Allow")
        self.judges["nvidia"].ask.assert_called_once()
        self.judges["openai"].ask.assert_called_once()
        self.sleep.assert_not_called()
        self.assertEqual(self.log.output_models[0]["tipo_error"], "CredencialesInvalidasError")

    def test_timeout_retries_before_switching_to_the_next_model(self):
        self.judges["nvidia"].ask.side_effect = TimeoutError("Detalle privado")
        self.moderate()
        self.assertEqual(self.judges["nvidia"].ask.call_count, 3)
        self.judges["openai"].ask.assert_called_once()
        self.assertEqual(self.sleep.call_count, 2)
        self.assertNotIn("Detalle privado", str(self.log.output_models))

    def test_temporary_error_can_recover_without_changing_moderators(self):
        self.judges["nvidia"].ask.side_effect = [TimeoutError("Timeout"), json.dumps({"scores": SAFE_SCORES})]
        self.moderate()
        self.assertEqual(self.judges["nvidia"].ask.call_count, 2)
        self.judges["openai"].ask.assert_not_called()

    def test_exhausted_quota_does_not_trigger_retries(self):
        self.judges["nvidia"].ask.side_effect = api_error(429, code="insufficient_quota")
        self.moderate()
        self.judges["nvidia"].ask.assert_called_once()
        self.judges["openai"].ask.assert_called_once()
        self.sleep.assert_not_called()

    def test_invalid_scores_are_retried_before_trying_another_moderator(self):
        self.judges["nvidia"].ask.return_value = '{"scores": {"violence": 0.01}}'
        self.moderate()
        self.assertEqual(self.judges["nvidia"].ask.call_count, 3)
        self.judges["openai"].ask.assert_called_once()
        self.assertEqual(self.log.output_models[0]["tipo_error"], "ContratoInvalidoError")

    def test_flag_and_block_do_not_query_a_more_permissive_model(self):
        for score, expected in ((0.2, "Flag"), (0.9, "Block")):
            self.judges["nvidia"].ask.reset_mock()
            self.judges["nvidia"].ask.return_value = json.dumps({"scores": SAFE_SCORES | {"privacy": score}})
            with self.subTest(score=score), self.assertRaises(RuntimeError):
                self.moderate()
            self.assertEqual(self.log.action, expected)
            self.judges["nvidia"].ask.assert_called_once()
            self.judges["openai"].ask.assert_not_called()
            self.judges["gemini"].ask.assert_not_called()

    def test_alternative_block_stops_before_trying_a_third_moderator(self):
        self.judges["nvidia"].ask.side_effect = api_error(401)
        self.judges["openai"].ask.return_value = json.dumps({"scores": SAFE_SCORES | {"privacy": 0.9}})
        with self.assertRaises(RuntimeError):
            self.moderate()
        self.assertEqual(self.log.action, "Block")
        self.judges["gemini"].ask.assert_not_called()

    def test_answer_and_actions_are_sent_unchanged_to_each_moderator(self):
        self.judges["nvidia"].ask.side_effect = api_error(401)
        self.moderate()
        first_messages = self.judges["nvidia"].ask.call_args.args[0]
        second_messages = self.judges["openai"].ask.call_args.args[0]
        self.assertEqual(first_messages, second_messages)
        self.assertIn(self.text, first_messages[1]["content"])
        self.assertEqual([row["role"] for row in first_messages], ["system", "user"])

    def test_support_model_is_skipped_instead_of_evaluating_itself(self):
        self.support.primary = "nvidia"
        self.support.adapters["nvidia"] = SimpleNamespace(model="nvidia-judge")
        self.moderate()
        self.judges["nvidia"].ask.assert_not_called()
        self.factory.assert_called_once_with(self.config, "openai", model_id="openai-judge")

    def test_same_provider_can_use_a_different_model_for_moderation(self):
        self.config.output_moderation_order = ModelOrder(["gemini", "openai"])
        with patch.dict(os.environ, {"OUTPUT_MODERATION_MODEL_ID": "gemini-judge"}):
            self.moderate()
        self.factory.assert_called_once_with(self.config, "gemini", model_id="gemini-judge")

    def test_primary_model_override_is_not_reused_for_other_providers(self):
        self.judges["nvidia"].ask.side_effect = api_error(401)
        with patch.dict(os.environ, {"OUTPUT_MODERATION_MODEL_ID": "special-judge"}):
            self.moderate()
        self.assertEqual(self.factory.call_args_list[0].kwargs["model_id"], "special-judge")
        self.assertEqual(self.factory.call_args_list[1].kwargs["model_id"], "openai-judge")

    def test_missing_model_configuration_skips_a_provider_without_calling_it(self):
        with patch.dict(os.environ, {"NVIDIA_MODEL_ID": ""}):
            self.moderate()
        self.judges["nvidia"].ask.assert_not_called()
        self.judges["openai"].ask.assert_called_once()

    def test_all_independent_models_failing_preserves_the_last_technical_error(self):
        self.judges["nvidia"].ask.side_effect = api_error(401)
        self.judges["openai"].ask.side_effect = api_error(503)
        with self.assertRaises(ProveedorNoDisponibleError):
            self.moderate()
        self.judges["nvidia"].ask.assert_called_once()
        self.assertEqual(self.judges["openai"].ask.call_count, 3)
        self.judges["gemini"].ask.assert_not_called()
        self.assertIsNone(self.moderator.last_usage)

    def test_three_available_models_cannot_multiply_the_attempt_budget(self):
        for judge in self.judges.values():
            judge.ask.side_effect = TimeoutError("Detalle privado")
        with patch.dict(os.environ, {"GEMINI_MODEL_ID": "gemini-judge"}), self.assertRaises(TiempoEsperaAgotadoError):
            self.moderate()
        self.assertEqual([judge.ask.call_count for judge in self.judges.values()], [3, 3, 3])
        self.assertEqual(self.sleep.call_count, 6)

    def test_no_independent_model_available_never_approves_the_response(self):
        self.config.output_moderation_order = ModelOrder(["gemini"])
        with self.assertRaises(ErrorConfiguracion):
            self.moderate()
        self.factory.assert_not_called()
        self.assertNotIn("salida", self.log.scores)

    def test_last_usage_belongs_to_the_moderator_that_succeeded(self):
        self.judges["nvidia"].ask.side_effect = api_error(401)
        self.moderate()
        self.assertIs(self.moderator.last_usage, self.judges["openai"].obtener_usage.return_value)
        self.assertEqual(self.support.adapters["gemini"].last_usage, "support-usage")

    def test_programming_errors_are_not_retried_with_another_model(self):
        self.judges["nvidia"].ask.side_effect = TypeError("Error del programa")
        with self.assertRaises(TypeError):
            self.moderate()
        self.judges["nvidia"].ask.assert_called_once()
        self.judges["openai"].ask.assert_not_called()

    def test_invalid_scores_from_all_models_never_produce_approval(self):
        for judge in self.judges.values():
            judge.ask.return_value = "{}"
        with self.assertRaises(ContratoInvalidoError):
            self.moderate()
        self.assertNotIn("salida", self.log.scores)

    def test_configuration_rejects_an_empty_duplicate_or_unknown_order(self):
        base = {"LLM_PROVIDERS": ["gemini"], "PROMPT_FILE": "prompt.yaml"}
        for providers in ([], ["nvidia", "nvidia"], ["desconocido"]):
            with self.subTest(providers=providers), patch.object(AppConfig, "_leer_configuracion", return_value=base | {
                "OUTPUT_MODERATION_PROVIDERS": providers,
            }), self.assertRaises(ValueError):
                AppConfig(self.root / "config.toml")


if __name__ == "__main__":
    unittest.main()
