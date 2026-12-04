"""Project Ironmate XML diff receipts into an observed history graph.

No XML parsing, edit inference, storage engine or graph rendering lives here.
Input order is supplied by the caller, not a claimed observation time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ontautology as ot
from ontautology_shared._onto.knowledgegraph import build_graph

SCHEMA = "ironmate-xml-diff/1"
MAX_RECEIPTS = 64
MAX_RECEIPT_BYTES = 4 * 1024 * 1024
MAX_TOTAL_CHANGES = 4096
KINDS = {"node-changed", "attributes-changed", "text-changed", "cdata-changed",
         "comment-changed", "pi-changed", "children-reordered", "children-changed"}


def _sha(value):
    if type(value) is not str or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("expected SHA-256")
    return value


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError("nonfinite JSON value")


def _path(value):
    if (type(value) is not list or len(value) > 65
            or any(type(index) is not int or not 0 <= index < 20000 for index in value)):
        raise ValueError("invalid observed XML path")
    return value


def _receipt(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECEIPT_BYTES:
        raise ValueError("receipt size limit")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                          parse_constant=_reject_constant)
    except RecursionError as exc:
        raise ValueError("receipt nesting limit") from exc
    fields = {"schema", "bytes_equal", "structure_equal", "before_sha256",
              "after_sha256", "changes", "truncated"}
    if type(data) is not dict or set(data) != fields or data["schema"] != SCHEMA:
        raise ValueError("expected ironmate-xml-diff/1")
    before, after = _sha(data["before_sha256"]), _sha(data["after_sha256"])
    if any(type(data[key]) is not bool for key in ("bytes_equal", "structure_equal", "truncated")):
        raise ValueError("invalid receipt flags")
    changes = data["changes"]
    if type(changes) is not list or len(changes) > 1024:
        raise ValueError("invalid receipt changes")
    if (data["bytes_equal"] != (before == after)
            or (data["bytes_equal"] and not data["structure_equal"])
            or (data["structure_equal"] and (changes or data["truncated"]))
            or (not data["structure_equal"] and not changes)):
        raise ValueError("inconsistent receipt flags")
    # Read only the producer's observed kinds, locations and hashes.
    # Extra details (e.g. a permutation) stay in the original receipt;
    # they are not inferred identities or executable edit selectors.
    facts = []
    for change in changes:
        if type(change) is not dict or type(change.get("kind")) is not str or change["kind"] not in KINDS:
            raise ValueError("unknown XML change kind")
        facts.append({
            "change_kind": change["kind"],
            "before_path": _path(change.get("before_path")),
            "after_path": _path(change.get("after_path")),
            "before_sha256": _sha(change.get("before_sha256")),
            "after_sha256": _sha(change.get("after_sha256")),
        })
    return data, facts, hashlib.sha256(raw).hexdigest()


def tracking_graph(document, receipts):
    """A hash-contiguous, caller-ordered chain of reported transitions.

    Snapshot occurrences are distinct from content identities: a return to
    the same bytes does not erase history. The exact receipt hash identifies
    the supplied observation, not independently verified XML or author identity.
    """
    if type(document) is not str or not document.strip() or len(document) > 512:
        raise ValueError("expected a bounded document identity")
    if type(receipts) is not list or not 1 <= len(receipts) <= MAX_RECEIPTS:
        raise ValueError("expected 1–64 ordered receipts")
    parsed = [_receipt(raw) for raw in receipts]
    if sum(len(facts) for _, facts, _ in parsed) > MAX_TOTAL_CHANGES:
        raise ValueError("history change limit")
    prefix = "xml-history:" + ot.digest(document)
    nodes, edges, content = [], [], set()

    def add(identity, kind, **facts):
        nodes.append({"id": identity, "type": kind, **facts})
        return identity

    def edge(source, kind, target, lock):
        edges.append({"source": source, "kind": kind, "target": target,
                      "basis": "observed", "lock": lock})

    def snapshot(index, sha, lock):
        cid = "xml-content:" + sha
        if cid not in content:
            add(cid, "XMLContent", sha256=sha)
            content.add(cid)
        sid = add(f"{prefix}:snapshot:{index}:{sha}", "Snapshot",
                  document=document, sequence=index, sha256=sha)
        edge(cid, "hasOccurrence", sid, lock)
        return sid

    previous = parsed[0][0]["before_sha256"]
    prior = snapshot(0, previous, parsed[0][2])
    for index, (data, facts, receipt_sha) in enumerate(parsed, 1):
        if data["before_sha256"] != previous:
            raise ValueError("noncontiguous XML snapshot chain")
        after = data["after_sha256"]
        observation = add(f"{prefix}:observation:{index}:{receipt_sha}", "Observation",
                          sequence=index, receipt_sha256=receipt_sha,
                          before_sha256=previous, after_sha256=after,
                          status=("unchanged" if data["bytes_equal"] else
                                  "lexical-only" if data["structure_equal"] else "structural"),
                          truncated=data["truncated"], observed_changes=len(facts))
        following = snapshot(index, after, receipt_sha)
        edge(prior, "beforeObservation", observation, receipt_sha)
        edge(observation, "afterObservation", following, receipt_sha)
        for number, fact in enumerate(facts):
            change = add(f"{observation}:change:{number}", "XMLChange", **fact)
            edge(observation, "hasObservedChange", change, receipt_sha)
        prior, previous = following, after
    result = build_graph(nodes, edges, schema="ironmate-observation-graph/1")
    findings = ot.check(result["edges"], [node["id"] for node in result["nodes"]])
    if findings:
        raise ValueError("invalid projected history graph")
    result.update(document=document, order="caller-supplied",
                  complete_change_reports=not any(data["truncated"] for data, _, _ in parsed),
                  verified=["receipt syntax", "exact receipt hashes", "reported hash continuity",
                            "graph references"],
                  not_verified=["original XML bytes", "timestamps", "stable element identity",
                                "Office semantic validity", "unobserved transitions"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", required=True, help="caller-defined stable document/part identity")
    parser.add_argument("receipts", type=Path, nargs="+", help="Ironmate diff JSON in observed order")
    parser.add_argument("-o", "--output", type=Path, help="exclusive graph JSON output")
    args = parser.parse_args(argv)
    try:
        if len(args.receipts) > MAX_RECEIPTS:
            raise ValueError("too many receipts")
        receipts = []
        for path in args.receipts:
            with path.open("rb") as stream:
                raw = stream.read(MAX_RECEIPT_BYTES + 1)
            if len(raw) > MAX_RECEIPT_BYTES:
                raise ValueError("receipt size limit")
            receipts.append(raw)
        result = tracking_graph(args.document, receipts)
        text = json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
        if args.output is None:
            sys.stdout.write(text)
        else:
            with args.output.open("x", encoding="utf-8") as stream:
                stream.write(text)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"{parser.prog}: error: {exc}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
