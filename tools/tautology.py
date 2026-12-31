"""Tautology tool: how far the graph is from the proof level, and what already follows. Standard library only.

The core counts the rungs (``ladder``) and walks one judgement back (``why``). This file asks the questions the
name stands for: which level does a node stand on, which edges are still below proof, and which proof edges
follow from the stated ones whatever the data.

It also judges definitions, the way TalkCompress judges a round trip: a rule decides first, and what a rule cannot
decide goes to a judgment model (an LLM there). A rule is a feature name or ``[OP, rule, ...]`` with OP one of
AND OR NOT NAND NOR — JSON, so it travels unchanged through py_launch.cjs. ``judge`` runs a rule over every
concept of a corpus (the core's ``define_concepts`` input) and counts FN / FP; ``rules`` builds the candidates
from set operations on the common part (genus) and what tells the neighbours apart; ``equivalent`` checks two
rules on every truth assignment, so a rewritten rule can be restored without loss (reversible). ``holdout`` and
``guess`` measure the definitions on what they were not built from; ``wobble`` shakes the names (the corpus's name
side) on TalkCompress's tiers: exact, notation folded, one character apart.

Ladder: a rule with no FN and no FP over every observed concept is ``derived`` (it holds for what was
collected, one more concept can refute it); an equivalence over every assignment is ``proof``.

CLI: python -S tools/tautology.py rules | judge | equivalent | holdout | guess | wobble ... (through the core's command line, so the core
commands and exit codes come along).

Dependency goes one way: tools/ import the core, the core never imports tools/.
Every function is callable by name from Python, and from Node through vendor/py_launch.cjs (--call).
"""
import collections
import itertools
import json
import math
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ontautology as ot  # noqa: E402
from ontautology import OPS, _assignments, atoms, classify, holds  # noqa: E402
from tautolib.markers import MARKERS, marker_slots


from tautolib import load_vendored


classification_metrics = load_vendored("ontautology_pythdragoras", "vendor/pythdragoras.py").classification_metrics

__all__ = ["standing", "gaps", "entailed", "holds", "atoms", "judge", "rules", "holdout", "guess", "guess_report", "wobble", "candidate_report", "cases", "edition_narrative", "equivalent", "classify", "evaluate_nodes", "main"]


def judge(corpus, concept, rule):
    """Run ``rule`` as the judge of "x is ``concept``" over every concept of the corpus.

    fp: the rule says yes, it is another concept — a counterexample to the proposition (rule → concept) and
        its contrapositive (not concept → not rule).
    fn: it is the concept, the rule says no — a counterexample to the converse (concept → rule) and the
        inverse (not rule → not concept).
    to_model: concepts whose elements were not observed; the rule cannot decide them, a judgment model may.
    verdict: reversible (no fn, no fp, nothing left undecided) · refuted (a counterexample) · undecided.
    """
    return _judge_observed(ot._element_sets(ot._normalize_corpus(corpus)[0]), concept, rule)


def _judge_observed(observed, concept, rule):
    if concept not in observed:
        raise ValueError(f"unknown concept: {concept!r}")
    matched, fp, fn, to_model, tn = [], [], [], [], 0
    for name, elements in observed.items():
        if elements is None:
            to_model.append(name)
            continue
        said = holds(rule, elements)
        matched += [name] if said else []
        fp += [name] if said and name != concept else []
        fn += [name] if not said and name == concept else []
        tn += not said and name != concept
    tp = len(matched) - len(fp)
    scores = classification_metrics(tp, len(fp), len(fn), tn)
    metrics = {key: round(scores[key], 4) if scores[key] is not None else None
               for key in ("accuracy", "precision", "recall")}
    verdict = "refuted" if fp or fn else "undecided" if to_model else "reversible"
    return {"concept": concept, "rule": rule, "matched": matched, "fp": fp, "fn": fn, "to_model": to_model,
            "tp": tp, "tn": tn, **metrics,
            "propositions": {"proposition": not fp, "contrapositive": not fp, "converse": not fn, "inverse": not fn},
            "verdict": verdict, "basis": "derived" if verdict == "reversible" else "hypothesis"}


