"""Inspect, visualize and search directed graphs supplied by callers."""
import base64
import math
import re
import unicodedata
from collections import Counter
from graphlib import CycleError, TopologicalSorter

__all__ = ["relation_cycles", "topological_order", "rdf_graph_mermaid", "graph_mermaid", "mermaid_renderer_js",
           "text_grams", "vector_index", "search", "pack_vector", "unpack_vector", "neighbors", "numeric_index", "weighted_rms", "numeric_search",
           "edge_cycle_basis", "edge_directed_cycle", "edge_dominators", "edge_articulation_points",
           "edge_collapse_reciprocal", "edge_transitivity_witness"]


def relation_cycles(edges, *, limit=5):
    """Representative cycles, reported and never fatal: a graph with guesses and refutations need not be a DAG."""
    out = {}
    for edge in edges:
        out.setdefault(edge["source"], []).append(edge["target"])
    colour, found = {}, []
    for start in sorted(out):
        if colour.get(start):
            continue
        stack, path = [(start, iter(sorted(out[start])))], [start]
        colour[start] = 1
        while stack and len(found) < limit:
            node, children = stack[-1]
            child = next(children, None)
            if child is None:
                colour[node] = 2
                stack.pop()
                path.pop()
            elif colour.get(child) == 1:
                found.append(path[path.index(child):] + [child])
            elif not colour.get(child):
                colour[child] = 1
                path.append(child)
                stack.append((child, iter(sorted(out.get(child, ())))))
    return found

def topological_order(edges):
    """Order nodes so each edge's source comes before its target.

    On success ``cycle`` is None and ``order`` lists every node that appears as a source or target; on a
    cycle, ``order`` is empty and ``cycle`` is the node list (first node repeated at the end). Ask the core
    ``order`` instead when the acyclic remainder should still be ordered.
    """
    predecessors = {}
    for edge in edges:
        predecessors.setdefault(edge["source"], set())
        predecessors.setdefault(edge["target"], set()).add(edge["source"])
    sorter = TopologicalSorter({key: sorted(values) for key, values in predecessors.items()})
    try:
        sorter.prepare()
    except CycleError as error:
        return {"order": [], "cycle": list(error.args[1])}
    ordered = []
    while sorter.is_active():
        ready = sorted(sorter.get_ready())
        ordered.extend(ready)
        sorter.done(*ready)
    return {"order": ordered, "cycle": None}


def _occurrence_input(edges, keys):
    """Validate generic ordered edge occurrences without deduplicating them."""
    edges = list(edges)
    if any(not isinstance(edge, (tuple, list)) or len(edge) != 3
           or any(not isinstance(item, str) or not item for item in edge) for edge in edges):
        raise ValueError("expected nonempty string (source, predicate, target) occurrences")
    keys = [(p, s, t) for s, p, t in edges] if keys is None else list(keys)
    if len(keys) != len(edges):
        raise ValueError("one ordering key required per edge occurrence")
    return edges, keys


def edge_collapse_reciprocal(edges, directions, *, keys=None):
    """Indices retained after folding only declared mutual/undirected relations.

    Retain all low-to-high occurrences when both orientations exist; otherwise
    retain the original orientation. Self-loops and directed relations remain.
    Optional keys determine output order; the input rows are never modified.
    """
    edges, keys = _occurrence_input(edges, keys)
    if not isinstance(directions, dict):
        raise ValueError("directions must be an object")
    mutual = {"mutual", "undirected"}
    directed = {"forward", "directed"}
    for name, direction in directions.items():
        if not isinstance(name, str) or not name:
            raise ValueError("direction keys must be non-empty strings")
        if not isinstance(direction, str) or direction not in mutual | directed:
            raise ValueError(f"unknown direction {direction!r}")
    buckets = {}
    kept = []
    for index, (source, relation, target) in enumerate(edges):
        if directions.get(relation, "directed") not in mutual or source == target:
            kept.append(index)
            continue
        if source <= target:
            low, high, side = source, target, "low"
        else:
            low, high, side = target, source, "high"
        buckets.setdefault((relation, low, high), {"low": [], "high": []})[side].append(index)
    for key in sorted(buckets):
        bucket = buckets[key]
        if bucket["low"] and bucket["high"]:
            kept.extend(bucket["low"])
        else:
            kept.extend(bucket["low"])
            kept.extend(bucket["high"])
    kept.sort(key=keys.__getitem__)
    return kept


def edge_transitivity_witness(edges, *, keys=None):
    """Indices of a two-step directed path missing its distinct-endpoint chord.

    Return None if no such witness exists in the selected occurrence list.
    Return-to-start paths are deliberately excluded; they are cycles, not
    missing non-reflexive chords. Relations are not implicitly filtered.
    Keys and original indices determine the same deterministic tie order
    used by evidence consumers. Absence in this input is not proof of falsity.
    """
    edges, keys = _occurrence_input(edges, keys)
    present = {(source, target) for source, _, target in edges}
    by_source = _adjacency_by_source(edges)
    winner = None
    for index, (source, _, middle) in enumerate(edges):
        for follow in by_source.get(middle, ()):
            nxt = edges[follow][2]
            if source == nxt:
                continue
            if (source, nxt) in present:
                continue
            key = (keys[index], index, keys[follow], follow)
            if winner is None or key < winner[0]:
                winner = (key, index, follow)
    return None if winner is None else list(winner[1:])


