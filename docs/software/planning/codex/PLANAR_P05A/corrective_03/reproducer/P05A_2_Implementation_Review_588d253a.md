# P05A.2 implementation review

17 December 2026 · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Changes from 834b4169 through 588d253a](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/compare/834b416942548e330aafbf7609af8f9cd668e3fa...588d253a4af17ab84ed498bc869fe53276775c12)

**Request changes before diagnostic admission.** The 16 behaviors from P05A.1 have maintained regression coverage. Four findings still affect whether P05A can certify an outcome or preserve its provenance. The most consequential one lets contradictory timing classifications pass the entire synthetic calibration.

**The native solver passed an independent small-graph check.** I computed exact-horizon costs backwards from the goal, considering every positive move duration and each permitted one-tick hold. The independent search used the existing physical evaluator and reconstructed graphs. Both certified and optimistic costs agreed with the forward solver in all **24** original schedules across 095/095 and 145/145, three arms, two domains and two policies for `neutral_000`. This tests the search recurrence at grid 5, four samples and 16 ticks. It does not establish convergence or validate the physical model independently.

## Findings

### 1. High · Contradictory feasibility claims still select 65/32

A no-wait solution is always available to a solver that permits waiting under the same task, arm, domain, time horizon and constraints. The solver may choose zero waits. This provides a direct check even before rerunning a search.

I replaced **350 of 360** successful wait-enabled outcomes in each synthetic phase with `proven_constraint_failure` and refreshed their witness hashes. All 360 paired no-wait solutions remained successful. The same 350 records changed in generation and replay. I retained one complete task key per domain so the affected groups still had finite comparisons.

| Two-phase synthetic test | Accepted outcomes per phase | Selection |
|---|---:|---|
| Unmodified control | 2,880 successes | 65/32 |
| Contradictory results | 2,530 successes and 350 infeasible | 65/32 |

