"""Isolated consumer smoke test, invoked by the existing installed-wheel CI gate."""
import hashlib
import json
import subprocess
import sys
import tempfile
from importlib.metadata import distribution
from pathlib import Path

import ontautology as ot
from tautolib import embedded_sources


def check_concept_ledger(ot):
    document = {"schema": ot.CONCEPT_SCHEMA, "concepts": {"食品": ["栄養"]}}
    valid = json.dumps({"id": "one", "document": document}, ensure_ascii=False)
    assert ot.parse_concept_corpora(valid + "\n") == {"one": document}
    assert ot.parse_evidence_json('{"n":1.25,"ok":true}') == {"n": 1.25, "ok": True}
    for bad in ('{"id":"one","id":"two","document":{}}',
                valid + "\n" + valid, valid + "\n{",
                valid.replace('"栄養"', 'NaN'),
                valid.replace('"栄養"', 'Infinity'),
                valid.replace('"栄養"', '1e400'),
                valid.replace('"栄養"', '"\\ud800"')):
        try:
            ot.parse_concept_corpora(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(f"invalid ledger accepted: {bad!r}")
    return document, valid


def main():
    # -I and an unrelated working directory ensure these imports use the wheel.
    checkout = Path(__file__).resolve().parents[1]
    assert not Path(ot.__file__).resolve().is_relative_to(checkout)

    locked_paths = {"vendor/cli_args.py", "vendor/cli_args-LICENSE",
                    "vendor/json_structure.py", "vendor/Ironmate-LICENSE"}
    locked = {row["destination"]: row["sha256"] for row in
              json.loads((checkout / "vendor.lock.json").read_text(encoding="utf-8"))["files"]
              if row["destination"] in locked_paths or row["destination"].startswith("vendor/toon_format/")}
    dist = distribution("ontautology")
    installed = {}
    for file in dist.files or ():
        parts = file.parts
        if "share" in parts:
            index = parts.index("share")
            if parts[index:index + 3] == ("share", "ontautology", "vendor") and file.suffix != ".pyc":
                name = "/".join(parts[index + 2:])
                installed[name] = hashlib.sha256(dist.locate_file(file).read_bytes()).hexdigest()
    assert installed == locked, "installed reader/codec/license bytes do not match the lock"

    _, valid = check_concept_ledger(ot)
    sources = embedded_sources()
    assert set(sources) == set(locked) | {"tautolib/__init__.py"}
    assert {path: hashlib.sha256(sources[path].encode("utf-8")).hexdigest()
            for path in locked} == locked
    assert sources["tautolib/__init__.py"].encode("utf-8") == (
        checkout / "tautolib/__init__.py").read_bytes()

    # Model the browser source room: only ontautology.py and the provider's
    # exported paths, no site-packages or installed distribution metadata.
    with tempfile.TemporaryDirectory() as directory:
        room = Path(directory)
        (room / "ontautology.py").write_bytes(Path(ot.__file__).read_bytes())
        for name, source in sources.items():
            target = room / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.encode("utf-8"))
        runner = room / "check.py"
        # Reuse exactly the same public JSONL contract under the room's imports.
        import inspect
        runner.write_text(
            "import json, sys\n"
            "class NoMetadata:\n"
            "    def find_spec(self, fullname, *args):\n"
            "        if fullname == 'importlib.metadata':\n"
            "            raise AssertionError('embedded path consulted distribution metadata')\n"
            "sys.meta_path.insert(0, NoMetadata())\n"
            "import ontautology as ot\n"
            + inspect.getsource(check_concept_ledger)
            + "\ncheck_concept_ledger(ot)\n",
            encoding="utf-8",
        )
        subprocess.run([sys.executable, "-S", str(runner)], cwd=room, check=True)

    # Exercise the public CLI with both JSONL and TOON files, activating the
    # bundled TOON codec beside Ironmate's canonical reader.
    with tempfile.TemporaryDirectory() as directory:
        ledger = Path(directory) / "concepts.jsonl"
        toon = Path(directory) / "concepts.toon"
        ledger.write_text(valid + "\n", encoding="utf-8")
        toon.write_text(f"schema: {ot.CONCEPT_SCHEMA}\nconcepts:\n  食品[1]: 栄養\n", encoding="utf-8")

        def query(path):
            result = subprocess.run([sys.executable, "-I", "-m", "ontautology", "roundtrip", path, "栄養"],
                                    capture_output=True, text=True, check=True, encoding="utf-8")
            return json.loads(result.stdout)

        assert query(str(ledger) + "#one") == query(str(toon))
    print("Installed and embedded concept JSONL, strict negative inputs and installed TOON CLI passed")


if __name__ == "__main__":
    main()