def _cycle_key(indices, keys):
    return [keys[index] for index in indices]


def _canonical_cycle(indices, keys):
    sequences = (list(indices), list(reversed(indices)))
    candidates = []
    for sequence in sequences:
        for offset in range(len(sequence)):
            candidates.append(sequence[offset:] + sequence[:offset])
    return min(candidates, key=lambda sequence: _cycle_key(sequence, keys))


def edge_cycle_basis(edges, *, keys=None):
    """Fundamental basis of an undirected edge-occurrence multigraph.

    Each (source, predicate, target) occurrence remains distinct, including
    reciprocal edges, parallel copies and loops. Isolated nodes do not affect
    the basis; counts refer to incident nodes. Return original edge indices,
    in canonical walk order, and E-V+C. Optional comparable occurrence keys
    preserve caller-specific deterministic tie ordering without importing
    evidence metadata into this algorithm.
    """
    edges, keys = _occurrence_input(edges, keys)
    adjacent = {}
    for index, edge in enumerate(edges):
        source, target = edge[0], edge[2]
        adjacent.setdefault(source, []).append((target, index))
        if source != target:
            adjacent.setdefault(target, []).append((source, index))
    for node in adjacent:
        adjacent[node].sort(key=lambda item: (item[0], keys[item[1]], item[1]))
    used, visited, parent, parent_edge = set(), set(), {}, {}
    found = []

    def absorb(start):
        stack = [start]
        while True:
            if not stack:
                break
            node = stack[-1]
            stepped = False
            for neighbor, index in adjacent[node]:
                if index in used:
                    continue
                used.add(index)
                if neighbor not in visited:
                    visited.add(neighbor)
                    parent[neighbor] = node
                    parent_edge[neighbor] = index
                    stack.append(neighbor)
                    stepped = True
                    break
                cycle = []
                if neighbor != node:
                    current = node
                    while True:
                        cycle.append(parent_edge[current])
                        current = parent[current]
                        if current == neighbor:
                            break
                cycle.append(index)
                found.append(_canonical_cycle(cycle, keys))
                stepped = True
                break
            if not stepped:
                stack.pop()

    components = 0
    for start in sorted(adjacent):
        if start in visited:
            continue
        components += 1
        visited.add(start)
        parent[start] = None
        absorb(start)
    edge_count = len(edges)
    node_count = len(adjacent)
    independent = edge_count - node_count + components
    found.sort(key=lambda cycle: _cycle_key(cycle, keys))
    return {
        "counts": {"components": components, "edges": edge_count, "nodes": node_count},
        "cycles": found,
        "independent_cycles": independent,
    }


def _adjacency_by_source(edges):
    adjacent = {}
    for index, edge in enumerate(edges):
        adjacent.setdefault(edge[0], []).append(index)
    return adjacent


def _incoming_by_target(edges):
    incoming = {}
    for index, edge in enumerate(edges):
        incoming.setdefault(edge[2], []).append(index)
    return incoming


def _shortest_directed_length(edges, adjacent):
    """Fewest edges in a simple directed cycle, counting a self-loop as one."""
    best = None
    for start in sorted(adjacent):
        dist = {start: 0}
        queue = [start]
        head = 0
        while True:
            if head >= len(queue):
                break
            node = queue[head]
            head += 1
            for index in adjacent.get(node, ()):
                nxt = edges[index][2]
                step = dist[node] + 1
                if nxt == start:
                    if best is None or step < best:
                        best = step
                    continue
                if nxt not in dist:
                    dist[nxt] = step
                    queue.append(nxt)
    return best


def _distance_toward(edges, incoming, goal):
    """Shortest-path distance to ``goal``, by breadth-first search on reversed edges."""
    dist = {goal: 0}
    queue = [goal]
    head = 0
    while True:
        if head >= len(queue):
            break
        node = queue[head]
        head += 1
        for index in incoming.get(node, ()):
            prev = edges[index][0]
            if prev not in dist:
                dist[prev] = dist[node] + 1
                queue.append(prev)
    return dist


def _distances_toward_all(edges, incoming):
    nodes = []
    seen = set()
    for edge in edges:
        for node in (edge[0], edge[2]):
            if node not in seen:
                seen.add(node)
                nodes.append(node)
    toward = {}
    for node in nodes:
        toward[node] = _distance_toward(edges, incoming, node)
    return toward


def _girth_edge(edges, toward, length, keys):
    """Minimum edge that lies on some simple cycle of ``length`` edges."""
    chosen = None
    best_rank = None
    need = length - 1
    for index, edge in enumerate(edges):
        back = toward[edge[0]].get(edge[2])
        if back is None or back != need:
            continue
        rank = (keys[index], index)
        if best_rank is None or rank < best_rank:
            best_rank = rank
            chosen = index
    return chosen


