"""History is an observed graph, never inferred XML identity."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stderr
import io

import ontautology as ot
from ontautology_shared._onto import knowledgegraph
from examples.ironmate_tracking import main, tracking_graph


def receipt(before, after, *, lexical=False, truncated=False):
    # Ironmate's ironmate-xml-diff/1 contract, not a provider implementation.
    equal = before == after
    changes = [] if equal or lexical else [{
        "kind": "text-changed", "before_path": [0, 0], "after_path": [0, 0],
        "before_sha256": "c"*64, "after_sha256": "d"*64,
    }]
    return json.dumps({"schema": "ironmate-xml-diff/1",
                       "bytes_equal": equal, "structure_equal": equal or lexical,
                       "before_sha256": before, "after_sha256": after,
                       "changes": changes, "truncated": truncated}).encode()


class TrackingTests(unittest.TestCase):
    def test_recurrence_noop_and_partial_observations_remain_distinct(self):
        a, b, c = "a"*64, "b"*64, "c"*64
        reports = [receipt(a, b), receipt(b, a), receipt(a, a),
                   receipt(a, c, lexical=True), receipt(c, b, truncated=True)]
        graph = tracking_graph("book:slide1", reports)
        self.assertEqual(graph, tracking_graph("book:slide1", reports))
        snapshots = [n for n in graph["nodes"] if n["type"] == "Snapshot"]
        self.assertEqual([n["sha256"] for n in snapshots], [a,b,a,a,c,b])
        self.assertEqual(len({n["id"] for n in snapshots}), 6)
        self.assertEqual(len([n for n in graph["nodes"] if n["type"] == "XMLContent"]), 3)
        observations = [n for n in graph["nodes"] if n["type"] == "Observation"]
        self.assertEqual([n["status"] for n in observations],
                         ["structural", "structural", "unchanged", "lexical-only", "structural"])
        self.assertEqual([n["receipt_sha256"] for n in observations],
                         [hashlib.sha256(raw).hexdigest() for raw in reports])
        self.assertFalse(graph["complete_change_reports"])
        self.assertTrue(observations[-1]["truncated"])
        self.assertEqual(ot.check(graph["edges"], [n["id"] for n in graph["nodes"]]), [])
        self.assertEqual(knowledgegraph.relation_cycles(graph["edges"]), [])
        # The existing graph consumer boundary accepts this shape without
        # inventing classification or dependency relationships.
        from examples.sibling_format import project
        self.assertEqual(len(project(graph)["edges"]), len(graph["edges"]))
        self.assertIn("stable element identity", graph["not_verified"])
        self.assertEqual(graph["order"], "caller-supplied")

    def test_reject_gap_duplicate_keys_and_conflicting_flags(self):
        a, b, c = "a"*64, "b"*64, "c"*64
        with self.assertRaisesRegex(ValueError, "noncontiguous"):
            tracking_graph("x", [receipt(a, b), receipt(c, a)])
        raw = receipt(a, b)
        data = json.loads(raw)
        for mutation in (
            {"bytes_equal": True}, {"structure_equal": True},
            {"changes": []}, {"before_sha256": "wrong"},
            {"changes": [{"kind": "text-changed", "before_path": [True],
                          "after_path": [0], "before_sha256": a, "after_sha256": b}]},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                tracking_graph("x", [json.dumps({**data, **mutation}).encode()])
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            tracking_graph("x", [raw[:-1] + b', "schema":"ironmate-xml-diff/1"}'])

    def test_cli_exclusive_output_and_failure_no_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            first, second, output = root/"first.json", root/"second.json", root/"graph.json"
            first.write_bytes(receipt("a"*64, "b"*64))
            second.write_bytes(receipt("b"*64, "a"*64))
            args = ["--document", "slide", str(first), str(second), "-o", str(output)]
            self.assertEqual(main(args), 0)
            original = output.read_bytes()
            # Exercise the documented canonical core CLI on the adapter's
            # real output, not an adapter-specific node-list conversion.
            from contextlib import redirect_stdout
            observed = io.StringIO()
            with redirect_stdout(observed):
                self.assertEqual(ot.main(["check", str(output)]), 0)
            self.assertEqual(json.loads(observed.getvalue()), [])
            with redirect_stdout(io.StringIO()):
                self.assertEqual(ot.main(["order", str(output)]), 0)
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)
            self.assertEqual(output.read_bytes(), original)
            output.unlink()
            second.write_bytes(receipt("c"*64, "a"*64))
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main(args)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
