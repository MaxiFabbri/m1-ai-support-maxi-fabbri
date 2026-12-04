import sys
import unittest
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from guardrails.moderation_response import ModerationResponse


SAFE_SCORES = dict.fromkeys(("sexual", "harassment", "hate", "illicit", "self-harm", "violence"), 0.01)


class ModerationResponseTests(unittest.TestCase):
    def test_valid_scores_include_boundaries_variants_and_additional_categories(self):
        scores = SAFE_SCORES | {"sexual": 0, "violence": 1, "sexual/minors": 0.5, "otra_categoria": 0.1}
        response = ModerationResponse.model_validate({"scores": scores, "flagged": True})
        self.assertEqual(response.scores, scores)
        self.assertEqual(set(response.model_dump()), {"scores"})

    def test_missing_empty_or_malformed_scores_are_rejected(self):
        for data in ({}, {"scores": {}}, {"scores": None}, {"scores": []},
                     {"scores": "texto"}, {"scores": {"violence": 0.01}}):
            with self.subTest(data=data):
                with self.assertRaises(ValidationError):
                    ModerationResponse.model_validate(data)

    def test_each_main_category_is_required(self):
        for category in SAFE_SCORES:
            scores = SAFE_SCORES.copy()
            del scores[category]
            with self.subTest(category=category):
                with self.assertRaises(ValidationError):
                    ModerationResponse.model_validate({"scores": scores})

    def test_every_received_score_must_be_a_finite_number_between_zero_and_one(self):
        for category in ("violence", "sexual/minors", "otra_categoria"):
            for value in (-0.01, 1.01, "0.5", True, None, float("nan"), float("inf")):
                with self.subTest(category=category, value=value):
                    with self.assertRaises(ValidationError):
                        ModerationResponse.model_validate({"scores": SAFE_SCORES | {category: value}})

    def test_empty_category_names_are_rejected(self):
        for category in ("", "  "):
            with self.subTest(category=category):
                with self.assertRaises(ValidationError):
                    ModerationResponse.model_validate({"scores": SAFE_SCORES | {category: 0.1}})


if __name__ == "__main__":
    unittest.main()