def _shortest_return(edges, adjacent, toward, origin, length, keys):
    """Lexicographically smallest shortest path from the far end back to the start."""
    goal = edges[origin][0]
    node = edges[origin][2]
    indices = [origin]
    left = length - 1
    while True:
        if left == 0:
            break
        here = toward[goal][node]
        picked = None
        picked_rank = None
        for index in adjacent.get(node, ()):
            nxt = edges[index][2]
            dist_nxt = toward[goal].get(nxt)
            if dist_nxt is None or dist_nxt != here - 1:
                continue
            rank = (keys[index], index)
            if picked_rank is None or rank < picked_rank:
                picked_rank = rank
                picked = index
        indices.append(picked)
        node = edges[picked][2]
        left -= 1
    return indices


def _directed_search(edges, adjacent, length, keys):
    incoming = _incoming_by_target(edges)
    toward = _distances_toward_all(edges, incoming)
    origin = _girth_edge(edges, toward, length, keys)
    return _shortest_return(edges, adjacent, toward, origin, length, keys)


def edge_directed_cycle(edges, *, keys=None):
    """Indices of a shortest simple directed cycle, or None.

    Preserve occurrences and directions, prefer shortest length then the
    least rotated sequence of (key, occurrence index). Self-loops count as
    one and parallel forward edges alone are not a cycle. Do not enumerate
    exponentially many tied paths.
    """
    edges, keys = _occurrence_input(edges, keys)
    adjacent = _adjacency_by_source(edges)
    length = _shortest_directed_length(edges, adjacent)
    if length is None:
        return None
    return _directed_search(edges, adjacent, length, keys)


def _occurrence_adjacency(edges):
    outward, inward = {}, {}
    for edge in edges:
        outward.setdefault(edge[0], set()).add(edge[2])
        inward.setdefault(edge[2], set()).add(edge[0])
    return (
        {node: sorted(values) for node, values in outward.items()},
        {node: sorted(values) for node, values in inward.items()},
    )


def _reverse_postorder(start, outward):
    seen = {start}
    frames = {start: iter(outward.get(start, ()))}
    active = [start]
    post = []
    while True:
        if not active:
            break
        node = active[-1]
        advanced = False
        for child in frames[node]:
            if child in seen:
                continue
            seen.add(child)
            frames[child] = iter(outward.get(child, ()))
            active.append(child)
            advanced = True
            break
        if not advanced:
            post.append(active.pop())
    post.reverse()
    return post


def _intersect(left, right, idom, index):
    while left != right:
        while index[left] > index[right]:
            left = idom[left]
        while index[right] > index[left]:
            right = idom[right]
    return left


def _immediate_dominators(roots, edges):
    """Iterative Cooper–Harvey–Kennedy immediate dominators, rooted at a virtual entry."""
    super_root = object()
    outward, inward = _occurrence_adjacency(edges)
    outward[super_root] = list(roots)
    for root in roots:
        inward[root] = [super_root, *inward.get(root, ())]
    order = _reverse_postorder(super_root, outward)
    index = {node: position for position, node in enumerate(order)}
    idom = {super_root: super_root}
    changed = True
    while True:
        if not changed:
            break
        changed = False
        for node in order:
            if node is super_root:
                continue
            ready = [item for item in inward.get(node, ()) if item in idom]
            new_idom = ready[0]
            for other in ready[1:]:
                new_idom = _intersect(other, new_idom, idom, index)
            if node not in idom or idom[node] != new_idom:
                idom[node] = new_idom
                changed = True
    return {node: None if idom[node] is super_root else idom[node] for node in order if node is not super_root}


def undirected_low_links(adj, *, blocks=False):
    """One iterative undirected low-link traversal shared by all cut queries."""
    rank = {n: i for i, n in enumerate(adj)}
    discover, low, parent = {}, {}, {}
    children = Counter()
    points, cuts, components, edges = set(), [], [], []
    for start in adj:
        if start in discover:
            continue
        discover[start] = low[start] = len(discover)
        if blocks and not adj[start]:
            components.append([start])
        stack = [(start, iter(adj[start]))]
        while stack:
            node, neighbors = stack[-1]
            other = next(neighbors, None)
            if other is None:
                stack.pop()
                if node not in parent:
                    if children[node] > 1:
                        points.add(node)
                    continue
                p = parent[node]
                low[p] = min(low[p], low[node])
                if low[node] > discover[p]:
                    cuts.append(tuple(sorted((p, node), key=rank.__getitem__)))
                if low[node] >= discover[p]:
                    if p in parent:
                        points.add(p)
                    if blocks:
                        vertices = set()
                        while edges:
                            edge = edges.pop()
                            vertices.update(edge)
                            if edge == (p, node):
                                break
                        components.append(sorted(vertices, key=rank.__getitem__))
            elif other not in discover:
                parent[other] = node
                children[node] += 1
                discover[other] = low[other] = len(discover)
                if blocks:
                    edges.append((node, other))
                stack.append((other, iter(adj[other])))
            elif parent.get(node) != other and discover[other] < discover[node]:
                low[node] = min(low[node], discover[other])
                if blocks:
                    edges.append((node, other))
    return {
        "bridges": sorted(cuts, key=lambda e: (rank[e[0]], rank[e[1]])),
        "articulation_points": [n for n in adj if n in points],
        "biconnected_components": sorted(components, key=lambda group: [rank[n] for n in group]),
    }


