# V4.8 execution log

## Package preparation — 2026-12-08

- Owner authorized an attempt from the current state through V4.8 without
  routine stage approval, followed by review.
- Base: `64cdc0822b4775368f530955dc146e1ec2a29ef6`.
- Branch: `codex/v4.8-completion-drive`.
- Prepared mission instructions, stage contracts, prospective defaults, frozen
  evidence inventory, and review criteria. No new research results generated.
- First implementation action: bootstrap the real environment, establish the
  baseline gates, reproduce and repair the five V4.4 findings.
- Package validation: nine focused preparation/lifecycle tests passed, scoped
  Ruff and formatting passed, and the read-only package/frozen-tree check passed.
  See `PACKAGE_REVIEW.md` for commands, scope, and limitations. These checks do
  not close any research stage.

## Append one entry per meaningful implementation/checkpoint

Use the following fields; do not fill unexecuted checks with predicted success.

```text
Date/time (timezone):
Stage/work package:
Source commit:
Evidence commit/package digest, if any:
Changes and scientific decisions:
Exact commands and exit statuses:
Tests: passed / failed / skipped, with skip reasons:
Artifact verification and visual observations:
Resource use / remaining matrix:
Open defects or external blocker:
Next concrete action:
```

Source identity should refer to the clean implementation/configuration commit
used by a run. Record the later evidence commit in this log or a separate index;
do not put a package's own eventual commit hash into its self-hashed files.

## Execution checkpoint — 2026-12-08 16:23 PST

- **Stage/work package:** V4.4 corrective review and V4-406 implementation,
  in progress. V4-400–V4-405 remain baseline-complete by their retained
  readouts, subject to the five newly registered corrective findings.
- **Source commit:** branch preparation HEAD `658a1e31`; implementation changes
  are not yet committed and no production generation has begun.
- **Environment:** Apple M4 Max (14 cores, 36 GB RAM), about 3.3 TiB free;
  full checkout; evidence runtime `venv/v48-py311/bin/python`, Python 3.11.15,
  editable project install, OMPL 2.0.1. Ruff 0.17.6 and mypy 2.4.1 were added
  to this isolated environment. The OMPL probe found the principal required
  planners, but its required `sampler_allocator` feature reported
  `missing_symbol`; optional PDST and precomputed sampling are unavailable.
- **Checkout protection:** all 14 protected Git tree IDs and both frozen
  contract blob IDs match `mission.json`. The package checker passes. One
  ignored 138 MB historical V4.2 `geometry_samples.jsonl` and one `.DS_Store`
  were present inside protected roots before execution; both were moved without
  byte changes to ignored `diagnostics/v4_8_checkout_quarantine/`. Recorded
  SHA-256 values are `4d0572581692b728281bb66435b17386d7d3d284b8d3edbfd05add6d2eb4a56a`
  and `7d022a00578c5ea5fcd1296bf030262170a1f529f79a0dd9d88e9adc7582c048`.
- **Baseline commands and outcomes:**
  - `python` was unavailable on the shell path; an initial invocation of the
    package checker therefore exited 127. The recorded Python 3.11 executable
    is used below.
  - `venv/v48-py311/bin/python scripts/check_v4_3a_quality.py` — exit 0.
  - `venv/v48-py311/bin/python scripts/check_v4_4_quality.py` — exit 0.
  - `venv/v48-py311/bin/python -m pytest -q tests/v4/test_v4_4_tracking_tasks_406.py`
    — 33 passed, exit 0.
  - Initial `tests/v4/test_v4_4*.py` under a hidden `.venv` editable path —
    116 passed / 2 failed; both failures were CLI `--help` subprocess imports,
    not scientific assertions. Rebuilding the Python 3.11 environment under
    non-hidden `venv/` repaired the import; the two exact tests then passed.
  - `verify_v4_2b_artifact.py` — exit 0, 55,539 rows, files digest
    `ce7bbea03c9ac9ea77bad761e371d5abcd96965e7aa55daf76269ee51469be9a`.
  - `verify_v4_3_artifact.py` on historical, corrective, and follow-up roots —
    all exit 0 with 55,539 rows each and files digests `a7abec...4218`,
    `711608...42f4`, and `124d6c...b7d6` respectively.
  - `scripts/check_v4_8_completion_package.py` — exit 0 after checkout
    quarantine; this checks package structure and locks, not scientific
    acceptance.
  - A read-only V4.4 smoke/atlas verification was accidentally started while
    the F44-01 verifier source was being edited concurrently and failed on an
    intermediate residual check. It is not an accepted gate or a statement
    about retained evidence; the final integrated verifier will be rerun.
- **Implementation now present in the worktree:** F44-01, F44-04, and F44-05
  repairs with adversarial controls; F44-02/F44-03 are still under independent
  implementation. A stateful actuator-Euler tracking kernel now reevaluates
  live U→Q→X geometry each step, retains raw commands/residuals/boundary events,
  distinguishes report-only and uniform scaling, and has constant-J, rank-loss,
  nonzero-feedback, boundary, command-jump, and first-order refinement tests.
  The prospective tracking matrix is frozen at 768 smoke runs, 36,720 base
  study runs, and 4,080 additional refinement runs. No result root exists.
- **Tests added so far:** 14 tracking kernel/config tests pass; two retained-source
  selection/live-execution tests pass. The first real retained diagnostic run
  terminated honestly with `domain_boundary_exit` after 51 accepted steps; it
  was not retained as production evidence.
- **Open defects/blockers:** the six pre-existing root-level V4.3/V4.406
  artifacts remain untracked and will prevent clean-source generation until
  preserved outside the repository. This is a checkout condition, not a
  scientific blocker. No stage is internally complete yet.
- **Next concrete action:** integrate all five corrective patches and the common
  mission guard; finish tracking generation and independent verification;
  run focused/full V4.4 gates; commit source/config; then generate only the
  registered corrective atlas, tracking smoke, and full tracking study.

## Execution checkpoint — 2026-12-08 16:45 PST

- **Stage/work package:** V4.4 corrections and V4-406/V4-407 source
  integration, still in progress. No canonical result root has been created.
- **Source commit:** not yet committed; generation remains intentionally held
  until the integrated source/config/test gate is clean.
- **Corrective implementation:** F44-01 through F44-05 are implemented with
  focused adversarial tests. The corrective config/writer uses the exact
  mission-registered root and the shared production guard twice before its
  first write. An authentic isolated one-case package (3,267 rows / 78,408 IK
  requests) passed the independent corrective verifier. The combined writer,
  verifier, F44-02/F44-03, F44-04/F44-05, and historical-atlas slice passed
  47 tests in 350.05 seconds; the final full immutable-atlas compatibility
  pass is still running and is not recorded as passed yet.
- **Shared production protection:** the mission-wide guard validates all 16
  frozen Git locks, an exact registered result root, a clean committed source,
  config/bank/task/campaign identity, and append-only shard resume hashes. Its
  focused suite passed 23 tests; a combined tracking/protection slice passed
  39 tests. All nine new mission roots are now explicitly reviewable in
  `.gitignore` without broadening predecessor paths.
- **Tracking implementation:** the real retained-start runner, prospective
  768-run smoke / 40,800-run study matrix, per-case deterministic gzip shards,
  atomic manifest completion, interruption/resume journal, summary/failure/
  refinement reports, and thin bounded CLI are implemented. The writer/CLI
  review passed 62 combined tracking tests plus Ruff, formatting, and strict
  mypy. A discovered inventory defect that excluded any nested file named
  `manifest.json` was repaired; only the root completion marker is excluded,
  and an undeclared nested manifest now fails an adversarial test.
- **Independent tracking verification:** a read-only verifier now infers scope
  from the manifest, reconstructs the exact task matrix and retained starts,
  checks inventory/resume/config/source identities, recomputes references,
  inverse/rate algebra, Euler transitions, metrics, summaries, failures, and
  refinement records, and can re-evaluate every stored U state through live
  mounted geometry. Ruff and strict mypy pass. Its first authentic retained
  result positive control passed with the honest `domain_boundary_exit`
  outcome after 52 retained step evaluations; independent mutation tests and
  package-level review remain in progress.
- **Checkout cleanup:** the six pre-existing root-level V4.3/V4.406 bundles
  (about 35 MB total) were hashed and moved without byte changes to ignored
  `diagnostics/v4_8_checkout_quarantine/preexisting_root_artifacts/`. They are
  recoverable there and no longer prevent the clean-source preflight. Nothing
  was deleted.
- **Open defects/blockers:** no external blocker is known. Final integrated
  V4.4 tests, full-corpus compatibility, source commit/push, and all three
  canonical V4.4 evidence runs remain mandatory and unexecuted.
- **Next concrete action:** finish verifier/full-corpus review, run integrated
  V4.4 and repository gates, commit and push source, then generate and verify
  corrective atlas, tracking smoke, and full paired tracking evidence in that
  order with separate evidence commits.

## Execution checkpoint — 2026-12-08 17:29 PST

- **Stage/work package:** V4.4 source hardening remains in progress. No
  canonical result root has been created and no generation gate is being
  claimed.
- **Source commit:** still uncommitted. The source-before-generation rule
  remains enforced by the common production guard.
- **Historical compatibility attempt:** the first full immutable 17-case atlas
  verification was bounded and terminated after 37:03 (exit 143) while parsing
  case 16/17. It had emitted no semantic failure, but retained all nested rows,
  reached 14.8 GB, and spent sampled time in Python garbage collection. This is
  recorded as incomplete, not passed. The replacement streaming aggregate
  exactly matched the frozen `aggregate.json` over 55,539 rows and 1,332,936
  IK requests with a measured peak RSS of 71,090,176 bytes; 48 focused tests
  passed in 132.99 seconds. A complete full-algebra verifier rerun is still
  required.
- **Tracking storage/science correction:** measured samples projected the old
  per-case study shard above GitHub's 100 MiB file limit. Before freezing any
  outcomes, the bank was changed to the deterministic case-by-mechanism axes:
  12 smoke shards of 64 runs and 51 study shards of 800 runs, with a frozen
  90,000,000-byte ceiling. Total denominators remain 768 smoke runs and 40,800
  study runs. Capability-normalized trajectories remain separate per-arm
  results; only common-physical, exact shared tasks enter common-success paired
  comparisons, as required by ADR-034.
- **Crash/production protection:** resume schema v2 durably declares one
  pending shard before writing. Recovery handles an incomplete temp, a fully
  published shard before journal adoption, and the final manifest hard-link
  micro-window. Candidate scientific rows are exhaustively revalidated before
  adoption; hashes are rechecked immediately before mutation. Mission branch,
  clean source, frozen locks, exact roots, parent symlinks, and changed bytes
  fail closed. Focused outcomes: 32 production-guard tests and 11 writer tests
  passed.
- **Additional adversarial findings repaired:** structurally valid noncanonical
  configs are rejected; corrective and tracking evidence are bound to existing
  source commits; required reference provenance is recomputed; F44-01 no longer
  applies a blanket near-singular tolerance; aggregate modes/timesteps and
  failed survivors are not pooled; refinement triplets now require the same
  retained start and controller/reference contract.
- **Open work, not accepted gates:** the corrective production writer still
  needs its bounded-memory implementation; terminal-event payloads and full
  corrective coverage/cases metadata are under independent adversarial
  hardening. The full V4.4 test/repository gates, source commit/push, corrective
  package, tracking smoke, and tracking study are all unexecuted.
- **Next concrete action:** finish those source repairs, rerun focused plus full
  immutable/repository gates, commit and push the clean source revision, then
  begin canonical generation in the runbook order.

## Execution checkpoint — 2026-12-08 18:11 PST

- **Stage/work package:** V4.4 corrective source and V4-406/V4-407 tracking
  source remain in progress. No canonical corrective or tracking result root
  exists, and no V4.4 completion claim is being made.
- **Source commit:** still uncommitted. Canonical generation remains blocked by
  design until the final integrated source gate passes and the source/config
  revision is committed and pushed.
- **Immutable compatibility gate:** the complete historical atlas command
  `venv/v48-py311/bin/python scripts/generate_v4_4_velocity_atlas.py --verify`
  exited 0 over all 17 cases. It retained the frozen files digest
  `2afeea5bd941a639ba3cbd38ac5b03c3d10138ccf67f64a9022c337e1c50abea`,
  55,539 rows, 18,513 paired samples, 1,332,936 IK requests, zero typed
  failures, and zero silent drops. This supersedes the earlier incomplete
  memory-heavy attempt.
