# Codex implementation plan · 2R load and energy paths → planar 3R → games

**Prepared 16 December 2026 for [Function Generators in Open Chains](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/tree/b7e2f1259d74073430f704b3cba37dbe85c5448b)**
Companions are `Planar_Transmission_Roadmap.md`, `proposal.json` and `Launch_Codex.md`. This is a proposed implementation sequence. The current repository mission ends at V4.8. This document records no new spending, production run, change of branch, publication or acceptance.

## Delivery order

| Work | Deliverable | Exit test |
|---|---|---|
| P00 | Independent mission, frozen inputs, budget estimate, predecessor audit | Existing evidence is immutable. Explicit scope and state are recorded. |
| P01 | Force atlas and conservation tests | Reproduce archived counts. Independently test full-span and cropped identities. |
| P02 | Replay travel paths | Exact endpoints, terminal force and integrated travel reconcile. Same-path cross-evaluation is available. |
| P03 | Load planner and load–travel frontier | Two independent graph algorithms agree. Endpoint and interior bottlenecks are visible. |
| P04 | Loss planner and timing sensitivity | Signed work, losses, constraints and time pass analytic and numerical checks. |
| P05 | 2R review | Report paired results, coverage, model dependence and unresolved questions. Preserve V4.7 status. |
| P06 | Reconcile 3R, measure posture choice | The 2R reduction, nested goal sets, rank and force tests pass. |
| P07 | Native and OMPL comparisons | Fair represented goals, valid budgets and independent route replay. |
| P08 | Timed dynamics and four game protocols | Validate the required physics and controls before comparing scores. |

**First review unit.** P00–P03 on a fresh branch, including deterministic fixtures, the read-only atlas, travel replay and a bounded force-planning smoke. P04 can be developed against fixtures in parallel. Keep large runs behind measured resource limits. P06 onward is a subsequent scope. A result favoring either mechanism, or no difference, is valid.

## P00 · Preserve the current experiment

1. Resolve the actual checkout and compare against `b7e2f1259d74073430f704b3cba37dbe85c5448b`. Read `AGENTS.md`, `docs/software/planning/ACTIVE_SPRINT.md`, current V4.8 mission, progress, runbook, accepted ADRs 027–029 and 031, and the V4.6–V4.8 sprints. Record intervening changes and any missing evidence. Never reset the working tree.
2. On explicit adoption, create a separate local branch such as `codex/planar-load-paths`. Record the new mission and only the activated work in a dated planning entry. Reconcile the existing scope restrictions explicitly, leaving prior resource decisions, approvals, active-run protections and historical missions intact. Do not restart V4.7, borrow its budget, run held-out outcomes or mark it complete. The [last profile](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/docs/software/planning/codex/V4_8_CONTINUATION/APPROVED_PROFILE_RESULT.md) left 15,360 fine calibration cells outstanding.
3. Add versioned protocols to `configs/planar_paths/`, tests to `tests/planar_paths/` and a fresh guarded sibling root `results/planar_paths/<study_id>/<run_id>/`. Extend `audits/v4_production_guard.py` or reuse the same checks for ancestors, descendants, occupied outputs, symlinks and clean source. Validate everything before writing. Resume only missing verified work with identical inputs. Record source, environment, workers, hashes, cost and storage separately from evidence commits.
4. Freeze a prospective manifest with exact cases, arms, tasks, directions, domains, policies, model constants, graph and time ladders, exclusions, numerical tests, example rules, resource caps, seeds and source digests. Resolve `proposal.json` into validated config. Values here are proposed defaults. Record changes before looking at new route outcomes. This is a follow-up to viewed data. Reserve new mechanisms or tasks for independent validation.

### Existing code to use

Paths below are relative to `src/inequality_mechanisms/`. Confirm signatures against the launch revision. Add adapters around public APIs and factor a tested helper when needed. Keep historical defaults and serialized identities stable.

