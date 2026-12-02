"""Fail closed on an ONTO/QueRyu API mismatch, even in stdlib-only PR CI.

The actual RDF/DB round trips remain in test_exchange.py (exchange extra).
This lightweight contract runs under python -S before any optional imports.
"""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from ontautology import exchange
from ontautology_shared._onto import graph_query, ontology


class ExchangeOwnership(unittest.TestCase):
    def test_owners_and_pinned_query_engine(self):
        self.assertTrue(callable(exchange))
        self.assertTrue(callable(ontology.transfer))
        self.assertTrue(callable(graph_query.execute))
        self.assertTrue(callable(graph_query.arcade))
        self.assertTrue(callable(graph_query.sparql_select))
        # ArcadeDB/Cypher are QueRyu responsibilities, not ONTO exports.
        self.assertFalse(hasattr(ontology, "arcade"))
        self.assertFalse(hasattr(ontology, "cypher"))
        self.assertIs(ontology._query_engine(), graph_query)

    def test_parameterized_cypher_does_not_interpolate_scope(self):
        scope = 'night "quoted" ; DELETE everything'
        rows = [{"subject": "<urn:s>", "predicate": "<urn:p>", "object": '"value"'}]
        statement, params = graph_query.cypher(scope, rows=rows)
        self.assertIn("$scope", statement)
        self.assertIn("$rows", statement)
        self.assertNotIn(scope, statement)
        self.assertEqual(params, {"scope": scope, "rows": rows})
        statement, params = graph_query.cypher(scope)
        self.assertIn("$scope", statement)
        self.assertNotIn(scope, statement)
        self.assertEqual(params, {"scope": scope})
        with self.assertRaisesRegex(ValueError, "scope"):
            graph_query.cypher("")
        with self.assertRaisesRegex(ValueError, "rows"):
            graph_query.cypher(scope, rows=[{"subject": "incomplete"}])

    def test_unavailable_transport_has_no_legacy_fallback(self):
        with patch.dict(sys.modules, {"graph_query": None}):
            with self.assertRaisesRegex(ModuleNotFoundError, "requires QueRyu"):
                ontology._query_engine()
        with self.assertRaisesRegex(ValueError, "Unknown backend"):
            graph_query.execute("unsupported", "a-scope")



class ExchangePathContract(unittest.TestCase):
    """Verify the caller's suite mapping; selection itself stays in the shared action."""

    @classmethod
    def setUpClass(cls):
        workflow = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
        # The workflow passes this JSON object directly to classify-changes.
        line = next(line.strip() for line in workflow.read_text(encoding="utf-8").splitlines()
                    if line.lstrip().startswith('{"graph-exchange":'))
        cls.paths = json.loads(line)["graph-exchange"]

    def test_exchange_test_inputs_and_entry_points_are_covered(self):
        for path in (
            ".github/workflows/ci.yml",
            "ontautology.py",
            "onto_path.py",
            "ontautology_shared/_onto/ontology.py",
            "ontautology_shared/_onto/graph_query.py",
            "ontautology_shared/_onto/__init__.py",
            "ontautology_shared/knowledgegraph.py",
            "ontautology_shared/truth.py",
            "ontautology_shared/markers.py",
            "tools/tautology.py",
            "tools/knowledgegraph.py",
            "scripts/atlas.py",
            "gh_audit/gh_audit.py",
            "examples/reversi.py",
            "examples/relation_holdout.py",
            "examples/detail_propositions.py",
            "examples/concepts-20261115.json",
            "examples/K001-night-db.ttl",
            "site/concepts/bot.ttl",
            "site/concepts/bot.mmd",
            "pyproject.toml",
            "vendor.lock.json",
            "vendor/cli_args.py",
            "tests/test_exchange.py",
            "tests/test_exchange_contract.py",
        ):
            with self.subTest(path=path):
                self.assertTrue(any(
                    path.startswith(pattern) if pattern.endswith("/") else path == pattern
                    for pattern in self.paths
                ), f"Live exchange regression could be skipped for {path}")

    def test_unrelated_documentation_is_not_an_exchange_input(self):
        for path in ("README.md", "docs/guide.md"):
            with self.subTest(path=path):
                self.assertFalse(any(
                    path.startswith(pattern) if pattern.endswith("/") else path == pattern
                    for pattern in self.paths
                ))


if __name__ == "__main__":
    unittest.main()