- **Bounded artifact handling:** the corrective writer now operates one case at
  a time; corrective inspectors are 11 deterministic case/block shards with
  exact raw-gzip canonicality checks; atlas JSONL, metadata, HTML, inventory,
  and package traversal have explicit bounds. Authentic maximum historical
  atlas record size was measured at 102,063 bytes, below the frozen 1,000,000
  byte record ceiling. Padding, multiple gzip members, missing newlines, blank
  records, oversized metadata, and oversized members are adversarially
  rejected.
- **Tracking hardening:** the case-by-mechanism topology, unconditional status
  denominators, common-physical-only pairing, exact retained-start refinement,
  live terminal-event reconstruction, and append-only pending-shard protocol
  are implemented. Focused bounded-read tracking tests passed 56 cases with
  Ruff and strict mypy clean before the final audit extension.
- **Remaining source work:** independent review found that resume must reject
  undeclared members before any append and that metadata/case iterators need
  exact row-count ceilings in addition to per-record byte ceilings. That final
  patch and its adversarial tests are in progress; integrated V4.4, repository,
  package, and lock gates have not yet been rerun on the settled tree.
- **Next concrete action:** finish the exact bounded resume inventory/count
  patch, run all source gates, commit and push source, then generate and verify
  the corrective atlas, tracking smoke, and tracking study as separate evidence
  commits.

## Execution checkpoint — 2026-12-08 20:42 PST

- **Stage/work package:** the settled V4.4 corrective-atlas and
  V4-406/V4-407 tracking source gate is complete. V4.4 remains in progress
  because the three registered canonical packages have not been generated or
  verified. Their result roots are still absent.
- **Source commit:** still uncommitted at this checkpoint. No canonical
  generation has run. The next action is the required source/config commit and
  push before any result-root creation.
- **Settled V4.4 gates:** the integrated V4.4 suite passed 311 tests in
  434.67 seconds. `scripts/check_v4_4_quality.py` passed Ruff, formatting, and
  strict mypy for the 37 registered files; the completion package checker and
  strict JSON/config checks passed. The complete immutable 17-case atlas
  verification remains the accepted compatibility result recorded above:
  55,539 rows, 18,513 pairs, 1,332,936 IK requests, zero typed failures, zero
  silent drops, and files digest
  `2afeea5bd941a639ba3cbd38ac5b03c3d10138ccf67f64a9022c337e1c50abea`.
- **Repository regression attempts and repair:** the first whole-repository
  run was terminated with exit 143 after a confirmed native OMPL PRM deadlock
  at about 46%. Sampling showed the main PRM thread held the Python GIL while
  waiting on the roadmap mutex and the OMPL solution thread held that mutex
  while waiting to reacquire the GIL. The failing path was the nine-goal
  V3.6B planar-2R visual-audit query. A later diagnostic rerun was deliberately
  interrupted at 148 passing tests (exit 2) while selected-trace semantics were
  being corrected; neither interrupted run is an accepted gate.
- **OMPL repair:** multi-goal PRM now freezes the represented goal set once,
  evaluates deterministic single-goal sessions sequentially, selects the
  minimum-cost exact success, and preserves aggregate budgets, checks,
  candidate identities, attempt statuses/costs, and one unambiguous selected
  final trace. Single-goal behavior is unchanged. Focused OMPL gates passed:
  the former hang (1 test), full V3.6B (9), V3.5 plus the V4.2C worker (23),
  V3.6A plus the process worker (8), and trace/deadlock coverage (13).
- **First completed repository run:** 1,846 tests passed and one failed in
  1,724.69 seconds. The only failure was the frozen lint gate because the
  installed untyped OMPL wheel exposed 381 mypy findings versus the inherited
  ceiling of 379. A pristine `HEAD` export reproduced the same 381 findings,
  proving this was environment-sensitive rather than a new V4.4 error. The
  narrow optional-import annotation at `ompl.util` removes exactly its
  `unused-ignore` and `import-untyped` pair; the frozen baseline was not raised.
  Full no-incremental mypy then returned exactly 379 errors in 67 historical
  debt files, and the focused lint-baseline file passed 3 tests.
- **Final repository gate:**
  `venv/v48-py311/bin/python -m pytest -q` exited 0 with 1,847 passed and one
  existing matplotlib tight-layout warning in 1,740.98 seconds (29:00). OMPL's
  nanobind binding emitted its known nonfatal interpreter-shutdown reference
  leak report after pytest had passed; this remains recorded as an external
  binding diagnostic, not hidden as a clean shutdown.
- **Independent precommit review:** no code, security, bounded-I/O,
  scientific-accounting, guard-path, or scope blocker was found. The review
  confirmed exact registered roots, fail-closed source/lock checks,
  append-only tracking resume, case-bounded corrective writing, and absence of
  canonical result roots. Corrective generation is intentionally fresh-only
  and must run uninterrupted; browser/layout acceptance remains pending until
  the generated package exists.
- **Next concrete action:** commit and push this settled source/config/test
  revision; confirm a clean committed checkout; generate and independently
  verify the corrective atlas; commit and push that evidence; repeat for
  tracking smoke and then the full tracking study.

## Source freeze — 2026-12-08 20:45 PST

- **Stage/work package:** V4.4 corrective-atlas and tracking source freeze.
- **Source commit:** `dd7e40536b0fe7bc0ebb828999c392516ed7e7d8`
  (`Complete V4.4 corrective atlas and tracking source gate`).
- **Publication:** pushed successfully to
  `origin/codex/v4.8-completion-drive`; the worktree was clean immediately
  after the commit and push.
- **Evidence state:** the corrective-atlas, tracking-smoke, and tracking-study
  canonical roots remained absent. No production generation had begun at this
  checkpoint.
- **Next concrete action:** commit and push this source-identity checkpoint,
  re-confirm the common production preflight on a clean committed checkout,
  then run the fresh-only corrective-atlas generator without interruption.

## Corrective-atlas evidence — 2026-12-08 21:39 PST

- **Stage/work package:** V4.4 five-finding corrective atlas; generated and
  independently verified. V4.4 remains in progress because tracking smoke and
  the full tracking study are still unexecuted.
- **Generation revision:** `c880af3b08af2e24ea9489883e6d9d7f3745d4ef`;
  implementation source commit recorded in mission state as
  `dd7e40536b0fe7bc0ebb828999c392516ed7e7d8`.
- **Evidence root/digest:**
  `results/v4_review/v4_4_velocity_atlas_corrective`, files digest
  `308a8537810c606783ae1a82916ef80f8237f2e00b5ae2ed1aeb99ab51b9757f`.
  The root contains 710 inventoried files plus `manifest.json` (711 physical
  files, about 1.7 GB).
- **Generation command:**
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_atlas_corrective.py`
  — exit 0. The fresh-only writer completed all 17 cases with 55,539 rows,
  18,513 paired samples, 1,332,936 IK requests, zero source failures, and zero
  silent drops. Matplotlib used a writable temporary cache because the default
  user cache was unavailable; this was a performance warning only.
- **Independent verification command:**
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_atlas_corrective.py --verify`
  — exit 0. The verifier independently reproduced the digest and exact counts,
  found 18,513 rows per arm, zero typed failures, zero silent drops, and status
  counts 53,856 regular / 561 near-singular / 1,122 bounded-rank-deficient.
- **Rendered review:** a localhost-only browser review confirmed the index
  displayed all 17 cases and exact nonclaim/count text; a case page rendered
  the corrected grid orientation and primary/diagnostic plots without clipping;
  the bounded `i_00_02` inspector loaded exact stored data for `(i,j)=(0,0)`.
  Changing its metric to directional ray speed and its rate policy to uniform
  scaling updated the table and raw record consistently, including scaled
  commands, residuals, and per-arm statuses. All requested report assets
  returned HTTP 200; the browser's optional favicon request alone returned 404.
- **Scientific result disposition:** this is a derived corrective package over
  the unchanged frozen V4.2B snapshots, not a reselection. It reports normalized
  actuator-coordinate comparisons, not motor ratings, and makes no trajectory,
  dynamics, application, or inferential claim. Observed policy/status counts are
  retained as outcomes, not promoted to a completion threshold.
- **Evidence commit:** pending in the current worktree at this checkpoint.
- **Next concrete action:** commit and push this verified corrective package and
  checkpoint, confirm a clean committed checkout, then generate and independently
  verify the 768-run tracking smoke package.

## Corrective evidence freeze — 2026-12-08 21:42 PST

- **Evidence commit:** `5d79df7b9b091d354c0de3528ef8c6983565a624`
  (`Add verified V4.4 corrective atlas evidence`).
- **Publication:** pushed successfully to
  `origin/codex/v4.8-completion-drive`; the worktree was clean immediately
  after the evidence commit and push.
- **Next concrete action:** commit and push this evidence-identity checkpoint,
  re-confirm the clean-source production guard, then generate and independently
  verify the registered 768-run tracking smoke package.

## Tracking smoke failed attempt — 2026-12-08 21:46 PST

- **Stage/work package:** V4-406/V4-407 tracking smoke, failed before the first
  scientific row. This is a source-gate failure, not a completed or
  inconclusive campaign.
- **Attempt revision/command:** revision
  `3ca0cf5cc5469f6db24c50ee4e357008ed9173eb`;
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_tracking.py --scope smoke`
  — exit 1 after about six seconds.
- **Failure:** the first fourbar shard reached retained start
  `span_j1_095_j2_095__q_0016_0016` and raised
  `V4_4ArtifactError: live tracking start inherited rank changed`. The package
  contained zero scientific rows and zero completed shards.
- **Diagnosis:** retained and live U→Q→X matrices were equal under the frozen
  replay tolerance and had identical shape, integer rank, required full rank,
  full-rank flag, rank-tolerance policy, and near-singular status. The exact
  rank-report dictionary comparison nevertheless rejected last-bit SVD
  diagnostics: retained `sigma_min=1.006866201874029e-12` versus live
  `1.0068732805675455e-12`, with both reports rank 2 and near-singular. A full
  prospective-bank audit of 1,377 rank-report comparisons found zero discrete
  rank/status/policy mismatches; maximum singular-value absolute drift was
  `4.44e-16`, tolerance drift `1.97e-31`, and finite condition-number relative
  drift `1.45e-4` from ill-conditioned amplification. The independent verifier
  had the same overstrong raw-dictionary comparison.
- **Failed-attempt retention:** the intact 4 KiB root, containing only
  `resume.json` and empty directories, was moved without deletion or reuse to
  `diagnostics/v4_8_failed_attempts/v4_4_velocity_tracking_smoke_20261208_rank_mismatch_3ca0cf5c/`.
  The ledger SHA-256 remained
  `17cab2ac17279ee9c85b03022c7fabb498f6a8e699d21077bf876ce8c45f1329`;
  its identity records no completed shards and the pending first shard has no
  temp or target file. The canonical smoke root is absent again. Resume is not
  allowed after a source change and will not be used.
- **Repair contract:** preserve the existing Q/X/J numerical replay checks and
  exact rank policy/discrete/status semantics while treating singular values
  and condition number as recomputed floating diagnostics. Add the real
  near-singular retained-center regression plus mutations for rank, required
  rank, full-rank/status, and policy changes. Apply the same semantic replay
  guard in generation and independent verification; do not change the frozen
  rank threshold.
- **Next concrete action:** implement and independently test that narrow source
  repair, rerun V4.4 quality and relevant integrated gates, commit and push the
  new source revision, then start a fresh smoke campaign at the canonical root.

## Tracking rank-replay source repair — 2026-12-08 21:57 PST

- **Stage/work package:** V4-406/V4-407 production repair complete in the
  worktree; fresh smoke retry has not started.
- **Repair:** generation retains the existing Q/X/J replay checks and now
  requires exact shape, integer rank, required full rank, full-rank decision,
  rank-tolerance policy provenance, and U→X physical rank class for all live
  starts. Numerical rank cutoffs replay with relative tolerance `1e-12` and
  zero absolute tolerance. Continuous singular-value and condition-number
  diagnostics are no longer compared byte-for-byte. The independent verifier
  mirrors the live semantic comparison while still recomputing every stored
  report from its retained Jacobian and validating shape, required rank,
  singulars, cutoff-selected rank, full-rank flag, and condition value/status.
  The inherited `1e6` near-singular threshold and all scientific matrices are
  unchanged.
- **Adversarial controls:** the authentic fourbar center start now passes despite
  its measured SVD diagnostic drift. Mutated component rank, required rank,
  full-rank decision, numerical cutoff, rank-policy provenance, physical-status
  threshold crossing, and stored condition value are rejected.
- **Exact checks:**
  - `venv/v48-py311/bin/python -m pytest -q tests/v4/test_v4_4_tracking*.py`
    — 131 passed in 32.54 seconds, exit 0.
  - `venv/v48-py311/bin/python -m pytest -q tests/v4/test_v4_production_guard.py`
    — 37 passed in 8.19 seconds, exit 0.
  - A read-only exact production stream for the first case/fourbar executed 33
    runs and crossed `span_j1_095_j2_095__q_0016_0016`; it retained 30 `ok`,
    two `domain_boundary_exit`, and one `path_undefined` outcomes, exit 0.
  - `venv/v48-py311/bin/python scripts/check_v4_4_quality.py` — exit 0:
    Ruff clean, 37 files formatted, and strict mypy clean on 16 sources.
  - Completion package check, strict progress JSON parse, and
    `git diff --check` — all exit 0.
- **Production state:** the canonical smoke root remains absent; the failed
  attempt remains unchanged in ignored diagnostics. No resume will be used.
- **Next concrete action:** commit and push this repaired source and checkpoint,
  confirm a clean committed checkout, then begin a fresh 768-run smoke campaign.

## Tracking rank-replay source freeze — 2026-12-08 22:02 PST

- **Source commit:** `ff9840b452248532972599d0d21028c511368ade`
  (`Fix V4.4 tracking rank replay semantics`).
- **Publication:** pushed successfully to
  `origin/codex/v4.8-completion-drive`; independent scientific review reported
  no blocker in the repair or its adversarial coverage.
- **Production state:** the canonical smoke root remained absent. The prior
  zero-row failed attempt stayed intact in ignored diagnostics and is not a
  resume candidate.
- **Next concrete action:** commit and push this source-identity checkpoint,
  re-confirm a clean committed checkout, then run the fresh 768-run smoke
  generator and its independent verifier.

## Verified tracking smoke evidence — 2026-12-08 22:08 PST

- **Stage/work package:** V4-406 deterministic tracking controls and the
  distinctly labeled V4-407 preflight smoke are complete. This smoke does not
  complete or substitute for the full paired tracking study.
- **Generation revision:** `98c79b2136c5bc16484b7f77ddc89cf28c2503c7`,
  the pushed tracking source-identity checkpoint. The checkout was clean, the
  canonical smoke root was absent, and the completion-package checker passed
  before generation. The quarantined zero-row failed attempt was not resumed
  or reused.
- **Generation command:**
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_tracking.py --scope smoke`
  — exit 0. The registered package contains 768 unique runs across four cases
  and three mechanisms, 44,147 retained timestep records, and no silent drops.
