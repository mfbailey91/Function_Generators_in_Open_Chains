# Sprint V4.7 — Paired mechanism population

- **Status:** authorized for the continuous V4.8 completion attempt; implementation and evidence pending.
- **Authorization:** the owner's 2026-12-08 instruction, recorded in [the execution package](../../codex/V4_8_COMPLETION/README.md). Passing an internal gate advances execution automatically.
- **Depends on:** completed V4.4 tracking, V4.5 flow controls, and the frozen [V4.6 application contract](SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md).
- **Work packages:** V4-700–V4-709.
- **Fresh result root:** `results/v4_review/v4_7_paired_population/`.
- **Research scope:** certified monotone planar 2R transmissions, span-matched affine gearboxes, and identity references.

## 1. Question and limits

Across a declared distribution of certified transmission geometries, which effects recur in planning, tracking, force capability, and continuous flow, and which pre-outcome geometric descriptors predict those effects?

The independent population unit is **one newly drawn two-axis mechanism pair**: one four-bar transmission on each robot joint, together with its matched gearbox control. Draw the two four-bars independently. Tasks, integration steps, joint axes, and comparison arms are not independent mechanism samples.

The 17 retained span cases remain deterministic controls. Repeating those cases with new solver seeds is not a new mechanism population. Inference is conditional on the declared proposal distribution, branch certification, domain-coverage filter, and finite V4.6 task banks. It does not establish an optimum mechanism or a universal ranking.

The design below is a prospective default, not evidence that this campaign has run.

## 2. Reuse and boundaries

Reuse accepted mechanism, branch, mounting, span-matching, physical-state, and column implementations:

- `mechanisms/population.py`: random crank-rocker proposals.
- `mechanisms/operating_branch.py`: branch certificates and inverses.
- `mechanisms/output_mounting.py`: one constant output mount.
- `experiments/v2_production_sample_bank.py`: geometry-first generation and grouping patterns.
- `experiments/span_cases.py`: historical mounted span controls.
- V4.2B paired topology/goal semantics and V4.2D optimum-reference semantics.

Use V2 orchestration patterns where useful; do not import its task bank, full-cycle semantics, sequential stopping, or inference assumptions as V4 defaults. Existing certificates provide sampled evidence, not global analytic proof.

No parameter optimization, resynthesis to improve outcomes, changed certificate threshold, changed inherited rank tolerance, or real motor/dynamic limit model is authorized here.

## 3. Freeze the campaign before execution

Implement a resolved configuration and generate-only command. Freeze these settings in a clean source commit before production outcomes:

| Setting | Default |
| --- | --- |
| Robot | V4.6 planar 2R, `L1 = L2 = 1` |
| Physical tasks | All 64 neutral and 64 application-weighted V4.6 tasks, with exact bank digest |
| Arms | Four-bar, span-matched gearbox, identity on shared Q |
| Matching | `span`, after mounting |
| Q coverage | Exact `required_q_domain` frozen by V4.6 |
| Geometry / allocation seeds | `480701` / `480702` |
| Solver / bootstrap seeds | `480703` / `480704` |
| Confirmation solver seed | `480705` |
| New geometry pool | First 256 accepted, unique, independently drawn two-axis pairs |
| Calibration / pilot | 8 / 16 disjoint pairs |
| Production / heldout | 128 / 32 disjoint pairs |
| Strata | Four ordered geometry-only strata, 64 candidates each |
| Workers | 1 initially; at most 2 after memory and deterministic-equivalence checks |
| Compute envelope | 24 CPU-hours, including failed attempts and confirmation |
| Artifact envelope | 8 GiB for the new campaign |
| Statistical resamples | 10,000 stratified mechanism-pair bootstrap replicates |

These are bounded research defaults, not power guarantees. Calibration may select numerical resolution from the ladder below. Do not shrink population size, drop tasks, omit a column, or replace difficult mechanisms to meet the resource envelope. First implement safe batching and caching. If resources still prevent execution, retain an executable resumable campaign and report the unresolved requirement.

Default changes require a versioned pre-execution decision and reason. A code/environment defect can be repaired autonomously; an outcome-informed protocol change is a new exploratory version and cannot overwrite the frozen campaign.

### 3.1 Geometry generation and coverage

