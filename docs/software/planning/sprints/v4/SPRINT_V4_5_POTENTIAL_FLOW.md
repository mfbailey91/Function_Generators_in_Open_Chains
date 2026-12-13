# Sprint V4.5 — Potential fields and continuous flow

- **Status:** authorized for automatic execution after the V4.4 internal gate; not implemented or accepted by this planning package.
- **Authority:** owner's 2026-12-08 instruction to attempt completion through V4.8, then review; [completion package](../../codex/V4_8_COMPLETION/README.md).
- **Work packages:** V4-500–V4-509.
- **Dependency:** repaired and internally verified V4.4, including tracking; corrected V4.2B geometry remains the immutable source.
- **Fresh output family:** `results/v4_review/v4_5_potential_flow/`.
- **Separate smoke root:** `results/v4_review/v4_5_potential_flow_smoke/`; never extend a completed smoke in place into the full study.
- **Next stage:** automatically enter [V4.6](SPRINT_V4_6_INTEGRATED_APPLICATION_STUDY.md) when the gates below pass. No intermediate owner approval is needed.

## Question and deliverable

Measure how a declared actuator-space gradient policy changes a robot's physical path, convergence, actuator travel, and failures. Separate that policy choice from a regular change of coordinates. Produce reusable potential, policy, integrator, result, verifier, and view modules; a deterministic vector-field atlas; and a paired trajectory package.

Use planar 2R, the certified mounted transmission branches, and the existing geometry kernel. There are no obstacles, dynamics, motor models, collision forces, or null-space policies in this sprint. Time is normalized policy time. Numerical derivatives of commands are command-continuity diagnostics, not measured mechanical accelerations.

## Scientific contract to freeze in V4-500

Create `configs/v4/potential_flow_contract_v1.json` and a decision record before comparative execution. These are prospective defaults, not existing results. An implementation correction to an invalid default is permitted before freezing, with an analytical reason and a change log. A post-freeze change creates a new config/run identity and retains the superseded run.

### Potentials and common parameters

Let `L = L1 + L2`, with the inherited robot lengths, and let `k = 1` in normalized time. Use `W_u = I`. For a common target `q_goal`, put `x_goal = f(q_goal)` and implement:

\[
\Phi_Q(q)=\tfrac12\|q-q_{goal}\|_2^2,
\qquad h_Q=q-q_{goal},
\]

\[
\Phi_X(q)=\frac{\|f(q)-x_{goal}\|_2^2}{2L^2},
\qquad h_X=J_f^\mathsf T(f(q)-x_{goal})/L^2.
\]

`h` always denotes the derivative with respect to mounted Q. Joint coordinates are radians. Neither potential is renormalized by a tested mechanism's gain, attainable speed, achieved convergence, or final error. Serialize the physical target, potential family, length normalization, gain, actuator weight, and geometry provenance.

### Three required policies

| Policy ID | Evolution | Purpose |
| --- | --- | --- |
| `q_euclidean` | Integrate `q_dot = -k h`; recover the unique certified U realization for records. | Common physical Q-space policy. |
| `u_euclidean` | Integrate `u_dot = -k W_u^{-1} J_g^T h`, with `q = g(u)`. Thus `q_dot = -k B_Q h`. | Effect of a common actuator-space gradient policy through each transmission. |
| `u_covariant_q_control` | Integrate `u_dot = -k J_g^{-1} h`, with `q = g(u)`, only when the inherited J_g rank is full. | Same continuous Q field as `q_euclidean`; checks the coordinate implementation. |

Solve linear systems; do not form an inverse unnecessarily. The covariant expression is the gradient under the pullback of the Euclidean Q metric, `J_g^T J_g`, on a regular square transmission. It is not a damped inverse policy. Never replace unavailable covariance by a pseudoinverse and retain the same policy label.

For the Cartesian potential, `u_euclidean` must give

\[
\dot x=-kJ_{xu}W_u^{-1}J_{xu}^\mathsf T(x-x_{goal})/L^2.
\]

The Q policy can be evaluated at robot kinematic rank loss; it does not require inversion of J_f. A J_g rank failure makes the covariant U policy unavailable. If a Q-baseline state has no finite uniquely determined actuator-rate realization, keep the Q field and mark its actuator-rate diagnostic unavailable; do not invent a finite rate. Preserve these distinct statuses. A singular or very slow flow is an outcome; it does not justify adjusting the inherited rank threshold.

### Normalized rate reporting