def edge_dominators(edges, roots, *, nodes=()):
    """Multi-entry immediate dominators and affected reachable vertices.

    A virtual entry connects all declared roots. Return the idom mapping
    (None for a vertex immediately dominated by the virtual entry), dominated
    sets including the vertex itself, and separately unreachable vertices.
    Repeated edges do not affect reachability. Explicit isolated roots count.
    """
    edges, _ = _occurrence_input(edges, None)
    if isinstance(roots, (str, bytes)) or isinstance(nodes, (str, bytes)):
        raise ValueError("roots and nodes must be collections of IDs")
    roots, nodes = list(roots), list(nodes)
    if not roots or any(not isinstance(n, str) or not n for n in roots + nodes):
        raise ValueError("nonempty string roots and node IDs required")
    roots = sorted(set(roots))
    declared = set(nodes) | set(roots) | {n for s, _, t in edges for n in (s, t)}
    idom = _immediate_dominators(roots, edges)
    children = {node: [] for node in idom}
    for node, parent in idom.items():
        if parent is not None:
            children[parent].append(node)
    # Iterative postorder, no recursive depth limit.
    dominated = {}
    stack = [(node, False) for node, parent in idom.items() if parent is None]
    while stack:
        node, visited = stack.pop()
        if visited:
            dominated[node] = sorted([node, *(n for child in children[node]
                                              for n in dominated[child])])
        else:
            stack.append((node, True))
            stack.extend((child, False) for child in children[node])
    return {"immediate_dominators": idom, "dominated": dominated,
            "unreachable": sorted(declared - idom.keys())}


def edge_articulation_points(edges, *, nodes=()):
    """Articulation vertices of the simple undirected occurrence projection."""
    edges, _ = _occurrence_input(edges, None)
    if isinstance(nodes, (str, bytes)):
        raise ValueError("nodes must be a collection of IDs")
    adj = {n: set() for n in nodes}
    if any(not isinstance(n, str) or not n for n in adj):
        raise ValueError("nonempty string node IDs required")
    for s, _, t in edges:
        adj.setdefault(s, set())
        adj.setdefault(t, set())
        if s != t:
            adj[s].add(t)
            adj[t].add(s)
    return sorted(undirected_low_links(adj)["articulation_points"])


def rdf_graph_mermaid(graph, *, focus=None):
    """Draw an already parsed RDF graph with its namespace labels."""
    triples = [tuple(term.n3(graph.namespace_manager) for term in triple) for triple in graph]
    return _diagram({}, triples, focus)


def graph_mermaid(data, *, focus=None):
    """Draw the topology of an OTL graph, optionally just one node and its neighbours."""
    labels = {n["id"]: n.get("name", n["id"]) for n in data["nodes"]}
    if "edges" in data:
        triples = []
        for edge in data["edges"]:
            kind = edge["kind"] if "kind" in edge else edge["relation"]
            if edge.get("basis"):
                kind += " (" + edge["basis"] + ")"
            triples.append((edge["source"], kind, edge["target"]))
    else:
        # OTL graph JSON stores each RDF predicate on the directed statement.
        triples = [(r["start"]["id"], r["properties"]["predicate"], r["end"]["id"])
                   for r in data["rels"]]
    return _diagram(labels, triples, focus)


def _diagram(labels, triples, focus):
    terms = set(labels)
    for source, _, target in triples:
        terms.update((source, target))
    if focus is not None:
        if focus not in terms:
            raise ValueError(f"Unknown focus node: {focus}")
        triples = [t for t in triples if focus in (t[0], t[2])]
        terms = {focus} | {term for source, _, target in triples for term in (source, target)}
    terms = sorted(terms)
    ids = {term: f"n{i}" for i, term in enumerate(terms)}

    def label(value):
        # Mermaid decimal entities keep RDF strings inside their quoted labels.
        return "".join(c if c.isalnum() or c in " ._:-" else f"#{ord(c)};" for c in value)

    lines = ["```mermaid", "flowchart TD"]
    for term in terms:
        lines.append(f'  {ids[term]}["{label(labels.get(term, term))}"]')
    for subject, predicate, obj in sorted(triples):
        lines.append(f'  {ids[subject]} -->|"{label(predicate)}"| {ids[obj]}')
    return "\n".join([*lines, "```", ""])


def mermaid_renderer_js():
    """ES module exporting renderDiagram(id, source); loads the pinned CDN on first render."""
    return """let renderer;
export async function renderDiagram(id, source) {
  renderer ??= import('https://cdn.jsdelivr.net/npm/mermaid@11.12.1/dist/mermaid.esm.min.mjs')
    .then(({default: mermaid}) => {
      mermaid.initialize({startOnLoad: false, securityLevel: 'strict'});
      return mermaid;
    });
  const mermaid = await renderer;
  return (await mermaid.render(id, source)).svg;
}
"""


# 🧮 Vectors for a graph's nodes, so a word finds its node: one lexical index (any host, no model) and, when a host has
# embeddings of its own (an embedding model run elsewhere), their nearest neighbours. Standard library only (Pyodide too).