| Need | Existing entry points |
|---|---|
| Mounted arms and domain | `experiments/span_cases.py::realize_mounted_span_case`, `experiments/v4/span_controlled_atlas.py::arms_for_realized`, `experiments/v4/integrated_task_bank.py::load_integrated_task_bank` |
| Geometry and statics | `experiments/v4/integrated_motion.py::snapshot_at_shared_q` and `terminal_force`, `metrics/static_wrench.py::static_wrench_from_snapshot`, `transmission_geometry/` |
| Path capture | `experiments/v4/integrated_transport.py::iter_hydrated_envelopes`, `experiments/v4/integrated_planning.py::build_integrated_planning_lattice` and `solve_integrated_planning` |
| Motion and graph | `core/local_motion.py`, `adapters/lattice_edge_cost.py`, `graphs/paired_edge_admission.py`, `graphs/query_overlay.py`, `search/graph_solver.py` |
| 3R and OMPL | `kinematics/planar_3r.py`, `kinematics/planar_3r_goals.py`, `adapters/planar_3r_robot.py`, `benchmarks/free_space_bank_3r.py`, `adapters/ompl/session.py`, `experiments/v4/integrated_ompl.py` |

**New components to implement.** Put independent metric code in `metrics/path_force.py` and `metrics/quasistatic_losses.py`, search in `search/widest.py` and `search/timed_paths.py`, study orchestration in `experiments/planar_paths/`, and independent readback in `audits/planar_paths.py`. Keep analysis, rendering and CLI wiring outside the kernels. Introduce separate schemas for kinematics, slow loaded transfer and full dynamics. Preserve ADR-028's rejection of added physics in the historical kernel.

### Matrix and resource strategy

- Smoke uses first, middle and last sorted case IDs and tasks 000 and 001 in each bank. Calibration uses those cases and IDs 000–003 in each bank. These are software and resolution checks. Keep numerical choices independent of the sign of the differences.
- Deterministic scope targets 17 cases × 128 tasks × 3 arms × 2 domains = **13,056 arm–task–domain combinations** before policies, replay and refinement. Record 39,168 primary route attempts for three policies if fully executed. References, matched-feasibility reruns and sensitivities have their own counts. The two banks are separate, as are B and the full paired domain.
- Preserve exact endpoints and world direction from `configs/v4/integrated_task_bank_v1.json`. Primary comparison uses the historical B. The paired expansion uses both arms' common certified mounted range per case, clipped only by a shared validity rule with recorded reasons. The identity control covers the same physical range. If the domain misses the full span, use the cropped integral target. For routing, **embed B's graph unchanged** and extend outward at no coarser physical spacing, with seam connectors. A new coarser grid over a wider interval would confound the question.
- Precompute branch lifts and geometry per case, arm and grid. Cache per-direction scalar demands and directed edge quadrature, including connector overlays keyed by task. Use compact arrays, stream immutable shards and store ordered vertices plus enough information to regenerate dense traces. Measure cold setup, per-direction setup, queries, verification, retries, retained and temporary bytes, memory and CPU on smoke and calibration. Reserve independent replay before production. Record a reduced study separately if a full run is unaffordable.

## P01 · Force redistribution

**Historical readback.** Reproduce the package's `readback/atlas_readback.py` from the pinned V4.3B manifest and all 17 gzip archives under `results/v4_review/v4_3_intrinsic_static_wrench_followup/`. Join by case, grid index, physical sample identity, coordinates and arm. Validate the geometric ray formula independently for regular pairs against stored values. Preserve all other statuses and their denominators. Expected 18,513 paired cells, 17,952 regular, 561 outside the regular comparison. For +Y, reproduce 4,053 higher overall, 472 of 5,682 regular inside B, and 3,581 of 12,270 outside. Threshold for the illustrative count is ratio > 1 + 1e−10.

**New quadrature.** For each mounted pair, record certified Q bounds and actual U preimages. Full-span and B are independent integrations. Compute polygon area from ordered vertices and verify against $4/|\det(JG)|$ at regular points. For integration use $4/|\det G|$ on Q, also evaluate via polygon area times $|\det J|$ away from singularities. Compare the integral to the independent input-rectangle area times four. For the uniform-Q mean of the pointwise area ratio, the target on a rectangle D is $|g_4^{-1}(D)|/|g_g^{-1}(D)|$. Test equality to one only when that target equals one. Do not multiply an infinite force by zero or replace singular sets by zero area.

