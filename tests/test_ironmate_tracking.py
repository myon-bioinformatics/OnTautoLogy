"""History is an observed graph, never inferred XML identity."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stderr
import io

import ontautology as ot
from ontautology_shared._onto import graph_algorithms
from examples.ironmate_tracking import duplication_graph, main, tracking_graph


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
        self.assertEqual(graph_algorithms.relation_cycles(graph["edges"]), [])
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
            second.write_bytes(receipt("b"*64, "a"*64)[:-1] + br', "extra":"\ud800"}')
            errors = io.StringIO()
            with redirect_stderr(errors), self.assertRaises(SystemExit) as failure:
                main(args)
            self.assertEqual(failure.exception.code, 2)
            self.assertIn("unpaired surrogate", errors.getvalue())
            self.assertFalse(output.exists())



    def test_duplication_projection_separates_member_and_rule_scope(self):
        def row(rule, slide, member, old, new):
            return {"rule": rule, "slide": slide, "member": member,
                    "source_id": old, "new_id": new, "count": 1,
                    "source_document_sha256": "a"*64, "operation": "duplicate_shapes",
                    "name": "copy"}
        a, b = "ppt/slides/slide1.xml", "ppt/slides/slide2.xml"
        rows = [row(0, 2, a, 2, 3), row(1, 1, b, 2, 3), row(2, 2, a, 3, 4)]
        data = {"dry_run": False, "change_count": len(rows), "changes": rows}
        raw = json.dumps(data).encode()
        graph = duplication_graph("book", raw)
        self.assertEqual(graph, duplication_graph("book", raw))
        copies = [n for n in graph["nodes"] if n["type"] == "ReportedNativeCopy"]
        self.assertEqual({(n["member"], n["native_id"]) for n in copies}, {(a,3),(b,3),(a,4)})
        self.assertEqual(len({n["id"] for n in copies}), 3)
        relations = {e["source"]: e["target"] for e in graph["edges"] if e["kind"] == "copiedFrom"}
        by_scope = {(n["member"], n["native_id"]): n["id"] for n in copies}
        self.assertEqual(relations[by_scope[(a,4)]], by_scope[(a,3)])
        self.assertNotEqual(relations[by_scope[(a,3)]], relations[by_scope[(b,3)]])
        self.assertEqual(graph_algorithms.relation_cycles(graph["edges"]), [])
        self.assertIn("output package bytes", graph["not_verified"])
        for position, mutation in ((1, {"member": a}), (1, {"source_document_sha256": "b"*64}),
                                   (2, {"new_id": 3}), (2, {"rule": 0}),
                                   (0, {"source_id": True}), (1, {"member": "../other.xml"})):
            changed = [dict(r) for r in rows]
            changed[position].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                duplication_graph("book", json.dumps({**data, "changes": changed}).encode())
        # Mutate the allocation in one member, leaving the other member
        # and the original observed receipt untouched.
        for mutation in ({"new_id": 5}, {"source_id": 4, "new_id": 5}):
            changed = [dict(r) for r in rows]
            changed[2].update(mutation)
            with self.subTest(mutation=mutation), self.assertRaisesRegex(
                    ValueError, "inconsistent native copy allocation"):
                duplication_graph("book", json.dumps({**data, "changes": changed}).encode())
        # First allocated IDs need not be small or adjacent across members.
        valid = [row(0, 2, a, 2, 10), row(1, 1, b, 2, 30), row(2, 2, a, 10, 11)]
        self.assertTrue(duplication_graph(
            "book", json.dumps({**data, "changes": valid}).encode())["edges"])
        # Allocation can be consecutive yet an alleged original source is
        # impossible when it occupies an ID already allocated by the batch.
        missing = [row(0, 2, a, 2, 10), row(1, 2, a, 11, 12)]
        with self.assertRaisesRegex(ValueError, "inconsistent native copy allocation"):
            duplication_graph("book", json.dumps({
                **data, "change_count": 2, "changes": missing}).encode())
        self.assertEqual(raw, json.dumps(data).encode())
        for patch in ({"dry_run": True}, {"change_count": 0}):
            with self.assertRaises(ValueError):
                duplication_graph("book", json.dumps({**data, **patch}).encode())

    def test_real_ironmate_duplication_receipt_from_pinned_provider(self):
        import os
        import runpy
        import sys

        source = os.environ.get("OTL_IRONMATE_ROOT")
        if not source:
            self.skipTest("real provider checkout is supplied by the existing CI test lane")
        provider = Path(source).resolve(strict=True)
        fixture = provider / "docs/evidence/pr97-layout/source.pptx"
        self.assertTrue(fixture.is_file())
        cli = runpy.run_path(str(Path(__file__).resolve().parents[1] / "vendor/cli_args.py"))
        # Reuse the actual writer and existing package shell. Do not modify the fixture.
        script = """
import sys, json, hashlib
from pathlib import Path
from zipfile import ZipFile
sys.path.insert(0, sys.argv[1])
from ironlib.pptx_mapping import write_slide_xml
from ironlib.pptx_ooxml import ordered_slide_members, shape_ids
from ironlib.xml_structure import write_replaced_members
from ironlib.pptx_replace import transform
fixture, root = Path(sys.argv[2]), Path(sys.argv[3])
source, output = root / "source.pptx", root / "copy.pptx"
original = fixture.read_bytes()
payload = write_slide_xml({"objects": [{"op": "text", "name": "Source", "options":
    {"x": 1, "y": 1, "w": 2, "h": 1}, "paragraphs": [{"runs": [{"text": "日本語"}]}]}]}, ids=[2])
with ZipFile(fixture) as old:
    member = ordered_slide_members(old)[0]
    write_replaced_members(old, source, {member: payload})
before = source.read_bytes()
receipt = transform(source, [
    {"operation": "duplicate_shapes", "slide": 1, "shape_ids": [2]},
    {"operation": "duplicate_shapes", "slide": 1, "shape_ids": [3]}],
    destination=output)
with ZipFile(output) as after:
    assert shape_ids(after.read(member)) == [2, 3, 4]
assert fixture.read_bytes() == original and source.read_bytes() == before
assert all(row["source_document_sha256"] == hashlib.sha256(before).hexdigest()
           and row["member"] == member for row in receipt["changes"])
print(json.dumps(receipt))
"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
            env.update({k: tmp for k in ("HOME", "USERPROFILE", "TMP", "TEMP", "TMPDIR")})
            result = cli["run_command_bytes"](
                cli["Command"]((sys.executable, "-I", "-S", "-c", script, str(provider), str(fixture), tmp)),
                cwd=root, env=cli["build_env"](env, inherit=False), stdin=b"",
                timeout=30, max_output_bytes=65536)
            graph = duplication_graph("actual-fixture", result.stdout)
            copies = {n["native_id"]: n["id"] for n in graph["nodes"] if n["type"] == "ReportedNativeCopy"}
            relations = {e["source"]: e["target"] for e in graph["edges"] if e["kind"] == "copiedFrom"}
            self.assertEqual(set(copies), {3,4})
            self.assertEqual(relations[copies[4]], copies[3])
            self.assertTrue((root / "copy.pptx").is_file())
            data = json.loads(result.stdout)
            data["changes"][1]["member"] = "ppt/slides/other.xml"
            with self.assertRaises(ValueError):
                duplication_graph("actual-fixture", json.dumps(data).encode())


if __name__ == "__main__":
    unittest.main()
