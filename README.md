# Inequality Mechanisms research software

Research software for studying how mechanism mappings

```text
U --g_m--> Q --f--> X
```

reshape planning, velocity, wrench, and flow. Core library code lives under
`src/inequality_mechanisms/`. Notebooks analyze results; they do not define
algorithms.

- **Version 1** is the preserved full-cycle, input-state research baseline.
  Graph identity lives in actuator space \(\mathcal U\).
- **Version 2** is frozen historical lineage: certified invertible-branch
  planning with output-state identity in \(\mathcal Q\) and an attached
  actuator realization.
- **Version 3** is the planner-independent physical-state architecture.
  Planar-2R free-space closeout (V3.6C) and the span/wrench insert (V3.6D–F)
  are accepted; residual 3R remains blocked.
- **Version 4** consumes that transmission geometry as a shared differential
  layer ([ADR-027](docs/software/architecture/adr/ADR-027-v4-kinematic-transmission-geometry.md)).
  V4.0 and V4.1 are closed. V4.2 and V4.2A are retained historical diagnostics.
  **Sprint V4.2B** is completed
  ([ADR-029](docs/software/architecture/adr/ADR-029-mounted-output-coordinate.md),
  [ADR-030](docs/software/architecture/adr/ADR-030-paired-final-topology-and-nonfinite-edge-semantics.md)).
  **Sprint V4.2C** is completed
  ([ADR-031](docs/software/architecture/adr/ADR-031-ompl-planner-geometry-contract.md)).
  **Sprint V4.2D** is completed. Original **V4.3** evidence is frozen with reviewed
  defects. **Sprint V4.3A** and **V4.3B** are completed historical packages;
  the [acceptance addendum](docs/software/architecture/notes/V4_3B_ACCEPTANCE_ADDENDUM.md)
  records subsequent verifier and diagnostic-view corrections.
  **Sprint V4.4 is active** for velocity capability and differential IK:
  [sprint](docs/software/planning/sprints/v4/SPRINT_V4_4_VELOCITY_DIFFERENTIAL_IK.md),
  [ADR-033](docs/software/architecture/adr/ADR-033-normalized-velocity-and-explicit-inverse-policies.md).
  Its first slice consumes frozen corrected V4.2B snapshots with normalized
  actuator-rate budgets and explicitly selected inverse policies.

## Current Codex mission

The owner authorized a continuous attempt through **V4.8**, followed by review,
on 2026-12-08. Use branch `codex/v4.8-completion-drive` and the
[execution package and launch prompt](docs/software/planning/codex/V4_8_COMPLETION/README.md).
It starts with the remaining V4.4 corrections and tracking, then proceeds through
flow, integrated task studies, population confirmation, and final synthesis.
Stage gates remain mandatory; routine owner activation between stages is no
longer required for this mission. Preparing the package does not complete those
studies. See [progress](docs/software/planning/codex/V4_8_COMPLETION/progress.json).

Do not overwrite frozen V3 or V4.0–V4.3B packages, including V4.2C-R and the V4.3A/B
corrective/follow-up packages. Canonical V4.2B evidence is
retained under
`results/v4_review/v4_2b_span_controlled_corrective_closeout/`.
Canonical V4.2C evidence is retained under
`results/v4_review/v4_2c_ompl_planner_portfolio/`.
Canonical V4.2D evidence is retained under
`results/v4_review/v4_2d_optimality_reference_report/`.
The retained V4.4 smoke and intrinsic velocity atlas are also frozen.

## Requirements

- Python **3.11–3.13** (recommended). `requires-python` is `>=3.11`; scientific
  wheels may lag on newer interpreters.

## Development setup

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
```

If `python3.12` is unavailable, use another 3.11–3.13 interpreter.

## CI-ready commands

```bash
pytest
ruff check .
ruff format --check .
mypy src
```

## Reproduce the pilot (IM-017)

```bash
MPLBACKEND=Agg PYTHONPATH=src python scripts/reproduce_pilot.py --config configs/pilot.v1.yaml
```

Writes a new immutable run under `results/<run_id>/` with trial JSONL, a
summary table, and paired raw / normalized / log-ratio expansion plots.
See [ADR-008](docs/software/architecture/adr/ADR-008-pilot-reproduction.md).

Equal valid-node ablation: `configs/pilot.equal_nodes.v1.yaml` (ADR-010).
For a smaller canvas-oriented Monte Carlo, use
`configs/pilot.canvas.v1.yaml` (20 equal-node trials).
Cost ablations (Sprint Four P0): `configs/pilot.cost_uniform.v1.yaml` and
`configs/pilot.cost_input.v1.yaml` (same physical graph, different edge
metric). Change `cost.type` in any config to `uniform`, `input_euclidean`,
or `output_euclidean`.

Sprint Four factorial attribution (P1):

```bash
MPLBACKEND=Agg PYTHONPATH=src python scripts/reproduce_sprint4.py \
  --config configs/sprint4.smoke.v1.yaml
```

Science-scale: `configs/sprint4.factorial.v1.yaml`. Writes mech × cost × algo
trials, A* savings plots, landscape bundles, descriptors, and bootstrap CIs.

Monotonic uniform-U vs uniform-Q control (P2 / S4-11):

```bash
MPLBACKEND=Agg PYTHONPATH=src python scripts/reproduce_sprint4_qgrid.py \
  --config configs/sprint4.qgrid.smoke.v1.yaml
```

Larger lattice: `configs/sprint4.qgrid.v1.yaml`. ADR-001 is unchanged; see
`docs/software/architecture/notes/S4-12-lifted-output-state.md` for deferred `(q,σ)` state.

### Monte Carlo canvas

After a completed run (or regenerating if `index.html` is missing):

```bash
MPLBACKEND=Agg PYTHONPATH=src python scripts/generate_monte_carlo_canvas.py --latest
# or: ... --run results/<run_id>
```

Open `results/<run_id>/index.html`. The canvas is a derived viewer over
summary stats, expansion PNGs, path samples, provenance, and Sprint Four
fields (`cost_type`, path lengths \(L_U/L_Q/L_X\), `result_schema_version`)
when present; regenerating it does not rewrite trial JSONL.

## Documentation

Start at [docs/README.md](docs/README.md). Canonical software paths are under
`docs/software/`:

- [Version matrix](docs/software/VERSION_MATRIX.md) — V1–V4 architecture and status
- [Active sprint](docs/software/planning/ACTIVE_SPRINT.md) — current authorization
- [Software project plan](docs/software/PROJECT_PLAN.md)
- [Version 4 project plan](docs/software/V4_PROJECT_PLAN.md)
- [V4 sprint index](docs/software/planning/sprints/v4/README.md)
- [ADR-001](docs/software/architecture/adr/ADR-001-search-in-input-space.md) —
  Version 1 search-state identity in input configuration space
- [ADR-008](docs/software/architecture/adr/ADR-008-pilot-reproduction.md) —
  pilot trial schema and expansion figures
- [ADR-027](docs/software/architecture/adr/ADR-027-v4-kinematic-transmission-geometry.md) —
  kinematic transmission geometry
- [ADR-029](docs/software/architecture/adr/ADR-029-mounted-output-coordinate.md) —
  mounted output coordinates
- [ADR-030](docs/software/architecture/adr/ADR-030-paired-final-topology-and-nonfinite-edge-semantics.md) —
  paired final topology and nonfinite edge semantics
- [ADR-031](docs/software/architecture/adr/ADR-031-ompl-planner-geometry-contract.md) —
  OMPL planner geometry must be explicit (implemented by completed V4.2C)
