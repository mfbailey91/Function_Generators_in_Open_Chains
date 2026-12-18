# P05A.4 timing diagnostic decision

**Held.** The first unbounded cost is startup. Neither phase has a reviewed envelope for the interpreter, native libraries, supervisor and all live children. At the largest modeled overlap only **1,345,001,892 bytes** remain for every unmodeled live cost. No run, retry or resolution has been authorized.

## Exact workload and conditional counts

`p05a_probe_timing_v1` would use `span_j1_175_j2_175 / application / application_000` at 65 grid points per axis, 32 samples and 512 ticks. The prospective clock ladder remains 128 / 256 / 512, with deadline 1.5 × straight joint distance ÷ 0.10. The pinned historical attachment has 22,203 nodes and 159,456 directed edges. Reject a dimension mismatch before solving. A graph digest and the task, shape, model, policy, work caps, machine identity and source must also match.

| Count assuming the historical attachment | Cold generation | Independent replay |
| --- | ---: | ---: |
| Required rows, 18 primary and 12 timed | 30 | 30 |
| Edge-duration pairs per timed slot, E × H | 81,641,472 | 81,641,472 |
| Unpruned move arcs per pass, E × H × (H + 1) / 2 | 20,941,037,568 | 20,941,037,568 |
| Additional one-tick holds per wait-enabled pass, N × H | 11,367,936 | 11,367,936 |
| Unpruned arcs for two passes on each of 12 slots, six permitting waits | 502,721,316,864 | 502,721,316,864 |
| Forward search plus a separate two-pass proof on each slot | 1,005,442,633,728 | 1,005,442,633,728 |

The full-overlay counts are exact for the stated dimensions. The two 12-slot totals are conservative upper bounds on the indicated traversals. They assign every edge to both domains, while historical B filters to eligible edges. Structural failures, pruning and proof reuse may reduce actual work. Padding, repeated evaluations after eviction, scans, traceback, witness replay, sealed readback and retries add work beyond the enumeration. The last line excludes those costs. No finite duration-cell or relaxation allowance has been adopted.

## Memory in bytes

A single binary64 label table needs 91,121,112 bytes. Two dense binary64 edge-duration arrays need 1,306,263,552 bytes. This excludes every other allocation. The accounting below assumes streaming.

The following partial reservations use `audits/p05a_qualification.py` with the same development settings in each phase, one worker, one numeric thread, producer blocks of 1,024 and a 16 MiB cache, and proof blocks of 2,048 and a 4 MiB cache. Each entry sums simultaneously charged components. Retry and sealed readback deliberately charge producer and verifier overlap, graph rebuilds, matched and direct controls, force arrays and cache replacement. Zero means this part of the model assigns no array, while live overhead remains unknown.

| Partial reservation | Cold generation | Independent replay |
| --- | ---: | ---: |
| Startup | 0 | 0 |
| Graph and force | 104,304,642 | 104,304,642 |
| Fixed controls | 135,179,368 | 135,179,368 |
| Timed search | 315,615,116 | 315,615,116 |
| Topology | 97,571,154 | 97,571,154 |
| Arrival proof | 292,749,986 | 292,749,986 |
| Publication | 74,318,802 | 74,318,802 |
| Retry | 534,046,300 | 534,046,300 |
| Sealed readback | 534,046,300 | 534,046,300 |
| Finalization | 0 | 0 |

The conditional maximum is **534,046,300 bytes** in each phase. This is a conservative reservation for enumerated components only. Each phase must separately cover Python and allocator overhead, interpreter and libraries, supervisor, meter and children, graph heap and rejected edges, native temporaries and model excess, both phase inventories, serialization and archive scratch, retained retry state and cleanup.

## Decision inputs

