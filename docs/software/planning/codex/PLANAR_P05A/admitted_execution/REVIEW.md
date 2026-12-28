# P05A admitted execution and resource qualification

Draft PR #35 exercises the admitted worker on a separate committed `p05a_software_qualification_v1` registry. The fixture uses 175°/175° application task 000 at 5/4/16. The admission guard enforces the exact four-shard roster, protected Git objects and fixed task. The software registry keeps all five scientific run IDs reserved. The tracked mission, resource registrations and results retain their previous identities.

Generation and independent replay use fresh, single-threaded worker interpreters. The supervisor owns publications and authenticated spending. It binds generation and replay to the registered work contract and compares their phase-neutral science digests before sealing. For interrupted publication, retry regenerates both phase shards, verifies the retained bytes and inode, and publishes only the missing shard. Fresh sealed readback verifies custody and both numerical phases. It has a separate one-use authority charge outside the archive and checks the committed executable tree before debit and again in the reader. A changed verifier in the disposable checkout is refused before spending.

## Qualification result

The exact committed source `49b26481` passed both independent observed cases on the Apple M4 Max. It verified four sealed shards and 36 predecessor locks per case. Generation, replay and fresh sealed readback agreed on the reduced scientific digest beginning `e4714cc5`. After interruption, `attempt_0001` remains the original publisher of `generation/primary`; `attempt_0002` revalidated the same inode and published the missing timed shard. Both readback PIDs were observed and the observer found zero live descendants at completion.

| Disposable lifecycle | Wall seconds | Kernel-observed CPU seconds | Maximum sampled tree RSS bytes | Longest poll gap in ms |
| --- | ---: | ---: | ---: | ---: |
| Fresh generation, replay and sealed readback | 156.40 | 136.00 | 377,700,352 | 188.04 |
| Interruption, retry, replay and sealed readback | 171.53 | 153.51 | 390,447,104 | 98.12 |

The final [profile receipt](verification/execution-49b26481.json) includes individual phase and independent readback charges, process observations and exact archive identities.

The measurement covers both complete disposable lifecycles. The outer observation includes fixture checkout, protected-input validation, workers, staging, interruption where applicable, retry, sealing and fresh readback. Inner attempt and readback charges are separate observations. Fixture setup was included in elapsed time and was not timed as its own stage. RSS is the sum of observed resident process sizes at each successful poll and can miss children or allocations between polls.

The local observer enforced 128 MiB per file and 120 CPU seconds per process from its execution wrapper. The admitted worker also receives the smaller of its registered worker limit and attempt cap and a bounded output file. It uses the registered phase wall watchdog. A sealed numerical readback carries a separate finite CPU and wall allowance. The parent’s admission, input preparation and sealing costs are observed but do not have an independently enforced aggregate hard ceiling. The first 8 MiB observer configuration censored Git setup before a worker started. Both artifacts are retained.

Finite `RLIMIT_AS`, `RLIMIT_DATA` and `RLIMIT_RSS` requests at 256 MiB and 1,792 MiB were refused in fresh processes with direct host access. The verified CPU and file controls and the observed RSS envelope support the reduced software demonstration. They leave unsampled allocation, simultaneous worker and native-library memory, complete descendant custody, polling and teardown growth, and the sealed-read parent lifetime open. The conditional worksheet continues to report independent deployment bounds unavailable for both fine shapes. No fine-shape feasibility or impossibility claim follows from the reduced run.

| Scientific probe | Grid / samples / ticks | Component reservation | Bytes left before the 1,879,048,192-byte preflight stop | Decision |
| --- | --- | ---: | ---: | --- |
| Timing | 65 / 32 / 512 | 534,046,300 | 1,345,001,892 | Held pending independent whole-process qualification and adoption. |
| Spatial | 129 / 32 / 256 | 1,674,998,855 | 204,049,337 | Held pending independent whole-process qualification and adoption. |

## Verification

All 23 unchanged review cases, 42 inherited review cases, P01–P05 readbacks and timing parity passed. Strict mypy identified a profiler constant imported through a module that did not declare the re-export. The direct-import correction at `799d1341` passed strict mypy, Ruff and all 10 selected profiler and readiness tests. The worker and reader source paths were unchanged by that correction. The historical timing and spatial checks returned their expected censors. The full suite recorded 2,947 live passes, 4 failures and 0 skips. Reconciled coverage is 2,951 of 2,951 cases, including 563 focused cases. The live inherited V4.7 case lacked `launch.json` and passed using six hash-verified archival inputs. Three lint test cases initially lacked Ruff or mypy in the worker environment and passed in the established project environment on the same source. The public command also refused both reserved probes before a reservation or archive was created. [CLI check](verification/cli-reserved.json) [Software receipts](verification/software_gate.json)

All five scientific runs remain reserved and no scientific CPU was authorized or charged. Owner review remains pending.
