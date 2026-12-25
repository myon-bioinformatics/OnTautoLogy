"""Internal sub-feature modules for OnTautoLogy."""

import runpy
import sys
from functools import cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]


@cache
def _source_root():
    """Resolve checkout files or this installed wheel's recorded data placement."""
    # Source and sparse browser checkouts use their own supplied paths. A wheel
    # has its distribution metadata beside tautolib, even for --target installs.
    if not any(_ROOT.glob("ontautology-*.dist-info")):
        return _ROOT
    # Resolve the wheel's RECORD rather than assuming sys.prefix, cwd, or a
    # generic site-packages/vendor directory belonging to another package.
    from importlib.metadata import distribution

    dist = distribution("ontautology")
    if dist.locate_file("tautolib/__init__.py").resolve() != Path(__file__).resolve():
        raise ImportError("ontautology distribution does not own this tautolib")
    for file in dist.files or ():
        if file.parts[-4:] == ("share", "ontautology", "vendor", "cli_args.py"):
            return dist.locate_file(file).resolve().parents[1]
    raise FileNotFoundError("installed ontautology wheel lacks vendor/cli_args.py")


def load_vendored(name, relpath):
    """relpath under the repository as name, through the locked cli_args (which loads and checks itself)."""
    root = _source_root()
    source = root / "vendor/cli_args.py"
    load = getattr(sys.modules.get("ontautology_cli_args"), "load_vendored", None) or runpy.run_path(str(source))["load_vendored"]
    return load("ontautology_cli_args", source).load_vendored(name, root / relpath)


def embedded_sources() -> dict[str, str]:
    """Return the exact UTF-8 sources for the standalone embedded evidence reader.

    The caller already provides ontautology.py. These are its required
    support files and licenses, not an arbitrary repository/file export.
    """
    root = _source_root()
    paths = (
        "vendor/cli_args.py",
        "vendor/cli_args-LICENSE",
        "vendor/json_structure.py",
        "vendor/Ironmate-LICENSE",
        "vendor/toon_format/__init__.py",
        "vendor/toon_format/_api.py",
        "vendor/toon_format/_decoder.py",
        "vendor/toon_format/_encoder.py",
        "vendor/toon_format/_errors.py",
        "vendor/toon_format/_text.py",
        "vendor/toon_format/LICENSE",
    )
    return {
        "tautolib/__init__.py": Path(__file__).read_bytes().decode("utf-8"),
        **{path: (root / path).read_bytes().decode("utf-8") for path in paths},
    }
