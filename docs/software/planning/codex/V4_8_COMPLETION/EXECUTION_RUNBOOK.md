# Codex execution runbook: remaining V4.4 through V4.8

**Prepared against:** `64cdc0822b4775368f530955dc146e1ec2a29ef6` (main, 2026-12-08).
**Execution branch:** `codex/v4.8-completion-drive`.
**Governing metadata:** `mission.json`; update `progress.json` as work advances.
**Purpose:** implement the authorized program, perform its internal checks, retain evidence, and deliver a final review package. This runbook does not assert that the research implementation or experiments already exist.

The owner has authorized the remaining V4.4 work and V4.5–V4.8 as one continuous attempt, followed by review. Advance automatically when a stage's machine and scientific gates pass. Previous historical statements requiring a new activation after V4.4 remain provenance; the current mission supersedes that scheduling restriction. A failed check is work to diagnose and repair, not a reason to ask for routine permission. A genuinely unavailable dependency, access control, irrecoverable numerical contradiction, or exhausted authorized resource budget must remain an explicit blocker; it is not permission to fabricate results, weaken acceptance, or silently reduce production to a demonstration.

## 1. Establish the real checkout and environment

Read root `AGENTS.md`, the package `README.md`, `mission.json`, `progress.json`, `docs/software/planning/ACTIVE_SPRINT.md`, the current sprint, and its governing ADRs. Inspect local changes before touching files. Continue on the mission branch, or create a worktree of it if the user's checkout contains unrelated work. Do not reset or discard that work.

