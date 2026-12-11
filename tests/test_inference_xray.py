"""Unit tests for tautolib.inference_xray."""

from __future__ import annotations

import unittest

from tautolib.inference_xray import inference_xray


class InferenceXrayTests(unittest.TestCase):
    def test_detects_unreached_blind_spot_conclusions(self) -> None:
        rules = [
            (("A", "B"), "C"),
            (("C",), "D"),
            (("X",), "Y"),
        ]
        res = inference_xray(rules, ["A", "B"])
        self.assertTrue(res["has_blind_spots"])
        self.assertEqual(res["blind_spots"], ["Y"])
        self.assertEqual(res["reach_wave"], [2, 1, 1])
        self.assertIn("D", res["reached"])

    def test_all_targets_reached_has_no_blind_spots(self) -> None:
        rules = [(("P",), "Q"), (("Q",), "R")]
        res = inference_xray(rules, ["P"], targets=["Q", "R"])
        self.assertFalse(res["has_blind_spots"])
        self.assertEqual(res["blind_spots"], [])

    def test_invalid_inputs_rejected(self) -> None:
        with self.assertRaises(ValueError):
            inference_xray([(("A",), "")], ["A"])
        with self.assertRaises(ValueError):
            inference_xray([("A", "B")], ["A"])  # type: ignore[list-item]
        with self.assertRaises(ValueError):
            inference_xray([(("A",), "B")], [""])


if __name__ == "__main__":
    unittest.main()
