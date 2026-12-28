# P05A planar 2R timing diagnostic

[Study A](spatial_v1/EXECUTION.md) spent its single 129/32/256
start on 2026-12-28. [Verified results](spatial_v1/RESULTS.md)
cover 30/30 rows on one task, with 11.42 aggregate CPU-hours, 11.65
elapsed hours, 2.44 GiB peak sampled memory and zero retries.
Calibration, deterministic work and later studies remain reserved.
Human review is pending.

On 2026-12-23 the [v6 timing diagnostic](timing_v6/REVIEW.md) verified
**30/30 distinct rows on one task** at 65/32/512. Generation and
independent replay agree. One sealed reader checked both phases and
the required offline check exited 0. The run used 43.58 aggregate
CPU-hours and 43.24 elapsed hours with zero retries. The review records
the later loss of v1 and v2 temporary host files. Calibration,
deterministic and later studies remain reserved. Owner review is pending.

The [third timing attempt](timing_v3/REVIEW.md) stopped in generation
with **0/30 verified rows**. Those three starts remain spent. After the
driver monitor repair, the owner authorized one new full-size timing
attempt at the same caps. The [v4 timing run](timing_v4/REVIEW.md)
reached the third arm and stopped at the generation worker CPU cap with
**0/30 verified rows**. The [separate v5 attempt](timing_v5/REVIEW.md)
completed generation and published both generation shards. Independent
replay stopped at the observer-gap limit, and the offline check recorded
**0/30 verified rows**. See the [progress](progress.json) and
[run log](RUN_LOG.md).


Implementation follows the owner’s P05A request on the existing draft
review branch. The predecessor is `2779579936c7fda384468a4cbb0ee282b91a5ead`.
The v1 result tree is `1eff6f8f10f18c8e2692cc33848dd98d48464b96`.
The original PLANAR_PATHS registry, configuration, status and published
results are protected alongside the historical P05 audit and V4.7.

The candidate clocks are 128, 256 and 512 ticks with 256 as the shared
reference. The lower bound of 117 optimistic moves in historical B
motivates the smallest clock. The physical deadline stays at 1.5 times
straight joint distance divided by the fixed 0.10 joint feed. Force,
drag, actuator limits, physical tasks, paired domains and numerical
acceptance rules all inherit v1. Exact constrained reachability and
convergence remain scientific gates.

The [original timing authorization](admissions/p05a_probe_timing_v1_authorization.json)
funded v1. The operator interrupted its first generation and the original
authority retains the charge. The sibling v2 has separate owner authority
and admission. Its [operating limits](bounded_attempt.json) inherit the
same physical task and ceiling. V2 allows one generation, one replay and
one sealed numerical reader. Polling
can miss transient peaks. The 1,792 MiB observed stop leaves 256 MiB for
detection and teardown without certifying the 2 GiB reference ceiling.
The original static memory qualification path still governs other probes.
A timing result does not close the study or open either full matrix.

The v1 and v2 temporary host records were found missing during v6
readback. Their pinned charges and the [v2 packet](timing_successor/REVIEW.md)
remain in Git. See the [host recheck](timing_v6/verification/runtime-recovery/attest.json).
Never launch a job to inspect progress. Authority material stays in
owner-only host storage outside the repository. A status file or partial
archive alone confers zero scientific credit.

[Progress](progress.json) · [Run log](RUN_LOG.md) · [Resource plan](resource_plan.json)

[Review packet and continuation](HANDOFF.md) · [Timing resource model](RESOURCES.md)


## Historical software review

[P05A.4](qualification_04/REVIEW.md) covers the reduced diagnostic, interruption,
retry and independent clone readback. Both proposed full settings remain held.
The [recovery matrix](qualification_04/REHEARSAL.md) and the
[verification record](qualification_04/VERIFICATION.md) distinguish isolated
software measurements from the scientific runs.