Record the actual source revision, branch, Python/platform/library versions, optional-capability probe, and hardware/resource envelope. The project requires Python >=3.11 and its existing CI covers 3.11 and 3.12. Prefer one of those versions for the baseline. The verified package setup is:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
export MPLBACKEND=Agg
python --version
python scripts/probe_v4_2c_ompl_capabilities.py
```

The editable installation supplies the package import path. Resolve dependencies normally and record their versions; a `sys.modules` shim, substituted fake package, or synthetic stand-in for retained source data is not a valid research runtime. `.venv` is local execution state. Explain any additional dependency and pin the execution environment used for retained evidence.

The OMPL probe is stdout-only unless `--output` is supplied. **Do not use its `--output` option:** that option targets the frozen V4.2C tree. Capture the stdout in the current run's environment record instead. `.[ompl]` is only a marker extra; it does not install Python bindings. Probe actual algorithms and bindings. Existing optional OMPL tests may be truthfully skipped when bindings are absent. New V4.6 demonstration and V4.7 population OMPL matrices are supplementary: record `capability_not_available` if unavailable, retain historical V4.2C context, and make no new OMPL claim. This does not waive any required native planning, velocity, force, flow, or artifact gate.

### Materialize retained inputs before evidence tests

This preparation checkout may be sparse. Missing result files in such a checkout are a checkout problem, not evidence of a failed historical experiment. Check `git sparse-checkout list` where applicable, inspect disk capacity, and estimate tracked result sizes before downloading large blobs. The full atlas is materially larger than the source tree.

For a cone-mode sparse checkout, the minimal V4.4 evidence dependencies can be materialized with:

```bash
git sparse-checkout add results/v3_review/v3_6d_span_corpus
git sparse-checkout add results/v4_review/v4_2b_span_controlled_corrective_closeout
git sparse-checkout add results/v4_review/v4_3_intrinsic_static_wrench
git sparse-checkout add results/v4_review/v4_3_intrinsic_static_wrench_corrective
git sparse-checkout add results/v4_review/v4_3_intrinsic_static_wrench_followup
git sparse-checkout add results/v4_review/v4_4_velocity_ik_smoke
git sparse-checkout add results/v4_review/v4_4_intrinsic_velocity_atlas
```

Before running these commands, confirm the exact V3.6D registry path from the checked-in source lock and `git ls-tree`; if a retained package uses a different path, materialize the tracked path rather than creating a replacement. For the final complete repository suite, materialize all tracked fixtures and retained packages it reads. On a clean mission worktree with sufficient space, `git sparse-checkout disable` is the simplest complete checkout. Alternatively, use `git sparse-checkout add results` and add any other omitted test-data directory. Neither operation is permission to regenerate a predecessor package. Verify tracked files are real data rather than missing Git LFS content where applicable.

## 2. Baseline and package checks

Keep command, source revision, exit code, elapsed time, pass/fail/skip counts, and log location for each check. A setup failure is distinct from a test failure. Establish a baseline once; repeat only the relevant checks while repairing an identified issue and run the full gate at closeout.

These entry points exist at the preparation baseline:

```bash
python scripts/check_v4_3a_quality.py
python scripts/check_v4_4_quality.py
python -m pytest -q tests/v4/test_v4_4_tracking_tasks_406.py
python -m pytest -q tests/v4/test_v4_4*.py
python scripts/verify_v4_2b_artifact.py results/v4_review/v4_2b_span_controlled_corrective_closeout
python scripts/verify_v4_3_artifact.py results/v4_review/v4_3_intrinsic_static_wrench
python scripts/verify_v4_3_artifact.py results/v4_review/v4_3_intrinsic_static_wrench_corrective
python scripts/verify_v4_3_artifact.py results/v4_review/v4_3_intrinsic_static_wrench_followup
python scripts/generate_v4_4_velocity_smoke.py --verify
python scripts/generate_v4_4_velocity_atlas.py --verify
```

The two `generate_v4_4_*` commands above are deliberately used in **read-only `--verify` mode**. Their default generation roots are frozen and they have no general output override. Never invoke them without `--verify` to refresh existing evidence. Add a separately configured, guarded corrective writer and verifier for the new atlas package.

Current scoped quality scripts run Ruff, formatting, and strict mypy over explicit source lists. Extend the relevant lists when new modules are implemented; do not mistake an unchanged list for coverage of new code. The final repository regression command is:

```bash
python -m pytest
```

The package's own preparation checker establishes that the instruction bundle is internally consistent and historical Git paths are protected. It is **not** a substitute for any mathematical, runtime, artifact, or visual acceptance gate.

## 3. V4.4 implementation sequence

1. Read `KNOWN_V4_4_FINDINGS.md`; reproduce each counterexample in explicitly isolated temporary copies. Keep positive controls using authentic retained inputs.
2. Repair the five findings with independent numerical checks and executable view tests. Preserve source identities, physical rank thresholds, original data, and historical packages.
3. Produce the derived corrective velocity atlas at the new registered root. Carry forward canonical source values and explicitly record any schema/projection change. Independently verify all 17 cases, all 55,539 arm-specific rows, all 18,513 physical triplets, and all declared inspector payloads.
4. Implement V4-406 with `load_effective_tracking_contract()` and `tracking_reference_at()` from `velocity_tracking_tasks.py`. Keep the accepted V4-405 JSON/loader and V4-406 conventions intact. Use real retained starts, matched Q/X, each arm's own U, and the inherited geometry/rank policy.
5. Validate the runner analytically and by timestep refinement, generate a distinctly labeled tracking smoke, then execute the full V4-407 study. A smoke or pure reference-helper test is not tracking-study acceptance.
6. Complete V4-408 independent numerical/artifact/visual checks and V4-409 retention/readout. Record a stage-complete internal disposition and continue immediately into the authorized V4.5 sprint. Final owner review occurs after the V4.8 attempt.

### Tracking contract that must become actual execution

The existing effective contract specifies explicit Euler in actuator rates, duration 1, `dt=0.01`, refinements `0.005` and `0.0025`, Cartesian proportional feedback `kp=5`, and feedforward from the reference derivative. Each step must evaluate the actual current `u -> q -> x` state and Jacobian; reusing only the initial Jacobian does not implement the physical experiment.

The primary `common_physical` reference is identity-anchored and identical across arms at each matched physical start. The secondary `capability_normalized` mode uses each arm's own starting isotropic speed and must be analyzed separately. Segments are +X, +Y, and the declared diagonal. The circle starts at the physical start, tangent +X, completes one CCW revolution, and has radius `reference_speed * duration / (2*pi)`. Initial actuator rate is zero; the first command jump counts in continuity. No unrequested ramp may erase that jump.

Implement exact, weighted minimum-norm, and positive-damping DLS policies. The damping sweep is `0.01, 0.05, 0.2` for DLS only; do not count duplicate exact/minimum-norm results once per damping value. Implement both report-only demand and uniform rate scaling; preserve both requested and commanded motion and compute achieved velocity using the raw current `J_xu`. The normalized rate box is `(1,1)`, with identity actuator weight. It is not a physical motor rating.

Before the full study, freeze a deterministic start-selection record from retained identities, task/policy combinations, denominator counts, and refinement subset. Choose eligible starts without looking at comparative tracking outcomes. Retain attempted but unavailable or boundary-exiting tasks with typed failures. The accepted contract requires a terminal boundary failure, never silent clipping or branch hopping. Validate that rejected steps do not manufacture an apparently valid continuation outside the certified domain.

Required controls include constant-J identity/anisotropic/isotropic-gain examples, exact segment motion, circle derivative/speed/closure, nonzero feedback errors, rate-infeasible requests, rank-loss policy results, mounted-box exit, and the zero-to-first-command discontinuity. Refinement controls must demonstrate the expected Euler behavior on smooth well-conditioned analytical problems; retained physical comparisons separately report error changes, failure/termination stability, and any `refinement_diverged` results. Do not demand an artificial common success outcome from genuinely infeasible tasks.

### Implemented V4.4 production entry points

The V4.4 corrective and tracking CLIs are now registered as follows. Run them
from the repository root and only after committing a clean source/configuration
revision:

```bash
python scripts/generate_v4_4_velocity_atlas_corrective.py
python scripts/generate_v4_4_velocity_atlas_corrective.py --verify