- **Independent verification command:**
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_tracking.py --scope smoke --verify`
  — exit 0 with deep live geometry enabled at stride one. The verifier found
  all four declared cases, exact expected/observed run counts, matching raw and
  summary trajectory rows, and package digest
  `452b7fc0f6c609d720683ee30dd13f1051d4cbd94980eb32353cc254e54905f2`.
- **Observed outcomes:** 426 full-duration `ok` runs and 342 typed terminal
  outcomes: 22 `domain_boundary_exit` and 320 `path_undefined`. These are
  retained scientific outcomes, not hidden failures. Each mechanism has 256
  attempts; each of the four declared policies has 192 attempts; the
  `common_physical` and `capability_normalized` modes each have 384 attempts.
- **Evidence inventory:** 24 manifest-inventoried files plus `manifest.json`
  (25 physical files, about 17 MB). The source bank digest is
  `ce7bbea03c9ac9ea77bad761e371d5abcd96965e7aa55daf76269ee51469be9a`
  and the frozen smoke task-bank digest is
  `058177f94b584a26a98e0a0f24f8277deb1b678905c363999881f4804fa26ffc`.
- **Scientific disposition:** the smoke establishes executable controls,
  complete accounting, typed boundary behavior, and independent replay. It is
  not a population result and makes no full-study claim.
- **Next concrete action:** commit and push this verified smoke evidence and
  its identity checkpoint, then execute the fresh registered 40,800-run study
  from the resulting clean committed checkout and independently verify it.

## Tracking smoke evidence freeze — 2026-12-08 22:10 PST

- **Evidence commit:** `5dff2f93c19ee5d10dbe07ebb787fecf9b5cba2f`
  (`Add verified V4.4 tracking smoke evidence`).
- **Publication:** pushed successfully to
  `origin/codex/v4.8-completion-drive`; the evidence commit contains the exact
  independently verified package digest recorded above.
- **Next concrete action:** commit and push this evidence-identity checkpoint,
  confirm the registered full-study root is absent on a clean checkout, then
  run the fresh 40,800-run study and its independent verifier.

## Full tracking study generation and source checkpoint — 2026-12-09 12:24 PST

- The full study generated from clean pushed revision
  `458286cc574290db836cdc1f2d27e47692fa4f66` with
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_tracking.py --scope study`
  (exit 0). The canonical root is
  `results/v4_review/v4_4_velocity_tracking_study` and the reported files digest
  is `b9ca85174109e5d9777e1356f8b138c3d4d255dc30fa0d7886dd7449a8487ec9`.
  All 17 cases and 40,800 runs were generated, with 3,794,474 retained timestep
  records. The generator reported 28,686 full-duration completions,
  1,914 domain-boundary exits, and 10,200 path-undefined outcomes.
  The refinement report retained 2,040 triplets, 117 divergence flags, and
  124 status-change flags. These counts are pending independent verification.
