"""Fail closed on an ONTO/QueRyu API mismatch, even in stdlib-only PR CI.

The actual RDF/DB round trips remain in test_exchange.py (exchange extra).
This lightweight contract runs under python -S before any optional imports.
"""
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
        self.assertIs(sys.modules["graph_query"], graph_query)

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


if __name__ == "__main__":
    unittest.main()