| Quantity | Observed at proposed shape | Defensible upper bound |
| --- | --- | --- |
| Cold and replay CPU and wall seconds | Unmeasured | Unknown for both phases |
| Retry attempts, work, CPU and wall seconds | No attempts | No registered allowance |
| Retained, temporary and combined storage | Unmeasured | Unknown for both phases and retry |
| Whole-tree live peak | Unmeasured | Unknown for both phases and retry |
| Growth during polling and shutdown | Unmeasured | Unknown |

The only fine-scale measurements here come from the **censored predecessor** `p05_probe_timing_fine_v1` at 128 ticks. Its settlement reports 183.325791 CPU seconds, 178.981488 wall seconds and 1,949,876,224 bytes as the historical sum of RSS high-water marks. Recorded retained / temporary / combined bytes were 6,226 / 0 / 6,226 with basis `samples_after_interrupted_worker_lower_bound`. The aggregate RSS watchdog stopped that worker. These are historical observations. No extrapolation is used. The historical SciPy BLAS and LAPACK identity warning remains open. The current environment also lacks a qualified processor or capacity identity.

## Measured isolated control

Only the 5/4/16 software fixture was executed. These are measurements on this host under concurrent regression load. CPU includes the worker and metered parent interval. Wall covers the child process. Storage covers the archive and captured output under the sampled accounting convention. The RSS column combines the parent and direct worker high-water readings. It cannot certify every live descendant or the shutdown margin.

| Attempt | CPU s | Child wall s | Retained B | Temporary B | Combined B | RSS B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Generation | 8.403141 | 8.394123 | 62,326 | 148,695 | 211,021 | 238,977,024 |
| Replay | 9.448562 | 14.925300 | 124,229 | 149,707 | 273,936 | 243,023,872 |
| Interrupted generation | 10.711921 | 16.087731 | 26,998 | 148,687 | 175,685 | 265,535,488 |
| Retry | 11.032563 | 15.141736 | 64,426 | 148,705 | 213,131 | 265,994,240 |
| Replay after retry | 10.977718 | 14.945540 | 126,481 | 149,726 | 276,207 | 265,256,960 |

The isolated limits were 45 CPU seconds per attempt, 135 total attempt CPU seconds, at most three attempts, 16 MiB retained, 16 MiB temporary, 32 MiB combined and 2 GiB RSS. Parent activity outside attempt settlement is separately visible in the [rehearsal receipts](verification/rehearsal.json). No allowance transfers to either proposed grid.

## Independent stop rule and next action

`resource_plan.json` reserves a 2,147,483,648-byte tree ceiling and leaves spending and retry allowances unset. The existing `experiments/v4/population_phase_b_limits.py` collector requests a stop above seven eighths of that ceiling, uses a nominal 50 ms poll and checks terminal high-water marks. A preflight bound of 1,879,048,192 bytes meets the arithmetic limit. One byte above fails. The separate 268,435,456-byte margin must cover bounded growth during polling and termination. A nominal poll interval alone gives no allocation bound.

First obtain deployment-specific bounds for startup and all live children on a fingerprinted machine. Then verify the remaining simultaneous costs and margin separately for both phases, provision the external meter and approve explicit per-phase, retry and total budgets. Missing inputs, a changed identity or an exhausted cap keep this run held.

The geometry and settlement source is `results/planar_paths/planar_2r_v1/p05_probe_timing_fine_v1/manifest.json` and its hash-locked `resource.jsonl`. Manifest SHA-256 is `650f6babd0afac3d3705af604ed4ca10c9c03446cacebd85533b6bf9de0c618f`.

## Reproduce the hold

On the clean source revision, with the environment described in [the review](REVIEW.md), run the read-only [bounds worksheet](verification/review_bounds.py) from the repository root. The [recorded result](verification/conditional_bounds.json) identifies the processor check and absent independent inputs. A future review must pin both phase records in the mission under `memory_qualifications[run_id]`. Each must cover the residuals and polling growth on that deployment. The isolated meter polls at 10 ms. The historical collector uses a separate interval. Neither interval guarantees a peak.