- The independent verifier started with
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_tracking.py --scope study --verify`.
  It uses deep geometry replay at stride one. Check the running process or
  repeat read-only verification if interrupted. The generated package remains
  uncommitted pending verification.
- V4.5 preparation work was checkpointed separately on the local
  `codex/v4.5-implementation-prep` branch at
  `6dd5aebef4807b62165ee7d1581b3b4abda01d04`. The contract, core flow,
  retained-source runner, and analysis checks passed (71 tests in 22.52 s).
  Completing the package-level verifier and bounded viewer is still required.
  Comparative V4.5 generation has yet to begin.
- Finish study verification and the V4.4 closeout, then integrate and test the
  V4.5 source checkpoint before freezing any V4.5 evidence.

## Tracking review and isolated source preparation — 2026-12-09 12:50 PST

- The full study verifier was active at the
  `span_j1_145_j2_150/fourbar` shard after 27 minutes on the same generated
  package. It had yet to return a verdict.
- The tracking and production-guard checks passed (168 tests, 43.38 s).
  `scripts/check_v4_4_quality.py` passed Ruff, formatting, and strict mypy.
  All 14 protected roots had exact baseline Git tree IDs and clean working
  copies. The tracking HTML index rendered the reported counts and keyboard
  navigation opened `validation.json`. Both requests returned HTTP 200.
  The browser also requested an optional favicon and received HTTP 404.
- The ongoing V4.5 work in the isolated checkout added paired metrics,
  split view payloads, and a package-level verifier. The preproduction
  design distinguishes numerical failures from event-sensitive boundary
  exits in adaptive selection and retains both members of coordinate-control
  disagreements. The complete writer/verifier integration check remains
  pending.
- Additional local preparation commits on `codex/v4.5-implementation-prep`
  are stage-specific and can be selected separately:
  - `65c4123ed60bd3a162b1adc110d1773ca97d254d` authors and replays the
    two prospective task banks and their geometry preflight.
  - `cfad76abc758706e63ce7fc30f76541d9311d9ea` adds the V4.6 shared
    four-column evaluator and join controls. Eleven authoring and evaluator
    tests passed.
  - `3f6384a3068e4af49cdb3a95e83d7fd8f4c72e9d` adds V4.7 population
    geometry, stratified allocation, and whole-pair inference. Eight focused
    tests passed.
  - `bf74972bd5d432e647933f721e7b4ecf3d01c63a` adds the V4.6 source-locked
    freeze command and planning calibration comparisons. Three focused tests
    passed.
  These commits record source and fixtures. The V4.6 bank has yet to be
  committed, and no integrated or population campaign has run.

## Tracking study refinement replay repair — 2026-12-09 13:16 PST

- The first full `--scope study --verify` run (deep geometry, stride one)
  exited 1 at the final derived refinement report comparison. It had
  completed raw trajectory replay, source locks, raw/summary and failure
  ledger checks, aggregate recomputation, and selection comparison.
  The exception was `V4_4ArtifactError: tracking refinement report mismatch`.
- Recomputing all 2,040 triplets found matching report structure, identifiers,
  terminal statuses, timestep classifications, and counts. BLAS norms in the
  verifier rounded 292 coarse-to-half and 274 half-to-quarter distances and
  432 corresponding ratios differently from the generator's `math.dist`.
  Maximum absolute distance differences were `2.78e-17` and `1.39e-17`;
  the maximum ratio difference was `5.68e-14`.
- The audit now uses the recorded binary64 Euclidean distance operation while
  independently reconstructing each triplet and requiring exact report bytes
  after canonical serialization. A production-endpoint regression now
  passes and rejects an edited distance one ULP away. Independent read-only
  replay of the entire stored report passed exactly (2,040 triplets,
  117 divergences, 124 status changes). The writer, retained records, frozen
  numerical thresholds, and generated package digest remain unchanged.
- The focused tracking writer and verifier tests passed (60 tests, 8.93 s).
  V4.4 quality checks passed (37 formatted files and 16 strict mypy source
  modules). Commit the verifier-only source repair separately and rerun the
  full independent study verification from the retained study root.
- The isolated V4.5 source gate is now checkpointed at
  `331e87343a49f24ee0d9a50ce95f2e8edca8dc6f`, over the initial source
  checkpoint `6dd5aebef4807b62165ee7d1581b3b4abda01d04`. The combined
  flow suite passed 112 tests, followed by 21 affected tests after float64
  type corrections. The complete quality gate passed Ruff, formatting
  (28 files), and strict mypy (13 sources). Both V4.5 generation scopes remain
  unexecuted.
- Further isolated preparation includes the V4.6 joined-trial transport
  `21c59fec2d3f786c270e0e0a2ac5087015569ec9`, resolved calibration
  `098fd304c4f5d62f36046f5a328606de19fd1c3e`, real OMPL adapter
  `ecc6ed3e4e5aeea7220f0e2dbb3d19177fb86e91` and the V4.7 matrix
  `6b67c2489ce27096edbc2fdb781734d3039153da`. The combined V4.6/V4.7
  focused controls passed (31 tests, 27.18 s). Actual OMPL 2.0.1 bindings
  were available. The comparative calibration, integrated study, OMPL
  demonstration, and population matrices have not run.

## Full replay and regression checkpoint — 2026-12-09 13:27 PST

- The verifier-only repair was committed and pushed as
  `0f664de9c666ff2f44d280cd47c0e444e828ac7a`. At 13:17 PST the full
  `scripts/generate_v4_4_velocity_tracking.py --scope study --verify` replay
  and the full repository `python -m pytest -q` run started in the mission
  checkout using the `venv/v48-py311` interpreter under `caffeinate -i`.
  The replay is still running. The regression has passed the prior OMPL
  deadlock and reached 54 percent without a reported failure. Collect the
  live results before recording either gate as passed.
- The canonical study root still has its original generated contents. Its
  evidence commit is pending a successful full replay. The prior browser
  observation applies to this retained root.

## Full repository regression passed — 2026-12-09 13:48 PST

- `/usr/bin/caffeinate -i venv/v48-py311/bin/python -m pytest -q` on
  `0f664de9c666ff2f44d280cd47c0e444e828ac7a` exited 0, with 1,855 passed
  in 1,846.43 seconds. It reported one inherited Matplotlib tight-layout
  warning and the OMPL nanobind interpreter-shutdown reference warnings
  (784 instances, five types, 119 functions). The full tracking artifact
  replay still has to finish.
- V4.5 preparation commits in application order are
  `6dd5aebef4807b62165ee7d1581b3b4abda01d04`,
  `331e87343a49f24ee0d9a50ce95f2e8edca8dc6f`, and
  `b4b5605bb383fc7143f6f65cd2a2065b5783efc3`. The last commit uses the
  existing state-match tolerance for inverse-realized Q Euler steps in the
  independent audit and keeps strict U Euler checks. Its 12 verifier tests,
  Ruff and strict mypy passed. Comparative flow generation remains pending.
- The isolated V4.7 source checkpoints now include complete geometry-bank
  authoring and validation
  `d24bd69558f5e27aae3c54e8d3272a3c905f31cf` (seven tests) and the shared
  per-policy evaluator with lossless sample transport
  `01a5222142a32911aaa9c50caeefb3d0af09529d` (nine tests). The tests include
  real local fixture trajectories and corrupted sample rejection. No
  production geometry bank, population calibration, pilot, production, or
  confirmation outcomes have been produced.

## Full V4.4 tracking replay passed — 2026-12-09 16:49 PST

- `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_4_velocity_tracking.py --scope study --verify`
  exited 0 with live geometry replay at stride one. The retained package has
  17 cases, 40,800 runs, 3,794,474 retained timestep records, and 12,114
  typed terminal outcomes. The independently reproduced digest is
  `b9ca85174109e5d9777e1356f8b138c3d4d255dc30fa0d7886dd7449a8487ec9`.
  Source `458286cc574290db836cdc1f2d27e47692fa4f66` generated the study.
  The repaired audit source is `0f664de9c666ff2f44d280cd47c0e444e828ac7a`.
  The immutable verification receipt is
  `verification/v4_4_tracking_study.json`.
- The verified counts include 28,686 full-duration completions, 1,914
  domain-boundary exits, and 10,200 path-undefined outcomes. The refinement
  report retains 2,040 matched triplets, with 1,799 stable nonincreasing,
  117 divergence flags, and 124 inconclusive status changes. The browser
  check opened the portable report index and validation payload before
  this numerical replay.
- Across the common-physical base matrix, 3,652 of 6,120 physical
  three-arm tasks completed in all three arms. For the common-physical
  counterclockwise circle with damping 0.05, uniform rate scaling, and
  `dt = 0.01`, the 102 of 153 common-success tasks had mean Cartesian RMS
  errors of 0.0122604, 0.0174942, and 0.00306970 for four-bar, matched
  gearbox, and identity respectively. This comparison describes that
  deterministic task stratum and retains its common-success denominator.
- The isolated V4.6 package source is checkpointed at
  `53b0dbc1bf318bf18f69667817de24d88bce0706` with 38 focused tests.
  Its scoped quality and command registry are at
  `ee921134c630320d52e847251cd03afa48528f60` (26 formatted files and
  15 strict mypy source modules). Apply the shared policy inventory from
  the two integrated application paths in `6b67c248` before the V4.6
  writer checkpoint. The V4.6 task and campaign freezes are pending.
- The V4.7 model freeze, phase persistence, and bounded campaign source
  are checkpointed at `6ad158defa5d4496c6791a42895d79739bc1eec4`,
  `6570f730ea9a4a95fe05ad9e2cb94948ec3e1f84`, and
  `1de65d4829199c2226bf4c80b93795fb8e89b3d9`. The V4.7 suite passed 42
  tests with scoped Ruff and strict mypy over 19 source files. These
  source checks establish no population or confirmation evidence.

## V4.4 internal closeout and V4.5 activation — 2026-12-09 16:50 PST

- The full tracking evidence and verification receipt were committed at
  `4c2209257379ff93c137489a8171aa2b283dfef7`. An independent Git-object
  readback matched all 65 package paths, every inventoried byte count and
  SHA-256, and the recorded digest. All 16 mission Git locks, including
  the 14 protected historical roots, passed.
- V4.4 quality passed again on the same repaired source after the
  full replay (37 formatted files, 16 strict mypy modules). The
  repository regression had already passed all 1,855 tests on that
  source revision. The separate corrective atlas, tracking smoke, and
  full tracking study are verified. V4.4 is internally complete.
- V4.5 begins with committed source integration and the registered flow
  smoke. The next evidence root is
  `results/v4_review/v4_5_potential_flow_smoke`.

## V4.5 committed source gate — 2026-12-09 16:52 PST

- The V4.5 source checkpoints landed on the mission branch as
  `9fcabcb5`, `fa9063af`, and `9d7b33f9`. The first scoped quality
  invocation reported one test formatting mismatch. Formatting commit
  `387e385ba4fc51a664f83063567b33500e258b69` corrected it; the source quality
  gate passed Ruff, formatting (28 files), and strict mypy (13 modules).
- `venv/v48-py311/bin/python -m pytest -q tests/flows tests/v4/test_v4_5_potential_flow*.py`
  exited 0 with 113 passed in 24.97 seconds. The package/predecessor lock
  checker also returned exit 0. Both registered flow roots were absent
  before generation.
- Start `scripts/generate_v4_5_potential_flow.py --scope smoke` from the
  clean checkpoint. The expected primary matrix has 5,832 retained
  field rows and 648 trajectory attempts. The separate read-only verifier
  and portable view check follow the generator.

## V4.5 smoke generation and rank-replay repair — 2026-12-09 17:09 PST

- `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_5_potential_flow.py --scope smoke`
  generated 5,832 field rows and 648 primary trajectories with exit 0.
  Generation revision `0fcff0d787e821c29353f4f89528a79730f1ee0f` was
  clean and pushed. The files digest is
  `df5644dc692717116db82bd5b7ed22b21ba71588d818dc8d7879305e53bcc027`.
  The producer reported 326 convergences and 322 timeouts.
- The first read-only `--scope smoke --verify` exited 1 on field
  `3cbaeedbb8a5387e5b484e58` in `span_j1_095_j2_095`. Its Q-to-X
  singular minimum changed from the retained `2.065059322098435e-12`
  to `2.0650478836225266e-12` under replay. This changed the computed
  condition number by about 5.5 parts per million. Both spectra selected
  full rank at the inherited cutoff and near-singular physical status.
- The independent audit verifies ordered retained singular values
  against the fresh SVD of each retained Jacobian, requires identical
  cutoff-selected rank, and verifies the condition number against the
  retained spectrum. Live geometry checks still independently enforce
  shape, rank, rank policy, and the inherited near-singular class.
  The producer, retained fields and trajectories, scientific thresholds,
  and recorded files digest remain unchanged.
- The focused verifier passed 13 tests, including the actual retained
  Q-to-X matrix and condition mutation. All 5,832 retained fields passed
  a read-only algebra check. The full quality script passed 28 formatted
  files and strict mypy over 13 modules. Repeat the entire independent
  smoke replay before committing the original evidence.

## V4.5 smoke browser outcome and study layout — 2026-12-09 17:14 PST

- The repaired full smoke verifier started from committed source
  `39c4767b4334856f24addcb3642c1c2ac311b585`. It is still running
  against the original uncommitted smoke output.
- A loopback browser check rendered the reported 5,832 fields and 648
  attempts. Keyboard navigation opened the canonical view index and
  `span_j1_095_j2_095`. The displayed U/Q/X trajectory panels shared
  axes across arms. Choosing `8,8|phi_x|u_covariant_q_control` refreshed
  the three canonical field and run identities and showed three timeouts.
  The HTML, CSS, JavaScript and requested JSON chunks returned HTTP 200.
  An optional favicon request returned 404.
- The browser displayed clipped explanatory text embedded in both smoke
  field plots. The prospective study layout moves those captions outside
  the vector viewport, keeps accessible figure descriptions, and labels
  all three mechanism colors. The four retained smoke payloads still
  render exactly as the original smoke renderer. The focused view tests
  passed 10 checks, and scoped Ruff and mypy passed. Inspect the study
  layout in its actual generated report after the study runs.

## V4.5 smoke paired-readout replay repair — 2026-12-09 17:31 PST

- The second full smoke verifier exited 1 with `paired readout mismatch`
  after replaying the retained field and trajectory checks. The original
  smoke root remains uncommitted with the generation files digest
  `df5644dc692717116db82bd5b7ed22b21ba71588d818dc8d7879305e53bcc027`.
- Independently rebuilding the paired readout from all 648 raw attempt
  summaries isolated seven last-bit discrepancies in 432 rows. Three
  occurred in the Q endpoint distance (maximum absolute difference
  `6.776263578034403e-21`) and four in normalized X endpoint distance
  (`2.117582368135751e-22`). The audit now independently repeats the
  recorded component-sum square-root operation for these two fields and
  retains exact verification. Fixed and adaptive refinement reports
  keep their NumPy norm calculation. No package output or threshold
  changed.
- The targeted regression uses retained Fourbar endpoint coordinates
  and rejects a one-step floating-point mutation. A read-only check
  reproduced all 432 paired rows exactly.
- The second replay reached about 10.3 GiB resident memory on the smoke.
  The audit now verifies one complete attempt at a time. It re-reads
  canonical streams per case for the view check and retains each run's
  digests, metrics and terminal identity without keeping its raw records.
  Live stride-one geometry, exact denominators, and byte-exact view
  reconstruction remain required. The complete smoke replay will also
  exercise this memory change against original data.

## V4.5 third smoke replay and study preflight — 2026-12-09 17:39 PST

- Committed and pushed the exact pair-distance and bounded reader fixes as
  `87bd00a44456c12111e74502aa58a27249e2dabe`. The merged verifier and
  visualization tests passed 26 checks. V4.5 quality passed all 28
  formatting checks and strict type checking over 13 modules.
- Started `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_5_potential_flow.py --scope smoke --verify`
  at 17:33 PST. The process is reading the unchanged smoke artifact.
  The current run's stdout and stderr are the host-local files
  `/tmp/v48_flow_smoke_verify_87bd00a4.json` and
  `/tmp/v48_flow_smoke_verify_87bd00a4.stderr`. Its measured resident
  size at about four minutes was 987,408 KiB. The final result is pending.
- Started a read-only calibration diagnosis from the same source at
  17:36 PST. It replays the fixed `(8,24)` start in the declared study
  bank at all three accepted timesteps and reports each classification
  to `/tmp/v48_flow_calibration_readonly_87bd00a4.jsonl`. It does not
  write the canonical study root or advance any evidence gate.
- Started the repository regression on verifier source `87bd00a4` with
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python -m pytest -q` at
  17:40 PST. The output paths are `/tmp/v48_flow_regression_87bd00a4.stdout`
  and `/tmp/v48_flow_regression_87bd00a4.stderr`. Its result is pending.

## V4.8 independent source preparation — 2026-12-09 17:40 PST

- The attached `codex/v4.5-implementation-prep` checkout now has
  review-packet source at `f2ad701745999eba61ef4278ad9195e0dac1ffd6`.
  Its predecessor commits `6a005707`, `a6cf36db`, `91bc1472`, and
  `1e4062de` cover monotonic population replay, the isolated reproduction
  entry point, source and claim authentication, and vector figures.
- Independent review reproduced a missing/duplicate refinement-readout
  acceptance and identified weak receipt binding and unrecoverable
  direct publication on a render error. Tests now reject those mutations.
  The prep quality gate passed Ruff, 21 formatting checks and 12 strict
  mypy modules. The V4.8 and integrated-readout tests passed 54 checks in
  that checkout. A task/mechanism inspector is still being implemented.
- These are source and fixture checks. There is no V4.5 study, integrated
  campaign, population study, or canonical V4.8 packet from the prep work.

## V4.5 exact presentation replay repairs — 2026-12-09 17:45 PST

- While the third full verifier ran, separate read-only checks rebuilt
  the smoke's aggregate and machine-readable metadata from all 648
  attempt summaries and 5,832 field identities. They match. The top-level
  HTML also matches. The README expected by the audit omitted the word
  `numerical` from the writer's `adaptive numerical refinements` label.
  The verifier now requires the exact retained label for both scopes.
- The view-only audit fully reconstructed all four canonical payloads
  from raw streams and then reported a case HTML mismatch. The verifier
  rendered from the machine-readable JSON after key sorting. The writer
  renders the prospective plot order before serialization, using U before
  Q in the first vector panel. The audit now renders from the independently
  rebuilt projection after requiring exact equality with the retained
  chunks. The regression writes and reads actual gzip and JSON shards.
- The focused artifact and visualization tests passed 29 checks. The
  README repair independently matches the original retained bytes. The
  view-only replay is repeating with the repaired order. These are audit
  code repairs and do not change any original smoke result files.

## V4.5 replay checkpoints — 2026-12-09 17:50 PST

- The third full smoke replay exited 1 after 985.03 seconds and reported
  the README label discrepancy already repaired in pushed commit
  `ed365b06c3df89f6d3572dffdf48ff41cdf82df6`. It reached the README after
  complete live field and trajectory replay, exact pair comparison, and
  matching scientific metadata.
- The separate repaired view check exited 0 on all four cases. Each
  case reproduced 1,458 field rows, 162 runs, and 486 inspector
  selections. All stored view files were compared with freshly rendered
  views from the raw records.
- A new complete smoke audit started on `ed365b06` at 17:46 PST with
  `/usr/bin/time -l` around the verifier. This timing wrapper returns 1
  in the sandbox even for `/usr/bin/true`, because its kernel-clock
  query is denied. The official status-capturing full replay therefore
  started at 17:50 PST with the verifier command directly under
  `/usr/bin/caffeinate -i`. Its stdout, stderr, and exact process status
  are `/tmp/v48_flow_smoke_verified_ed365b06.{json,stderr,exit}`.
- Started the exact-source repository regression the same way on
  `ed365b06` at 17:50 PST. Its outputs are
  `/tmp/v48_flow_regression_ed365b06.{stdout,stderr,exit}`. The earlier
  regression remains useful for diagnosis, with the timing-wrapper
  exit-code limitation described above.
