# Sprint V4.6 — Frozen application tasks and integrated four-column study

- **Status:** authorized for automatic execution after V4.5; not implemented or accepted by this planning package.
- **Authority:** owner's 2026-12-08 completion-through-V4.8 instruction; [completion package](../../codex/V4_8_COMPLETION/README.md).
- **Work packages:** V4-600–V4-609.
- **Dependencies:** completed internal V4.4 and V4.5 gates; frozen corrected geometry, force evidence, and planning contracts.
- **Fresh output family:** `results/v4_review/v4_6_integrated_application_study/`.
- **Separate smoke root:** `results/v4_review/v4_6_integrated_application_smoke/`; its completed evidence stays separate from the full study.
- **Next stage:** V4.7 automatically after bank and integrated-study gates pass.

## Question and deliverable

Connect planning, velocity/tracking, static force, and continuous flow to the same declared application tasks. Produce a frozen physical task bank, a joined trial schema, consistent per-column adapters, a reproducible integrated report, and a reusable evaluator for V4.7 populations.

The task corpus must be created from physical geometry and prospective application choices before comparative outcomes are observed. It is not a collection of successful tasks selected from the previous atlases. The application below is an abstract planar reaching/work-region example; it is not a biological or hardware validation.

## V4-600: freeze the prospective contract

Create a new task-authoring config, task-bank JSON, and evaluation config under `configs/v4/`. Preserve every existing frozen config and bank. Use distinct schema versions, code revision, canonical JSON hashes, random-generator identity, and a complete candidate/rejection ledger.

The defaults below make unattended execution concrete. Before the bank is frozen, code may resolve a mathematically invalid default using analytical/geometry-only evidence and record the exact change. After freeze, do not move the work region, change task counts or directions, replace failed tasks, or tune controller/planner settings based on favorable comparative outcomes.

Freeze the authored physical task bank at V4-601 before any per-mechanism
evaluation, including numerical calibration. Calibration may choose numerical
resolution using the declared ladder; it may not change bank membership,
physical targets, directions, weights, or reference timing. Freeze the final
evaluation config after calibration and before comparative production.

### One fixed physical domain

Use the existing `common_mounted_q_box` construction from the frozen 17-case registry. Define `required_q_domain = B` by applying a 10% inset on each side of that intersection. Serialize the exact numerical bounds and their source identity; do not reconstruct them from a newly synthesized population or from rounded labels.

All 17 cases and all later population mechanisms must declare whether their certified mounted branches contain the **entire closed B**. A mechanism that does not contain B is geometry-ineligible for this common-domain study. Preserve it in the mechanism proposal/rejection ledger; do not shrink B until it fits.

For this integrated experiment, B is also the common permitted Q domain for all arms, even when one arm's certificate permits a larger domain. Its own certificate remains a separate validity condition. This isolates the metric/controller effect within a shared physical domain. Record common-domain exits separately from certificate failures. Historical studies with larger case-specific domains remain unchanged and cannot be pooled without their domain label.

### Neutral bank: 64 tasks

Use NumPy `Generator(PCG64(46601))`. For each proposal draw four uniform variates in `[0,1)` and map the first two to `q_start` in B and the next two to `q_goal` in B. Reject only when `norm(q_goal-q_start) < 0.05` radians or the physical FK/state is invalid. Record proposal indices and reasons. Stop after 64 accepted tasks; a 100,000-proposal cap is a typed authoring failure, not permission to relax the predicate.

This is uniform sampling in **Q**, not uniform sampling in Cartesian area. Serialize `sampling_measure = uniform_common_q_product`. Physical singularities, large inverse demand, and adverse planner/controller outcomes are not task-authoring rejection rules.

Assign stable IDs `neutral_000` through `neutral_063`. For index `i`, assign:

- force/instantaneous velocity direction `d_i = (cos(2*pi*(i mod 8)/8), sin(2*pi*(i mod 8)/8))`;
- tracking path IDs cycling through `axis_x`, `axis_y`, `diagonal`, `circle_ccw` in that order;
- equal task weight `1/64` within the neutral bank.

### Application bank: 64 tasks

Use an independent `Generator(PCG64(46602))`. Draw `q_start` uniformly in B. Draw `q_goal` uniformly in the subrectangle whose per-axis normalized coordinates within B lie in `[0.60,0.90]`. Apply the same 0.05-radian displacement rejection predicate and proposal cap.

This prospectively emphasizes a particular physical work region. Assign IDs `application_000` through `application_063`, direction `d = +Y`, tracking path `axis_y`, and equal weights `1/64` within this bank. These are application choices, not claims that this region or direction favors a particular transmission.

Do not average the two banks into an undeclared universal score. Report them separately. A later application variant must carry its own bank ID and weights.

### Physical task record

Every bank row stores `task_id`, `bank_id`, proposal index, `q_start`, `x_start=f(q_start)`, `q_goal`, `x_goal=f(q_goal)`, B, direction, path ID, task weight, normalized time/length convention, and authoring/config/source digests. The robot has the inherited link lengths.

