# V4.8 Phase A certification follow-up

The original F1–F5 corrections and report are recorded at the reviewed
`b3d4496c` checkpoint. Phase A addresses the remaining acceptance defects
without changing the underlying planar 2R geometry, rank rules, task banks or
calibration thresholds.

| Finding | Phase A disposition |
| --- | --- |
| R1 / F1 directional ray | The verifier computes the unique normalized demand from exact stored binary64 cofactors. Feasibility uses the inherited `1 + 32ε` box limit. Maximality separately requires the peak demand to reach `1 − 64ε`. Legacy transport error can explain a failed certificate as unresolved. The feasibility and maximality budgets stay independent of Cartesian speed or conditioning. |
| Whole-record task and model consistency | The verifier binds full-rank raw velocity corners to the unit-box matrix and reconstructs each named task direction from the retained position. Exact zero ray speeds are required for explicitly zero or outside-range statuses. |
| R2 isotropic speed | The verifier compares the squared radius times the largest squared inverse-row norm with the same two normalized boundary limits. Inverse cofactors and the exact determinant avoid fragile inversion and square-root comparisons. Inherited rank loss retains exactly zero ambient inradius. |
| Producer precision | The producer derives capacities from the parallelogram's two edge generators, using exact cross products and squared edge lengths. It rounds capacity toward the feasible interior. The gap is bounded by one adjacent binary64 spacing for representable capacities. A subnormal unable to meet the relative budget is a numerical failure. Existing near-singular exact and full-rank minimum-norm IK use the exact requested-rate solve to keep the reported demand consistent with that boundary. |
| F2 and F3 | The independent componentwise inverse certificate, tracking rank diagnostics and live geometry checks retain their original contracts. |
| R3 prospective resource identity | A machine-specific bound requires a complete matching source, workload, processor capacity, numerical backend and active thread limits, worker count, and cache regime. Work-key eligibility also binds whether the phase builds a planning lattice and its retention representation. Unknown backend limits and older journals cannot qualify a new bound. Portable analytical bounds are outside this implementation. |
| F5 coverage | The two original report packages, all eight means and their policies, units and attempted/defined partitions stay pinned. |

The [dependency trace](DEPENDENCY_TRACE.md) identifies the two unresolved
archived rows and the scope of their relationship to the selected V4.8
means. The [reproduction steps](REPRODUCE.md) separate synthetic
certification tests, retained-row readback, and the prospective manifest.

The V4.7 population calibration and V4.8 scientific closeout remain
incomplete. Phase B requires owner authorization and a verified execution
configuration before timing.

## Verification and retained impact

The two numerically unresolved historical requested-solve rows were rechecked
under the final source. Their retained rates still exceed the F2 precision
bound. The separate in-memory recomputation remains within the existing
certificate. [Archived requested-solve readback](verification/archived_two_row_readback.json)

Two original velocity witnesses passed, and the original near-singular
witness and both new stress witnesses remain unresolved under the independent
inradius check. The default tracking replay rejected all 19 sampled
trajectories at the exact speed-bank check, so it performed zero live
geometry checks. Replaying with the independently verified, Git-pinned
historical selection's speeds yielded 19 arithmetic passes and 19 live
geometry passes. The three changed arm speeds are recorded separately.
Ten rank-deficient tracking strata remain unrepresented.
[Default retained audit](retained_impact.json) · [Frozen-scale replay](verification/frozen_tracking_scale.json)

The independent review passed the Phase A contracts. It also reproduced a
separate absolute-tolerance issue in a tiny directional-support report.
Directional support and the in-range rank-one ray retain their prior
comparators. [Independent review](verification/independent_adversarial_review.json)

The final source passed all 248 focused tests and 2,355 full-regression tests with zero skips. The V4.4, V4.7 and V4.8 quality gates and the completion-package check passed. Both V4.8 report packages and all other tracked configuration and result trees match the reviewed parent. [Code and evidence gates](verification_summary.json)

## Phase B preparation

The manifest starts with the previously censored fine A* planning cell.
It schedules the matching Dijkstra cell and all three fine flow policies
on the same physical tuple. It separates cold lattice work from task
attachment, search, cached lookup, the actual archive writer, scientific
validation and independent replay.

The proposed ceiling is 1,800 aggregate CPU seconds, with separate
256 MiB retained and 256 MiB temporary caps and a 4 GiB aggregate RSS cap.
The ledger carries 28,139.314392 remaining CPU seconds, with 7,200
reserved for replay and closeout before the proposed diagnostic. Live
reconciliation and separate authorization are startup gates.

The observed NumPy runtime exposes its active BLAS threads. The observed
SciPy Accelerate BLAS and LAPACK limits remain unverified, so this
configuration yields `insufficient_profile`. A fully verified execution
configuration and a registered fresh root are required to run the
measurement. [Phase B manifest](phase_b_manifest.json) · [Execution identity](execution_identity.json)
