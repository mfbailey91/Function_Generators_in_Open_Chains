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

## Admission

Block A contributes zero scientific cells. Its observed reuse and
per-pair ranges inform the cost model for the surveyed geometry and
schedule. The censored phase has an open completion cost, and
qualification still needs evidence or defensible bounds across all
remaining workload keys. The [resource gate](RESOURCE_DECISION.json)
remains `insufficient_profile`. Frozen fine calibration and C4 remain
closed.
