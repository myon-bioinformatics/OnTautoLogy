import unittest

from tautolib.approval import evaluate_approval


def _graph(*approvals):
    return {
        "nodes": [{"id": "G01", "type": "AccessGrant"},
                  {"id": "G02", "type": "AccessGrant"},
                  {"id": "P01", "type": "Person"}, {"id": "P02", "type": "Person"}],
        "edges": [{"source": grant, "relation": "APPROVED_BY", "target": person,
                   "approval_role": role, "evidence_id": evidence}
                  for grant, person, role, evidence in approvals],
    }


class ApprovalTests(unittest.TestCase):
    def test_role_coverage_respects_grant_and_evidence_scope(self):
        manager = ("G01", "P01", "manager", "E01")
        owner = ("G01", "P02", "system-owner", "E02")
        other_manager = ("G01", "P02", "manager", "E03")
        other_grant = ("G02", "P02", "system-owner", "E04")
        cases = (
            ("both roles", (manager, owner), True, True,
             {"manager": ["E01"], "system-owner": ["E02"]}),
            ("two approvals in the same role", (manager, other_manager, other_grant), True, False,
             {"manager": ["E01", "E03"]}),
            ("incomplete evidence", (manager, other_grant), False, None, {"manager": ["E01"]}),
            ("positive evidence suffices", (manager, owner), False, True,
             {"manager": ["E01"], "system-owner": ["E02"]}),
            ("verified empty", (), True, False, {}),
            ("unobserved", (), False, None, {}),
        )
        for name, approvals, complete, expected, evidence in cases:
            with self.subTest(name=name):
                result = evaluate_approval(_graph(*approvals), "G01", ("manager", "system-owner"),
                                           evidence_complete=complete)
                self.assertIs(result["verdict"], expected)
                self.assertEqual(result["evidence_by_role"], evidence)

    def test_reversed_edge_is_a_structure_error(self):
        graph = _graph(("P01", "G01", "manager", "E01"))
        with self.assertRaisesRegex(ValueError, "expected AccessGrant"):
            evaluate_approval(graph, "G01", ["manager"], evidence_complete=True)

    def test_absent_evidence_id_and_empty_rule_are_invalid(self):
        graph = _graph(("G01", "P01", "manager", None))
        with self.assertRaisesRegex(ValueError, "evidence_id"):
            evaluate_approval(graph, "G01", ["manager"], evidence_complete=True)
        with self.assertRaisesRegex(ValueError, "required_roles"):
            evaluate_approval(_graph(), "G01", [], evidence_complete=True)