def rules(corpus, concept):
    """Candidate rules for ``concept`` from set operations, each judged; reversible first, then accuracy, then
    what the concept has before what it lacks, then fewer features, then the order below.

    genus                   AND of the common part with the similar concepts (the control: it also lets them in)
    genus-most-differentia  genus AND all but one of the shortest distinguishing keys (one may be missing);
                            the values of one attribute are one clue (any of them)
    genus-nor-neighbours    genus AND NOR(what only the similar concepts have) — knows only the neighbours it saw
    genus-nand-neighbours   genus AND NAND(what only the similar concepts have) — weaker: not all of it
    all-elements            AND of every observed element
    What the concept has comes before what it lacks (the -neighbours shapes): an unseen neighbour lacks the seen
    neighbours' features too, so a NOR of them lets it in. Those two are the fallback.
    ``definition`` is the first reversible rule, or None while every candidate is refuted or undecided.
    """
    normalized = ot._normalize_corpus(corpus)
    observed = ot._element_sets(normalized[0])
    info = ot._define_concepts(normalized, observed, [concept])["concepts"].get(concept)
    if info is None or info["elements"] is None:
        return {"concept": concept, "candidates": [], "definition": None, "to_model": [concept]}
    genus = info["definition"]["genus"]
    neighbours = sorted({el for side in info["differentia"]["vs_similar"].values() for el in side["only_similar"]})
    # Only the shortest keys: a longer key is a combination of features others share, and it lets unseen neighbours in.
    shortest = min((len(key) for key in info["differentia"]["minimal_keys"] if key), default=0)
    keys = [key for key in info["differentia"]["minimal_keys"] if key and len(key) == shortest]
    # One attribute is one clue, as it is one question in guess: 別名:アキアジ or 別名:トキシラズ counts once.
    clues = {}
    for key in keys:
        clues.setdefault(key[0].split(":", 1)[0] if len(key) == 1 and ":" in key[0] else tuple(key), []).append(key)
    clues = [key[0] if len(key) == 1 else ["AND", *key] for key, *more in clues.values() if not more] + \
            [["OR", *(key[0] for key in group)] for group in clues.values() if len(group) > 1]
    # All but one: a masked observation may take one clue away, but one clue an unseen neighbour shares is not enough.
    flat = lambda group: [*sorted({el for clue in group if not isinstance(clue, list) or clue[0] == "AND" for el in ([clue] if isinstance(clue, str) else clue[1:])}),
                          *(clue for clue in group if isinstance(clue, list) and clue[0] == "OR")]
    most = ["OR", *(["AND", *flat(group)] for group in itertools.combinations(clues, max(1, len(clues) - 1)))]
    shapes = [("genus", ["AND", *genus], genus),
              ("genus-most-differentia", ["AND", *genus, most], keys),
              ("genus-nor-neighbours", ["AND", *genus, ["NOR", *neighbours]], genus and neighbours),
              ("genus-nand-neighbours", ["AND", *genus, ["NAND", *neighbours]], genus and neighbours),
              ("all-elements", ["AND", *info["elements"]], True)]
    found = [{"shape": shape, "atoms": len(atoms(rule)), **_judge_observed(observed, concept, rule)} for shape, rule, usable in shapes if usable]
    rank = [shape for shape, _, _ in shapes]  # on a tie, the genus-built shapes come before listing every element
    found.sort(key=lambda row: (row["verdict"] != "reversible", -(row["accuracy"] or 0), row["shape"].endswith("-neighbours"),
                                row["atoms"], rank.index(row["shape"])))
    definition = next((row["rule"] for row in found if row["verdict"] == "reversible"), None)
    return {"concept": concept, "candidates": found, "definition": definition, "to_model": found[0]["to_model"] if found else []}


def _without(corpus, name):
    """The corpus with one concept masked out: its elements, its maybe and names, and every similar pair that names it."""
    concepts = corpus.get("concepts", {})
    concepts = ({k: v for k, v in concepts.items() if k != name} if isinstance(concepts, dict)
                else [entry for entry in concepts if entry.get("id") != name])
    ends = lambda e: e if isinstance(e, (list, tuple)) else (e.get("left", e.get("source")), e.get("right", e.get("target")))
    beside = {key: {k: v for k, v in corpus[key].items() if k != name} for key in ("maybe", "names") if isinstance(corpus.get(key), dict)}
    return {**corpus, **beside, "concepts": concepts, "similar": [e for e in corpus.get("similar", []) if name not in ends(e)]}


def holdout(corpus, names=None):
    """How each definition behaves on what it was not built from: 🙈 unseen concepts and 🎭 masked elements.

    unseen  for every other observed concept x: mask x out of the corpus, build the definition again, then judge x
            with it. A pass is an FP on unseen data — the collection looked enough only because x was missing.
    masked  for every element e of the concept: judge the concept itself with e hidden. A miss means the
            definition needs e and breaks when that observation is missing (an AND keeps every element it names).
    Defaults to the corpus seeds. ``summary`` adds the counts up; ``rate`` is misses per test.
    """
    defined = ot.define_concepts(corpus)["concepts"]
    names = names or corpus.get("seeds") or sorted(defined)
    observed = [name for name, info in sorted(defined.items()) if info["elements"] is not None]
    found = {}
    for name in names:
        info = defined.get(name)
        if info is None or info["elements"] is None:
            found[name] = {"concept": name, "definition": None, "to_model": [name]}
            continue
        elements, definition = set(info["elements"]), rules(corpus, name)["definition"]
        fp, undefined = [], []
        for other in (x for x in observed if x != name):
            rule = rules(_without(corpus, other), name)["definition"]
            if rule is None:
                undefined.append(other)
            elif holds(rule, set(defined[other]["elements"])):
                fp.append(other)
        fn = [] if definition is None else [e for e in sorted(elements) if not holds(definition, elements - {e})]
        found[name] = {"concept": name, "definition": definition,
                       "unseen": {"tested": len(observed) - 1 - len(undefined), "fp": fp, "undefined": undefined},
                       "masked": {"tested": len(elements) if definition else 0, "fn": fn}}
    rows = [row for row in found.values() if row["definition"] is not None]
    count = lambda part, key: sum(len(row[part][key]) for row in rows)
    tested = lambda part: sum(row[part]["tested"] for row in rows)
    rate = lambda part, key: round(count(part, key) / tested(part), 4) if tested(part) else None
    return {"concepts": found, "summary": {
        "seeds": len(names), "defined": len(rows),
        "unseen": {"tested": tested("unseen"), "fp": count("unseen", "fp"), "rate": rate("unseen", "fp")},
        "masked": {"tested": tested("masked"), "fn": count("masked", "fn"), "rate": rate("masked", "fn")}}}


def guess(corpus, target, *, lies=0, forget=(), known=True, sure=1, binary=False, confirm_name=False):
    """Simulate one game, optionally withholding the target from the candidates."""
    game = ot.GuessGame(corpus, lies=lies, sure=sure, binary=binary, confirm_name=confirm_name,
                        exclude=None if known else target)
    game.play(target, forget=forget)
    return {"target": target, "known": known, "lies": lies, "forget": sorted(forget), "questions": game.log,
            "count": len(game.log), "estimate": game.estimate, "guess": game.guess,
            "confidence": round(game.confidence, 2), "reached": game.guess == target if known else game.guess is None}


