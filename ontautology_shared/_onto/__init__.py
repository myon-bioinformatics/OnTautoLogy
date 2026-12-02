"""Pinned copies of the top-level modules from ONTO, with QueRyu's graph_query that ONTO's transfer imports."""
import sys

from . import graph_query

sys.modules.setdefault("graph_query", graph_query)  # 🔗 ONTO#55: queries and transport are QueRyu's
