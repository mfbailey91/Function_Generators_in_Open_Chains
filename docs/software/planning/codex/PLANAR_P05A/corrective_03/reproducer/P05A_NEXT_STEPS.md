# After P05A.3 | From software checks to the planar comparison

**Recommendation.** Once P05A.3 closes the six review findings and establishes trustworthy positive controls, move to resource qualification. Reopen correctness work only for a concrete defect that could change a result, lose evidence or invalidate the resource estimate. Track incidental improvements separately.

## The question the study should answer

**With identical physical endpoints and loading direction, when can a four-bar transmission use extra actuator travel to sustain a higher load or reduce modeled losses?**

Keep three effects separate. First replay the same physical route through each transmission. Then let each arm choose a route under the same objective. Finally compare the historical box B with the full common certified domain while holding endpoints fixed. If a favorable region produces no improvement, check whether the endpoint already sets the load ceiling or the region is disconnected at the required load.

The first result worth inspecting is a paired breakdown of those effects for the four-bar, span-matched gearbox and identity control. Show route, endpoint and interior bottlenecks, travel and modeled loss, with uncertainty and failed cases visible. The primary deterministic comparison uses fixed-feed loss. Timed policies are a separate sensitivity study.

## 1 · Next engineering assignment after review

Build a source-owned production supervisor and an independently reviewable memory estimate. Keep all run IDs reserved while working in isolated fixtures.

- Account for startup, graph and model preparation, generation, independent replay, timing proof, publication, verification, interrupted work, bounded retries and cleanup. Bind every publication to the producing attempt. Check recovery after a real process death.
- Establish separate simultaneous live-memory bounds for generation and replay. Include the new timing verifier, graph cache, attached task, force arrays, static and fixed searches, model blocks, Python and library overhead, supervisor, serialization and scratch. Account for any overlap between the producer and validator. A coarse peak or a single array estimate cannot qualify an entire process tree.
- The one-worker, one-numerical-thread limit is 2,048 MiB for the process tree. The watchdog reserve is 256 MiB, leaving **1,792 MiB before early stop**. Exercise equality and one-byte-over tests. Bind each proof to the source, actual graph coverage, settings and run identity. Review `audits/planar_p05a.py` and `audits/p05a_memory.py` before connecting the independent verifier.
- Deliver a per-probe decision sheet with conservative CPU, retained and scratch storage, peak memory, expected work, retry ceiling, stop conditions, and any quantities still unknown. Keep the original censored probes and budgets frozen.

## 2 · First owner decision

Only after those engineering checks pass, decide whether to adopt the proposed 128/256/512 clock, anchored at 256, and explicitly register bounded allowances for generation, independent replay and retry. The physical deadline remains 1.5 times the straight joint distance divided by 0.10. The historical maximum optimistic hop count of 117 explains the proposed ladder. It does not prove physical feasibility.

Both proposed probes use the same `span_j1_175_j2_175` mechanism case and `application_000` task. The existing configurations have no funded limits.

| Suggested order | Reserved run | Grid | Edge samples | Ticks | Target rows |
|---|---|---:|---:|---:|---:|
| 1 | `p05a_probe_timing_v1` | 65 | 32 | 512 | 30 |
| 2 | `p05a_probe_spatial_v1` | 129 | 32 | 256 | 30 |

I recommend the timing probe first because its archived geometry implies a smaller label table. The higher tick count could still cost more CPU. Treat ordering as a planning choice. If either probe hits a limit, retain its typed censor, incomplete denominator and spending record. Reassess the specific bottleneck before further work. A passing probe establishes feasibility of the execution process at that setting. Neither probe establishes a mechanism advantage.

## 3 · Earn the comparison in stages

| Stage | Entry and decision |
|---|---|
| Calibration | After independent probe readback, qualify all 150 resource keys and obtain a separate admission. Run 2,880 attempts per phase, including 2,160 primary and 720 timed attempts. Reconcile 40 groups and 2,304 adjacent comparisons. |
| Numerical acceptance | Vary one axis at a time. Use grids 33/65/129, samples 16/32/64 and clocks 128/256/512. Keep feasibility consistent, explain status changes and apply the frozen rule per group. At least 95% of common nonzero changes must be within 2%, with an absolute 10⁻⁸ rule for zero comparisons. Unresolved outcomes remain visible. |
| Deterministic study | Only if every required group and replay passes, use the predeclared 65/32 primary anchor. Qualify the separate 102 resource keys, campaign adapter and budget. The matrix contains 17 cases × 128 tasks × 3 arms × 2 domains × 3 primary objectives = **39,168 attempts**. |
| Evidence review | Obtain separate admission for `p05a_review_v1`. Publish paired effects, raw denominators, controls, exceptions, model limitations, claim ledger and reproduction instructions. Keep earlier evidence under its own identity. |

**If calibration fails**, retain the represented discrete result and the failed resolution condition. Decide prospectively whether a successor study is justified. Do not tune settings after seeing the effect. The V4.7 population campaign and P06 onward remain outside this sequence.

## Handoff criterion

Advance when there is an independently verifiable answer to the current decision. A performance rewrite is worth considering after the first measured profiles identify where time goes. If the timing search dominates, benchmark that kernel alone and require parity on statuses, objectives, bounds, witnesses and resource accounting before adopting a faster implementation.

This roadmap records future decisions. The executable scope of the companion plan ends at E6.