- Later-stage source checks in the prep checkout passed 38 V4.6 and
  45 V4.7 tests, with both scoped quality gates. The V4.6 read-only
  geometry preflight found all 51 retained case/arm domains eligible.
  No V4.6 bank was frozen before the V4.5 internal gate.

## V4.5 retained stopping-event diagnosis — 2026-12-09 18:00 PST

- The read-only exact `(8,24)` calibration probe found same-success rows
  with larger finest discrepancies at their separately stopped endpoints.
  For `span_j1_145_j2_095`, Fourbar, `phi_q`, `q_euclidean`, stopping times
  were `6.400`, `6.415`, and `6.425`. Stopped Q discrepancies were
  `1.1218538920054755e-6` and `1.9501695689427834e-6`. The original
  stopped-endpoint classifier marked this triplet `refinement_diverged`.
- Independent live comparisons on the 640 equal-time samples through
  `t=6.39`, strictly before the first success event, found pointwise
  decrease for Q and X/L. The maximum Q discrepancy fell from
  `5.744187909861864e-4` to `2.8631024193437327e-4`; the X/L maximum fell
  from `5.626556425053358e-4` to `2.8044708377207816e-4`. The Fourbar
  covariant control also passed the same pre-event test. Both normalized
  finer maxima remain within `1e-3` and all three paths have zero
  retained potential increases.
- The study now requires an explicit stopping-event witness before it
  may classify an otherwise divergent same-success triplet as
  event-sensitive. It uses exact aligned pre-terminal states and the
  inherited tolerance and roundoff floor. Stable success alone never
  avoids the gate. The stop-time discrepancy and all raw endpoint fields
  remain visible, and the study reader reconstructs the witness from
  canonical trajectories. The fixed and adaptive presentation retains
  both assessment identities when the same start occurs in both banks.
- The original fixed calibration probe is still running. The registered
  study root remains untouched. Its acceptance requires accounting for all
  306 fixed triplets. Any unresolved divergence still blocks the primary bank.
- The analytical success fixture reproduces the endpoint reversal and
  is accepted only with the common-time witness. Altering one retained
  quarter-step Q state keeps the triplet divergent and invalidates the
  originally accepted report on independent replay. The combined V4.5
  and flow suite passed 122 tests and the full scoped quality gate passed.

## V4.8 inspector fixture — recorded 2026-12-09 18:00 PST

- Source checkpoint `fa98c01ab6a8a719bec86e3c6fe7bf99cfcec246` adds the
  inspector and a disjoint review preview in the prep checkout. All 56
  V4.8 tests passed, as did the scoped quality gate and a JavaScript
  syntax check. A prior reproduction-test run overlapped shared source
  edits and rejected the changed source identity. The clean test rerun
  passed.
- At 17:52 PST in an isolated fixture, keyboard submission opened
  `application::case_000::application_001::fourbar`. The browser showed
  six exact comparison IDs and typed flow time/travel timeouts. Changing
  the mechanism to the span-matched gearbox updated the loaded row IDs
  and removed the fixture's Fourbar timeouts from the display. The
  canonical source path was visible. This observed source fixture leaves
  the actual V4.8 campaign UI gate pending.

## V4.5 smoke independently verified — 2026-12-09 18:08 PST

- `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_5_potential_flow.py --scope smoke --verify`
  exited 0 at 18:08:24 PST on verifier source
  `ed365b06c3df89f6d3572dffdf48ff41cdf82df6`. The read-only audit used
  live geometry at stride one. It reproduced 5,832 fields, 648
  primary attempts, 811,600 states, 810,952 steps, and four case views.
- Generation source `0fcff0d787e821c29353f4f89528a79730f1ee0f`
  produced the unchanged 47-file inventory with digest
  `df5644dc692717116db82bd5b7ed22b21ba71588d818dc8d7879305e53bcc027`.
  The independent receipt is `verification/v4_5_potential_flow_smoke.json`.
  The separate earlier timed wrapper printed the same verified payload
  and had the documented sandbox clock-query exit status. The retained
  receipt uses the direct verifier's observed exit 0.
- The smoke reports 326 successes and 322 timeouts. All 216 Q-baseline
  and covariant-control pairs matched terminal status, and 126 both
  succeeded. Of 216 Fourbar versus span-matched gearbox pairs, 94 had
  common success. These denominators apply to the four-case smoke.
- Pushed study-only stopping-event source
  `b3de001fb615ee2e1d6ea7ea046b612a2383ec02`. On an authentic retained
  triplet the production and independent witness agreed byte for byte
  from 8,995 raw records. The fixed-start diagnostic remains in progress.

## V4.5 registered study source gate — 2026-12-09 18:13 PST

- Evidence commit `7a6e1136e90f2ad2ca7e713934fa90f7fe2677b1` is published.
  All 48 smoke package paths, including its manifest, match the retained
  bytes in the Git objects. The V4.8 reader authenticated the committed
  smoke receipt. The clean registered study preflight verified all 16
  mission Git locks with the study directory absent.
- The read-only study calibration completed 918 attempts over all 306
  fixed triplets. The original endpoint-only readout had 247 converged
  and 59 flagged triplets. All 59 resolved as stopping-event sensitivity
  on the common pre-terminal grids. None remained unresolved. The
  largest finer distances among these candidates were
  `0.00034495836555326065` in Q and `0.0003378941907056405` in X/L.
  The main read-only probe used 2,162.29 CPU seconds. These checks do not
  advance the canonical study evidence gate.
- The earlier overlapping repository regression reported 1,971 passes
  and one failure in `test_manifest_is_the_only_final_marker_and_is_declared_last`.
  The test was reading `inspect.getsource` while the writer file moved
  under an already imported module. The restored stable committed-source
  invocation of that test exited 0. Run a full regression against the
  same clean Python source used for study generation.
- From this clean checkpoint, start
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_5_potential_flow.py --scope study`.
  Host-local stdout, stderr, and exit status are
  `/tmp/v48_flow_study_generation.{json,stderr,exit}`. Completion
  requires the registered manifest and an independent exit-zero study
  replay. For an interrupted incomplete package, keep the generation
  revision pinned and consult the existing append-only resume command.
  The parallel source regression uses
  `/tmp/v48_flow_study_source_regression.{stdout,stderr,exit}`.

## V4.5 live study and replay source checks — 2026-12-09 PST

- The stable repository regression on study generation source
  `37642a718b9d5b273cfa9e71009d7ecc8a2d4fb5` exited 0 at 18:44 PST.
  It passed 1,977 tests in 1,848.59 seconds. The existing plot-layout warning
  and nonfatal OMPL cleanup diagnostics were visible. Exact outputs are
  `/tmp/v48_flow_study_source_regression.{stdout,stderr,exit}`.
- All 51 registered calibration shards and 17 registered field shards
  completed before the remaining primary trajectories. The independent
  read-only retained calibration audit exited 0 at 19:01 PST. It rebuilt
  306 triplets from 918 genuine attempts and recorded 247 converged and
  59 stopping-event-sensitive groups. The SHA-256 of `refinement.json` was
  `db77ee6894ed3a39795c4c7f4b9701af3ba96a87103898534e9505690c2e6498`.
  The separate live field precheck covered 24,786 rows in 17 cases.
- Isolated source checkpoint `faa90fbd6a4cab658772af233f71bbe6570b8116`
  adds bounded parallelism only for independent trajectory replay.
  Six workers replayed the committed V4.5 smoke at stride one in about
  five minutes, with exit 0 at 19:15:15 PST. The 585-byte verifier output
  matched the prior serial output exactly. Its SHA-256 was
  `f1336da1a97fa3adafde2a165926d9b95604c6eb6ca4ef3bd048fcc529882126`.
  The original smoke package and its receipt were preserved.
- At 19:21 PST the read-only primary replay precheck exited 0 against
  the first 18 completed registered primary shards. It checked raw
  geometry at each of 1,077,563 accepted states and verified 1,076,699
  step records over 864 attempts. These attempts had 439 successes and
  425 timeouts. The checked shard inventory SHA-256 was
  `7e304b4b8a1fa3f1149256bc245dc0d85d7a199d3c0006f708a143af4644453a`.
  These are the precheck denominators. Full package acceptance still
  requires the complete independent study replay and browser review.
- The isolated replay source passed 123 scoped tests and its Ruff,
  format and strict typing gate. An independent certified-arm fixture
  confirmed exact ordered serial and spawned summaries and rejection of
  mutated intermediate state, missing/extra attempts, and a nonempty
  shard declared empty.
- The first full replay-source regression in the restricted worktree
  exited 1 with 1,975 passes and three V4.2B lint wrapper failures. Ruff
  could not create its worktree cache and mypy reported an internal
  error with the default cache. The same three tests passed after
  directing both caches to writable host-local paths. The full retest
  with writable caches uses `/tmp/v48_flow_parallel_regression_v2.{stdout,stderr,exit}`.
- The full regression rerun on the unchanged replay source with writable
  caches exited 0. It passed 1,978 tests with one existing plot-layout
  warning in 1,841.87 seconds. The output is retained under
  `/tmp/v48_flow_parallel_regression_v2.{stdout,stderr,exit}`.
- All 51 primary shards were finalized by 19:42 PST. At 19:48 PST the
  frozen selector recorded zero adaptive successors over all 2,754 primary
  attempts. All 306 registered adaptive partitions are present, each with
  zero attempts, and the retained adaptive report carries that exact
  inventory. The 612 fixed finer-step attempts are accounted for separately.
- The 71 registered view shards were all present by 20:05 PST. A real
  browser opened the canonical 17-case index and `span_j1_145_j2_095`.
  The shared U/Q/X trajectory panels and three-arm legend were visible.
  The raw common-scale vector field and direction-only field displayed
  separate captions and different magnitudes. The refinement section
  displayed `event_sensitive` classifications. Selecting
  `8,24|phi_q|q_euclidean` exposed three fields and nine successful
  retained runs across the three arms. The same start with
  `phi_x|q_euclidean` exposed nine distinct retained timeout IDs.
  The selections were made in the stored-record selector over loopback.

## V4.5 registered writer finalized — 2026-12-09 20:10 PST

- Generation source `37642a718b9d5b273cfa9e71009d7ecc8a2d4fb5`
  exited 0. The manifest inventory digest is
  `a7c322d4fdfc679260b9b788192851bea34a41be010c0a0b1c3891c0f6b436e9`.
  The registered counts are 24,786 fields, 2,754 primary attempts,
  612 fixed finer-step attempts, and zero adaptive descendants.
- Replay source `8c9883da2bd79c8665faa9ca5d37e54135c7e344` is on the
  mission branch. Run the complete independent check with
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_5_potential_flow.py --scope study --verify --verify-workers 6`.
  The exact outputs are `/tmp/v48_flow_study_verified.{json,stderr,exit}`.
  The stage remains in progress until the full read-only check and
  evidence retention are complete.

## V4.5 verifier inventory correction — 2026-12-09 20:13 PST

- The first full study replay exited 1 at 20:12:11 PST from
  `6e2ab7f93a893a702d63fa575e4953740d211d3f`. The verifier treated
  `resume.json`'s completed inventory as completion-time order. The
  committed writer sorts that list by shard ID on every checkpoint.
  The exact failed outputs are `/tmp/v48_flow_study_verified_6e2ab7f9.{json,stderr,exit}`.
- The corrected reader requires the exact sorted inventory and authenticates
  every declared path and hash. Independently rebuilt calibration,
  selection, and adaptive-report records retain their exact predecessor
  bindings and outcome checks. The observed writer sequence is recorded
  above. The finalized study bytes and scientific thresholds were preserved.
- The actual study's 510 completed shard entries passed the corrected
  inventory check. The focused fixture accepted the writer's sorted order
  and rejected swapped entries. The scoped quality gate passed.

## V4.5 study independent acceptance — 2026-12-09 20:51 PST

- `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_5_potential_flow.py --scope study --verify --verify-workers 6` exited 0 at 20:51:42 PST from `fbbe2fa4cf6b8157c05f7a767c272d8cc4bef69c`. It checked live
  geometry at stride one, rebuilt both paired banks and the fixed and
  adaptive refinement records, and verified all 17 canonical view payloads.
  The retained receipt is `verification/v4_5_potential_flow.json`.
- The exact-source full regression exited 0 with 1,979 passes in 1,894.89
  seconds. It reported the existing V4.2D plot-layout warning. The logs
  are `/tmp/v48_v45_final_source_regression.{stdout,stderr,exit}`.