Primary runs are **unscaled** and report `max(abs(u_dot))` against the common unit-rate comparison box. This permits the covariant identity to remain a meaningful control. No physical motor limit is claimed.

If a uniform rate-scaled diagnostic is implemented, give it a separate policy ID and record its scale, raw demand, achieved field, and changed time parameterization. Do not pool its convergence times with the unscaled primary policies. It is supplementary and cannot replace any required primary run.

## Deterministic bank and bounded execution

Preserve the 17-case order and three arm IDs from the frozen V4.2B source. Derive selected states by exact retained sample identity, not nearest-neighbor or rounded Q matching.

- Field grid: retained indices `{0,4,8,12,16,20,24,28,32}` on both axes, giving 81 physical samples per case. Include singular and boundary samples as typed diagnostics.
- Common target per case: retained grid index `(16,24)`. Use the same physical target for every arm and policy. This choice is fixed by index before results are inspected; do not move it to a favorable region.
- Trajectory starts: retained index Cartesian product `{8,16,24} × {8,16,24}`. A start equal to the target is an explicit zero-motion success control.
- Both potential families, all three arms, all three policies are required.
- Expected field rows: `17 × 81 × 2 × 3 × 3 = 24,786`.
- Expected primary trajectory attempts: `17 × 9 × 2 × 3 × 3 = 2,754`, including typed unavailable policies and zero-motion cases.
- A four-case first-smoke selection may precede this bank, with an explicit selection record. It is not the full sprint result.

The field bank is a declared subset of the source atlas. Do not call it the full 33×33 flow atlas. Field values are recomputed from the exact source snapshots; evolving trajectory states require fresh certified geometry at each integration evaluation, not nearest-cell lookup.

## Integration, stopping, and numerical controls

Use a deterministic fixed-step explicit Euler implementation first, mirroring the transparent V4.4 approach. The default horizon is `20`, with `dt = 0.01`. Refine with `0.005` and `0.0025`. Use each policy's declared integration coordinates. Do not integrate Q for the U policy and call it an actuator integration test.

The full primary bank runs at `dt = 0.01`. Before production, refine every policy/potential/arm on the analytic controls and on the fixed retained start `(8,24)` in every case (306 attempted physical runs per timestep). Refine all primary numerical failures and all covariant-control disagreements after production, retaining the originals. This is a deterministic numerical audit, not a favorable-result selection.

Use these declared terminal rules:

- Q-potential success: `norm(q-q_goal) <= 1e-3` radians.
- X-potential success: `norm(x-x_goal)/L <= 1e-3`.
- At a successful initial state, record duration zero, no invented command, and zero path length.
- Preserve the full certified mounted domain; locate a first attempted boundary exit and terminate with its time/state/bracket. Never silently clip Q/U, wrap a nonperiodic branch, or restart on another branch.
- A near-zero gradient away from the goal is `stationary_non_goal`, using `norm(h) <= 1e-10`.
- At the horizon, label `stalled` only if the last unit of time changes potential by no more than `1e-8 * max(1, Phi_initial)` and the goal was not reached; otherwise label `timeout`.
- Invalid snapshots, inverse unavailability, nonfinite integration, and boundary exit are separate failure codes. A timeout or stall is a scientific outcome; a missing row or corrupt record is a package failure.

Freeze a convergence report before the full run. Required checks are endpoint/path differences, event-time differences, potential-increase diagnostics, and state-realization residuals. On smooth, regular analytic controls Euler error must exhibit first-order reduction (ratio near two, allowing a declared roundoff floor). On retained smooth paths, successive normalized state discrepancies must decrease; the finest disagreement must be below `1e-3` in Q norm and `1e-3` in X/L, unless event sensitivity is explicitly classified. Do not treat a discontinuous success label at the tolerance boundary as an ODE proof failure; report trajectory and event discrepancies directly.

If the default step is unstable on an analytical or predeclared calibration control, globally refine the affected policy family before production and freeze the resulting choice. Never tune gains, tolerances, or targets per tested arm to improve a comparison. Unresolved numerical validity prevents that stratum from making a physical claim and must remain visible in the final review package.

## Required analytical tests

