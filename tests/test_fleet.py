"""Fleet contracts through the parent's shared checks (vendor/fleet_check.py): lock, action pins, Node entry.

Node runs every tool through vendor/py_launch.cjs, so no per-tool .mjs/.cjs wrapper is kept here.
"""
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import ontautology as ot  # noqa: E402
from ontautology_shared._onto import ontology  # noqa: E402
from tautolib import gh_audit as ga  # noqa: E402


from tautolib import load_vendored


fleet = load_vendored("ontautology_fleet_check", "vendor/fleet_check.py")
cli_args = load_vendored("ontautology_cli_args", "vendor/cli_args.py")

EXAMPLE = ROOT / "examples/audit-20261114.json"
needs_node = unittest.skipIf(fleet.node() is None, "Node 26+ not available (set NODE)")


def launch(*args):
    """``node vendor/py_launch.cjs --env-var PYTHON ARGS`` with PYTHON set to this interpreter."""
    env = {**os.environ, "PYTHON": sys.executable, "PYTHONIOENCODING": "utf-8"}
    env.pop("PY_LAUNCH_ERROR_FORMAT", None)
    return cli_args.run_command(
        cli_args.Command((fleet.node(), str(ROOT / "vendor/py_launch.cjs"), "--env-var", "PYTHON", *args)),
        cwd=ROOT, env=env, encoding="utf-8", timeout=120,
    )


class FleetContracts(unittest.TestCase):
    def test_vendor_loading_delegates_to_locked_cli_args(self):
        from unittest.mock import patch

        provider = load_vendored("ontautology_cli_args", "vendor/cli_args.py")
        with patch.object(provider, "load_vendored", wraps=provider.load_vendored) as delegate:
            self.assertIs(load_vendored("ontautology_fleet_check", "vendor/fleet_check.py"), fleet)
            delegate.assert_called_with("ontautology_fleet_check", ROOT / "vendor/fleet_check.py")  # after the cli_args bootstrap itself

    def test_vendor_lock_matches_checked_in_bytes(self):
        onto_dir = Path("ontautology_shared/_onto")
        onto_sources = {(onto_dir / name).as_posix(): (f"myon-bioinformatics/{repository}", upstream) for name, repository, upstream in (
            ("ontology.py", "ONTO", "ontolib/ontology.py"), ("knowledgegraph.py", "ONTO", "ontolib/knowledgegraph.py"),
            ("graph_algorithms.py", "ONTO", "ontolib/graph_algorithms.py"), ("LICENSE", "ONTO", "LICENSE"),
            ("graph_query.py", "QueRyu", "queryulib/graph_query.py"), ("QueRyu-LICENSE", "QueRyu", "LICENSE"))}  # 🔗 ONTO's transfer imports it
        trace_sources = {
            "tests/branch_trace.py": ("myon-bioinformatics/xprobe", "scripts/branch_trace.py"),
            "tests/xprobe-LICENSE": ("myon-bioinformatics/xprobe", "LICENSE"),
        }
        shared_conditions, toolchain = "ontautology_shared/pyth_conditions.py", "formal/lean-toolchain"
        observation_sources = {
            "ontautology_shared/xprobe.py": ("myon-bioinformatics/xprobe", "xprobe.py"),
            "ontautology_shared/gh_identity.py": ("myon-bioinformatics/gh_identity", "gh_identity.py"),
        }
        # 📜 Ironmate's strict JSON/TOON reader with its pinned codec (TaxOntOy's table is a TOON original).
        codec_sources = {f"vendor/toon_format/{name}": ("toon-format/toon-python", f"src/toon_format/{name}")
                         for name in ("__init__.py", "_api.py", "_decoder.py", "_encoder.py", "_errors.py", "_text.py")}
        codec_sources["vendor/toon_format/LICENSE"] = ("toon-format/toon-python", "LICENSE")
        rows = fleet.check_lock(ROOT, sources={
            **codec_sources,
            "vendor/json_structure.py": ("myon-bioinformatics/Ironmate", "ironlib/json_structure.py"),
            "vendor/Ironmate-LICENSE": ("myon-bioinformatics/Ironmate", "LICENSE"),
            **onto_sources,
            **trace_sources,
            **observation_sources,
            shared_conditions: ("myon-bioinformatics/PythDRagoras", "pythlib/conditions.py"),
            toolchain: (fleet.PARENT, "tests/fixtures/lean/lean-toolchain"),
            "vendor/pythdragoras.py": ("myon-bioinformatics/PythDRagoras", "pythdragoras.py"),
            "vendor/PythDRagoras-LICENSE": ("myon-bioinformatics/PythDRagoras", "LICENSE"),
            "vendor/py_launch.cjs": (fleet.PARENT, "tools/py_launch.cjs"),
            "vendor/fleet_check.py": (fleet.PARENT, "tools/fleet_check.py"),
            "AGENTS.md": (fleet.PARENT, "templates/agents/OnTautoLogy.md"),
            "vendor/myon-bioinformatics-LICENSE": (fleet.PARENT, "LICENSE"),
            "vendor/cli_args.py": ("myon-bioinformatics/cli_args", "cli_args.py"),
            "vendor/cli_args-LICENSE": ("myon-bioinformatics/cli_args", "LICENSE"),
        })
        self.assertEqual(sorted(set(rows) - set(onto_sources) - set(trace_sources) - set(observation_sources) - set(codec_sources) - {shared_conditions, toolchain, "AGENTS.md"}), sorted(str(p.relative_to(ROOT).as_posix()) for p in (ROOT / "vendor").iterdir()
                                              if p.is_file()))

    def test_generic_onto_functions_are_not_reexported_or_copied(self):
        self.assertFalse(hasattr(ot, "cycles"))
        self.assertFalse(hasattr(ot, "key_report"))
        self.assertNotIn("cycles", ot.__all__)
        self.assertNotIn("key_report", ot.__all__)

    def test_workflow_actions_are_pinned_by_full_sha_with_version(self):
        self.assertTrue(fleet.check_actions(ROOT))

    def test_ci_provisions_node_before_tests(self):
        job = fleet.workflow_job(ROOT, "test", node_floor=26)
        self.assertLess(job.index("actions/setup-node@"), job.index("-m pytest"))
        self.assertNotIn("node_major=", job)

    def test_no_per_tool_wrapper_and_readme_documents_the_direct_command(self):
        self.assertEqual(sorted(p.name for p in ROOT.glob("*.[cm]js")), [])
        self.assertIn("node vendor/py_launch.cjs -- ontautology.py", (ROOT / "README.md").read_text(encoding="utf-8"))