def text_grams(text, *, sizes=(2, 3)):
    """🔡 What a text is made of, counted: its character n-grams (NFKC, case folded, each word padded with spaces) and, for an
    ASCII identifier, the word and its camelCase / snake_case parts (``ModuleNotFoundError`` → module · not · found · error)."""
    folded = unicodedata.normalize("NFKC", text)
    grams = Counter()
    for word in re.findall(r"[A-Za-z0-9_]+|[^\sA-Za-z0-9_]+", folded):
        if word[0].isascii() and (word[0].isalnum() or word[0] == "_"):
            parts = [p for p in re.split(r"_+|(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", word) if p]
            for part in {word, *parts}:
                grams["w:" + part.casefold()] += 1
        padded = f" {word.casefold()} "
        for n in sizes:
            for i in range(len(padded) - n + 1):
                grams[padded[i:i + n]] += 1
    return grams


def vector_index(texts, *, keep=48, sizes=(2, 3), doc_tf_cap=None):
    """🧮 TF-IDF character grams, optionally saturating repeated *document* terms.

    A positive ``doc_tf_cap`` limits each document gram's count *before*
    TF-IDF weighting and top-``keep`` selection. It prevents frequently
    repeated fields from monopolizing a small index. Query TF is unchanged:
    this is a document-indexing profile, not a new similarity engine.

    The default None retains the exact kg-vectors/1 output and ranking.
    The optional cap is recorded in otherwise JSON-serializable metadata.
    """
    if doc_tf_cap is not None and (isinstance(doc_tf_cap, bool)
                                   or not isinstance(doc_tf_cap, int) or doc_tf_cap < 1):
        raise ValueError("doc_tf_cap must be a positive integer or None")
    grams = {key: text_grams(text, sizes=sizes) for key, text in texts.items()}
    seen = Counter(gram for counted in grams.values() for gram in counted)
    idf = {gram: math.log((1 + len(grams)) / (1 + count)) + 1 for gram, count in seen.items()}
    docs = {}
    for key, counted in grams.items():
        weights = sorted(((gram, (1 + math.log(min(n, doc_tf_cap) if doc_tf_cap is not None else n)) * idf[gram])
                          for gram, n in counted.items()), key=lambda gw: (-gw[1], gw[0]))[:keep]
        norm = math.sqrt(sum(w * w for _, w in weights)) or 1.0
        docs[key] = {gram: round(w / norm, 4) for gram, w in weights}
    used = {gram for vector in docs.values() for gram in vector}
    index = {"schema": "kg-vectors/1", "kind": "char-ngram-tfidf", "sizes": list(sizes),
             "idf": {gram: round(idf[gram], 4) for gram in sorted(used)}, "docs": docs}
    if doc_tf_cap is not None:
        index["doc_tf_cap"] = doc_tf_cap
    return index


def search(index, query, *, k=5):
    """🔎 The ``k`` texts of a ``vector_index`` nearest a query (cosine), best first: [(id, score)], ties by id; grams the
    index never kept do not count, and a query that shares none finds nothing."""
    idf = index["idf"]
    weights = {gram: (1 + math.log(n)) * idf[gram] for gram, n in text_grams(query, sizes=tuple(index["sizes"])).items() if gram in idf}
    norm = math.sqrt(sum(w * w for w in weights.values()))
    if not norm:
        return []
    scored = ((key, sum(weights[g] * w for g, w in vector.items() if g in weights) / norm) for key, vector in index["docs"].items())
    return sorted(((key, round(score, 4)) for key, score in scored if score > 0), key=lambda ks: (-ks[1], ks[0]))[:k]


def pack_vector(vector):
    """📦 A dense vector (an embedding) as short text: L2-normalised, then signed bytes in base64 (``int8:`` + base64)."""
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return "int8:" + base64.b64encode(bytes((round(x / norm * 127) & 0xFF) for x in vector)).decode("ascii")


def unpack_vector(text):
    """📦 ``pack_vector``'s text back to floats (unit length up to rounding)."""
    if not text.startswith("int8:"):
        raise ValueError("a packed vector starts with int8:")
    return [(b - 256 if b > 127 else b) / 127 for b in base64.b64decode(text[5:])]


def neighbors(vectors, *, k=5, floor=0.0):
    """🧭 Each vector's ``k`` nearest others by cosine (id → [(id, score)], best first, ties by id; none under ``floor``).
    The vectors are a host's embeddings (packed or as floats), all of one length; a graph keeps the table, so a reader
    walks to what is near without the model."""
    unit = {}
    for key, vector in vectors.items():
        values = unpack_vector(vector) if isinstance(vector, str) else list(vector)
        norm = math.sqrt(sum(x * x for x in values)) or 1.0
        unit[key] = [x / norm for x in values]
    if len({len(v) for v in unit.values()}) > 1:
        raise ValueError("neighbors needs vectors of one length")
    table = {}
    for key, mine in unit.items():
        scored = ((other, sum(a * b for a, b in zip(mine, theirs))) for other, theirs in unit.items() if other != key)
        table[key] = sorted(((o, round(s, 4)) for o, s in scored if s >= floor), key=lambda os: (-os[1], os[0]))[:k]
    return table


# 📐 Measured quantities use a numerical metric, not cosine embedding similarity.
def _numeric_values(vector, *, length=None):
    if not isinstance(vector, (list, tuple)) or not vector:
        raise ValueError("numeric vector must be a nonempty list or tuple")
    if length is not None and len(vector) != length:
        raise ValueError("numeric vector dimensions differ")
    if any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) for v in vector):
        raise ValueError("numeric vectors must contain finite numbers only")
    return [float(v) for v in vector]