Use tensor Gauss quadrature with orders 16, 32, 64, 128 and boundary subdivision if necessary. Proposed tolerance is 1e−6 relative for integrated analytic controls, including the highest two accepted estimates. Test a non-affine separable fixture, its reflected branch, a clipped rectangle with unequal input volumes, equality under duplicate affine arms and sign symmetry $C(d)=C(-d)$. Keep near-singular diagnostics and measured omissions.

**Spatial report.** Separate uniform Q, uniform X with IK multiplicity, unique-X sampling and the two task banks. A Cartesian cell is represented once in unique-X reporting. Enumerate elbows, count valid branches, report each branch, best admissible capacity and missingness. Where comparisons choose different elbows, record both. Use equivalent physical area weights and refine Cartesian bins. Cross the two goal distributions with the same eight directions and +Y separately. Preserve geometric means of finite positive ratios, counts over and under one, equal-case summaries, isotropic radius and unit-demand feasibility. Color ratios around one with identical scales across arms. The primary map has no rendered clipping of quantitative values without a labeled alternative.

## P02 · Travel and path replay

1. Inspect `configs/v4/integrated_evaluation_v1.json` and the V4.6 manifest. Read the retained ordered travel trajectories and their exact attachments. The reference is the 129 grid, 32 edge samples, `resolution_limited`. Use the recorded common graph and output-linear connectors. Do not rebuild a route from an image, interpolate only its endpoints or infer a point from another mechanism's nearest node. If an archive is absent, flag missing provenance. A regenerated route has a separate ID.
2. Recover q, branch and edge parameters at every sample. Inverse-lift the **same physical curve** under each arm. Confirm FK and actuator round trip, boundaries and world direction. Evaluate $L_U,L_Q,L_X$, duration under each declared timing law, static $C_s,C_g,C_{min}$, first weakest point, active actuator, worst demand, arc-weighted 5th percentile and fraction below each registered load. Zero-length tasks get point metrics and undefined arc fractions. Compare terminal values with the original force rows.
3. Run both direct references. The output-linear control fixes q motion. The input-linear control gives the actuator chord on a certified convex feasible U box. Compare graph excess over that chord. Pair A* and Dijkstra by objective, allow tied route differences and carry both replay results when they differ.
4. For origin arm $a$ and evaluating arm $b$, save $M_b(P_a)$ for every policy. Report within-arm rerouting gain, the transmission contrast on a common path, and the comparison after both optimize. Recheck motor and branch feasibility on every foreign route. A failed cross-replay remains in the table.

**Exit.** Reproduce original travel and terminal summary operands at their historical precision, including counts. Validate virtual power on randomized regular states. A direct route changing terminal capacity for fixed arm, q and direction is a failing test.

## P03 · Maximize sustained load

For each edge, including exact attachments, evaluate unit-force demand $h(s)=\|A(q(s))^Td\|_\infty$. Lower is stronger. Its maximum over an edge is the cost $w_e$. The route bottleneck demand is the maximum of its edge costs and endpoint demands. Invert only for display. This avoids numerical rewards for very large ideal capacities.

```text
best[start] = demand(start)
best[others] = infinity
pop the lowest current demand label
relax each directed edge by candidate = max(best[parent], edge_peak)
retain the smaller label and a deterministic predecessor
H = best[goal]
if unreachable, emit a typed failure
on the subgraph where edge_peak <= H, minimize integrated actuator travel
independently replay the winning route and its endpoints
```

Use two passes. A single lexicographic label can prune a shorter partial route that later ties at a common bottleneck. Verify the first pass by reachability over sorted edge thresholds and the second by ordinary shortest path. Include a merge-then-bottleneck fixture, an endpoint ceiling, disconnected islands, an off-midpoint dip, exact ties and a one-node path. Handle a zero projection using the repository's directional classification. Never substitute giant finite capacities. Keep invalid or uncertain edges separately visible.

For a frontier, remove edges exceeding the allowed demand for each positive external load and minimize travel again. Include the unconstrained point, loads 0.25, 0.5, 0.75 and 1, and each route's limiting load. A threshold is arm independent for physical comparisons. Trace a complete discrete frontier on small graphs. Check monotone nondecreasing travel as load rises. On a nested graph expansion, optimal load cannot fall and shortest travel cannot rise. Verify endpoint ceilings, measure actual improvement and travel penalty, and record which outcomes are tied, better, worse or infeasible. Report both absolute capacity and ratio. Maximizing an arm-to-arm ratio could favor a location where both arms are weak.

