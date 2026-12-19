# P05A.4 | Qualify the two planar diagnostics

**Codex implementation plan · 17 December 2026 · [Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Reviewed head cbe52ac4](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/cbe52ac457f2eacaf17de95f95beb867e2326a6e)**

**Deliverable.** Demonstrate a complete reduced diagnostic through publication, an interrupted attempt, a bounded retry, independent replay and read-only verification. Produce a decision for each proposed full setting with defensible CPU, memory and storage requirements. Preserve every scientific hold. A measured inability to fit is a useful result.

**Why now.** P05A.3 passed its original 21 external checks. The new verifier reached its work limits on reduced graphs. The reader accepted altered comparison and work fields, and two publication faults escaped detection. Close these specific defects as part of building the diagnostic path. Keep the physical model, graph, forward solver, independent arrival-order proof and acceptance rules.

## Scope and ownership

Use the existing `codex/planar-load-paths` worktree. Read its `AGENTS.md` and `docs/software/planning/ACTIVE_SPRINT.md`, then the required V4.8 references in order, inherited `PLANAR_PATHS` mission, progress, log and inputs, and ADRs 027–029 and 031. Under `docs/software/planning/codex/PLANAR_P05A/` read the README, mission, progress, log, handoff, resources, resource plan and `corrective_03/` review, timing, recovery and readiness notes. Read the companion independent review. Preserve existing work on any newer descendant.

Paths below are relative to the planar checkout. Unless qualified, module names refer to `src/inequality_mechanisms/experiments/planar_paths/`. Keep implementations in the package. Put maintained tests in `tests/planar_paths/` and new review material under `docs/software/planning/codex/PLANAR_P05A/qualification_04/`.

| Ticket | Lead and dependency | Evidence required |
|---|---|---|
| F0 | Integrator first | Reproduced failures and verified positive controls |
| F1 | Recovery owner after F0 | Correct original bytes through external finalization |
| F2 | Timing owner after F0 | Bounded producer and independent proof with measured scaling |
| F3 | Scientific reader owner after F0 | Verified comparison controls, work and exact diagnostic roster |
| F4 | Supervisor owner after F0, integrate with F1 | Durable history and measured process accounting |
| F5 | Resource owner in parallel, integrate F2–F4 | Independent phase bounds and per-probe decision |
| F6 | Integrator and separate reviewers | Isolated trial, full regressions and review packet |

The integrator owns shared configuration, `calibration_probe.py`, `calibration_batches.py` and the common adapter interfaces. Coordinate changes to `p05a_operands.py` through the reader owner. Commit behavioral tests before fixes. Update the current progress and run log at meaningful milestones. Continue independent work when one gate is blocked.

## F0 · Establish both baselines

Keep the packet outside Git. Set `PACKET` to that directory. Use the pinned project environment with Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, pytest 9.1.1 and threadpoolctl 3.6.0. Confirm the numerical backends and machine identity separately.

```sh
git worktree list
git status --short --branch
git rev-parse HEAD
git merge-base --is-ancestor cbe52ac457f2eacaf17de95f95beb867e2326a6e HEAD
(cd "$PACKET" && shasum -a 256 -c SHA256SUMS)
export PYTHONPATH="$PWD/tests/planar_paths:$PWD/src${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1 MPLBACKEND=Agg
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 BLIS_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1
PREV=docs/software/planning/codex/PLANAR_P05A/corrective_03/reproducer
(cd "$PREV" && shasum -a 256 -c SHA256SUMS)
python -B -m pytest -q -p no:cacheprovider --tb=short "$PREV/test_p05a2_review.py" "$PREV/test_p05a3_fixture_control.py"
python -B "$PACKET/check_p05a4_baseline.py"
python -B "$PACKET/p05a4_scale.py" | diff -u "$PACKET/P05A_4_SCALE.json" -
```

The first suite should pass all 21 earlier cases. The new checker expects pytest exit 1 with eight named failures and 13 passes on the pinned revision, then exits 0 itself. If HEAD advanced, use a separate clean checkout for that baseline. Never reset the active checkout. Save raw logs, version and test digests. Map all cases to maintained tests. The earlier package already lives in the frozen tree.

**Stop conditions for the sprint.** Do not edit historical packages, make production admissions, choose a clock, register allowances, create reserved run directories or run the proposed fine settings. Exercise the real adapters on small isolated controls. Keep `software_only`, all five registrations reserved, and all clocks prospective. Do not restart V4.7 or activate later stages.

