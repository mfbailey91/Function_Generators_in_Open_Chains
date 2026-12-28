# P05A.3 | Verify timing decisions and preserve published results

**Codex implementation plan · 17 December 2026 · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Reviewed revision 588d253a](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/588d253a4af17ab84ed498bc869fe53276775c12)**

**Finish line.** A reader can independently decide whether a timed solution is feasible and optimal, a recoverable run has exactly one authoritative history, and a paid-for publication cannot quietly disappear. Deliver a reviewed software candidate and a concrete list of missing diagnostic prerequisites. Keep the scientific runs reserved.

The existing forward solver matched an independent backward calculation on 24 small schedules. Keep that solver and the physical model as the starting point. Focus the sprint on the six findings in the included review and the newly demonstrated positive-control defect. Do not change the mechanism bank, task bank, geometry, force model, physical limits, accepted tolerances, timing design or refinement rules.

## Execution order

Work continuously on `codex/planar-load-paths`. Locate the checkout with `git worktree list`. Protect unrelated worktrees and newer work. Follow the branch’s `AGENTS.md` and `docs/software/planning/ACTIVE_SPRINT.md`, the required V4.8 references in order, the inherited `PLANAR_PATHS` mission and inputs, and accepted ADRs 027–029 and 031. Under `docs/software/planning/codex/PLANAR_P05A/` read the mission, progress, run log, handoff, resources and `corrective_02/` review, independent review and recovery notes.

| Ticket | Deliverable | Owner and dependency |
|---|---|---|
| E0 | Reproducible starting point and trustworthy test controls | Integrator and test owner first |
| E1 | Physical feasibility and paired timing policies | Timing validation after E0 |
| E2 | Independent exact-horizon optimum and bound verification | Search reviewer in parallel with E1 |
| E3 | Work-balance consistency and unambiguous route fields | Physical evaluator owner after E0 |
| E4 | Immutable admitted identity | Recovery owner after E0 |
| E5 | Durable publication, settlement and retry reconciliation | Recovery owner after E4 |
| E6 | Independent verification and diagnostic handoff | Integrator after E1–E5 |

Reopen the D2 checks in E1–E3 and the D5 recovery checks in E4–E5. Tie D4 sealing to the publication history established in E5. Give the integrator sole ownership of `p05a_operands.py` and shared calibration interfaces. Develop the independent search in its own package module. Keep E4–E5 under one owner. Commit behavioral regressions before their fixes, checkpoint `progress.json` and `RUN_LOG.md` at meaningful commits, and preserve all previous receipts.

## E0 · Pin the baseline and correct the positive controls

Keep the extracted package outside Git. Set `PACKET` to its absolute directory and use the project environment. The reference environment is Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, threadpoolctl 3.6.0 and pytest 9.1.1.

```sh
git status --short --branch
git rev-parse HEAD
git merge-base --is-ancestor 588d253a4af17ab84ed498bc869fe53276775c12 HEAD
(cd "$PACKET" && shasum -a 256 -c SHA256SUMS)
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python -B "$PACKET/check_p05a3_baseline.py"
PYTHONPATH="$PWD/tests/planar_paths:$PYTHONPATH" python -B -m pytest -q -p no:cacheprovider --tb=short "$PACKET/test_p05a3_fixture_control.py"
```

- On the exact clean review revision the checker exits 0 after matching **11 named failures and 8 passing controls** from pytest exit 1. The separate fixture test exits 1 with **one failure and one pass**. Keep these results distinct. On a newer descendant reproduce the baseline in a separate clean checkout and examine intervening changes. Never reset the active branch.
- Archive the immutable inputs and run logs under `corrective_03/reproducer/`. Map all 19 original cases and both supplementary cases to maintained tests. If interfaces change, preserve the original run and explain the port. Each negative test needs a positive neighbor and the intended rejection reason.
- Repair `tests/planar_paths/p05a1_operands_fixture.py` early. Its two-vertex `neutral_001` control reports 1.5052677907 for a wait-enabled optimum. The independent single-edge calculation achieves 0.2517145909 with charged holds. The no-wait control passes. These are synthetic numbers.
- Generate a genuinely optimal schedule for each synthetic policy and slot. Preserve every one-tick hold, duration, vertex, power term and reachability field. Use the included one-edge reference for small controls, independent of the production search. Keep test-only sources outside production. Update the artificial halved bound in `test_p05a2_graph.py` to exercise a genuine unresolved case while preserving the loaded-hold physics test.
- Confirm the unmodified synthetic inventory can pass with coherent inputs **before** interpreting corrupted-inventory failures. Retain 2,880 attempts per phase, 40 groups and 2,304 comparisons. Investigate any real numerical gate failure. Never force a pass by overwriting measured values or suppressing statuses.