1. Read the frozen V4.6 `required_q_domain` before drawing mechanisms.
2. Use the existing random crank-rocker proposal family: ground length `d = 1`, independent uniform `a,b,c` over `[0.2, 2.0]`, strict Grashof margin `0.05`, algebraic branch `+1`. Serialize every effective sampler setting and finite proposal cap.
3. Select and certify the monotone operating branch using the existing V2 production regular-branch settings: `n_samples = 361`, `minimum_abs_gain = 0.05`, `min_u_width = 0.3`, `endpoint_margin_fraction = 0.02`, `table_samples_per_axis = 65`, `certification_samples_per_axis = 17`, `inverse_tolerance = 1e-6`. Preserve the current selector's `bisection_tol = 1e-10`, `bisection_max_iter = 100`, widest-sector choice, and unset certificate maximum-gain bound; the proposal family's maximum sampled transmission ratio remains `20`. Serialize their effective API names and values. Do not substitute full-cycle sampling or loosen a bound to fill the pool.
4. Mount each output interval to zero using its midpoint, exactly once. Mounting changes its offset, not its gain or width.
5. Before task execution, require the mounted certified Q box to contain the full fixed `required_q_domain`. This explicitly conditions the population. Retain all rejected definitions, seeds, and coverage reason codes.
6. Construct the span-matched gearbox from the mounted branch and identity on shared Q. Verify shared physical states and unchanged robot geometry.
7. Deduplicate by canonical geometry, branch, and mount identity. Do not deliberately reuse one four-bar axis across accepted pairs.
8. Stop at 256 accepted candidates or 20,000 outer pair attempts. Record internal proposal counts and bounded sampler failures. An unfilled pool is a generation blocker.

After the bank is frozen, rank loss, task infeasibility, incomplete trajectories, boundary exits, and timeouts are **outcomes**, never replacement criteria.

### 3.2 Geometry-only strata and allocation

For each axis, sample 65 equal Q fractions over its fixed required-Q interval, invert through the certified branch, and compute `log(abs(dq/du))`. Values must be finite under the unchanged regular certificate. The pair descriptor is the mean of the two within-axis variances.

Sort 256 candidates by this descriptor, breaking ties by canonical mechanism ID. Divide the ordering into four consecutive groups of 64. Within each stratum, permute once using the allocation seed and stable IDs:

- 2 calibration pairs;
- 4 pilot pairs;
- 32 production pairs;
- 8 heldout confirmation pairs;
- 18 unused reserves.

Reserves do not replace failed production outcomes. Preserve allocation identities and empirical boundaries. Report stratum weights of one quarter. These are descriptor strata of this proposal pool, not quartiles of all possible mechanisms.

## 4. Task and policy matrix

Every pair receives the same frozen absolute physical tasks and ordering. Never scale Q, reference speed, path size, desired force, or duration using a tested mechanism's capability.

| Column | Primary population evaluation |
| --- | --- |
| Planning | V4.6 shared physical graph/goal representation, raw actuator travel; Dijkstra reference and A* on identical admissible topology, separately named solver rows |
| Tracking | V4.6 common-physical reference; DLS `0.05`; proportional gain `5`; uniform unit-rate scaling; requested demand and achieved motion retained |
| Force | Accepted exact planar force API, task's declared force direction, same normalized effort box |
| Flow | V4.6 actuator-Euclidean descent of Cartesian quadratic, gain `1`, no rate scaling; Q-Euclidean and covariant controls required |

Use frozen V4.6 durations and calibrated timestep. Initial defaults are tracking `T = 1`, flow `T = 20`, and `dt = 0.01`. Record numerical choices before production.

Wider damping/rate/path sweeps stay in deterministic V4.4/V4.5 banks, rather than multiplying every population row. OMPL population comparisons are a named secondary matrix if bindings and fixed budgets are present. Otherwise retain V4.2C as historical context and make no new cross-planner population claim.

Cache identical geometry-independent references and analytically equivalent controls only after independent equivalence checks. Keys include task, robot, policy, numerics, and implementation identity. Never mark an unevaluated mechanism-dependent result as a cached success.

## 5. Calibration and pilot

Calibration selects numerical resolution and resource policy, not task definitions, directions, controller gains, damping, population, or outcome weights.