[The reader](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L405) recomputes directed hops when the supplied reason is structural. The [physical failure branch](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L438) accepts the reason and matching flags without proving that no feasible schedule exists. [Reconciliation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_calibration.py#L195) compares the phases. [Pairwise refinement](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/acceptance.py#L383) treats matching infeasibility as a separate outcome. The missing check is consistency between policies within each phase.

There is also a one-field native reproducer. A one-tick task requires at least three directed moves. Changing only the reason from `structural_tick_shortage` to `proven_constraint_failure` changes the accepted classification from inadequate resolution to physical infeasibility.

**Fix and retest.** Resolve structural status from the graph before trusting the submitted reason. Check paired policies within each phase before refinement. A certified no-wait route disproves wait-enabled infeasibility. If the wait-enabled result claims an optimum, it cannot exceed that route’s cost. Keep uncertainty and censoring distinct. Require independent optimistic reachability evidence for physical infeasibility even when both policies claim failure. Preserve the existing acceptance thresholds and denominators.

### 2. High · Two different sealed results verify under one admitted identity

I opened two temporary Git checkouts using the same source, admission, production identity and SQLite supervisor. The first checkout published and sealed normally. The second checkout retained its initial snapshot. An unchanged stale checkpoint correctly failed. Re-encoding the local `max_attempts` as `3.0` instead of `3` and refreshing the local journal header allowed the second checkout to reserve, publish different bytes and seal. Both manifests verified at the same time. No supervisor records were edited.

[Accounting](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1287) uses dictionary equality, where the two numbers compare equal. [The run key](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L209) hashes their distinct JSON representations. [History lookup](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L310) therefore selects an empty history under a different key. This bypasses the independent spending and terminal records for the original run.

**Fix and retest.** Derive the supervisor key once from trusted admission inputs, source and typed limits. Use it for every read, append and sealed verification. Require type-exact canonical equality against the admitted contract before touching the writer. The original and re-encoded stale copies must both fail before writing. A legitimate clean clone must still verify.

### 3. High · A rollback can replace a settled publication

In a temporary repository I saved a genuine checkpoint just after reservation, published the first shard and settled 100 µs. Restoring that checkpoint rolled the local package back to the earlier state. The supervisor recovered the charge. The writer treated the published shard as missing, accepted changed bytes on retry and sealed the result. Readback returned `replaced` from `attempt_0002` instead of `first` from `attempt_0001`. The total 200 µs was correct.

[Supervisor history](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L298) tracks reservations and settlements. [Publication](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1008) is local, and [settlement](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1048) does not reconcile the original shard roster during recovery. This reproducer reaches the generic sealed verifier. The separate [calibration phase proofs](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/audits/p05a_calibration.py#L163) could detect a missing publication later. No production archive was created or altered.

**Fix and retest.** Bind each authoritative settlement to the published shard IDs, hashes, sizes, publisher and retry proofs, or an independently authenticated checkpoint covering those fields. Reconcile before restoration, reservation and sealing. If original evidence is missing, stop before replacement. Preserve legitimate recovery after settlement when no publication was lost.

### 4. High for numerical acceptance · A valid path can still claim a false optimum

The branch [already acknowledges this limitation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/docs/software/planning/codex/PLANAR_P05A/corrective_02/INDEPENDENT_REVIEW.md). I reproduced it with a smaller change. For the identity arm in historical B, the checked wait-enabled optimum was **0.0577882506**. The no-wait optimum was **0.0620007762**. Copying the second schedule into the first record and relabeling its policy produced an accepted `certified_optimum` **7.29% above** the verified minimum. Both reported costs now tie, so a policy inequality alone cannot catch this error.

[Step replay](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_scores.py#L269) checks route physics. [Success classification](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L399) trusts agreement between the submitted cost and submitted optimistic bound. I also reran the branch’s displaced-wait example. Both readers accepted 0.0710554971.

**Fix and retest.** Require an independently derived lower bound matching the certified cost, using exact-horizon replay or a checkable optimality certificate. A feasible route without that proof may remain an unscored incumbent. The companion test contains a small backward search for comparison. Any production verification approach still needs separate CPU and memory qualification.

## Two narrower findings

- **Medium · Unmodified application results can fail readback.** At grid 5, four samples and 16 ticks, `application_000` and `application_001` failed on both 145/145 and 175/175. Both passed on 095/095. All four failing configurations passed when only quadrature increased to eight samples. A representative edge residual was about −1.84 × 10⁻¹². The [physical evaluator](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/metrics/quasistatic_losses.py#L299) uses absolute 2 × 10⁻⁹ and relative 10⁻⁹ tolerances. The inherited [reader](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L254) uses 10⁻¹² and also compares aggregate residual to zero. Apply the frozen physical criterion consistently and independently verify the reported residual against the recomputed terms. Keep tamper checks. The test does not show failure at the proposed production settings.
- **Low · Two path fields can disagree.** [Graph validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/src/inequality_mechanisms/experiments/planar_paths/p05a_graph.py#L261) prefers `nodes` when supplied. A fixed-feed result with a valid copy in `nodes` and impossible vertex IDs in its original `path` still passed. Require the objective-specific field or reject conflicting aliases. The checked loss did not change in this test.

## Verification and scope

| Check | Result |
|---|---|
| Planar and production-guard suite | 355 passed in 443.83 s, including all mapped tests. |
| Previous review controls | All 16 [mapped behaviors](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/docs/software/planning/codex/PLANAR_P05A/corrective_02/verification/behavior_map.json) resolve to 24 collected test IDs. The unchanged external file ran with eight passes and eight failures from changed graph, stationary and supervisor interfaces. |
| New independent file | 11 failed and 8 passed in 78.07 s. The 11 failures cover the six findings above. |
| Candidate, proposed clock and science | Matched committed JSON. All 36 predecessor locks held. |
| P04 parity | 12 blocks, 432 fixed-feed and 144 timed results. Three nominal and six timed optima remained unresolved. |
| P02 and P05 | 78,336 geometry rows and 313,344 arc fractions checked. P05 remains incomplete. Both historical probes returned the expected censored exit 1 with only the witness missing and zero verified rows. |
| Repository-wide regression | Reviewed [recorded results](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/588d253a4af17ab84ed498bc869fe53276775c12/docs/software/planning/codex/PLANAR_P05A/corrective_02/verification/software_gate.json) only. 2,742 passed in the live partitions and one inherited V4.7 fixture failure passed on isolated replay. |

The code candidate is `bc089702`. Later commits add verification records. I reviewed the clean planar checkout at `588d253a` and verified the three pinned trees for v1 results, historical P05 audit and the preceding corrective packet. No repository files changed. All new checks were isolated tests or readbacks. Diagnostics remain **0/60**, calibration **0/2,880** and deterministic execution **0/39,168**.

### Reproduction

Run from the planar checkout with the external file outside the repository. Set `REVIEW_DIR` to the directory holding the file. The tested environment used Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, threadpoolctl 3.6.0 and pytest 9.1.1.

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python -B -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
PYTHONPATH="$PWD/tests/planar_paths:$PYTHONPATH" python -B -m pytest -q -p no:cacheprovider --tb=short "$REVIEW_DIR/test_p05a2_review.py"
```

The last command intentionally exits 1 on the reviewed revision. The file SHA-256 is `d7d58f313582ab2403817b3bfb7c8db404addb4867b64720a2b9fb7e91f2b7e3`. The failing assertions express the desired behavior. The two checkout tests use tiny temporary Git repositories with a test supervisor. The calibration tests exercise software reconciliation only.

**Recommendation.** Reopen D2 and D5, tie D4 sealing to authoritative publication history, and require a separate timing proof before scoring. Preserve the current scientific holds and all frozen evidence.
