# Codex instructions — Function Generators in Open Chains

## Planar P00–P05 on `codex/planar-load-paths`

On this branch, follow the owner's 2026-12-16 activation in
`docs/software/planning/ACTIVE_SPRINT.md` and
`docs/software/planning/codex/PLANAR_PATHS/`. Read that package's
`README.md`, `mission.json`, `progress.json`, and `RUN_LOG.md` before
implementation. Use the pinned implementation plan and roadmap in its
`inputs/` directory. Apply ADRs 027–029 and 031 and the relevant V4.6–V4.8
contracts as inherited context.

Write new planar evidence only to exact admitted roots in the planar
registry. Apply the common fresh/resume preflight and source-before-evidence
commit order. Keep the P05 baseline audit and the V4.7 campaign under their
historical identities. Preserve the certified mounted U → Q → X geometry,
common tasks and accepted numerical tolerances. Keep the normalized P04
quasistatic loss model in a separate schema.

The mission advances through P00–P05 subject to its stage and resource
gates. The scope begins with the P00 protocol and predecessor audit, then
the P01–P03 first review unit and P04 fixtures. P05 numerical acceptance
depends on the executed and independently verified comparison. P06 onward
requires a later scope decision.

## V4.8 completion mission

Read these in order before implementation:

1. `docs/software/planning/ACTIVE_SPRINT.md`
2. `docs/software/planning/codex/V4_8_COMPLETION/README.md`
3. `docs/software/planning/codex/V4_8_COMPLETION/mission.json`
4. `docs/software/planning/codex/V4_8_COMPLETION/progress.json`
5. `docs/software/planning/codex/V4_8_COMPLETION/EXECUTION_RUNBOOK.md`
6. The current stage's sprint and relevant accepted ADRs.

The owner instruction on 2026-12-08 is to attempt V4.4 through V4.8 on this
branch without routine interruptions, then present the completed work for
review. This explicitly supersedes prior V4.5+ activation holds for this
mission. Numerical, evidence-integrity, and dependency gates still apply.

## Work continuously through the authorized scope

- Implement, test, diagnose, repair, and advance to the next stage after its
  internal gates pass. Do not stop after a plan, one fix, one commit, or one sprint.
- Use subagents for independent implementation or review when available. Give
  them distinct file ownership and integrate their work before running gates.
- Resolve ordinary implementation choices from the contracts and record them.
  Dependencies, local reversible changes, commits, and pushes to the mission
  branch are authorized. Do not request routine stage-by-stage approval.
- Preserve progress in `progress.json` and `RUN_LOG.md` at meaningful commits
  and before any runtime/context limit. On resumption, inspect the actual tree
  and evidence, then continue the earliest unfinished dependency.
- If an external capability genuinely blocks work, finish independent work,
  retain an exact reproducer, and mark the affected stage blocked. A platform
  timeout is an incomplete attempt, not V4.8 completion.
- Keep work on the branch declared by the active mission or its explicitly
  recorded continuation. Finish with review materials and a draft PR if available;
  do not merge into `main`, tag a release, or describe owner review as complete.

## Scientific scope and invariants

- Planar 2R; certified monotone transmission branches; mounted physical
  coordinates; the same U -> Q -> X geometry across all four columns.
- Preserve accepted rank thresholds, certification rules, and historical task
  contracts. Adopt new prospective configs explicitly before their experiments.
- Shared physical tasks are primary. Capability-normalized tasks are separate.
  Compare identical physical references across arms; keep raw demand and any
  normalized rate/effort scaling visible.
- Unit rate/effort budgets are scientific normalization, not motor models.
- Null, adverse, and inconclusive results are valid. Never select mechanisms,
  tasks, exclusions, scales, or stopping rules to favor an observed effect.
- Never silently remove failed trials, count grid cells as independent
  mechanisms, pool incompatible task modes, or equate a smoke with production.
- Obstacles, 3R/6R, dynamics, hardware, mechanism optimization, and historical
  campaign restarts remain outside this mission.

## Evidence and output protection

- Every baseline result tree in `mission.json` is immutable, including all
  descendants. Preserve historical closeout notes as provenance.
- All production writers use the same path/source preflight. Reject protected
  roots, descendants, ancestors that could contain them, and symlink aliases.
  Fresh generation rejects occupied roots. An explicit resume operation may
  append only missing work in a positively identified incomplete package after
  checking source/config/bank identities and every completed-shard hash. It may
  not overwrite completed shards or reopen a completed package. Validate before
  creating directories or writing files.
- Delete-and-recreate is allowed only through explicit isolated test roots,
  never through a production CLI flag, environment switch, or dirty bypass.
- Extend the guard for newly authorized sibling roots; do not weaken it.
- Commit source/configuration first, generate from a clean source commit,
  independently verify, then commit evidence separately. Record source and
  evidence identities without circular self-hashing.
- Never patch generated scientific data or frozen HTML in place. Corrections
  create a separately identified derived package with predecessor provenance.

## Validation and handoff

- Keep core algorithms in the package, not only scripts/notebooks/viewers.
- Add mathematical, boundary, failure, and adversarial tests where behavior
  warrants them. Run focused gates after changes and full regressions at stage
  closeout and on the final committed candidate.
- Update lifecycle assertions to the new owner authorization without removing
  frozen-evidence, path-protection, or scientific correctness checks.
- Do not use runtime shims, fake optional libraries, silently skipped required
  tests, altered rank thresholds, or permissive tolerances to obtain a pass.
- Record actual commands, environment, exit statuses, failures, and skips.
  A new checker or a passing package check is not evidence that the science ran.
- Completion requires the implemented software, required experiments, verified
  artifacts, claim ledger, reproducibility instructions, and V4.8 review packet.
  Report code-complete/evidence-incomplete explicitly if that is all achieved.
