from contextlib import redirect_stdout
from io import StringIO
import json
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import call, patch
from uuid import uuid4


from tautolib import load_vendored


run_cli = load_vendored("ontautology_cli_args", "vendor/cli_args.py").run_cli

try:
    from rdflib import BNode, Graph, Literal, Namespace, RDF
    from rdflib.compare import isomorphic
    from ontautology_shared import relation_mermaid
    from ontautology_shared._onto import graph_query, ontology
    from ontautology_shared._onto.graph_query import arcade
    from ontautology_shared._onto.ontology import statements
    from ontautology import _read_json, exchange, main as command_cli
except ModuleNotFoundError as exc:
    if exc.name != "rdflib" or os.getenv("OTL_LIVE"):
        raise
    raise unittest.SkipTest("install the exchange extra")


OTL = Namespace("urn:otl:")
ROOT = Path(__file__).resolve().parents[1]


def case_graph():
    """Project the first case, its source, and the human judgments from the existing fixture."""
    corpus = _read_json(ROOT / "examples/concepts.jsonl#concepts-20261115")
    case = corpus["cases"][0]
    resource = OTL[case["id"]]
    graph = Graph()
    graph.add((resource, RDF.type, OTL.Case))
    graph.add((resource, OTL.statement, Literal(case["statement"], lang="ja")))
    graph.add((resource, OTL.evidence, Literal(case["evidence"])))
    for index, judgment in enumerate(corpus["judgments"]):
        if judgment["case"] == case["id"]:
            node = OTL[f"judgment-{index}"]
            graph.add((resource, OTL.judgment, node))
            for field in ("concept", "actor", "holds", "note"):
                graph.add((node, OTL[field], Literal(judgment[field])))
            graph.add((node, OTL.confidence, Literal(0)))
    # Independent counter-observation without a confidence value.
    graph.add((resource, OTL.judgment, OTL.counter))
    graph.add((OTL.counter, OTL.holds, Literal(False)))
    return graph


QUERY = """PREFIX ot: <urn:otl:>
SELECT ?case ?judgment ?evidence ?holds ?confidence WHERE {
  ?case ot:judgment ?judgment ; ot:evidence ?evidence .
  ?judgment ot:holds ?holds .
  OPTIONAL { ?judgment ot:confidence ?confidence }
}"""


