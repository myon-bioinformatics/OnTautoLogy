"""SSIS/Aoi vacuum result -> provenance graph (no physics recomputation).

This is one domain-specific *example* adapter: the OnTautoLogy ontology
core stays generic. Successful validation proves an internally consistent
receipt, NOT scientific correctness of the force field or 3D structure.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from ontautology_shared._onto import ontology

VOCABULARY = {
    "usesStructure": (["OptimizationRun"], "InputStructure"),
    "usesParameters": (["OptimizationRun"], "ForceFieldParameters"),
    "hasFrame": (["OptimizationRun"], "CoordinateFrame"),
    "followsFrame": (["CoordinateFrame"], "CoordinateFrame"),
}
STATUSES = {"gradient-converged", "energy-plateau", "line-search-stalled", "max-steps"}


def _finite(value, name, *, minimum=None):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} must be finite")
    if minimum is not None and value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return float(value)


def _close(a, b):
    return abs(a-b) <= 1e-9 * max(1.0, abs(a), abs(b))


def _sha(value, name):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError(f"{name} must be a 64-character lower-case SHA256")
    return value


def _positions(value, expected_nodes, label):
    if not isinstance(value, dict) or set(value) != set(expected_nodes):
        raise ValueError(f"{label}: atom keys disagree with the final structure")
    for atom, coords in value.items():
        if not isinstance(coords, list) or len(coords) != 3:
            raise ValueError(f"{label}: {atom} must have three XYZ coordinates")
        for x in coords:
            _finite(x, f"{label}.{atom}")


def evidence_graph(report):
    """Validate evidence scope and return an OnTautoLogy-typed graph.

    Only reported frames are checked (sampled trajectory, not every step).
    """
    if not isinstance(report, dict) or report.get("schema") != "aoi-ssis-vacuum-relaxation/1":
        raise ValueError("expected aoi-ssis-vacuum-relaxation/1")
    source = _sha(report.get("source_sha256"), "source_sha256")
    parameters = _sha(report.get("parameters_sha256"), "parameters_sha256")
    status = report.get("status")
    if status not in STATUSES:
        raise ValueError("unknown optimizer status")
    if type(report.get("converged")) is not bool or report["converged"] != (status == "gradient-converged"):
        raise ValueError("optimizer convergence claim disagrees with status")
    steps = report.get("accepted_steps")
    if type(steps) is not int or not 0 <= steps <= 1000:
        raise ValueError("accepted_steps out of bounds")
    if not isinstance(report.get("model"), str) or not report["model"]:
        raise ValueError("model must be a concrete identifier")
    first_energy = _finite(report.get("initial_energy_kj_mol"), "initial_energy")
    last_energy = _finite(report.get("final_energy_kj_mol"), "final_energy")
    final = report.get("final")
    if not isinstance(final, dict) or final.get("schema") != "vacuum-evaluation/1":
        raise ValueError("missing final SSIS evaluation")
    if any(final.get(key) != report.get(key) for key in ("source_sha256", "parameters_sha256", "model")):
        raise ValueError("final SSIS report/source/parameters/model receipt mismatch")
    atom_count = final.get("atom_count")
    if type(atom_count) is not int or not 1 <= atom_count <= 256:
        raise ValueError("SSIS final atom count out of bounds")
    view = final.get("visualization")
    if not isinstance(view, dict):
        raise ValueError("missing SSIS visualization coordinates")
    atom_ids = [f"a{i}" for i in range(atom_count)]
    _positions(view.get("positions"), atom_ids, "final")
    measured = final.get("energy_kj_mol")
    if not isinstance(measured, dict) or not _close(_finite(measured.get("total"), "SSIS total energy"), last_energy):
        raise ValueError("reported final energy differs from SSIS")
    frames = report.get("trajectory")
    if not isinstance(frames, list) or not 1 <= len(frames) <= steps + 1:
        raise ValueError("missing or impossible recorded frames")
    prev_step = -1
    prev_energy = None
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise ValueError("frame must be an object")
        step = frame.get("step")
        if type(step) is not int or not 0 <= step <= steps or step <= prev_step:
            raise ValueError("frame steps must be strictly increasing")
        energy = _finite(frame.get("energy_kj_mol"), f"frame[{index}].energy")
        _finite(frame.get("max_abs_gradient_kj_mol_nm"), "gradient", minimum=0)
        _positions(frame.get("positions_angstrom"), atom_ids, f"frame[{index}]")
        if prev_energy is not None and energy > prev_energy + 1e-9 * max(1,abs(prev_energy)):
            raise ValueError("reported sampled energy increased")
        prev_step, prev_energy = step, energy
    if frames[0]["step"] != 0 or frames[-1]["step"] != steps:
        raise ValueError("trajectory must include the first and last accepted steps")
    if not _close(frames[0]["energy_kj_mol"], first_energy) or not _close(prev_energy, last_energy):
        raise ValueError("initial or final frame energy mismatch")
    for atom_id in atom_ids:
        for a,b in zip(frames[-1]["positions_angstrom"][atom_id], view["positions"][atom_id]):
            if not _close(a,b):
                raise ValueError("final visualization differs from trajectory")

    digest = hashlib.sha256(json.dumps(report, sort_keys=True, ensure_ascii=False,
                                    separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    run_id = "run:" + digest
    structure_id, parameter_id = "structure:"+source, "parameters:"+parameters
    nodes = [
        {"id": structure_id, "type": "InputStructure", "sha256": source},
        {"id": parameter_id, "type": "ForceFieldParameters", "sha256": parameters},
        {"id": run_id, "type": "OptimizationRun", "status": status,
         "converged": report["converged"], "accepted_steps": steps, "model": report["model"]},
    ]
    edges = [
        {"source": run_id, "relation": "usesStructure", "target": structure_id},
        {"source": run_id, "relation": "usesParameters", "target": parameter_id},
    ]
    prior = None
    for frame in frames:
        frame_id = run_id + ":frame:" + str(frame["step"])
        nodes.append({"id": frame_id, "type": "CoordinateFrame", "step": frame["step"],
                      "energy_kj_mol": frame["energy_kj_mol"]})
        edges.append({"source": run_id, "relation": "hasFrame", "target": frame_id})
        if prior:
            edges.append({"source": frame_id, "relation": "followsFrame", "target": prior})
        prior = frame_id
    graph = {"nodes": nodes, "edges": edges}
    findings = ontology.violations(graph, VOCABULARY)
    if findings:
        raise ValueError("ontology vocabulary violations: " + repr(findings))
    return {
        "schema": "vacuum-evidence-graph/1",
        "source_report_sha256": digest, "graph": graph,
        "checked": ["input hashes", "model", "reported status", "frame step order",
                    "sampled nonincreasing energy", "final output consistency",
                    "ontology vocabulary/domain/range"],
        "not_checked": ["chemical parameter validity", "force/energy recomputation",
                        "unsampled steps", "structure accuracy", "true energy minimum"],
    }


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description="Check SSIS/Aoi relaxation receipt and emit typed evidence graph")
    parser.add_argument("input", type=Path)
    parser.add_argument("--output", type=Path, help="exclusive graph JSON output, default stdout")
    args = parser.parse_args(argv)
    try:
        with args.input.open(encoding="utf-8") as handle:
            raw = handle.read(16*1024*1024+1)
        if len(raw) > 16*1024*1024:
            raise ValueError("report exceeds 16 Mi characters")
        def no_duplicates(pairs):
            obj = {}
            for key, value in pairs:
                if key in obj:
                    raise ValueError("duplicate JSON key: "+key)
                obj[key] = value
            return obj
        def no_constant(value):
            raise ValueError("nonfinite JSON constant: "+value)
        data = json.loads(raw, object_pairs_hook=no_duplicates, parse_constant=no_constant)
        result = evidence_graph(data)
        output = json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False) + "\n"
        if args.output:
            with args.output.open("x", encoding="utf-8") as handle:
                handle.write(output)
        else:
            sys.stdout.write(output)
    except (ValueError, OSError) as error:
        parser.exit(2, f"{parser.prog}: error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