**Continuous validity.** Sample endpoints, interior points, extrema candidates and both sides of actuator switches. Refine edges independently from grid size. Use interval or proven derivative bounds to certify the maximum where possible. For an ambiguous threshold refine or return unresolved. A sampled maximum alone supports only a sampled claim. Repeat on a denser independent mesh. Preserve typed singularity and avoid claiming a physical load rating from an ideal singular posture.

## P04 · Modeled energy pathway

### Primary slow-transfer model

Adopt a separate dimensionless motor-loss model. For each oriented output-linear edge parameterized by $s\in[0,1]$, use $T_e=\|\Delta q\|_2/v_Q$, $\dot u=G^{-1}\Delta q/T_e$ and $F=F_0d$ with F the robot's applied force. Use $\tau_M=A^TF+b\dot u$. Set $v_Q=0.10$, $F_0=0.25$, $\alpha_i=1$, $b_i=0.05$ and independent normalized motor effort and rate limits of 1 as **proposed synthetic defaults**. Keep the sign of each component. No implied watts or joules. Reject zero-duration nonzero displacements. Deduplicate identical positions and type zero-motion tasks.

Compute directed edge integrals with positive quadrature weights.

$$
E_{Cu}=\int\sum_i\alpha_i\tau_{M,i}^2dt,\qquad
E_{drag}=\int\sum_i b_i\dot u_i^2dt,\qquad E=E_{Cu}+E_{drag}.
$$

Check the independent power balance $\int\tau_M^T\dot u\,dt=F^T\Delta x+E_{drag}$. Do not add external work or drag twice. The model omits link inertia, gravity, braking transients, thermal evolution and drive losses. Corners are quasi-static. A geometric route cannot establish a launch claim.

- Solve the nonnegative directed loss objective with Dijkstra or A* with zero heuristic. The historical travel heuristic is invalid without a proven energy lower bound. Enforce rate and motor effort throughout edges. Keep the unconstrained travel and load optima. Also re-solve travel and bottleneck on the identical feasible graph used for energy. Record any route made infeasible by load or rate. Only compare optimality on common feasible sets.
- At matched feed a longer route takes longer. Report time explicitly. Run a **common-duration sensitivity** with a layered graph $(v,k)$ on the bounded diagnostic subset. Set $T_{task}=1.5\|q_g-q_s\|/v_Q$ from shared endpoints. Permit directed edges of integer tick duration and charged waits, exact final time, identical start and goal, same load and limits. Evaluate $\dot u$ with each candidate duration. Use forward dynamic programming over time. Include every admissible positive duration on tiny graphs as an oracle. Store move and wait time, compare with a no-wait sensitivity and report budget exhaustion separately. The timed result is optimal only for its time and motion discretization.
- Prespecify sensitivities for load 0, 0.25 and 0.5, drag 0 and 0.05, plus doubled feed on the diagnostic subset. Change one setting at a time. With zero load and drag, cost vanishes. With constant load and ideal actuation, signed work telescopes on every route. With matched affine arms, every modeled term must agree. Reverse direction to expose sign errors. Verify a constant-gain edge against independent quadrature.

**Torque then speed.** Save per-axis gain, torque capacity, required torque, velocity, shaft power, tip speed and available speed along the task direction. Separate those from the actual speed chosen by a timing rule. Compare early and late thirds by elapsed time, including reversed tasks and fixed-ratio controls. Register this as exploratory. Never encode an early torque bonus or late speed bonus into E.

## P05 · Numerical acceptance and delivery

