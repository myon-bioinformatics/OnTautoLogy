"""🤖 The external BERT candidate producer (#182): stdlib-only checks, no model run in CI."""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("bert_candidates", ROOT / "examples/bert_candidates.py")
bert = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bert)


class BertCandidatesTests(unittest.TestCase):
    def corpus(self):
        return bert.load_corpus(ROOT / "examples/concepts.jsonl")

    def test_salmon_first_then_seed_english_names(self):
        self.assertEqual(bert.SALMON_QUERIES,
                         [("salmon", "鮭"), ("シャケ", "鮭"), ("Lachs", "鮭")])
        seeds = bert.seed_queries(self.corpus())
        self.assertEqual([expected for _, expected in seeds], self.corpus()["seeds"])
        self.assertIn(("Salmon", "鮭"), seeds)

    def test_recorded_real_model_candidates_keep_the_measured_summaries(self):
        from tools import tautology
        corpus = self.corpus()
        expected = {
            "bert-salmon-candidates-20261231.json": (0.3333, 6, 2, 0),
            "bert-seeds-candidates-20261231.json": (0.8182, 10, 11, 0),
        }
        for name, (accuracy, false_merges, wobble_reached, wobble_false) in expected.items():
            doc = json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))
            self.assertEqual(doc["model"]["name"], bert.MODEL_NAME)
            self.assertTrue(all(c["basis"] == "hypothesis"
                                for q in doc["queries"] for c in q["candidates"]))
            summary = tautology.candidate_report(corpus, doc)["summary"]
            self.assertEqual(summary["model"]["accuracy"], accuracy, name)
            self.assertEqual(summary["model"]["false_merges"], false_merges, name)
            self.assertEqual(summary["wobble"]["reached"], wobble_reached, name)
            self.assertEqual(summary["wobble"]["false_merges"], wobble_false, name)


if __name__ == "__main__":
    unittest.main()