- Planning ladder: `33 x 33`, `65 x 65`, `129 x 129` shared Q graphs, preserving paired final topology and exact task overlays.
- Integration ladder: `dt = 0.01, 0.005, 0.0025`.
- Run all 128 tasks on calibration pairs for primary policy cells.
- Select the coarsest level whose comparison with the next finer level passes the checks below; preserve all refinement failures.
- For common-success regular rows, require actuator-path-cost relative change at most 2% in at least 95% of calibration rows and report the maximum. Zero-cost cases use an absolute `1e-8` rad check.
- Require endpoint-position difference at most `1e-3 * (L1 + L2)` and normalized RMS-error difference at most `1e-3` in at least 95% of common-success regular integration rows.
- No unexplained success/failure change is allowed on regular controls. Resolve boundary/rank-event changes with the finest step and retain their denominators.
- Node expansions need not converge: they remain solver/representation measurements.
- If no comparison passes, diagnose or extend the numerical ladder in a new recorded calibration version before production. Do not retune scientific tolerances to pass.

Measure wall/CPU time, peak RSS, output size, and throughput. Project the complete production/confirmation matrix including controls and verification. Use at most 50% of available RAM and the configured disk envelope. Inability to support one work unit is a resource blocker.

The 16-pair pilot uses the selected configuration to exercise counts, errors, resume, and analysis; exclude it from production/confirmation estimates. Intentionally interrupt and resume an isolated pilot output and verify identical complete records and digests. Never delete/recreate a real campaign root.

## 6. Estimands, coverage, and uncertainty

Keep neutral/application corpora, solver families, and policies separate. The primary contrast is four-bar minus span-matched gearbox. Identity is a reference, not another independent replicate.

For each pair, average task contrasts using frozen corpus weights. A conditional continuous mean uses only its defined paired rows and explicitly renormalizes the original weights by their remaining sum; retain that sum as the available task weight. A pair with zero defined weight has no conditional mean, rather than a zero effect. Estimate the mean among defined pairs within each stratum, then combine the four stratum means with equal weights. Each pair contributes once. Label this outcome-conditioned estimand precisely and retain unconditional statuses beside it.

| Primary quantity | Per-task contrast | Prospective 95% CI half-width target |
| --- | --- | --- |
| Planning actuator travel | `(L_U_fourbar - L_U_gearbox) / norm(required_q_upper - required_q_lower)` on common-success rows | `0.10` |
| Tracking error | `(RMS_X_fourbar - RMS_X_gearbox) / (L1 + L2)` on common-complete trajectories | `0.005` |
| Directional force | `log(capacity_fourbar / capacity_gearbox)` for finite strictly positive capacities | `0.10` |
| Flow convergence time | `(T_fourbar - T_gearbox) / T_max` on common-converged rows | `0.10` |
| Each task-success contrast | `success_fourbar - success_gearbox`, all attempted tasks in denominator | `0.05` |

Every conditional continuous comparison must appear beside unconditional status rates. Never fabricate finite force for unbounded rows, add an epsilon to enable a log ratio, hide timeouts, or treat the horizon as observed convergence time.

Record attempted cells, common-success counts, asymmetric/both failures, singular/near-singular status, invalid numerics, boundaries, and infrastructure failures. Every estimate reports available pair count and effective task weight.

Inferential coverage requires at least 24 production pairs per stratum with at least 75% of intended task weight available for that metric. Otherwise label it `coverage_limited` and retain descriptive results without broad inference. All frozen matrix cells still require an attempt/outcome. This criterion does not permit early stopping.

Compute 10,000 stratified bootstrap replicates by resampling whole mechanism pairs within strata, preserving all task rows and column outcomes together, including pairs whose conditional mean is undefined. Recompute denominators per replicate. Use percentile 95% intervals only when every stratum is defined in at least 99% of replicates; otherwise report `coverage_limited` and no primary CI. Disclose undefined replicate counts; do not silently filter them. These intervals are conditional on the finite task banks. Generalization to a new task distribution would require a separate crossed mechanism/task protocol.

Execute the fixed production sample regardless of intermediate sign or apparent significance. Assess `precision_met` / `precision_not_met` only at its completed size. A verified, fully executed study may be scientifically inconclusive.