- Preserve the historical resolution label. New graph ladder 33 → 65 → 129, edge samples 16 → 32 → 64, timed diagnostic 32 → 64 → 128 ticks with spatial refinement. Refine one error source at a time. Compare any-angle or direct controls to expose persistent lattice orientation bias. A stable grid optimum alone cannot establish continuous path optimality.
- Proposed targets for new results are the same feasibility classification, no unexplained status flip, ≤2% relative change for at least 95% of common finite nonzero values **per objective and domain** across adjacent levels, absolute 1e−8 at zero. Publish worst cases, tail counts, numerical exclusions and all denominator changes. For unresolved objectives restrict claims to the represented discrete experiment. Never relax inherited rank or evidence tolerances.
- Store one row per attempt including run and parent IDs, case, bank, task, source and evaluating arms, domain, goal, solver, seed, graph, edge and time resolution, objective, constraints, status, reason, and hashes. Use separate trajectory, metrics, frontier, resource and verification tables. Retain endpoint, worst point, time, travel, effort, loss terms, feasibility, computation and predecessor links. No silent row removal.
- Report case summaries and full paired differences per bank. Include all four paired feasibility cells, attempted and finite counts. The 17 cases are selected and reuse axes. Do not bootstrap cells or claim population significance. Keep deterministic report, calibration, demos, timed sensitivity and later confirmation separate.
- Render one synchronized U/Q/X comparison per task, capacity and load traces, effort, speed, loss and failure masks. Select first sorted task, first endpoint-limited task, smallest absolute gain and largest adverse paired contrast per bank by declared metric and tie by ID. Show absent categories. Report an example at the 145°/145° case as explicitly exploratory.
- Generate a new review README, manifest, arithmetic readback, limitations, source/evidence commits, test and resource logs, reproducible CLI and issue list. Report code completion separately from evidence. P06 may use a reviewed deterministic chapter while the older population remains deferred, with that scope decision documented.

## P06 · Reconcile 3R before scaling