def guess_report(corpus, names=None, *, lies=0, sure=1, binary=False, confirm_name=False):
    """🎯 The guessing game for every observed concept (or ``names``), in three scenes.

    honest  the answerer knows the target and answers truly
    forget  the answerer forgets one element of the target at a time (🎭 a mask)
    unseen  the target is not among the questioner's candidates (🙈); reached means it said "I do not know"
    """
    concepts, _, _, _ = ot._normalize_corpus(corpus)
    names = names or [name for name in sorted(concepts) if concepts[name] is not None]
    options = {"lies": lies, "sure": sure, "binary": binary, "confirm_name": confirm_name}
    scenes = {"honest": [guess(corpus, n, **options) for n in names],
              "forget": [guess(corpus, n, forget=[e], **options) for n in names for e in sorted(concepts[n] or ())],
              "unseen": [guess(corpus, n, known=False, **options) for n in names]}
    def tally(games):
        reached = [g for g in games if g["reached"]]
        return {"games": len(games), "reached": len(reached), "rate": round(len(reached) / len(games), 4) if games else None,
                "mean_questions": round(sum(g["count"] for g in games) / len(games), 2) if games else None,
                "max_questions": max((g["count"] for g in games), default=None),
                "missed": sorted({g["target"] for g in games if not g["reached"]})}
    return {"lies": lies, "sure": sure, **({"binary": True} if binary else {}),
            **({"confirm_name": True} if confirm_name else {}), "estimate": scenes["honest"][0]["estimate"] if names else 0,
            "summary": {scene: tally(games) for scene, games in scenes.items()},
            "honest": {g["target"]: {"count": g["count"], "guess": g["guess"], "questions": g["questions"]} for g in scenes["honest"]}}


def _notation(text):
    """A written form with its notation folded, as TalkCompress's notation_tolerant tier: width (NFKC), case,
    separators (space - _ ・ ·), katakana as hiragana, and a long-vowel mark ー as the vowel before it."""
    out = []
    for ch in unicodedata.normalize("NFKC", text).casefold():
        if ch in " -_・·":
            continue
        if "ァ" <= ch <= "ヶ":
            ch = chr(ord(ch) - 0x60)
        if ch == "ー" and out and "ぁ" <= out[-1] <= "ゖ" and unicodedata.name(out[-1])[-1] in "AIUEO":
            ch = "あいうえお"["AIUEO".index(unicodedata.name(out[-1])[-1])]
        out.append(ch)
    return "".join(out)