## F1 · Require the original scientific bytes until finalization

Modify `p05a_recovery.py`, specifically `RecoveryWriter.publish`, `_verify_shard_events`, `_verify_seal` and both normal and interrupted terminal paths.

1. Derive expected length and SHA-256 from the immutable caller bytes before staging. Bind the opened regular file to its recorded device and inode. After sync and before the external publication append, verify identity, safe path, single link, size and contents against that expectation. The intended digest belongs in the authenticated record.
2. Verify again at publication, accounting for the exact temporary two-link interval. A crash or mismatch must preserve the original state needed for reconciliation. Never allow a paid shard to become missing work. Reject mismatches before further publication or completion. Account for any metered work already performed.
3. Apply original file identity checks while external finalization is pending. Today `_verify_seal` passes `sealed=True` unconditionally. Separate active cleanup from portable readback. Verify the external terminal state before allowing changed inodes on finalized clones. Preserve read-only legacy support.

**Acceptance.** All five supplied custody cases pass. The changed staged score must fail before the publication event. A same-content replacement after the manifest link must fail without advancing history or changing the snapshot. Keep legitimate cleanup, changed-content rejection and nonlocal clone readback. Test death around each append, link, unlink and finalize, plus an unchanged successful retry and rollback after settlement. Preserve the original publisher and charges. No test may pass solely because an earlier unrelated check rejected the fixture.

## F2 · Make proof cost explicit and bounded

Start with `loss_study.StreamedTiming`, `search/timed_paths_streaming.py`, `p05a_timing_proof.py`, `calibration_probe._evaluate_arrays`, `calibration_batches.evaluate_batch`, `p05a_operands._timed_outcome` and `p05a_calibration.reconcile_calibration`.

- Define an immutable, typed work contract for each proposed shape and phase. Include producer and verifier work caps, cache and block sizes, memory, per-attempt and aggregate bounds. Bind it to the proposed run, source, graph, tasks, model, policy, clock and execution regime. Pass it through solving, validation, independent replay, retry and sealed readback. Require finite, explicitly supplied limits at the production boundary. Keep the old defaults available to the pinned tests.
- Count attempted and completed evaluations, cache hits and evictions, repeated evaluation, padded cells, scans, eligible proposals, denied blocks, actual relaxations, holds, traceback, physical witness replay, proof reuse and both proof passes. Separate attempted from performed work at a boundary. Check counters even when a call stops. Include topology and setup before the first label allocation.
- Give proof exhaustion a typed incomplete outcome at the adapter boundary. Preserve the limit, counters, affected key, phase, prior incumbent and remaining denominator. Invalid inputs remain errors. A censored producer stays censored. A proof stop cannot turn into infeasibility, an optimum, a completed row or an automatic retry. Only authenticated meter evidence may authorize a terminal metered censor.
- Run the seven supplied small-graph characterizations with fixed inputs. Preserve the original signatures on the baseline. For candidate tests, require exact agreement on completed optima, bounds and statuses, plus separately induced, deterministic exhaustion tests. An optimization may legitimately make an earlier stop disappear.
- Profile the same cases before and after any performance change. First examine repeated transition evaluation and inactive scans. Compare bounded cache and tile schedules under the same live-memory allowance. Preserve chronological binary64 accumulation, deterministic witnesses, both policies, nonmonotone duration feasibility and all unresolved transition rules. Keep the independent verifier independent. Require the existing exhaustive and backward checks. Consider a compiled kernel only after profiling identifies a dominant loop.

| Reduced control | Required observation at the pinned revision |
|---|---|
| 175/175 application 000, identity full, 17/4/64 | 4 MiB hits the cell cap. 16 MiB finishes in 559,090 evaluations. |
| Same task at 17/4/128 | 24 MiB and 40M relaxations stop. 80M finishes in 68,965,480 relaxations. |
| 095/095 neutral 000, identity historical B, 9/4/512 | The analytic two-pass limit permits 58,957,938 relaxations and equal bounds. |
| 145/145 neutral 000 and other small cases | Preserve the paired results and exact input identities in the supplied tests. |

All four examples use the wait-enabled policy. Add no-wait neighbors. The listed allowances are isolated test inputs. Do not extrapolate a funding request from them alone.

## F3 · Validate the controls and all 30 diagnostic keys