- The 512 package files total 3,059,800,067 bytes. They are retained in four
  ordered Git batches for GitHub transport. The final batch introduces
  `manifest.json` with its independent receipt and marks the study complete.
  The full inventory digest remains `a7c322d4fdfc679260b9b788192851bea34a41be010c0a0b1c3891c0f6b436e9`.
- The isolated V4.6 source stack ending at `035ac6ef` passed all 39 scoped
  tests and its Ruff, formatting, and strict typing checks. The read-only
  geometry preflight found all 51 retained case and arm domains eligible.
  The official physical bank freeze is the next stage step.

### V4.5 study readout

The 2,754 primary trajectories returned 1,404 successes, 1,341 timeouts,
and nine stalls. The 612 fixed finer-step trajectories returned 266
successes and 346 timeouts. The adaptive selector consumed all primary
attempts and selected zero successors. All 24,786 declared field rows
were available. The fixed trajectory inventory contains 6,120,159 states
and 6,116,793 steps.

There were 918 primary Fourbar–gearbox pairs, with 393 common successes
and 525 paired non-successes. For the joint-space quadratic under
`q_euclidean`, all 153 pairs succeeded and the median Fourbar minus gearbox
actuator travel was `-0.392932580733659` radians. The covariant control also
had 153 common successes and a median of `-0.3929330233507651` radians.
Under `u_euclidean`, the same potential produced 86 Fourbar-success and
gearbox-timeout pairs, 50 paired timeouts, and 17 common successes. Those
17 runs started at the target. For the Cartesian potential, common-success
counts were 24 of 153 for each coordinate control and 22 of 153 for
actuator-Euclidean descent. These results describe the declared starts,
finite horizon, and explicit policies on the retained cases.

The primary coordinate controls agreed on terminal status for all 918
pairs. Both controls succeeded in 531 pairs. The largest stopped-endpoint
differences among the primary pairs were `0.0008120998472509806` in Q and
`0.00006407950150557292` in X/L. The fixed `(8,24)` timestep calibration
separately recorded 247 converged and 59 stopping-event-sensitive groups.
The event-sensitive witnesses use equal pre-terminal times and retain the
stopped-endpoint discrepancies and stopping times.

## V4.6 source adoption and bank gate — 2026-12-09 21:01 PST

- All 512 retained V4.5 package paths were checked against their Git blobs
  in `eae2ea7da7732c42366a9a9b8594f2a208781b14`. The V4.8 evidence reader
  authenticated all five currently accepted stage receipts. The mission
  checker passed again with the protected Git locks intact.
- The V4.6 source-only stack was checked in isolation at `035ac6ef` and
  applied on the mission branch to reach
  `0ac1789f8e44dd348061e86bd6bb4e73d6470335`. The exact stage-only fixture
  passed 39 tests and the 51-case/arm domain preflight. An accepted-resolution
  isolated fixture with 72 envelopes produced the same 4,158,435 gzip bytes
  with serial and three-worker calibration. SHA-256 was
  `1581a4d66a234a408611caa3727b15525be86aa6c2b77b7a4ffd7541b432165c`.
  Wall times in that fixture were 203.23 and 65.63 seconds respectively.
  The registered V4.6 bank and calibration are still pending at this checkpoint.

## V4.6 physical task bank frozen — 2026-12-09 21:03 PST

- The V4.5 study manifest and receipt are published in `eae2ea7d`.
  The V4.6 source gate passed again on `7046c3bd3e418f9a05ddd5c4d861a76bf8bc51dd`.
  All 39 scoped tests passed in 78.94 seconds. Ruff, formatting and strict
  typing passed. The host-local source gate is `/tmp/v48_v46_actual_source.*`.
- `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/author_v4_6_integrated_tasks.py --freeze`
  and the read-only `--verify` both exited 0 and produced identical summaries.
  Bank digest `f3148274bac32e63f58731ec7ed40a81bdad50779cfb113655e8dc94b1802762` binds 64 neutral and 64 application
  tasks with 64 proposals per bank. The mounted Q interval is
  `[-0.6619575835217318, 0.6619575835217318]` on each axis. The bank records
  authoring revision `7046c3bd3e418f9a05ddd5c4d861a76bf8bc51dd`.
- From this committed bank, run
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/freeze_v4_6_integrated_evaluation.py --freeze --workers 3`.
  Keep stdout, stderr, and exact status under `/tmp/v48_v46_calibration_freeze.*`.
  Independently replay the retained calibration decision before committing the
  resolved evaluation settings or starting any comparative V4.6 package.

## V4.6 planning calibration verified — 2026-12-09 21:31 PST

- The registered three-worker calibration started at 21:04:32 PST from
  `b9117a31ef54aa107ca4bbf62d31898c717e9a72` and exited 0 at 21:31:35.
  The read-only `--verify` exited 0 at 21:31:42 and reproduced its stdout
  exactly. The exact runtime outputs are `/tmp/v48_v46_calibration_freeze.*`
  and `/tmp/v48_v46_calibration_verify.*`.
- The four prescribed grid and quadrature settings each retained 72
  arm/task envelopes. All 72 succeeded at each setting. Grid comparisons
  had 45 of 72 and 18 of 72 cost changes above the inherited 1% threshold,
  with no feasibility changes. The 32-versus-64 edge-sampling comparison
  at 129×129 met tolerance across all 72 envelopes. The frozen settings
  select 129×129 and 32 edge samples and retain `resolution_limited` for
  grid resolution. Planning claims apply to the represented graph.
- The raw calibration SHA-256 is `09f4765cebbccfabb4354eead9192fcca369d79b5a281a515fd211a1e3b589f5`.
  The resolved evaluation digest is `981b97614f5b174df48e4149536272eaf46c854aba1cdb1ea3db70e1036eecb6`.
  The V4.5 flow timestep is 0.01 and the installed native OMPL capability
  requires the declared supplementary demonstration.

## V4.6 integrated smoke source gate — 2026-12-09 21:33 PST

- Raw calibration and evaluation settings were retained in `f3fcab5d`.
  The source-only verifier change `77a3bd52bc4f73aa3fbe0ab7561476f1617fa3ae`
  keeps one exact raw/view block in memory alongside compact joins.
  It checks each arm against the full frozen reference and requires
  exact equality at shared timed samples. A real asymmetric tracking
  fixture kept the 76-step identity boundary exit and both 100-step
  comparison arms. Mutated shared samples, raw inventory, and HTML were
  rejected. The isolated 41-test suite and the mission-source scoped
  quality gate passed. The protected-path and mission metadata checks passed.
- The registered smoke directory was absent at preflight. Start
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_6_integrated_application.py --scope smoke`
  from this committed source. The expected smoke contains 36 arm-task
  envelopes, 252 primary policy cells, and 2,232 supplementary OMPL
  attempts under the inherited installed capability. Retain typed outcomes.
  Exact runtime logs live at `/tmp/v48_v46_smoke_generation.*`. Use the
  same source revision and `--scope smoke --resume` for an incomplete package.

## V4.6 live integrated smoke checks — 2026-12-09 PST

- The official smoke started from `a09abf6cf38386696d300f5c6c8d0a784d67ee49`.
  Its raw, joined, and supplementary OMPL shards use the committed task
  bank and resolved calibration. The source stayed pinned through generation.
- An isolated read-only OMPL capability check submitted one fixed
  `ompl_rrt_connect` request and one `ompl_bit_star` request from the
  committed bank. Both workers used installed OMPL 2.0.1, exited 0, and
  reported `success`. BIT* reported that legacy queue options are redundant.
  Both bindings reported the known nanobind cleanup warnings. These checks
  do not count toward the official supplementary matrix.
- The read-only stride-one precheck of all completed native smoke blocks
  exited 0 at 22:03 PST. It checked 36 arm/task envelopes, 252 policy cells,
  all six raw blocks, and all six joined shards. Planning reported 72
  successes, tracking reported 36 successful runs, and force returned 36
  finite statuses. Flow retained 81 timeouts and 27 boundary exits.
  The supplementary OMPL inventory and complete package verification
  followed this native subgate. Exact outputs are
  `/tmp/v48_v46_all_native_smoke_precheck.{json,stderr,exit}`.
- The full repository regression on the exact smoke source exited 0 and
  passed 2,020 tests in 1,978.73 seconds. The existing V4.2D plot-layout
  warning remained visible. The host-local logs are
  `/tmp/v48_v46_full_source_regression.{stdout,stderr,exit}`.

## V4.6 integrated smoke verified — 2026-12-09 23:07 PST

- Generation from `a09abf6cf38386696d300f5c6c8d0a784d67ee49` exited 0 at
  22:57:09 PST. The seal binds 59 manifest-listed paths with files digest
  `fdfdcf400a6773415272ff991219af63013841ecec5dd71e393ee5a7e1edae88`.
- The initial independent verification exited 1 at 23:01:11 PST. The
  verifier omitted the supplementary OMPL declaration from its expected
  selection. The repair at `0436b50ff59bc63bf809e07ac9462ef2283b7010`
  checks that declaration and rejects missing or changed request bank
  identities. The sealed files retained their exact digest. The initial
  logs are `/tmp/v48_v46_smoke_verification_initial.*`.
- Independent stride-one replay exited 0 at 23:07:23 PST using
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_6_integrated_application.py --scope smoke --verify`.
  It verified 12 case/task units, 36 arm/task envelopes, 252 native policy
  cells and 2,232 supplementary OMPL attempts. The receipt records its
  source and stdout. The initial replay reported an unavailable default
  Matplotlib cache. The successful replay used
  `MPLCONFIGDIR=/tmp/v48_v46_smoke_verification_mpl`.
- Native outcomes were 27 flow domain exits, 81 flow timeouts, 36 finite
  force diagnostics, 72 planning successes, and 36 tracking completions.
  The separate OMPL demonstration recorded 2,202 successes and 30 unsolved
  FMT trials. FMT succeeded in 330 trials. BIT*, RRT*, and each of the
  three KPIECE coordinate variants succeeded in 360 trials apiece. PRM
  and RRTConnect each succeeded in 36 trials.
- The local browser opened all six case/bank links. Each rendered three
  U/Q/X trajectory plots with three arms and 16 task/policy choices.
  At `span_j1_145_j2_145` for `neutral_000`, the same exact witness remained
  visible through planning, tracking, force, flow, and an arm change.
  Dijkstra, A* and direct interpolation stayed linked per arm. The
  inspector distinguished the planner terminal from the frozen witness.
  It displayed three typed actuator-flow domain exits and switched all
  three plot labels from recorded true scale to normalized shared divisor.
  At the observed desktop size, leading characters in the vertical-axis
  labels clipped against the SVG edge. The rendered smoke view is kept
  as generated. Its label margins are addressed in the full-study source gate.

## V4.6 full-study transport and execution preparation

- The source-only preparations were committed in the isolated
  `codex/v4.6-audit-hardening-prep` checkout. Six physical tasks per native
  study shard bound per-file size while keeping the projected scanner
  inventory below its existing 2,000-entry ceiling. The smoke declaration
  retains its original two-task block layout and 59 declared members.
- Study flow rows use bounded, lossless field chunks inside the existing gzip
  transport. Four sealed smoke tasks supplied 12 authentic envelopes and
  134,219 logical records for the transport diagnostic. The diagnostic
  reduced 23,967,654 bytes to 6,680,282 bytes and recovered each exact original
  logical JSONL row. Host-local receipt
  `/tmp/v46_production_compact_roundtrip_hardened.jsonl` has SHA-256
  `255754cf14c8eb4b7d4e9ff7af39f54b006eee94fb47a0614dd67616cf2a2832`.
- The native writer can reuse one certified lattice per case in up to four
  spawned workers. Its parent checks each spooled member's path, size and
  digest and publishes in canonical order through the existing ledger. A
  two-case certified fixture reproduced serial gzip and ledger bytes and
  retained an already sealed member across resume. The OMPL loop retains its
  existing serial process execution and frozen policy.
- The independent study verifier can replay up to eight blocks in spawned
  workers. Exact block results merge in canonical order. Both worker paths
  completed serial-versus-parallel and corrupted-input checks. A dense
  18-envelope replay fixture retained 216,054 flow records and had a
  1,609,973,760-byte peak child RSS. Choose six independent workers for the
  official study verification.
- On isolated commit `ce54d5c3`, all 79 V4.6 tests passed in 276.96 seconds.
  Pytest reported a permission warning for its local cache. The study
  CLI tests independently passed with a writable cache, and the expanded
  V4.6 quality gate passed Ruff, formatting and strict typing over 17 sources.
  Exact host-local outputs are `/tmp/v48_v46_prepared_study_scoped.*`
  and `/tmp/v48_v46_prepared_study_quality.*`.

## Forward source integration rehearsals

- V4.7 source was rehearsed in the isolated preparation checkout at
  `136d8f6df228b9d26d86dac25dd78599d88444d1`. The base
  `ce54d5c3` already supplied the finished lossless codec for V4.6.
  The replay retained its exact blob identities, and the registered
  V4.6 study verifier transport remained intact. The combined 165
  V4.6/V4.7 fixtures passed in 292.69 seconds. Both stage quality gates passed.
  Host-local outputs are `/tmp/v48_v47_forward_test.*`.
- V4.8 source was rehearsed at `87c1f1283003e2518f5a1aff0e844b5a82da1edc`.
  The report's integrated-source reader now selects study compact transport
  exactly when reading study scope. One three-arm certified fixture produced
  identical 21 summary records from plain and compact transport and the
  same three report rows through the public report-source loader.
  An altered compact digest was rejected. V4.8 and V4.6 quality gates passed.
- These are isolated source gates. The registered V4.7 and V4.8 evidence gates
  depend on the completed, independently verified V4.6 integrated study.

The complete isolated V4.6/V4.7/V4.8 scoped run at `87c1f128` passed
all 221 tests in 350.71 seconds. Exact host-local outputs are
`/tmp/v48_all_forward_integration.*`.

## V4.6 registered full-study source gate — 2026-12-09 23:15 PST

- The producer source and separate verification runner were adopted on the
  mission branch at `de8bd2d7b6fde89cfbb9a7f770e694517bbd4c77`. The exact scoped V4.6 regression passed
  (81 passed in 279.62s (0:04:39)). Ruff, formatting, strict typing, and
  the protected mission checker passed. Logs at
  `/tmp/v48_v46_study_actual_scoped.*` bind the checked source revision.
- The frozen physical task bank independently reverified. Calibration
  replay reproduced the earlier freeze summary byte for byte.
  The planning resolution remains `resolution_limited` at 129×129
  grid nodes and 32 edge samples under the prospective ladder.
- A new read-only smoke replay on the full-study branch passed and returned
  the exact existing evidence digest. Host-local runtime outputs are
  `/tmp/v48_v46_study_source_smoke_readback.*`. The browser also checked a
  disjoint study preview built from an authentic sealed application payload.
  All U/Q/X axis labels fit within the viewport in both scale modes, and
  the legend identified the three line colors. The study layout uses the
  original stored coordinates. The smoke HTML and assets were checked
  against their original bytes.
- The registered study directory was absent at preflight. Start the
  prospective matrix with
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_6_integrated_application.py --scope study --native-workers 4`.
  The declared matrix has 2,176 case/task units, 6,528 arm/task
  envelopes, 45,696 native policy cells, and 8,928 supplementary OMPL
  requests. The producer runs the inherited one-at-a-time OMPL loop
  after sealing its ordered native and joined shards. Exact logs are
  `/tmp/v48_v46_study_generation.*`. The same clean source and
  `--scope study --resume --native-workers 4` can resume an incomplete run.