def numeric_index(vectors, *, dimensions=None, source_sha256=None):
    """JSON-serializable numeric index retaining magnitude, units and source identity.

    Missing/trace fields require an upstream explicit policy: no silent zeros.
    """
    if not isinstance(vectors, dict) or not vectors:
        raise ValueError("numeric index needs a nonempty id -> vector mapping")
    if source_sha256 is not None and (not isinstance(source_sha256, str) or
                                      re.fullmatch(r"[0-9a-f]{64}", source_sha256) is None):
        raise ValueError("source_sha256 must be a lowercase 64-character SHA256")
    docs, length = {}, None
    for key, vector in sorted(vectors.items()):
        if not isinstance(key, str) or not key:
            raise ValueError("numeric vector ids must be nonempty strings")
        values = _numeric_values(vector, length=length)
        length = len(values)
        docs[key] = values
    if dimensions is None:
        dimensions = [str(i) for i in range(length)]
    if not isinstance(dimensions, (tuple, list)) or len(dimensions) != length or any(
        not isinstance(item, str) or not item for item in dimensions
    ) or len(set(dimensions)) != length:
        raise ValueError("dimensions must uniquely name each numeric coordinate")
    return {"schema": "kg-numeric-vectors/1", "dimensions": list(dimensions),
            "source_sha256": source_sha256, "docs": docs}


def weighted_rms(a, b, *, weights, scales, active=None):
    """Distance in original units; unlike cosine, proportional quantities differ."""
    a = _numeric_values(a)
    b = _numeric_values(b, length=len(a))
    if len(weights) != len(a) or len(scales) != len(a):
        raise ValueError("weights and scales must match numeric dimensions")
    w = _numeric_values(weights, length=len(a))
    s = _numeric_values(scales, length=len(a))
    if any(v < 0 for v in w) or any(v <= 0 for v in s):
        raise ValueError("weights must be nonnegative and scales positive")
    if active is None:
        active = tuple(range(len(a)))
    active = tuple(active)
    if not active or len(set(active)) != len(active) or any(
        isinstance(i, bool) or not isinstance(i, int) or i not in range(len(a)) for i in active
    ):
        raise ValueError("active dimensions must be unique valid integer indices")
    total = math.fsum(w[i] for i in active)
    if total <= 0:
        raise ValueError("at least one active weight must be positive")
    score = math.sqrt(math.fsum(w[i] * ((a[i] - b[i]) / s[i]) ** 2 for i in active) / total)
    if not math.isfinite(score):
        raise ValueError("nonfinite numeric distance")
    return score


def numeric_search(index, query, *, k=5, weights=None, scales=None, active=None,
                   exclude=(), expected_source_sha256=None):
    """Exact nearest numeric vectors; increasing RMS distance, stable id ties."""
    import heapq
    if not isinstance(index, dict) or index.get("schema") != "kg-numeric-vectors/1":
        raise ValueError("unsupported numeric vector index schema")
    if expected_source_sha256 is not None and index.get("source_sha256") != expected_source_sha256:
        raise ValueError("numeric vector index source SHA256 mismatch")
    if not isinstance(k, int) or isinstance(k, bool) or k < 1:
        raise ValueError("k must be a positive integer")
    dimensions = len(index["dimensions"])
    query = _numeric_values(query, length=dimensions)
    weights = [1.0] * dimensions if weights is None else weights
    scales = [1.0] * dimensions if scales is None else scales
    excluded = set(exclude)
    scored = ((weighted_rms(query, vector, weights=weights, scales=scales, active=active), key)
              for key, vector in index["docs"].items() if key not in excluded)
    return [(key, score) for score, key in heapq.nsmallest(k, scored)]


# A graph is data: building, slicing, rotating its layout, masking and negative
# perturbations are graph operations, not database queries or network fetches.
def _graph_copy(graph):
    from copy import deepcopy

    if not isinstance(graph, dict) or not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("edges"), list):
        raise ValueError("graph requires nodes and edges arrays")
    nodes = graph["nodes"]
    edges = graph["edges"]
    if any(not isinstance(n, dict) or not isinstance(n.get("id"), str) or not n["id"] for n in nodes):
        raise ValueError("each node needs a nonempty string id")
    ids = [n["id"] for n in nodes]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate node id")
    if any(not isinstance(e, dict) or
           any(not isinstance(e.get(field), str) or not e[field] for field in ("source", "target"))
           for e in edges):
        raise ValueError("each edge needs string source and target")
    return deepcopy(graph)


def build_graph(nodes, edges, *, schema=None):
    """Construct an isolated JSON graph; do not infer ontology facts or mutate input."""
    graph = _graph_copy({"nodes": nodes, "edges": edges})
    ids = {node["id"] for node in graph["nodes"]}
    if any(edge["source"] not in ids or edge["target"] not in ids for edge in graph["edges"]):
        raise ValueError("build_graph does not accept dangling edges")
    if schema is not None:
        if not isinstance(schema, str) or not schema:
            raise ValueError("schema must be a nonempty string")
        graph["schema"] = schema
    return graph