@needs_node
class NodeEntry(unittest.TestCase):
    def test_node_matches_python(self):
        cases = {"help": (["--help"], 0), "bogus": (["bogus"], 2), "not-a-graph": (["check", str(EXAMPLE)], 1)}
        for name, (args, expected) in cases.items():
            with self.subTest(case=name):
                via_node, via_python = fleet.node_parity(ROOT, "ontautology.py", "PYTHON", *args)
                self.assertEqual(via_python[0], expected, via_python[2])
                self.assertEqual(via_node, via_python)

    def test_concept_definitions_through_node_are_the_python_answer(self):
        corpus = str(ROOT / "examples/concepts.jsonl#concepts-20261115")
        for tool, args in (("ontautology.py", ("define", corpus, "ギター")), ("tools/tautology.py", ("rules", corpus))):
            with self.subTest(tool=tool):
                via_node, via_python = fleet.node_parity(ROOT, tool, "PYTHON", *args)
                self.assertEqual(via_python[0], 0, via_python[2])
                self.assertEqual(via_node, via_python)

    def test_stdin_audit_through_node_is_the_python_answer(self):
        document = EXAMPLE.read_text(encoding="utf-8")
        via_node, via_python = fleet.node_parity(ROOT, "tautolib/gh_audit.py", "PYTHON", "audit", "-", input=document)
        self.assertEqual(via_node, via_python)
        self.assertEqual(json.loads(via_node[1]), ga.audit([json.loads(document)]))

    def test_core_and_tools_are_callable_by_name_from_node(self):
        edges = [{"kind": "k", "source": "a", "target": "b", "basis": "proof"},
                 {"kind": "k", "source": "b", "target": "c", "basis": "hypothesis"}]
        for script, target, request, expected in (
                ("ontautology.py", "reach", [edges, ["a"]], ot.reach(edges, ["a"])),
                ("tools/tautology.py", "standing", [edges, "c"], {"node": "c", "level": "hypothesis", "edges": 2, "tautology": False}),
                ("ontautology_shared/_onto/ontology.py", "identity", [[{"id": 1}, {"id": 2}], [["id"]]], {"key": ["id"], "report": ontology.key_report([{"id": 1}, {"id": 2}], [("id",)])}),
                ("ontautology_shared/_onto/graph_algorithms.py", "topological_order", [edges], {"order": ["a", "b", "c"], "cycle": None}),
                ("ontautology_shared/_onto/graph_algorithms.py", "edge_directed_cycle", [[["a", "r", "b"], ["b", "r", "a"]]], [0, 1])):
            with self.subTest(script=script, target=target):
                done = launch("--call", target, "--", script, *(json.dumps(arg) for arg in request))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(json.loads(done.stdout), json.loads(json.dumps(expected)))

    def test_vendored_launcher_keeps_its_contract(self):
        fleet.launcher_contract(ROOT)




