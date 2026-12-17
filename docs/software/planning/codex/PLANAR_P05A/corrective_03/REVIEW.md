# P05A.3 timing decisions and publication custody

The software candidate is `89cfe2bea665ca6b748d3298c3ab88688e41c249` on [draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35). The pinned review revision `588d253a4af17ab84ed498bc869fe53276775c12` reproduced 11 named failures and eight passing controls. The separate synthetic fixture exposed one incorrect positive and passed the no-wait control. All five scientific runs remain reserved. Owner review is pending.

## Timing and physical work

The independent verifier computes the certified and optimistic exact-horizon costs on the represented directed graph. It checks topology before physical classification and derives transition costs for the named arm, domain, fixed deadline and integer clock. It processes states in order of arrival and considers every eligible positive move duration and each permitted one-tick hold. The two passes run serially, using bounded transition blocks and one live label table. The producer's forward search is unchanged.

- On 095/095 `neutral_000`, identity and historical B at 5/4/16, the independent optima are **0.0577882506 with waits** and **0.0620007762 without waits**. The verifier rejects the no-wait schedule relabeled as wait-optimal and the displaced-hold claim of 0.0710554971. The 24 native schedules agree with the backward check and the forward solver.
- Each phase checks the two policies before comparisons. A surviving certified no-wait witness disproves a wait-enabled failure. The 350 contradictory records fail when inserted into generation, replay, or both. Matching false physical failures require independent evidence and fail on the native positive control. A missing counterpart prevents promotion.
- A real three-hop shortage at one tick retains its structural cause. The verifier preserves certified incumbents, optimistic-only reachability, proved physical failure, and producer censors. A verifier work or memory limit yields incomplete verification.
- The one-edge synthetic fixture now constructs the optimal schedule for each policy with individual charged holds. The corrected fixture and proof-backed, full 2,880-row inventory per phase pass all 40 groups and 2,304 comparisons and select 65/32 **in the software fixture**.
- Twelve native application controls across 095/095, 145/145 and 175/175 at four and eight samples bind all 360 rows with their measured statuses. For example, 145/145 `application_000`, four-bar historical B at 5/4/16 retains a certified incumbent of 0.6580081503 and optimistic bound 0.5677684624, with no finite optimum score.
- The reader applies the frozen work-balance criterion of 2 × 10⁻⁹ absolute and 10⁻⁹ relative tolerance. It separately recomputes signed work and verifies the serialized residual exactly. Fixed-feed routes use `path`, and sampled routes use `nodes`. Conflicting or extra aliases fail.

The 24 isolated verifier calls evaluated 91,953 transition cells and attempted 377,866 relaxations in 0.603 CPU seconds. The largest live label table was 11,288 bytes. See [verified timing examples](verification/timing_examples.json) and [the verifier design and resource scope](TIMING.md).

## Publication custody

One stable admitted slot binds the typed source, configuration, banks, roster and limits to its authoritative history. The same slot applies across competing checkouts and source revisions. Re-encoding a local integer as a float or Boolean cannot obtain an unused history.

The supervisor records authorship, staged byte identity and retries independently of the package. Settlements authenticate the entire ordered publication and revalidation record for their attempt, including an empty record. Active recovery reconciles a provable crash tail once or holds before writing. A rollback before a paid publication cannot replace its bytes or publisher. Explicit same-phase retry preserves the verified original and adds only missing work.

One native task was solved in separate generation, same-phase retry and independent replay, then sealed and verified after a nonlocal Git clone. The clone retained the original publisher, proofs and charges. Its 30 software rows are an incomplete calibration inventory. See [the crash matrix](RECOVERY.md).

## Verification

- The maintained suites cover all 19 review cases, both supplementary controls and all 16 P05A.1 behaviors. The unchanged external files reported 21 passes and 0 failures. See the [behavior map](verification/behavior_map.json) and [software receipts](verification/software_gate.json).
- The focused planar and production guard suite passed 413 tests. The complete regression reconciled 2,801 distinct tests with zero skips. The inherited V4.7 custody test failed in the live checkout because its historical launch receipt was absent. It passed against a six-file, hash-checked isolated fixture made from archived bytes.
- Ruff, formatting, strict mypy and the V4.2B, V4.3A and V4.4 quality gates passed. The readbacks retained the original P05 censor results and all 36 predecessor locks.
- P04 matched all 12 blocks, 432 fixed and 144 timed results, with three nominal and six timed optima still unresolved. Streamed parity used 221.818 CPU seconds and peaked at 538,591,232 bytes RSS in this coarse software check.
- P02 compatibility checked 78,336 geometry rows and 313,344 finite arc fractions. The historical P05 probes each returned expected exit 1 with only `witness` missing, 33 locks and zero verified rows.
- The v1 results, historical P05 audit and both previous corrective packets retain all four pinned Git trees.

See the [archival readback receipts](verification/readbacks.json) and [original baseline inputs](reproducer/SHA256SUMS).

## Diagnostic readiness

P05 remains `incomplete_execution` and its numerical gate remains `not_run`. Verified scientific counts remain 0/60 diagnostic rows, 0/2,880 calibration attempts and 0/39,168 deterministic attempts. Qualified resource keys remain 0/150 for calibration and 0/102 for deterministic execution. V4.7 C4 remains closed.

The [readiness checklist](DIAGNOSTIC_READINESS.md) records the prospective production supervisor, generation and replay memory qualification, and owner admission decisions still required. The measured timing-proof counters are from isolated controls. They cannot qualify a fine-grid process-tree bound.

## Reproduce

Use the recorded Python environment and the exact commands in the software and readback receipts on a clean source checkout. Each test or readback uses the admitted archival data or an isolated software fixture. Run the unchanged external checks as recorded. The baseline checker applies to the pinned predecessor. Verification commit `5b516ce62ba978c2e1b8629e91cb461e91600ebd` is separate from the source candidate.
