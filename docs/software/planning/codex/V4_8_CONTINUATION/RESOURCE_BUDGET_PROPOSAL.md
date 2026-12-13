# V4.8 resource-budget proposal

**Approval requested for bounded profiling only.** Allocate up
to **64,800 aggregate CPU seconds (18 CPU-hours)** and **3 GiB of additional
retained artifacts**, with a **6 GiB peak combined incremental storage
cap** including scratch and the supervisor journal. Limit aggregate
process-tree RSS to the lesser of **4 GiB** and **50% of verified available
RAM**. The proposal is pending approval.

The profiling allocation is separate from scientific execution. Meter
actual usage against a profiling ledger and preserve censored charges.
The existing **1,365.314392 unreserved CPU seconds**, **6,200 replay
reserve**, **745 closeout reserve**, and **3,000,150,313 bytes of retained
artifact headroom** stay with the campaign. Any unused profiling
allocation expires at settlement. Fine calibration needs its own
bounded approval. C4 requires passing numerical calibration and explicit
approval of the full campaign budget.
[Settled resource decision](RESOURCE_DECISION.json) ·
[Frozen calibration decision](CALIBRATION_DECISION.json)

## Profiling coverage and limits

| Block | CPU-second ceiling | Fixed measurement coverage |
| --- | ---: | --- |
| A. Cold setup and task overlays | 6,000 | Fill the cold-preparation inventory across all eight calibration pairs at grids 65 and 129. Run the 65-grid checks on seven pairs and the 129-grid checks on six. Blocks B and C cover the other slots. On each surveyed pair and level, measure both planners and all three flow policies for two neutral and two application tasks across all arms. |
| B. Fine mixed archive and replay | 36,000 | Up to 18,000 per pair. Run all 128 tasks on the prior diagnostic pair and the lowest frozen minimum-gain pair in another stratum. For each pair, publish and validate all 1,920 planning and flow results through the native path, then replay the full archive with a fresh evaluator. |
| C. Four-column archive and replay | 15,000 | On one different calibration pair, measure all 2,688 cells at the conditional post-calibration levels of grid 65, tracking `dt = 0.01`, and flow `dt = 0.005`. Include planning, tracking, force, flow, full archive validation, and independent replay. |
| D. Fine refinement and restart | 5,000 | On two other calibration pairs, run a fixed eight-task block per pair at grid 129, tracking `dt = 0.005`, and flow `dt = 0.0025`. Use the three-column refinement layout, giving 288 primary cells total. Measure fresh replay and one deliberate interruption at the existing 64-emission boundary. Resume the exact remaining IDs and compare the retained payloads. |
| E. Reconciliation and independent review | 2,800 | Verify hashes, settle measured CPU and storage, test applicability across frozen workload keys, and independently review the proposed bounds, including the restart and censor provisions. |
| **Hard aggregate ceiling** | **64,800** | Each ceiling includes its own setup, worker, supervisor, validation, and settlement costs. |

Identify pairs by the following unique prefixes in the frozen calibration
inventory. The profiling manifest must resolve the complete IDs and freeze
the task, policy, attempt, and replay order before a launch.

- B uses `pair_020e911d` and `pair_a0034893`. The second pair is in
  stratum 4 and has the lowest `min_abs_gain` among the eight.
- C uses `pair_a15ec319` in stratum 3.
- D uses `pair_727ba5f4` and `pair_2276d867` in strata 1 and 4.
- A uses `neutral_003`, `neutral_025`, `application_006`, and
  `application_063`. D adds indices 000 and 063 in the neutral bank,
  and 000 and 025 in the application bank.

Use only the frozen calibration geometries for profiling. No pilot,
production, or heldout outcomes are opened. All profiling results keep
their diagnostic identities and add zero scientific cells to the
campaign. Keep the complete prior fine pair and the censored A*
attempt's **257.523927 CPU-second lower bound** in the comparison.
The prior fine pair took **18,674 CPU seconds** across its interrupted
attempts and replay, so each 18,000-second block carries censor risk.
A capped or failed block stays in the ledger and leaves its coverage
open. Unused headroom in a block creates no replacement roster.
[Frozen pair inventory](verification/workload.json) ·
[Prior complete mixed diagnostic](../V4_8_PHASE_B/PHASE_C_MIXED_RETRY_RESULT.md)

## Execution and measurement assumptions

Use one worker and one active BLAS thread on the same verified host and
native archive/scratch volume. Pin the source, numerical libraries and
dispatchers, task and geometry banks, worker count, native encoding,
and execution identities. Use 32 edge samples, the fixed 20-unit flow
horizon, the inherited tracking duration, policy settings, and typed
early termination. Preserve the pair/level/task schedule. A new
evaluator or restart incurs a new cold preparation when reuse is
unavailable.

Use fresh registered diagnostic roots and a metered supervisor. Count
parent and child CPU, startup, verification, stopped work, and
settlement. Reserve termination and cleanup CPU inside each block's
ceiling and count nested timings once in the aggregate. Require free
space for the incremental peak plus existing holdings. Stop a block
before its CPU, logical storage, or RSS ceiling can be exceeded. On any
identity, quota, or custody failure, retain the diagnostic journal and
settle the attempt. A later attempt needs its own authorization or
an unused slot already frozen in the manifest.

Record CPU and wall time, graph construction and per-arm embedding,
joint edge admission, per-task attachment and search, full trajectories
and typed outcomes, validation, packing, archive publication and
readback, independent replay, peak RSS, and retained and overlapping
temporary bytes. Count shared lattice work once per actual build.
Planning policy access may reuse a query that already ran both searches.
Attribute costs to the actual searches. Report both bounds and
completed measurements by pair, policy, level, layout, and execution
identity.
[Observed costs and stage clocks](verification/costs.json)