1. Identity transmission and `Phi_Q`: `q(t)-q_goal = exp(-kt)(q(0)-q_goal)` for all three policies.
2. Constant invertible signed/anisotropic `J_g=A`: `u_euclidean` follows `q(t)-q_goal = exp(-k A W_u^{-1} A^T t)(q(0)-q_goal)`; Q baseline and covariant policy have the same physical trajectory.
3. Constant linear `f(q)=Cq+b`: test gradients and the predicted Cartesian mobility field independently of the production evaluator.
4. Finite differences for both potential gradients, with step-size control and regular interior fixtures.
5. Continuous decrease identity `dPhi/dt = -k h^T B_Q h <= 0` for U descent and `-k h^T h` for Q/covariant controls; distinguish this from finite-step monotonicity.
6. Rank-one and rank-zero synthetic transmissions: bounded forward vector fields, explicit unavailable covariance, non-goal stalls, and no fabricated inverse.
7. A synthetic non-square transmission must return a typed unsupported result for the initial square-only covariance implementation.
8. A boundary-crossing fixture must terminate without modifying the state into an apparently valid clipped trajectory.
9. Unequal grid coordinates and a nonsymmetric field must expose axis transposition in plotting and inspection tests.

Synthetic controls prove implementation properties; they are labeled separately from retained mechanisms and cannot be counted as experimental population members.

## Records, figures, and independent verification

Reuse `transmission_geometry`, state/branch adapters, rank reports, and V4.4 integration/result conventions where appropriate. Add focused modules under the planned `flows/` boundary rather than duplicating kinematics in a report script. Add a pure experiment runner and a small production CLI with the common output preflight.

Each field/trajectory record includes: source/case/arm/task IDs; potential and policy IDs; configuration digest; integration coordinates; exact physical start and goal; U/Q/X states; raw/commanded rates; J_g/J_f/J_xu or reproducible state-to-snapshot references; inherited rank; potential and derivative; rate utilization; event/failure taxonomy; numerical-validity classification; and all time/length/error metrics. Keep attempted counts and successful-pair denominators separate.

Report physical path lengths in U, Q, and X, elapsed policy time, terminal error, potential decrease, peak normalized rate demand, and command-difference diagnostics. Any empirical basin fraction must name the finite starting sample measure and finite horizon. The 9-start bank does not establish a continuous basin volume or global convergence theorem.

Required views: common-axis paired U/Q/X trajectories; true-scale vector fields with one shared arrow conversion per comparison; separate shape/direction-only views with explicit normalization; common color scales; failure/status maps; per-cell three-arm inspection; Q-baseline versus covariant discrepancy; error under timestep refinement; and raw numerical details. Regular and singular/near-singular diagnostics may use separate labeled ranges. Inspector payloads must be checked against canonical records.

The independent verifier reconstructs gradients, algebraic field identities, source joins, counts, summaries, and view payloads without trusting stored pass flags. Mutation tests must reject altered target IDs, sign errors, fake covariance success at rank loss, swapped grid identities, missing failed attempts, edited trajectory endpoints, and fabricated summary metrics.

## Work packages and automatic gates

| ID | Deliverable | Gate |
| --- | --- | --- |
| V4-500 | Prospective config, decision record, fixed task/field inventory, output guards | Scientific policies are unambiguous; all source locks resolve; no predecessor changes. |
| V4-501 | Potential APIs and derivatives | Identity, linear, invalid-input, and finite-difference controls pass. |
| V4-502 | Three flow policies and typed rank behavior | Algebraic identities, signed gain, rank loss, and coordinate-control tests pass. |
| V4-503 | Deterministic integrator, events, trajectory records | Analytical solution/refinement/boundary controls pass; source/config committed before comparative outputs. |
| V4-504 | Retained-source smoke and independent reader | All selected attempts represented; no dirty-source or occupied-root bypass. |
| V4-505 | Full declared field and trajectory bank | Exact expected attempts, complete failures, common physical targets, and convergence audit. |
| V4-506 | Paired metrics and coordinate-control readout | Effects distinguished from finite-step error, rank loss, and coordinate policy; no pooled invalid denominators. |
| V4-507 | Paired views and inspection | Shared scales/axes; numerical-to-rendered binding; observed interaction checks. |
| V4-508 | Independent adversarial and numerical review | Required mutation checks, regressions, source/asset verification, and visual audit pass; unresolved acceptance failures keep this gate incomplete. |
| V4-509 | Retained evidence and stage readout | Clean source/evidence commits and frozen digests; update mission progress, then continue directly to V4.6. |

Stage acceptance requires the required software and complete attempted bank, not universal convergence or an advantage for the four-bar. No provisional or blocked gate can be rewritten as passed to enable the next stage. Continue independent work while resolving failures; report a true external blocker only after available alternatives are exhausted.