def _one_apart(a, b):
    """One character inserted, deleted or replaced, or two neighbours swapped (and not equal)."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    a, b = sorted((a, b), key=len)
    i = next((k for k, (x, y) in enumerate(zip(a, b)) if x != y), len(a))
    return a[i + (len(a) == len(b)):] == b[i + 1:] or len(a) == len(b) and a[i:i + 2] == b[i + 1] + b[i] and a[i + 2:] == b[i + 2:]


def _shake(text):
    """Ways a person might write the same name, as (kind, variant), each different from ``text``.

    notation  kana (katakana and hiragana swapped), long (ー spelled out as its vowel, or a repeated vowel
              written ー), width (full-width letters and digits), case, space (separators dropped or spaced):
              these fold back to the same form, so the name should come back on the notation tier
    typo      drop (one character left out) and swap (two neighbours swapped): one slip of the hand
    """
    kana = lambda ch, off: chr(ord(ch) + off)
    vowel = lambda ch: unicodedata.name(ch, " ")[-1] if "ぁ" <= _notation(ch) <= "ゖ" else ""
    out = [("kana", "".join(kana(ch, -0x60) if "ァ" <= ch <= "ヶ" else kana(ch, 0x60) if "ぁ" <= ch <= "ゖ" else ch for ch in text))]
    spelled, marked = [], []
    for i, ch in enumerate(text):
        before = vowel(text[i - 1]) if i else ""
        spelled.append("あいうえお"["AIUEO".index(before)] if ch == "ー" and before in tuple("AIUEO") else ch)
        marked.append("ー" if i and _notation(ch) in "あいうえお" and before and vowel(ch) == before and ch != "ー" else ch)
    out += [("long", "".join(spelled)), ("long", "".join(marked))]
    out += [("width", "".join(chr(ord(ch) + 0xFEE0) if "!" <= ch <= "~" else ch for ch in text)), ("case", text.swapcase())]
    if any(ch in " -_・·" for ch in text):
        out += [("space", "".join(ch for ch in text if ch not in " -_・·")), ("space", "".join(" " if ch in "-_・·" else ch for ch in text))]
    if len(text) > 2:
        out += [("drop", text[:i] + text[i + 1:]) for i in range(len(text))]
        out += [("swap", text[:i] + text[i + 1] + text[i] + text[i + 2:]) for i in range(len(text) - 1) if text[i] != text[i + 1]]
    seen, kept = {text}, []
    for kind, variant in out:
        if variant not in seen:
            seen.add(variant)
            kept.append((kind, variant))
    return kept


def wobble(corpus, words=()):
    """🔤 Shake the names and see what comes out, on TalkCompress's tiers: exact ⊂ notation ⊂ near.

    Each concept's written forms are its own name and the values of its ``names`` (読み:さけ → さけ), folded by
    ``_notation``. A word of one character is near any other, so near compares forms of two or more.
    words     each word looked up: exact, the same once folded, or one character apart. ``via`` is the name it
              hit: 酒 hits 鮭 through 同音語:酒, a word that sounds the same, not 鮭 itself
    near      concepts whose forms are one character apart (マリオ・ワリオ), and whether they are similar too
    same      a folded form two concepts share: that name splits
    rephrase  thing-side elements that contain the concept's own name or reading: they only restate the name
              (白鮭 has 鮭 in it, サケ属 has さけ), so they belong on the name side. Anything here is worth a look.
    shaken    every written form shaken on purpose (``_shake``) and looked up again. The first tier with a hit is
              the answer: ``rate`` is how often the concept is in it, ``false_merges`` how many other concepts
              are in it too, for notation and typo kinds. A hit on another concept is only counted: no two
              concepts are ever merged.
    Each hit also carries ``id``, the concept's stable ID (its name when it has none).
    """
    concepts, meta, pairs, _ = ot._normalize_corpus(corpus)
    called = ot._beside(corpus, concepts, "names")
    forms = {name: [(name, name), *((el, el.split(":", 1)[-1]) for el in called.get(name, ()))] for name in sorted(concepts)}
    folded = {name: [(via, text, _notation(text)) for via, text in rows] for name, rows in forms.items()}
    near_enough = lambda a, b: min(len(a), len(b)) > 1 and _one_apart(a, b)

    def look(word):
        key, found, seen = _notation(word), {"exact": [], "notation": [], "near": []}, set()
        for tier, hit in (("exact", lambda text, f: text == word), ("notation", lambda text, f: f == key),
                          ("near", lambda text, f: near_enough(f, key))):
            for name, rows in folded.items():
                for via, text, f in rows:
                    if (name, via) not in seen and hit(text, f):
                        seen.add((name, via))
                        found[tier].append({"concept": name, "id": meta[name].get("id", name), "via": via})
        return found

    similar = {frozenset((p["left"], p["right"])) for p in pairs}
    near = []
    for a, b in itertools.combinations(folded, 2):
        hit = next(([va, vb] for va, _, fa in folded[a] for vb, _, fb in folded[b] if near_enough(fa, fb)), None)
        if hit:
            near.append({"pair": [a, b], "via": hit, "similar": frozenset((a, b)) in similar})
    shared = {}
    for name, rows in folded.items():
        for _, _, f in rows:
            shared.setdefault(f, set()).add(name)
    same = [{"form": f, "concepts": sorted(names)} for f, names in sorted(shared.items()) if len(names) > 1]
    rephrase = {}
    for name, elements in sorted(concepts.items()):
        keys = [folded[name][0][2], *(f for _, _, f in folded[name][1:] if len(f) > 1)]
        hits = [el for el in elements or () if any(k in _notation(el) for k in keys)]
        if hits:
            rephrase[name] = hits
    tally = lambda: {"tries": 0, "returned": 0, "false_merges": 0}
    shaken, misses, merges = {"notation": tally(), "typo": tally()}, [], []
    kinds = {}
    for name, rows in forms.items():
        for via, text in rows:
            for kind, variant in _shake(text):
                group = "typo" if kind in ("drop", "swap") else "notation"
                hits = {hit["concept"] for hit in next((tier for tier in look(variant).values() if tier), [])}
                for counts in (shaken[group], kinds.setdefault(kind, tally())):
                    counts["tries"] += 1
                    counts["returned"] += name in hits
                    counts["false_merges"] += len(hits - {name})
                if name not in hits:
                    misses.append({"concept": name, "via": via, "kind": kind, "query": variant})
                merges += [{"concept": name, "other": other, "via": via, "kind": kind, "query": variant} for other in sorted(hits - {name})]
    for counts in (*shaken.values(), *kinds.values()):
        counts["rate"] = round(counts["returned"] / counts["tries"], 4) if counts["tries"] else None
    shaken.update({"kinds": dict(sorted(kinds.items())), "misses": misses[:12], "merges": merges[:12]})
    return {"words": {word: look(word) for word in words}, "near": near, "same": same, "rephrase": rephrase, "shaken": shaken,
            "summary": {"concepts": len(forms), "named": len(called), "near": len(near), "near_similar": sum(row["similar"] for row in near),
                        "same": len(same), "rephrase": sum(map(len, rephrase.values())),
                        "shaken": {group: shaken[group]["rate"] for group in ("notation", "typo")},
                        "false_merges": shaken["notation"]["false_merges"] + shaken["typo"]["false_merges"]}}


def candidate_report(corpus, doc):
    """🤖 Compare an external model's candidate JSON with the conventional ways, on the same queries (#182).

    The model stays outside: this file only reads its output, so the core keeps no model dependency.
    Contract (``candidate-json/1``)::

        {"schema": "candidate-json/1",
         "model": {"name": "…", "version": "…"}, "threshold": 0.5,
         "source": {"corpus_sha": "…"},                      # where the input came from, for reproduction
         "queries": [{"query": "salmon", "expected": "鮭",
                      "candidates": [{"concept": "鮭", "id": "C006-salmon",
                                      "basis": "hypothesis", "score": 0.9}]}]}

    A candidate is only a hypothesis: it is never merged into the corpus or confirmed as the same concept.
    Candidates below ``threshold`` are dropped here too, so the threshold in the file is the one judged.
    The first kept candidate is the model's answer; every other kept concept is a false merge, counted
    the way ``wobble`` counts a hit on another concept. ``summary`` gives model / wobble / guess in the
    ``guess_report`` shape (games, reached, rate, mean_questions, max_questions, missed) plus ``accuracy``
    (reached per game) and ``false_merges``. Model and wobble ask no questions, so their question counts
    are 0; guess is the honest scene for the expected concepts, which does ask. Start with one concept's
    multilingual variants (鮭), then widen to the seeds: the queries in the file decide the scope.
    """
    concepts, meta, _, _ = ot._normalize_corpus(corpus)
    if not isinstance(doc, dict) or doc.get("schema") != "candidate-json/1":
        raise ValueError("expected candidate-json/1")
    model = doc.get("model")
    if not isinstance(model, dict) or not all(isinstance(model.get(k), str) and model[k].strip()
                                              for k in ("name", "version")):
        raise ValueError("model.name and model.version are required")
    threshold = doc.get("threshold")
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold <= 1:
        raise ValueError("threshold must be a number in [0, 1]")
    if not isinstance(doc.get("source"), dict) or not doc["source"]:
        raise ValueError("source (input provenance, e.g. corpus_sha) is required")
    queries = doc.get("queries")
    if not isinstance(queries, list) or not queries:
        raise ValueError("queries must be a nonempty list")
    rows = []
    for entry in queries:
        if not isinstance(entry, dict):
            raise ValueError("each query is an object")
        query, expected = entry.get("query"), entry.get("expected")
        if not isinstance(query, str) or not query.strip():
            raise ValueError("query must be a nonempty string")
        if expected not in concepts:
            raise ValueError(f"unknown expected concept: {expected!r}")
        if not isinstance(entry.get("candidates"), list):
            raise ValueError(f"{query}: candidates must be a list")
        kept = []
        for cand in entry["candidates"]:
            if not isinstance(cand, dict) or cand.get("concept") not in concepts:
                raise ValueError(f"{query}: candidate names a known concept")
            if cand.get("basis") != "hypothesis":
                raise ValueError(f"{query}: candidate basis must be hypothesis (never auto-merged)")
            score = cand.get("score")
            if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 1:
                raise ValueError(f"{query}: score must be a number in [0, 1]")
            cid = meta[cand["concept"]].get("id", cand["concept"])
            if cand.get("id", cid) != cid:
                raise ValueError(f"{query}: id {cand.get('id')!r} is not {cand['concept']}'s id {cid!r}")
            if score >= threshold and cand["concept"] not in [row["concept"] for row in kept]:
                kept.append({"concept": cand["concept"], "id": cid, "basis": "hypothesis", "score": score})
        answer = kept[0]["concept"] if kept else None
        rows.append({"query": query, "expected": expected, "expected_id": meta[expected].get("id", expected),
                     "model": {"answer": answer, "candidates": kept, "reached": answer == expected,
                               "false_merges": len({row["concept"] for row in kept} - {expected})},
                     "merged": False})
    looked = wobble(corpus, [row["query"] for row in rows])["words"]
    for row in rows:
        tiers = looked[row["query"]]
        tier = next((name for name in ("exact", "notation", "near") if tiers[name]), None)
        hits = [hit["concept"] for hit in tiers[tier]] if tier else []
        row["wobble"] = {"tier": tier, "hits": hits, "reached": row["expected"] in hits,
                         "false_merges": len(set(hits) - {row["expected"]})}
    def tally(part, questions):
        reached = [row for row in rows if row[part]["reached"]]
        return {"games": len(rows), "reached": len(reached),
                "rate": round(len(reached) / len(rows), 4), "accuracy": round(len(reached) / len(rows), 4),
                "mean_questions": questions[0], "max_questions": questions[1],
                "false_merges": sum(row[part]["false_merges"] for row in rows),
                "missed": sorted({row["expected"] for row in rows if not row[part]["reached"]})}
    expected = list(dict.fromkeys(row["expected"] for row in rows))
    honest = guess_report(corpus, expected)["summary"]["honest"]
    guess_row = {"games": honest["games"], "reached": honest["reached"], "rate": honest["rate"],
                 "accuracy": honest["rate"], "mean_questions": honest["mean_questions"],
                 "max_questions": honest["max_questions"],
                 "false_merges": honest["games"] - honest["reached"], "missed": honest["missed"]}
    return {"schema": "candidate-report/1", "model": model, "threshold": threshold, "source": doc["source"],
            "basis": "hypothesis", "merged": False, "queries": rows,
            "summary": {"model": tally("model", (0, 0)), "wobble": tally("wobble", (0, 0)), "guess": guess_row}}



def cases(corpus, *, sure=1, require_markers=False):
    """📋 Observed cases (who said what, in which role) read against the concepts, apart from what people judged.

    A case is an observation: what was said (``statement``), where (``context``), on what (``evidence``), by whom
    (``actor``: kept as the record, never reasoned on) in which position (``role``), its ``6W1H`` (誰が・誰へ・何を・
    どうやって・いつまで・どう) and the thing-side ``elements`` seen in it.
    candidate  the only concept that has every known element of the case (with what is above its elements), once
               those elements weigh ``sure`` identifications, weighed as ``guess`` weighs answers. A hypothesis.
    to_model   elements no concept has: reading them is the middle layer's (a judgment model's) work
    missing    6W1H slots left empty
    judgments  what someone in a role decided (``holds``: it is / is not that concept), kept apart from the case.
               They change no definition and no candidate: one decision is not a rule.
    status     confirmed (the judgments agree with the candidate) · disputed (one does not: worth a look) ·
               judged (people decided what the concepts could not) · pending (no judgment yet)
    """
    concepts, meta, _, _ = ot._normalize_corpus(corpus)
    maybe, broader = ot._beside(corpus, concepts, "maybe"), ot._broader(corpus)
    up = lambda elements: set(elements) | ot._above(broader, elements)
    held = {name: up(found) | up(maybe.get(name, ())) for name, found in concepts.items() if found is not None}
    holders = {}
    for name, elements in held.items():
        for element in elements:
            holders.setdefault(element, set()).add(name)
    weight = lambda element: math.log2(len(held) / len(holders[element])) / math.log2(len(held)) if len(held) > 1 else 1.0
    raw_cases, raw_judgments = corpus.get("cases", []), corpus.get("judgments", [])
    if not isinstance(raw_cases, list) or not isinstance(raw_judgments, list):
        raise ValueError("cases and judgments must be lists")
    found, slots = {}, ("誰が", "誰へ", "何を", "どうやって", "いつまで", "どう")
    for case in raw_cases:
        if not isinstance(case, dict) or not isinstance(case.get("elements", []), list) or not isinstance(case.get("6W1H", {}), dict):
            raise ValueError("a case is an object with an id, a list of elements and a 6W1H object")
        cid = ot._nonempty_str(case.get("id"), "case id")
        if cid in found:
            raise ValueError(f"duplicate case id: {cid!r}")
        seen = {ot._nonempty_str(el, f"{cid} element") for el in case.get("elements", [])}
        known = sorted(seen & set(holders))
        fits = sorted(name for name in held if set(known) <= held[name]) if known else []
        confidence = round(sum(map(weight, known)), 2)
        one = fits[0] if len(fits) == 1 and confidence >= sure else None
        found[cid] = {**{k: case[k] for k in ("statement", "context", "evidence", "actor", "role") if k in case},
                      "candidate": one and {"concept": one, "id": meta[one].get("id", one), "basis": "hypothesis", "confidence": confidence},
                      "fits": fits, "to_model": sorted(seen - set(holders)),
                      "missing": [slot for slot in slots if not case.get("6W1H", {}).get(slot)], "judgments": []}
        if "event" in case:
            event = case["event"]
            if not isinstance(event, dict) or event.get("type") not in ("Notification", "DecisionRequest"):
                raise ValueError(f"{cid}: event.type must be Notification or DecisionRequest")
            target = "notifiedParty" if event["type"] == "Notification" else "decisionRequestedFrom"
            roles = {"sender": case.get("actor"), target: case.get("6W1H", {}).get("誰へ"),
                     "content": case.get("6W1H", {}).get("何を")}
            if "requestedDecision" in event:
                if event["type"] != "DecisionRequest":
                    raise ValueError(f"{cid}: requestedDecision requires a DecisionRequest")
                roles["requestedDecision"] = ot._nonempty_str(event["requestedDecision"], "requestedDecision")
            found[cid]["event"] = {"id": "event:" + cid, "type": event["type"],
                                   **{k: ot._nonempty_str(v, k) for k, v in roles.items() if v is not None and v != ""}}
    # Every record includes even the custom markers used only by another record in this corpus.
    profile = dict.fromkeys(MARKERS)
    for case in raw_cases:
        entries = case.get("markers", {})
        if not isinstance(entries, dict):
            raise ValueError("markers must be an object")
        profile.update(dict.fromkeys(entries))
    for case in raw_cases:
        entries = case.get("markers", {})
        if require_markers:
            missing = [marker for marker in profile if marker not in entries]
            if missing:
                raise ValueError(f"{case['id']}: missing marker slots: {', '.join(missing)}")
        found[case["id"]]["markers"] = marker_slots(entries, profile)
    for judgment in raw_judgments:
        cid = judgment.get("case") if isinstance(judgment, dict) else None
        if cid not in found or judgment.get("concept") not in held or not isinstance(judgment.get("holds"), bool):
            raise ValueError("a judgment names a known case, an observed concept and holds (true / false)")
        candidate = found[cid]["candidate"]
        found[cid]["judgments"].append({**{k: judgment[k] for k in ("concept", "holds", "actor", "role", "note", "evidence") if k in judgment},
                                        "basis": "observed", "agrees": None if candidate is None else (judgment["concept"] == candidate["concept"]) == judgment["holds"]})
    for row in found.values():
        agrees = [j["agrees"] for j in row["judgments"]]
        decisions = collections.defaultdict(set)
        for judgment in row["judgments"]:
            decisions[judgment["concept"]].add(judgment["holds"])
        conflicts = sorted(concept for concept, values in decisions.items() if len(values) == 2)
        row["conflicting_judgments"] = conflicts
        if conflicts or False in agrees:
            row["status"] = "disputed"
        elif not agrees:
            row["status"] = "pending"
        elif row["candidate"] is None:
            row["status"] = "judged"
        else:
            row["status"] = "confirmed"
    count = lambda key, value: sum(row[key] == value for row in found.values())
    roles = lambda rows: dict(sorted(collections.Counter(row["role"] for row in rows if "role" in row).items()))
    return {"cases": found, "summary": {
        "cases": len(found), "candidate": sum(row["candidate"] is not None for row in found.values()),
        "to_model": sum(bool(row["to_model"]) for row in found.values()),
        **{status: count("status", status) for status in ("confirmed", "disputed", "judged", "pending")},
        "roles": {"cases": roles(found.values()), "judgments": roles(j for row in found.values() for j in row["judgments"])}}}


def equivalent(left, right, *, limit=16):
    """Do two rules agree on every truth assignment of their features (at most ``limit`` of them).

    ``counterexample`` is the set of present features on which they first differ. Equivalence to ``["AND"]``
    (always true) means the rule is a tautology.
    """
    names = sorted(set(atoms(left)) | set(atoms(right)))
    for present in _assignments(names, limit):
        if holds(left, present) != holds(right, present):
            return {"equivalent": False, "counterexample": sorted(present), "atoms": names, "basis": "hypothesis"}
    return {"equivalent": True, "counterexample": None, "atoms": names, "basis": "proof"}


# ---------------------------------------------------------------- command line

def _rule(text):
    """A rule on the command line: JSON (["AND", "a", ["NOR", "b"]]) or a bare feature name."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def _corpus(parser):
    parser.add_argument("graph", type=Path, help="concept corpus JSON, .jsonl#corpus-id, or - for stdin")