## E1 · Establish feasibility before comparing scores

Work in `src/inequality_mechanisms/experiments/planar_paths/`. Follow `calibration_batches.py` through `p05a_operands.py` and `p05a_calibration.py` into the independent reader in `src/inequality_mechanisms/audits/p05a_calibration.py`.

1. Derive structural reachability for every moving timing claim from the trusted directed graph, domain and horizon. Check submitted hop counts and reasons against that result. A disconnected graph or insufficient ticks is a structural resolution failure. Passing a hop check alone cannot establish physical feasibility.
2. Pair policies within each phase using case, task bank, task, arm, domain, lattice, quadrature, horizon and physical identity. Enforce the same rule on a complete solver observation and on independent readback. Check each phase before comparing phases or calling refinement.
3. Any certified no-wait schedule is a feasible wait-enabled schedule. A wait-enabled optimum cannot exceed a certified no-wait witness. A proved wait-enabled failure rules out no-wait feasibility. Preserve unscored incumbents, unresolved bounds and censors. A missing counterpart in a partial inventory prevents promotion. Never invent a certified optimum for an unresolved policy.
4. Require E2 evidence even when both policies report physical failure. Keep stationary checks independent of the moving search.

**Acceptance.** Reclassifying a genuine one-tick, three-hop shortage by changing only its reason must fail. Reject erasure of a successful wait-enabled route when the no-wait witness survives. Repeat the 350-of-360 contradiction in generation alone, replay alone and both phases with refreshed digests. No setting may be selected. Also test one contradictory key, both policies falsely infeasible, missing pairs and genuine infeasibility.

## E2 · Prove optimality on the represented graph

Keep the existing forward solver. Implement an independent, bounded verifier that derives costs from the admitted model, exact graph, task and integer horizon. Do not call the producer’s search to establish its own optimum. Reuse vetted physical primitives. Verify the witness under its actual arm, domain, force and policy before scoring it.

**Suggested recurrence.** Process states by arrival tick and incoming directed edge. Initialize only the start at tick zero. For arrival at vertex `v` at tick `t`, minimize `D[t−k,u] + cost(u,v,k)` over admissible incoming edges and every integer `1 ≤ k ≤ t`. Include the charged one-tick hold at `v` only when waiting is allowed. Read the goal at exactly `H`. Preserve chronological binary64 addition and deterministic tie rules. The included backward reference is an independent small-graph cross-check. A different summation order can change the last bit.

Compute the certified optimum U and optimistic lower bound L independently. The certified pass admits only certified transitions. Apply the existing optimistic conventions for unresolved limits with a finite cost, unknown branch or power balance, unavailable costs and proven infeasible transitions. Preserve the existing physical deadline `1.5 × ‖q_goal − q_start‖₂ / 0.10` and candidate clocks 128/256/512.

| Completed verification after structural checks | Permitted interpretation |
|---|---|
| L = U finite, certified witness attains U | Score the optimum under the frozen comparison rule |
| L < U finite | Retain the feasible incumbent and bound, with no optimum score |
| Only L finite | Feasibility unresolved, no score |
| Both infinite after complete searches | Proven constraint failure on the represented graph |
| Missing verification, exhaustion or inconsistent bounds | Hold or reject, record the cause, never infer physical failure |

Check reported status, bound, reachability and score against the derived result. A producer censor stays a censor even if the verifier can finish. Keep equal-cost alternative witnesses valid under the existing witness contract. Validate all rows after serialization as well as during generation. Keep independent caches and trusted graph sources for each phase.