python scripts/generate_v4_4_velocity_tracking.py --scope smoke
python scripts/generate_v4_4_velocity_tracking.py --scope smoke --verify
python scripts/generate_v4_4_velocity_tracking.py --scope smoke --resume

python scripts/generate_v4_4_velocity_tracking.py --scope study
python scripts/generate_v4_4_velocity_tracking.py --scope study --verify
python scripts/generate_v4_4_velocity_tracking.py --scope study --resume
```

The corrective entry point consumes
`configs/v4/intrinsic_velocity_atlas_corrective_v1.json` and may create only
`results/v4_review/v4_4_velocity_atlas_corrective`. It is fresh-only; an
interrupted occupied root is not restartable or overwritable. The tracking
entry point consumes `configs/v4/velocity_tracking_experiment_v1.json` and maps
`smoke` and `study` only to their exact registered roots. Tracking `--resume`
is append-only and validates the frozen identity, completed hashes, pending
transaction, and complete package topology before writing; it is mutually
exclusive with `--verify`. Both verification modes are read-only and infer the
retained package identity rather than accepting an alternate scientific
configuration from the command line.

## 4. Execute the remaining stages automatically

After the V4.4 internal gate, follow the detailed sprint files in order:

| Stage | Governing sprint | Registered fresh root under `results/v4_review/` |
| --- | --- | --- |
| V4.4 atlas corrections | Current V4.4 sprint and findings register | `v4_4_velocity_atlas_corrective/` |
| V4.4 tracking smoke | Current V4.4 sprint and effective ADR-034 contract | `v4_4_velocity_tracking_smoke/` |
| V4.4 paired tracking | Current V4.4 sprint | `v4_4_velocity_tracking_study/` |
| V4.5 flow smoke | `SPRINT_V4_5_POTENTIAL_FLOW.md` | `v4_5_potential_flow_smoke/` |
| V4.5 flow | `SPRINT_V4_5_POTENTIAL_FLOW.md` | `v4_5_potential_flow/` |
| V4.6 integrated smoke | `SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md` | `v4_6_integrated_application_smoke/` |
| V4.6 shared application study | `SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md` | `v4_6_integrated_application_study/` |
| V4.7 population | `SPRINT_V4_7_PAIRED_POPULATION.md` | `v4_7_paired_population/` |
| V4.8 synthesis | `SPRINT_V4_8_TRADE_SPACE_CLOSEOUT.md` | `v4_8_trade_space_closeout/` |

The command sections in this runbook record implemented entry points. Register subsequent CLIs with their actual input/output contracts and independent read-only verification commands when implemented. Record only executed commands in the run log.

Stage progression is automatic, but dependencies remain real. Configuration freeze precedes comparative execution. Deterministic controls precede population inference. Where later implementation is independent of a blocked experiment, continue it while retaining the blocked evidence status. Do not claim V4.8 complete while a required predecessor has only a scaffold, smoke, skipped capability, or placeholder report.

### Implemented V4.5 production entry points

After V4.4 passes its internal gate, run these commands from the repository
root with the V4.5 source and configuration committed:

```bash
python scripts/check_v4_5_quality.py
python -m pytest -q tests/flows tests/v4/test_v4_5_potential_flow*.py

