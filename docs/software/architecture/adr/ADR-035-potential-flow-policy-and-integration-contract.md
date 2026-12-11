# ADR-035 — Potential-flow policy, task-bank, and integration contract

- **Status:** Accepted for Sprint V4.5 work package V4-500
- **Applies to:** V4 Column D, planar-2R potential fields and continuous flow
- **Related:** ADR-027 shared geometry; ADR-029 mounted coordinates; ADR-033 normalized rate reporting; ADR-034 transparent integration conventions
- **Implementation:** `configs/v4/potential_flow_contract_v1.json`, `configs/v4/potential_flow_experiment_v1.json`, and `experiments/v4/potential_flow_contract.py`
- **Evidence status:** prospective source/configuration only; accepting this ADR does not assert that a smoke or production flow campaign ran

## Context

The same certified transmission geometry used by the planning, force, and
velocity columns must support a flow comparison without changing its physical
coordinates or rank decisions. The scientific question is whether a declared
actuator-space gradient policy changes the physical path, convergence, actuator
travel, or failure pattern relative to a common Euclidean-Q policy.

There are two effects to keep separate:

1. `u_euclidean` changes the physical Q field through transmission mobility;
2. `u_covariant_q_control` is a regular-coordinate implementation of the same
   continuous Q field as `q_euclidean`.

The study therefore needs prospective potentials, policies, targets, starting
states, integration and stopping rules, and denominators. None may be selected
after comparative outcomes are observed.

## Decision

### 1. Freeze one mounted U → Q → X source and two registered roots

All flow records consume the corrected V4.2B mounted-coordinate package
`v4_2b_span_controlled_corrective_closeout`, with these immutable identities:

```text
source revision  6680d648a0dc93d33f1cf34bb81cea69d6a44e80
files digest     ce7bbea03c9ac9ea77bad761e371d5abcd96965e7aa55daf76269ee51469be9a
config digest    ca632445469aa024c171fbc9d266ae58aeedf659e3ca3cbca5f16d70db1b6a9d
registry digest  456efd9f9472f8cee6271347e4e13bc750473bc186f752a254c526cc853296f0
```

`PhysicalState.q`, Q bounds, inverse realization, forward kinematics, and
`J_f` use mounted joint coordinates under ADR-029. A mounting offset is never
applied again in flow code.

Inherited numerical rank uses the scale-aware SVD cutoff
`eps_float64 * max(m,n) * sigma_max` with factor 1 and the strict comparison
`sigma > cutoff`. Flow code does not replace that decision. The inherited
near-singular diagnostic condition is `1e6`; it labels a diagnostic range and
does not redefine rank.

The only registered destinations are:

```text
results/v4_review/v4_5_potential_flow_smoke/
results/v4_review/v4_5_potential_flow/
```

The first is an independently identified smoke, not an appendable prefix of
the second.

### 2. Freeze both potentials in mounted Q

Let `L = L1 + L2`, using inherited planar-2R link lengths, `k = 1` in
normalized policy time, and `W_u = I`. For the retained physical target
`q_goal`, define `x_goal = f(q_goal)` and

\[
\Phi_Q(q)=\tfrac12\lVert q-q_{goal}\rVert_2^2,
\qquad h_Q=q-q_{goal},
\]

\[
\Phi_X(q)=\frac{\lVert f(q)-x_{goal}\rVert_2^2}{2L^2},
\qquad h_X=J_f^\mathsf{T}(f(q)-x_{goal})/L^2.
\]

The frozen potential IDs are `phi_q` and `phi_x`. In every record, `h` is a
covector derivative with respect to mounted Q and joint coordinates are
radians. No mechanism gain, attainable speed, observed convergence, or final
error changes either potential or its normalization.

### 3. Freeze three distinct primary policies

The primary bank contains exactly:

| ID | Integrated coordinates | Evolution | Rank behavior |
| --- | --- | --- | --- |
| `q_euclidean` | mounted Q | `q_dot = -k h` | Q field remains meaningful at `J_f` rank loss; recover the unique certified U state for records |
| `u_euclidean` | actuator U | solve `W_u u_dot = -k J_g^T h` | forward field remains defined at inherited `J_g` rank loss |
| `u_covariant_q_control` | actuator U | solve `J_g u_dot = -k h` | available only for inherited full-rank square `J_g` |

Thus `u_euclidean` induces

\[
\dot q=-kB_Qh,
\]

and for `phi_x` it must induce

\[
\dot x=-kJ_{xu}W_u^{-1}J_{xu}^{\mathsf T}
(x-x_{goal})/L^2.
\]

`u_covariant_q_control` is pullback-Euclidean-Q coordinate control. It is not a
damped or minimum-norm IK policy. Implementations solve linear systems and do
not silently use an explicit inverse, pseudoinverse, damping, rank truncation,
or a retuned rank threshold under the same ID.

If `q_euclidean` has no finite uniquely determined actuator-rate diagnostic,
the Q field remains stored with `actuator_rate_unavailable`. Inherited `J_g`
rank loss gives the covariant field `covariance_unavailable`. A non-square
synthetic covariance request is `unsupported_covariance_shape`. These field
statuses are distinct from terminal trajectory outcomes.

### 4. Keep primary rate reporting unscaled

The primary policies retain raw `u_dot` and report `max(abs(u_dot))` against
the normalized unit box `(1, 1)`. This is a scientific coordinate-rate
normalization, not a motor rating.

