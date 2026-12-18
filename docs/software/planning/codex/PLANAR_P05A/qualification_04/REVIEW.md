# P05A.4 review · 17 December 2026

**The reduced diagnostic works end to end. Both proposed runs remain held.** The 5/4/16 control produced 18 primary and 12 timing rows per phase. A worker killed after its first publication recovered from a fresh reservation. Independent replay and a nonlocal clone reproduced the same 30 paired keys and scientific digest. These results qualify the isolated software path only.

[Draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35) · [Verified source f5f99a72](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/f5f99a729541bf2e5c8e29fa522dd87e0c9ab20f) · [Recovery matrix](REHEARSAL.md) · [Gate receipt](verification/software_gate.json)

## Decision

| Proposal | Grid / samples / ticks | Modeled overlap, bytes | Capacity left for unbounded costs, bytes | Decision |
| --- | --- | ---: | ---: | --- |
| [Timing](P05A_4_TIMING_DECISION.md) | 65 / 32 / 512 | 534,046,300 | 1,345,001,892 | Held |
| [Spatial](P05A_4_SPATIAL_DECISION.md) | 129 / 32 / 256 | 1,674,998,855 | 204,049,337 | Held |

Both proposals have roughly 20.94 billion possible full-domain move arcs per pass. The spatial grid leaves less room for interpreter, libraries, heaps, supervisor, child processes, serialization and shutdown. The 2 GiB ceiling reserves 256 MiB for growth during polling and termination. These partial reservations do not establish a whole-process peak. The worksheet rejects missing deployment inputs and reports `unverified_processor_or_capacity` on this host. A historical SciPy backend discrepancy still precludes using old runtimes for projections.

**Next action.** On a host with a verifiable processor and capacity, measure and independently bound startup of the supervisor and one numerical worker, including libraries and allocation growth through shutdown. Repeat for independent replay. Reject spatial if the residuals alone exceed 204,049,337 bytes under these component assumptions. Keep full settings idle until the remaining work, storage and lifecycle bounds and authority controls are independently qualified. If both qualify, timing has the smaller label table and is the first candidate for owner consideration.

## What changed

- **Publication.** The writer hashes the immutable caller payload before staging, checks bytes, links and original inode through the final external append, and accepts portable clone identity only after authenticated finalization.
- **Verification.** Work contracts bind task, graph, model, source, clock, policies and phase. The producer and independent proof have separate limits. A verification stop preserves the affected key and outstanding denominator. It cannot certify an optimum or infeasibility.
- **Comparison controls.** The reader reconstructs direct fixed-feed and matched graph routes and checks their numerical fields. A direct path can legitimately beat a lattice route. Declared work uses indexed nodes and eligible edges for the producer's domain. The scoped reader checks the full key set and compares proof counters per key on fresh readback.
- **Supervision.** An independently stored, authenticated journal and locked head serialize reservations and settlement. Real child death, capture retention, stale authority, lost spending and overlapping admission are exercised. The [accounting matrix](REHEARSAL.md) distinguishes measured CPU from worker telemetry and describes the deployment limits.
- **Resource checks.** V3 requires independent source-pinned phase records. V2 readback remains available. Both arithmetic boundaries, 1,879,048,192 bytes and one byte more, are tested. The proposed shapes are blocked at the isolated adapter. Only the reduced fixture runs.

## What limits the proof

The original seven small-graph profiles still reproduce their work signatures. For 175/175 application 000 at 17/4/64 with waits, a 4 MiB cache performed 3,999,730 evaluations, including 3,655,680 repeats, before denying a block. At 16 MiB the proof finished with 559,090 evaluations and no repeats. Reducing the block from 2,048 to 1,024 cells cut evaluations to 464,882 at the same optimum, 0.5842773149273947.

At 128 ticks, a 24 MiB cache did not remove the relaxation limit. The 40 million cap permitted 39,999,488 relaxations and denied 1,484. An 80 million allowance finished at 68,965,480. The 095/095 neutral 9/4/512 control finished at 58,957,938. Both wait policies and the 145/145 neighbors are in the [scaling log](verification/scaling.log). No production allowance is inferred.

The reviewers checked recovery, timing and memory separately. Their findings led to a per-key proof comparison, source binding, exclusive launch and settlement, capture retention and a correction to the multi-domain work estimates. Remaining limits include deployment-level rollback protection, one-worker enforcement, cumulative work across retries and sealed reads, unsampled staging peaks and durable accounting outside the attempt interval. Generation and replay have no approved full-scale cost ceilings.

## Verification

- At [cbe52ac4](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/cbe52ac457f2eacaf17de95f95beb867e2326a6e), the checker reproduced eight named failures and thirteen passes. The earlier suite passed all 21. Both independent 21-case suites then passed on the candidate. The [behavior map](verification/behavior_map.json) links all 58 current and inherited cases, including the prior 16, to maintained tests.
- The historical readbacks passed P01, P02 and compatibility, P03, P04, P05, protocol, clock, science, candidate and timing parity. They preserve 36 predecessor locks, the 24 native timing comparisons, 432 fixed and 144 timed P04 attempts and three and six unresolved optima respectively. Both historical probe checks intentionally exited 1 with 33 locks, a missing witness and zero verified rows. [Full readbacks](verification/readbacks.json)
- The complete 2,890-ID collection ran in 13 disjoint file groups. The focused 502 IDs were independently collected and reconciled against the same runs. The initial result was 2,882 passes, three failures and five skips. Five offline inspector tests passed when rerun with Node 24.24.0. Two meter tests were censored in a reused process. All 11 meter tests passed in a fresh interpreter with unchanged limits. The test-only follow-up isolated each supervisor and both affected groups passed all 500 IDs. See [verification details](VERIFICATION.md).
- After those reruns, **2,889 live IDs passed, one live failure remained and no skips remained**. The inherited V4.7 custody test requires an absent launch record. The exact failed ID passed separately after verifying the hashes of all six archived inputs. No archive file was restored into the worktree. This is a separate replay, not a clean live suite.
- Ruff and formatting passed on the changed code. Strict mypy passed all 17 source files with the canonical source path, including a cold run. The V4.2B, V4.3A and V4.4 quality checks passed. The frozen P05A.3 tree remains `133f94aad08ceab41af66109db59c87b30019c85`.

All five registrations remain reserved. The clock ladder 128/256/512 remains prospective. Scientific status is `incomplete_execution`, numerical gate `not_run`, owner review pending. Counts remain 0/60 diagnostic rows, 0/2,880 calibration attempts, 0/39,168 deterministic attempts and 0/150 and 0/102 qualified resource keys. No funding, full diagnostics, V4.7 restart, P06, merge or release occurred.

## Reproduce

Use [the verification instructions](VERIFICATION.md) and [recorded commands](verification/commands.json). The baseline evidence, raw external logs, reduced rehearsal, conditional arithmetic and review material live with this packet. Source and evidence are separate commits.