The primary reaching task uses the existing exact-output goal at `q_goal`, with its Cartesian position recorded. This fixes the terminal physical state across all arms and separates transport cost from terminal capability. It does not make a new goal-set selection claim. A Cartesian-disk supplementary comparison may reuse the existing represented-goal contract under a separate task-class/config ID; it cannot silently replace this primary exact-goal bank.

Keep application witness states independent of a planner's chosen/achieved terminal state. If a supplementary planner goal region is used, store terminal capability at both the common witness and each actual reached terminal, labeled separately.

## Four-column execution contract

Each of the 128 tasks is attempted on the same 17 cases and three arms. Thus the primary joined table has `128 × 17 × 3 = 6,528` arm/task envelopes. Each envelope contains all four column statuses and pointers; policy-level child rows can increase the record count. Missing outputs are not scientific failures and must be regenerated or flagged as incomplete.

### A — planning

Reuse V3 physical-state, exact-output-goal, local-motion, objective, and planner contracts. Primary solvers are Dijkstra and A* on a common Q grid within B with actuator-travel objective, plus direct interpolation as a feasibility/cost reference. Use the accepted grid/local-connection implementation, initially `n=33`, with exact start/goal attachment and declared connectivity, edge parameterization, and edge-cost quadrature. No nearest-grid endpoint may silently replace a bank state.

After task-bank freeze and before production-config freeze, run the deterministic calibration subset defined below at `n=33` and `n=65`, and refine edge integration separately. Freeze the lowest setting satisfying declared physical-path and actuator-cost numerical tolerances; report grid dependence if no setting passes. At every supported heuristic/objective setting, A* and Dijkstra must agree on the represented optimum within the objective's numerical tolerance. This is a graph optimum, not a proof of a continuous-space optimum.

The calibration subset is the first four task IDs from each bank, chosen before outcomes, across the three canonical cases whose sorted IDs occupy positions first, middle, last. Use all arms. Require relative actuator-cost change <=1% on finite nonzero paired optima, absolute cost change <=1e-8 at zero, and stable feasibility except explicitly classified discretization effects. If calibration fails, try `n=129` once. Retain all calibration evidence; a persistent resolution effect is a numerical limitation requiring a restricted claim, not an invisible sample exclusion.

When actual bindings are available, run the existing external OMPL portfolio on a declared fixed demonstration subset (first eight tasks of each bank, canonical first/middle/last cases, inherited accepted portfolio policy/config). Keep stochastic seeds and each family's metrics separate. This is a supplementary planner-policy comparison, not a required primary endpoint. Record `capability_not_available` when supported bindings cannot be installed in the available environment; continue the complete required native four-column matrix and make no new OMPL claim. Preserve V4.2C as historical context. Never fabricate a run or implement a native substitute under the OMPL name. Freeze capability availability and the secondary matrix decision before comparative execution, never based on its results.

### B — velocity and tracking

Evaluate intrinsic directional velocity, isotropic speed, and inverse demand at the **common q_goal**. Use direction `d_i` for the instantaneous requested Cartesian velocity and preserve raw demand.

Tracking starts at `q_goal`, representing a local work motion after reaching the region. Reuse the implemented V4.4 task helpers and runner, with common physical references anchored to the identity-on-shared-Q arm. Primary parameters are:

- DLS damping `0.05`, proportional gain `5`, identity actuator weight;
- unit normalized actuator-rate box and `uniform_scale` command policy;
- reference speed `0.25 × identity isotropic speed at q_goal`, held identical across arms;
- duration `1`, base timestep `0.01`, refinement policy inherited from the validated runner;
- path ID from the bank; the circle uses the V4-406 start-continuous convention.

The factor 0.25 is a prospective application speed, serialized in this new contract. It does not alter the frozen V4.4 factor-1 study. A nonpositive/undefined identity scale gives a shared typed ineligibility record, not a replacement task. Trajectories that exit B or fail under a particular arm remain outcomes. Do not redefine the reference speed from the minimum capability of the tested arms.

### C — force

At common `q_goal`, evaluate the existing gravity-free force model for unit normalized actuator effort, the bank direction, and a unit requested force in that direction. Report directional capacity, required actuator effort/utilization, rank and finite/unbounded status. Preserve typed unbounded/undefined values; do not insert a large finite sentinel or pool them into ordinary means.

Force evaluation is a capability diagnostic, not a new force-aware planner or controller. Do not change the reached path objective to improve the force metric.

### D — flow

From `q_start`, target `x_goal` using the V4.5 Cartesian quadratic potential. Primary policy is `u_euclidean`, with `k=1`, `W_u=I`, no rate scaling, horizon 20, and the validated flow timestep (prospective default 0.01). The Q baseline and covariant Q-control policies remain required control rows. Use B as the shared integration boundary and preserve the original V4.5 success/failure rules.

