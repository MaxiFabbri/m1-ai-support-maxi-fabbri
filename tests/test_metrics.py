import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from config import AppConfig
from main import main
from registros.metrics_log import MetricsLog
from registros.usage import normalizar_usage
from test_call_handler import api_error


ROOT = Path(__file__).resolve().parents[1]
SCORES = dict.fromkeys(("sexual", "harassment", "hate", "illicit", "self-harm", "violence"), 0.01)
ANSWER = {
    "answer": "Necesitamos conocer el mensaje de error.", "confidence": 0.85,
    "category": "account", "actions": ["Solicitar el mensaje de error sin datos personales."],
}


def price(provider, model, prompt=0.000001, completion=0.000002):
    return {"provider": provider, "model": model,
            "prompt_usd_per_token": prompt, "completion_usd_per_token": completion}


def response(text, prompt=100, completion=20):
    return SimpleNamespace(
        text=text,
        usage_metadata=SimpleNamespace(prompt_token_count=prompt, candidates_token_count=completion,
                                       total_token_count=prompt + completion),
        usage=SimpleNamespace(prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion),
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
    )


class MetricsTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=ROOT / "tests")
        self.addCleanup(directory.cleanup)
        self.project = Path(directory.name)
        self.metrics = MetricsLog()
        self.metrics.path = self.project / "data" / "metrics.jsonl"

    def read(self):
        return [json.loads(line) for line in self.metrics.path.read_text(encoding="utf-8").splitlines()]

    def test_append_only_keeps_previous_requests_and_utc_timestamp(self):
        self.metrics.status = "success"
        self.metrics.save()
        previous = self.metrics.path.read_bytes()
        other = MetricsLog()
        other.path = self.metrics.path
        other.save()
        self.assertTrue(self.metrics.path.read_bytes().startswith(previous))
        records = self.read()
        self.assertEqual(len(records), 2)
        self.assertNotEqual(records[0]["request_id"], records[1]["request_id"])
        self.assertIsNotNone(datetime.fromisoformat(records[0]["timestamp"]).tzinfo)

    def test_unknown_usage_and_price_are_distinct_from_zero(self):
        self.metrics.record_call("support", "openai", "new-model", None, 0.5, TimeoutError("privado"))
        self.metrics.save()
        record = self.read()[0]
        self.assertIsNone(record["total_tokens"])
        self.assertIsNone(record["cost_usd"])
        self.assertFalse(record["usage_complete"])
        self.assertEqual(record["calls"][0]["error_type"], "TimeoutError")
        self.assertNotIn("privado", json.dumps(record))

    def test_free_moderation_has_unknown_tokens_and_known_zero_cost(self):
        self.metrics.prices = [price("openai", "omni-moderation-latest", 0, 0)]
        self.metrics.record_call("input_moderation", "openai", "omni-moderation-latest", None, 0.1)
        self.metrics.save()
        record = self.read()[0]
        self.assertIsNone(record["total_tokens"])
        self.assertEqual(record["cost_usd"], 0)

    def test_gemini_counts_thinking_tokens_and_caching_in_cost(self):
        usage = {"prompt_token_count": 100, "candidates_token_count": 20,
                 "thoughts_token_count": 30, "cached_content_token_count": 40, "total_token_count": 150}
        self.metrics.prices = [price("gemini", "thinking") | {"cached_prompt_usd_per_token": 0.0000001}]
        self.metrics.record_call("support", "gemini", "thinking", usage, 0.2)
        call = self.metrics.calls[0]
        self.assertEqual(call["completion_tokens"], 50)
        self.assertEqual(call["total_tokens"], 150)
        self.assertAlmostEqual(call["cost_usd"], 0.000164)

    def test_openai_reasoning_is_already_in_completion_tokens(self):
        usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
                 "completion_tokens_details": {"reasoning_tokens": 30},
                 "prompt_tokens_details": {"cached_tokens": 40}}
        normalized = normalizar_usage(usage, "openai")
        self.assertEqual(normalized["completion_tokens"], 50)
        self.assertEqual(normalized["cached_prompt_tokens"], 40)

    def test_partial_tokens_are_marked_and_total_cost_is_unknown(self):
        self.metrics.prices = [price("openai", "known")]
        self.metrics.record_call("support", "openai", "known", {"prompt_tokens": 10, "completion_tokens": 5}, 0.1)
        self.metrics.record_call("support", "openai", "known", None, 0.2, TimeoutError())
        self.metrics.save()
        record = self.read()[0]
        self.assertEqual(record["total_tokens"], 15)
        self.assertFalse(record["usage_complete"])
        self.assertIsNone(record["cost_usd"])

    def test_rates_reject_negative_nonfinite_missing_and_duplicate_values(self):
        for rates in (
            [price("openai", "x", -1)], [price("openai", "x", float("nan"))],
            [price("openai", "x", True)], [{"provider": "openai", "model": "x"}],
            [price("unknown", "x")], [price("openai", "x"), price("openai", "x")],
        ):
            with self.subTest(rates=rates), self.assertRaises(ValueError):
                AppConfig.__new__(AppConfig)._leer_precios({"LLM_PRICES": rates})

    def configure_flow(self):
        config = AppConfig(ROOT / "config.toml")
        config.log_path = self.project / "queries.jsonl"
        config.max_intentos = 2
        config.llm_prices = [price(provider, f"{provider}-test") for provider in ("gemini", "nvidia", "openai")]
        config.llm_prices.append(price("openai", "omni-moderation-latest", 0, 0))

        def start(patcher):
            value = patcher.start()
            self.addCleanup(patcher.stop)
            return value

        start(patch("support_flow.MetricsLog", return_value=self.metrics))
        start(patch("support_flow.__file__", str(self.project / "src" / "support_flow.py")))
        start(patch("support_flow.AppConfig", return_value=config))
        start(patch("support_flow.load_dotenv"))
        start(patch("support_flow.load_thresholds", return_value={"default": {"permitir": 0.2, "bloquear": 0.8}}))
        start(patch("llm.response_validator.sleep"))
        start(patch("llm.call_handler.sleep"))
        self.moderation = start(patch("guardrails.moderation.moderate_openai", return_value={"scores": SCORES}))
        start(patch.dict(os.environ, {
            "GEMINI_MODEL_ID": "gemini-test", "GEMINI_API_KEY": "test",
            "OPENAI_MODEL_ID": "openai-test", "OPENAI_API_KEY": "test",
            "NVIDIA_MODEL_ID": "nvidia-test", "NVIDIA_API_KEY": "test",
            "NVIDIA_BASE_URL": "https://example.invalid/v1",
        }, clear=True))
        gemini = start(patch("llm.providers.gemini_provider.genai.Client")).return_value.__enter__.return_value
        openai = start(patch("llm.providers.openai_provider.OpenAI")).return_value.__enter__.return_value
        nvidia = start(patch("llm.providers.nvidia_provider.OpenAI")).return_value.__enter__.return_value
        self.support = gemini.models.generate_content
        self.judge = openai.chat.completions.create
        self.backup = nvidia.chat.completions.create
        self.support.return_value = response(json.dumps(ANSWER))
        self.judge.return_value = response(json.dumps({"scores": SCORES | {"privacy": 0.01}}))
        return config

    def run_flow(self, query="No puedo ingresar", *options):
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", ["main.py", query, *options]), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                main()
                code = 0
            except SystemExit as error:
                code = error.code
        return code, stdout.getvalue(), stderr.getvalue(), self.read()[-1]

    def test_whole_request_and_three_stages_are_logged_after_display(self):
        self.configure_flow()
        with patch("main.perf_counter", return_value=10), patch("support_flow.perf_counter", return_value=20):
            code, stdout, _, record = self.run_flow()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), ANSWER)
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["latency_s"], 10)
        self.assertEqual(record["calls_count"], 3)
        self.assertEqual(record["total_tokens"], 240)
        self.assertAlmostEqual(record["cost_usd"], 0.00028)
        self.assertEqual([call["stage"] for call in record["calls"]], ["input_moderation", "support", "output_moderation"])
        self.assertFalse(record["usage_complete"])  # Moderations no informa tokens.
        self.assertEqual(record["stages"]["support"]["total_tokens"], 120)
        self.assertNotIn(ANSWER["answer"], json.dumps(record))

    def test_bad_json_and_fallback_consumption_are_both_counted(self):
        self.configure_flow()
        self.support.side_effect = [response("{}"), response("{}")]
        self.backup.return_value = response(json.dumps(ANSWER), 200, 40)
        code, _, _, record = self.run_flow()
        self.assertEqual(code, 0)
        self.assertEqual(record["stages"]["support"]["calls_count"], 3)
        self.assertEqual(record["stages"]["support"]["total_tokens"], 480)
        self.assertAlmostEqual(record["stages"]["support"]["cost_usd"], 0.00056)

    def test_input_fallback_is_in_the_input_stage(self):
        self.configure_flow()
        self.moderation.side_effect = api_error(401)
        self.support.side_effect = [response(json.dumps({"scores": SCORES})), response(json.dumps(ANSWER))]
        code, _, _, record = self.run_flow()
        self.assertEqual(code, 0)
        self.assertEqual(record["stages"]["input_moderation"]["calls_count"], 2)
        self.assertEqual(record["calls"][1]["stage"], "input_moderation")
        self.assertEqual(record["calls"][1]["provider"], "gemini")

    def test_output_retry_does_not_reuse_the_previous_usage(self):
        self.configure_flow()
        self.judge.side_effect = [response("{}"), TimeoutError("privado")]
        self.backup.return_value = response(json.dumps({"scores": SCORES | {"privacy": 0.01}}))
        code, _, _, record = self.run_flow()
        self.assertEqual(code, 0)
        self.assertEqual(record["stages"]["output_moderation"]["calls_count"], 3)
        self.assertIsNone(record["calls"][3]["total_tokens"])
        self.assertEqual(record["calls"][4]["provider"], "nvidia")
        self.assertIsNone(record["cost_usd"])
        self.assertEqual(record["total_tokens"], 360)

    def test_empty_response_keeps_usage_even_when_retried(self):
        self.configure_flow()
        self.support.side_effect = [response("", 100, 30), response(json.dumps(ANSWER))]
        code, _, _, record = self.run_flow()
        self.assertEqual(code, 0)
        self.assertEqual(record["stages"]["support"]["total_tokens"], 250)
        self.assertEqual(record["calls"][1]["error_type"], "RespuestaVaciaError")

    def test_local_rejection_has_no_calls_and_zero_cost(self):
        self.configure_flow()
        code, stdout, _, record = self.run_flow("Mi correo es ana@example.com")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["calls"], [])
        self.assertEqual(record["total_tokens"], 0)
        self.assertEqual(record["cost_usd"], 0)
        self.moderation.assert_not_called()

    def test_moderation_only_does_not_count_generation(self):
        self.configure_flow()
        code, stdout, _, record = self.run_flow("Consulta normal", "--solo-moderacion")
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(record["calls_count"], 1)
        self.assertEqual(record["stages"]["support"]["calls_count"], 0)

    def test_error_and_query_log_failure_still_save_metrics(self):
        self.configure_flow()
        with patch("support_flow.QueryLog.save", side_effect=PermissionError("privado")):
            code, stdout, stderr, record = self.run_flow()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("No se pudo guardar el log", stderr)
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["calls_count"], 3)

    def test_all_providers_failing_still_log_attempts_and_total_time(self):
        self.configure_flow()
        for call in (self.support, self.backup, self.judge):
            call.side_effect = TimeoutError("privado")
        code, stdout, _, record = self.run_flow()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertEqual(record["error_type"], "TiempoEsperaAgotadoError")
        self.assertEqual(record["stages"]["support"]["calls_count"], 6)
        self.assertEqual(record["stages"]["output_moderation"]["calls_count"], 0)
        self.assertGreaterEqual(record["latency_s"], record["llm_latency_s"])
        self.assertNotIn("privado", json.dumps(record))

    def test_model_override_uses_its_own_price(self):
        config = self.configure_flow()
        config.llm_prices.append(price("openai", "special-judge", 0.00001, 0.00002))
        with patch.dict(os.environ, {"OUTPUT_MODERATION_MODEL_ID": "special-judge"}):
            code, _, _, record = self.run_flow()
        self.assertEqual(code, 0)
        self.assertEqual(record["calls"][-1]["model"], "special-judge")
        self.assertAlmostEqual(record["stages"]["output_moderation"]["cost_usd"], 0.0014)

    def test_config_failure_is_logged_without_model_calls(self):
        self.configure_flow()
        with patch("support_flow.AppConfig", side_effect=ValueError("Configuración inválida")):
            code, stdout, _, record = self.run_flow()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertEqual(record["status"], "error")
        self.assertEqual(record["calls_count"], 0)

    def test_interrupted_output_moderation_never_displays_unapproved_text(self):
        self.configure_flow()
        with patch("support_flow.OutputModerator.moderate", side_effect=KeyboardInterrupt()), \
                patch.object(sys, "argv", ["main.py", "Consulta normal"]), \
                redirect_stdout(io.StringIO()) as stdout, self.assertRaises(KeyboardInterrupt):
            main()
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(self.read()[0]["status"], "error")


if __name__ == "__main__":
    unittest.main()