- Verify the finalized registered package with
  `/usr/bin/caffeinate -i venv/v48-py311/bin/python scripts/generate_v4_6_integrated_application.py --scope study --verify --verify-workers 6`.
  Retain actual attempt counts, typed failures, paired denominators,
  independent verification, and browser observations before accepting
  V4-605 through V4-609.

## V4.6 finalized generation checkpoint — 2026-12-10 09:16 PST

- The registered production command began at `2026-12-09T23:15:53-0800`
  on `4431f5c9aab23bff6bd23c3a1a958fe5899fbb5b` and exited 0 at
  `2026-12-10T09:16:18-0800`. The sealed package at
  `results/v4_review/v4_6_integrated_application_study` contains 2,176
  case/task units, 6,528 arm/task envelopes, 45,696 native policy cells,
  and 8,928 supplementary OMPL attempts. Its files digest is
  `7c61afc4a604fd3653e6cc414b524a059ce439caff1539eba72abc796458c179`.
  The independent inventory check authenticated all 1,192 files including
  the manifest, for 6,024,769,381 retained bytes. The generator error log
  is empty. Exact logs are `/tmp/v48_v46_study_generation.*`.
- All 17 cases, 374 native blocks, and 34 joined files were sealed. Two
  independent summary implementations agreed on the 1,088 paired rows per
  bank, and the final package summaries match that readback. Every OMPL
  request matched its frozen worker and seed. The actual demonstration
  returned 8,776 successes and 152 FMT unsolved outcomes. The 358,175 states
  on successful paths remained in the shared Q box, with maximum terminal
  Q residual `1.19046e-10` against the inherited `1e-9` tolerance.
- The retained index links to all 374 inspector pages across 34 case/bank
  groups. A read-only check authenticated all 751 view files and their
  bindings to the native source shards. The largest view payload is
  3,791,987 bytes against a 4,250,000-byte member ceiling. In the browser,
  both banks exposed all three arms, typed boundary exits and timeouts, and
  linked Dijkstra, A*, and direct planning IDs. The `application_058`
  witness matched across two distinct cases with case-specific trial and
  planning IDs. Both true-scale and normalized plots showed complete
  signed axis labels and the arm legend at 1280×720.
- The whole-repository regression from the exact generation checkpoint
  passed 2,060 tests in 2,194.78 seconds. It retained the existing V4.2D
  plot-layout warning. Logs are `/tmp/v48_v46_study_full_regression.*`.
- The six-worker independent numerical replay began at
  `2026-12-10T09:16:33-0800` from the generation revision. Its status and
  exact eventual result are in `/tmp/v48_v46_study_verified.*`.
  `/tmp/v48_v46_study_publication_plan.json` has the independently
  hash-checked publication batches. Study acceptance and evidence commits
  follow the full replay. Human review remains pending.

## V4.6 independent full-study audit — 2026-12-10 11:15 PST

- The full six-worker read-only replay started at `09:16:33` and
  exited 0 at `11:15:39` PST. It checked the native numerical states at
  stride one, reconstructed every paired row, authenticated the frozen
  OMPL request inventory, and checked the retained inspector projection
  and manifest. Exact verifier stdout is retained in
  [the study receipt](verification/v4_6_integrated_application_study.json).
  Both generation and verification used
  `4431f5c9aab23bff6bd23c3a1a958fe5899fbb5b`.
- The normal `--resume` commands for both sealed V4.6 scopes exited 1
  with `ProductionResumeError: a finalized package may never be resumed`.
  The two check wrappers passed after confirming the diagnostic and
  byte-identical manifests and ledgers before and after the probes.
- The scientific readout keeps separate neutral and application
  denominators. Among jointly successful pairs, the actuator-Euclidean
  flow time comparison has support from one neutral pair and 13
  application pairs. The planning grid remains resolution-limited.
  See the [V4.6 integrated study readout](../../../architecture/notes/V4_6_INTEGRATED_APPLICATION_STUDY_READOUT.md).

## V4.6 internal acceptance and retention — 2026-12-10 11:30 PST

- The final evidence commit `96a57f908aefab76c2d141aa5e65d49085386d46` and the earlier five case
  commits were published to the mission branch. Independent Git
  readback authenticated all 1,192 package files and
  6,024,769,381 bytes at that revision. The files digest is
  `7c61afc4a604fd3653e6cc414b524a059ce439caff1539eba72abc796458c179`.
- The protected historical Git locks were independently reverified.
  All V4.6 work packages passed their internal gates. The next
  registered execution is V4.7 geometry authoring and the bounded
  paired campaign. Human review remains pending.
- The committed V4.6 quality gate passed after retention. The V4.8
  provenance reader authenticated all seven available predecessor
  receipts from their original Git objects. The full V4.6 receipt binds
  its generation and verification to `4431f5c9` and its evidence to
  `96a57f90`.

## V4.7 source and geometry authoring checkpoint — 2026-12-10 11:33 PST

- The reviewed V4.7 protocol is committed on the mission branch at
  `b5b83774734e2a21a2d84a7702344ed8d0d670b7`. All 33 V4.7-specific
  source, test, and runbook paths match their prepared Git objects. The
  shared V4.6 numerical audit also contains the exact reviewed V4.7 patch
  while retaining the later accepted V4.6 study verifier. The first
  cherry-pick sequence stopped with a Git index freshness diagnostic.
  I confirmed a clean worktree, refreshed the index, resumed, and applied
  the skipped storage-accounting patch explicitly. Adoption commands and
  outcomes are in `/tmp/v48_v47_actual_adoption.log`.
- The exact committed V4.7 source passed all 131 scoped tests in 13.87
  seconds. Ruff, formatting, and strict typing passed. Logs are
  `/tmp/v48_v47_actual_tests.*` and `/tmp/v48_v47_actual_quality.*`.
- The next registered operation is geometry-only authoring. Run
  `scripts/author_v4_7_population_geometry.py --freeze`, then `--verify`
  and `--replay` under the mission Python. Record each operation's CPU
  and exact source. Commit the bank before comparative outcomes begin.
  The campaign receives the measured geometry CPU in its resource charge.
  No registered V4.7 outcomes existed at this checkpoint.

## V4.7 frozen paired population bank — 2026-12-10

- The clean geometry source is `004cb610f4fe1ea5989bafd85add0fc6e0cfb3cb`. Authoring accepted 256
  pairs from 2,539 proposals. The other 2,283 lacked full coverage
  of the required Q box. The independent readback found 512 unique
  axes, four geometry-only strata of 64, and disjoint allocations
  of 8 calibration, 16 pilot, 128 production, 32 held-out, and 72
  unused pairs. The CLI verified and replayed the full proposal and
  certificate records before any comparative outcome.
- The canonical geometry digest is `4f3e5d8f6b494e6b695d9227a63f2c246baa123faa7284f9227c73be0510dee9`.
  The gzip file SHA-256 is `7adeb8ff5d4aa0b0f4ef9a5709c676cc4cf7671f05dda74dfafab743099a095a`.
  The resolved design digest is `406e8f439fe015a1d0def148805dcce12b9a09c08e0422af4310a62ebb93998a`.
  The accepted protocol permits 24 CPU hours, 8 GiB of evidence,
  half of available RAM, and one initial worker. The production,
  held-out, and fixed refinement scopes have 344,064, 86,016, and
  18,432 planned policy cells respectively.
- Geometry authoring, validation and replay used `445.545832` CPU
  seconds in total. The campaign uses that measured charge. The
  exact wall, CPU and peak child RSS measurements are in
  `/tmp/v48_v47_geometry_registered.resource.json`. The V4.6 shared
  numerical audit regression also passed 20 tests in 183.80 seconds
  on the adopted V4.7 source.

## V4.7 original calibration attempt — 2026-12-10 11:56 PST

- The original registered command from `1eabeaad86adcc8d8037deaca8ed946d6e01faa2`
  exited 1 at 11:52:43 PST while consolidating `neutral_037`. The
  archive reader reported `phase archive changed after inventory`.
  The coarse calibration ledger retained 798 verified cells of
  its planned 21,504 and zero sealed pairs. All 18 active task
  archives passed a separate read-only readback afterward.
- The same-source guarded `--resume` advanced past that task and then
  exited 1 with the same error at 11:56:16 PST. The incomplete
  root now retains 966 verified cells, next index 966, and zero
  sealed pairs. The settled journal records `1147.473682` total
  CPU seconds, including the original geometry charge. No later
  calibration rung, pilot, production or confirmation ran.
- A disposable fixture reproduced the guard rejection after a ctime-only
  extended-attribute update with identical archive bytes. This establishes
  a possible mechanism. The exact cause of the two live discrepancies
  remains unconfirmed. The exact original and resume logs are at
  `/tmp/v48_v47_campaign_generation.*` and `/tmp/v48_v47_campaign_resume1.*`.
  Their stderr SHA-256 values are `99623a5e29655698de4689e27ba2e589de32a089b3d03fa0e4721869aa28337e`
  and `b8f1a7852c381073eec5556fa25d1bc8166f813a0b9d5ba3096debed2328df75` respectively.

## V4.7 archive correction and separately registered attempt — 2026-12-10

- The exact 157 files from the incomplete original attempt are frozen at
  evidence commit `7fd04012e1213ed7f36abc256e97c0b3f79c4d0c` and tree
  `6a49f3a945fd6ca6df8fa6b3322d30eae94270c8`. Normal campaign writing now
  targets `results/v4_review/v4_7_paired_population_corrective`. Its
  startup authenticates the original Git tree and settled resource
  journal. The repaired writer and verifier use the corrective root.