1. Review [V3.7's residual work](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/docs/software/planning/sprints/v3/SPRINT_V3_7_3R_PLANAR_FREE_SPACE.md). Audit all 504 provisional rows including invalid outcomes. Reuse `configs/v3/free_space_planar3r_v1.json` as provenance. Migrate to current mounted, endpoint, accounting and replay contracts with fresh output. Lock the third joint and collapse the terminal link into the second for a 2R reduction with matched effective lengths.
2. Freeze a small reachable 3R bank with common exact starts and nested goals. For paired position and pose trials derive both targets from the same witness and include the witness in each finite candidate list. Use a common orientation phase and K = 8, 16, 32, 64 with all valid elbow solutions, wrapped angle residuals, stable deduplication and deterministic goal IDs. Record rejected lifts and ordered goal hashes. Distinguish exact XY and pose from tolerance regions. Verify the finite-set direct U reference is nonincreasing with K for nested free-space sets. Report convergence of capacity as well as travel.
3. Test duplicate affine, J1-only, J2-only, J3-only and all-joint nonlinear arms, each with matched controls. For position, use the 2 × 3 composite map and intersect six effort half-planes for a zero-moment tip force. Independently check ray capacity by a linear program. Test full rank, nearly parallel strips, singular directions and the correct 2 × 3 velocity null space. Never invert a rectangular map as a square one. A full-pose control still uses planar force with zero applied moment unless a new wrench model is declared.
4. Enumerate best force at the terminal point, travel-selected force, least travel at a required terminal load, and sustained-load optimum. Record chosen orientation, elbow, active actuator, frontier and feasibility. Compare identical endpoint transport, postural choice and algorithmic suboptimality separately.

## P07 · Planners

Start in free space, then add a fixed bank of link-aware obstacle scenes with known feasible and blocked controls. Hold obstacle geometry, link radii, scene, start, goal list and validation fidelity constant. Check interpolation continuously or with conservative swept bounds. Distinguish no solution within budget from proven infeasibility.

| Group | Role | Implementation guard |
|---|---|---|
| Direct U, direct Q, tiny native graph | Reference and falsification | Exact finite-goal chord only in free convex U with valid straight connectors |
| Native and real OMPL PRM, RRTConnect | Roadmap and first-feasible behavior | Keep roadmap setup, query and reuse costs separate. Log sequential goal workarounds. |
| OMPL RRT* and BIT* | Travel quality versus time | Track incumbents, exact status and first solution at common budgets |
| FMT and KPIECE-U/Q/X | Fixed-sample and exploration sensitivities | Freeze sample budgets or normalized projections. Report family-specific counters. |

The current `assert_ompl_problem_supported` requires `InputLinearMotion` and `ActuatorTravelObjective`. Preserve that contract. First replay returned physical trajectories for force and loss. Next implement an independently validated load-threshold motion validator over the actual U interpolant. Sweep load for constrained travel. A failure at a finite budget cannot certify a bottleneck optimum. Keep timed losses in the native solver unless a separately tested adapter implements the same time and state semantics. [ADR-031](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/b7e2f1259d74073430f704b3cba37dbe85c5448b/docs/software/architecture/adr/ADR-031-ompl-planner-geometry-contract.md) · [OMPL objective interfaces](https://ompl.kavrakilab.org/core/optimizationObjectivesTutorial.html)

Proposed engineering probe uses three tasks per task class and three paired seeds. Calibrate before freezing a larger matrix. Use isolated workers, record binding version and capabilities, fixed seed list, goal order, U measure, distance, projection, objective, motion checks, simplification and budget. Retain exact, approximate, invalid, timeout and unavailable outcomes. Record time-to-first, incumbent gap, valid motion checks, samples, memory and setup. Never equate expansions with OMPL samples. Confirm planner independence with a shared physical sampling sensitivity where supported. No fake binding or unreported fallback.

## P08 · Games and the dynamic bridge

Use a versioned simulator state, seeded exogenous event tape, fixed integration and controller clocks, explicit planning latency and replay log. Controllers see only current and announced observations. Record actions, sensor ticks, q, u, tip, contacts, drive limits, planner deadlines and score components. Test each scorer against a hand-authored perfect trial, failure and exploit. See the roadmap for rules.

- **Precision extraction.** Build a swept-tip corridor validator, input/output encoder models and fixed versus one-time base placement. Validate one-tick changes by finite differences of $JG$ and J. Separate sensor noise, quantization, backlash if later added, and controller error. Freeze nearest-segment progress to prevent skipping a curved channel.
- **Dodge.** Implement event-driven disk growth and link capsule clearance. Validate tunneling, tangency, dissipation, contact before a deadline and the stationary-controller exploit. A kinematic rate-limited score is separate from a dynamic score.
- **Dynamic bridge before throwing.** Start with 2R release fixtures, then validate 3R. Use $\tau_M=G^T[M(q)\ddot q+c(q,\dot q)+g(q)+J^TF]+I_r\ddot u+b\dot u$ and $\ddot q=G\ddot u+\dot G\dot u$. Freeze link masses and inertias, common motor limits, voltage and speed curve, gravity convention, ball inertia before release, drive losses and regeneration. Count payload once. Keep transmission inertia explicitly ideal or separately modeled. Check forward/inverse consistency, energy balance, time refinement and release continuity. [Open-chain dynamics](https://modernrobotics.northwestern.edu/chapters/chapter8/)
- **Fastball.** Validate the release state against analytic free flight before adding drag. Test hit intersections, pitch clock, deliberate misses, score conditional on accuracy and full pitch counts. Use identical ball and calls. Record effort and speed through windup and release.
- **Wallball.** Implement swept wall events, restitution, gripper aperture, dwell, speed limits and possession. Check known bounce times, legal contacts, duplicate scoring and the minimum-distance rule. Separate scripted catches from rallies.

## Proposed command surface and tests

The following scripts and tests are **to be implemented**. The current repository does not provide these commands. Make validation and dry-run the default for any stage with missing resource or source identity.

```bash
python scripts/planar_paths.py preflight --protocol configs/planar_paths/v1.json
python scripts/planar_paths.py atlas --scope smoke
python scripts/planar_paths.py replay --scope smoke
python scripts/planar_paths.py plan --objectives travel force loss --scope smoke
python scripts/planar_paths.py calibrate --scope calibration
python scripts/verify_planar_paths.py --root "$FRESH_RUN_ROOT"
python -m pytest -q tests/planar_paths
python -m ruff check src tests
python -m mypy src/inequality_mechanisms
python -m pytest -q
```

Keep research routines in the package. Record missing dependencies, exit codes, skips, divergences and whether any new evidence actually ran. Run full regressions on the candidate source and independently verify fresh artifacts before presenting them for review.