Use `p05a_scores.fixed_feed_replay`, `verify_primary_score`, `p05a_operands`, `calibration_probe._loss_observations`, `loss_study.evaluate_loss_task`, `search/timed_paths.timed_work_cardinality` and both phase readers.

1. Recompute direct output-linear status, cost and duration from trusted mounted endpoints, arm, direction, model, samples and feed. Recompute matched load and travel routes on the same fixed-feed feasible subgraph. Check route fields, objective, cost, status and missing or unresolved cases. Preserve the direct path as a separate comparison outside the lattice. A cheaper direct route may be legitimate. A matched feasible graph route beating the certified graph optimum requires investigation.
2. Derive layer states, move arcs and optional holds with **the producer’s actual domain indexing**, including the distinction between total indexed nodes and eligible edges. Validate nonnegative integer types and exact key sets. Reject negative, Boolean, fractional and missing counts. Check positive but forged actual counts against authenticated execution events by phase, attempt and key. Keep producer counts separate from independent verifier counts. Preserve the stationary convention.
3. Build a single-task P05A adapter around `run_calibration_probe` and `bind_batch_attempts` with a dedicated scoped reader. The historical probe loader targets v1. The existing calibration reader requires 2,880 attempts and its own archive binding. Preserve both contracts.
4. Generate the expected keys from frozen inputs. Per phase require three arms × two domains × three primary objectives = 18, plus three arms × two domains × two timing policies = 12. Verify all 30 unique slots, physical endpoints, force direction, graph, settings and evidence. Reject omissions, duplicates, substitutions and mixed phases. Check complete primary coverage separately from timing pairs. Every phase gets fresh solver, graph and timing caches.
5. Serialize deterministic scientific content in phase-specific shards. Keep elapsed CPU, wall times and RSS from `phase_measurements` in independently authenticated attempt records. Regeneration of a retained shard must reproduce its exact scientific bytes. Preserve a retry’s own metering and original publication identity.

**Acceptance.** The six newly failing work and comparison cases pass with unchanged positive neighbors. Repeat mutations in generation, replay, and both phases with refreshed digests. Exercise a genuinely lower direct loss, a certified incumbent, a structural failure and a budget stop. A complete reduced task can demonstrate software behavior only. It cannot select a resolution.

## F4 · Implement independent supervision and metering

Use `p05a_supervisor.RunSupervisor`, `SupervisorKey`, `p05a_recovery.SettlementRequest`, `ReadMeter` and `MeterReceipt`. Keep the SQLite fixture for tests. Implement a source-owned provider, exercised in isolated storage outside the checkout. Document the deployment trust boundary and what prevents a local package rollback from rolling back the meter. An unavailable or unprovisioned provider must stop before work.

- Atomically claim the stable slot, authenticate its full contract and ordered history, and compare before appending. Distinguish a positively verified empty slot from missing history. Test two competing checkouts, stale snapshots, unavailable and truncated stores, restarts, altered numeric types and late duplicate events.
- Reserve before starting chargeable work. Cover interpreter startup, supervisor, child processes, graph preparation, generation, validation, publication, independent replay, retries, verification, terminal cleanup and shutdown. Explicitly cover work outside existing per-attempt settlement. Document non-overlapping CPU accounting, upper bounds, integer rounding and how each post-settlement charge is conserved.
- Track simultaneous process-tree RSS, retained bytes, temporary bytes and combined peak. Record separate generation, replay and retry caps and the aggregate. Stop conservatively on unknown usage. Supervise actual subprocess death, reconcile immutable publications and account for failed attempts. Bind the custody count and ordered digest even on an empty attempt.
- Ensure a worker cannot supply its own trusted charge. A test callback that echoes requested values cannot establish production readiness. If an OS, external store or deployment capability is unavailable, complete the other work and document the exact missing capability and reproducible failure.

## F5 · Bound simultaneous memory and total work

Version the live-stage proof in `src/inequality_mechanisms/audits/p05a_memory.py`. Connect a genuinely independent bounds provider to `audits/planar_p05a._verify_memory_budget`. It currently supplies `verified_phase_bounds=None`. Keep historical v2 readback. Leave real runs reserved even if isolated admission tests pass.