def _rules_arguments(parser):
    _corpus(parser)
    parser.add_argument("terms", nargs="*", help="concepts (default: the corpus seeds, else every concept)")


def _judge_arguments(parser):
    _corpus(parser)
    parser.add_argument("concept")
    parser.add_argument("rule", type=_rule, help='JSON such as \'["AND", "弦楽器", ["NOR", "4弦標準"]]\'')


def _rule_arguments(parser):
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("rule", nargs="?", help="one feature name or JSON rule")
    inputs.add_argument("--rule", dest="tokens", nargs="+", metavar="TOKEN",
                        help="prefix notation, e.g. OR NOT reviewed mergeable")


def _input_rule(args):
    if args.tokens is None:
        return _rule(args.rule)
    # Read prefix notation backwards: operands are on the stack when their operator arrives.
    stack = []
    for token in reversed(args.tokens):
        if token not in OPS:
            stack.append(token)
            continue
        count = 1 if token == "NOT" else 2
        if len(stack) < count:
            raise ValueError(f"{token} needs {count} operands in --rule")
        stack.append([token, *(stack.pop() for _ in range(count))])
    if len(stack) != 1:
        raise ValueError("--rule expects a single prefix expression")
    return stack[0]


def _classify_arguments(parser):
    _rule_arguments(parser)
    parser.add_argument("--ttl", action="store_true", help="emit the truth-table result as Turtle")


