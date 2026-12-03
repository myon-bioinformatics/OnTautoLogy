"""The graph adapter and standalone rule evaluator share exact partial semantics."""
import itertools
import unittest

import ontautology as ot


class PartialFactEvaluation(unittest.TestCase):
    def test_absent_is_not_false_and_known_values_can_decide(self):
        self.assertEqual(ot.evaluate_facts(["NOT", "run"], {}),
                         {"verdict": "unknown", "missing": ["run"]})
        self.assertEqual(ot.evaluate_facts(["AND", "expected", "overdue"], {"expected": False}),
                         {"verdict": "violated", "missing": ["overdue"]})
        self.assertEqual(ot.evaluate_facts(["AND", "expected", "overdue"], {"expected": False}, partial=False),
                         {"verdict": "unknown", "missing": ["overdue"]})
        for value in (None, 0, 1, "false"):
            with self.subTest(value=value):
                self.assertEqual(ot.evaluate_facts("run", {"run": value})["verdict"], "unknown")

    def test_exact_completions_not_independent_three_valued_atoms(self):
        for op, verdict in (("AND", "violated"), ("OR", "holds")):
            self.assertEqual(ot.evaluate_facts([op, "p", ["NOT", "p"]], {}),
                             {"verdict": verdict, "missing": ["p"]})

    def test_all_partial_assignments_match_complete_truth_table(self):
        rules = [["AND", "a", ["NOT", "b"], "c"], ["NAND", "a", "b"],
                 ["NOR", "a", "c"], ["OR", ["AND", "a", "b"], ["NOT", "c"]],
                 ["AND"], ["OR"]]
        for rule in rules:
            names = ot.atoms(rule)
            for values in itertools.product((True, False, None), repeat=len(names)):
                facts = dict(zip(names, values))
                missing = [k for k in names if facts[k] is None]
                known = {k for k in names if facts[k] is True}
                outcomes = {ot.holds(rule, known | {k for k, v in zip(missing, bits) if v})
                            for bits in itertools.product((True, False), repeat=len(missing))}
                expected = "unknown" if len(outcomes) == 2 else "holds" if True in outcomes else "violated"
                with self.subTest(rule=rule, facts=facts):
                    self.assertEqual(ot.evaluate_facts(rule, facts),
                                     {"verdict": expected, "missing": missing})

    def test_invalid_inputs_and_budget(self):
        for rule, facts in ((["BAD", "p"], {}), (["NOT", "p", "q"], {}), ("p", [])):
            with self.assertRaises(ValueError):
                ot.evaluate_facts(rule, facts)
        with self.assertRaisesRegex(ValueError, "truth-table limit"):
            ot.evaluate_facts(["AND", *map(str, range(17))], {})
        with self.assertRaises(ValueError):
            ot.evaluate_facts("p", {}, limit=True)


if __name__ == "__main__":
    unittest.main()
