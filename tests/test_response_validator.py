import json
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from guardrails.moderation_response import ModerationResponse
from errors import ContratoInvalidoError
from llm.response_validator import ResponseValidator
from llm.support_response import SupportResponse


class ResponseValidatorTests(unittest.TestCase):
    def setUp(self):
        sleep_patch = patch("llm.response_validator.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)
        self.moderation_data = {
            "scores": dict.fromkeys(("sexual", "harassment", "hate", "illicit", "self-harm", "violence"), 0.01),
        }
        self.support_data = {
            "answer": "Necesitamos conocer el mensaje de error.",
            "confidence": 0.85,
            "category": "account",
            "actions": ["Solicitar el mensaje de error sin datos personales."],
        }

    def test_request_retries_with_feedback_until_configured_limit(self):
        request = Mock(side_effect=["No es JSON", "{}", json.dumps(self.support_data | {"answer": ""}),
                                   json.dumps(self.support_data)])
        messages = [{"role": "user", "content": "Consulta original"}]
        result = ResponseValidator(max_intentos=4).request_and_validate(request, messages, SupportResponse)
        self.assertEqual(result.answer, self.support_data["answer"])
        self.assertEqual(request.call_count, 4)
        last_messages = request.call_args.args[0]
        self.assertEqual(last_messages[0], messages[0])
        self.assertIn("json_invalid", last_messages[-1]["content"])
        self.assertIn("answer", last_messages[-1]["content"])
        self.assertIn("SupportResponse", last_messages[-1]["content"])
        for attempt in (1, 2, 3):
            self.assertEqual(last_messages[-1]["content"].count(f"Intento {attempt}:"), 1)
        self.assertEqual(messages, [{"role": "user", "content": "Consulta original"}])

    def test_exhaustion_stops_at_limit_and_reports_pydantic_errors(self):
        request = Mock(return_value="No es JSON")
        with self.assertRaises(ContratoInvalidoError) as raised:
            ResponseValidator(max_intentos=2).request_and_validate(request, [], SupportResponse)
        self.assertEqual(request.call_count, 2)
        self.assertIn("Se agotaron los 2 intentos", str(raised.exception))
        self.assertIn("json_invalid", str(raised.exception))

    def test_invalid_attempt_limits_are_rejected(self):
        for value in (0, -1, True, 1.5, "3", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                ResponseValidator(max_intentos=value)

    def test_same_validator_handles_both_contracts_as_dictionaries_and_json(self):
        for schema, data in ((ModerationResponse, self.moderation_data), (SupportResponse, self.support_data)):
            for raw in (data, json.dumps(data)):
                with self.subTest(schema=schema.__name__, format=type(raw).__name__):
                    result = ResponseValidator.validate(raw, schema)
                    self.assertIsInstance(result, schema)
                    self.assertEqual(json.loads(result.model_dump_json()), data)

    def test_contracts_remain_distinct_when_reusing_the_validator(self):
        for schema, data in ((SupportResponse, self.moderation_data), (ModerationResponse, self.support_data)):
            with self.subTest(schema=schema.__name__), self.assertRaises(ValidationError):
                ResponseValidator.validate(data, schema)

    def test_validation_errors_keep_their_details_for_callers(self):
        with self.assertRaises(ValidationError) as invalid_json:
            ResponseValidator.validate("No es JSON", SupportResponse)
        self.assertEqual(invalid_json.exception.errors()[0]["type"], "json_invalid")

        for schema, raw, error_type in (
            (SupportResponse, json.dumps(self.support_data | {"answer": ""}), "string_too_short"),
            (ModerationResponse, {"scores": self.moderation_data["scores"] | {"violence": 2}}, "less_than_equal"),
        ):
            with self.subTest(schema=schema.__name__), self.assertRaises(ValidationError) as invalid_score:
                ResponseValidator.validate(raw, schema)
            self.assertEqual(invalid_score.exception.errors()[0]["type"], error_type)


if __name__ == "__main__":
    unittest.main()