def _classify(args):
    rule = _input_rule(args)
    result = classify(rule)
    if args.ttl:
        from tautolib.truth import formula_graph
        return formula_graph(rule, result).serialize(format="turtle"), False
    return result, False


def evaluate_nodes(graph, rule, *, node_type=None, partial=False):
    """Check boolean properties for each selected node. Missing evidence stays unknown."""
    evaluate = ot.prepare_fact_evaluator(rule)  # validate even for an empty selection
    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list):
        raise ValueError("expected a graph with a nodes array")
    rows = []
    counts = {"holds": 0, "violated": 0, "unknown": 0}
    for node in graph["nodes"]:
        if not isinstance(node, dict) or not isinstance(node.get("id"), str):
            raise ValueError("expected a node with a string id")
        if node_type is not None and node.get("type") != node_type:
            continue
        result = evaluate(node, partial=partial)
        rows.append({"id": node["id"], **result})
        counts[result["verdict"]] += 1
    return {"nodes": rows, "counts": counts}


def _evaluate_arguments(parser):
    parser.add_argument("graph", type=Path, help="graph JSON file, or - for stdin")
    parser.add_argument("--type", dest="node_type", help="only evaluate nodes of this type")
    parser.add_argument("--partial", action="store_true", help="check both values of missing facts (up to 16 per node)")
    _rule_arguments(parser)