def concept_view(graph):
    """Project recorded edge statements around explicit shared concept nodes.

    Input uses the normal nodes/edges contract. An edge's optional "topics"
    contains IDs of existing concept nodes, in the caller's vocabulary. No
    classification or dependency is inferred from names, text or proximity.
    Missing topics are displayed in a separate unclassified bucket.

    Each original statement gets its own view node and retains the full
    original edge (including direction, provenance and state). This avoids
    joining unrelated sources and targets merely because they share a topic.
    The result is a view for drawing/filtering, NOT an ontology assertion or
    a replacement dependency graph for impact walks. "spine" supplies the
    central node IDs for a renderer; it does not introduce links between them.
    """
    original = build_graph(graph["nodes"], graph["edges"])
    nodes = original["nodes"]
    known = {node["id"] for node in nodes}
    used = set(known)
    statements = original["edges"]
    edges, spine = [], set()
    unknown = None

    def allocate(base):
        # View IDs cannot overwrite a real node, including user IDs that
        # happen to resemble a generated statement or bucket identifier.
        candidate = base
        while candidate in used:
            candidate += "~"
        used.add(candidate)
        return candidate

    for index, statement in enumerate(statements):
        topics = statement.get("topics", [])
        if not isinstance(topics, list) or any(
            not isinstance(topic, str) or topic not in known for topic in topics
        ) or len(topics) != len(set(topics)):
            raise ValueError("edge topics must be a list of distinct existing node IDs")
        relation = statement.get("relation", statement.get("kind"))
        if not isinstance(relation, str) or not relation.strip():
            raise ValueError("concept view requires a named relation on each edge")
        if not topics:
            if unknown is None:
                unknown = allocate("view:unclassified")
                nodes.append({"id": unknown, "name": "未分類", "view_role": "unclassified"})
            topics = [unknown]
        identity = allocate(f"view:statement:{index}")
        nodes.append({"id": identity, "name": relation, "view_role": "statement",
                      "statement": statement})
        edges.extend([
            {"source": statement["source"], "target": identity, "relation": "view:source"},
            {"source": identity, "target": statement["target"], "relation": "view:target"},
        ])
        for topic in topics:
            spine.add(topic)
            edges.append({"source": topic, "target": identity, "relation": "view:about"})

    result = build_graph(nodes, edges, schema="onto-concept-view/1")
    result["spine"] = sorted(spine - {unknown}) + ([unknown] if unknown else [])
    result["view_only"] = True
    result["source_schema"] = graph.get("schema")
    return result


def concept_memberships(graph, *, topics=None):
    """Summarize explicit topic memberships without asserting direct dependencies.

    Reuse concept_view for validation and stable statement IDs. Keep one
    concept-to-participant edge per pair, with separate source/target roles
    and references to every statement. The original statements are retained
    in the returned "statements" list. Selecting topics is a display filter,
    not an inference, and does not imply a source-to-target cross product.
    """
    view = concept_view(graph)
    if topics is None:
        selected = set(view["spine"])
    else:
        if (not isinstance(topics, (list, tuple)) or
                any(not isinstance(t, str) for t in topics) or
                len(set(topics)) != len(topics) or not set(topics) <= set(view["spine"])):
            raise ValueError("topics must be distinct IDs in the concept spine")
        selected = set(topics)
    statements = {n["id"]: n for n in view["nodes"] if n.get("view_role") == "statement"
                  and "statement" in n}
    # Use only the generated view edges as membership evidence, not any
    # source graph node's arbitrary view_role/statement attributes.
    source_nodes = {n["id"] for n in graph["nodes"]}
    statements = {k: v for k, v in statements.items() if k not in source_nodes}
    groups, included = {}, set()
    for edge in view["edges"]:
        if edge["relation"] != "view:about" or edge["source"] not in selected:
            continue
        topic, statement_id = edge["source"], edge["target"]
        statement = statements[statement_id]["statement"]
        included.add(statement_id)
        for role in ("source", "target"):
            participant = statement[role]
            group = groups.setdefault((topic, participant), {"source": [], "target": []})
            group[role].append(statement_id)
    ids = selected | {participant for _, participant in groups}
    nodes = [n for n in view["nodes"] if n["id"] in ids]
    edges = [{"source": topic, "target": participant, "relation": "view:membership",
              "roles": roles, "count": len(set(roles["source"]) | set(roles["target"]))}
             for (topic, participant), roles in sorted(groups.items())]
    result = build_graph(nodes, edges, schema="onto-concept-memberships/1")
    result.update(spine=[t for t in view["spine"] if t in selected],
                  view_only=True, source_schema=view["source_schema"],
                  statements=[n for n in statements.values() if n["id"] in included])
    return result


