# ADR-034 — Cartesian tracking task and integration contract

- **Status:** accepted for Sprint V4.4 work package V4-405
- **Applies to:** V4 Column B tracking comparisons that follow the instantaneous velocity atlas
- **Related:** ADR-033 (instantaneous velocity and inverse policies); ADR-029 mounted coordinates; ADR-027 shared geometry
- **Implementation (this package):** frozen contract JSON and loader only; no runner
- **Deferred to V4-406+:** timestep integrator, tracking smoke generation, paired study, and retained tracking evidence

## Context

ADR-033 freezes instantaneous forward capability and explicit inverse/rate policies. It deliberately excludes trajectories, timesteps, feedback laws, and domain-boundary rules. V4-404 retains a full intrinsic velocity atlas on frozen V4.2B snapshots. Tracking comparisons must not invent those missing contracts ad hoc inside a runner, and they must not treat the instantaneous smoke or atlas as a temporal benchmark.

## Decision

### 1. Separate contract identity from instantaneous packages

The tracking contract is schema `v4.4.velocity.tracking.contract.v1`. Instantaneous smoke and atlas packages remain frozen and immutable. The reserved first tracking result root is

```text
results/v4_review/v4_4_velocity_tracking_smoke/
```

V4-405 forbids creating or writing that root. V4-406 may write it only through a fresh-root, clean-source preflight that refuses smoke, atlas, and other predecessor trees.

### 2. Consume the same frozen geometry source

Tracking starts from the same V4.2B source lock used by V4.4 smoke/atlas. Arms are four-bar, span-matched gearbox, and identity on shared Q. Starts are exact retained identities (`case_id`, `q_sample_id`, `grid_index`, snapshot). All three arms share the same physical start Q/X. The initial commanded actuator rate is the zero vector.

### 3. Declared Cartesian task bank in mounted X

The frozen path set is exactly:

| Path id | Geometry in mounted X |
| --- | --- |
| `axis_x` | Segment along \(+\hat e_x\) |
| `axis_y` | Segment along \(+\hat e_y\) |
| `diagonal` | Segment along the unit vector \((1,1)/\sqrt{2}\) |
| `circle_ccw` | Circle centered at the start, counterclockwise |

Path length (or circle radius) at a start sample is

\[
L = r_{\mathrm{iso}}(x_0)\,T
\]

when the local isotropic ray/speed capability \(r_{\mathrm{iso}}\) is finite and positive; otherwise the start remains an eligible sample and the run terminates with a typed outcome rather than being dropped. Task duration is fixed at \(T = 1.0\) in normalized time. This scaling is a local capability convention for regular cells, not a claim that every sample remains feasible for every policy.

### 4. Timing, integration, and refinement

- Base step: \(\Delta t = 0.01\).
- Refinement controls for later runner tests: \(\Delta t/2\) and \(\Delta t/4\).
- Integration: explicit Euler on actuator coordinates using the commanded rate at each step.
- Achieved Cartesian velocity is always the raw stored map image \(J_{xu}\dot u_{\mathrm{commanded}}\). Regularization must not redefine that residual.

### 5. Feedforward, feedback, and inverse reuse

At time \(t\),

\[
v_{\mathrm{ff}}(t)=\dot x_{\mathrm{ref}}(t),\qquad
v_{\mathrm{fb}}(t)=K_p\bigl(x_{\mathrm{ref}}(t)-x(t)\bigr),\qquad
v_{\mathrm{req}}=v_{\mathrm{ff}}+v_{\mathrm{fb}},
\]

with frozen \(K_p = 5.0\). Inverse policies and rate policies are exactly ADR-033:

- IK: `exact`, `minimum_norm`, `damped_least_squares`
- Rate: `report_only`, `uniform_scale`
- Weight: \(W = I\)
- Damping sweep for DLS: `{0.01, 0.05, 0.2}`

The documented factorial is all IK policies × both rate policies × the damping set (damping applies only to DLS). A later tracking smoke may subset that factorial only with an explicit selection record; it may not invent new policies.

### 6. Domain boundary and eligibility

Leaving the certified mounted-Q box, producing a nonfinite state, or encountering an undefined path direction is a typed terminal failure. There is no silent projection or clipping back into the box. Mechanism-specific inability to invert or continue is a retained outcome (`task_ineligible` or ADR-033 policy failure codes), never a silent drop.

### 7. Failure taxonomy

Closed terminal/diagnostic codes for the contract:

| Code | Role |
| --- | --- |
| `ok` | Completed without terminal failure |
| `start_unavailable` | Required start identity missing |
| `snapshot_invalid` | Frozen snapshot fails validation |
| `path_undefined` | Declared path geometry unavailable at the start |
| `integration_nonfinite` | Nonfinite state or command during stepping |
| `domain_boundary_exit` | Left certified mounted-Q domain |
| `exact_unavailable` | Exact IK unavailable (ADR-033) |
| `transmission_rank_deficient` | Inherited rank blocks exact solve |
| `rate_infeasible_report_only` | Diagnostic under `report_only` (not necessarily terminal) |
| `task_ineligible` | Mechanism cannot continue the declared task |
| `refinement_diverged` | Declared refinement criterion failed (runner tests) |