def _evaluate(args):
    result = evaluate_nodes(ot._read_json(args.graph), _input_rule(args), node_type=args.node_type, partial=args.partial)
    counts = result["counts"]
    return result, bool(not result["nodes"] or counts["unknown"] or counts["violated"])


def _equivalent_arguments(parser):
    parser.add_argument("left", type=_rule)
    parser.add_argument("right", type=_rule)


def _rules(args):
    corpus = ot._read_json(args.graph)
    names = args.terms or corpus.get("seeds") or sorted(ot.define_concepts(corpus)["concepts"])
    found = {name: rules(corpus, name) for name in names}
    return found, any(row["definition"] is None for row in found.values())


def _judge(args):
    found = judge(ot._read_json(args.graph), args.concept, args.rule)
    return found, found["verdict"] != "reversible"


def _equivalent(args):
    found = equivalent(args.left, args.right)
    return found, not found["equivalent"]


def _guess_arguments(parser):
    _rules_arguments(parser)
    parser.add_argument("--lies", type=int, default=0, help="answers against a candidate it survives (default 0)")
    parser.add_argument("--sure", type=float, default=1.0,
                        help="confidence to reach before answering, in identifications (1: one answer no one else gives, the default)")

    parser.add_argument("--binary", action="store_true", help="ask only yes/no feature questions, as in the chat")
    parser.add_argument("--confirm-name", action="store_true", help="simulate a final yes/no confirmation of the candidate name")


def _guess(args):
    found = guess_report(ot._read_json(args.graph), args.terms or None, lies=args.lies, sure=args.sure,
                         binary=args.binary, confirm_name=args.confirm_name)
    return found, found["summary"]["honest"]["reached"] < found["summary"]["honest"]["games"]


def _holdout(args):
    found = holdout(ot._read_json(args.graph), args.terms or None)
    summary = found["summary"]
    return found, bool(summary["unseen"]["fp"]) or summary["defined"] < summary["seeds"]


def _wobble_arguments(parser):
    _corpus(parser)
    parser.add_argument("words", nargs="*", help="words to look up by their names: exact, notation folded, one character apart")


def _candidates_arguments(parser):
    _corpus(parser)
    parser.add_argument("candidates", type=Path, help="candidate-json/1 from an external model script, or - for stdin")


def _candidates(args):
    found = candidate_report(ot._read_json(args.graph), ot._read_json(args.candidates))
    return found, found["summary"]["model"]["reached"] < found["summary"]["model"]["games"]


def _wobble(args):
    found = wobble(ot._read_json(args.graph), args.words)
    return found, bool(found["rephrase"])


def _cases_arguments(parser):
    parser.add_argument("--require-markers", action="store_true", help="require every marker key in the input, including null slots")
    _corpus(parser)
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--ttl", action="store_true", help="emit attributed case judgments as Turtle")
    output.add_argument("--graph", dest="as_graph", action="store_true", help="emit case statuses, candidates and judgments as nodes and edges")
    parser.add_argument("--sure", type=float, default=1.0, help="weight the case's elements need before a concept is its candidate (default 1)")


def _cases(args):
    corpus = ot._read_json(args.graph)
    found = cases(corpus, sure=args.sure, require_markers=args.require_markers)
    disputed = bool(found["summary"]["disputed"])
    if args.ttl:
        from tautolib.truth import judgment_graph
        return judgment_graph(corpus, found["cases"]).serialize(format="turtle"), disputed
    if not args.as_graph:
        return found, disputed
    return case_graph(corpus, found), disputed


def case_graph(corpus, found):
    """事例の状態・候補・判断を nodes と edges にする。``cases --graph`` と同じ文書。

    事例ノードにはマーカーを残す。TOL へ渡す投影はそれを落とす。
    """
    _, meta, _, _ = ot._normalize_corpus(corpus)
    nodes, edges = {}, []
    for case_id, row in found["cases"].items():
        cid = "case:" + case_id
        nodes[cid] = f"{case_id} ({row['status']})"
        if candidate := row["candidate"]:
            target = "concept:" + candidate["id"]
            nodes[target] = candidate["concept"]
            edges.append(dict(source=cid, kind="candidate", basis=candidate["basis"], target=target))
        for element in row["to_model"]:
            target = "elem:" + element
            nodes[target] = element
            edges.append(dict(source=cid, kind="to_model", target=target))
        for i, judgment in enumerate(row["judgments"]):
            jid = f"judgment:{case_id}:{i}"
            nodes[jid] = judgment.get("actor") or jid
            target = "concept:" + meta[judgment["concept"]].get("id", judgment["concept"])
            nodes[target] = judgment["concept"]
            edges.append(dict(source=cid, kind="judgment", target=jid))
            edges.append(dict(source=jid, kind="holds " + str(judgment["holds"]).lower(), target=target))
    result_nodes = []
    for key, name in nodes.items():
        node = {"id": key, "name": name}
        if key.startswith("case:"):
            node["markers"] = found["cases"][key[5:]]["markers"]
        result_nodes.append(node)
    return {"nodes": result_nodes, "edges": edges}


