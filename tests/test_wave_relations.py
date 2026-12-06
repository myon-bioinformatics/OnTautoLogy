"""wave_relations と check_wave_report を、TOO と TOL の checkout なしで通す。

実物の CLI は wave-relations.yml の examples ジョブで一度だけ固定コミットから実行し、
check_wave_report.py が公開 JSON と完全照合する。ここはパスの切り方、
CLI の失敗、辺数が合わないときの停止、公開 JSON の回帰を見る。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from examples import wave_relations as wr  # noqa: E402
from examples.sibling_format import classification, relation_groups  # noqa: E402


from tautolib import load_vendored


run_cli = load_vendored("ontautology_cli_args", "vendor/cli_args.py").run_cli


class WaveRelationTests(unittest.TestCase):
    def test_omitted_table_uses_only_the_pinned_short_path(self):
        import io
        from contextlib import redirect_stderr, redirect_stdout
        with patch.object(wr, "report", return_value={"ok": True}) as report:
            with redirect_stdout(io.StringIO()):
                self.assertEqual(wr.main([]), 0)
            report.assert_called_once_with("too/otl-relations.json")
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(wr, "report", side_effect=ValueError("分類表がない")):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = wr.main([])
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(stderr.getvalue(), "wave_relations: 分類表がない\n")
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.object(wr, "report", return_value={"ok": True}):
            with redirect_stdout(stdout), redirect_stderr(stderr):
                code = wr.main(["given.json"])
        self.assertEqual(code, 0)
        self.assertIn('"ok": true', stdout.getvalue())
        script = ROOT / "examples" / "wave_relations.py"
        missing = run_cli(
            script, "missing-classification.json",
            python_options=("-S",), cwd=ROOT,
        )
        self.assertEqual(missing.returncode, 1)
        self.assertNotIn("Traceback", missing.stderr)
        self.assertEqual(missing.stderr.count("\n"), 1)
        self.assertTrue(missing.stderr.startswith("wave_relations: "))

    def test_checkout_does_not_fall_back_to_unpinned_siblings(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            for short, old_name, script in (("too", "TaxOntOy", "taxontoy.py"),
                                             ("tol", "TopOntoLogy", "topontology.py")):
                with self.subTest(short=short):
                    sibling = folder / old_name / script
                    sibling.parent.mkdir()
                    sibling.write_text("", encoding="utf-8")
                    with self.assertRaisesRegex(FileNotFoundError, "missing pinned checkout script"):
                        wr.checkout_script(short, script, base=folder)
                    pinned = folder / short / script
                    pinned.parent.mkdir()
                    pinned.write_text("", encoding="utf-8")
                    self.assertEqual(wr.checkout_script(short, script, base=folder), pinned)
                    pinned.unlink()
                    with self.assertRaises(FileNotFoundError):
                        wr.checkout_script(short, script, base=folder)

    def test_paths_stay_relative_inside_the_checkout(self):
        self.assertEqual(wr.as_relative("too/otl-relations.json"), Path("too/otl-relations.json"))
        self.assertEqual(wr.as_relative((ROOT / "README.md").resolve()), Path("README.md"))
        outside = Path(tempfile.gettempdir()).resolve()
        self.assertEqual(wr.as_relative(outside), outside)

    def test_cli_returns_json_and_surfaces_a_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            ok = folder / "ok.py"
            ok.write_text("import json\nprint(json.dumps({'ok': True}))\n", encoding="utf-8")
            self.assertIs(wr.cli_args, load_vendored("ontautology_cli_args", "vendor/cli_args.py"))
            with patch.object(wr.cli_args, "run_cli", wraps=run_cli) as shared:
                self.assertEqual(wr.run_cli([str(ok)]), {"ok": True})
                shared.assert_called_once_with(str(ok), python_options=("-S",), cwd=ROOT)
            bad = folder / "bad.py"
            bad.write_text("import sys\nsys.stderr.write('nope\\n')\nraise SystemExit(1)\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "nope"):
                wr.run_cli([str(bad)])
            silent = folder / "silent.py"
            silent.write_text("raise SystemExit(1)\n", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "exited 1"):
                wr.run_cli([str(silent)])
            malformed = folder / "malformed.py"
            malformed.write_text("print('not JSON')\n", encoding="utf-8")
            with self.assertRaises(json.JSONDecodeError):
                wr.run_cli([str(malformed)])

    def test_report_stops_when_the_tol_counts_disagree(self):
        table = {
            "audit": {"dependsOn": "dependency"},
            "concepts": {"narrower": "hierarchy"},
            "cases": {"candidate": "hypothesis"},
        }
        with tempfile.TemporaryDirectory() as directory, patch.object(wr, "EXPORTS", Path(directory) / "exports"):
            path = Path(directory) / "table.json"
            path.write_text(json.dumps(table), encoding="utf-8")

            def matching(classification_path, profile):
                graph = json.loads((ROOT / wr.EXPORTS / f"{profile}.json").read_text(encoding="utf-8"))
                groups = relation_groups(graph, classification(table)[profile])
                return {"classes": {name: {"edges": count} for name, count in groups["classes"].items()},
                        "unclassified_edges": groups["unclassified"], "profile": profile}

            with patch.object(wr, "coverage_cli", return_value={"ok": True}) as covered, \
                    patch.object(wr, "summarize_cli", side_effect=matching):
                found = wr.report(path)
            self.assertEqual(covered.call_count, 1)
            self.assertEqual(set(found["waves"]), set(table))
            self.assertIn("K002-share-only", found["case_status"])
            with patch.object(wr, "coverage_cli", return_value={"ok": True}), \
                    patch.object(wr, "summarize_cli", return_value={"classes": {}, "unclassified_edges": -1}):
                with self.assertRaisesRegex(RuntimeError, "一致しません"):
                    wr.report(path)


class CheckWaveReportTests(unittest.TestCase):
    def test_published_profile_passes_and_a_changed_count_fails(self):
        script = ROOT / "examples/check_wave_report.py"
        published = ROOT / "examples/wave-profiles.json"
        ok = run_cli(script, str(published), python_options=("-S",))
        self.assertEqual(ok.returncode, 0, ok.stderr)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.json"
            report = json.loads(published.read_text(encoding="utf-8"))
            report["waves"]["audit"]["classes"]["dependency"]["edges"] = 0
            path.write_text(json.dumps(report), encoding="utf-8")
            bad = run_cli(script, str(path), python_options=("-S",))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("一致しません", bad.stderr + bad.stdout)


class WaveTransportContract(unittest.TestCase):
    def test_existing_wave_workflow_reuses_public_entry_and_preserves_gate(self):
        workflow = (ROOT / ".github/workflows/wave-relations.yml").read_text(encoding="utf-8")
        helper = (ROOT / "scripts/ci_checks.py").read_text(encoding="utf-8")
        self.assertIn("repository: myon-bioinformatics/TalkCompress\n          ref: main", workflow)
        self.assertIn("repository: myon-bioinformatics/TalkCompress", workflow)
        self.assertIn("talkcompress.py\n            RulePeerCodec/snapshot_delta.py", workflow)
        self.assertIn("scripts/ci_checks.py build-wave-report --input too/otl-relations.json --output report.json", workflow)
        self.assertIn("scripts/ci_checks.py verify-wave-delta --report report.json --talkcompress .test-deps/TalkCompress/talkcompress.py", workflow)
        self.assertLess(workflow.index("build-wave-report"), workflow.index("Verify optional relation-profile delta"))
        self.assertEqual(helper.count('"snapshot", "--mode"'), 2)
        self.assertIn('"git", "show", "HEAD:examples/wave-profiles.json"', helper)
        self.assertIn('report_path.read_bytes() != restored_path.read_bytes()', helper)
        self.assertIn('examples/check_wave_report.py', helper)
        self.assertIn("steps.delta.outcome == 'success' && steps.delta.outputs.available == 'true'", workflow)
        self.assertIn('name: wave-profile-update-${{ steps.delta.outputs.base_commit }}', workflow)
        self.assertNotIn("workflow_dispatch:", workflow)


if __name__ == "__main__":
    unittest.main()
