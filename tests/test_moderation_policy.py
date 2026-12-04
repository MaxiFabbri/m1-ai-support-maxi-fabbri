import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from guardrails.moderation_policy import evaluate_scores, load_thresholds


DEFAULT = {"permitir": 0.2, "bloquear": 0.8}


class ModerationPolicyTests(unittest.TestCase):
    def test_boundaries_allow_below_allow_threshold_then_flag_until_block(self):
        table = {"default": DEFAULT}
        cases = ((0, "Allow"), (0.1999, "Allow"), (0.2, "Flag"), (0.3, "Flag"),
                 (0.5, "Flag"), (0.7999, "Flag"), (0.8, "Block"), (1, "Block"))
        for score, expected in cases:
            with self.subTest(score=score):
                result = evaluate_scores({"violence": score}, table)
                self.assertEqual(result["action"], expected)
                self.assertEqual(result["details"]["violence"], {"score": score, "action": expected})

    def test_category_overrides_default_and_variants_use_maximum(self):
        table = {"default": DEFAULT, "sexual": {"permitir": 0.3, "bloquear": 0.9}}
        for score, action in ((0.2999, "Allow"), (0.3, "Flag"), (0.8999, "Flag"), (0.9, "Block")):
            with self.subTest(score=score):
                self.assertEqual(evaluate_scores({"sexual": score}, table)["action"], action)
        result = evaluate_scores({"sexual": 0.1, "sexual/minors": 0.95}, table)
        self.assertEqual(result["action"], "Block")
        self.assertEqual(result["details"]["sexual"]["score"], 0.95)
        self.assertEqual(set(result["details"]), {"sexual"})

    def test_default_applies_to_categories_without_a_custom_row(self):
        result = evaluate_scores({"otra_categoria": 0.8}, {"default": DEFAULT})
        self.assertEqual(result["action"], "Block")

    def test_most_restrictive_action_wins_regardless_of_order(self):
        for scores in ({"sexual": 0.1, "hate": 0.6}, {"hate": 0.6, "sexual": 0.1}):
            self.assertEqual(evaluate_scores(scores, {"default": DEFAULT})["action"], "Flag")
        for scores in ({"violence": 0.9, "hate": 0.6}, {"hate": 0.6, "violence": 0.9}):
            self.assertEqual(evaluate_scores(scores, {"default": DEFAULT})["action"], "Block")

    def test_missing_or_invalid_scores_are_rejected(self):
        for scores in ({}, [], None, {"violence": True}, {"violence": "0.5"},
                       {"violence": -0.1}, {"violence": 1.1}, {"violence": float("nan")}, {"": 0.1}):
            with self.subTest(scores=scores):
                with self.assertRaises(ValueError):
                    evaluate_scores(scores, {"default": DEFAULT})

    def test_project_table_has_main_categories_and_default(self):
        table = load_thresholds()
        self.assertEqual(set(table), {"sexual", "harassment", "hate", "illicit", "self-harm", "violence", "privacy", "default"})
        self.assertEqual(set(table["sexual"]), {"permitir", "bloquear"})

    def test_invalid_threshold_tables_are_rejected(self):
        for table in ([], {}, {"sexual": DEFAULT}, {"default": {}},
                      {"default": DEFAULT | {"permitir": True}},
                      {"default": DEFAULT | {"permitir": "0.2"}},
                      {"default": DEFAULT | {"bloquear": 1.1}},
                      {"default": DEFAULT | {"flag": 0.5}},
                      {"default": DEFAULT | {"permitir": 0.8}},
                      {"default": DEFAULT | {"permitir": 0.9}}):
            with self.subTest(table=table), patch.object(Path, "read_text", return_value=json.dumps(table)):
                with self.assertRaises(ValueError):
                    load_thresholds()

    def test_unreadable_or_malformed_threshold_file_is_rejected(self):
        with patch.object(Path, "read_text", side_effect=OSError("Falta el archivo")):
            with self.assertRaisesRegex(ValueError, "umbrales de moderación"):
                load_thresholds()
        with patch.object(Path, "read_text", return_value="{JSON incompleto"):
            with self.assertRaisesRegex(ValueError, "umbrales de moderación"):
                load_thresholds()
