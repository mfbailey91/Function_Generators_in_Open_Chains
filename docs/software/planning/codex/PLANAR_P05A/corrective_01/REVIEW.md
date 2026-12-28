# P05A.1 corrective review

P05A.1 stays on `codex/planar-load-paths` in [draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35).
The reviewed baseline is `a0b2c27c1ee371fd06d146b3226a4020153d2e80`.
The software candidate is `e11fcb3e8384a97a8b3fcdc0d7062b4c0816de43`.
The original [review reproducer](reproducer/test_p05a_review.py) ran
unchanged before implementation and reported seven failures and two
passes. Its [baseline receipt](reproducer/P05A_1_BASELINE.json) pins the
original source and test hash.

## Finding-to-test map

| Baseline check | Maintained regression and expected disposition |
| --- | --- |
| 32-tick data accepted under five newer settings | `test_archived_32_tick_result_rejected_before_and_after_binding` parameterizes all five settings and first binds a valid neighboring control. `test_identical_phase_rows_reject_legacy_clock_even_with_rehashed_witness` rejects stale data in both phases and rejects the prior raw schema. |
| Matching contradictory raw records could select a setting | `test_identical_malformed_phase_records_cannot_score_an_incumbent` rejects both raw copies even when their scores agree. `test_each_measured_operand_rejected_independently` checks grid, quadrature, task, deadline, wait, reason, and witness. The signed-work and fixed-feed bound controls exercise independent validation of route data. |
| Zero motion appeared feasible beyond the motor effort limit | `test_p05a1_stationary.py` checks force 0.25, boundary 0.5, overload 0.501, both domains and timing policies, timed-only execution, exact stationary Q, and a positive-duration hold. |
| Ledger rollback erased a settled charge | `test_rolled_back_ledger_cannot_erase_charge_or_reissue_attempt` retains the independent 100 μs journal and rejects the rolled-back mutable ledger before writing. `test_separate_generation_replay_and_retry_cpu_partitions` verifies separate 10 s, 10 s, and 1 s caps and the two 8 s phases. |
| A seal could retain an interrupted publisher without an accepted proof | `test_interrupted_publication_requires_exact_metered_same_phase_retry` rejects missing, differing, foreign, cross-phase and bad meter proofs. The passing retry preserves the original inode, author, bytes and charge. `test_verified_interrupted_batch_reconciles_after_independent_replay` follows measured v2 raw rows through real isolated publication, recovery, seal, verifiable phase ownership and numerical reconciliation. |
| Six bytes passed the whole-process memory check | `test_p05a_memory.py` checks the recomputed array minimum, authenticated graph dimensions, generation and replay, exact watchdog-margin equality, overflow by one byte, layout and dtype changes, and absent independent phase bounds. |
| Four evaluated duration cells were reported after five actual calls | `test_timed_paths_streaming.py` compares the final counts against observed callbacks, including traceback, a reconstruction cap and evaluator failure. The exact optimum remains 2. |
| Positive full calibration inventory | `test_complete_test_only_inventory_passes_both_families` carries valid v2 synthetic operands for all 2,880 attempts. It checks 40 groups and 2,304 adjacent comparisons, selecting 65/32 after all numerical gates. |
| Positive P04 incumbent control | `test_real_p04_incumbents_are_retained_but_never_scored` reads the actual 12 blocks and preserves the nine unresolved nominal and timed optima as unscored and all 207 other nominal/timed costs as finite. |

The original frozen study retains its protocol, tolerances and review scope. The historical
result tree is `1eff6f8f10f18c8e2692cc33848dd98d48464b96`; the historical
audit tree is `6a59175a6a566be1d2c47d53d1ff1dea2a39b00f`. All 36
P05A predecessor locks verify.

## Run readiness

| Phase | Verification and outstanding bound |
| --- | --- |
| Generation | The exact streamed solver records duration requests, actual evaluations, cache hits, relaxations and traceback, including censors. Native wait evaluation uses bounded blocks. Whole-process upper bounds for fine geometry and overlays, static and fixed route search, coefficient preparation, Python/library overhead, and concurrent supervisor/publication scratch remain unqualified. |
| Independent replay | Sealed readback independently verifies raw operand identity, measured horizon, exact ordered endpoints, step clocks, signed work and outcome semantics. It derives scores from both metered phases and compares the complete records. No independent fine generation/replay meter or upper memory proof is registered. |
| Bounded retry | The durable journal binds run identity, phase, reserved cap, ordinal and metered charge. Interrupted retained work must match a completed metered same-phase scratch reproduction. The isolated checks meter controlled receipts. A source-owned production supervisor must still independently supply startup, worker, publication and finalization receipts. |

The coarse streamed P04 compatibility check used 329.704
CPU seconds and peaked at 503,103,488 bytes RSS.
It reproduced all 12 blocks, 432 fixed-feed and 144 timed records,
including three and six unresolved optima respectively.

Using the archived fine graph dimensions only, the recomputed binary64
label table is 181,361,816 bytes for the spatial proposal and
91,121,112 bytes for the timing proposal. The solver, cache, nominal
move/hold coefficients and wait table require conditional minima of
477,191,668 and 178,320,420 bytes, respectively. Native model blocks and
the remaining simultaneous process components need their own verified
bounds. A checked v2 envelope requires each phase to fit the 2 GiB
process-tree ceiling with the 256 MiB watchdog margin. These component
estimates leave fine runtime and total peak memory unknown.

All five scientific IDs remain reserved. New diagnostic rows are
**0/60**, calibration attempts **0/2,880**, and deterministic attempts
**0/39,168**. P05 remains `incomplete_execution`. The next allowed
step is a separate diagnostic readiness review after the production
meter and independent live-memory attestations are available. Explicit
clock adoption and registered generation, replay and retry allowances
are required before a diagnostic. The V4.7 C4 hold and owner review
remain pending under their existing dispositions.

## Reproduction

Use the linked worktree and installed Python 3.11.15, NumPy 2.4.6,
SciPy 1.17.1 and threadpoolctl 3.6.0. The software checks ran with one
numerical thread per process and isolated temporary caches. The
regression covered every project test in disjoint partitions. Candidate
preview was generated only in a temporary file.

```sh
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 MPLBACKEND=Agg
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
python -m pytest -q -p no:cacheprovider tests/planar_paths tests/v4/test_v4_production_guard.py
python scripts/check_planar_p05a_candidate.py
python scripts/check_planar_p05a_clock.py
python scripts/check_planar_p05a_science.py
python scripts/check_planar_p05a_timing_parity.py
python scripts/check_planar_paths_protocol.py
python scripts/check_planar_p01.py
python scripts/check_planar_p02.py
python scripts/check_planar_p02.py --p05a-compatibility
python scripts/check_planar_p03.py
python scripts/check_planar_p04.py
python scripts/check_planar_p05_review.py
python scripts/check_planar_p05_probe.py p05_probe_spatial_fine_v1
python scripts/check_planar_p05_probe.py p05_probe_timing_fine_v1
python -m pytest -q -p no:cacheprovider
```

The separately executed historical probe checks must each return
exit 1 with their original manifest SHA-256, typed censor, one
missing witness, 33 locks and zero verified rows. All software
results, including any separately replayed inherited custody
failure, are recorded under [verification](verification/).
