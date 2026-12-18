# P05A planar 2R software hardening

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

Only software and isolated verification are authorized. Each candidate
run has a reserved sibling root. Design adoption and separately
registered generation, independent replay and retry allowances are
required before scientific diagnostics. The complete calibration and
deterministic matrices remain gated.

[Progress](progress.json) · [Run log](RUN_LOG.md) · [Resource plan](resource_plan.json)

[Review packet and continuation](HANDOFF.md) · [Timing resource model](RESOURCES.md)


## Latest software review

[P05A.4](qualification_04/REVIEW.md) covers the reduced diagnostic, interruption,
retry and independent clone readback. Both proposed full settings remain held.
The [recovery matrix](qualification_04/REHEARSAL.md) and the
[verification record](qualification_04/VERIFICATION.md) distinguish isolated
software measurements from the scientific runs.
