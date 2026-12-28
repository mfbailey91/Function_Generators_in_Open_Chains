# P05A.4 spatial diagnostic decision

**Held.** The first unbounded cost is startup. Neither phase has a reviewed envelope for the interpreter, native libraries, supervisor and all live children. At the largest modeled overlap only **204,049,337 bytes** remain for every unmodeled live cost. No run, retry or resolution has been authorized.

## Exact workload and conditional counts

`p05a_probe_spatial_v1` would use `span_j1_175_j2_175 / application / application_000` at 129 grid points per axis, 32 samples and 256 ticks. The prospective clock ladder remains 128 / 256 / 512, with deadline 1.5 × straight joint distance ÷ 0.10. The pinned historical attachment has 88,211 nodes and 636,592 directed edges. Reject a dimension mismatch before solving. A graph digest and the task, shape, model, policy, work caps, machine identity and source must also match.

| Count assuming the historical attachment | Cold generation | Independent replay |
| --- | ---: | ---: |
| Required rows, 18 primary and 12 timed | 30 | 30 |
| Edge-duration pairs per timed slot, E × H | 162,967,552 | 162,967,552 |
| Unpruned move arcs per pass, E × H × (H + 1) / 2 | 20,941,330,432 | 20,941,330,432 |
| Additional one-tick holds per wait-enabled pass, N × H | 22,582,016 | 22,582,016 |
| Unpruned arcs for two passes on each of 12 slots, six permitting waits | 502,862,914,560 | 502,862,914,560 |
| Forward search plus a separate two-pass proof on each slot | 1,005,725,829,120 | 1,005,725,829,120 |

The full-overlay counts are exact for the stated dimensions. The two 12-slot totals are conservative upper bounds on the indicated traversals. They assign every edge to both domains, while historical B filters to eligible edges. Structural failures, pruning and proof reuse may reduce actual work. Padding, repeated evaluations after eviction, scans, traceback, witness replay, sealed readback and retries add work beyond the enumeration. The last line excludes those costs. No finite duration-cell or relaxation allowance has been adopted.

## Memory in bytes

A single binary64 label table needs 181,361,816 bytes. Two dense binary64 edge-duration arrays need 2,607,480,832 bytes. These two arrays alone exceed the whole-tree ceiling, ruling out that dense layout.

The following partial reservations use `audits/p05a_qualification.py` with the same development settings in each phase, one worker, one numeric thread, producer blocks of 1,024 and a 16 MiB cache, and proof blocks of 2,048 and a 4 MiB cache. Each entry sums simultaneously charged components. Retry and sealed readback deliberately charge producer and verifier overlap, graph rebuilds, matched and direct controls, force arrays and cache replacement. Zero means this part of the model assigns no array, while live overhead remains unknown.

| Partial reservation | Cold generation | Independent replay |
| --- | ---: | ---: |
| Startup | 0 | 0 |
| Graph and force | 416,189,938 | 416,189,938 |
| Fixed controls | 539,402,848 | 539,402,848 |
| Timed search | 1,018,709,844 | 1,018,709,844 |
| Topology | 389,314,882 | 389,314,882 |
| Arrival proof | 952,829,109 | 952,829,109 |
| Publication | 296,540,098 | 296,540,098 |
| Retry | 1,674,998,855 | 1,674,998,855 |
| Sealed readback | 1,674,998,855 | 1,674,998,855 |
| Finalization | 0 | 0 |

The conditional maximum is **1,674,998,855 bytes** in each phase. This is a conservative reservation for enumerated components only. Each phase must separately cover Python and allocator overhead, interpreter and libraries, supervisor, meter and children, graph heap and rejected edges, native temporaries and model excess, both phase inventories, serialization and archive scratch, retained retry state and cleanup.

## Decision inputs

| Quantity | Observed at proposed shape | Defensible upper bound |
| --- | --- | --- |
| Cold and replay CPU and wall seconds | Unmeasured | Unknown for both phases |
| Retry attempts, work, CPU and wall seconds | No attempts | No registered allowance |
| Retained, temporary and combined storage | Unmeasured | Unknown for both phases and retry |
| Whole-tree live peak | Unmeasured | Unknown for both phases and retry |
| Growth during polling and shutdown | Unmeasured | Unknown |

The only fine-scale measurements here come from the **censored predecessor** `p05_probe_spatial_fine_v1` at 64 ticks. Its settlement reports 604.674116 CPU seconds, 600.113365 wall seconds and 1,882,882,048 bytes as the historical sum of RSS high-water marks. Recorded retained / temporary / combined bytes were 6,602 / 0 / 6,602 with basis `native_prewrite_and_samples_before_final_journal`. The aggregate RSS watchdog stopped that worker. These are historical observations. No extrapolation is used. The historical SciPy BLAS and LAPACK identity warning remains open. The current environment also lacks a qualified processor or capacity identity.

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

The geometry and settlement source is `results/planar_paths/planar_2r_v1/p05_probe_spatial_fine_v1/manifest.json` and its hash-locked `resource.jsonl`. Manifest SHA-256 is `dc612b835811873a3c805be4ef8bfed525fe5ab3e071116deb9cc423ff4b52fa`.

## Reproduce the hold

On the clean source revision, with the environment described in [the review](REVIEW.md), run the read-only [bounds worksheet](verification/review_bounds.py) from the repository root. The [recorded result](verification/conditional_bounds.json) identifies the processor check and absent independent inputs. A future review must pin both phase records in the mission under `memory_qualifications[run_id]`. Each must cover the residuals and polling growth on that deployment. The isolated meter polls at 10 ms. The historical collector uses a separate interval. Neither interval guarantees a peak.
