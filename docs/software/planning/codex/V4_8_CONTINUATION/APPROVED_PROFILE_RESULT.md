# Approved V4.8 resource profiling

The owner approved the [profiling proposal](RESOURCE_BUDGET_PROPOSAL.md)
for up to 64,800 aggregate CPU seconds and 3 GiB of retained data. The
[manifest](PROFILE_MANIFEST.json) fixes all slot, task, policy, and replay
identities. The [run log](RUN_LOG.md) and [progress record](progress.json)
track later slots. The executable source is
`01584307e68e37ce3938d7cff1ddaf8e9e9b6a2b`.

## Block A — Cold setup and task overlays

The watchdog censored the last 129-grid survey pair during edge
compilation. Independent readback verified 720 of 780 planned primary
cells in 12 sealed archives. The remaining 60 cells all belong to
`a_fine_2276d867`, whose first cell was still in cold preparation at
interruption. Its setup and edge compilation have observed CPU lower
bounds of 59.458 and 35.959 seconds, respectively. The latter is
included in the former. Raw evidence was committed as `17bcd283`.
[Independent readback](verification/approved_profile/a.json)

| Per-pair metric, in CPU seconds | Grid 65, seven complete pairs | Grid 129, five complete pairs |
| --- | ---: | ---: |
| Cold lattice preparation | 105.305–107.207 | 403.991–423.884 |
| Paired edge compilation within cold preparation | 99.067–100.783 | 380.015–398.614 |
| Attachments and search across four tasks | 16.695–16.998 | 29.222–30.670 |
| Scientific validation inside the native worker | 15.468–16.404 | 31.918–34.972 |
| Pair ZIP publication | 0.700–1.744 | 3.243–4.721 |
| Native readback of the published pair ZIP | 7.944–8.702 | 16.071–17.939 |
| Total native generation | 255.336–257.920 | 699.719–732.839 |

These ranges come from the inclusive stage clocks in the independent
receipt. Some stages are nested inside others. Use the native generation
total for per-pair comparisons. Each complete pair and level incurred
one cold build and 20 warm accesses across 24 planning policy calls.
Reuse was observed within an evaluator. A fresh evaluator in replay
incurs its own setup. The five complete fine surveys include 180 flow
cells across the three policies. Their typed outcomes are 145 timeouts
and 35 stalls at the frozen `dt = 0.0025` and 20-unit horizon.

Generation charged 5,553 CPU seconds and the separate readback charged
21 CPU seconds. The raw slot retained 202,130,707 bytes. Its sampled
combined storage peak was at least 224,581,867 bytes at interruption.
The supervisor's aggregate RSS upper bound was 819,347,456 bytes.

## Block B1 — Fine mixed archive and fresh replay

The first frozen 128-task pair completed all 1,920 primary cells
(768 planning, 1,152 flow). The fresh evaluator reproduced every
archived input and result payload byte for byte. A separate readback
verified the sealed archive, all 1,920 retained payloads, and the full
replay witness. Raw evidence was committed as `95d22eaa`.
[Independent readback](verification/approved_profile/b1.json)

| Component | Primary CPU seconds | Fresh replay CPU seconds |
| --- | ---: | ---: |
| Cold lattice preparation | 437.530 | 396.427 |
| Task attachments | 106.557 | 104.805 |
| Planning search | 1,036.060 | 1,014.075 |
| Pair ZIP publication | 281.407 | |
| Archive readback with scientific validation | 451.418 | 449.946 |
| Inclusive worker total for generation or replay path | 8,939.364 | 7,609.166 |

The replay total combines the 7,159.220-second replay stage with
449.946 seconds of streamed archive reads. The table includes nested
measurements. On each evaluator, one cold build supported 768 planner
calls with 640 warm policy accesses. The pair ZIP occupied 601,222,433
bytes and total raw retention was 623,688,910 bytes. Slot B1 peaked at
1,825,886,423 combined incremental bytes. With prior profiling
retention, the peak accounted so far was 2,028,777,457 bytes. The
aggregate worker and supervisor RSS upper bound was 810,860,544 bytes.

