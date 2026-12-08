"""Evaluate verified approval evidence recorded in a property graph."""

from ontautology_shared._onto.ontology import violations
from ontautology_shared.pyth_conditions import compare_condition

_RELATIONS = {
    "HAS_GRANT": (("Person",), "AccessGrant"),
    "ON_SYSTEM": (("AccessGrant",), "System"),
    "WITH_ROLE": (("AccessGrant",), "Role"),
    "APPROVED_BY": (("AccessGrant",), "Person"),
}


def evaluate_approval(graph, grant_id, required_roles, *, evidence_complete):
    """Return the role-coverage verdict and evidence IDs for one access grant.

    APPROVED_BY edges represent verified positive approvals and carry
    approval_role and evidence_id. evidence_complete describes the coverage
    of the supplied approval records for this grant.
    """
    if (not isinstance(required_roles, (list, tuple)) or not required_roles
            or any(not isinstance(role, str) or not role.strip() for role in required_roles)):
        raise ValueError("required_roles must contain nonblank role IDs")
    if type(evidence_complete) is not bool:
        raise ValueError("evidence_complete must be a Boolean")
    findings = violations(graph, _RELATIONS)
    if findings:
        raise ValueError(f"invalid approval graph: {findings[0]['detail']}")
    if not any(n["id"] == grant_id and n["type"] == "AccessGrant" for n in graph["nodes"]):
        raise ValueError(f"unknown access grant: {grant_id!r}")

    evidence = {}
    for edge in graph["edges"]:
        if edge["source"] != grant_id or edge["relation"] != "APPROVED_BY":
            continue
        role, evidence_id = edge.get("approval_role"), edge.get("evidence_id")
        if not all(isinstance(value, str) and value.strip() for value in (role, evidence_id)):
            raise ValueError("APPROVED_BY requires nonblank approval_role and evidence_id")
        evidence.setdefault(role, set()).add(evidence_id)

    verdict = compare_condition({"roles": list(evidence)},
                                {"col": "roles", "op": "contains_all", "value": required_roles})
    if verdict is False and not evidence_complete:
        verdict = None
    return {"grant_id": grant_id, "verdict": verdict, "evidence_complete": evidence_complete,
            "evidence_by_role": {role: sorted(ids) for role, ids in sorted(evidence.items())}}