Uniform rate scaling is not part of the primary bank. If a later supplementary
diagnostic implements it, it needs a distinct policy ID and must retain raw
demand, scale, achieved field, and the changed time parameterization. Its
convergence time cannot be pooled with primary policy time.

### 5. Freeze the physical bank and all primary denominators

Preserve the corrected V4.2B order of all 17 cases and these arm IDs:

```text
fourbar
span_matched_gearbox
identity_on_shared_q
```

The field axes are exactly `{0,4,8,12,16,20,24,28,32}` on both retained grid
coordinates, giving 81 physical samples per case. The common physical target
is retained index `(16,24)`. Trajectory starts are the Cartesian product
`{8,16,24} × {8,16,24}`, giving nine starts per case. The target-equal start
is a required zero-motion control.

Both potentials, all three arms, and all three policies are attempted:

```text
full field rows                   17 × 81 × 2 × 3 × 3 = 24,786
full primary trajectory attempts 17 ×  9 × 2 × 3 × 3 =  2,754
```

Typed unavailability and failure rows remain in these denominators.

The predeclared smoke uses the four span-corner cases
`(95,95)`, `(95,175)`, `(175,95)`, and `(175,175)`, expressed by exact case
IDs. It uses the same field and start axes, giving 5,832 field rows and 648
primary trajectory attempts. It is not the full result.

The 9×9 field selection is a declared subset, not a full 33×33 flow atlas.
Field values are recomputed from exact retained snapshots. Trajectory states
evaluate fresh certified geometry at every step; nearest-cell lookup is
forbidden.

### 6. Freeze fixed-step integration and terminal semantics

Use deterministic explicit Euler in each policy's declared coordinates:

```text
horizon       20 normalized time units
base dt       0.01
refinement dt 0.005, 0.0025
```

The full primary bank runs at `dt=0.01`. A run initially within its goal
tolerance succeeds at time zero with no invented command and zero U/Q/X path
length.

Success thresholds are:

```text
phi_q  norm(q-q_goal)       <= 1e-3 radians
phi_x  norm(x-x_goal) / L   <= 1e-3
```

A non-goal state with `norm(h) <= 1e-10` is `stationary_non_goal`. At the
horizon, the outcome is `stalled` only when the potential changes by at most
`1e-8 * max(1, Phi_initial)` during the last unit of time and the goal was not
reached; otherwise it is `timeout`.

The first attempted domain exit retains time, accepted state, attempted state,
and bracket, then terminates. There is no clipping, nonperiodic wrapping, or
branch restart. The closed trajectory outcome catalog is `success`,
`stationary_non_goal`, `stalled`, `timeout`, `start_unavailable`,
`snapshot_invalid`, `inverse_unavailable`, `integration_nonfinite`, and
`domain_boundary_exit`. A missing or corrupt row is a package failure, never a
scientific outcome.

### 7. Freeze refinement before production

Before the full bank, refine analytical controls and retained start `(8,24)`
for every case, potential, arm, and policy. The retained physical selection is
306 attempts at each timestep. The base-step 306 are already in the primary
bank; the two finer steps add exactly 612 attempts.

The convergence report precedes full production and includes endpoint, path,
event-time, potential-increase, and realization-residual comparisons. Smooth
analytical Euler controls expect first-order ratio 2, with prospective
acceptance interval `[1.5, 2.5]` above a `1e-12` roundoff floor. On retained
smooth trajectories, successive discrepancies must decrease and the finest
must be no more than `1e-3` in Q norm and `1e-3` in X/L unless event sensitivity
is explicitly classified.

After primary production, every `snapshot_invalid`, `inverse_unavailable`, and
`integration_nonfinite` primary outcome is selected as a numerical failure.
Every `domain_boundary_exit` primary outcome is also selected, but under a
separate event-sensitive boundary reason rather than being reclassified as a
numerical failure. A Q-versus-covariant pair is selected when its terminal
status differs, its endpoint Q discrepancy exceeds `1e-3`, or its endpoint
X/L discrepancy exceeds `1e-3`; both members of a selected coordinate pair are
refined. Reasons are deduplicated and every selected predecessor has successors
at `dt=0.005` and `dt=0.0025` with run kind `adaptive_refinement`, while the
original remains retained. The adaptive count is not predeclared. Instability
on an analytical or predeclared calibration control changes the timestep
globally for the affected policy family before production and creates a new
contract identity; it never permits per-arm tuning.

### 8. Protect evidence and identities

The contract/config source and tests are committed before any result is
generated. Every production API, CLI, report writer, and resume path uses the
shared mission preflight before its first mutation. Fresh generation rejects an
occupied root. Resume may append only missing verified shards of a positively
identified incomplete package and may not cross source, contract, bank, or
completed-shard identities.

Smoke and full packages are independently verified and committed as evidence
after their generating source revision. No generated scientific row or frozen
HTML is patched in place.

## Consequences and acceptance

V4-500 is accepted when the ADR, both canonical JSON files, equality-checking
loaders, source locks, registered roots, exact matrix counts, and focused
mutation tests agree without creating either result root.

Later V4.5 acceptance requires the complete attempted primary bank and declared
refinements, not universal convergence or a favorable four-bar outcome. The
nine retained starts estimate only a finite-start, finite-horizon measure; they
do not establish basin volume or a global convergence theorem.