- The archive reader now binds inventory to the exact ZIP SHA-256.
  A ctime-only change triggers reauthentication of the bytes. File
  replacement, changes to size or mtime, or a failing digest still stop
  the run. A regression exercised a metadata-only change and a real
  payload edit with the original mtime. The final V4.7 suite passed all
  133 tests in 7.32 seconds. An initial digest stream annotation failed
  strict typing, then the corrected code passed the full quality gate.
- The corrective archive source is
  `42a20511974923174dc2253c070c86b0c79dad43`. The same design, geometry,
  seeds, numerical ladders and scientific thresholds apply. The new
  attempt begins with 1,147.473682 CPU seconds already charged, including
  the original geometry, leaving 85,252.526318 CPU seconds under the
  same 24-hour ceiling. Comparative calibration is re-executed under the
  new source identity. The earlier partial rows remain in their own tree.

## V4.7 sealed coarse and middle calibration — 2026-12-11 01:46 PST

- Corrective source `3b18e0fdc45f5adc4a7209e38513c32c9633ff2b` sealed
  all eight pairs per rung at the original coarse and middle settings.
  The read-only inventories authenticated all 21,504 coarse cells and
  18,432 middle cells in frozen order, including all 16 archive hashes.
  The coarse scientific digest is
  `3698301539151c4a3f0a373d76e1313c703eadfb73ce5de0ac994ea7360ea12e`.
  The middle scientific digest is
  `388a65e2afb5d0f1369cb6abfbde31f6cc1104442283683014b70f220ea89c2e`.
  The middle rung contains 6,144 planning successes, 2,899 tracking
  completions and 173 tracking domain exits. Flow recorded 300
  successes, 1,599 domain exits, 807 stalls, and 6,510 timeouts.
  All counts are scoped to calibration. The adjacent numerical gate
  and every subsequent cohort remain open.
- The corrective writer exited 1 at 01:45:57 PST before writing the
  comparison. The coarse phase manifest correctly recorded
  `15566.159548000076` CPU seconds from chronological ledger additions
  and `15566.159548000078` from the separate column-grouped additions.
  The old reader required identical binary64 rounding across the two
  addition orders. The discrepancy was `1.8189894035458565e-12` seconds.
  The exact stderr SHA-256 is
  `1f55399c62efea0f70e0892cc18c2dae37c9a550c3025b0abbf52a8e14475c49`.
  The verifier watcher correctly skipped full verification after exit 1.
- The stopped corrective root retains 28 files and 4,401,645,393 bytes.
  Its resource journal SHA-256 is
  `47954bf02d4900bdbd3c71d6a922cc42e7a26a9ac197d6a1fde91f497575d30f`.
  It settled at `50428.820480` total CPU seconds including both original
  attempts and geometry, leaving `35971.179520` under the same
  86,400-second ceiling before replay. The local source contains 16
  pair ZIPs above the ordinary GitHub blob limit. Their intact bytes are
  held at the registered local root and will use hash-checked transport.
- Read-only repair source `a358f2adcf818e2c3e872af9d1632178c96aa909`
  binds the published chronological CPU value exactly to the retained
  phase ledger, reproduces the writer's column summation order and
  replays each attempt's CPU addition in the same order. The independent
  measured resource ceilings, scientific thresholds, raw records, and
  source-bound campaign identities were preserved. A deterministic
  regression reproduced binary64 rounding in different orders and
  rejected a forged one-ULP ledger with the correct archive events.
  The repair passed all 134 scoped tests and the V4.7 quality gate.
- Replay began at 01:50:53 PST in shell session 23073, on the committed
  repair source. The command is
  `venv/v48-py311/bin/python scripts/generate_v4_7_paired_population.py --verify-calibration`
  with the existing single-thread environment. It reads both authenticated
  phases and writes only external output at
  `/tmp/v48_v47_corrective_adjacent_readback.*`. The wrapper enforces a
  35,971 CPU-second limit rounded down from the remaining budget and
  records real child CPU/RSS. This replay neither reopens the stopped
  writer nor changes any phase or journal file.

## V4.7 calibration evidence custody and preliminary projection

- The 28 exact raw files are preserved in local evidence commit
  `91bcca7eb18b56a64862750d27ad5474f0e7cf93` and tree
  `a2b7f0b2a77bb3ea027ac327c2228e030c0dc877`. All local Git blobs were
  independently compared with the unchanged registered directory.
  The lossless transport uses 105 parts, each at most 40 MiB, under
  `results/v4_review/v4_7_calibration_prefix_transport`. The complete
  transport ends at published commit
  `dfef035afba997100247934c9e374294fd8369a8`. A streaming reconstruction
  verified every raw file. A second check streamed all 105 Git blobs and
  confirmed the transport size `4401684480` and SHA-256
  `baef53866d00c6254ed87c5c866aadc261e931b9ae2dc59d7ea75ca13ccef29d`.
- The readback from source `a358f2ad` authenticated the exact manifest
  inventories and ran the original pre-pilot projection formula against
  the two sealed rungs. Pilot plus interrupted replay projects
  311,655.845904 CPU seconds and 15,625,594,051 retained bytes in total.
  All remaining cohorts project 1,683,095.990272 CPU seconds and
  74,514,572,427 bytes. The peak 502,120,448-byte RSS input fits.
  CPU and storage exceed the accepted planning ceilings. This is a
  prospective check before numerical selection. No later matrix ran.
- The coarse/middle inventory, preliminary projection and published
  transport checks are in `verification/v4_7_calibration_prefix/`.
  The separate `--verify-calibration` replay remains active.

## V4.7 adjacent replay and resource disposition — 2026-12-11 03:34 PST

- The read-only adjacent comparison from committed verifier
  `a358f2adcf818e2c3e872af9d1632178c96aa909` exited 0 at 03:33:56.
  It authenticated the two unchanged phase manifests, replayed all
  39,936 archived coarse/middle outcomes, and independently replayed
  312 selected live-geometry cells. The comparison digest is
  `0aaaf961698acd59f8bc84a39564b7bd1b18a3c88f976b8d9e2a8fa96c9b3744`.
  The raw comparison, exact external process measurement, numerical
  disposition, and fine-cell inventory are retained at
  `verification/v4_7_calibration_prefix/`.
- Tracking passed on 2,899 of 2,899 regular common successes among
  3,072 attempts. All 173 domain exits remained stable. Planning passed
  the per-row relative cost tolerance in 4,680 of 6,144 eligible rows
  (76.171875%, against 95% required). The maximum relative change was
  12.148031287%. Of 9,216 flow attempts, all 300 regular common
  successes met endpoint/RMS tolerances. The regular span-matched
  gearbox on neutral task 025 under U-Euclidean flow changed from
  stalled to timeout, so flow fails the status-stability gate.
- The unchanged selection rule requests a fine comparison for planning
  and flow. Its exact missing inventory has 6,144 planning and 9,216 flow
  cells on the eight frozen calibration pairs. The replay consumed
  6,178.865128 CPU seconds by external process accounting. This brings
  observed cumulative CPU to 56,607.685608 and leaves 29,792.314392.
  The existing projection using the measured rungs reserves verification
  and estimates 120,794.605474 total CPU seconds for the fine comparison.
  It exceeds the 86,400-second cap. The 7,042,480,992-byte and
  502,120,448-byte RSS projections fit their respective ceilings.
- V4.7 is `incomplete_execution`. The fine rung did not run and
  production numerics were not selected. The preliminary pilot/replay
  projection independently exceeds both accepted CPU and storage limits.
  The 43,008-cell pilot, its 43,008-cell controlled replay, 344,064
  production cells, 86,016 heldout cells, and 18,432 heldout refinement
  cells remain unexecuted. The actual stopped root, replay and projection
  retain separate identities. The error repair did not reopen or
  rehash the generated campaign.
- The runbook permits an independent partial V4.8 review. Continue with
  the deterministic V4.4–V4.6 results, accepted U/Q/X interpretation,
  exact reproducibility records, and the open population/confirmation
  gates. Scientific completion and owner review remain pending.

## V4.8 deterministic partial review — 2026-12-11

- Prepared the reporting source on the mission branch in the attached
  clean review worktree. The original registered V4.7 raw archives
  remain in their original directory, with exact Git custody and a
  published lossless transport. The V4.7 population dispositions and
  numerical gates stayed frozen for the review assembly.
- Authentic V4.6 source replay exposed a directional transport
  mismatch in the V4.8 join. The force result retains the frozen input
  direction, while the velocity result stores its normalized form.
  The repair checks force against the frozen input and velocity against
  the established normalization, with tests for incorrect directions
  and task IDs. It authenticated all seven predecessor receipts.
- The first actual disjoint packet attempt from `0700e471` exited 1
  before publication when the plot validator required bitwise equality
  of all arm Q witnesses. Exact stderr SHA-256 was
  `66e051d132680af2c3ef096770cfdb54dc65b7676d8730ae2934e1802eb5dc12`.
  The measured maximum Q/X differences from the shared-Q identity were
  `1.3900015e-10` and `2.8486187e-10`. The revised validator uses the
  inherited `1e-9` physical check with exact shared direction and
  retains each original arm witness. The subsequent packet from
  `ea26c34c` generated and independently verified.
- The first real browser review exposed horizontal page overflow, a
  standalone text encoding defect, silent fallback on an invalid
  explicit record link, and an ambiguous scope label for the displayed
  deterministic counts. The next source `23821f45` repaired those four
  findings. The second packet generated and independently verified and
  its browser check confirmed keyboard-selected records from both
  banks, explicit typed gaps, and a recoverable invalid-link error.
  The browser still showed a plot title overlapping a long rotated
  axis label. The final figure fix separated title, axis and caption
  bands and used shorter physical labels. The six comparison scales,
  units, directions, denominators, and 39,168 numeric records were
  checked against the prior exact export.
- An initial test run in the new worktree hit three inherited lint
  checks with unwritable default cache paths. All three passed with
  explicit external Ruff and mypy caches. That superseded full run
  and the next otherwise clean partial run were stopped with exit 143.
  The subsequent full repository run on `23821f45` passed all 2,262
  collected cases. The final figure source also has its own exact
  full repository run. Binding teardown diagnostics and the inherited
  legacy plot warning were retained in the test logs.
- Final generating source `8bab6b2f5c0a543550dae9c1de5f8e999d466e0f`
  was committed and published before disjoint generation. Generation and
  independent `--verify-partial` both exited 0. Verification ended
  at 04:52:36 PST on December 11. It authenticated 405 inventoried
  files, 6,528 joined arm/task records, and 27 deterministic claims,
  with files digest
  `7e60bb142e6b5afd7bc583216bd949aa0935c0c6cd3755aa9fbd35775349ff9a`.
  The explicit partial status keeps population and heldout gates open.
- The actual browser recheck at 1280 × 720 loaded six paired figures
  and both overview plots. The three revised figures displayed their
  titles, unit labels, legends, and denominators without the observed
  collisions. The overview and selected inspector tables fit their
  viewport. Keyboard activation loaded neutral and application records.
  The selected application gearbox preserved two flow timeout gaps.
  An invalid fragment remained visible with an empty selection, and
  keyboard submission recovered a valid record. The three browser
  receipts preserve the sequence of discoveries and repairs.
- The exact generating source passed 74 focused tests, Ruff, formatting,
  and strict mypy. The full repository regression executed 2,262
  collected test cases in six disjoint file shards, all exit 0 with
  zero failures, errors, or skips. The final source check authenticated
  all 16 inherited locks. The bounded deterministic U/Q/X validation
  independently reproduced three arms at one retained witness with
  files digest
  `9d1d68f7c6786dc0477103ea39ce5132cd055818e68cf50f7d1f158859cd18e8`.
- The review entry is
  `docs/software/architecture/notes/V4_8_COMPLETION_REVIEW.md`.
  Retained roots are `results/v4_review/v4_8_incomplete_review` and
  `results/v4_review/v4_8_bounded_validation`. The partial review
  verification receipt and actual run summaries are under
  `verification/`. The mission state is `incomplete_execution`
  and owner review is pending.
- Matplotlib's generated SVG path whitespace is part of the verified
  files. The authored files passed Git whitespace checks and the
  packet retains the complete SVG bytes.
- Evidence commit `5190e1270f1d730f8a1a61c69918167fb8ace4e2` passed an
  independent Git-object readback of 406 partial packet files and
  five bounded-validation files, including both manifests. All
  bytes matched the freshly verified packages. The committed-state
  check authenticated all 16 frozen baseline locks and confirmed
  that source, scripts, tests, and configs match the tested source.
  The completion package checker reports `incomplete_execution`.
  Human review is pending and the branch remains separate from main.
- The published mission branch has an open [draft pull request
  #32](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/32)
  for the partial review and calibration checkpoint. The two result
  manifests and their committed-byte readback remain the handoff
  references. Owner review is pending.