- Establish generation and replay bounds independently. Cover startup, topology, graph and attached task, force arrays, direct and matched controls, fixed and timed searches, arrival verification, cache eviction overlap, serialization, both phase inventories, sealed readback, retry and finalization. Count peak live overlap. Release earlier graphs before rebuilding or explicitly charge both. Include interpreter, numeric libraries, allocator overhead, supervisor, temporary files and all live children.
- Pin actual workload identity, approved backend fingerprint, source, block sizes and proof inputs. Recompute allocation floors and upper bounds independently. Close or explicitly hold the SciPy BLAS and LAPACK identity warning before using historical timing as a projection. Check actual dimensions at runtime and stop on mismatch before large work.
- One worker and one numerical thread. The 2,048 MiB whole-tree ceiling reserves 256 MiB. Test a preflight peak of 1,879,048,192 bytes and one byte higher. Preserve the runtime watchdog semantics and account for polling latency and cleanup headroom. A coarse RSS peak alone cannot establish a bound.
- Provide one decision sheet per proposed run. Show cold and replay work, retry ceiling, upper and observed CPU, wall time, storage and scratch, tree peak, assumptions, unknowns and a separately sourced stop rule. For each value distinguish exact count, conservative bound, measured fixture value and extrapolation. Record the first bottleneck if a bound fails. A missing upper bound is a hold.

| Reserved ID | Grid / samples / ticks | Historical nodes / edges | Unpruned move arcs per pass |
|---|---|---:|---:|
| `p05a_probe_timing_v1` | 65 / 32 / 512 | 22,203 / 159,456 | 20,941,037,568 |
| `p05a_probe_spatial_v1` | 129 / 32 / 256 | 88,211 / 636,592 | 20,941,330,432 |

Both proposals target `span_j1_175_j2_175`, `application_000`. Keep the 128/256/512 ladder prospective and the deadline at 1.5 × straight joint distance ÷ 0.10. The raw counts above exclude holds, repeated model evaluations and pruning. Prohibit dense edge-by-duration tables when they violate the bound. Complete both decision sheets even if one shape is blocked.

## F6 · Rehearse, verify and stop

Exercise the actual provider and meter with a reduced, explicitly isolated protocol, such as the existing 5/4/16 native application fixture. Keep its identity distinct from the admitted study. Demonstrate clean completion, interruption after the first publication, same-phase verification and retry of only missing work, fresh independent replay and nonlocal clone readback. Use at least two generation shards so a real partial retry occurs. Also demonstrate resource exhaustion and unknown spending. Reconcile 30 unique paired rows, hashes, publishers, phase proofs, counters and all charges.

```sh
python -B -m pytest -q -p no:cacheprovider --tb=short "$PACKET"/test_p05a3_*.py
python -B -m pytest -q -p no:cacheprovider --tb=short "$PREV/test_p05a2_review.py" "$PREV/test_p05a3_fixture_control.py"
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

Run `python -B scripts/check_planar_p05_probe.py` separately for `p05_probe_spatial_fine_v1` and `p05_probe_timing_fine_v1`. Expect exit 1, historical censor, 33 locks, only the witness absent and zero verified rows. Run repository quality checks and strict typing on touched code. Retain raw external results and port any interface-dependent check explicitly, including changed performance signatures. Reconcile identical test IDs across full-suite partitions, all skips and the inherited V4.7 archival fixture separately.

**Acceptance and handoff**

- Preserve all 21 earlier behaviors, the prior 16 P05A.1 behaviors, 24 native timing comparisons, 36 predecessor locks, and the P04 totals of 432 fixed and 144 timed records with three and six unresolved optima. Preserve all frozen directories including `corrective_03` tree `133f94aad08ceab41af66109db59c87b30019c85`.
- All eight rejection cases must reject for their intended reasons. Retain six neighboring controls and seven documented baseline work cases. Any changed work signature needs scientific parity and explicit budget-stop tests. Reconcile every original and new case to maintained tests.
- Commit source and configuration before final verification. Record actual commands, backend, counters, hashes, exits, failures, timings and skips. Commit separate receipts and have another reviewer check recovery and work bounds. Preserve the 0/60, 0/2,880 and 0/39,168 scientific counts, 0/150 and 0/102 qualified campaign keys, owner review pending, `incomplete_execution` and numerical gate `not_run`.
- Deliver a concise review, the reduced replay and crash matrix, failure reproducers and two decision sheets. Recommend **ready for an owner decision** only where every bound, independent readback and deployment prerequisite is established. Otherwise report **held** with the smallest specific next action.

**Stop here.** Subject to a later owner decision on clock adoption and separate generation, replay and retry allowances, propose timing first if both shapes qualify. It has the smaller label table. Full calibration, deterministic comparison, scientific publication, P06, merge and release remain outside this assignment.
