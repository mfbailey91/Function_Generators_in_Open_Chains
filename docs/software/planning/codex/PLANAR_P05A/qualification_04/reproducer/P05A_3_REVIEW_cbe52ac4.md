# P05A.3 implementation review

17 December 2026 · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Seven commits reviewed](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/compare/588d253a4af17ab84ed498bc869fe53276775c12...cbe52ac457f2eacaf17de95f95beb867e2326a6e) · [Candidate source 89cfe2be](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/89cfe2bea665ca6b748d3298c3ab88688e41c249)

**Decision — advance to P05A.4 engineering and keep diagnostics on hold.** The six original findings are covered by passing regressions. Keep the forward solver, independent timing proof and recovery architecture. Close the specific gaps below while qualifying the two proposed diagnostics. The most consequential planning risk is the cost of proving a result after solving it.

The reviewed checkout matched the GitHub head `cbe52ac457f2eacaf17de95f95beb867e2326a6e`. Source, tests, configuration and results have no changes since the candidate source commit. The subsequent commits record verification. The earlier review package in the repository matches the original checksums.

## 1. High · The verifier can exhaust its budget on much smaller graphs

The [proof defaults](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_timing_proof.py#L38) allow 4 million evaluated transition cells, 40 million attempted relaxations and a 4 MiB transition cache per proof. A relaxation is an attempt to improve a route cost. The [producer](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/loss_study.py#L426) has no corresponding default cap on either work count. Both [batch validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/calibration_batches.py#L92) and [serialized reconciliation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_calibration.py#L188) construct their own default verifier. [The reader](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L469) correctly withholds the score on exhaustion, then raises a generic exception. A production adapter needs to preserve the distinction between a resource stop and an invalid scientific record.

**Controlled result.** I used the planned 175/175 case and `application_000` on a smaller graph with 1,523 nodes and 10,696 directed edges. These tests isolate the independent proof for the identity arm, full paired domain, with waits. The grid is 17 with four edge samples. The physical deadline is fixed. Each pair changes one software limit.

| Ticks | Cache | Relaxation cap | Cells evaluated | Relaxations attempted | Outcome |
|---:|---:|---:|---:|---:|---|
| 64 | 4 MiB | 40M | 3,999,730 | 1,231,391 | Cell limit |
| 64 | 16 MiB | 40M | 559,090 | 11,610,292 | Bounds agree at 0.584277315 |
| 128 | 24 MiB | 40M | 1,087,987 | 40,000,972 | Relaxation limit |
| 128 | 24 MiB | 80M | 1,087,987 | 68,965,480 | Bounds agree at 0.547142443 |

At 64 ticks the smaller cache forced more than seven times as many evaluations before stopping. At 128 ticks the evaluated cells stayed identical while the relaxation limit determined completion. Counts include the attempted block that crossed the relaxation cap. The two clock settings represent different discrete problems. These values say nothing about convergence or a transmission advantage.

A second check used 095/095, `neutral_000`, historical B, grid 9, four samples and 512 ticks. The default proof stopped with just 151,635 evaluated cells. A two-pass upper bound of 80,022,528 relaxations let it finish at 58,957,938 with equal bounds of 0.0412820663. The test allowances are local sensitivity checks. Neither proposed diagnostic has been executed.

**Consequence.** Qualify work and memory together. Measure repeated transition evaluations, block scans, candidate visits, successful relaxations and replay. Set bounded limits at the run level. Raising the cache alone cannot resolve both failures.

## 2. High for reporting · Comparison values can change while the scored route stays intact

[The observation writer](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/calibration_probe.py#L197) includes direct joint interpolation and matched feasible routes. [Fixed-feed replay](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_scores.py#L108) disables matched controls and [score verification](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_scores.py#L152) checks the selected graph path. The auxiliary comparisons remain unchecked by this reader.

On 095/095, `neutral_000`, four-bar, historical B, 5/4/16, the direct route cost 0.025747742 and the selected graph route cost 0.034875458. Changing the direct loss to 10 reversed the comparison. In a separate test, changing the matched load-route loss from 0.034875458 to zero contradicted the producer’s [optimality check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/loss_study.py#L392). After refreshing each witness digest, both serialized phase readers accepted both changes.

The selected score remained unchanged. These experiments exercise raw rows in each phase. They do not demonstrate modification of a sealed archive or promotion of a corrupted full campaign. Independently replay each comparison used in reporting, including its feasibility status, or explicitly remove it from verified claims in a versioned format.

## 3. High for qualification · Recorded work can be physically impossible

The [producer](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/calibration_probe.py#L228) retains the theoretical one-pass work and the actual attempted relaxations. [Timing validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L310) verifies the scientific decision but accepts impossible work fields. The native binder accepted an empty work object or −1 attempts. Both serialized phase readers accepted −1 move arcs or −1 attempts after digest refresh.

Derive theoretical work from the trusted graph using [the existing count function](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/search/timed_paths.py#L83). For the fixture the original values were 867 layer states, 13,056 possible move arcs, 816 possible holds and 6,530 measured relaxation attempts. Compare measured counts with independent, attempt-bound events. The theoretical and measured quantities need different checks.

## 4. High for publication · The recorded digest can describe the wrong bytes

[Publication](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1115) hashes the staged file after writing. In a temporary checkout I injected a same-length, same-inode change immediately after the genuine write and sync. The caller supplied `{"score":1}`. The staged file became `{"score":2}`. The generic writer settled and sealed, and the generic custody reader returned 2.

The fault was deliberately injected. No production data changed, and the experiment did not bypass an independent scientific rerun. Hash the immutable caller payload first. Check the staged file against that digest, the original file identity, size and link count before recording publication. Recheck across the link boundary. Preserve an inconsistent transaction for investigation.

## 5. Medium · Interrupted finalization applies the portable archive rule too early

After a real process kill following the manifest link, I substituted a different file with identical bytes. The interrupted cleanup finalized it. An unchanged package recovered correctly and changed bytes were rejected. [Seal verification](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L2127) always passes the sealed flag, so [the shard check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L772) skips the original file identity. Keep active identity checks until external finalization. A finalized, read-only Git clone must still work with new file identities.

## Why the next step should be a bounded diagnostic rehearsal

Both historical probes stopped at the aggregate RSS watchdog. The new solver streams its calculations and now needs an independent proof. The [current memory check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/audits/planar_p05a.py#L331) deliberately supplies no independent phase bounds. The [live-stage model](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/audits/p05a_memory.py#L30) has no dedicated timing verification stage. The [supervisor interface](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/src/inequality_mechanisms/experiments/planar_paths/p05a_supervisor.py) still needs a production implementation.

| Proposed diagnostic | Historical nodes / directed edges | One label table | Possible edge-duration pairs | Unpruned move arcs per pass |
|---|---:|---:|---:|---:|
| Timing 65/32/512 | 22,203 / 159,456 | 86.90 MiB | 81,641,472 | 20,941,037,568 |
| Spatial 129/32/256 | 88,211 / 636,592 | 172.96 MiB | 162,967,552 | 20,941,330,432 |

These are arithmetic counts using authenticated historical dimensions. The full unpruned move count is E × H × (H + 1) / 2, before holds. Reachability pruning can reduce the work considerably. Tile padding, eviction and repeated passes affect evaluation cost. Storing two dense binary64 costs for every edge-duration pair would require 1,245.75 and 2,486.69 MiB respectively. The latter alone exceeds the 2 GiB process ceiling.

I would evaluate the timing diagnostic first if both qualify. It has a smaller label table. Raw arc counts give little reason to expect a shorter CPU time. The next milestone should deliver one independently replayable, metered 30-row **rehearsal** with interruption and retry on a reduced fixture, plus a separate readiness decision for each proposed shape.

## Verification record

| Check | Evidence in this review |
|---|---|
| Original 19 regressions and two supplementary controls | Reran unchanged. 21 passed in 109.26 s. |
| Focused repository checks | 155 passed in 150.10 s across timing, physics, recovery, portability, memory, registry and production guards. Includes the 24 native timing comparisons. |
| Additional review suite | 8 expected rejection failures and 13 passes. The passes include seven work-limit characterizations and six unchanged or correctly rejected controls. |
| Candidate, clock and scientific readbacks | All three exited 0. 36 predecessor locks verified. The static predecessor still flags unverified SciPy BLAS/LAPACK identities for resource projection. |
| Historical spatial and timing probes | Both exited 1 as expected, censored, 33 locks each, only the witness missing and zero rows verified. |
| Full regression and P04 streaming parity | Inspected [recorded receipts](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/docs/software/planning/codex/PLANAR_P05A/corrective_03/verification/software_gate.json) and [readbacks](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/cbe52ac457f2eacaf17de95f95beb867e2326a6e/docs/software/planning/codex/PLANAR_P05A/corrective_03/verification/readbacks.json). No fresh full rerun. Of 2,801 reconciled tests, one inherited V4.7 case needed an isolated archived fixture. |

The companion package includes the exact cases, commands, baseline checker and read-only dimension calculator. No repository changes, run admissions, budget changes or new scientific runs. The numerical gate remains `not_run`. Diagnostics 0/60, calibration 0/2,880, deterministic comparison 0/39,168.
