# V4.8 review corrections

F1–F5 are implemented and verified on `codex/v4.8-review-fixes`. The
reviewed evidence remains pinned to `54df6d8e3a0eb5e60a1e42689fa0b98e9c26f2fc`.
The derived report was generated from `29866f9e9dc31b41e6772a6a8cb5735a831597b6`
and retained in `20a74e67c357d3f311b16c84acf235c0cd89bc3a`. The report
corrects coverage in the partial V4.8 handoff. The V4.7 population campaign
and V4.8 scientific closeout remain incomplete, with human review pending.

The [Phase A certification follow-up](../V4_8_CERTIFICATION_FOLLOWUP/FINDINGS.md)
records the remaining directional-ray and isotropic certificates and future
resource-identity requirements separately from this original correction pass.

| Finding | Correction | Verification |
| --- | --- | --- |
| F1 | For the full-rank velocity map Jₓᵤ diag(rate limits), independently reconstruct the peak dimensionless actuator demand. A claimed maximum lies on the unit rate box. Exact binary-rational algebra and matrix-specific roundoff distinguish a certifiable result from an unresolved one. | The 1e-12 diagonal control passed. The 1.73e-12 excess and 0.5e-12 understatement were rejected, with signed, permuted, and rescaled controls. |
| F2 | Certify requested actuator rates before uniform scaling using independent componentwise backward error for the retained Jacobian and target. Apply this to `exact` and full-rank `minimum_norm`, preserving projected and damped policies. The producer uses a precise planar solve when the initial result fails the componentwise guard. | The valid (1, 0) request for diag(1, 1e-14) passed. The coordinated zero-rate mutation had backward error 1 and was rejected. |
| F3 | Recompute tracking singular values and bound conditioning from the retained matrix. Compare live geometry separately using the measured matrix discrepancy. Preserve inherited rank and state decisions and report conditioning uncertainty explicitly. | Both the coordinated 1e12-to-1e15 mutation and the condition-only mutation were rejected. A three-step analytic trajectory package exercised the public verifier. |
| F4 | Key projections by numerical workload, policy, cohort, source, environment, and retention representation. Account for generation, scientific validation, independent replay, shared work, retained bytes, and temporary storage. Block future phases when applicable bounds are unavailable. | The model distinguishes level, environment, and representation, including censored observations and zero remaining work. The bounded diagnostic is recorded separately from the production archive. The reliable continuation estimate remains `insufficient_profile`. |
| F5 | Display defined contrasts over attempted pairs, intended and missing counts, and all four paired outcomes. Preserve the original means, policies, units, and predecessor identities. | Independent readback confirmed all eight rendered rows. Flow displays 1/1,088 neutral and 13/1,088 application for conditional convergence time under the unscaled U-Euclidean policy on a fixed 20-unit horizon. Force capacity coverage is distinct from unit-demand feasibility. |

The frozen subset passed three retained velocity rows and nineteen unique
tracking trajectories. Each of those trajectories passed both retained
arithmetic and live geometry checks. These runs covered 20 tracking
policy/stratum entries. Ten rank-deficient tracking strata were unrepresented
in the declared sampling frame. The bounded audit makes no campaign-wide
recertification. [Retained impact audit](retained_impact_audit.json)

The full regression isolated a small-component precision loss during floating-point
elimination at an ordinary condition number of 5.51. The same physical row in
each of the two historical atlases is numerically unresolved under F2. The
largest componentwise errors are 3.91e-14 and 7.26e-14 against the 1.42e-14
certificate. The corrected producer gives errors below 4.1e-17 on that row.
The archived rates and all frozen artifacts remain intact.
[Targeted atlas readback](verification/atlas_requested_solve_followup.json)

## Continuation decision

Keep the population gate closed. Planning satisfied the 2% threshold in
4,680 of 6,144 regular paired evaluations (76.17%, with a 95% gate).
The retained flow runs for neutral task 025 reached the same 20-unit horizon.
The coarse terminal-window potential change was 9.989795380024134e-9
and the middle change was 1.0011674209731822e-8.
The frozen 1e-8 cutoff accounts for the `stalled` to `timeout` label
change. Fine calibration still requires all 6,144 planning and 9,216 flow cells.
Pilot, interrupted pilot replay, production, held-out confirmation, and held-out
refinement are unexecuted. [Flow event readback](verification/flow_flip_readback.json)

The diagnostic completed 192 of 240 scheduled cells and reached the CPU watchdog in the first fine-grid planning cell. All 144 flow and 48 middle-grid planning diagnostics completed. The interrupted A* cell consumed 257.52 CPU seconds before validation and replay finished. Its elapsed cost is a lower bound. Another 47 fine planning diagnostics were unstarted. The total diagnostic charge was 1,653 CPU seconds, leaving 28,139.31 seconds against the original 24-hour cap, or 20,939.31 seconds after the reserved replay and closeout allowance. The diagnostics recorded only the in-memory cell encoding and therefore supply no bound on production archive costs.

For a continuation decision, first bound the cold planning-lattice work,
full-horizon flow costs, and archive overhead at the required fine settings.
Use the fixed identities and record CPU and temporary bytes through generation,
validation, and independent replay. Compare an independently justified bound
with the remaining budget after the reserve. The previous level-blind forecasts
cannot support raising the cap. A smaller study would need a new prospective
scientific contract and would leave the original matrix incomplete.
[Resource profile](resource_profile.json) · [Continuation projection](continuation_projection.json)

The full regression passed 2,313 tests with zero skips at `b43e1b36ac5391beb371c54c6516e33d1bed50f7`. The V4.4, V4.7, V4.8 quality gates, changed-file Ruff and strict mypy checks, and the original completion-package checker passed. Predecessor readback verified the historical locks and unchanged result and configuration trees.

[Corrected report](../../../../../results/v4_review/v4_8_review_corrections/RESEARCH_REPORT.md)
· [Corrected HTML readout](../../../../../results/v4_review/v4_8_review_corrections/index.html)
· [Verification record](verification_summary.json) · [Reproduction instructions](REPRODUCE.md)