def edition_narrative(subject):
    """Group reviewed edition attestations by subject-local claim ID, in editorial order."""
    claims = subject["claims"]
    evidence = {key: {} for key in claims}
    for edition, entry in subject["editions"].items():
        source = entry["source"]
        if not isinstance(source, str) or not source.strip():
            raise ValueError(f"{edition}: missing source")
        for key in entry["claims"]:
            if key not in claims:
                raise ValueError(f"{edition}: unknown claim {key!r}")
            evidence[key][edition] = source
    rows = []
    for key, sentence in claims.items():
        if not evidence[key]:
            raise ValueError(f"{key}: claim has no edition")
        if not isinstance(sentence, str) or not sentence.strip():
            raise ValueError(f"{key}: missing sentence")
        rows.append({"id": key, "text": sentence, "sources": evidence[key]})
    result = {"name": subject["name"], "narrative": "".join(row["text"] for row in rows), "claims": rows}
    if "no_entry" in subject:
        if subject["editions"].keys() & subject["no_entry"].keys():
            raise ValueError("an edition cannot both have and lack an entry")
        result["no_entry"] = subject["no_entry"]
    return result


def _narrate_arguments(parser):
    parser.add_argument("graph", type=Path, help="edition annotations by subject ID, or - for stdin")
    parser.add_argument("subject", help="subject ID")
    parser.add_argument("--sources", action="store_true", help="include each claim and its edition sources as JSON")


def _narrate(args):
    result = edition_narrative(ot._read_json(args.graph)[args.subject])
    return (result if args.sources else result["narrative"] + "\n"), False


def main(argv=None):
    """Exit codes as the core: 0 answered, 1 input error, 2 answered and something needs a look."""
    return ot.main(argv, commands=(
        ("narrate", "tell each attested claim once across editions", _narrate_arguments, _narrate),
        ("marker-template", "emit all standard marker slots for annotating a case", lambda parser: None,
         lambda args: (marker_slots({}), False)),
        ("rules", "🧩 第二弾 · ⚖️ candidate rules per concept, judged; the first reversible one is the definition", _rules_arguments, _rules),
        ("judge", "🧩 第二弾 · 🧮 one rule as the judge of a concept: FN / FP / accuracy / propositions", _judge_arguments, _judge),
        ("evaluate", "check a rule against saved node properties", _evaluate_arguments, _evaluate),
        ("classify", "classify one propositional rule by its truth table", _classify_arguments, _classify),
        ("equivalent", "🧩 第二弾 · ✅ two rules on every truth assignment (proof) or a counterexample", _equivalent_arguments, _equivalent),
        ("holdout", "🧩 第二弾 · 🙈 unseen concepts and 🎭 masked elements: how definitions hold on what they were not built from", _rules_arguments, _holdout),
        ("guess", "🧩 第二弾 · 🎯 guessing game: questions to reach each concept, honest / forgetting / unseen", _guess_arguments, _guess),
        ("candidates", "🤖 external model candidate JSON (basis=hypothesis) vs wobble / guess, same queries and metrics", _candidates_arguments, _candidates),
        ("wobble", "🧩 第二弾 · 🔤 shake the names: near names, a name that splits, names inside the thing side, shaken names coming back", _wobble_arguments, _wobble),
        ("cases", "🧩 第三弾 · 📋 observed cases read against the concepts, apart from the judgments people made", _cases_arguments, _cases)))


if __name__ == "__main__":
    raise SystemExit(main())


def standing(edges, node):
    """The level a node stands on: the weakest basis among everything it rests on, however deep.

    ``level`` is None when nothing is stated for the node to rest on — a given, which is not a proof.
    ``tautology`` is true only when every edge underneath is at the proof level.
    """
    edges = list(edges)
    rows = ot.why(edges, node, depth=len(edges) + 1, limit=len(edges) + 1)["rows"]
    level = min((row["weakest"] for row in rows), key=ot.BASIS.index, default=None)
    return {"node": node, "level": level, "edges": len(rows), "tautology": level == "proof"}


def gaps(edges):
    """What is left before the graph is at the tautology level: the edges below proof, weakest first."""
    edges = list(edges)
    below = [edge for edge in edges if ot._basis(edge) != "proof"]
    below.sort(key=lambda edge: (ot.BASIS.index(ot._basis(edge)), edge["kind"], edge["source"], edge["target"]))
    return {"edges": len(edges), "proof": len(edges) - len(below), "gaps": below}


def entailed(edges, kinds):
    """Proof edges that follow by transitivity and are not stated at the proof level yet.

    ``kinds`` are the edge kinds the caller declares transitive (an implication between rules, "must come
    before"). From a → b and b → c, both proof, a → c holds for every case too; ``via`` keeps the chain.
    Edges below proof entail nothing here, and an edge stated only below proof is returned so it can be raised.
    """
    found = []
    for kind in dict.fromkeys(kinds):
        proven = [edge for edge in edges if edge["kind"] == kind and ot._basis(edge) == "proof"]
        stated = {(edge["source"], edge["target"]) for edge in proven}
        for source in sorted({edge["source"] for edge in proven}):
            for row in ot.reach(proven, [source], limit=len(proven) + 1)["rows"]:
                if (source, row["node"]) not in stated:
                    found.append({"kind": kind, "source": source, "target": row["node"], "basis": "proof", "via": row["via"]})
    return found
