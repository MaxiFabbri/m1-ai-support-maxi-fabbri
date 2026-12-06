import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))

import runner
import summarize_evals
from metrics import cargar_metricas, generar_resumen


@contextmanager
def proyecto_temporal():
    directory = ROOT / "tests" / f"eval_reports_{uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        resolved = directory.resolve()
        if resolved.is_relative_to((ROOT / "tests").resolve()):
            shutil.rmtree(resolved)


def caso_y_metrica(number, category):
    timestamp = f"2026-12-06T12:00:{number * 10:02d}+00:00"
    case = {"id": f"EVAL-{number}", "texto": f"Consulta {category}",
            "categoria_esperada": category, "dificultad": "facil"}
    call = {"stage": "support", "provider": "nvidia", "model": "test-nvidia",
            "status": "received", "latency_s": 0.5, "cost_usd": 0.01,
            "prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
    metric = {"request_id": f"request-{number}", "timestamp": timestamp, "status": "success",
              "latency_s": 1, "cost_usd": 0.01, "prompt_tokens": 10,
              "completion_tokens": 5, "total_tokens": 15, "calls": [call]}
    return case, metric


class EvalReportTests(unittest.TestCase):
    def test_two_runs_use_one_file_with_embedded_metrics_metadata_and_missing_metrics(self):
        with proyecto_temporal() as directory:
            (directory / "data").mkdir()
            (directory / "evals").mkdir()
            prompt = directory / "prompt.yaml"
            prompt.write_text("nombre: soporte\nversion: v1\nplantilla: CONTENIDO_PRIVADO\n", encoding="utf-8")
            config = directory / "config.toml"
            config.write_text('PROMPT_FILE = "prompt.yaml"\nLLM_PROVIDERS = ["nvidia", "gemini"]\n', encoding="utf-8")
            (directory / ".env").write_text("GEMINI_MODEL_ID=dotenv-gemini\nOPENAI_API_KEY=CLAVE_PRIVADA\n", encoding="utf-8")
            data = [caso_y_metrica(i, category) for i, category in
                    enumerate(("billing", "technical", "account", "other"), 1)]
            dataset = directory / "evals" / "dataset.jsonl"
            dataset.write_text("".join(json.dumps(case) + "\n" for case, _ in data), encoding="utf-8")
            global_metrics = directory / "data" / "metrics.jsonl"
            global_metrics.write_text('{"request_id": "consulta_anterior"}\n', encoding="utf-8")
            output = directory / "evals" / "results" / "all_results.jsonl"
            second_run = False

            def fake_cli(command, **kwargs):
                case, metric = next(item for item in data if item[0]["texto"] == command[-1])
                if second_run and case["id"] == "EVAL-1":
                    raise subprocess.TimeoutExpired(command, kwargs["timeout"])
                metric = {**metric, "timestamp": datetime.now(timezone.utc).isoformat(),
                          "request_id": str(uuid4()), "cost_usd": 0.03,
                          "prompt_tokens": 15, "completion_tokens": 5, "total_tokens": 20,
                          "calls": [*metric["calls"], {
                              "stage": "input_moderation", "provider": "openai", "model": "guard",
                              "status": "received", "latency_s": 0.1, "cost_usd": 0.02,
                              "prompt_tokens": 5, "completion_tokens": 0, "total_tokens": 5,
                          }]}
                with global_metrics.open("a", encoding="utf-8") as source:
                    source.write(json.dumps(metric) + "\n")
                response = {"answer": "Respuesta", "confidence": 0.9,
                            "category": case["categoria_esperada"], "actions": []}
                return subprocess.CompletedProcess(command, 0, json.dumps(response), "")

            with (patch.object(runner, "PROJECT_DIR", directory),
                  patch.object(runner.subprocess, "run", side_effect=fake_cli) as fake_process,
                  patch.dict(os.environ, {"NVIDIA_MODEL_ID": "test-nvidia", "GEMINI_MODEL_ID": "env-gemini"}),
                  redirect_stdout(io.StringIO())):
                with patch.object(sys, "argv", ["runner", "--run-name", "prompt_v1"]):
                    self.assertEqual(runner.main(), 0)
                first_results = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
                first_id = first_results[0]["run_id"]
                self.assertEqual(len(first_results), 4)
                self.assertTrue(all(row["metrics"] is not None for row in first_results))
                second_run = True
                prompt.write_text("nombre: soporte\nversion: v2\n", encoding="utf-8")
                config.write_text('PROMPT_FILE = "prompt.yaml"\nLLM_PROVIDERS = ["gemini", "nvidia"]\n', encoding="utf-8")
                with patch.object(sys, "argv", ["runner", "--run-name", "prompt_v2 <script>alert('x')</script>"]):
                    self.assertEqual(runner.main(), 1)
                self.assertEqual(fake_process.call_count, 8)

            rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(rows[:4], first_results)
            self.assertEqual(len({(row["run_id"], row["id"]) for row in rows}), 8)
            self.assertEqual(rows[0]["run"]["prompt"], {"name": "soporte", "version": "v1"})
            self.assertEqual(rows[0]["run"]["model_order"], [
                {"provider": "nvidia", "model": "test-nvidia"},
                {"provider": "gemini", "model": "env-gemini"},
            ])
            self.assertEqual(rows[4]["run"]["model_order"][0]["provider"], "gemini")
            self.assertIsNone(rows[4]["metrics"])
            self.assertIsNotNone(rows[4]["error"])
            self.assertIn("metrics_error", rows[4])
            self.assertEqual(list(output.parent.iterdir()), [output])
            report_path = directory / "summary.json"
            with (patch.object(sys, "argv", ["summary", "--results", str(output), "--output", str(report_path)]),
                  redirect_stdout(io.StringIO())):
                self.assertEqual(summarize_evals.main(), 1)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["runs_count"], 2)
            self.assertEqual(report["runs"][first_id]["overall"]["accuracy"], 1)
            first_summary = report["runs"][first_id]["summary"]
            self.assertAlmostEqual(first_summary["cost_usd"], 0.12)
            self.assertAlmostEqual(first_summary["cost_per_correct_usd"], 0.03)
            self.assertAlmostEqual(report["runs"][first_id]["metrics"]["cost_per_correct_usd"], 0.01)
            self.assertEqual(first_summary["cost_scope"], "full_flow")
            self.assertEqual(first_summary["latency_scope"], "runner_end_to_end")
            self.assertEqual(first_summary["latency_s"]["mean"],
                             round(sum(row["latency_s"] for row in first_results) / 4, 6))
            self.assertEqual(first_summary["calls_count"], 8)
            self.assertEqual(first_summary["total_tokens"], 80)
            second = report["runs"][rows[4]["run_id"]]
            self.assertEqual(second["overall"]["accuracy"], 0.75)
            self.assertEqual(second["metrics_records"], 3)
            self.assertIsNone(second["metrics"]["cost_usd"])
            self.assertIsNone(second["summary"]["cost_per_correct_usd"])
            self.assertEqual(len(second["missing_metrics"]), 1)
            self.assertEqual(second["full_flow_metrics"]["queries"]["count"], 4)
            with (patch.object(sys, "argv", ["summary", "--results", str(output), "--run-id", first_id,
                                             "--output", str(report_path)]), redirect_stdout(io.StringIO())):
                self.assertEqual(summarize_evals.main(), 0)
            self.assertEqual(json.loads(report_path.read_text(encoding="utf-8"))["metadata"]["run_id"], first_id)
            metrics = generar_resumen(cargar_metricas(output, first_id))
            self.assertEqual(metrics["queries"]["count"], 4)
            original_data = output.read_bytes()
            with (patch.object(sys, "argv", ["summary", "--results", str(output)]), redirect_stdout(io.StringIO())):
                self.assertEqual(summarize_evals.main(), 1)
            html = (output.parent / "all_results_report.html").read_text(encoding="utf-8")
            for label in ("Aciertos", "USD por acierto", "Latencia media s", "P95 s", "Orden de modelos configurado",
                          "prompt_v1", "prompt_v2", "Costo incompleto", "0.03000000"):
                self.assertIn(label, html)
            self.assertNotIn("<script>", html)
            self.assertIn("&lt;script&gt;", html)
            self.assertEqual(output.read_bytes(), original_data)
            for secret in ("CONTENIDO_PRIVADO", "CLAVE_PRIVADA", "plantilla", "LLM_PROVIDERS"):
                self.assertNotIn(secret, output.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