class SharedJUnitHandoffTests(unittest.TestCase):
    def _assert_lineage_handoff(self, job):
        # Match the producer command and artifact contract, not display labels.
        command = "uv run --no-project --python 3.12 --with pytest==9.1.1 python -m pytest -q tests/test_ironmate_tracking.py tests/test_z_graphs.py::CoverTests tests/test_wave_relations.py::CheckWaveReportTests tests/test_wave_relations.py::WaveTransportContract::test_delta_reads_exact_bytes_from_the_commit_it_advertises --junitxml=reports/ironmate-py3.12.xml"
        steps = job.split("\n      - ")
        producers = [step for step in steps if "        run: " + command in step.splitlines()]
        uploads = [step for step in steps if "          name: junit-ironmate-py3.12" in step.splitlines()]
        self.assertEqual(len(producers), 1, "expected one Python 3.12 JUnit producer")
        self.assertEqual(len(uploads), 1, "expected one Python 3.12 JUnit upload")
        self.assertLess(steps.index(producers[0]), steps.index(uploads[0]))
        self.assertIn("if: needs.changes.outputs.docs_only != 'true'", producers[0])
        for expected in ("if: ${{ !cancelled() && needs.changes.outputs.docs_only != 'true' }}",
                         "name: junit-ironmate-py3.12", "path: reports/ironmate-py3.12.xml",
                         "if-no-files-found: error", "retention-days: 14"):
            self.assertIn(expected, uploads[0])

    def test_lineage_handoff_survives_step_display_name_mutation(self):
        import re

        job = fleet.workflow_job(ROOT, "test")
        renamed = re.sub(r"(?m)^      - name: .+$", "      - name: Renamed display label", job)
        self.assertNotEqual(job, renamed)
        self._assert_lineage_handoff(job)
        self._assert_lineage_handoff(renamed)
        for old, new in (
                (" tests/test_z_graphs.py::CoverTests", ""),
                (" tests/test_wave_relations.py::CheckWaveReportTests", ""),
                (" tests/test_wave_relations.py::WaveTransportContract::test_delta_reads_exact_bytes_from_the_commit_it_advertises", ""),
                ("path: reports/ironmate-py3.12.xml", "path: reports/unrelated.xml"),
                ("if: ${{ !cancelled() && needs.changes.outputs.docs_only != 'true' }}", "if: false")):
            with self.subTest(removed_contract=old):
                mutated = renamed.replace(old, new)
                self.assertNotEqual(renamed, mutated)
                with self.assertRaises(AssertionError):
                    self._assert_lineage_handoff(mutated)

    def test_junit_preserves_source_redis_graph_and_intentional_skips(self):
        for job_id, command, artifact, path, upload_gate in (
            ("test", "uv run --no-project --python \"${{ matrix.python }}\" --with pytest==9.1.1 python -m pytest -q tests --junitxml=reports/junit.xml", "junit-py3.15", "reports/junit.xml", "${{ !cancelled() && needs.changes.outputs.docs_only != 'true' }}"),
            ("redis", "uv run --no-project --with redis --with pytest==9.1.1 python -m pytest -q tests/test_tools.py -k RedisCrossCheck --junitxml=reports/redis.xml", "junit-redis", "reports/redis.xml", "${{ !cancelled() }}"),
            ("graph-exchange", "uv run --extra exchange --with pytest==9.1.1 python -m pytest -q tests/test_exchange.py --junitxml=reports/graph-exchange.xml", "junit-graph-exchange-py${{ matrix.python }}", "reports/graph-exchange.xml", "${{ !cancelled() }}"),
        ):
            with self.subTest(job=job_id):
                job = fleet.workflow_job(ROOT, job_id)
                self.assertEqual(job.count(command), 1)
                self.assertNotIn("-m unittest discover", job)
                self.assertNotIn("steps.stdlib.outcome", job)
                if job_id == "test":
                    self.assertIn("name: Run tests with native JUnit", job)
                    self.assertIn("verify-installed-wheel", job)
                    self.assertIn("python -S tautolib/gh_audit.py", job)
                    # a red 3.12 floor (and only the floor) still lets the 3.15 suite and its JUnit run
                    self.assertIn("if: ${{ !cancelled() && needs.changes.outputs.docs_only != 'true' && (success() || steps.floor.outcome == 'failure') }}", job.split("name: Run tests with native JUnit", 1)[1].split("      - ", 1)[0])
                    self.assertIn("id: floor", job.split("name: Verify supported-floor evidence contracts on Python 3.12", 1)[1].split("      - ", 1)[0])
                self.assertNotIn("continue-on-error: true", job)
                upload = job.split("name: Preserve raw JUnit (including failed tests)", 1)[1]
                for expected in (f"if: {upload_gate}", f"name: {artifact}", f"path: {path}", "if-no-files-found: error", "retention-days: 14"):
                    self.assertIn(expected, upload)
        self._assert_lineage_handoff(fleet.workflow_job(ROOT, "test"))
        # One classification in `changes` feeds both lanes, so graph-exchange starts beside test, not after it.
        test = fleet.workflow_job(ROOT, "test")
        self.assertIn("    needs: [changes, follow-main]", test.splitlines())
        self.assertNotIn("classify-changes", test)
        self.assertNotIn("\n    outputs:\n", test)
        changes = fleet.workflow_job(ROOT, "changes")
        self.assertIn("if: github.event_name == 'push' || github.event_name == 'pull_request'", changes)
        self.assertEqual(changes.count('suite_paths: >-\n        {"graph-exchange":['), 1)
        graph = fleet.workflow_job(ROOT, "graph-exchange")
        self.assertIn("    needs: [changes, follow-main]", graph.splitlines())
        self.assertNotIn("needs.test.", graph)
        self.assertIn("(github.event_name == 'pull_request' && needs.changes.result == 'success' && (needs.changes.outputs.run_all == 'true' || contains(needs.changes.outputs.selected_suites, '\"graph-exchange\"')))", graph)
        self.assertIn("(github.event_name == 'push' && needs.changes.result == 'success' && needs.changes.outputs.docs_only != 'true')", graph)
        self.assertIn("OTL_EXPORT_DIR: graph-exports", graph)
        self.assertEqual(graph.count("OTL_EXPORT_DIR:"), 1)
        self.assertNotIn("graph-junit-exports", graph)
        self.assertIn("Save both database round trips", graph)
        collector = fleet.workflow_job(ROOT, "failure-identity")
        for expected in ("needs: [changes, test, redis, graph-exchange, follow-main, wave-after-follow, actionlint]", "if: ${{ !cancelled() && (((github.event_name == 'pull_request' && needs.changes.outputs.docs_only != 'true') || (github.event_name == 'push' && needs.changes.outputs.docs_only != 'true') || github.event_name == 'schedule') && github.event.schedule != '39 0-20,22-23 * * *' || contains(needs.*.result, 'failure')) }}",
                         "producer-failed: ${{ contains(needs.*.result, 'failure') }}", "expected-reports: ${{ (github.event_name == 'schedule' && needs.follow-main.result != 'success') && '[]' || format('[\"junit-py3.15/junit.xml\",\"junit-ironmate-py3.12/ironmate-py3.12.xml\"{0}{1}]', needs.redis.result != 'skipped' && ',\"junit-redis/redis.xml\"' || '', needs.graph-exchange.result != 'skipped' && ',\"junit-graph-exchange-py3.12/graph-exchange.xml\",\"junit-graph-exchange-py3.15/graph-exchange.xml\"' || '') }}",
                         "commit-sha: ${{ github.event_name != 'schedule' && github.sha || needs.follow-main.outputs.result-commit-sha }}",
                         "log-only: ${{ github.event_name == 'schedule' && needs.follow-main.result != 'success' }}", "contents: read", "actions: read",
                         "reusable-junit-identity.yml@main"):
            self.assertIn(expected, collector)
        self.assertNotIn(": write", collector)

    def _assert_sentinel_gate(self, job):
        # 🐺 Err-o-RoadRunner watches the one 3.15 suite run; 🎭 NagoyAction gates the declared propositions on its observation.
        deps, facts = ".test-deps/sentinel", "reports/sentinel/sentinel-facts.json"
        suite = "uv run --no-project --python \"${{ matrix.python }}\" --with pytest==9.1.1 python -m pytest -q tests --junitxml=reports/junit.xml"
        observed = "        if: ${{ !cancelled() && hashFiles('reports/sentinel/sentinel-facts.json') != '' }}"
        steps = job.split("\n      - ")
        run = next(i for i, step in enumerate(steps) if "          " + suite in step.splitlines())
        folded = lambda step: " ".join(line.strip() for line in step.split("        run: >-\n", 1)[1].splitlines() if line.startswith("          "))
        self.assertEqual(folded(steps[run]), (  # default --exit-mode child: the step's exit code is pytest's
            f"uv run --no-project python -S {deps}/erroroadrunner/erroroadrunner.py run --timeout 480 --summary"
            f" --junit reports/junit.xml --report-json reports/sentinel/sentinel.json --facts-json {facts}"
            ' --require "finishes=timed_out == false" --require "not_hung=hung == false"'
            f' --expect "keeps_talking=longest_silence_seconds < 120" -- {suite}'))
        gate, keep = steps[run + 1], steps[run + 2]
        self.assertIn(observed, gate.splitlines())
        self.assertNotIn("continue-on-error", gate)
        self.assertEqual(folded(gate), (
            f"uv run --no-project python -S {deps}/nagoyaction/nagoyaction.py role-report {facts} --observation run={facts}"
            ' --scope "${{ github.run_id }}/attempt-${{ github.run_attempt }}/py${{ matrix.python }}"'
            f" --onto-source {deps}/onto/onto.py --pyth-source {deps}/pythdragoras/pythlib/conditions.py"
            f" --saka-source {deps}/sakanalytics/sakalib/metrics.py --report reports/sentinel/role-report.json"))
        # Not junit-*: the collector's expected reports stay exact.
        for expected in ("uses: actions/upload-artifact@", observed.strip(), "          name: sentinel-py${{ matrix.python }}",
                         "          path: reports/sentinel/", "          if-no-files-found: error", "          retention-days: 14"):
            self.assertIn(expected, keep)
        providers = {}
        for step in steps[:run]:
            if f"          path: {deps}/" in step:
                providers[step.split("          repository: ", 1)[1].splitlines()[0]] = step
        self.assertEqual(sorted(providers), [f"myon-bioinformatics/{name}" for name in (
            "Err-o-RoadRunner", "NagoyAction", "ONTO", "PythDRagoras", "SakAnalytics")])
        for step in providers.values():  # 🔁 own sources follow main; only the files the two commands load
            for expected in ("          ref: main", "          sparse-checkout: |", "          sparse-checkout-cone-mode: false",
                             "          persist-credentials: false", "        if: needs.changes.outputs.docs_only != 'true'"):
                self.assertIn(expected, step.splitlines())

    def test_suite_runs_under_the_sentinel_and_its_propositions_gate_the_job(self):
        job = fleet.workflow_job(ROOT, "test")
        self._assert_sentinel_gate(job)
        self.assertIn(".test-deps/", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())
        gate_if = "      - name: Gate the suite observation on its declared propositions\n        if: ${{ !cancelled() && hashFiles('reports/sentinel/sentinel-facts.json') != '' }}"
        for old, new in (
                (' --require "not_hung=hung == false"', ""),
                ("run --timeout 480 --summary", "run --timeout 480 --summary --exit-mode signal"),
                (gate_if, gate_if + "\n        continue-on-error: true"),
                ("--observation run=reports/sentinel/sentinel-facts.json", "--observation run=reports/other.json"),
                ("name: sentinel-py${{ matrix.python }}", "name: junit-sentinel-py${{ matrix.python }}"),
                ("-q tests --junitxml=reports/junit.xml\n", "-q tests --junitxml=reports/junit.xml || true\n"),
                ("repository: myon-bioinformatics/PythDRagoras\n          ref: main", "repository: myon-bioinformatics/PythDRagoras\n          ref: v1")):
            with self.subTest(broken=new or old):
                mutated = job.replace(old, new)
                self.assertNotEqual(job, mutated)
                with self.assertRaises((AssertionError, StopIteration)):
                    self._assert_sentinel_gate(mutated)