Policy equivalences may be used to cache a common Q baseline across arms only after an independent equality/control test, with the cache's physical-state/config key and provenance recorded. Do not copy an arm-specific U trajectory or rate history into another arm.

The large V4.4 damping/rate sweeps and V4.5 numerical controls remain in their deterministic packages. Do not multiply every population task by every exploratory policy; the primary policies above are fixed for V4.7 inference.

## Joined metrics and denominators

Use stable keys `(bank_digest, task_id, case_or_pair_id, arm_id, column_id, policy_id, config_digest)`. Include raw common physical task inputs in every child record or an immutable validated reference. Validate arm names explicitly; do not silently join historical `gearbox` and current `span_matched_gearbox` without a documented adapter.

Required outcomes include:

- planning success, U/Q/X path lengths, optimum/reference identity, selected goal, and family-specific effort;
- tracking RMS/peak physical error, peak raw rate demand and commanded utilization, residuals, continuity, and boundary/failure status;
- force capacity and unit-force effort, including rank and finite/unbounded statuses;
- flow terminal error, success/stall/timeout, time, U/Q/X path length, normalized rate demand, and numerical-validity status.

Report attempted counts, eligibility, per-arm success, paired success, discordant success, and numerical invalidity separately. For finite paired performance metrics, expose the exact denominator and also show the full attempt success table. Never convert a failed trial into zero cost or silently drop it from a mechanism ranking.

Report pairwise differences and ratios only where mathematically defined, with explicit zero/negative/nonfinite handling. A multicolumn scalar score is outside the primary contract. Use side-by-side metrics and Pareto/tradeoff views; any optional weighted score must have weights and normalization frozen before results.

The 17 canonical cases are deterministic controls. Their repeated grid points, controller timesteps, and 128 tasks are not 17×128 independent mechanism draws. Population uncertainty belongs to V4.7.

## Records, viewers, and acceptance

Create a pure bank authoring/validation API, reusable four-column evaluator, CLI, join/summary builder, and independent verifier. Reuse existing mathematical kernels. Do not put the implementation only in notebooks or HTML.

Required artifacts are the frozen authoring contract and bank; geometry-only preflight matrix; complete run inventory and failures; per-column raw records; joined table; numerical calibration; environment/capability report; report/figures/inspector; and clean source/evidence identities. Guard the entire new output family using the common preflight and protect every predecessor tree and descendant.

The viewer must make bank, task, case/pair, arm, and policy selectable; show all three arms at the same physical witness; connect a planning trajectory to velocity/force/flow diagnostics; expose true-scale and separately normalized views; and preserve failures. Shared color/length scales must be computed from the declared eligible comparison set, not independently per arm. Every visible cell and summary must agree with canonical records and exact source joins.

Independent mutation tests must reject a changed task direction, arm-specific reference path, altered target or bank hash, copied wrong-case capability, omitted failed run, duplicate join key, false source/config hash, nonfinite value smuggled through JSON, and a stale or fabricated viewer payload. Add a small end-to-end fixture with known cross-column results and at least one asymmetric failure. Test deterministic bank regeneration and no dependence on solver outputs.

## Work packages and automatic gates

| ID | Deliverable | Gate |
| --- | --- | --- |
| V4-600 | Authoring/evaluation contracts and declared defaults | Common domain, populations, policies, units, IDs, seeds, and parameter choices are explicit. |
| V4-601 | Neutral/application authoring and geometry-only preflight | 64+64 frozen tasks, exact common Q/X, complete candidate ledger, deterministic hashes, no outcome input. |
| V4-602 | Cross-column schemas and adapters | Independent source/identity validation; all four column records; typed failure/ineligibility. |
| V4-603 | Deterministic controls and numerical calibration | Analytic joins, A*/Dijkstra agreement, resolution/refinement, cache equivalence; freeze source/config/bank before comparative production. |
| V4-604 | Small integrated smoke | All four columns on declared subset, three arms, complete attempt inventory and verifier. |
| V4-605 | Full 17-case integrated run | All 6,528 arm/task envelopes and required native child policies attempted; failures preserved; supplementary OMPL capability/disposition truthfully recorded. |
| V4-606 | Summaries, paired denominators, tradeoffs | No mixed task regimes, universal score, or pseudoreplication; exact support for each comparison. |
| V4-607 | Integrated report and linked inspection | Canonical payload binding, common scales, source/trajectory/witness distinctions, observed interaction checks. |
| V4-608 | Independent package and scientific review | Mutation tests and regression gates; no hidden numerical invalidity or skipped required capabilities. |
| V4-609 | Retention and population handoff | Bank/evaluator/config hashes frozen; bounded readout with limitations; continue directly to V4.7. |

V4.7 consumes the same frozen physical bank and primary policies. A new mechanism proposal may be rejected before outcomes for failure to contain B or failure of the existing certification rules, with reasons retained. Once admitted, its path/rank/controller failures are outcomes, not reasons to resample a more favorable mechanism or task. V4.6 completion establishes an integrated deterministic study, not broad mechanism-population conclusions.
