import json
import sys
import unittest
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from llm.support_response import SupportResponse


class SupportResponseTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "answer": "Necesitamos conocer el mensaje de error.",
            "confidence": 0.85,
            "category": "account",
            "actions": ["Solicitar el mensaje de error sin datos personales."],
        }

    def test_valid_response_can_be_serialized_with_the_four_required_fields(self):
        response = SupportResponse.model_validate_json(json.dumps(self.data))
        self.assertEqual(response.answer, self.data["answer"])
        self.assertEqual(json.loads(response.model_dump_json()), self.data)
        self.assertEqual(set(response.model_dump()), {"answer", "confidence", "category", "actions"})

    def test_valid_categories_are_accepted(self):
        for category in ("billing", "technical", "account", "other"):
            with self.subTest(category=category):
                response = SupportResponse.model_validate_json(json.dumps(self.data | {"category": category}))
                self.assertEqual(response.category, category)

    def test_non_json_and_non_object_responses_are_rejected(self):
        for raw in ("No puedo procesar la consulta.", '{"answer":', "[]", "null", '"texto"',
                    '```json\n{"category": "account"}\n```'):
            with self.subTest(raw=raw), self.assertRaises(ValidationError):
                SupportResponse.model_validate_json(raw)

    def test_all_four_fields_are_required(self):
        for field in self.data:
            data = dict(self.data)
            del data[field]
            with self.subTest(field=field), self.assertRaises(ValidationError):
                SupportResponse.model_validate_json(json.dumps(data))

    def test_invalid_field_values_are_rejected(self):
        invalid_values = {
            "answer": ("", 123, None),
            "category": ("facturacion", "ACCOUNT", None),
            "confidence": (-0.1, 1.1, "0.8", True, None, float("nan"), float("inf")),
            "actions": ("Revisar el acceso", None, [123], [None]),
        }
        for field, values in invalid_values.items():
            for value in values:
                with self.subTest(field=field, value=value), self.assertRaises(ValidationError):
                    SupportResponse.model_validate_json(json.dumps(self.data | {field: value}))

    def test_additional_fields_are_rejected(self):
        for extra in ({"action": "Allow"}, {"scores": {}}, {"extra": "no permitido"}):
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                SupportResponse.model_validate_json(json.dumps(self.data | extra))

    def test_confidence_boundaries_and_empty_actions_are_valid(self):
        for confidence in (0, 0.5, 1):
            with self.subTest(confidence=confidence):
                response = SupportResponse.model_validate(self.data | {"confidence": confidence, "actions": []})
                self.assertEqual(response.confidence, confidence)
                self.assertEqual(response.actions, [])


if __name__ == "__main__":
    unittest.main()