class ScheduledRevisionTests(unittest.TestCase):
    def test_existing_jobs_use_exact_follow_main_commit_and_tree(self):
        ref = "${{ github.event_name != 'schedule' && github.sha || needs.follow-main.outputs.result-commit-sha }}"
        for name in ("test", "redis", "graph-exchange"):
            with self.subTest(job=name):
                block = fleet.workflow_job(ROOT, name)
                self.assertIn("follow-main", next(line for line in block.splitlines() if "needs:" in line))
                self.assertIn("github.event_name == 'schedule' && needs.follow-main.result == 'success'", block)
                self.assertIn("ref: " + ref, block)
                self.assertIn("steps.checkout.outputs.commit != needs.follow-main.outputs.result-commit-sha", block)
                self.assertIn("needs.follow-main.outputs.result-tree-sha == ''", block)
                self.assertIn("EXPECTED_TREE: ${{ needs.follow-main.outputs.result-tree-sha }}", block)
                self.assertIn("""git diff --exit-code "$EXPECTED_TREE" 'HEAD^{tree}'""", block)
        self.assertIn("if: github.event_name == 'push' || github.event_name == 'pull_request'", fleet.workflow_job(ROOT, "changes"))

    def test_wave_check_reuses_existing_workflow_after_update(self):
        block = fleet.workflow_job(ROOT, "wave-after-follow")
        self.assertIn("uses: ./.github/workflows/wave-relations.yml", block)
        self.assertIn("needs: follow-main", block)
        self.assertIn("result-commit-sha != github.sha", block)
        self.assertIn("checkout-ref: ${{ needs.follow-main.outputs.result-commit-sha }}", block)
        self.assertIn("checkout-tree: ${{ needs.follow-main.outputs.result-tree-sha }}", block)
        wave = fleet.workflow_job(ROOT, "examples", "wave-relations.yml")
        self.assertIn("steps.checkout.outputs.commit != inputs.checkout-ref", wave)
        self.assertIn("EXPECTED_TREE: ${{ inputs.checkout-tree }}", wave)
        self.assertIn("build-wave-report --input too/otl-relations.toon --output report.json", wave)
        follow = fleet.workflow_job(ROOT, "follow-main")
        self.assertEqual(follow.count("-m unittest discover -s tests"), 1)