class Exchange(unittest.TestCase):
    def test_transport_bridge_preserves_rdf_without_live_databases(self):
        """An RDF exchange must delegate to QueRyu without interpreting queries here."""
        original = case_graph()
        rows = statements(original)
        scope = 'untrusted "quoted" scope; RETURN 2'
        for backend in ("neo4j", "arcade"):
            with self.subTest(backend=backend):
                with (patch.object(ontology, "_query_engine", side_effect=AssertionError("ambient engine used")),
                      patch.object(graph_query, "execute", side_effect=[None, rows]) as execute):
                    self.assertIsNone(exchange(backend, scope, original))
                    restored = exchange(backend, scope)
                self.assertTrue(isomorphic(original, restored))
                self.assertEqual(execute.call_args_list, [
                    call(backend, scope, rows),
                    call(backend, scope, None),
                ])

    def test_main_exchange_cli_exports_queried_rdf_as_json(self):
        """The installed CLI reaches ONTO's exchange, then QueRyu's transport."""
        rows = statements(case_graph())
        output = StringIO()
        with (patch.object(ontology, "_query_engine", side_effect=AssertionError("ambient engine used")),
              patch.object(graph_query, "execute", return_value=rows) as execute):
            with redirect_stdout(output):
                self.assertEqual(command_cli([
                    "exchange", "export", "arcade", "cli-scope", "-", "--format", "json"
                ]), 0)
        execute.assert_called_once_with("arcade", "cli-scope", None)
        exported = json.loads(output.getvalue())
        actual = sorted((rel["start"]["id"], rel["properties"]["predicate"], rel["end"]["id"])
                        for rel in exported["rels"])
        expected = sorted((row["subject"], row["predicate"], row["object"]) for row in rows)
        self.assertEqual(actual, expected)

    def test_cli_select_uses_pinned_query_engine(self):
        snapshot = ROOT / "examples/K001-night-db.ttl"
        output = StringIO()
        with (patch.object(ontology, "_query_engine", side_effect=AssertionError("ambient engine used")),
              patch.object(graph_query, "sparql_select", wraps=graph_query.sparql_select) as select,
              redirect_stdout(output)):
            self.assertEqual(command_cli(["exchange", "query", str(snapshot), QUERY]), 0)
        select.assert_called_once()
        bindings = json.loads(output.getvalue())["results"]["bindings"]
        self.assertEqual({(row["holds"]["value"], row.get("confidence", {}).get("value"))
                          for row in bindings}, {("true", "0"), ("false", None)})
        with patch.object(ontology, "_query_engine", side_effect=AssertionError("ambient engine used")):
            with self.assertRaisesRegex(ValueError, "only SPARQL SELECT"):
                command_cli(["exchange", "query", str(snapshot), "ASK { ?s ?p ?o }"])

    def test_duplicate_database_relationship_fails_closed(self):
        row = statements(case_graph())[0]
        with patch.object(graph_query, "execute", return_value=[row, row]):
            with self.assertRaisesRegex(ValueError, "Duplicate database relationship"):
                exchange("arcade", "duplicate-source")

    def test_fixture(self):
        original = case_graph()
        copy = Graph().parse(data=original.serialize(format="turtle"), format="turtle")
        self.assertTrue(isomorphic(original, copy))
        self.assertEqual({(bool(row.holds.toPython()), None if row.confidence is None
                           else row.confidence.toPython()) for row in copy.query(QUERY)},
                         {(True, 0), (False, None)})
        self.assertEqual(statements(original), statements(copy))
        snapshot = ROOT / "examples/K001-night-db.ttl"
        self.assertTrue(isomorphic(original, Graph().parse(snapshot, format="turtle")))
        diagram = relation_mermaid.rdf_graph_mermaid(ontology.read_graph(snapshot))
        self.assertEqual(diagram.count(" -->|"), len(original))
        self.assertIn("K001-night-db", diagram)
        copy.add((BNode(), RDF.type, OTL.Case))
        with self.assertRaisesRegex(ValueError, "stable IRIs"):
            statements(copy)

    def test_classify_turtle(self):
        for rule, verdict, value in ((["OR", "p", ["NOT", "p"]], "tautology", True),
                                     (["AND", "p", ["NOT", "p"]], "contradiction", False),
                                     ("p", "contingent", None)):
            done = run_cli(ROOT / "tools/tautology.py", "classify",
                           "--ttl", json.dumps(rule))
            self.assertEqual(done.returncode, 0, done.stderr)
            graph = Graph().parse(data=done.stdout, format="turtle")
            prop, = graph.subjects(RDF.type, OTL.Proposition)
            self.assertEqual(graph.value(prop, OTL.classification), OTL[verdict])
            self.assertEqual(graph.value(prop, OTL.isTrue), Literal(value) if value is not None else None)

    def test_entailment_turtle_keeps_the_result_scoped(self):
        for premises, conclusion, verdict in [(["p"], "p", "entailed"), ([], "p", "counterexample"),
                                              (["p", ["NOT", "p"]], "q", "inconsistent-premises")]:
            done = run_cli(ROOT / "ontautology.py", "entails", "-", "--ttl",
                           stdin=json.dumps(dict(premises=premises, conclusion=conclusion)))
            self.assertEqual(done.returncode, 0 if verdict == "entailed" else 2, done.stderr)
            graph = Graph().parse(data=done.stdout, format="turtle")
            check, = graph.subjects(RDF.type, OTL.InferenceCheck)
            self.assertEqual(graph.value(check, OTL.verdict), OTL[verdict])
            self.assertEqual(len(set(graph.objects(check, OTL.premise))), len(premises))
            self.assertIsNotNone(graph.value(check, OTL.conclusion))
            self.assertFalse(list(graph.triples((None, OTL.isTrue, None))))
            if verdict == "counterexample":
                self.assertEqual(json.loads(str(graph.value(check, OTL.counterexample))), {"p": False})

    def test_opposing_judgments_share_one_proposition(self):
        corpus = _read_json(ROOT / "examples/concepts.jsonl#concepts-20261115")
        first = corpus["judgments"][0]
        corpus["judgments"].append({**first, "actor": "再確認者", "holds": False, "evidence": "追試記録"})
        done = run_cli(ROOT / "tools/tautology.py", "cases", "-", "--ttl",
                       stdin=json.dumps(corpus))
        self.assertEqual(done.returncode, 2, done.stderr)
        graph = Graph().parse(data=done.stdout, format="turtle")
        case = OTL["case:" + first["case"]]
        prop, = graph.subjects(OTL.aboutCase, case)
        yes, = graph.subjects(OTL.regardsAsTrue, prop)
        no, = graph.subjects(OTL.regardsAsFalse, prop)
        self.assertEqual(set(graph.objects(case, OTL.judgment)), {yes, no})
        self.assertEqual(graph.value(yes, OTL.actor), Literal(first["actor"]))
        self.assertEqual(graph.value(no, OTL.evidence), Literal("追試記録"))
        self.assertFalse(list(graph.triples((None, OTL.isTrue, None))))
        self.assertFalse(list(graph.objects(OTL["case:K003-shift-change"], OTL.judgment)))

    def test_event_is_the_shared_object_of_judgments_not_the_recipient(self):
        from tools.tautology import cases
        from tautolib.truth import judgment_graph
        corpus = _read_json(ROOT / "examples/concepts.jsonl#concepts-20261115")
        share = next(j for j in corpus["judgments"] if j["case"] == "K002-share-only")
        corpus["judgments"].append({**share, "actor": "担当F", "holds": False})
        graph = judgment_graph(corpus, cases(corpus)["cases"])
        graph = Graph().parse(data=graph.serialize(format="turtle"), format="turtle")
        event = OTL["event:K002-share-only"]
        self.assertEqual(graph.value(OTL["case:K002-share-only"], OTL.event), event)
        prop, = graph.subjects(OTL.aboutEvent, event)
        for field, person in ((OTL.regardsAsTrue, "担当E"), (OTL.regardsAsFalse, "担当F")):
            judgment, = graph.subjects(field, prop)
            self.assertEqual(graph.value(judgment, OTL.actor), Literal(person))
        self.assertEqual(graph.value(event, OTL.notifiedParty), Literal("関係者"))
        self.assertIsNone(graph.value(event, OTL.decisionRequestedFrom))
        request = OTL["event:K001-night-db"]
        self.assertEqual(graph.value(request, OTL.decisionRequestedFrom), Literal("二次対応"))
        self.assertEqual(graph.value(request, OTL.requestedDecision), Literal("再起動してよいか"))
        self.assertFalse(list(graph.objects(OTL["case:K003-shift-change"], OTL.event)))

    def test_markers_keep_repeated_roles_missing_values_and_empty_slots(self):
        from tautolib.markers import MARKERS, marker_slots
        from tautolib.truth import add_markers
        from urllib.parse import quote
        slots = marker_slots({"to": [{"role": "recipient", "value": v} for v in ("A", "B")],
                              "@none": [{"role": "content", "value": "report"}], "for": [],
                              "hereafter in": [{"role": "scope", "value": None}]})
        graph = Graph()
        event = OTL["event:one"]
        add_markers(graph, event, slots)
        graph = Graph().parse(data=graph.serialize(format="turtle"), format="turtle")
        predicate = lambda key: OTL["marker:" + quote(key, safe="")]
        self.assertEqual(set(graph.predicates(event)), {predicate(m) for m in MARKERS})
        self.assertEqual({graph.value(n, RDF.value) for n in graph.objects(event, predicate("to"))},
                         {Literal("A"), Literal("B")})
        self.assertEqual(graph.value(event, predicate("by")), OTL.Unspecified)
        self.assertEqual(graph.value(event, predicate("for")), RDF.nil)
        self.assertEqual(graph.value(graph.value(event, predicate("hereafter in")), RDF.value), OTL.Unknown)
        self.assertEqual(graph.value(graph.value(event, predicate("@none")), RDF.value), Literal("report"))

    def test_marker_expressions_share_only_explicit_local_meanings(self):
        from tautolib.markers import marker_slots
        from tautolib.truth import add_markers
        arg = {"role": "channel", "value": "chat", "meaning": "relay"}
        slots = marker_slots({"via": [{**arg, "expression": "via chat"}, {**arg, "expression": "via the chat"}],
                              "through": [{**arg, "expression": "through chat"}],
                              "by": [{"role": "channel", "value": "chat"}]})
        graph = Graph()
        for event in (OTL.first, OTL.second):
            add_markers(graph, event, slots)
        graph = Graph().parse(data=graph.serialize(format="turtle"), format="turtle")
        meanings = []
        for event in (OTL.first, OTL.second):
            records = set(graph.objects(event, OTL["marker:via"])) | set(graph.objects(event, OTL["marker:through"]))
            self.assertEqual({str(graph.value(r, OTL.expression)) for r in records},
                             {"via chat", "via the chat", "through chat"})
            meaning, = {graph.value(r, OTL.expresses) for r in records}
            self.assertEqual(graph.value(meaning, RDF.value), Literal("chat"))
            self.assertIsNone(graph.value(graph.value(event, OTL["marker:by"]), OTL.expresses))
            meanings.append(meaning)
        self.assertNotEqual(*meanings)

    def test_reversi_preview_shares_move_and_preserves_opposing_judgments(self):
        from examples import reversi
        graph = reversi.graph(reversi.opening_cases(), preview=True)
        graph = Graph().parse(data=graph.serialize(format="turtle"), format="turtle")
        self.assertEqual(len(set(graph.subjects(RDF.type, OTL.CandidateMove))), 6)
        move = OTL["reversi:d3/e3"]
        self.assertEqual(set(graph.objects(move, OTL.flips)), {Literal("e4")})
        prop, = graph.subjects(OTL.aboutEvent, move)
        for predicate, policy in ((OTL.regardsAsTrue, "mostFlips"), (OTL.regardsAsFalse, "fewestReplies")):
            judgment, = graph.subjects(predicate, prop)
            self.assertEqual(graph.value(judgment, OTL.actor), Literal(policy))
        self.assertIsNone(graph.value(prop, OTL.isTrue))

    def test_input_formats(self):
        from ontautology_shared._onto.ontology import read_graph

        graph = case_graph()
        with TemporaryDirectory() as directory:
            for extension, syntax in ((".ttl", "turtle"), (".nt", "nt"), (".rdf", "xml")):
                with self.subTest(extension=extension):
                    path = Path(directory) / ("case" + extension)
                    graph.serialize(destination=path, format=syntax, encoding="utf-8")
                    self.assertTrue(isomorphic(graph, read_graph(path)))
                    expected = relation_mermaid.rdf_graph_mermaid(read_graph(path))
                    self.assertEqual(expected.count(" -->|"), len(graph))
                    output = StringIO()
                    with redirect_stdout(output):
                        self.assertEqual(command_cli(["mermaid", str(path)]), 0)
                    self.assertEqual(output.getvalue(), expected)
            with self.assertRaisesRegex(ValueError, "input extensions"):
                read_graph(Path(directory) / "case.nq")

    @unittest.skipUnless(os.getenv("OTL_LIVE"), "requires both databases")
    def test_both_directions(self):
        self.assertEqual(arcade("opencypher", "RETURN 1 AS one", {}), [{"one": 1}])  # 🔗 QueRyu speaks openCypher only
        original = case_graph()
        expected = set(original.query(QUERY))
        for route in (("neo4j", "arcade", "neo4j"), ("arcade", "neo4j", "arcade")):
            current = original
            for backend in route:
                scope = uuid4().hex
                for _ in range(2):
                    exchange(backend, scope, current)
                current = exchange(backend, scope)
                self.assertTrue(isomorphic(original, current))
                self.assertEqual(expected, set(current.query(QUERY)))
                current = Graph().parse(data=current.serialize(format="turtle"), format="turtle")
            if directory := os.getenv("OTL_EXPORT_DIR"):
                target = Path(directory) / ("-".join(route) + ".ttl")
                target.parent.mkdir(parents=True, exist_ok=True)
                current.serialize(destination=target, format="turtle")
                self.assertTrue(isomorphic(original, Graph().parse(target, format="turtle")))
                json_path = target.with_suffix(".json")
                self.assertEqual(command_cli(["exchange", "export", backend, scope, str(json_path)]), 0)
                data = json.loads(json_path.read_text(encoding="utf-8"))
                terms = {node["id"]: node["properties"]["term"] for node in data["nodes"]}
                actual = [(terms[r["start"]["id"]], r["properties"]["predicate"],
                           terms[r["end"]["id"]]) for r in data["rels"]]
                self.assertEqual(actual, [(r["subject"], r["predicate"], r["object"])
                                          for r in statements(original)])