**Acceptance.** On 095/095, `neutral_000`, identity in historical B at 5/4/16, confirm 0.0577882506 with waits and 0.0620007762 without. Reject the no-wait result relabeled as the wait-enabled optimum, even though the reported policy costs now tie. Reject the displaced-hold claim at 0.0710554971. Cross-check all 24 original schedules, plus exhaustive tiny directed walks, true ties, one-tick holds, genuine ambiguity, disconnection, exhaustion and a case where duration changes feasibility non-monotonically.

**Cost control.** Run the two passes serially with one live label table, bounded transition blocks and bounded caches. Record attempted and evaluated cells, relaxations, actual verification CPU and peak memory. Reuse results only for identical trusted inputs within a phase. Prove any pruning safe. Avoid dense edge-by-duration arrays on fine settings. Record missing production bounds. This sprint runs only isolated controls and historical readbacks.

## E3 · Reconcile the model and the reader

**Power balance.** Compare `metrics/quasistatic_losses.py` with `loss_study.py`, `p05a_operands.py` and `p05a_scores.py`. Apply the existing model criterion for shaft work versus external work plus drag, with absolute tolerance 2 × 10⁻⁹ and relative tolerance 10⁻⁹. Recompute the signed terms, the reported residual and the aggregate independently in their declared operation order. Distinguish numerical model balance from equality of recorded fields. Preserve strict tamper detection and the frozen criterion. Do not relax the shared `_near` helper.

**Route schema.** In `p05a_graph.py` enforce the single native route field for each objective. Fixed-feed paths use `path`. Sampled travel and load use `nodes`. Reject contradictory aliases, stale edge indices and out-of-range vertices. Preserve legacy archive readers under their original versions.

**Acceptance.** Round-trip `application_000` and `application_001` across the 095/095, 145/145 and 175/175 cases on the 5/4/16 fixture. Repeat with eight samples. All unmodified observations must bind while preserving existing success and unresolved classifications. Include near-boundary cases inside and outside the physical criterion and a rehashed false residual. Keep stationary forces 0.25, 0.5 and 0.501 correct across both domains and policies.

## E4 · Bind one authoritative history to each admitted run

In `p05a_recovery.py` and `p05a_supervisor.py`, derive an immutable run identity from validated admission and trusted source inputs before opening mutable package state. Include mission, registered relative root, source, configuration, banks, ordered roster, recovery limits, phase caps and contract version. Reuse the same independently derived key for every supervisor lookup, compare-and-append, reservation, journal check, retry, cleanup and sealed readback.

Validate immutable fields against the typed canonical admitted contract before any side effect. Reject duplicate fields, missing or extra keys and number-type substitutions. Python considers `3 == 3.0` true while the serialized bytes hash differently. A new event schema must never make an existing run appear unused. Preserve previous receipts read-only and block on ambiguous or unavailable history.

**Acceptance.** Race two temporary checkouts sharing one supervisor. Repeat with the stale snapshot unchanged, with `max_attempts` changed from 3 to 3.0 and the header rehashed, and with Boolean substitutions for integer limits. Only one initial reservation, one authoritative history and one completed manifest may survive per run. Refusal must leave the rejected package and history unchanged. Verify valid seals in a nonlocal Git clone.

## E5 · Preserve the publisher as well as the charge

Extend the supervisor contract and isolated durable SQLite fixture. Record publication and revalidation events in the same authoritative order as reservations, settlements and finalization. A local journal cannot attest its own completeness after rollback.

1. Stage and sync an immutable shard. Before linking the final name, durably bind the run, phase, author, shard ID, registered path, size, content hash and active inode in the external history. Preserve the original author and link any retry proof to that exact record.
2. Bind the ordered publication and revalidation count and digest, including the empty set, to each authenticated settlement. Reconcile before restoration can change files, before any new reservation, settlement, seal, finalization cleanup and readback. A missing publication cannot become fresh work.
3. Reconcile an exact, provable crash tail once. Complete a pending link only from the authenticated staged bytes. If the history or evidence is incomplete or inconsistent, preserve the snapshot and report a blocked package. Keep active inode checks through finalization. Permit fresh inodes on finalized read-only clones after content and ownership verification.
4. Preserve independently metered same-phase retries, distinct replay attempts and independent calibration phase proofs. Keep separate generation, replay and retry caps, the aggregate cap and the common protected-path guard. Leave the production supervisor unbound.

