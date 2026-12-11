"""Forward-chaining inference reachability X-ray for OnTautoLogy (stdlib only).

Propagates inference waves from observed facts through implication rules to
expose blind-spot conclusions that never receive grounding support.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Set, Tuple

import ontautology as ot


def inference_xray(
    rules: Iterable[Tuple[Iterable[str], str]],
    observed_facts: Iterable[str],
    *,
    targets: Iterable[str] | None = None,
) -> Dict[str, Any]:
    """Propagate forward inference waves and report unreached blind spots."""
    parsed_rules: List[Tuple[Tuple[str, ...], str]] = []
    all_conclusions: Set[str] = set()
    for idx, item in enumerate(rules):
        if not isinstance(item, (tuple, list)) or len(item) != 2:
            raise ValueError(f"rules[{idx}] must be (premises, conclusion)")
        premises, conclusion = item
        if isinstance(premises, (str, bytes)) or not hasattr(premises, "__iter__"):
            raise ValueError(f"rules[{idx}] premises must be an iterable of strings")
        prem_tuple = tuple(premises)
        if not prem_tuple or any(not isinstance(p, str) or not p for p in prem_tuple):
            raise ValueError(f"rules[{idx}] premises must be non-empty strings")
        if not isinstance(conclusion, str) or not conclusion:
            raise ValueError(f"rules[{idx}] conclusion must be a non-empty string")
        parsed_rules.append((prem_tuple, conclusion))
        all_conclusions.add(conclusion)

    known: Set[str] = set()
    for fact in observed_facts:
        if not isinstance(fact, str) or not fact:
            raise ValueError("observed_facts must contain non-empty strings")
        known.add(fact)

    target_set: Set[str]
    if targets is None:
        target_set = all_conclusions
    else:
        target_set = set()
        for t in targets:
            if not isinstance(t, str) or not t:
                raise ValueError("targets must contain non-empty strings")
            target_set.add(t)

    reach_wave: List[int] = [len(known)]
    while True:
        newly_reached: Set[str] = set()
        for premises, conclusion in parsed_rules:
            # A rule fires when its premises hold as one AND over the known facts (the core's evaluator).
            if conclusion not in known and ot.holds(["AND", *premises], known):
                newly_reached.add(conclusion)
        if not newly_reached:
            break
        known.update(newly_reached)
        reach_wave.append(len(newly_reached))

    blind_spots = sorted(t for t in target_set if t not in known)
    return {
        "has_blind_spots": bool(blind_spots),
        "reached": sorted(known),
        "blind_spots": blind_spots,
        "reach_wave": reach_wave,
    }
