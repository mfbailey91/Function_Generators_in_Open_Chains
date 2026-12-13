# V4.8 Phase C continuation decision

The preselected mixed-pair diagnostic completed and independently replayed
all 1,920 cells. It measured the full mixed archive path and separate
costs for cold preparation, per-task planning, publication, validation,
and replay. The result covers one of the eight frozen pairs. Production
admission remains at `insufficient_profile` and owner review is pending.
[Verified mixed-pair result](PHASE_C_MIXED_RETRY_RESULT.md) ·
[Phase A certification findings](../V4_8_CERTIFICATION_FOLLOWUP/FINDINGS.md) ·
[Phase B five-cell resource findings](RESOURCE_FINDINGS.md)

## Resource decision

| Settled ledger item | Amount |
| --- | ---: |
| Campaign CPU ceiling | 86,400 CPU seconds |
| Cumulative settled usage | 77,998.685608 CPU seconds |
| Remaining before reserves | 8,401.314392 CPU seconds |
| Independent replay and closeout reserves | 6,200 and 836 CPU seconds |
| Remaining after reserves | 1,365.314392 CPU seconds |
| Remaining retained-artifact allowance | 3,000,150,313 bytes |

The existing allowance cannot admit the original study. The settled
one-pair measurements include 18,674 charged CPU seconds across primary
work, two restarts, publication and replay. A full-matrix cap estimate
still needs evidence covering the seven other pairs, reuse across
tasks, and expensive and censored work. The single-pair cost is a
measurement for that pair under this execution history.
[Latest settled ledger](verification/phase_c_mixed_retry/ledger.json)

The frozen fine rung has eight calibration pairs, 128 physical tasks
per pair, and three arms. It still requires all **6,144 planning cells**
and **9,216 flow cells**. The 15,360 distinct outstanding IDs match
the recorded SHA-256 over the ordered, newline-terminated IDs. The
Phase B archive is diagnostic evidence and carries its own settlement.
[Live settlement](../../../../../results/v4_review/v4_7_fine_resource_qualification/settlement.json) ·
[Frozen fine inventory and numerical receipts](../V4_8_COMPLETION/verification/v4_7_calibration_prefix/README.md)

Phase B showed that cold lattice preparation cost 402.32 CPU seconds
in the primary lane and 403.51 in fresh replay of the same pair.
The first query took 7.80 CPU seconds with attachments and both
searches. The matching Dijkstra request selected the cached result.
The production evaluator retains the lattice for its active pair and
level, while task preparation and query search are keyed to the
physical task. That makes pair-level and task-level costs separate
terms in any projection. Phase B exercised only one task on one pair,
and its planning and flow archives were published separately. The
diagnostic flow evaluator did not build a planning lattice. The
production fine phase uses a single evaluator and mixed pair archive,
and needs qualified bounds for all eight cold
preparations, distinct task queries, fine flow, native validation and
replay, including any restart or repeated preparation that the bound
allows. It also needs retained and peak temporary byte bounds for
the actual full pair archives and a host RSS bound.
[Evaluator cache lifetime](../../../../../src/inequality_mechanisms/experiments/v4/population_evaluation.py) ·
[Production admission gate](../../../../../src/inequality_mechanisms/experiments/v4/population_campaign.py)

The previous 257.523927 CPU-second censor remains a lower bound for
that unfinished attempt. The historical projection also remains on
record at 120,794.605474 CPU seconds for cumulative work including
fine calibration and verification under its earlier formula.
The next admission decision requires a source-, runtime-, workload-,
and representation-matched bound. Planning still needs at least
95% of regular common-success results within the inherited 2% tolerance.
The coarse-to-middle result was 4,680 of 6,144, or 76.17%.
The retained flow stall-to-timeout threshold crossing still requires
the prescribed fine comparison.
[Prior censor and frozen limits](../V4_8_CERTIFICATION_FOLLOWUP/phase_b_manifest.json) ·
[Adjacent calibration and flow flip](../V4_8_REVIEW_FIXES/continuation_projection.json)

## Owner options

- **Keep the original population question.** Qualify the cost of the
  frozen workload first. Bound cold work separately from distinct task
  queries and per-policy flow, exercise a production-shaped full pair
  archive and verification path, and explicitly cover expensive, censored,
  and retry cases. If the bounds fit, run the unchanged fine rung through
  its existing admission and numerical gates. If a qualified bound exceeds
  the available allowance, request a cap tied to the measured shortfall
  after reconciling the ledger. Count replay once and retain the closeout
  reserve. The production CLI accepts identity-verified resource
  profiles. Pilot, production and confirmation require their own bounds.
- **Ask a narrower scientific question.** A prospective descriptive
  travel-and-force study could use four mechanism pairs, one per existing
  geometry-only stratum, and eight physical tasks per bank. Freeze the
  outcome-independent pair and task selection, exact identities, weights,
  stopping rules and resource bounds in a separate protocol and fresh
  result root before outcomes. Keep all three arms, both planners and
  the frozen directional force policy. Retain unconditional outcome
  counts, defined mechanism-pair counts, and task coverage separately
  for each bank. This example has 576 cells per rung before replay
  and any required refinement. It could describe repeatability of
  the travel-and-force tradeoff on that subset. Its budget still
  requires qualification. The original 15,360-cell fine matrix
  stays incomplete.
[Original study design and scientific gates](../../sprints/v4/SPRINT_V4_7_PAIRED_POPULATION.md) ·
[Production CLI](../../../../../scripts/generate_v4_7_paired_population.py)

The recommendation now is to preserve the deterministic result and
defer further execution until the owner chooses between qualifying the
original study and adopting a new protocol. Neither option changes the
record of completed or incomplete work.

## Deterministic result to retain

Across the 17 retained planar cases, the four-bar used less normalized
actuator travel on average, while the span-matched gearbox provided
greater directional force capacity under the normalized actuator-effort
box. The comparisons used the same physical tasks across arms.
Planning used the path length in actuator coordinates, while directional
force used the pullback through the transpose of the same composite
Jacobian. The two metrics describe different consequences of the
transmission on this finite corpus.

| Frozen bank | Mean normalized travel difference, four-bar minus gearbox | Mean log force-capacity ratio, four-bar over gearbox |
| --- | ---: | ---: |
| Neutral | −0.23063104 | −0.28533456 |
| Application | −0.23155402 | −0.29833254 |

The travel estimates match for A* and Dijkstra. Each bank had 1,088
defined contrasts for each reported metric. The log force means
correspond to geometric mean capacity ratios of 0.752 and 0.742.
The corrected report retains the force outcome counts beside the
continuous ratios. Phase A independently matched the retained operands,
counts, and means. These results are descriptive for the two frozen
banks. Population and general flow-speed estimates remain open.
[Corrected deterministic report](../../../../../results/v4_review/v4_8_review_corrections/RESEARCH_REPORT.md) ·
[Phase A arithmetic and provenance readback](../V4_8_CERTIFICATION_FOLLOWUP/DEPENDENCY_TRACE.md)
