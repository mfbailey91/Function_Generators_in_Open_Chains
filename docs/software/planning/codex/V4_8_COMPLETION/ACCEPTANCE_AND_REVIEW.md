# Acceptance and final review

## Working definition

`ready_for_review` means all required implementation, experiments, internal
verification, and review materials are complete on the mission branch. It does
not mean the owner has accepted the science or approved a merge.

`precision_not_met` is a scientific result after the required fixed experiment
has run; it limits a claim. `budget_exhausted` with missing required trials is
an incomplete execution. These are not interchangeable.

## Evidence required by stage

| Stage | Required evidence | Insufficient substitutes |
| --- | --- | --- |
| V4.4 | Five fixes with rejecting mutation tests and portable positives; verified corrected atlas; real tracking controls and full declared paired study; timestep results and failure ledger. | Reference helpers, a smoke alone, permissive tolerances, or repaired screenshots without canonical data checks. |
| V4.5 | Three coordinate policies; analytic equivalence and decay controls; refined integrations; flow atlas and paired task outcomes with failures. | A vector-field picture without trajectories or a controller that only works for the identity arm. |
| V4.6 | Frozen neutral/application bank; stable four-column joins; attempted and eligible denominators; integrated machine-readable and visual comparison. | Reused incomparable tasks, pooled task modes, or aggregation that drops failures. |
| V4.7 | Disjoint calibration/pilot/production/confirmation identities; frozen analysis plan; complete required trial matrix; paired inference at mechanism level; uncertainty and exclusions. | Existing 17 deterministic cases relabeled as a new population, duplicated mechanisms, selected successful trials, or smoke counts relabeled production. |
| V4.8 | Reproducible final source/evidence inventory, claim ledger, four-column synthesis, paper-ready figures/report, limitations, and review checklist. | A narrative that asserts planned or unexecuted work is complete. |

Detailed numerical and sample-size contracts live in the corresponding sprint.
Changes to prospective defaults require a rationale and a new version before
the relevant comparative outcomes are examined. Do not loosen a failed gate
after results are visible; report limitations or produce a separately named
diagnostic amendment that preserves the original outcome.

## Required validation layers

1. **Mathematics:** analytic fixtures; derivative checks; virtual-work and
   coordinate controls; rank-specific behavior; declared numerical tolerances.
2. **Integration:** timestep convergence; raw and commanded signals; typed
   exits; no clipping, wrapping, snapping, or projection unless contracted.
3. **Artifacts:** independent reconstruction, completeness, source locks,
   matching identities, strict finite/status semantics, canonical/view parity,
   and adversarially mutated packages that must fail.
4. **Presentation:** shared scales for comparable physical quantities,
   separate shape normalization, explicit diagnostic ranges and identity
   values, working paired controls, and truthful browser-test coverage.
5. **Reproducibility:** clean-source runs, separate evidence retention,
   recorded environments and seeds, immutable predecessors, executable replay.
6. **Inference:** physical pairing, distinct task modes, mechanism-level
   uncertainty, declared strata/weights, confirmation, and adverse outcomes.

Use an independent subagent/reviewer for the final audit when available. Fix
findings and rerun affected gates without stopping for routine owner approval.
This internal audit does not replace the requested later owner review.

## Final packet

The V4.8 sprint defines exact files under
`results/v4_review/v4_8_trade_space_closeout/`. Include at least:

- A manifest connecting the baseline, new source commits, configs, packages,
  evidence hashes, and software environment.
- A report readable without running the code, with figures from retained data.
- A claim ledger linking each claim to experiment IDs, metrics, uncertainty,
  exclusions, and limitations; distinguish demonstrated, inconclusive, and
  untested claims.
- Reproduction commands, expected outputs, and resource requirements.
- A review checklist covering all five original V4.4 findings and all four
  columns, plus unresolved scientific questions and optional capability gaps.
- The full attempted-trial/failure inventory, either included or linked by
  stable hashes to the stage packages.

Create `docs/software/architecture/notes/V4_8_COMPLETION_REVIEW.md` as the concise
review entry point. State the actual candidate source/evidence identities,
validation totals, skipped checks and why, study disposition, and remaining
limitations. `progress.json` must agree with the artifacts and the report.

## Final response / draft PR

Lead with whether the attempt is ready for review or incomplete. Include:

1. Branch and candidate commit(s).
2. What was implemented in V4.4–V4.8.
3. What experiments actually ran, with matrix counts and exclusions.
4. Main findings, uncertainty, and limits; no assumed mechanism superiority.
5. Validation evidence and any remaining blockers.
6. Links to the report, claim ledger, reproduction guide, and review checklist.

Keep the PR in draft if any required evidence or gate is missing. Do not merge,
auto-merge, or mark owner acceptance complete. At successful mission closeout,
set code authorization to none while retaining the mission's provenance.
