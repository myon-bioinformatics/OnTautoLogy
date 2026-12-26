"""wave_relations と check_wave_report を、TOO と TOL の checkout なしで通す。

実物の CLI は wave-relations.yml の examples ジョブで一度だけ固定コミットから実行し、
check_wave_report.py が公開 JSON と完全照合する。ここはパスの切り方、
CLI の失敗、辺数が合わないときの停止、公開 JSON の回帰を見る。
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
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
            report.assert_called_once_with("too/otl-relations.toon")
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
        self.assertEqual(wr.as_relative("too/otl-relations.toon"), Path("too/otl-relations.toon"))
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

    def test_coverage_names_no_onto_root(self):
        # 📦 TaxOntOy runs on its pinned copy of ONTO's graph procedures; there is no ONTO root to pass.
        script = ROOT / "too/taxontoy.py"
        with patch.object(wr, "checkout_script", return_value=script) as checkout, \
                patch.object(wr, "run_cli", return_value={"ok": True}) as run:
            self.assertEqual(wr.coverage_cli(Path("too/otl-relations.toon")), {"ok": True})
            checkout.assert_called_once_with("too", "taxontoy.py")
            run.assert_called_once_with([
                str(script), "coverage", "too/otl-relations.toon",
                "--strict", "--format", "json",
                *[arg for profile in wr.PROFILES for arg in
                  ("--graph", f"{profile}={(wr.EXPORTS / (profile + '.json')).as_posix()}")],
            ])

    def test_summarize_uses_explicit_classification_option(self):
        script = ROOT / "tol/topontology.py"
        with patch.object(wr, "checkout_script", return_value=script) as checkout, \
                patch.object(wr, "run_cli", return_value={"ok": True}) as run:
            for profile in wr.PROFILES:
                with self.subTest(profile=profile):
                    self.assertEqual(wr.summarize_cli(Path("too/otl-relations.toon"), profile), {"ok": True})
                    checkout.assert_called_with("tol", "topontology.py")
                    run.assert_called_with([
                        str(script), (wr.EXPORTS / f"{profile}.json").as_posix(),
                        profile, "--classification", "too/otl-relations.toon",
                    ])
            self.assertEqual(run.call_count, len(wr.PROFILES))

    def test_report_stops_when_the_tol_counts_disagree(self):
        table = {
            "audit": {"dependsOn": "dependency"},
            "concepts": {"narrower": "hierarchy"},
            "cases": {"candidate": "hypothesis"},
        }
        # 📜 TaxOntOy's original is TOON; a JSON table reads the same.
        for name, text in (("table.toon", wr.json_structure.dump_toon(table)), ("table.json", json.dumps(table))):
            with self.subTest(name):
                self._report_from(table, name, text)

    def _report_from(self, table, name, text):
        with tempfile.TemporaryDirectory() as directory, patch.object(wr, "EXPORTS", Path(directory) / "exports"):
            path = Path(directory) / name
            path.write_text(text, encoding="utf-8")
            self.assertEqual(wr.read_table(path), table)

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


    def test_live_onto_source_allows_only_verified_digest_drift(self):
        script = ROOT / "examples/check_wave_report.py"
        published = ROOT / "examples/wave-profiles.json"
        original = published.read_bytes()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "graph_algorithms.py"
            source.write_bytes(b"# changed source for receipt regression\n")
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            path = root / "report.json"

            def check(report, live_source=None):
                path.write_text(json.dumps(report), encoding="utf-8")
                args = [str(path)]
                if live_source is not None:
                    args.extend(["--live-onto-source", str(live_source)])
                result = run_cli(script, *args, python_options=("-S",))
                self.assertEqual(published.read_bytes(), original)
                return result

            frozen = json.loads(original)
            self.assertNotEqual(frozen["taxontoy"]["onto"]["sha256"], digest)
            self.assertEqual(check(frozen).returncode, 0)
            observed = json.loads(original)
            observed["taxontoy"]["onto"]["sha256"] = digest
            self.assertNotEqual(check(observed).returncode, 0)
            live = check(observed, source)
            self.assertEqual(live.returncode, 0, live.stderr)
            self.assertIn("frozen report unchanged", live.stderr)
            stale = check(frozen, source)
            self.assertNotEqual(stale.returncode, 0)
            self.assertIn("ONTO source sha256 mismatch", stale.stderr)
            missing = check(observed, root / "missing.py")
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("ONTO source unavailable", missing.stderr)
            for label, keys, value in (
                    ("metric", ("waves", "audit", "classes", "dependency", "edges"), 0),
                    ("path", ("taxontoy", "onto", "path"), "different.py"),
                    ("other digest", ("waves", "audit", "provenance", "graph", "sha256"), "0" * 64)):
                with self.subTest(label=label):
                    changed = json.loads(json.dumps(observed))
                    row = changed
                    for key in keys[:-1]:
                        row = row[key]
                    self.assertNotEqual(row[keys[-1]], value)
                    row[keys[-1]] = value
                    result = check(changed, source)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("一致しません", result.stderr)
            missing_wave = json.loads(json.dumps(observed))
            del missing_wave["waves"]["cases"]
            result = check(missing_wave, source)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("一致しません", result.stderr)


class WaveTransportContract(unittest.TestCase):
    def test_delta_reads_exact_bytes_from_the_commit_it_advertises(self):
        ci = load_vendored("ontautology_ci_checks", "scripts/ci_checks.py")
        binary = ci.cli_args.run_command_bytes
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            checkout = root / "checkout"
            checkout.mkdir()
            def git(*args):
                return binary(ci.cli_args.Command([
                    "git", "-c", "core.autocrlf=false", "-c", "user.name=Test",
                    "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false",
                    *args]), cwd=checkout).stdout

            git("init", "-q")
            path = checkout / "examples/wave-profiles.json"
            path.parent.mkdir()
            # Keep CRLF, LF, UTF-8 and the final newline exactly as committed.
            original = '{\r\n  "name": "基準",\n  "value": 1\r\n}\n'.encode("utf-8")
            path.write_bytes(original)
            git("add", "examples/wave-profiles.json")
            git("commit", "-qm", "first snapshot")
            first = git("rev-parse", "HEAD").decode("ascii").strip()
            self.assertEqual(git("show", f"{first}:examples/wave-profiles.json"), original)
            path.write_bytes(b'{"value":2}\n')
            git("add", "examples/wave-profiles.json")
            git("commit", "-qm", "next snapshot")
            later = git("rev-parse", "HEAD").decode("ascii").strip()
            self.assertNotEqual(first, later)
            git("checkout", "-q", "--detach", first)
            report = root / "report.json"
            target = b'{"value":"' + b"x" * 200 + b'"}\n'
            report.write_bytes(target)
            staging = root / "stage"
            output = root / "github-output"
            summary = root / "summary"
            commands = []
            def capture(command, **kwargs):
                argv = list(command.argv)
                commands.append(argv)
                result = binary(command, **kwargs)
                if argv[:2] == ["git", "rev-parse"]:
                    # A concurrent checkout after resolving HEAD must not
                    # change the blob selected or the advertised base commit.
                    git("checkout", "-q", "--detach", later)
                return result

            calls = []
            def codec(command, **kwargs):
                argv = list(command.argv)
                calls.append(argv)
                if "snapshot" in argv:
                    base = Path(argv[argv.index("--base") + 1])
                    self.assertEqual(base.read_bytes(), original)
                    out = Path(argv[argv.index("--output") + 1])
                    out.write_bytes(b"packet" if "encode" in argv else target)
                else:
                    self.assertEqual(Path(argv[2]).name, "check_wave_report.py")
                    self.assertEqual(Path(argv[2]).parent.name, "examples")
                    self.assertEqual(argv[3:-1], [
                        "--live-onto-source", str(checkout / "too/taxolib/graph_algorithms.py")])
                    self.assertEqual(Path(argv[-1]).read_bytes(), target)
                return SimpleNamespace(returncode=0, stdout="", stderr="")

            with patch.object(ci, "ROOT", checkout), \
                    patch.object(ci.cli_args, "run_command_bytes", side_effect=capture), \
                    patch.object(ci.cli_args, "run_command", side_effect=codec), \
                    patch.dict(os.environ, {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}):
                self.assertEqual(ci._cmd_verify_wave_delta(SimpleNamespace(
                    temp_dir=staging, report=report, talkcompress="talkcompress.py")), 0)
            self.assertEqual(commands, [
                ["git", "rev-parse", "--verify", "HEAD^{commit}"],
                ["git", "show", f"{first}:examples/wave-profiles.json"],
            ])
            self.assertEqual(len(calls), 3)
            self.assertEqual(output.read_text(encoding="utf-8"), f"base_commit={first}\navailable=true\n")
            self.assertEqual(git("rev-parse", "HEAD").decode("ascii").strip(), later)
            self.assertEqual(report.read_bytes(), target)

    def test_delta_skips_oversized_inputs_without_staging(self):
        ci = load_vendored("ontautology_ci_checks", "scripts/ci_checks.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            report = root / "report.json"
            output = root / "github-output"
            summary = root / "summary"
            for name, base_size, report_size in (
                    ("base", 262145, 1), ("report", 1, 262145)):
                with self.subTest(name=name):
                    report.write_bytes(b"x" * report_size)
                    staging = root / name
                    revision = SimpleNamespace(stdout=b"a" * 40 + b"\n")
                    blob = SimpleNamespace(stdout=b"x" * base_size)
                    with patch.object(ci.cli_args, "run_command_bytes", side_effect=[revision, blob]), \
                            patch.object(ci.cli_args, "run_command", side_effect=AssertionError("codec launched")), \
                            patch.dict(os.environ, {"GITHUB_OUTPUT": str(output), "GITHUB_STEP_SUMMARY": str(summary)}):
                        self.assertEqual(ci._cmd_verify_wave_delta(SimpleNamespace(
                            temp_dir=staging, report=report, talkcompress="talkcompress.py")), 0)
                    self.assertFalse(staging.exists())
                    self.assertFalse(output.exists())
            self.assertEqual(summary.read_text(encoding="utf-8").count("snapshot limit."), 2)

    def test_delta_propagates_git_failure_before_transport(self):
        ci = load_vendored("ontautology_ci_checks", "scripts/ci_checks.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            revision = SimpleNamespace(stdout=b"a" * 40 + b"\n")
            failure = subprocess.CalledProcessError(128, ["git", "show"], stderr=b"missing blob\n")
            with patch.object(ci.cli_args, "run_command_bytes", side_effect=[revision, failure]), \
                    patch.object(ci.cli_args, "run_command", side_effect=AssertionError("codec launched")):
                self.assertEqual(ci._cmd_verify_wave_delta(SimpleNamespace(
                    temp_dir=root / "stage", report=root / "report.json",
                    talkcompress="talkcompress.py")), 128)
            self.assertFalse((root / "stage").exists())

    def test_existing_wave_workflow_reuses_public_entry_and_preserves_gate(self):
        workflow = (ROOT / ".github/workflows/wave-relations.yml").read_text(encoding="utf-8")
        helper = (ROOT / "scripts/ci_checks.py").read_text(encoding="utf-8")
        self.assertIn("repository: myon-bioinformatics/TalkCompress\n          ref: main", workflow)
        self.assertIn("repository: myon-bioinformatics/TalkCompress", workflow)
        self.assertIn("talkcompress.py\n            RulePeerCodec/snapshot_delta.py", workflow)
        self.assertIn("scripts/ci_checks.py build-wave-report --input too/otl-relations.toon --output report.json", workflow)
        self.assertIn("scripts/ci_checks.py verify-wave-delta --report report.json --talkcompress .test-deps/TalkCompress/talkcompress.py", workflow)
        self.assertLess(workflow.index("build-wave-report"), workflow.index("Verify optional relation-profile delta"))
        self.assertEqual(helper.count('"snapshot", "--mode"'), 2)
        self.assertIn('"git", "rev-parse", "--verify", "HEAD^{commit}"', helper)
        self.assertIn('f"{head_sha}:examples/wave-profiles.json"', helper)
        self.assertIn('base_path.write_bytes(base_bytes)', helper)
        self.assertIn('report_path.read_bytes() != restored_path.read_bytes()', helper)
        self.assertIn('examples/check_wave_report.py', helper)
        self.assertIn("steps.delta.outcome == 'success' && steps.delta.outputs.available == 'true'", workflow)
        self.assertIn('name: wave-profile-update-${{ steps.delta.outputs.base_commit }}', workflow)
        self.assertNotIn("workflow_dispatch:", workflow)


if __name__ == "__main__":
    unittest.main()