python scripts/generate_v4_5_potential_flow.py --scope smoke
python scripts/generate_v4_5_potential_flow.py --scope smoke --verify
python scripts/generate_v4_5_potential_flow.py --scope smoke --resume

python scripts/generate_v4_5_potential_flow.py --scope study
python scripts/generate_v4_5_potential_flow.py --scope study --verify
python scripts/generate_v4_5_potential_flow.py --scope study --resume
```

The flow CLI uses `configs/v4/potential_flow_contract_v1.json` and
`configs/v4/potential_flow_experiment_v1.json`. Smoke attempts 5,832 field
rows and 648 primary trajectories at the registered smoke root. The full
study attempts 24,786 field rows and 2,754 primary trajectories, plus 612
fixed finer-step trajectories and separately counted adaptive refinements.
The retained convergence gate precedes the remaining primary trajectory
shards. The adaptive selection is frozen from the primary shard inventory
before its successor shards run. Preserve both retained control and
event-sensitive outcomes. Resume verifies source/configuration/bank identity
and completed shard hashes before appending missing work. The read-only
verification mode calls the independent artifact audit.
Use `--verify-workers 6` with `--verify` to replay independent trajectory
shards concurrently. Both modes check live geometry at stride one and
combine summaries in the same inventory order before the downstream audits.

For a fixed calibration triplet that succeeds at different times, the
terminal samples can lie on different sides of the stopping-time grid.
An otherwise divergent same-success triplet is classified as event-sensitive
only when both stopped finer discrepancies remain within the accepted limits,
there are no retained potential increases, and the exact shared pre-event
samples have nonincreasing successive Q and X/L discrepancies. The finer
maximum on that shared interval must also satisfy the original limits.
The report preserves the stopped endpoint measurements and records the
separate pre-event witness. The independent audit rebuilds this witness
from retained state records. An unresolved discrepancy still stops the
full primary bank.

### Implemented V4.6 production entry points

Run from the mission checkout after the V4.5 internal gate and the
V4.6 source commit.

```bash
python scripts/check_v4_6_quality.py
python -m pytest -q tests/v4/test_v4_6*.py

python scripts/author_v4_6_integrated_tasks.py --freeze
python scripts/author_v4_6_integrated_tasks.py --verify

python scripts/freeze_v4_6_integrated_evaluation.py --freeze
python scripts/freeze_v4_6_integrated_evaluation.py --verify

python scripts/generate_v4_6_integrated_application.py --scope smoke
python scripts/generate_v4_6_integrated_application.py --scope smoke --verify
python scripts/generate_v4_6_integrated_application.py --scope smoke --resume

python scripts/generate_v4_6_integrated_application.py --scope study
python scripts/generate_v4_6_integrated_application.py --scope study --verify
python scripts/generate_v4_6_integrated_application.py --scope study --resume
```

Commit the verified physical task bank before the evaluation freeze.
Use `--freeze --workers 3` to evaluate the three fixed calibration cases
concurrently. The parent writes their rows in the original case order.
The calibration preserves every attempted resolution, keeps the V4.5
evidence identity, and records a typed resolution disposition. Commit the
verified calibration and resolved settings before generation. The smoke
uses 36 arm-task envelopes. The study uses 6,528 envelopes (45,696
primary policy outcomes). The OMPL capability check governs the
separately inventoried demonstration. The primary counts cover the
planning, tracking, force, and flow columns.

Base lattice compilation caches exact scalar inverse solutions inside each
arm's certified branch for that lattice build. Output and input bounds and
the forward residual are still checked on every lookup. A focused comparison
requires bitwise identical edge costs, the same admitted topology, and the
same complete plan with the cache disabled.

### Implemented V4.7 production entry points

Run after the V4.6 internal gate and after committing the V4.7 source.

```bash
python scripts/check_v4_7_quality.py
python -m pytest -q tests/v4/test_v4_7*.py
python scripts/author_v4_7_population_geometry.py --freeze
python scripts/author_v4_7_population_geometry.py --verify
python scripts/author_v4_7_population_geometry.py --replay

