import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from cli import SupportCLI
from config import AppConfig
from llm.prompt_builder import PromptBuilder
from main import main as support_main
from support_flow import SupportFlow
import runner
import summarize_evals


class PromptSelectionTests(unittest.TestCase):
    def setUp(self):
        self.project = ROOT / "tests" / f"prompt_selection_{uuid4().hex}"
        self.project.mkdir()
        self.addCleanup(self.cleanup_project)
        for name in ("prompts", "data", "evals"):
            (self.project / name).mkdir()
        self.config = self.project / "config.toml"
        self.config.write_text('LLM_PROVIDERS = ["nvidia", "gemini"]\n'
                               'PROMPT_FILE = "prompts/support_prompt_v1.yaml"\n', encoding="utf-8")
        for version in ("v1", "v2"):
            (self.project / "prompts" / f"support_prompt_{version}.yaml").write_text(
                f'nombre: soporte\nversion: {version}\nplantilla: "{version}: {{consulta}}"\n'
                'parameters:\n  temperature: 0.2\n  top_p: 0.85\n  max_output_tokens: 50\n', encoding="utf-8")

    def cleanup_project(self):
        resolved = self.project.resolve()
        if resolved.is_relative_to((ROOT / "tests").resolve()):
            shutil.rmtree(resolved)

    def test_main_uses_config_default_or_cli_override_without_changing_config(self):
        original_config = self.config.read_bytes()
        for version, options in (("v1", []), ("v2", ["--prompt", "prompts/support_prompt_v2.yaml"])):
            with self.subTest(version=version):
                flow = SupportFlow()
                flow.project_dir = self.project

                def inspect_prompt():
                    builder = PromptBuilder(flow.consulta, flow.config.prompt_path)
                    self.assertEqual(builder.version, version)
                    self.assertIn(f"{version}:", builder.build_prompt())
                    self.assertEqual(flow.config.model_order.providers, ["nvidia", "gemini"])

                with (patch("main.SupportFlow", return_value=flow),
                      patch("support_flow.load_dotenv"), patch("support_flow.load_thresholds", return_value={}),
                      patch.object(flow, "guardrail_entrada"), patch.object(flow, "guardrail_salida"),
                      patch.object(flow, "consultar_modelo", side_effect=inspect_prompt) as consult,
                      patch.object(flow, "finalizar"),
                      patch.object(sys, "argv", ["main", *options, "--", "No puedo ingresar."])):
                    support_main()
                    consult.assert_called_once()
        absolute = (self.project / "prompts" / "support_prompt_v2.yaml").resolve()
        self.assertEqual(AppConfig(self.config, prompt_path=absolute).prompt_path, absolute)
        with self.assertRaises(ValueError):
            AppConfig(self.config, prompt_path=Path("no_existe.yaml"))
        self.assertEqual(self.config.read_bytes(), original_config)

    def test_runner_forwards_both_prompts_and_saves_two_runs_in_the_same_report(self):
        dataset = self.project / "evals" / "dataset.jsonl"
        cases = [{"id": f"EVAL-{i}", "texto": f"Consulta {category}", "categoria_esperada": category,
                  "dificultad": "facil"}
                 for i, category in enumerate(("billing", "technical", "account", "other"), 1)]
        dataset.write_text("".join(json.dumps(case) + "\n" for case in cases), encoding="utf-8")
        original_config = self.config.read_bytes()
        observed_versions = []

        def fake_cli(command, **kwargs):
            arguments = SupportCLI().parser.parse_args(command[2:])
            config = AppConfig(self.config, prompt_path=arguments.prompt)
            builder = PromptBuilder(arguments.consulta, config.prompt_path)
            observed_versions.append(builder.version)
            case = next(case for case in cases if case["texto"] == arguments.consulta)
            metric = {"request_id": str(uuid4()), "timestamp": datetime.now(timezone.utc).isoformat(),
                      "status": "success", "latency_s": 1, "cost_usd": 0.01,
                      "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15,
                      "calls": [{"stage": "support", "provider": "nvidia", "model": "test-nvidia",
                                 "status": "received", "latency_s": 0.5, "cost_usd": 0.01,
                                 "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}]}
            with (self.project / "data" / "metrics.jsonl").open("a", encoding="utf-8") as target:
                target.write(json.dumps(metric) + "\n")
            response = {"answer": "Respuesta", "category": case["categoria_esperada"],
                        "confidence": 0.9, "actions": []}
            return subprocess.CompletedProcess(command, 0, json.dumps(response), "")

        with (patch.object(runner, "PROJECT_DIR", self.project),
              patch.object(runner.subprocess, "run", side_effect=fake_cli) as process,
              patch.dict(os.environ, {"NVIDIA_MODEL_ID": "test-nvidia", "GEMINI_MODEL_ID": "test-gemini"}),
              redirect_stdout(io.StringIO())):
            with patch.object(sys, "argv", ["runner", "--prompt", "prompts/support_prompt_v1.yaml",
                                             "--prompt", "prompts/support_prompt_v2.yaml", "--run-name", "comparacion"]):
                self.assertEqual(runner.main(), 0)
            self.assertEqual(process.call_count, 8)
            self.assertEqual(observed_versions, ["v1"] * 4 + ["v2"] * 4)
            output = self.project / "evals" / "results" / "all_results.jsonl"
            original_results = output.read_bytes()
            rows = summarize_evals.cargar_resultados(output)
            self.assertEqual(len({row["run_id"] for row in rows}), 2)
            self.assertEqual(len({(row["run_id"], row["id"]) for row in rows}), 8)
            self.assertEqual([row["run"]["prompt"]["version"] for row in rows], observed_versions)
            self.assertEqual(len({row["run"]["dataset"]["sha256"] for row in rows}), 1)
            self.assertTrue(all(row["metrics"] is not None for row in rows))
            self.assertEqual(rows[0]["run"]["model_order"], [
                {"provider": "nvidia", "model": "test-nvidia"}, {"provider": "gemini", "model": "test-gemini"}])
            self.assertEqual(summarize_evals.main(["--results", str(output)]), 0)
            report = (output.parent / "all_results_report.html").read_text(encoding="utf-8")
            self.assertIn("Comparación de corridas (2)", report)
            self.assertIn("soporte / v1", report)
            self.assertIn("soporte / v2", report)
            process.reset_mock()
            with (patch.object(sys, "argv", ["runner", "--prompt", "prompts/support_prompt_v1.yaml",
                                              "--prompt", "no_existe.yaml"]), redirect_stderr(io.StringIO())):
                with self.assertRaises(SystemExit) as error:
                    runner.main()
                self.assertEqual(error.exception.code, 2)
                process.assert_not_called()
            self.assertEqual(output.read_bytes(), original_results)
        self.assertEqual(self.config.read_bytes(), original_config)


if __name__ == "__main__":
    unittest.main()
