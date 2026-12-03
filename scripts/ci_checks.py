"""Declarative CI helper commands for OnTautoLogy workflows.

Owns multi-step wheel consumer checks, audit plan exit-code handling,
graph-exchange readiness polling, summary reporting, Pages build with uv,
wave-relations report/delta checks, and follow-main rebuild/test checks.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_cli_args():
    name = "ontautology_ci_checks_cli_args"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, ROOT / "vendor/cli_args.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _cmd_verify_installed_wheel(args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    temp_dir = Path(args.temp_dir).resolve()
    wheels_dir = temp_dir / "wheels"
    consumer_dir = temp_dir / "consumer"
    if wheels_dir.exists():
        shutil.rmtree(wheels_dir)
    if consumer_dir.exists():
        shutil.rmtree(consumer_dir)
    wheels_dir.mkdir(parents=True, exist_ok=True)

    build_res = cli_args.run_command(
        cli_args.Command(["uv", "build", "--wheel", "--out-dir", str(wheels_dir)]),
        cwd=ROOT,
        capture=False,
    )
    if build_res.returncode != 0:
        return int(build_res.returncode or 1)

    wheels = sorted(wheels_dir.glob("*.whl"))
    if not wheels:
        raise SystemExit(f"no wheel built in {wheels_dir}")

    venv_res = cli_args.run_command(
        cli_args.Command(["uv", "venv", str(consumer_dir)]),
        cwd=temp_dir,
        capture=False,
    )
    if venv_res.returncode != 0:
        return int(venv_res.returncode or 1)

    consumer_py = consumer_dir / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    install_res = cli_args.run_command(
        cli_args.Command(["uv", "pip", "install", "--python", str(consumer_py), "--no-deps", *[str(w) for w in wheels]]),
        cwd=temp_dir,
        capture=False,
    )
    if install_res.returncode != 0:
        return int(install_res.returncode or 1)

    smoke_res = cli_args.run_command(
        cli_args.Command([str(consumer_py), "-I", str(ROOT / "examples/shared_taxonomy.py")]),
        cwd=temp_dir,
        capture=False,
    )
    return int(smoke_res.returncode or 0)


def _cmd_audit_plan(args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    res = cli_args.run_command(
        cli_args.Command([sys.executable, "-S", str(ROOT / "tautolib/gh_audit.py"), "plan", args.graph]),
        cwd=ROOT,
        capture=False,
    )
    # plan exits 2 when something is blocked; that is an answer about the snapshot, not a failure of the tool
    if res.returncode in (0, 2):
        return 0
    return int(res.returncode or 1)


def _cmd_check_python_version(args: argparse.Namespace) -> int:
    actual = f"{sys.version_info.major}.{sys.version_info.minor}"
    if actual != args.expected:
        raise SystemExit(f"expected Python {args.expected}, got {sys.version}")
    return 0


def _cmd_wait_query_engines(args: argparse.Namespace) -> int:
    from ontautology import exchange
    from ontautology_shared._onto.graph_query import arcade

    last_error: Exception | None = None
    for _ in range(args.attempts):
        try:
            exchange("neo4j", "ready")
            arcade("opencypher", "RETURN 1", {})
            return 0
        except Exception as exc:  # pragma: no cover - live CI readiness retry
            last_error = exc
            time.sleep(args.interval)
    if last_error is not None:
        print(f"query engines did not become ready: {last_error}", file=sys.stderr)
    return 1


def _cmd_append_summary(args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    res = cli_args.run_command(
        cli_args.Command([sys.executable, str(ROOT / "tools/knowledgegraph.py"), args.graph]),
        cwd=ROOT,
        capture=True,
    )
    if res.stderr:
        sys.stderr.write(res.stderr)
    if res.returncode != 0:
        return int(res.returncode or 1)
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as handle:
            handle.write(res.stdout or "")
    else:
        sys.stdout.write(res.stdout or "")
    return 0


def _cmd_rebuild_wave_profiles(_args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    wave_wf = (ROOT / ".github/workflows/wave-relations.yml").read_text(encoding="utf-8")
    clones = [("too", "TaxOntOy", "TOO_COMMIT"), ("tol", "TopOntoLogy", "TOL_COMMIT")]
    try:
        for dirname, repo, marker in clones:
            match = re.search(rf"ref:\s*([0-9a-f]{{40}})\s*#\s*📌\s*{re.escape(marker)}", wave_wf)
            if not match:
                raise SystemExit(f"missing pinned commit marker {marker} in wave-relations.yml")
            sha = match.group(1)
            dest = ROOT / dirname
            if dest.exists():
                shutil.rmtree(dest)
            for argv in (
                ["git", "init", "-q", str(dest)],
                ["git", "-C", str(dest), "fetch", "-q", "--depth=1", f"https://github.com/myon-bioinformatics/{repo}.git", sha],
                ["git", "-C", str(dest), "checkout", "-q", "--detach", sha],
            ):
                res = cli_args.run_command(cli_args.Command(argv), cwd=ROOT, capture=False)
                if res.returncode != 0:
                    return int(res.returncode or 1)

        env = dict(os.environ)
        env["ONTO_ROOT"] = "ontautology_shared/_onto"
        env["OTL_ROOT"] = "tautolib"
        wave_res = cli_args.run_command(
            cli_args.Command(["uv", "run", "--no-project", "python", "-S", "examples/wave_relations.py", "too/otl-relations.json"]),
            cwd=ROOT,
            env=env,
            capture=True,
        )
        if wave_res.stderr:
            sys.stderr.write(wave_res.stderr)
        if wave_res.returncode != 0:
            return int(wave_res.returncode or 1)
        (ROOT / "examples/wave-profiles.json").write_text(wave_res.stdout or "", encoding="utf-8")

        page_res = cli_args.run_command(
            cli_args.Command([
                "uv", "run", "--no-project", "python", "-S",
                "examples/sibling_format.py", "page", "examples/wave-profiles.json", "site/relations",
            ]),
            cwd=ROOT,
            capture=False,
        )
        return int(page_res.returncode or 0)
    finally:
        for dirname, _, _ in clones:
            target = ROOT / dirname
            if target.exists():
                shutil.rmtree(target)


def _cmd_follow_main_check(_args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    for argv in (
        ["uv", "run", "--no-project", "python", "-S", "-m", "unittest", "discover", "-s", "tests", "-p", "test_exchange_contract.py"],
        ["uv", "run", "--no-project", "python", "-S", "-m", "unittest", "discover", "-s", "tests"],
    ):
        res = cli_args.run_command(cli_args.Command(argv), cwd=ROOT, capture=False)
        if res.returncode != 0:
            return int(res.returncode or 1)
    return 0


def _cmd_build_pages(_args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    commands = [
        ["uv", "run", "--no-project", "--with", "rdflib==7.6.0", "python", "scripts/atlas.py", "site/atlas", "--renderer-output", "site/shared/mermaid.js"],
        ["uv", "run", "--no-project", "python", "-S", "examples/sibling_format.py", "page", "examples/wave-profiles.json", "site/relations"],
        ["uv", "run", "--no-project", "python", "-S", "scripts/page_sizes.py"],
        ["node", "--check", "site/third-design/app.js"],
        ["node", "--check", "site/third-design/review-records.js"],
    ]
    for argv in commands:
        res = cli_args.run_command(cli_args.Command(argv), cwd=ROOT, capture=False)
        if res.returncode != 0:
            return int(res.returncode or 1)

    for module_js in ("site/atlas/view.js", "site/third-design/shared/scroll.js"):
        source = (ROOT / module_js).read_text(encoding="utf-8")
        res = cli_args.run_command(
            cli_args.Command(["node", "--input-type=module", "--check"]),
            cwd=ROOT,
            stdin=source,
            capture=True,
        )
        if res.stderr:
            sys.stderr.write(res.stderr)
        if res.returncode != 0:
            return int(res.returncode or 1)
    return 0


def _cmd_build_wave_report(args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    gen_res = cli_args.run_command(
        cli_args.Command([sys.executable, "-S", str(ROOT / "examples/wave_relations.py"), args.input]),
        cwd=ROOT,
        capture=True,
    )
    if gen_res.stderr:
        sys.stderr.write(gen_res.stderr)
    if gen_res.returncode != 0:
        return int(gen_res.returncode or 1)
    out_path = Path(args.output)
    out_path.write_text(gen_res.stdout or "", encoding="utf-8")

    check_res = cli_args.run_command(
        cli_args.Command([sys.executable, "-S", str(ROOT / "examples/check_wave_report.py"), str(out_path)]),
        cwd=ROOT,
        capture=False,
    )
    return int(check_res.returncode or 0)


def _cmd_verify_wave_delta(args: argparse.Namespace) -> int:
    cli_args = _load_cli_args()
    temp_dir = Path(args.temp_dir).resolve()
    temp_dir.mkdir(parents=True, exist_ok=True)
    base_path = temp_dir / "wave-base.json"
    update_path = temp_dir / "wave-profile-update.json"
    restored_path = temp_dir / "wave-restored.json"
    report_path = Path(args.report).resolve()

    show_res = cli_args.run_command(
        cli_args.Command(["git", "show", "HEAD:examples/wave-profiles.json"]),
        cwd=ROOT,
        capture=True,
    )
    if show_res.returncode != 0:
        if show_res.stderr:
            sys.stderr.write(show_res.stderr)
        return int(show_res.returncode or 1)
    base_path.write_text(show_res.stdout or "", encoding="utf-8")

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if base_path.stat().st_size > 262144 or report_path.stat().st_size > 262144:
        line = "Relation profile delta not applicable: snapshot limit.\n"
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as handle:
                handle.write(line)
        else:
            sys.stdout.write(line)
        return 0

    enc_res = cli_args.run_command(
        cli_args.Command([
            sys.executable, "-S", args.talkcompress, "snapshot", "--mode", "encode",
            "--base", str(base_path), "--input", str(report_path), "--output", str(update_path),
        ]),
        cwd=ROOT,
        capture=True,
    )
    if enc_res.stderr:
        sys.stderr.write(enc_res.stderr)
    if enc_res.returncode != 0:
        return int(enc_res.returncode or 1)
    if enc_res.stdout:
        if summary_path:
            with open(summary_path, "a", encoding="utf-8") as handle:
                handle.write(enc_res.stdout)
        else:
            sys.stdout.write(enc_res.stdout)

    dec_res = cli_args.run_command(
        cli_args.Command([
            sys.executable, "-S", args.talkcompress, "snapshot", "--mode", "decode",
            "--base", str(base_path), "--input", str(update_path), "--output", str(restored_path),
        ]),
        cwd=ROOT,
        capture=False,
    )
    if dec_res.returncode != 0:
        return int(dec_res.returncode or 1)

    if report_path.read_bytes() != restored_path.read_bytes():
        raise SystemExit("restored wave report differs from original")

    chk_res = cli_args.run_command(
        cli_args.Command([sys.executable, "-S", str(ROOT / "examples/check_wave_report.py"), str(restored_path)]),
        cwd=ROOT,
        capture=False,
    )
    if chk_res.returncode != 0:
        return int(chk_res.returncode or 1)

    if update_path.stat().st_size < report_path.stat().st_size:
        rev_res = cli_args.run_command(cli_args.Command(["git", "rev-parse", "HEAD"]), cwd=ROOT, capture=True)
        if rev_res.returncode != 0:
            return int(rev_res.returncode or 1)
        head_sha = (rev_res.stdout or "").strip()
        output_path = os.environ.get("GITHUB_OUTPUT")
        if output_path:
            with open(output_path, "a", encoding="utf-8") as handle:
                handle.write(f"base_commit={head_sha}\navailable=true\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Declarative CI helpers for OnTautoLogy")
    sub = parser.add_subparsers(dest="command", required=True)

    p_whl = sub.add_parser("verify-installed-wheel", help="Build wheel and smoke-test from an isolated consumer venv")
    p_whl.add_argument("--temp-dir", required=True)
    p_whl.set_defaults(func=_cmd_verify_installed_wheel)

    p_plan = sub.add_parser("audit-plan", help="Run gh_audit.py plan accepting exit 0 or 2")
    p_plan.add_argument("--graph", required=True)
    p_plan.set_defaults(func=_cmd_audit_plan)

    p_py = sub.add_parser("check-python-version", help="Verify running major.minor Python version")
    p_py.add_argument("--expected", required=True)
    p_py.set_defaults(func=_cmd_check_python_version)

    p_wait = sub.add_parser("wait-query-engines", help="Poll Neo4j and ArcadeDB until ready")
    p_wait.add_argument("--attempts", type=int, default=40)
    p_wait.add_argument("--interval", type=float, default=3.0)
    p_wait.set_defaults(func=_cmd_wait_query_engines)

    p_sum = sub.add_parser("append-summary", help="Run tools/knowledgegraph.py and append output to GITHUB_STEP_SUMMARY")
    p_sum.add_argument("--graph", required=True)
    p_sum.set_defaults(func=_cmd_append_summary)

    p_rw = sub.add_parser("rebuild-wave-profiles", help="Rebuild wave-profiles.json and site/relations from pinned TOO/TOL")
    p_rw.set_defaults(func=_cmd_rebuild_wave_profiles)

    p_fm = sub.add_parser("follow-main-check", help="Run exchange contract and full stdlib unittest suites")
    p_fm.set_defaults(func=_cmd_follow_main_check)

    p_pg = sub.add_parser("build-pages", help="Build atlas, relations page, and syntax-check site JS using uv")
    p_pg.set_defaults(func=_cmd_build_pages)

    p_wr = sub.add_parser("build-wave-report", help="Generate and check wave-relations report")
    p_wr.add_argument("--input", required=True)
    p_wr.add_argument("--output", required=True)
    p_wr.set_defaults(func=_cmd_build_wave_report)

    p_wd = sub.add_parser("verify-wave-delta", help="Encode, decode, and verify optional TalkCompress snapshot delta")
    p_wd.add_argument("--report", required=True)
    p_wd.add_argument("--talkcompress", required=True)
    p_wd.add_argument("--temp-dir", required=True)
    p_wd.set_defaults(func=_cmd_verify_wave_delta)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