python scripts/generate_v4_7_paired_population.py --generate --geometry-cpu-seconds "${V47_GEOMETRY_CPU_SECONDS}"
python scripts/generate_v4_7_paired_population.py --resume
python scripts/generate_v4_7_paired_population.py --verify
```

Commit the verified geometry-only bank before the main campaign. Set
`V47_GEOMETRY_CPU_SECONDS` from the recorded geometry authoring CPU charge,
including completed or failed attempts within the campaign envelope.
Calibration runs the declared adjacent grid and timestep levels, resolving
boundary and rank transitions at the finest applicable level. Flow
calibration computes the time-weighted Cartesian target RMS from the
retained accepted states. Production numerics respect the accepted V4.6
timestep as well as the population calibration.

The runner keeps typed attempts and exact remaining cell identities, uses
lossless binary64 trajectory chunks, and verifies every completed phase on
resume. For chunks with at least 256 samples, the writer packs time bitplanes
of sixth-order modular differences into XZ. Short chunks use the byte-shuffled
XZ layout. Repeated columns share storage only when their binary64 bytes match.
The reader also supports the earlier zlib encoding. The pilot uses the 16
frozen pairs and a separate intentional interrupt/resume replay. The resource
projection reserves an independent verification pass. The campaign journals
and settles observed process CPU on cooperative stops. A process loss before
settlement reports `unknown_cpu_usage` and preserves the remaining-cell ledger. The 128 production pairs freeze the primary analysis,
claim identities, and descriptor models before the 32 heldout pairs run.
The fixed eight-pair refinement subset measures numerical sensitivity.

### Implemented V4.8 production and reproduction entry points

Run canonical closeout from the mission branch after V4.4–V4.7 pass
their internal gates. The packet freezes the committed predecessor
progress, generation and verification revisions, evidence trees, and
exact scientific claim sources.

```bash
python scripts/check_v4_8_quality.py
python -m pytest -q tests/v4/test_v4_8*.py

v48_reproduction_parent=$(mktemp -d)
python scripts/generate_v4_8_trade_space_closeout.py --preview --output "$v48_reproduction_parent/browser_review"

# Inspect the preview in a browser and record the observed UI checks.
python scripts/generate_v4_8_trade_space_closeout.py --generate
python scripts/generate_v4_8_trade_space_closeout.py --verify

