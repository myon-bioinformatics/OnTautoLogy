"""Declarative CI verification and build helpers for OnTautoLogy."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(
    cmd: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    merged = {**os.environ, **(env or {})}
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        env=merged,
        input=input_text,
        text=True,
        capture_output=capture,
        check=True,
    )


def _append_file(env_name: str, text: str) -> None:
    target = os.environ.get(env_name)
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(text)


def cmd_verify_wheel() -> int:
    runner_temp = Path(os.environ.get("RUNNER_TEMP") or tempfile.mkdtemp(prefix="otl-wheel-"))
    wheels_dir = runner_temp / "wheels"
    consumer_dir = runner_temp / "consumer"
    _run(["uv", "build", "--wheel", "--out-dir", str(wheels_dir)], cwd=ROOT)
    wheels = sorted(wheels_dir.glob("*.whl"))
    if not wheels:
        raise SystemExit(f"no wheel built in {wheels_dir}")
    _run(["uv", "venv", str(consumer_dir)], cwd=runner_temp)
    _run(
        ["uv", "pip", "install", "--python", str(consumer_dir / "bin" / "python"), "--no-deps", *(str(w) for w in wheels)],
        cwd=runner_temp,
    )
    _run([str(consumer_dir / "bin" / "python"), "-I", str(ROOT / "examples" / "shared_taxonomy.py")], cwd=runner_temp)
    return 0


def cmd_audit_plan(*, graph_path: Path) -> int:
    proc = subprocess.run(
        ["uv", "run", "--no-project", "python", "-S", "tautolib/gh_audit.py", "plan", str(graph_path)],
        cwd=str(ROOT),
        check=False,
    )
    if proc.returncode not in (0, 2):
        return proc.returncode
    return 0


def cmd_verify_python_minor(*, expected: str) -> int:
    actual = f"{sys.version_info.major}.{sys.version_info.minor}"
    if actual != expected:
        raise AssertionError(f"Expected Python {expected}, got {sys.version}")
    return 0


def cmd_wait_query_engines() -> int:
    from ontautology import exchange
    from ontautology_shared._onto.graph_query import arcade

    for attempt in range(40):
        try:
            exchange("neo4j", "ready")
            arcade("opencypher", "RETURN 1", {})
            return 0
        except Exception as exc:
            if attempt == 39:
                raise SystemExit(f"Query engines not ready: {exc}") from exc
            time.sleep(3)
    return 1


def cmd_show_exported_graph(*, path: Path) -> int:
    out = _run(["uv", "run", "python", "tools/knowledgegraph.py", str(path)], cwd=ROOT, capture=True).stdout
    _append_file("GITHUB_STEP_SUMMARY", out)
    return 0


def cmd_follow_main_after() -> int:
    workflow_text = (ROOT / ".github" / "workflows" / "wave-relations.yml").read_text(encoding="utf-8")
    pins = (("too", "TaxOntOy", "TOO_COMMIT"), ("tol", "TopOntoLogy", "TOL_COMMIT"))
    checkouts: list[Path] = []
    try:
        for local_dir, repo_name, marker in pins:
            match = re.search(rf"ref:\s*([0-9a-f]{{40}})\s*#\s*📌\s*{re.escape(marker)}", workflow_text)
            if not match:
                raise SystemExit(f"Missing pin marker {marker} in wave-relations.yml")
            sha = match.group(1)
            target = ROOT / local_dir
            if target.exists():
                shutil.rmtree(target)
            _run(["git", "init", "-q", str(target)])
            _run(
                [
                    "git",
                    "-C",
                    str(target),
                    "fetch",
                    "-q",
                    "--depth=1",
                    f"https://github.com/myon-bioinformatics/{repo_name}.git",
                    sha,
                ]
            )
            _run(["git", "-C", str(target), "checkout", "-q", "--detach", sha])
            checkouts.append(target)
        env = {"ONTO_ROOT": "ontautology_shared/_onto", "OTL_ROOT": "tautolib"}
        wave_out = _run(
            ["uv", "run", "--no-project", "python", "-S", "examples/wave_relations.py", "too/otl-relations.json"],
            cwd=ROOT,
            env=env,
            capture=True,
        ).stdout
        (ROOT / "examples" / "wave-profiles.json").write_text(wave_out, encoding="utf-8")
        _run(
            [
                "uv",
                "run",
                "--no-project",
                "python",
                "-S",
                "examples/sibling_format.py",
                "page",
                "examples/wave-profiles.json",
                "site/relations",
            ],
            cwd=ROOT,
        )
    finally:
        for target in checkouts:
            if target.exists():
                shutil.rmtree(target)
    return 0


def cmd_follow_main_check() -> int:
    _run(
        ["uv", "run", "--no-project", "python", "-S", "-m", "unittest", "discover", "-s", "tests", "-p", "test_exchange_contract.py"],
        cwd=ROOT,
    )
    _run(
        ["uv", "run", "--no-project", "python", "-S", "-m", "unittest", "discover", "-s", "tests"],
        cwd=ROOT,
    )
    return 0


def cmd_build_pages() -> int:
    runner_temp = Path(os.environ.get("RUNNER_TEMP") or tempfile.mkdtemp(prefix="otl-pages-"))
    venv_dir = runner_temp / "otl-pages"
    _run([sys.executable, "-m", "venv", str(venv_dir)], cwd=ROOT)
    _run([str(venv_dir / "bin" / "pip"), "install", "rdflib==7.6.0"], cwd=ROOT)
    _run(
        [
            str(venv_dir / "bin" / "python"),
            "scripts/atlas.py",
            "site/atlas",
            "--renderer-output",
            "site/shared/mermaid.js",
        ],
        cwd=ROOT,
    )
    _run(
        [sys.executable, "-S", "examples/sibling_format.py", "page", "examples/wave-profiles.json", "site/relations"],
        cwd=ROOT,
    )
    _run([sys.executable, "-S", "scripts/page_sizes.py"], cwd=ROOT)
    _run(["node", "--check", "site/third-design/app.js"], cwd=ROOT)
    _run(["node", "--check", "site/third-design/review-records.js"], cwd=ROOT)
    for mod_rel in ("site/atlas/view.js", "site/third-design/shared/scroll.js"):
        source = (ROOT / mod_rel).read_text(encoding="utf-8")
        _run(["node", "--input-type=module", "--check"], cwd=ROOT, input_text=source)
    return 0


def cmd_wave_report() -> int:
    env = {"ONTO_ROOT": "ontautology_shared/_onto", "OTL_ROOT": "tautolib"}
    out = _run(
        ["python3", "-S", "examples/wave_relations.py", "too/otl-relations.json"],
        cwd=ROOT,
        env=env,
        capture=True,
    ).stdout
    (ROOT / "report.json").write_text(out, encoding="utf-8")
    _run(["python3", "-S", "examples/check_wave_report.py", "report.json"], cwd=ROOT)
    return 0


def cmd_verify_wave_delta() -> int:
    runner_temp = Path(os.environ.get("RUNNER_TEMP") or tempfile.mkdtemp(prefix="otl-delta-"))
    base_path = runner_temp / "wave-base.json"
    update_path = runner_temp / "wave-profile-update.json"
    restored_path = runner_temp / "wave-restored.json"
    report_path = ROOT / "report.json"

    base_bytes = subprocess.run(
        ["git", "show", "HEAD:examples/wave-profiles.json"],
        cwd=str(ROOT),
        capture_output=True,
        check=True,
    ).stdout
    base_path.write_bytes(base_bytes)

    if len(base_bytes) > 262144 or report_path.stat().st_size > 262144:
        _append_file("GITHUB_STEP_SUMMARY", "Relation profile delta not applicable: snapshot limit.\n")
        return 0

    enc = _run(
        [
            "python3",
            "-S",
            ".test-deps/TalkCompress/talkcompress.py",
            "snapshot",
            "--mode",
            "encode",
            "--base",
            str(base_path),
            "--input",
            str(report_path),
            "--output",
            str(update_path),
        ],
        cwd=ROOT,
        capture=True,
    ).stdout
    _append_file("GITHUB_STEP_SUMMARY", enc)
    _run(
        [
            "python3",
            "-S",
            ".test-deps/TalkCompress/talkcompress.py",
            "snapshot",
            "--mode",
            "decode",
            "--base",
            str(base_path),
            "--input",
            str(update_path),
            "--output",
            str(restored_path),
        ],
        cwd=ROOT,
    )
    if report_path.read_bytes() != restored_path.read_bytes():
        raise SystemExit("Decoded wave profile differs from report.json")
    _run(["python3", "-S", "examples/check_wave_report.py", str(restored_path)], cwd=ROOT)
    if update_path.stat().st_size < report_path.stat().st_size:
        head = _run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture=True).stdout.strip()
        _append_file("GITHUB_OUTPUT", f"base_commit={head}\navailable=true\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("verify-wheel", help="Build wheel and run shared_taxonomy example in fresh venv.")
    p_plan = subparsers.add_parser("audit-plan", help="Run gh_audit.py plan allowing exit 0 or 2.")
    p_plan.add_argument("--input", type=Path, required=True)
    p_py = subparsers.add_parser("verify-python-minor", help="Verify running Python major.minor version.")
    p_py.add_argument("--expected", required=True)
    subparsers.add_parser("wait-query-engines", help="Wait until Neo4j and ArcadeDB respond cleanly.")
    p_graph = subparsers.add_parser("show-exported-graph", help="Summarize exported graph TTL to step summary.")
    p_graph.add_argument("--path", type=Path, required=True)
    subparsers.add_parser("follow-main-after", help="Regenerate wave-profiles.json and site/relations.")
    subparsers.add_parser("follow-main-check", help="Run exchange contract and full unittest suite.")
    subparsers.add_parser("build-pages", help="Build static atlas and relations pages and verify JS.")
    subparsers.add_parser("wave-report", help="Generate and verify wave-relations report.json.")
    subparsers.add_parser("verify-wave-delta", help="Encode/decode wave-profiles snapshot delta packet.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "verify-wheel":
        return cmd_verify_wheel()
    if args.command == "audit-plan":
        return cmd_audit_plan(graph_path=args.input)
    if args.command == "verify-python-minor":
        return cmd_verify_python_minor(expected=args.expected)
    if args.command == "wait-query-engines":
        return cmd_wait_query_engines()
    if args.command == "show-exported-graph":
        return cmd_show_exported_graph(path=args.path)
    if args.command == "follow-main-after":
        return cmd_follow_main_after()
    if args.command == "follow-main-check":
        return cmd_follow_main_check()
    if args.command == "build-pages":
        return cmd_build_pages()
    if args.command == "wave-report":
        return cmd_wave_report()
    if args.command == "verify-wave-delta":
        return cmd_verify_wave_delta()
    return 1


if __name__ == "__main__":
    sys.exit(main())
