"""The generic core: walks, cycles, order, findings, keys, command line. Each test states a judgement. Standard library only."""
import contextlib
import io
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ontautology as ot  # noqa: E402


from tautolib import load_vendored


run_cli_command = load_vendored("ontautology_cli_args", "vendor/cli_args.py").run_cli


def run_cli(script, *args, data='{}', seed='1'):
    """``python -S script ARGS`` with ``data`` on stdin and a fixed hash seed; shared by every command-line test."""
    result = run_cli_command(
        script, *args,
        python_options=("-S",),
        stdin=data,
        env={**os.environ, "PYTHONHASHSEED": seed},
    )
    return subprocess.CompletedProcess(
        args=list(result.argv),
        returncode=result.returncode,
        stdout=result.stdout.encode("utf-8"),
        stderr=result.stderr.encode("utf-8"),
    )


class EvidenceInput(unittest.TestCase):
    def test_strict_evidence_json_and_reported_sha(self):
        self.assertEqual(ot.parse_evidence_json('{"x":[1,0.25,"日本語",null]}'),
                         {"x": [1, 0.25, "日本語", None]})
        self.assertEqual(ot.parse_evidence_json(r'{"\uD83D\uDE00":["\uD83D\uDE00"]}'),
                         {"😀": ["😀"]})
        self.assertEqual(ot.require_sha256("a0" * 32), "a0" * 32)
        for value in (None, True, "A" * 64, "g" * 64, "a" * 63, "a" * 65):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "SHA-256"):
                ot.require_sha256(value)
        for raw, reason in (
            ('{"x":{"y":1,"y":2}}', "duplicate JSON key"),
            ('{"x":NaN}', "non-finite JSON"),
            ('{"x":Infinity}', "non-finite JSON"),
            ('{"x":-Infinity}', "non-finite JSON"),
            ('{"x":1e9999}', "non-finite JSON"),
            (r'{"\ud800":1}', "unpaired surrogate"),
            (r'{"x":[{"y":"\udfff"}]}', "unpaired surrogate"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                ot.parse_evidence_json(raw)
        # Python versions do not share a fixed JSON decoder recursion depth.
        # Verify malformed deep input is refused and normalize a decoder
        # recursion failure independently of the interpreter's implementation.
        with self.assertRaises(ValueError):
            ot.parse_evidence_json('[' * (sys.getrecursionlimit() + 100))
        from unittest.mock import patch
        with patch.object(ot.json, "loads", side_effect=RecursionError), self.assertRaisesRegex(ValueError, "nesting limit"):
            ot.parse_evidence_json('[]')


class CanonicalEvidenceInput(unittest.TestCase):
    def test_file_provenance_and_strict_plain_json(self):
        import hashlib
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.json"
            raw = b'{"edges": []}\r\n'
            path.write_bytes(raw)
            result, evidence = ot.read_evidence_input(path, "graph")
            self.assertEqual(result, {"edges": []})
            self.assertEqual(evidence, {"path": path.as_posix(), "role": "graph",
                                        "sha256": hashlib.sha256(raw).hexdigest()})
            for bad in (b'{"edges":[],"edges":[]}', b'{"x":Infinity}', b'{"x":1e999}'):
                path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    ot._read_json(path)

    def test_core_help_does_not_import_graph_providers(self):
        import subprocess
        script = str(Path(__file__).resolve().parents[1] / "ontautology.py")
        code = ("import sys,runpy; sys.path.insert(0,sys.argv[1]); "
                "import ontautology as ot; "
                "assert ot.main(['order','-']) == 0; "
                "assert 'tautolib.ontautology_graphs' not in sys.modules; "
                "assert 'ontautology_shared.xprobe' not in sys.modules; "
                "assert 'ontautology_shared.gh_identity' not in sys.modules")
        done = subprocess.run([sys.executable, "-I", "-S", "-c", code, str(Path(script).parent)],
                              input=b'{"edges":[],"nodes":[]}', capture_output=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        shown = subprocess.run([sys.executable, "-S", script, "--help"], capture_output=True)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn(b"graph", shown.stdout)
        graph_help = subprocess.run([sys.executable, "-S", script, "graph", "--help"], capture_output=True)
        self.assertEqual(graph_help.returncode, 0, graph_help.stderr)
        self.assertIn(b"collapse", graph_help.stdout)


class JsonTransport(unittest.TestCase):
    script = Path(__file__).resolve().parent.parent / 'ontautology.py'

    def run_cli(self, *args, **options):
        return run_cli(self.script, *args, **options)

    def test_entailment_scopes_and_replayable_counterexamples(self):
        rule = ["OR", ["NOT", "cat"], "mammal"]
        for premises, conclusion, verdict, witness in (
            ([rule, "cat"], "mammal", "entailed", None),
            ([rule, "mammal"], "cat", "counterexample", ["mammal"]),
            (["cat", ["NOT", "cat"]], "mammal", "inconsistent-premises", None),
            ([], ["OR", "p", ["NOT", "p"]], "entailed", None),
            ([], "p", "counterexample", []),
        ):
            with self.subTest(premises=premises, conclusion=conclusion):
                done = self.run_cli("entails", "-", data=json.dumps({"premises": premises, "conclusion": conclusion}))
                self.assertEqual(done.returncode, 0 if verdict == "entailed" else 2, done.stderr)
                result = json.loads(done.stdout)
                self.assertEqual((result["verdict"], result["counterexample"]), (verdict, witness))
                if witness is not None:
                    self.assertTrue(all(ot.holds(rule, witness) for rule in premises))
                    self.assertFalse(ot.holds(conclusion, witness))
        with self.assertRaisesRegex(ValueError, "limit"):
            ot.entailment(["p"], "q", limit=1)
        with self.assertRaisesRegex(ValueError, "list"):
            ot.entailment("cat", "mammal")

    def test_stdin_order_is_stable_across_seeds_and_input_order(self):
        edges = [e('before', 'a', 'b'), e('before', 'b', 'a'), e('before', 'b', 'c')]
        answers = []
        for seed in ('1', '2', '3'):
            p = self.run_cli('order', '-', data=json.dumps({'edges': edges, 'nodes': ['d','c','b','a']}), seed=seed)
            self.assertEqual(p.returncode, 2, p.stderr)
            answers.append(json.loads(p.stdout)); edges.reverse()
        self.assertEqual(answers, [dict(batches=[['d']], cycle=['a','b','a'], blocked=['a','b','c'])]*3)

    def test_stdin_reuse_and_invalid_json_are_input_errors(self):
        for args,data in [(('order','-'),'{'), (('reach','-','a'),'{"edges": [{"kind": "k"}]}')]:
            p=self.run_cli(*args,data=data)
            self.assertEqual(p.returncode,1);self.assertEqual(p.stdout,b'');self.assertIn(b'ontautology:',p.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node is optional')
    def test_node_transports_same_json_and_exit_code_without_shell(self):
        request=json.dumps({'edges':[e('before','a','b'),e('before','b','a')],'nodes':['d']})
        direct=self.run_cli('order','-',data=request)
        js="const {spawnSync}=require('node:child_process');const r=spawnSync(process.argv[1],['-S',process.argv[2],'order','-'],{input:require('node:fs').readFileSync(0)});if(r.error)throw r.error;process.stdout.write(r.stdout);process.stderr.write(r.stderr);process.exit(r.status??1)"
        p=subprocess.run(['node','-e',js,sys.executable,str(self.script)],input=request.encode(),capture_output=True)
        self.assertEqual(p.returncode,direct.returncode);self.assertEqual(json.loads(p.stdout),json.loads(direct.stdout))


def e(kind, source, target, **more):
    return {"kind": kind, "source": source, "target": target, **more}


CHAIN = [e("vendor", "tool:tool.py", "app:vendor/tool.py", lock="app:vendor.lock.json"),
         e("vendor", "app:vendor/tool.py", "relay:vendor/tool.py", lock="relay:vendor.lock.json"),
         e("tested_by", "app:vendor/tool.py", "app:tests/test_tool.py", basis="derived"),
         e("derived_from", "web:", "app:receipt.json", basis="hypothesis"),
         e("implies", "rule:narrow", "rule:wide", basis="proof")]


class Walks(unittest.TestCase):
    def test_a_change_reaches_direct_and_indirect_targets_with_the_edge_that_says_so(self):
        found = ot.reach(CHAIN, ["tool:tool.py"])
        by = {row["node"]: row for row in found["rows"]}
        self.assertEqual({k: v["depth"] for k, v in by.items()},
                         {"app:vendor/tool.py": 1, "relay:vendor/tool.py": 2, "app:tests/test_tool.py": 2})
        self.assertEqual(by["relay:vendor/tool.py"]["via"], ["tool:tool.py", "app:vendor/tool.py", "relay:vendor/tool.py"])
        self.assertEqual(by["relay:vendor/tool.py"]["edge"]["lock"], "relay:vendor.lock.json")

    def test_an_unrelated_or_unknown_start_asks_for_nothing(self):
        self.assertEqual(ot.reach(CHAIN, ["relay:vendor/tool.py"])["rows"], [])
        found = ot.reach(CHAIN, ["nowhere:x"])
        self.assertEqual((found["rows"], found["unknown"]), ([], ["nowhere:x"]))

    def test_a_guess_is_shown_but_decides_nothing_downstream(self):
        edges = CHAIN + [e("verified_by", "app:receipt.json", "app:report.md")]
        found = ot.reach(edges, ["web:"])
        self.assertEqual((found["rows"], [c["node"] for c in found["candidates"]]), ([], ["app:receipt.json"]))

    def test_why_walks_back_and_one_guess_keeps_the_chain_from_reading_as_proven(self):
        edges = [e("derived_from", "data", "judgement", basis="observed"), e("supports", "judgement", "verdict", basis="proof"),
                 e("derived_from", "rumour", "data", basis="hypothesis")]
        rows = ot.why(edges, "verdict")["rows"]
        self.assertEqual([(r["edge"]["source"], r["depth"], r["weakest"]) for r in rows],
                         [("judgement", 1, "proof"), ("data", 2, "observed"), ("rumour", 3, "hypothesis")])
        shallow = ot.why(edges, "verdict", depth=1)
        self.assertEqual((len(shallow["rows"]), shallow["cut"]), (1, True))  # says it stopped, not that nothing is there
        self.assertEqual(ot.why(edges, "rumour"), {"node": "rumour", "rows": [], "cut": False, "truncated": False})

    def test_walks_agree_with_brute_force_on_random_graphs(self):
        seed = random.SystemRandom().randrange(1 << 32)
        rng = random.Random(seed)
        for _ in range(60):
            names = [f"n{i}" for i in range(rng.randrange(2, 9))]
            edges = [e("k", rng.choice(names), rng.choice(names)) for _ in range(rng.randrange(0, 14))]
            start = rng.choice(names)
            closure, grew = {start}, True
            while grew:
                grew = False
                for edge in edges:
                    if edge["source"] in closure and edge["target"] not in closure:
                        closure.add(edge["target"])
                        grew = True
            self.assertEqual({r["node"] for r in ot.reach(edges, [start])["rows"]}, closure - {start}, f"seed={seed}")
            for row in ot.reach(edges, [start])["rows"]:  # every chain is a real path of that length
                self.assertEqual(len(row["via"]), row["depth"] + 1, f"seed={seed}")
                self.assertTrue(all(any(x["source"] == a and x["target"] == b for x in edges)
                                    for a, b in zip(row["via"], row["via"][1:])), f"seed={seed}")
            has_cycle = any(edge["source"] in {r["node"] for r in ot.reach(edges, [edge["target"]])["rows"]} | {edge["target"]}
                            for edge in edges)
            self.assertEqual(ot.order(edges)["cycle"] is not None, has_cycle, f"seed={seed}")


class CyclesAndOrder(unittest.TestCase):
    def test_a_cycle_is_reported_and_the_rest_is_still_walked_and_ordered(self):
        edges = [e("derived_from", "a:x", "a:y"), e("derived_from", "a:y", "a:x"), e("derived_from", "b:p", "b:q")]
        self.assertEqual([r["node"] for r in ot.reach(edges, ["b:p"])["rows"]], ["b:q"])
        self.assertEqual([r["node"] for r in ot.reach(edges, ["a:x"])["rows"]], ["a:y"])
        self.assertEqual(ot.order(edges[2:]), {"batches": [["b:p"], ["b:q"]], "cycle": None, "blocked": []})
        found = ot.order(edges + [e("derived_from", "a:y", "a:z")])
        self.assertEqual(found["batches"], [["b:p"], ["b:q"]])  # the cycle stops itself and what waits on it, nothing else
        self.assertEqual((set(found["cycle"]), found["blocked"]), ({"a:x", "a:y"}, ["a:x", "a:y", "a:z"]))

    def test_order_puts_sources_first_keeps_same_numbers_apart_and_includes_lone_nodes(self):
        edges = [e("depends_on", "tool:#5", "app:#5"), e("depends_on", "app:#5", "app:#6")]
        self.assertEqual(ot.order(edges, nodes=["relay:#5"])["batches"], [["relay:#5", "tool:#5"], ["app:#5"], ["app:#6"]])


class Findings(unittest.TestCase):
    def test_bad_shape_unknown_basis_missing_reference_and_two_contents_are_found(self):
        edges = [e("vendor", "a", "b", lock="r", pin="1"), e("vendor", "a", "b", lock="r", pin="2"),
                 e("vendor", "a", "ghost"), {"kind": "vendor", "source": "a"}, e("vendor", "a", "b", lock="r2", basis="certain")]
        kinds = sorted(f["kind"] for f in ot.check(edges, nodes=["a", "b"]))
        self.assertEqual(kinds, ["basis", "duplicate-id", "missing-reference", "shape"])

    def test_the_same_statement_at_another_time_is_another_observation(self):
        edges = [e("observed_in", "run", "case", lock="r", observed_at="2026-10-01", state="failure"),
                 e("observed_in", "run", "case", lock="r", observed_at="2026-10-02", state="success")]
        self.assertEqual(ot.check(edges), [])  # the retry does not replace the first failure

    def test_ladder_counts_what_is_proven_and_what_is_only_seen(self):
        found = ot.ladder(CHAIN)
        self.assertEqual(found["basis"], {"hypothesis": 1, "derived": 1, "observed": 2, "proof": 1})
        self.assertEqual(found["kinds"]["implies"], {"edges": 1, "proof": 1})
        self.assertEqual(found["kinds"]["vendor"], {"edges": 2, "proof": 0})


class CommandLine(unittest.TestCase):
    def run_cli(self, data, *argv):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "graph.json"
            path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = ot.main([argv[0], str(path), *argv[1:]])
        return code, out.getvalue()

    def test_exit_codes_separate_answered_needs_a_look_and_input_error(self):
        graph = {"edges": CHAIN, "items": [{"id": "a"}, {"id": "a", "x": 1}]}
        code, out = self.run_cli(graph, "reach", "tool:tool.py")
        self.assertEqual((code, len(json.loads(out)["rows"])), (0, 3))
        self.assertEqual(self.run_cli(graph, "reach", "nowhere:x")[0], 2)
        code, out = self.run_cli(graph, "keys", "id")
        self.assertEqual((code, json.loads(out)["id"]["verdict"]), (2, "collides"))
        cycle = {"edges": [e("k", "a", "b"), e("k", "b", "a"), e("other", "c", "c")]}
        code, out = self.run_cli(cycle, "cycles", "k")
        self.assertEqual((code, json.loads(out)), (2, [["a", "b", "a"]]))
        self.assertEqual(self.run_cli(cycle, "cycles", "absent"), (0, "[]\n"))
        self.assertEqual(self.run_cli(graph, "ladder")[0], 0)
        self.assertEqual(self.run_cli({"edges": [e("k", "a", "b"), e("k", "b", "a")]}, "order")[0], 2)
        self.assertEqual(self.run_cli("{not json", "check")[0], 1)
        self.assertEqual(self.run_cli({"edges": [{"kind": "k"}]}, "reach", "a")[0], 1)
        with self.assertRaises(SystemExit):  # argparse: why needs a node
            self.run_cli(graph, "why")

    def test_core_cli_consumes_shared_typed_graph_nodes(self):
        graph = {"nodes": [{"id": "a", "type": "Snapshot"}, {"id": "b"},
                           {"id": "isolated"}], "edges": [e("next", "a", "b")]}
        code, out = self.run_cli(graph, "check")
        self.assertEqual((code, json.loads(out)), (0, []))
        plain = {**graph, "nodes": ["a", "b", "isolated"]}
        self.assertEqual(self.run_cli(graph, "order"), self.run_cli(plain, "order"))
        for invalid in ([{"id": "a"}, {"id": "a"}], [{"type": "missing"}],
                        [True], {"id": "a"}, [""]):
            with self.subTest(invalid=invalid):
                self.assertEqual(self.run_cli({**graph, "nodes": invalid}, "check")[0], 1)
        missing = {**graph, "nodes": [{"id": "a"}]}
        code, out = self.run_cli(missing, "check")
        self.assertEqual(code, 2)
        self.assertTrue(any(row["kind"] == "missing-reference" for row in json.loads(out)))

    def test_output_is_the_same_for_the_same_input_in_any_edge_order(self):
        shuffled = list(reversed(CHAIN))
        self.assertEqual(self.run_cli({"edges": CHAIN}, "reach", "tool:tool.py")[1],
                         self.run_cli({"edges": shuffled}, "reach", "tool:tool.py")[1])
