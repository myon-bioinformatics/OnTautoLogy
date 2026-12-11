"""Pinned evidence providers and explicit access to the canonical ONTO package."""


def knowledgegraph_provider():
    """Use installed ONTO or an explicitly supplied ONTO checkout.

    Source-mode callers using -S/-I -S set ONTO_ROOT. Do not search for,
    download, alias or recreate a retired local knowledgegraph module.
    """
    import os
    import sys
    from pathlib import Path

    root = os.environ.get("ONTO_ROOT")
    expected = None
    if root:
        root = Path(root).resolve()
        expected = root / "ontolib" / "knowledgegraph.py"
        if not expected.is_file():
            raise ImportError(f"ONTO_ROOT has no canonical knowledgegraph.py: {root}")
        if str(root) not in sys.path:
            sys.path.insert(0, str(root))
    from ontolib import knowledgegraph
    if expected is not None and Path(knowledgegraph.__file__).resolve() != expected.resolve():
        raise ImportError("knowledgegraph did not originate from ONTO_ROOT")
    return knowledgegraph
