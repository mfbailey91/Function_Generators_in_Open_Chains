# P05A.1 implementation review

17 December 2026 · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Six commits from a0b2c27c to 834b4169](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/compare/a0b2c27c1ee371fd06d146b3226a4020153d2e80...834b416942548e330aafbf7609af8f9cd668e3fa)

**Request changes. Reopen C1 and C3 before accepting the software gate.** The branch correctly holds scientific execution. Two separately corrupted synthetic inventories still passed calibration and selected a 65-point grid with 32 edge samples. A valid sealed package failed independent verification after an ordinary Git clone. These findings concern the validation code. No new scientific observations exist to invalidate.

## Findings in priority order

### 1. High · A result can be attributed to a different mechanism

In the native test configuration (grid 5, 4 samples, 16 ticks) I solved `neutral_000` for two different cases. Changing only the first observation’s outer `case_id` to the second case let all 30 attempts bind to that case. The four-bar on `historical_b` with waits illustrates the effect.

| Observation | Graph nodes | Timed loss |
|---|---:|---:|
| Native 095 / 095 | 51 | 0.0338474880 |
| Native 145 / 145 | 83 | 0.0452535653 |
| 095 / 095 relabeled as 145 / 145 and accepted | 51 | 0.0338474880 |

[Binding](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/calibration_batches.py#L216) assigns the key using the observation. [Graph validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L537) checks the form of the digest. The checker lacks an independently expected graph identity for that case. [Step validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L235) also accepted edge index zero for three distinct directed steps.

**Acceptance test.** Capture case and graph identity together during construction. Reconcile against the frozen case, task, grid and quadrature using an independently derived graph or authenticated graph description. Check that every path index names its stated directed edge and coordinates. Reject both substitutions while preserving the two valid native controls.

### 2. High · Moving schedules can report zero measured ticks

[Clock validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L187) exempts zero if the `stationary_point` key exists, including a null value. [Moving path validation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L354) then uses requested ticks. All 12 native moving results still scored identically after this mutation. In the synthetic inventory I changed all 720 timed rows in each phase, refreshed their witness digests and left the nonzero step schedules intact. Reconciliation accepted 2,880 unique attempts and selected 65/32.

**Acceptance test.** Require an exact measured horizon for every moving task. Permit zero only after frozen endpoint equality and a valid stationary certificate. Reject zero with an absent, null or unrelated certificate before scoring. Keep the five existing stale 32-tick tests.

### 3. High · Primary scores can disagree with the measurements

[The solver](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/calibration_probe.py#L518) returns travel and capacity. [The checker](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L419) accepts the generic `value` without requiring agreement. A native travel measurement of 1.470028 and capacity of 3.213361 each scored 1234.5 when only that field changed. A fixed-feed success with `effort_upper = [999, 999]` also passed.

In a separate synthetic run, all 720 load records in each phase reported demand 2, capacity 0.5 and score 1.0. With corrected digests, [reconciliation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_calibration.py#L176) again accepted all 2,880 attempts and selected 65/32. The matching control with demand, capacity and score all equal to 1.0 passed as expected.

**Acceptance test.** Derive each score from its objective-specific fields and reject contradictions. Check finite capacity against the demand convention, preserve the typed ideal-direction case, and verify fixed-feed rate, effort, duration and loss components. Require each phase to pass these checks independently before comparing the pair. Update the synthetic fixture so it supplies the same required fields as native results.

### 4. High · Sealed evidence fails verification on a fresh checkout

I published two shards in an isolated Git repository, sealed them, committed the evidence and verified it locally. After `git clone --no-local`, every package file matched byte-for-byte. [Sealed verification](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L1547) still rejected it because [the file check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L464) requires the original filesystem device and inode. Even an uninterrupted publication fails.

**Acceptance test.** Keep original inode checks during live publication and recovery. On sealed readback, verify regular files, safe paths, authenticated hashes, manifest, source identity, publisher and any required retry proof. A fresh clone must verify. Altered bytes, aliases and missing proofs must still fail.

### 5. High before production · A joint rollback can erase a charge

Restoring only `resume.json` correctly blocked reuse. Restoring both that file and `attempt_journal.jsonl` to a consistent pre-attempt snapshot after a settled 100 µs interruption allowed an identical `attempt_0001`. Spending was zero and no meter lookup occurred. [Journal reconciliation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L247) compares two files within the same package. [Reservation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_recovery.py#L723) derives the next ordinal from that history.

**Acceptance test.** Require a supervisor record independently enumerable by immutable run identity outside the package rollback boundary. Recover the settled charge and advance the ordinal, or refuse before writing. This is a stronger failure model than a single stale ledger. The production meter remains unbound.

### 6. Low · The stationary boundary fails a writer-to-checker round trip

At identity `q = (0, 0)` under +Y force 0.5, [the writer](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/loss_study.py#L716) correctly emits `unresolved_feasibility` for fixed feed and `unresolved` for timing. [The checker](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/p05a_operands.py#L156) expects the timed spelling for both. Tests at 0.25 and 0.501 passed. Preserve the uncertainty classification and validate the expected status by objective. All 128 frozen tasks are moving.

**Separate near-axis observation.** In an isolated +X identity example moving from (0, 0) to (10⁻¹³, 0), the [primary load graph](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/calibration_probe.py#L484) classified the direction as ideally unbounded while the [matched loss control](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/loss_study.py#L363) reported a capacity of 5 × 10¹² for the same path. Only the first graph enables the P05A sampled direction threshold. Align the policies or explicitly identify the raw control. This example is outside the frozen task bank and the companion test count.

## What held up

| Fresh check | Result |
|---|---|
| Planar suite and V4 production guard | 283 passed, 96.26 s |
| Candidate and science readbacks | Both matched the committed JSON. All 36 predecessor locks verified. |
| Clock check | All five proposed settings cleared the structural screen. The 128/256/512 ladder remains prospective. |
| P04 streamed parity | 12 blocks, 432 fixed-feed and 144 timed records. Three nominal and six timed optima remain unresolved. |
| P02 compatibility | 78,336 geometry rows checked. Only recorded CPU time differed from the receipt. |
| P05 review and both historical probes | Review passed with `incomplete_execution`. Both probes returned expected exit 1, censored, missing `witness`, zero verified rows. |
| External regression file | 11 failing cases and 5 passing controls across six findings. Lint passed. |

I reviewed the [2,671-case full-suite receipt](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/docs/software/planning/codex/PLANAR_P05A/corrective_01/verification/software_gate.json) without rerunning that suite. It records an inherited V4.7 missing `launch.json` failure that passed in isolation with six checked inputs, plus three timeout cases that passed on retry. The planar checkout stayed clean. The historical result tree remained `1eff6f8f10f18c8e2692cc33848dd98d48464b96`.

## Reproduce and decide

Use the planar checkout at `834b4169` with Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1 and threadpoolctl 3.6.0. Keep the companion test outside the repository. Set `REVIEW_DIR` to its containing directory.

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python -B -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
PYTHONPATH="$PWD/tests/planar_paths:$PYTHONPATH" python -B -m pytest -q -p no:cacheprovider --tb=short "$REVIEW_DIR/test_p05a1_review.py"
```

The last command should exit 1 at this revision. Its assertions specify the desired behavior. The test uses native small probes, the repository’s synthetic inventory and isolated Git fixtures with controlled meter responses. It does not launch a campaign. The test file SHA-256 is `8fa918cdb93519283b1bd651dfc30e50c56cb09727b27eb8de89f06eba0a45b3`.

**Next decision.** Fix the calibration and recovery checks, rerun these controls, and retain the [execution hold](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/docs/software/planning/codex/PLANAR_P05A/progress.json). The [production check](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/audits/planar_p05a.py#L331) correctly requires independent generation and replay memory bounds. Include the extra live copy of the [wait arrays](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/834b416942548e330aafbf7609af8f9cd668e3fa/src/inequality_mechanisms/experiments/planar_paths/loss_study.py#L560) in those bounds or mask them in place for streaming. Clock adoption, metering and registered allowances remain separate prerequisites. All five run IDs are reserved. Verified counts remain 0/60 diagnostic rows, 0/2,880 calibration attempts and 0/39,168 deterministic attempts.
