"""Fail closed on an ONTO/QueRyu API mismatch, even in stdlib-only PR CI.

The actual RDF/DB round trips remain in test_exchange.py (exchange extra).
This lightweight contract runs under python -S before any optional imports.
"""
import json
from pathlib import Path
import sys
import subprocess
import unittest
from unittest.mock import patch

from ontautology import exchange, main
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
        with patch.object(ontology, "transfer", autospec=True) as transfer:
            exchange("arcade", "scope")
        transfer.assert_called_once_with("arcade", "scope", None, query_engine=graph_query)
        with patch.object(ontology, "main", autospec=True, return_value=0) as cli:
            self.assertEqual(main(["exchange", "--help"]), 0)
        cli.assert_called_once_with(["--help"], query_engine=graph_query)

    def test_fresh_process_does_not_install_a_global_alias(self):
        result = subprocess.run(
            [sys.executable, "-S", "-c",
             "import sys; from ontautology_shared._onto import graph_query, ontology; "
             "assert 'graph_query' not in sys.modules; "
             "assert 'queryulib.graph_query' not in sys.modules; "
             "assert graph_query.__name__ == 'ontautology_shared._onto.graph_query'"],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_preloaded_unrelated_module_is_not_replaced_or_used(self):
        result = subprocess.run(
            [sys.executable, "-S", "-c",
             "import sys, types; sentinel = types.ModuleType('graph_query'); "
             "sys.modules['graph_query'] = sentinel; "
             "from ontautology_shared._onto import graph_query, ontology; "
             "from ontautology import exchange, main; "
             "from unittest.mock import patch; "
             "assert sys.modules['graph_query'] is sentinel; "
             "assert 'queryulib.graph_query' not in sys.modules; "
             "p = patch.object(ontology, 'transfer', autospec=True); mock = p.start(); "
             "exchange('arcade', 'scope'); "
             "mock.assert_called_once_with('arcade', 'scope', None, query_engine=graph_query); "
             "p.stop(); assert sys.modules['graph_query'] is sentinel"],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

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

    def test_unknown_backend_fails_closed(self):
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
