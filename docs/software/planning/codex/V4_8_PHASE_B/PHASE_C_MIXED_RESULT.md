# Phase C mixed-pair diagnostic result

The worker ran the production-ordered mixed planning-and-flow roster for the
preselected Phase B pair from source `e9e6f674865644745a2a72d0473de3f3b6135223`. The separate native
archive and supervisor journal are in evidence commit `904c7f3fdd82db739cd9491b3cd8fa8447eeea11`.

| Observation | Verified result |
| --- | ---: |
| Disposition | censored |
| Stop reason | worker kernel CPU limit |
| Native archive state | `unsealed_native_cursor_verified` |
| Durable primary cells | 795 of 1,920 |
| Durable planning cells | 318 |
| Durable flow cells | 477 |
| Physical tasks represented by the durable prefix | 53, all neutral |
| Independently authenticated retained blob members | 7,236 |
| Remaining primary cells | 1,125 |
| Cold lattice preparation | 410.94 CPU seconds |
| Observed warm planning accesses | 265 |
| Independently replayed cells | 0 |
| Measured aggregate CPU seconds | 3,549.263849 |
| CPU seconds charged | 3,550 of 3,600 |
| Retained diagnostic bytes | 233,316,432 |
| Remaining campaign CPU seconds after both reserves | 16,489.314392 |

The prefix follows the frozen matrix order. The independent readback verifies
its native cursor, remaining IDs, and any recorded checkpoint, and authenticates
the full native inventory when sealed. A separate custody check matched
all 795 stored result records to the matrix and checked every referenced
blob hash in the 53 completed task archives. This checks the retained data.
Full scientific replay requires a sealed pair archive. The retained suffix
SHA-256 is `f4e47f58d13782c9e0ea30fe27125b2fb100a88e8253e2d97c269029b6711e76`.
A scratch-copy recovery rehearsal restored the interrupted attempt to the
ledger, reached the exact next cell on `neutral_053`,
and re-emitted the same remaining roster with the solver withheld. The
rehearsal left the preserved original untouched. The per-stage record retains cold
construction, new-task attachment/search, warm policy access, flow, archive
writes, and any censored lower bounds. Stage timings are inclusive and can
overlap. The diagnostic describes this pair and work actually performed.
The production admission status remains `insufficient_profile`. All
15,360 original scientific fine cells are still outstanding.
[Independent readback](verification/phase_c_mixed/readback.json) ·
[Task payload custody](verification/phase_c_mixed/task_custody.json) ·
[Git blob custody](verification/phase_c_mixed/git_custody.json) ·
[Scratch recovery](verification/phase_c_mixed/scratch_recovery.json) ·
[Settled ledger](verification/phase_c_mixed/ledger.json)

At the kernel stop, the worker had used 3,460.21
CPU seconds against a configured 3,447-second
partition. The actual aggregate stayed inside the 3,600-second ceiling. The
ledger uses actual process CPU. The launch check, two independent
readbacks, scratch rehearsal, and final Git custody check charged 31 CPU seconds to closeout. Focused worker, launch and watchdog tests passed (14 tests). All 2,391 repository tests passed with zero skips on the same executable source.
[Prospective protocol](PHASE_C_MIXED_QUALIFICATION.md) ·
[Resume from here](PHASE_C_HANDOFF.md)
