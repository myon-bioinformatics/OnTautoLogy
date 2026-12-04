# SSIS / Aoi vacuum relaxation: evidence graph adapter

Use the **OnTautoLogy** vocabulary validator to check whether a saved
Aoi/SSIS vacuum-relaxation report is internally consistent and linked to
its source geometry, force-field parameters and sampled optimization frames.
This belongs under `examples/` as an optional domain model; the generic
ontology core remains unchanged.

~~~sh
python -S -m examples.ssis_vacuum_evidence   ../Aoi/vacuum-relaxation.json --output vacuum-evidence.json
python -S -m unittest discover -s tests -p test_ssis_vacuum_evidence.py -v
~~~

Inputs are the JSON report from
[Aoi #308](https://github.com/myon-bioinformatics/Aoi/pull/308),
whose atomic energy/force evaluator comes from
[SSIS #127](https://github.com/myon-bioinformatics/search_seq_including_spaces/pull/127).

## Graph model

- `OptimizationRun --usesStructure--> InputStructure`
- `OptimizationRun --usesParameters--> ForceFieldParameters`
- `OptimizationRun --hasFrame--> CoordinateFrame`
- `CoordinateFrame --followsFrame--> CoordinateFrame`

All relation domain/range constraints are checked through
`ontautology_shared._onto.ontology.violations`. The adapter also checks
source SHA256 and parameter SHA256 receipts, consistent model identifiers,
the optimizer's convergence claim, frame ordering and end points, sampled
nonincreasing energies, finite coordinates and agreement between the final
sample and the SSIS final report.

The output is `vacuum-evidence-graph/1`, with an explicit `checked`
and `not_checked` list. **A successful receipt is not scientific proof**:
the validator does *not* recompute electrostatic energies or forces,
validate atomic partial-charge sources, inspect intermediate unsampled
steps, or establish that a protein sequence uniquely determines a
3D conformation. For those, retain a trusted force-field reference,
an independent gradient oracle and reference structures/energies.

No network requests, additional Python dependencies, database writes,
or special Neo4j server are needed to generate the portable graph.