def slice_graph(graph, seeds, *, depth=1, direction="both", relations=None):
    """Induced subgraph around seed node IDs, with bounded directed expansion.

    depth=0 keeps only the seeds. direction=out/in/both controls traversal, not
    the orientation of the edges retained in the result. No new edges are inferred.
    """
    data = _graph_copy(graph)
    if isinstance(seeds, str):
        seeds = [seeds]
    if not isinstance(seeds, (list, tuple, set, frozenset)) or not seeds:
        raise ValueError("seeds must be one or more node ids")
    if isinstance(depth, bool) or not isinstance(depth, int) or depth < 0:
        raise ValueError("depth must be a nonnegative integer")
    if direction not in ("both", "in", "out"):
        raise ValueError("direction must be one of both, in, out")
    nodes = {node["id"] for node in data["nodes"]}
    selected = set(seeds)
    if not selected <= nodes:
        raise ValueError("unknown seed node: " + ", ".join(sorted(map(str, selected - nodes))))
    if relations is not None:
        if isinstance(relations, str):
            relations = [relations]
        relations = set(relations)
        if not all(isinstance(item, str) and item for item in relations):
            raise ValueError("relations must contain nonempty strings")
    reached = set(selected)
    frontier = selected
    adjacency = {}
    if depth:
        for edge in data["edges"]:
            label = edge.get("kind", edge.get("relation"))
            if relations is not None and label not in relations:
                continue
            source, target = edge["source"], edge["target"]
            # Dangling endpoints have never been eligible traversal nodes.
            if source not in nodes or target not in nodes:
                continue
            if direction in ("both", "out"):
                adjacency.setdefault(source, set()).add(target)
            if direction in ("both", "in"):
                adjacency.setdefault(target, set()).add(source)
    for _ in range(depth):
        frontier = {neighbor for node in frontier
                    for neighbor in adjacency.get(node, ())} - reached
        reached.update(frontier)
        if not frontier:
            break
    data["nodes"] = [node for node in data["nodes"] if node["id"] in reached]
    data["edges"] = [
        edge for edge in data["edges"]
        if edge["source"] in reached and edge["target"] in reached and
        (relations is None or edge.get("kind", edge.get("relation")) in relations)
    ]
    return data


def mask_graph(graph, *, node_ids=None, keys=("name", "label"), replacement="[MASKED]"):
    """Hide selected node fields without changing identities or edges.

    Fields in the nested properties mapping are masked too. The mask is a copy;
    it never modifies the caller's graph or silently removes graph relationships.
    """
    data = _graph_copy(graph)
    if node_ids is None:
        selected = {n["id"] for n in data["nodes"]}
    else:
        selected = {node_ids} if isinstance(node_ids, str) else set(node_ids)
    known = {n["id"] for n in data["nodes"]}
    if not selected <= known:
        raise ValueError("unknown masked node: " + ", ".join(sorted(map(str, selected - known))))
    if isinstance(keys, str):
        keys = (keys,)
    if not isinstance(keys, (tuple, list, set, frozenset)) or not keys or any(
        not isinstance(key, str) or not key or key in {"id", "source", "target"} for key in keys
    ):
        raise ValueError("mask keys must be nonempty and must not include node ids or edge endpoints")
    for node in data["nodes"]:
        if node["id"] not in selected:
            continue
        for key in keys:
            if key in node:
                node[key] = replacement
            if isinstance(node.get("properties"), dict) and key in node["properties"]:
                node["properties"][key] = replacement
    return data


def rotate_graph(graph, *, quarter_turns=1, center=(0, 0)):
    """Rotate positioned node layouts by multiples of 90 degrees, never edges.

    Accepts node x/y or node.position.x/y. This is a visual layout operation,
    not a semantic reversal of predicates.
    """
    import math

    data = _graph_copy(graph)
    if isinstance(quarter_turns, bool) or not isinstance(quarter_turns, int):
        raise ValueError("quarter_turns must be an integer")
    if not isinstance(center, (tuple, list)) or len(center) != 2 or any(
        isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in center
    ):
        raise ValueError("center must be a pair of finite numbers")
    changed = False
    for node in data["nodes"]:
        location = node.get("position")
        location = location if isinstance(location, dict) else node
        if "x" not in location and "y" not in location:
            continue
        x, y = location.get("x"), location.get("y")
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (x, y)):
            raise ValueError("position must contain finite x and y")
        x -= center[0]
        y -= center[1]
        for _ in range(quarter_turns % 4):
            x, y = -y, x
        location["x"], location["y"] = x + center[0], y + center[1]
        changed = True
    if not changed:
        raise ValueError("graph has no positioned nodes to rotate")
    return data


def perturb_graph(graph, *, mode="remove-edge", edge_index=0):
    """Deterministic adversarial graph test fixture, never a claim about reality.

    remove-edge: simulate missing evidence.
    reverse-edge: test direction-sensitive reasoning.
    dangling-edge: remove the target node while deliberately retaining its edge.
    """
    data = _graph_copy(graph)
    if mode not in ("remove-edge", "reverse-edge", "dangling-edge"):
        raise ValueError("unknown graph perturbation")
    if isinstance(edge_index, bool) or not isinstance(edge_index, int) or not 0 <= edge_index < len(data["edges"]):
        raise ValueError("edge_index out of range")
    if mode == "remove-edge":
        data["edges"].pop(edge_index)
    elif mode == "reverse-edge":
        edge = data["edges"][edge_index]
        edge["source"], edge["target"] = edge["target"], edge["source"]
    else:
        target = data["edges"][edge_index]["target"]
        data["nodes"] = [node for node in data["nodes"] if node["id"] != target]
    return data


__all__ += ["build_graph", "concept_view", "concept_memberships", "slice_graph", "mask_graph", "rotate_graph", "perturb_graph"]