python scripts/reproduce_v4_8.py validate --output "$v48_reproduction_parent/validation"
python scripts/reproduce_v4_8.py verify-validation --root "$v48_reproduction_parent/validation"
python scripts/reproduce_v4_8.py render --output "$v48_reproduction_parent/derived_review"
```

The isolated validation covers a finite retained-state witness with all
three arms and independently checked kinematics and virtual-power
identities. Use `scripts/reproduce_v4_8.py inspect-resume --campaign`
with the exact incomplete campaign selector for its remaining ledger.
The matching `resume` subcommand delegates to that campaign's guarded
writer. `verify-evidence --campaign` delegates to its read-only audit.
The isolated render rebuilds the report from the authenticated
prerequisite rows and cannot target the canonical tree.
The preview uses the same retained prerequisite rows and renderer in a
disjoint root while the UI gate is open. Its execution state is incomplete
and the canonical target remains available for the reviewed packet.

Canonical closeout stages its files outside the registered root and
publishes the complete package with its manifest in one directory
rename. A rendering failure leaves the registered root available for
retry. Verification requires the exact declared file inventory, replays
the report and figures, and checks the frozen campaign/environment
identities. `REVIEW_HANDOFF.md` records the reviewer checklist and the
scientific and execution dispositions separately.

## 5. Evidence protection and source/evidence commits

All production entry points must use the same preflight implementation. This includes Python APIs, CLI wrappers, packaging/report paths, and any resume entry point. It must run before the first filesystem mutation and check:

- the registered exact destination and its resolved path;
- all historical canonical artifact roots, their descendants, and any ancestor write/delete operation that could contain them;
- every symlink component or alias leading into a protected tree;
- occupied targets and incomplete attempts;
- a clean committed generation source, resolved configuration, and pinned predecessor identities.

A destination merely having a different final directory name is not isolation. Test repository roots must be disjoint from the real repository: not equal, descendants, ancestors, or symlink aliases. Any delete-and-recreate fixture behavior is restricted to such explicit test roots. Production generation never deletes and recreates a package, never exposes `--overwrite`/`--allow-dirty`, and never patches out the guard.

Use this commit order for each stage:

1. Implement source, contracts, tests, and prospective experiment configuration. Run focused checks and commit source/configuration together with the updated stage state.
2. Confirm clean source status, check frozen input locks, and record the exact full source revision before generation.
3. Generate only the newly registered package; independently verify it. Keep logs, failure records, environment, seeds, selection records, raw trial data, aggregates, plots, and manifests.
4. Commit evidence and its readout separately from the source revision that generated it. Record both identities and the package inventory digest.
5. Re-run the relevant committed-state checks. Confirm that every baseline tracked artifact path is byte-identical and no historical result was deleted, moved, or rewritten. Then advance the stage state and continue.

Historical packages remain frozen even when their verifier has known weaknesses or a later viewer is corrected. A portable reader may distinguish an exact pinned historical package from a new verification profile, but that compatibility path must not accept mutated/rehashed packages as the pinned historical original. A package name or directory basename is insufficient authentication.

## 6. Long-run persistence and honest stopping

At each meaningful boundary, update `progress.json` with the current stage, implemented entry points, latest source/evidence revisions, commands and outcomes, output digests, remaining tasks, and any blocker. Commit the checkpoint before a handoff or context limit. On resumption, read those records, inspect Git and existing package manifests, verify the retained completed work, and continue at the first incomplete dependency. Do not restart a whole successful campaign merely because the conversation restarted.

Use the exact state and record schema in the package README. In particular,
`gate_records` is the final passing required-gate summary; failed attempts and
repairs remain in RUN_LOG.md and immutable attempt logs. `incomplete_execution`
is a supported state for an interrupted or resource-limited unfinished run.

A running task may keep append-only runtime logs outside the source tree so logs do not defeat the clean-source preflight. Population jobs must use deterministic shard IDs, immutable completed shards, recorded failures, and a validated resume ledger. Freeze the resume contract before the production run. A normal fresh-generation command must still reject an occupied root. Resume may write only missing work in its explicitly identified incomplete package after checking source/configuration/task/population identities and all completed hashes; it may never overwrite a completed shard. Retain failed attempts and distinguish failed, attempted, verified, and complete counts. A source change requires a new registered attempt/root and a new provenance record, not an unrecorded continuation of mixed code.

No routine stage needs another owner confirmation. Choose reversible implementation details, diagnose failed tests, and use the available resources within the mission budget. Do not introduce paid infrastructure, merge to main, release a paper/site, weaken access controls, or change the scientific scope to 3R/6R/dynamics/hardware as an expedient. If an external requirement truly cannot be met, complete all independent work, retain the exact failing evidence, and hand off `blocked` or `incomplete` with an executable next action. A null result or an honestly imprecise estimate is a scientific outcome; missing execution is not.

## 7. Completion evidence for the final reviewer

The final handoff must identify:

- every stage's implementation and evidence disposition;
- the five V4.4 findings and their independent regression controls;
- source/evidence revisions and digests for every new package;
- exact environment and commands required to reproduce each stage;
- passed, failed, and skipped checks on the committed closeout;
- paired denominators, exclusions, typed failures, and confirmation outcomes;
- observed numerical and visual checks, with no unobserved browser claims;
- a claim ledger linking each conclusion to its data and limits;
- any incomplete requirement, resource ceiling, or unresolved issue;
- the unchanged historical artifact inventory and a concise review entry point.

The terminal success label is **implementation and evidence complete; ready for independent review**, not owner accepted, scientifically universal, merged, or published. Keep the branch available for the requested “completion then review” pass.
