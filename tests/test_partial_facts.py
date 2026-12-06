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

    def test_prepared_rule_reuses_names_but_not_verdicts(self):
        from unittest.mock import patch

        rule = ["AND", "p", ["NOT", "q"]]
        facts = [{"p": True, "q": False}, {"p": False}, {}, {"p": True, "q": True}]
        for partial in (True, False):
            expected = [ot.evaluate_facts(rule, row, partial=partial) for row in facts]
            with patch.object(ot, "atoms", wraps=ot.atoms) as observe:
                ot.atoms(rule)
                one_walk = observe.call_count
                observe.reset_mock()
                evaluate = ot.prepare_fact_evaluator(rule)
                self.assertEqual(observe.call_count, one_walk)
                self.assertEqual([evaluate(row, partial=partial) for row in facts], expected)
                self.assertEqual(observe.call_count, one_walk)
            self.assertRaises(ValueError, evaluate, [])

        evaluate = ot.prepare_fact_evaluator(rule)
        rule[2][1] = "changed"
        self.assertEqual(evaluate(facts[0]), {"verdict": "holds", "missing": []})
        with self.assertRaises(ValueError):
            ot.prepare_fact_evaluator(["BAD", "p"])
        with self.assertRaises(ValueError):
            ot.prepare_fact_evaluator("p")({}, limit=True)
        with self.assertRaisesRegex(ValueError, "truth-table limit"):
            ot.prepare_fact_evaluator(["AND", "p", "q"])({}, limit=1)

    def test_graph_evaluation_prepares_once_and_validates_empty_selection(self):
        from unittest.mock import patch
        from tools import tautology

        graph = {"nodes": [{"id": "a", "p": True}, {"id": "b", "p": False},
                           {"id": "c"}, {"id": "skip", "type": "other"}]}
        rule = "p"
        with patch.object(ot, "atoms", wraps=ot.atoms) as observe:
            report = tautology.evaluate_nodes(graph, rule)
            self.assertEqual(observe.call_count, 1)
        self.assertEqual(report["counts"], {"holds": 1, "violated": 1, "unknown": 2})
        with self.assertRaises(ValueError):
            tautology.evaluate_nodes({"nodes": []}, ["BAD", "p"])
        # The old adapter validates the rule first, but options only for a
        # selected node. Preserve empty/filtered and malformed-node behavior.
        empty = {"nodes": [], "counts": {"holds": 0, "violated": 0, "unknown": 0}}
        self.assertEqual(tautology.evaluate_nodes({"nodes": []}, rule, partial=1), empty)
        self.assertEqual(tautology.evaluate_nodes(graph, rule, node_type="absent", partial=1), empty)
        with self.assertRaisesRegex(ValueError, "partial must be Boolean"):
            tautology.evaluate_nodes(graph, rule, partial=1)
        with self.assertRaisesRegex(ValueError, "expected a node"):
            tautology.evaluate_nodes({"nodes": [{}]}, rule, partial=1)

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