# 🧰 Scripts: 📝 each one describes itself and ⌨️ one that reads sys.argv declares its arguments (argparse /
# cli_args). Read with ast, never run; the portfolio's script catalog reads the same facts.

class ScriptsDescribeThemselves(unittest.TestCase):
    def test_every_script_has_a_description_and_declared_arguments(self):
        fleet.check_scripts(fleet.repo_root(__file__))

    def test_pull_request_ci_stays_quick(self):
        # ⏱ push limited to branches, superseded PR runs cancelled, every job timed (fleet_check.check_ci)
        fleet.check_ci(fleet.repo_root(__file__))

    def test_no_top_level_vendor_package_imports(self):
        # 📦 vendored modules load by path under a repo-unique name (cli_args README: Loading a vendored copy)
        self.assertEqual(fleet.check_no_vendor_package_imports(ROOT), [])


class DeclarativeHelperTests(unittest.TestCase):
    def test_audit_plan_distinguishes_blocked_from_execution_failure(self):
        from argparse import Namespace
        from types import SimpleNamespace
        from unittest.mock import patch

        helper = load_vendored("ontautology_ci_helper_test", "scripts/ci_checks.py")
        cli = helper.cli_args
        for rc, expected in ((0, 0), (2, 0), (3, 3), (None, 1)):
            with self.subTest(returncode=rc), patch.object(cli, "run_command", return_value=SimpleNamespace(returncode=rc)) as run:
                self.assertEqual(helper._cmd_audit_plan(Namespace(graph="graph.json")), expected)
                self.assertEqual(list(run.call_args.args[0].argv[-2:]), ["plan", "graph.json"])

    def test_pages_stops_after_first_failed_command(self):
        from argparse import Namespace
        from types import SimpleNamespace
        from unittest.mock import patch

        helper = load_vendored("ontautology_ci_helper_test", "scripts/ci_checks.py")
        cli = helper.cli_args
        with patch.object(cli, "run_command", return_value=SimpleNamespace(returncode=7)) as run:
            self.assertEqual(helper._cmd_build_pages(Namespace()), 7)
            self.assertEqual(run.call_count, 1)
            self.assertIn("rdflib==7.6.0", run.call_args.args[0].argv)

    def test_wave_report_generation_and_check_share_one_gate(self):
        from tempfile import TemporaryDirectory
        from types import SimpleNamespace
        from unittest.mock import patch

        helper = load_vendored("ontautology_ci_helper_test", "scripts/ci_checks.py")
        with TemporaryDirectory() as directory:
            target = Path(directory) / "report.json"
            with patch.object(helper.cli_args, "run_command",
                              side_effect=[SimpleNamespace(returncode=5, stdout="", stderr="")]) as run:
                self.assertEqual(helper._build_wave_report("too/otl-relations.toon", target), 5)
                self.assertEqual(run.call_count, 1)
                self.assertFalse(target.exists())
            env = {"ONTO_ROOT": "ontautology_shared/_onto", "OTL_ROOT": "."}
            with patch.object(helper.cli_args, "run_command", side_effect=[
                    SimpleNamespace(returncode=0, stdout='{"ok":true}\n', stderr=""),
                    SimpleNamespace(returncode=9)]) as run:
                self.assertEqual(helper._build_wave_report("too/otl-relations.toon", target, env=env), 9)
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args_list[0].kwargs["env"], env)
                self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"ok": True})
                self.assertEqual(list(run.call_args_list[1].args[0].argv[-2:]),
                                 [str(ROOT / "examples/check_wave_report.py"), str(target)])

    def test_redis_uses_current_nano_apt_contract(self):
        job = fleet.workflow_job(ROOT, "redis")
        self.assertIn("--list ci/apt-redis.txt --install --strict", job)
        self.assertNotIn("--packages-file", job)
        self.assertNotIn("apt-get", job)

if __name__ == "__main__":
    unittest.main()