**Acceptance.** Restore the genuine checkpoint taken after reservation but before a subsequently paid publication. A retry cannot replace `first` by `replaced` or move authorship from `attempt_0001` to `attempt_0002`. The valid retry adds only the missing second shard, retaining the original author and both 100 µs charges. Test process death around external append, local checkpoint, link, settlement and terminal publication. Include a forged publisher, unavailable history, rolled-back root, competing writers, missing retry proof and fresh-clone verification.

## E6 · Verify and stop for review

**Integration.** Follow one isolated task through independent generation, interrupted publication, same-phase retry, separate replay, seal and clone. Recompute timing and verify publisher history. Keep its partial inventory explicitly incomplete. Run both full synthetic phases, then the matching-corruption controls. The coherent positive must exercise the new proof. A validation exception raised before reaching the intended mutation is a test failure.

Run both supplied files on the candidate using the test import path from E0, with pytest directly. The baseline checker applies only to the starting commit. Target **19/19 review behaviors and 2/2 supplementary controls** in maintained tests, preserving all 16 P05A.1 behaviors and the 24 native schedule comparisons. Keep a raw result for the unchanged external files. Explain exact replacements if a stronger interface requires a port. Run focused gates after changes and the complete checks on the final committed source.

```sh
PYTHONPATH="$PWD/tests/planar_paths:$PYTHONPATH" python -B -m pytest -q -p no:cacheprovider --tb=short "$PACKET/test_p05a2_review.py" "$PACKET/test_p05a3_fixture_control.py"
python -B -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
python -B scripts/check_planar_p05a_candidate.py
python -B scripts/check_planar_p05a_clock.py
python -B scripts/check_planar_p05a_science.py
python -B scripts/check_planar_p05a_timing_parity.py
python -B scripts/check_planar_paths_protocol.py
python -B scripts/check_planar_p01.py
python -B scripts/check_planar_p02.py
python -B scripts/check_planar_p02.py --p05a-compatibility
python -B scripts/check_planar_p03.py
python -B scripts/check_planar_p04.py
python -B scripts/check_planar_p05_review.py
python -B -m pytest -q -p no:cacheprovider
```

Run `scripts/check_planar_p05_probe.py` separately for `p05_probe_spatial_fine_v1` and `p05_probe_timing_fine_v1`. Each historical readback must exit 1 with its original manifest, `censored`, only `witness` missing, 33 locks and zero verified rows. Run repository quality gates, Ruff, formatting and strict typing for touched code. Reconcile full-suite partitions if used. Record actual environment, command, timing, exit, retry and skip information. Preserve failures, including any inherited V4.7 custody issue and its separate authenticated replay.

| Invariant | Required result |
|---|---|
| Historical evidence | 36 predecessor locks, original trees below unchanged |
| P04 parity | 12 blocks, 432 fixed and 144 timed results, 3 nominal and 6 timed optima unresolved |
| Scientific status | `incomplete_execution`, numerical gate `not_run`, owner review pending |
| New verified rows | 0/60 diagnostics, 0/2,880 calibration, 0/39,168 deterministic |
| Resource qualification | 0/150 calibration and 0/102 deterministic keys, all five runs reserved |

Verify the following trees against the reviewed revision.

```text
1eff6f8f10f18c8e2692cc33848dd98d48464b96  results/planar_paths/planar_2r_v1
6a59175a6a566be1d2c47d53d1ff1dea2a39b00f  docs/software/planning/codex/PLANAR_P05
4596df286436bafad1761742ac48b7fc75ae1899  docs/software/planning/codex/PLANAR_P05A/corrective_01
faf6b7b3ee3c6d4181eb8d1ef2a8bc2aa68a868a  docs/software/planning/codex/PLANAR_P05A/corrective_02
```

Commit source and tests before final verification receipts. Add `corrective_03/REVIEW.md`, a behavior map, verified timing examples, crash matrix, resource counters and a diagnostic readiness checklist. Give each result its source identity and record the separate verification commit without self-hashing. Mark any unresolved blocker explicitly and finish independent work.

**Stop after E6.** If the checks pass, recommend the resource qualification work described in `P05A_NEXT_STEPS.md`. No clock adoption, funding, production run, campaign restart, P06 activation, merge or release is authorized by this plan.
