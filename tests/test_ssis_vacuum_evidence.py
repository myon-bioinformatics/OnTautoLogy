"""No scientific confidence is inferred from a syntactically valid receipt."""
import copy
import json
import unittest
from pathlib import Path
import subprocess
import sys
import tempfile

from examples.ssis_vacuum_evidence import VOCABULARY, evidence_graph
from ontautology_shared._onto import ontology


def fixture():
    positions = {"a0": [0.0,0.0,0.0], "a1": [3.0,0.0,0.0]}
    return {
        "schema": "aoi-ssis-vacuum-relaxation/1",
        "status": "gradient-converged", "converged": True,
        "accepted_steps": 3, "initial_energy_kj_mol": 4.0,
        "final_energy_kj_mol": 1.0, "model": "1",
        "source_sha256": "a"*64, "parameters_sha256": "b"*64,
        "trajectory": [
            {"step": 0, "energy_kj_mol": 4, "max_abs_gradient_kj_mol_nm": 10,
             "positions_angstrom": {"a0": [0,0,0], "a1": [5,0,0]}},
            {"step": 3, "energy_kj_mol": 1, "max_abs_gradient_kj_mol_nm": 0,
             "positions_angstrom": positions}
        ],
        "final": {
            "schema": "vacuum-evaluation/1", "model": "1", "atom_count": 2,
            "source_sha256": "a"*64, "parameters_sha256": "b"*64,
            "energy_kj_mol": {"total": 1, "bond": 1},
            "visualization": {"nodes": ["a0","a1"], "edges": [], "values": [0,0],
                              "positions": copy.deepcopy(positions)},
        },
    }


class EvidenceTests(unittest.TestCase):
    def test_graph_types_and_deterministic_provenance(self):
        data = fixture()
        first, second = evidence_graph(data), evidence_graph(copy.deepcopy(data))
        self.assertEqual(first, second)
        self.assertEqual(first["schema"], "vacuum-evidence-graph/1")
        self.assertEqual(ontology.violations(first["graph"], VOCABULARY), [])
        self.assertEqual(len(first["graph"]["nodes"]), 5)
        self.assertEqual(len(first["graph"]["edges"]), 5)
        self.assertIn("structure accuracy", first["not_checked"])
        json.dumps(first, allow_nan=False)

    def test_fail_closed_on_evidence_conflicts(self):
        changes = [
            lambda x: x.update(source_sha256="bad"),
            lambda x: x["final"].update(parameters_sha256="c"*64),
            lambda x: x.update(status="gradient-converged", converged=False),
            lambda x: x.update(status=[]),
            lambda x: x.update(status={}),
            lambda x: x.update(initial_energy_kj_mol=10**400),
            lambda x: x["trajectory"][1].update(step=0),
            lambda x: x["trajectory"][1].update(energy_kj_mol=5),
            lambda x: x["trajectory"][1].update(energy_kj_mol=float("nan")),
            lambda x: x["trajectory"][1].update(positions_angstrom={"a0":[0,0,0]}),
            lambda x: x["final"]["visualization"]["positions"]["a1"].__setitem__(0, 4),
            lambda x: x["final"]["energy_kj_mol"].update(total=2),
        ]
        for change in changes:
            value = fixture()
            change(value)
            with self.subTest(change=change), self.assertRaises(ValueError):
                evidence_graph(value)

    def test_direct_cli_uses_canonical_receipt_checks(self):
        script = Path(__file__).resolve().parents[1] / "examples" / "ssis_vacuum_evidence.py"
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source, output = root / "receipt.json", root / "graph.json"
            raw = json.dumps(fixture(), ensure_ascii=False)
            for invalid, reason in (
                (raw[:-1] + ', "schema":"aoi-ssis-vacuum-relaxation/1"}', "duplicate JSON key"),
                (raw[:-1] + ', "extra":1e9999}', "non-finite JSON"),
                (raw[:-1] + r', "extra":"\ud800"}', "unpaired surrogate"),
                (json.dumps(dict(fixture(), status=[])), "unknown optimizer status"),
                (json.dumps(dict(fixture(), status={})), "unknown optimizer status"),
                (json.dumps(dict(fixture(), initial_energy_kj_mol=10**400)), "initial_energy must be finite"),
            ):
                source.write_text(invalid, encoding="utf-8")
                completed = subprocess.run([sys.executable, "-I", "-S", str(script), str(source),
                                            "--output", str(output)], cwd=root,
                                           capture_output=True, text=True, timeout=30)
                self.assertEqual(completed.returncode, 2, completed.stderr)
                self.assertIn(reason, completed.stderr)
                self.assertFalse(output.exists())
            source.write_text(raw, encoding="utf-8")
            completed = subprocess.run([sys.executable, "-I", "-S", str(script), str(source),
                                        "--output", str(output)], cwd=root,
                                       capture_output=True, text=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), evidence_graph(fixture()))

    def test_stalled_is_not_silent_success(self):
        value = fixture()
        value["status"] = "energy-plateau"
        value["converged"] = False
        output = evidence_graph(value)
        self.assertFalse(next(n for n in output["graph"]["nodes"]
                              if n["type"] == "OptimizationRun")["converged"])


if __name__ == "__main__":
    unittest.main()
