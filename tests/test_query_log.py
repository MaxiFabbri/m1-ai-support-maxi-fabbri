import io
import json
import os
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from main import main
from config import AppConfig
from registros.query_log import QueryLog
from llm.support_response import SupportResponse
from test_call_handler import api_error


INPUT_SCORES = dict.fromkeys(("sexual", "harassment", "hate", "illicit", "self-harm", "violence"), 0.01)
OUTPUT_SCORES = INPUT_SCORES | {"privacy": 0.01}
RESPONSE = {
    "answer": "Necesitamos conocer el mensaje de error.", "confidence": 0.85,
    "category": "account", "actions": ["Solicitar el mensaje de error sin datos personales."],
}
THRESHOLDS = {"default": {"permitir": 0.2, "bloquear": 0.8}, "privacy": {"permitir": 0.1, "bloquear": 0.6}}


class QueryLogFileTests(unittest.TestCase):
    def test_jsonl_preserves_original_question_unicode_and_multiline_content(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            path = Path(directory) / "logs" / "queries.jsonl"
            question = "Mi correo es ana@example.com.\n¿Dónde está mi factura?"
            record = QueryLog(question, path)
            record.action = "Block"
            record.reject(RuntimeError("Texto privado que no se guarda"))
            record.save()
            lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        data = json.loads(lines[0])
        self.assertEqual(data["pregunta"], question)
        self.assertEqual(data["accion"], "Block")
        self.assertIsNone(data["respuesta"])
        self.assertNotIn("scores_moderacion", data)
        self.assertNotIn("confidence", data)
        self.assertNotIn("actions", data)
        self.assertNotIn("Texto privado", lines[0])
        self.assertIsNotNone(datetime.fromisoformat(data["fecha"]).tzinfo)

    def test_concurrent_queries_append_complete_lines_without_overwriting(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory:
            path = Path(directory) / "queries.jsonl"

            def write(index):
                record = QueryLog(f"Consulta {index}", path)
                record.approve(SupportResponse.model_validate(RESPONSE))
                record.save()

            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(write, range(12)))
            records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(len(records), 12)
        self.assertEqual({record["pregunta"] for record in records}, {f"Consulta {index}" for index in range(12)})


class QueryLoggingFlowTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(self.directory.cleanup)
        self.project = Path(self.directory.name)
        self.log_path = self.project / "logs" / "test_queries.jsonl"
        self.root = Path(__file__).resolve().parents[1]
        (self.project / "config.toml").write_text(
            'LLM_PROVIDERS = ["gemini", "nvidia", "openai"]\nPROMPT_FILE = "prompt.yaml"\n'
            'OUTPUT_MODERATION_PROVIDERS = ["nvidia"]\n'
            'OUTPUT_MODERATION_PROMPT_FILE = "output_prompt.yaml"\nMAX_INTENTOS = 2\n'
            'INPUT_MODERATION_PROMPT_FILE = "input_prompt.yaml"\n'
            'LOG_FILE = "logs/test_queries.jsonl"\n', encoding="utf-8"
        )
        active_prompt = AppConfig(self.root / "config.toml").prompt_path
        for target, source in (
            ("prompt.yaml", active_prompt),
            ("output_prompt.yaml", self.root / "prompts" / "output_moderation.yaml"),
            ("input_prompt.yaml", self.root / "prompts" / "input_moderation.yaml"),
        ):
            (self.project / target).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")

        def start(patcher):
            value = patcher.start()
            self.addCleanup(patcher.stop)
            return value

        start(patch("support_flow.__file__", str(self.project / "src" / "support_flow.py")))
        start(patch("support_flow.load_dotenv"))
        start(patch("support_flow.MetricsLog.save"))
        start(patch.dict(os.environ, {"OUTPUT_MODERATION_MODEL_ID": "judge-model"}))
        start(patch("support_flow.load_thresholds", return_value=THRESHOLDS))
        start(patch("llm.response_validator.sleep"))
        start(patch("llm.call_handler.sleep"))
        self.fallback = start(patch("guardrails.input_moderation.Router")).return_value
        self.api = start(patch("guardrails.moderation.moderate_openai"))
        self.router = start(patch("support_flow.Router")).return_value
        self.judge_factory = start(patch("guardrails.output_moderation.Router"))
        self.judge = self.judge_factory.return_value
        self.router.primary = "gemini"
        self.router.provider_order = ["gemini"]
        self.router.adapters = {"gemini": SimpleNamespace(model="support-model")}
        usage = Mock()
        usage.model_dump_json.return_value = '{"total_tokens": 12}'
        self.router.obtener_usage.return_value = usage
        self.reset_responses()

    def reset_responses(self):
        for call in (self.api, self.router.ask, self.judge.ask, self.fallback.ask):
            call.reset_mock()
            call.side_effect = None
        self.api.return_value = {"scores": INPUT_SCORES}
        self.router.ask.return_value = json.dumps(RESPONSE)
        self.judge.ask.return_value = json.dumps({"scores": OUTPUT_SCORES})
        self.fallback.ask.return_value = json.dumps({"scores": INPUT_SCORES})

    def run_query(self, question="Consulta normal", *options):
        stdout, stderr = io.StringIO(), io.StringIO()
        code = 0
        with patch.object(sys, "argv", ["main.py", question, *options]), redirect_stdout(stdout), redirect_stderr(stderr):
            try:
                main()
            except SystemExit as error:
                code = error.code
        return code, stdout.getvalue(), stderr.getvalue()

    def records(self):
        return [json.loads(line) for line in self.log_path.read_text(encoding="utf-8").splitlines()]

    def test_approved_query_logs_question_response_actions_and_scores(self):
        code, stdout, _ = self.run_query("¿Dónde encuentro la ayuda?")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), RESPONSE)
        self.assertEqual(len(self.records()), 1)
        record = self.records()[0]
        self.assertEqual(record["pregunta"], "¿Dónde encuentro la ayuda?")
        self.assertEqual(record["accion"], "Allow")
        self.assertEqual(record["respuesta"], RESPONSE["answer"])
        self.assertEqual(record["categoria"], "account")
        self.assertIsNone(record["causa_rechazo"])
        self.assertEqual(record["confidence"], RESPONSE["confidence"])
        self.assertEqual(record["actions"], RESPONSE["actions"])
        self.assertEqual(record["scores_moderacion"], {"entrada": INPUT_SCORES, "salida": OUTPUT_SCORES})
        self.assertNotIn("confianza", record)
        self.assertEqual(record["acciones_moderacion"], {"entrada": "Allow", "salida": "Allow"})

    def test_each_rejection_stage_writes_one_record_with_the_correct_action(self):
        cases = (
            ("sanitizacion_entrada", "Block"),
            ("moderacion_entrada", "Flag"),
            ("falla_modelo", "Error"),
            ("sanitizacion_salida", "Block"),
            ("moderacion_salida", "Block"),
        )
        for index, (cause, action) in enumerate(cases):
            self.reset_responses()
            question = "Consulta normal"
            if cause == "sanitizacion_entrada":
                question = "Mi correo es ana@example.com"
            elif cause == "moderacion_entrada":
                self.api.return_value = {"scores": INPUT_SCORES | {"hate": 0.4}}
            elif cause == "falla_modelo":
                self.router.ask.side_effect = TimeoutError("Detalle privado que no se registra")
            elif cause == "sanitizacion_salida":
                self.router.ask.return_value = json.dumps(RESPONSE | {"answer": "El correo es ana@example.com"})
            else:
                self.judge.ask.return_value = json.dumps({"scores": OUTPUT_SCORES | {"privacy": 0.95}})
            with self.subTest(cause=cause):
                code, stdout, _ = self.run_query(question)
                self.assertEqual(code, 2)
                self.assertEqual(stdout, "")
                records = self.records()
                self.assertEqual(len(records), index + 1)
                record = records[-1]
                self.assertEqual(record["pregunta"], question)
                self.assertEqual(record["accion"], action)
                self.assertEqual(record["causa_rechazo"], cause)
                self.assertIsNone(record["respuesta"])
                self.assertNotIn("confidence", record)
                self.assertNotIn("actions", record)
                if cause == "sanitizacion_entrada":
                    self.assertNotIn("scores_moderacion", record)
                self.assertNotIn("Detalle privado", json.dumps(record))

    def test_invalid_model_or_judge_contracts_log_the_failing_stage(self):
        for index, cause in enumerate(("falla_modelo", "moderacion_salida")):
            self.reset_responses()
            target = self.router.ask if cause == "falla_modelo" else self.judge.ask
            target.return_value = "No es JSON"
            with self.subTest(cause=cause):
                code, stdout, _ = self.run_query()
                self.assertEqual(code, 2)
                self.assertEqual(stdout, "")
                self.assertEqual(target.call_count, 2)
                self.assertEqual(len(self.records()), index + 1)
                self.assertEqual(self.records()[-1]["causa_rechazo"], cause)
                self.assertEqual(self.records()[-1]["tipo_error"], "ContratoInvalidoError")

    def test_retry_then_success_produces_only_one_log_entry(self):
        self.router.ask.side_effect = ["No es JSON", json.dumps(RESPONSE)]
        code, _, _ = self.run_query()
        self.assertEqual(code, 0)
        self.assertEqual(self.router.ask.call_count, 2)
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.records()[0]["accion"], "Allow")

    def test_moderation_api_failure_logs_its_stage_without_raw_exception_details(self):
        self.api.side_effect = RuntimeError("Mensaje privado del servicio")
        code, stdout, _ = self.run_query()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        record = self.records()[0]
        self.assertEqual(record["causa_rechazo"], "moderacion_entrada")
        self.assertEqual(record["accion"], "Error")
        self.assertNotIn("scores_moderacion", record)
        self.assertNotIn("Mensaje privado", json.dumps(record))

    def test_empty_question_is_logged_to_the_configured_path(self):
        code, _, _ = self.run_query("  ")
        self.assertEqual(code, 2)
        self.assertEqual(self.records()[0]["pregunta"], "  ")
        self.assertEqual(self.records()[0]["causa_rechazo"], "sanitizacion_entrada")

    def test_input_fallback_is_logged_without_exposing_the_original_error(self):
        self.api.side_effect = TimeoutError("Detalle privado del proveedor")
        code, stdout, _ = self.run_query()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), RESPONSE)
        self.assertEqual(self.api.call_count, 2)
        self.fallback.ask.assert_called_once()
        record = self.records()[0]
        self.assertEqual(record["moderacion_entrada_alternativa"], {
            "proveedor": "gemini", "tipo_error_principal": "TiempoEsperaAgotadoError",
        })
        self.assertEqual(record["scores_moderacion"]["entrada"], INPUT_SCORES)
        self.assertNotIn("Detalle privado", json.dumps(record))

    def test_support_fallback_logs_each_provider_and_keeps_output_moderation(self):
        self.router.provider_order = ["gemini", "nvidia"]
        self.router.adapters["nvidia"] = SimpleNamespace(model="alternative-model")
        self.router.seleccionar_proveedor.side_effect = lambda provider: setattr(self.router, "primary", provider)

        def ask(messages, parameters):
            if self.router.primary == "gemini":
                raise api_error(401)
            return json.dumps(RESPONSE)

        self.router.ask.side_effect = ask
        code, stdout, _ = self.run_query()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), RESPONSE)
        self.assertEqual(self.router.ask.call_count, 2)
        self.judge.ask.assert_called_once()
        record = self.records()[0]
        self.assertEqual(record["modelos_soporte"], [
            {"proveedor": "gemini", "modelo": "support-model", "tipo_error": "CredencialesInvalidasError"},
            {"proveedor": "nvidia", "modelo": "alternative-model", "tipo_error": None},
        ])
        self.assertEqual(record["acciones_moderacion"]["salida"], "Allow")
        self.assertNotIn("Detalle privado", json.dumps(record))

    def configure_output_fallback(self):
        config_path = self.project / "config.toml"
        source = config_path.read_text(encoding="utf-8")
        source = source.replace('OUTPUT_MODERATION_PROVIDERS = ["nvidia"]', 'OUTPUT_MODERATION_PROVIDERS = ["nvidia", "openai"]')
        config_path.write_text(source, encoding="utf-8")
        alternative = Mock()
        alternative.ask.return_value = json.dumps({"scores": OUTPUT_SCORES})
        self.judge_factory.side_effect = [self.judge, alternative]
        return alternative

    def test_output_fallback_is_logged_and_does_not_regenerate_the_support_answer(self):
        alternative = self.configure_output_fallback()
        self.judge.ask.side_effect = api_error(401)
        with patch.dict(os.environ, {"OPENAI_MODEL_ID": "backup-judge"}):
            code, stdout, _ = self.run_query()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(stdout), RESPONSE)
        self.router.ask.assert_called_once()
        self.judge.ask.assert_called_once()
        alternative.ask.assert_called_once()
        record = self.records()[0]
        self.assertEqual(record["modelos_moderacion_salida"], [
            {"proveedor": "nvidia", "modelo": "judge-model", "tipo_error": "CredencialesInvalidasError"},
            {"proveedor": "openai", "modelo": "backup-judge", "tipo_error": None},
        ])
        self.assertEqual(record["acciones_moderacion"]["salida"], "Allow")
        self.assertEqual(record["scores_moderacion"]["salida"], OUTPUT_SCORES)
        self.assertNotIn("Detalle privado", json.dumps(record))

    def test_output_moderators_failing_never_display_the_generated_answer(self):
        alternative = self.configure_output_fallback()
        self.judge.ask.side_effect = api_error(401)
        alternative.ask.side_effect = api_error(503)
        with patch.dict(os.environ, {"OPENAI_MODEL_ID": "backup-judge"}):
            code, stdout, stderr = self.run_query()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertEqual(json.loads(stderr)["error"]["status_code"], 503)
        self.judge.ask.assert_called_once()
        self.assertEqual(alternative.ask.call_count, 2)
        record = self.records()[0]
        self.assertIsNone(record["respuesta"])
        self.assertNotIn("salida", record["scores_moderacion"])
        self.assertEqual(record["causa_rechazo"], "moderacion_salida")
        self.assertEqual(record["tipo_error"], "ProveedorNoDisponibleError")
        self.assertEqual(len(record["modelos_moderacion_salida"]), 2)

    def test_moderation_only_run_is_logged_without_a_model_response(self):
        code, stdout, _ = self.run_query("Consulta normal", "--solo-moderacion")
        self.assertEqual(code, 0)
        self.assertEqual(stdout, "")
        record = self.records()[0]
        self.assertTrue(record["solo_moderacion"])
        self.assertEqual(record["accion"], "Allow")
        self.assertIsNone(record["respuesta"])
        self.assertIsNone(record["causa_rechazo"])
        self.router.ask.assert_not_called()

    def test_log_failure_is_reported_and_no_response_is_displayed(self):
        with patch.object(QueryLog, "save", side_effect=PermissionError("Sin permisos")):
            code, stdout, stderr = self.run_query()
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("No se pudo guardar el log", stderr)


if __name__ == "__main__":
    unittest.main()
