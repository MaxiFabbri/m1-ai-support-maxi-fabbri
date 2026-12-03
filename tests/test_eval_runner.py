import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

from runner import ejecutar_caso


class EvalRunnerTests(unittest.TestCase):
    def setUp(self):
        self.case = {"id": "EVAL-001", "texto": "No puedo ingresar.", "categoria_esperada": "account"}
        self.response = {
            "answer": "Necesitamos conocer el mensaje de error.",
            "confidence": 0.85,
            "category": "account",
            "actions": ["Solicitar el mensaje de error sin datos personales."],
        }

    def test_result_preserves_confidence_and_actions(self):
        process = subprocess.CompletedProcess([], 0, json.dumps(self.response), "")
        with patch("runner.subprocess.run", return_value=process):
            result = ejecutar_caso(self.case, 5)
        self.assertIsNone(result["error"])
        self.assertEqual(result["categoria_obtenida"], "account")
        self.assertEqual(result["confidence"], self.response["confidence"])
        self.assertEqual(result["actions"], self.response["actions"])

    def test_invalid_or_missing_new_fields_are_recorded_as_errors(self):
        responses = [
            {"answer": "Respuesta", "category": "account"},
            *[self.response | {"confidence": value} for value in (True, "0.8", -0.1, 1.1, float("nan"))],
            *[self.response | {"actions": value} for value in ("Allow", None, [123])],
        ]
        for response in responses:
            with self.subTest(response=response):
                process = subprocess.CompletedProcess([], 0, json.dumps(response), "")
                with patch("runner.subprocess.run", return_value=process):
                    result = ejecutar_caso(self.case, 5)
                self.assertIsNotNone(result["error"])
                self.assertIsNone(result["categoria_obtenida"])
                self.assertIsNone(result["confidence"])
                self.assertIsNone(result["actions"])


if __name__ == "__main__":
    unittest.main()
