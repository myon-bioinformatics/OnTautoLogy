"""Checkout-compatible entry point for tautolib.knowledgegraph."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tautolib.knowledgegraph import *  # noqa: E402,F403
from tautolib.knowledgegraph import __all__  # noqa: E402


if __name__ == "__main__":
    from tautolib.knowledgegraph import main
    main()