Predeclare exploratory descriptors: gain variation, gain asymmetry, minimum/maximum gain, input/output spans. Do not search undeclared combinations for a preferred explanation.

## 7. Independent confirmation

Do not inspect the 32 heldout outcomes until the primary report, estimator code, descriptor models, and claim list are frozen.

1. Execute every frozen task and primary policy at production resolution with independent confirmation solver seeds.
2. Report the same contrasts/coverage without pooling heldout rows into the production CI.
3. Evaluate production-frozen descriptor predictions; report actual errors and direction consistency.
4. On the first two heldout IDs per stratum in allocation order, rerun every task at the next finer grid/timestep. Define an extra finer level before opening heldout outcomes if production already uses the finest default.
5. Label claims resolution-sensitive when observed discretization changes are comparable to their effects.

Do not select a favorable confirmation subset or refit a model and label the refitted result heldout validation.

## 8. Execution and resume

Precompute a matrix ledger keyed by campaign, pair, task, arm, column, policy, seed, and resolution. A cell is complete only when its typed outcome and required data pass verification. Infrastructure failure is a failed attempt, not a scientific outcome; retry once with unchanged inputs and retain both attempts.

Write per-pair shards temporarily, validate, then atomically finalize. Full numerical trajectories may use losslessly compressed chunks with schema, shape, dtype, time ordering, and digests in their JSON inventory. Do not use plot decimation as retained scientific data or omit failures to fit disk. Resume must verify config/bank/source/environment compatibility and prior shard digests. Schedule only incomplete cells; never overwrite completed shards. A semantic source change starts a new versioned attempt. Analysis corrections can consume old raw rows with explicit provenance.

Update progress after each pair and at most every 15 minutes during long jobs. At a resource limit, safely checkpoint exact remaining IDs and mark execution incomplete. Continue independent reports/checks where useful, but missing mandatory evidence prevents V4.7/V4.8 completion.

## 9. Work packages

| ID | Deliverable | Internal acceptance |
| --- | --- | --- |
| V4-700 | Schema, estimands, seeds, matrix, provenance | Resolved design frozen; source/task locks verified |
| V4-701 | Generator, mounts, certificates, allocation, bank lock | 256 unique candidates; disjoint 8/16/128/32 allocations; proposal reasons retained; no outcome selection |
| V4-702 | Numerical/resource calibration | Refinement checks pass; full cost forecast and resource settings recorded |
| V4-703 | Pilot, shards, interruption/resume, counts | Full 16-pair pilot; no duplicate/lost cells; deterministic replay |
| V4-704 | Fixed-size production | All 128 pairs and required cells have valid outcomes; infrastructure gaps remain explicit |
| V4-705 | Paired analysis, uncertainty, coverage | Analytic/null controls; no pseudoreplication; denominators/precision visible |
| V4-706 | Heldout confirmation/refinement | All 32 heldout pairs and fixed refinement subset; no reselection |
| V4-707 | Descriptor/effect and tradeoff views | Common definitions/scales; separate corpora; no universal leaderboard |
| V4-708 | Independent artifact/statistical audit | Missing/duplicate/swapped/corrupt mutations rejected; summaries/CIs independently checked |
| V4-709 | Retention, readout, transition | Complete ledger and identities; regression result; limits stated; begin V4.8 automatically |

## 10. Required outputs and disposition

Retain config/environment/capabilities, bank/proposals/allocation, task lock, calibration/resource decisions, pilot audit, production/confirmation shards and inventories, failures/attempts, precision/coverage tables, descriptors, refinement, independent verification, portable HTML/static figures, and scientific readout.

Define expected inventory before production. Reuse common preflight to reject frozen trees and descendants, occupied roots, and symlink escapes. Delete/recreate is confined to explicit isolated test roots.

- `internally_complete`: all V4.7 execution/integrity/numerical gates pass; positive, null, mixed, or precision-limited findings are reported faithfully; advance automatically to V4.8. The mission reaches `ready_for_review` only after V4.8 closes.
- `incomplete_execution`: population, confirmation, verification, or numerical work remains; retain exact resume command and remaining cells.
- `blocked`: model/contract/environment issue prevents execution; retain the concrete failure and independent work completed.

None of these statuses means owner acceptance. A CI containing zero is not an implementation failure. A missing population matrix is not an inconclusive completed study.
