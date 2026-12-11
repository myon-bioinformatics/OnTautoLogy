"""Project Ironmate XML diff receipts into an observed history graph.

No XML parsing, edit inference, storage engine or graph rendering lives here.
Input order is supplied by the caller, not a claimed observation time.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ontautology as ot
from ontautology_shared import knowledgegraph_provider

build_graph = knowledgegraph_provider().build_graph

SCHEMA = "ironmate-xml-diff/1"
MAX_RECEIPTS = 64
MAX_RECEIPT_BYTES = 4 * 1024 * 1024
MAX_TOTAL_CHANGES = 4096
KINDS = {"node-changed", "attributes-changed", "text-changed", "cdata-changed",
         "comment-changed", "pi-changed", "children-reordered", "children-changed"}


def _path(value):
    if (type(value) is not list or len(value) > 65
            or any(type(index) is not int or not 0 <= index < 20000 for index in value)):
        raise ValueError("invalid observed XML path")
    return value


def _receipt(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECEIPT_BYTES:
        raise ValueError("receipt size limit")
    data = ot.parse_evidence_json(raw.decode("utf-8"))
    fields = {"schema", "bytes_equal", "structure_equal", "before_sha256",
              "after_sha256", "changes", "truncated"}
    if type(data) is not dict or set(data) != fields or data["schema"] != SCHEMA:
        raise ValueError("expected ironmate-xml-diff/1")
    before, after = ot.require_sha256(data["before_sha256"]), ot.require_sha256(data["after_sha256"])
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
            "before_sha256": ot.require_sha256(change.get("before_sha256")),
            "after_sha256": ot.require_sha256(change.get("after_sha256")),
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


def duplication_graph(document, raw):
    """Project one published duplication-only batch, not inferred XML identity.

    Scope native IDs to the caller's document, input package hash, exact
    receipt and member. Link a reused copy only inside the observed batch.
    """
    if type(document) is not str or not document.strip() or len(document) > 512:
        raise ValueError("expected a bounded document identity")
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECEIPT_BYTES:
        raise ValueError("receipt size limit")
    data = ot.parse_evidence_json(raw.decode("utf-8"))
    if (type(data) is not dict or set(data) != {"dry_run", "changes", "change_count"}
            or data["dry_run"] is not False or type(data["changes"]) is not list
            or not 1 <= len(data["changes"]) <= MAX_TOTAL_CHANGES
            or type(data["change_count"]) is not int
            or data["change_count"] != len(data["changes"])):
        raise ValueError("expected a published duplication-only receipt")
    receipt_sha = hashlib.sha256(raw).hexdigest()
    fields = {"rule", "slide", "operation", "source_document_sha256", "member",
              "count", "source_id", "new_id", "name"}
    source_sha = prefix = None
    nodes, edges, by_id, created = [], [], {}, {}
    slide_parts, part_slides, rule_parts, used = {}, {}, {}, set()
    last_rule = -1
    first_allocated, last_allocated = {}, {}

    def add(identity, kind, **facts):
        nodes.append({"id": identity, "type": kind, **facts})
        return identity

    def edge(source, kind, target):
        edges.append({"source": source, "kind": kind, "target": target,
                      "basis": "observed", "lock": receipt_sha})

    def native(member, identity, kind, **facts):
        return add(prefix + ":native:" + ot.digest(member) + ":" + str(identity),
                   kind, member=member, native_id=identity, **facts)

    for index, row in enumerate(data["changes"]):
        if (type(row) is not dict or set(row) != fields
                or row["operation"] != "duplicate_shapes"
                or type(row["count"]) is not int or row["count"] != 1
                or any(type(row[k]) is not int for k in ("rule", "slide", "source_id", "new_id"))
                or not 0 <= row["rule"] < MAX_TOTAL_CHANGES
                or not 1 <= row["slide"] <= 2000
                or not 1 <= row["source_id"] < row["new_id"] <= 0xFFFFFFFF
                or type(row["name"]) is not str or len(row["name"]) > 4096):
            raise ValueError("invalid native duplication observation")
        sha = ot.require_sha256(row["source_document_sha256"])
        if source_sha is None:
            source_sha = sha
            prefix = "native-copy:" + ot.digest([document, source_sha, receipt_sha])
        if sha != source_sha:
            raise ValueError("mixed source document hashes")
        member, slide, rule = row["member"], row["slide"], row["rule"]
        if (type(member) is not str or not 0 < len(member) <= 512 or not member.endswith(".xml")
                or any(c in member for c in ("\\", ":", "\x00"))
                or any(p in ("", ".", "..") for p in member.split("/"))):
            raise ValueError("invalid native member scope")
        if (slide_parts.setdefault(slide, member) != member
                or part_slides.setdefault(member, slide) != slide
                or rule_parts.setdefault(rule, member) != member):
            raise ValueError("conflicting slide/member scope")
        if rule not in (last_rule, last_rule + 1) or (last_rule == -1 and rule != 0):
            raise ValueError("noncontiguous duplication rule order")
        last_rule = rule
        source, copy = (member, row["source_id"]), (member, row["new_id"])
        if (rule, source) in used or copy in by_id or created.get(source, -1) >= rule:
            raise ValueError("conflicting native identity or rule")
        # Ironmate allocates max(existing slide-local IDs) + 1 and only
        # appends copies in a duplication-only batch. A later unseen source
        # above that original maximum or a gap in allocation contradicts the
        # reported batch, even if its projected graph would be acyclic.
        first = first_allocated.setdefault(member, copy[1])
        if (member in last_allocated and copy[1] != last_allocated[member] + 1
                or source not in created and source[1] >= first):
            raise ValueError("inconsistent native copy allocation")
        last_allocated[member] = copy[1]
        used.add((rule, source))
        if source not in by_id:
            by_id[source] = native(source[0], source[1], "ReportedNativeSource")
        by_id[copy] = native(copy[0], copy[1], "ReportedNativeCopy", created_rule=rule)
        created[copy] = rule
        observation = add(prefix + ":observation:" + str(index), "DuplicationObservation",
                          sequence=index, rule=rule, slide=slide, member=member,
                          source_id=source[1], new_id=copy[1], receipt_sha256=receipt_sha)
        edge(observation, "observedSource", by_id[source])
        edge(observation, "observedCopy", by_id[copy])
        edge(by_id[copy], "copiedFrom", by_id[source])
    result = build_graph(nodes, edges, schema="ironmate-duplication-graph/1")
    if ot.check(result["edges"], [node["id"] for node in result["nodes"]]):
        raise ValueError("invalid projected duplication graph")
    result.update(document=document, source_document_sha256=source_sha,
                  receipt_sha256=receipt_sha, order="receipt-rule-order",
                  verified=["receipt syntax", "scoped reported identities", "graph references"],
                  not_verified=["source package bytes", "output package bytes", "timestamps",
                                "identity outside this edit batch", "Office semantic validity"])
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", required=True, help="caller-defined stable document/part identity")
    parser.add_argument("--duplication", action="store_true", help="project one published native duplication-only batch")
    parser.add_argument("receipts", type=Path, nargs="+", help="Ironmate receipts in observed order")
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
        if args.duplication and len(receipts) != 1:
            raise ValueError("expected one duplication batch")
        result = (duplication_graph(args.document, receipts[0]) if args.duplication
                  else tracking_graph(args.document, receipts))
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
