"""Checkout-compatible entry point for tautolib.ontology."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tautolib.ontology import *  # noqa: E402,F403
from tautolib.ontology import __all__  # noqa: E402