Generation, validation and replay charged 16,833 CPU seconds. The
independent readback charged 11 CPU seconds. The two settled slots
charged 22,418 CPU seconds cumulatively and retained 825,819,617 raw
bytes, plus their compact receipts. B2 uses the next preselected
frozen pair.

## Block B2 — Low-gain fine pair

The preselected low-gain pair completed all 1,920 primary cells
(768 planning, 1,152 flow) and all 1,920 fresh replay comparisons.
Independent archive readback verified the complete native payloads and
the replay witness. The raw evidence commit is `bac70b3e`.
[Independent readback](verification/approved_profile/b2.json)

| Component | Primary CPU seconds | Fresh replay CPU seconds |
| --- | ---: | ---: |
| Cold lattice preparation | 400.124 | 400.394 |
| Task attachments | 105.555 | 104.584 |
| Planning search | 1,019.352 | 1,008.763 |
| Pair ZIP publication | 276.854 | |
| Archive readback with scientific validation | 437.162 | 445.332 |
| Inclusive worker total for generation or replay path | 8,759.860 | 7,602.574 |

As in B1, the replay total includes streamed archive reads. Each of
the two evaluators built one cold lattice and recorded 640 warm
accesses across 768 planner calls. Publication and archive validation
cost 714.016 CPU seconds, compared with 732.825 in B1. The B2 pair ZIP
occupied 607,558,868 bytes. The full slot retained 630,024,650 raw
bytes and reached 1,844,895,028 incremental bytes with scratch and
retention overlapping. The aggregate RSS upper bound was 865,746,944
bytes.

B2 charged 16,621 CPU seconds for generation and replay plus 12 for
independent readback. Blocks A, B1, and B2 together charged 39,051 CPU
seconds, retained 1,455,844,267 raw bytes plus compact receipts, and
accounted for a combined storage peak of 2,671,585,851 bytes. The two
128-task archives establish measured ranges for this diagnostic
layout and these two calibration pairs. Neither resolves the separate
A censor or supplies a completion bound for the frozen production
cohort.

## Block C — Four columns at the conditional levels

The selected calibration pair completed and exactly reproduced
2,688 cells across 768 planning, 384 tracking, 384 force, and 1,152 flow
cells. The separate readback verified all retained payloads and the
complete replay witness. Raw evidence was committed as `7a6b43d0`.
[Independent readback](verification/approved_profile/c.json)

Grid 65 cold setup took 102.556 CPU seconds in generation and 103.550
in replay. Primary attachment and search took 106.437 and 512.054 CPU
seconds, respectively. Pair ZIP publication took 199.550 CPU seconds
and primary native readback with validation took 220.495. The
generation path used 4,587.958 CPU seconds. Fresh replay and streamed
archive reads used 3,863.978 CPU seconds. These stages include nested
work. Tracking used `dt = 0.01` and flow used `dt = 0.005` under the
fixed horizon. Those levels are conditional on numerical calibration.

The pair ZIP occupied 343,946,637 bytes. Block C retained 374,554,134
raw bytes and peaked at 1,062,100,327 incremental bytes including
scratch. The aggregate worker and supervisor RSS upper bound was
775,815,168 bytes. Generation, validation and replay charged 8,618 CPU
seconds, and the independent readback charged 11. With Block C
settled, the cumulative charge was 47,680 CPU seconds and raw
retention was 1,830,398,401 bytes plus compact receipts.

## Admission

Block A contributes zero scientific cells. Its observed reuse and
per-pair ranges inform the cost model for the surveyed geometry and
schedule. The censored phase has an open completion cost, and
qualification still needs evidence or defensible bounds across all
remaining workload keys. The [resource gate](RESOURCE_DECISION.json)
remains `insufficient_profile`. Frozen fine calibration and C4 remain
closed.