class PagesGraph(unittest.TestCase):
    def test_published_mermaid_matches_turtle(self):

        root = ROOT / "site" / "concepts"
        diagram = (root / "bot.mmd").read_text(encoding="utf-8")
        self.assertEqual(relation_mermaid.rdf_graph_mermaid(ontology.read_graph(root / "bot.ttl")),
                         f"```mermaid\n{diagram}```\n")


class WaveAtlas(unittest.TestCase):
    def test_dataset_projection_reuses_the_observed_case_results(self):
        from scripts import atlas

        project = atlas.tautology.case_graph
        seen = []

        def observe(corpus, found):
            seen.append((corpus, found))
            return project(corpus, found)

        with patch.object(atlas.tautology, "case_graph", side_effect=observe):
            datasets = {slug: data for _, slug, _, _, data in atlas.datasets()}
        self.assertTrue(seen, "real case datasets must exercise the canonical projection")
        self.assertTrue(any(found["summary"]["disputed"] for _, found in seen))
        for corpus, found in seen:
            with self.subTest(corpus=corpus.get("title")):
                # The public CLI is an independent entry to the same observed
                # judgments, including disputed cases (exit 2 is data).
                output = run_cli(ROOT / "tools/tautology.py", "cases", "-", "--graph",
                                 stdin=json.dumps(corpus, ensure_ascii=False))
                self.assertEqual(output.returncode, 2 if found["summary"]["disputed"] else 0,
                                 output.stderr)
                self.assertEqual(project(corpus, found), json.loads(output.stdout))
        case_graphs = [data for slug, data in datasets.items() if slug.startswith("cases-concepts-")]
        self.assertEqual(len(case_graphs), len(seen))
        self.assertTrue(all(isinstance(graph, Graph) and len(graph) for graph in case_graphs))

    def test_board_export_failure_cannot_publish_a_dataset(self):
        from scripts import atlas

        run = atlas.cli_args.run_command

        def fail_board(command, **options):
            self.assertEqual(command.argv[0], "node")
            return run(atlas.cli_args.Command(["node", "-e", "process.exit(7)"]), **options)

        with patch.object(atlas.cli_args, "run_command", side_effect=fail_board):
            with self.assertRaises(subprocess.CalledProcessError) as error:
                list(atlas.datasets())
        self.assertEqual(error.exception.returncode, 7)

    def test_git_failure_stops_before_writing_catalog(self):
        from scripts import atlas

        run = atlas.cli_args.run_command
        with TemporaryDirectory() as folder:
            output = Path(folder) / "atlas"

            def fail_git(command, **options):
                self.assertEqual(command.argv, ("git", "rev-parse", "HEAD"))
                return run(atlas.cli_args.Command(["git", "-C", folder, "rev-parse", "HEAD"]),
                           **options)

            with patch.object(atlas.cli_args, "run_command", side_effect=fail_git):
                with self.assertRaises(subprocess.CalledProcessError):
                    atlas.build(output)
            self.assertEqual(list(output.iterdir()), [])

    def test_claim_is_queryable_without_asserting_candidate(self):
        from scripts.atlas import OT, domain_graph, resource, views

        nodes = [{"id": "concept:AI", "name": "AI"}, {"id": "concept:bot", "name": "bot"}]
        edge = {"source": "concept:bot", "kind": "applicationOf", "target": "concept:AI",
                "basis": "hypothesis", "lock": "snapshot:test"}
        g = domain_graph({"nodes": nodes, "edges": [edge]})
        bot, ai = resource("concept:bot"), resource("concept:AI")
        self.assertNotIn((bot, OT.applicationOf, ai), g)
        claim, = g.subjects(RDF.subject, bot)
        self.assertIn((claim, RDF.object, ai), g)
        self.assertIn((claim, OT["field:lock"], resource("snapshot:test")), g)
        for index in range(19):
            g.add((bot, OT.test, Literal(index)))
        result = views(g, bot)
        pages = result["nodes"][result["start"]]["pages"]
        self.assertGreater(len(pages), 1)
        self.assertEqual(sum(len(p["edges"]) for p in pages), len(list(g.triples((bot, None, None)))) + 1)