## Full-campaign cost and uncertainty

These figures are **planning scenarios** with no assigned probabilities.
They provide sizing estimates. Admission requires independently
qualified bounds. The roster has **549,888
planned attempts** including interrupted pilot replay, representing
**506,880 distinct scientific cells**. The later phase counts use the
conditional level choice in the frozen workload. Recalculate if any
calibration or execution prerequisite changes.

| Scenario | Remaining campaign work, including modeled verification | Cumulative CPU with profiling at cap | Cumulative retained storage | Cumulative peak disk planning figure |
| --- | ---: | ---: | ---: | ---: |
| Lower sensitivity | 1.60 million CPU-s (444 h) | 1.74 million CPU-s (484 h) | 75.6 GiB | 79.6 GiB |
| Reference | 2.00 million CPU-s (555 h) | 2.14 million CPU-s (595 h) | 87.2 GiB | 93.2 GiB |
| Stress | 3.33 million CPU-s (926 h) | 3.48 million CPU-s (966 h) | 125.4 GiB | 137.4 GiB |

The reference remaining work allocates about **38 CPU-hours to fine
calibration, 80 to pilot and its interrupted replay, 319 to production,
80 to heldout, and 38 to heldout refinement**. CPU hours are aggregate
processor time. The cumulative columns include settled usage and assume
the entire profiling cap is consumed. CPU adds the remaining 745-second
closeout reserve. The reserved 6,200 replay seconds can fund part of the
replay already modeled. They are counted once.

For reproducibility, multiply each phase's exact column counts by the
historical per-column CPU and retained-byte rates. The CPU rates
already include the historical verification pass. With all multipliers
and contingencies set to their neutral values and the original archive
rates applied throughout, the historical method gives **1,696,854 CPU
seconds and 67.76 GiB** of future retained artifacts. That baseline
includes the duplicate pilot replay archive. Apply the following
sensitivity factors, then the stated contingency to the corresponding
remaining CPU or retained subtotal. The fine archive estimate uses the
one completed **601,217,791-byte** pair ZIP for the planning and flow
portion of each fine pair, plus the separate tracking bytes where
applicable. That observation supplies a sizing reference, with no claim
that other pairs have the same archive size. Peak estimates add a
provisional scratch allowance to cumulative retained bytes.

| Scenario | Regular CPU factor | Fine planning / flow CPU factors | CPU contingency | Regular / fine archive factors | Retained contingency | Scratch allowance |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Lower sensitivity | 0.85 | 1.30 / 1.50 | 5% | 0.90 / 0.85 | 5% | 4 GiB |
| Reference | 1.00 | 1.60 / 2.00 | 10% | 1.00 / 1.00 | 10% | 6 GiB |
| Stress | 1.50 | 2.20 / 2.50 | 25% | 1.30 / 1.35 | 25% | 12 GiB |

For each table row the fine CPU factors replace the regular factor for
planning and flow. Tracking and force use the regular factor. The
factors are explicit sensitivity assumptions for larger lattices,
smaller timesteps, workload variation, and potential lifecycle or
retry overhead. They have no assigned probabilities. Archive scratch
overlap and peak RSS still require qualified measurements. One complete
fine pair on the historical runtime gives no defensible distribution
across the production cohort. Even the lower scenario is far beyond the
inherited 24-hour and 8-GiB campaign caps.
[Historical rates](../V4_8_COMPLETION/verification/v4_7_calibration_prefix/preliminary_resource_projection.json) ·
[Exact phase counts](verification/workload.json)

## Approval and decision thresholds

1. **Profiling go.** Obtain explicit approval of the profiling-only cap
   and commit the precise manifest. Verify the source and physical
   execution identity, custody of completed evidence, free disk, and
   watchdog before beginning. Abort or censor at an unmet guard.
2. **Resource qualification.** Keep the C3-G02 prerequisite. Before a
   fine-calibration launch, require a qualified projection for the
   entire remaining campaign and verification within an owner-authorized
   feasibility envelope. Require bounds for every remaining
   workload key, including separate setup, validation, replay, archive
   storage, and bounded retry components. Independently check that the
   static operation and storage envelopes cover all frozen pairs and
   policies at the selected levels. Each completed stress or independent
   verification observation must fit its claimed component bounds.
   Every censored class needs an independently supported completion
   bound. A missing key, unbounded censor, identity mismatch, or
   observed bound exceedance leaves the decision at `insufficient_profile`.
3. **Fine-calibration go.** Once C3-G02 passes, obtain explicit approval
   of the qualified, capped run for all 15,360 original fine cells. Planning must retain
   the existing **2% change in at least 95%** of regular common-success
   rows and the **`1e-8` rad** absolute zero-cost check. Applicable
   integration checks keep endpoint difference within **`1e-3` of
   reach** and normalized RMS difference within **`1e-3`** in at
   least **95%** of regular common successes. Resolve boundary and rank
   events and any unexplained regular outcome flips. Select the
   coarsest passing adjacent levels. Any failure leaves C4 closed.
4. **C4 go.** Require a recorded calibration pass and explicit owner
   approval of CPU, retained bytes, peak disk, and RAM for the **entire
   frozen campaign**, including pilot interruption/replay, production,
   heldout, refinement, independent verification, retries, and
   closeout. The qualifying cumulative CPU bound must be strictly
   below the approved CPU cap. Retained and peak disk bounds must fit
   their approved ceilings, and aggregate RSS must fit within the
   approved limit and 50% of verified RAM. Reconcile at each phase
   boundary. A resource breach or an unqualified remainder stops
   further execution. A higher approved cap requires a reviewed and
   tested resource envelope that preserves the frozen scientific design.
   The current runner retains its existing caps.

Only the profiling allocation is proposed for approval now.