### 8. Metrics declared for later computation

V4-406 must be able to report, without inventing new primary scores here: RMS and peak Cartesian tracking error; peak actuator-rate utilization; residual norms before/after rate scaling; command continuity \(\max\|\Delta\dot u\|\); and the failure/boundary codes above. Instantaneous atlas cells are not substitutes for these temporal metrics.

## Acceptance and consequences

V4-405 is complete when the ADR, frozen JSON contract, loader equality checks, and contract unit tests agree, and when planning docs advance to V4-406 without creating a tracking result tree. V4.5, hardware motor claims, force-model retuning, and regeneration of frozen V4.4 instantaneous packages remain out of scope.

## V4-406 interpretation addendum — shared tasks and start-continuous circles

**Status:** proposed for V4-406 review; does not revoke V4-405 acceptance.
The V4-405 JSON and equality-checking loader remain historical, unchanged
inputs. V4-406+ tracking runners **must** use the additive, exact-validated
`configs/v4/velocity_tracking_task_conventions_v1.json` overlay through
`load_effective_tracking_contract()`. This addendum supersedes only the
ambiguous scaling owner and the circle-radius/start-phase interpretation in
§3 above; all other V4-405 knobs and failure codes remain frozen.

### Scaling owner and paired scientific question

Let `r_m(s)` be the isotropic ray speed for mechanism `m` at retained physical
start identity `s`, computed from the existing ADR-033 normalized rate box
and *inherited* rank. The independent identity-on-shared-Q arm is the
reference anchor. The exact same `case_id`, `q_sample_id`, `grid_index`, and
frozen snapshot identity must be used for each physical triplet.

1. **Primary `common_physical`:** `v_ref(s) = r_identity(s)`, used unchanged for
   four-bar, span-matched gearbox, and identity. Thus all arms receive one
   mounted-X trajectory, duration `T=1`, phase, and start. This is the only
   declared mode for paired **same-trajectory** error, utilization, and
   feasibility comparisons. The reference can differ *across starts*; it
   must not differ *across arms at a matched start*.
2. **Secondary `capability_normalized`:** `v_ref(m,s) = r_m(s)`. All arms
   receive the same normalized fraction (1.0) of their own initial
   isotropic velocity capability, but generally **different physical
   trajectories**. Report them separately, never as paired errors for the
   same task. Preserve the actual reference geometry and speed in each row.

Do **not** take the minimum capability across evaluated mechanisms, silently
replace a zero with a positive floor, use support instead of isotropic ray
speed, change the normalized rate box, or switch the scaling anchor according
to the inverse/rate policy. Missing reference-arm data yields
`start_unavailable`. Nonfinite, zero, or negative selected isotropic speed
yields `path_undefined`; retain the physical sample and typed record.
Mechanism failure on a defined common task is reported independently as
`task_ineligible` or the existing ADR-033/034 solver/boundary code.

### Explicit path parameterization (mounted Cartesian X)

Let `s = v_ref > 0`, `0 <= t <= T`, `theta = 2*pi*t/T`. For segments,
`x_ref(t) = x0 + s*t*d` and `v_ff(t) = s*d`, with the already frozen unit
vectors `d` for `axis_x`, `axis_y`, and `diagonal`. Every segment has length
`s*T`.

For `circle_ccw`, use **one revolution starting at `x0` with initial tangent
`+X`**, not a circle centered at `x0`:

```
R          = s*T / (2*pi)
center     = x0 + (0, R)
x_ref(t)   = x0 + R*(sin(theta), 1 - cos(theta))
v_ff(t)    = s*(cos(theta), sin(theta))
```

The circle is CCW, starts and ends at `x0`, has `e(0)=0`, covers arc length
`2*pi*R=s*T`, and has speed norm `s` at every time. It has centripetal
acceleration magnitude `2*pi*s/T`: equal speed does **not** equal equal
acceleration or curvature. No acceleration feasibility model is implied.
The superseded centered-at-start construction would instead impose initial
error `R` and, if `R=s*T`, initial tangent speed `2*pi*s`; proportional
feedback adds `Kp*R` of radial demand immediately at `t=0`.

The initial commanded actuator rate remains `(0,0)`; a nonzero initial
feedforward command is allowed by the frozen rate-only controller, but its
jump from the specified initial rate must be included in command-continuity
measurement. Do not invent a ramp, acceleration cap, easing, or zero initial
reference speed in V4-406.

### Retention and acceptance gate

Retain the `scaling_mode`, scale anchor, selected isotropic speed, reference
speed, length, circle radius, path ID, and retained start identity alongside
every tracking result, even for failures. Keep raw `J_xu` achieved velocity,
`Kp=5`, Euler `dt=0.01`, refinement times, inherited rank, exact/weighted/DLS
and report-only/uniform-scale policies unchanged. V4-406 must add analytic
identity/anisotropic controls and timestep refinements before a **new,
clean-source, unoccupied** tracking output root can be populated. This
clarification produces no evidence and does not authorize V4.5.
