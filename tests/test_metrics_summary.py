import sys
import unittest
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "evals"))

from registros.metrics_log import MetricsLog
from metrics import cargar_metricas, generar_resumen


@contextmanager
def directorio_temporal():
    # mkdir hereda los permisos del proyecto en Windows.
    directory = ROOT / "tests" / f"metrics_summary_{uuid4().hex}"
    directory.mkdir()
    try:
        yield directory
    finally:
        for path in directory.iterdir():
            path.unlink()
        directory.rmdir()


class MetricsSummaryTests(unittest.TestCase):
    def test_saved_queries_include_retries_without_double_counting(self):
        with directorio_temporal() as directory:
            path = Path(directory) / "metrics.jsonl"
            for status, latency in (("success", 2.0), ("error", 4.0)):
                metrics = MetricsLog()
                metrics.path = path
                metrics.status = status
                metrics.latency_s = latency
                metrics.prices = [{"provider": "openai", "model": "test",
                                   "prompt_usd_per_token": 0.001, "completion_usd_per_token": 0.002}]
                metrics.record_call("support", "openai", "test",
                                    {"prompt_tokens": 10, "completion_tokens": 5}, 0.5)
                metrics.record_call("support", "openai", "test",
                                    {"prompt_tokens": 10, "completion_tokens": 5}, 0.5)
                metrics.save()
            report = generar_resumen(cargar_metricas(path))
        queries = report["queries"]
        self.assertEqual(queries["count"], 2)
        self.assertEqual(queries["statuses"], {"success": 1, "error": 1})
        self.assertEqual(queries["latency_s"]["mean"], 3)
        self.assertEqual(queries["latency_s"]["p95"], 4)
        self.assertEqual(queries["total_tokens"], 60)
        self.assertAlmostEqual(queries["cost_usd"], 0.08)
        self.assertEqual(report["by_stage"]["support"]["count"], 4)
        self.assertEqual(report["by_model"][0]["count"], 4)

    def test_partial_costs_do_not_treat_unknown_as_free(self):
        with directorio_temporal() as directory:
            path = Path(directory) / "metrics.jsonl"
            metrics = MetricsLog()
            metrics.path = path
            metrics.status = "error"
            metrics.latency_s = 2.0
            metrics.prices = [{"provider": "openai", "model": "known",
                               "prompt_usd_per_token": 0.001, "completion_usd_per_token": 0.002}]
            metrics.record_call("support", "openai", "known",
                                {"prompt_tokens": 10, "completion_tokens": 5}, 0.5)
            metrics.record_call("support", "nvidia", "unknown", None, 0.5, TimeoutError())
            metrics.save()
            before = path.read_bytes()
            report = generar_resumen(cargar_metricas(path))
            self.assertEqual(path.read_bytes(), before)
        self.assertIsNone(report["queries"]["cost_usd"])
        self.assertIsNone(report["queries"]["mean_cost_usd"])
        self.assertAlmostEqual(report["queries"]["known_cost_usd"], 0.02)
        self.assertEqual(report["queries"]["unknown_cost_count"], 1)
        self.assertFalse(report["queries"]["usage_complete"])
        self.assertEqual(report["queries"]["total_tokens"], 15)


if __name__ == "__main__":
    unittest.main()
