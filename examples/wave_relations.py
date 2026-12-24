"""固定の3例を otl-tol-graph/1 に写し、TOO と TOL の CLI で比べる。

投影を ``examples/tol-export/`` に書き、``too/taxontoy.py coverage`` と
``tol/topontology.py`` をサブプロセスで呼ぶ。版と入力の sha256 はその文書のまま残す。
投影の辺数は、TOL が増やしたキーを除いた ``edges`` と ``unclassified_edges`` に一致させ、
TOO の被覆が閉じていなければ失敗する。
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examples.sibling_format import PROFILES, classification, counts_agree, export_graph, relation_groups
from tools.tautology import cases
from tautolib import load_vendored

cli_args = load_vendored("ontautology_cli_args", "vendor/cli_args.py")
json_structure = load_vendored("ontautology_json_structure", "vendor/json_structure.py")

EXPORTS = Path("examples/tol-export")
ONTO = Path("onto")  # ONTO main checkout, like too/ and tol/


def read(path):
    from ontautology import _read_json
    return _read_json(path)


def read_table(path):
    """📜 TaxOntOy's classification table: TOON (its original) or JSON, read by Ironmate's parse_json_or_toon."""
    return json_structure.parse_json_or_toon(Path(path).read_bytes())


def as_relative(path):
    candidate = Path(path)
    if candidate.is_absolute():
        try:
            return candidate.resolve().relative_to(ROOT)
        except ValueError:
            return candidate
    return candidate


def write_graph(graph, profile):
    relative = EXPORTS / f"{profile}.json"
    destination = ROOT / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(graph, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return relative


def run_cli(argv):
    result = cli_args.run_cli(*argv, python_options=("-S",), cwd=ROOT)
    if result.returncode != 0:
        detail = "\n".join(part.strip() for part in (result.stderr, result.stdout) if part.strip())
        raise RuntimeError(detail or f"exited {result.returncode}")
    return json.loads(result.stdout)


def checkout_script(short, script, *, base=None):
    """Use only the checkout path declared by the pinned CI."""
    path = (ROOT if base is None else Path(base)) / short / script
    if not path.is_file():
        raise FileNotFoundError(f"missing pinned checkout script: {path}")
    return path


def coverage_cli(classification_path):
    argv = [
        str(checkout_script("too", "taxontoy.py")), "coverage",
        Path(classification_path).as_posix(),
        "--onto-root", ONTO.as_posix(), "--strict", "--format", "json",
    ]
    for profile in PROFILES:
        argv.extend(["--graph", f"{profile}={(EXPORTS / (profile + '.json')).as_posix()}"])
    return run_cli(argv)


def summarize_cli(classification_path, profile):
    return run_cli([
        str(checkout_script("tol", "topontology.py")),
        (EXPORTS / f"{profile}.json").as_posix(),
        profile, "--classification", Path(classification_path).as_posix(),
    ])


def report(classification_path):
    classification_path = as_relative(classification_path)
    source = ROOT / classification_path if not Path(classification_path).is_absolute() else Path(classification_path)
    document = read_table(source)
    table = classification(document)
    directions = document.get("direction") if isinstance(document.get("direction"), dict) else None
    examples = ROOT / "examples"
    corpus = read(examples / "concepts.jsonl#concepts-20261115")
    graphs = {
        "audit": export_graph("audit", read(examples / "audit-20261114.json")),
        "concepts": export_graph("concepts", corpus),
        "cases": export_graph("cases", corpus),
    }
    judgments = cases(corpus)
    for wave, graph in graphs.items():
        if wave not in table:
            raise RuntimeError(f"分類表に {wave} がありません")
        write_graph(graph, wave)
    covered = coverage_cli(classification_path)
    metrics = {}
    for wave, graph in graphs.items():
        groups = relation_groups(graph, table[wave], directions)
        summary = summarize_cli(classification_path, wave)
        if not counts_agree(groups, summary):
            raise RuntimeError(f"{wave}: 投影の辺数 {groups} が TOL の集計 {summary} と一致しません")
        metrics[wave] = summary
    return {"taxontoy": covered, "waves": metrics, "case_status": {
        key: row["status"] for key, row in judgments["cases"].items()
    }}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("target", nargs="?", default="too/otl-relations.toon", help="classification to read (default: too/otl-relations.toon)")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(report(args.target), indent=2, ensure_ascii=False))
    except Exception as error:
        print(f"wave_relations: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
