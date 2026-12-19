# P00 resource estimate and admission

Planar P00–P05 uses a fresh ledger. The previous V4.7 campaign allowance
and replay reserve are tied to that study. Its settled profiling
allowance expired at closeout. This activation covers local
implementation, tests, and the staged finite 2R study subject to
measured run gates. The initial prospective smoke ceiling is for
measurement before larger execution.

## Frozen workload counts

Each row is for one setting. The two physical domains and the two
task banks stay separate. The three arms include identity on shared Q.
The historical A* and Dijkstra references, independent checks,
frontier thresholds, model sensitivities, repeat attempts, and replay
are additional measured work.

| Roster | Case–task pairs | Arm–task–domain combinations | Primary travel / load / loss attempts | P03 travel and load portion |
| --- | ---: | ---: | ---: | ---: |
| Smoke, three cases and two tasks per bank | 12 | 72 | 216 | 144 |
| Calibration, three cases and four tasks per bank | 24 | 144 | 432 | 288 |
| Deterministic, 17 cases and 64 tasks per bank | 2,176 | 13,056 | 39,168 | 26,112 |

The grid, edge sampling and timing ladders refine one error source
at a time. A future run manifest identifies unique settings and
reuses common anchors where the numerical contract permits.

## Planning-only sizing references

The earlier Apple M4 Max single-worker receipts measured about
105–107 CPU seconds for a cold grid-65 lattice and 4.9 CPU seconds
per task for planning-policy access on the 128-task layout. Planning
access includes the reusable attachment/search path measured there.
A rounded scenario uses 108 seconds per cold evaluator and five
seconds per task. Grid-129 cold preparation took about 400–438
seconds on the full fine witnesses, with about nine seconds per
task for planning access. The rounded grid-129 scenario uses
438 plus nine times the number of tasks.
[Settled historical profiling](../V4_8_CONTINUATION/APPROVED_PROFILE_RESULT.md)

The calculation is
`cases × passes × layouts × (cold CPU + tasks per case × access CPU)`.
Here two passes represent generation and fresh review. A second
layout assumes the same cost as B. It is a sensitivity assumption
for sizing and does not establish the expanded domain's cost.

| Planning-only scenario | Observational reference |
| --- | ---: |
| Smoke roster, grid 65, one B-sized layout, two passes | 768 CPU seconds |
| Smoke roster, grid 65, two B-sized layouts, two passes | 1,536 CPU seconds |
| Smoke roster, grid 129, two B-sized layouts, two passes | 5,688 CPU seconds |
| Deterministic roster at grid 65, two B-sized layouts, two passes | 50,864 CPU seconds |

These figures cover the inherited planning mechanisms in the
calculation. Expanded-domain edge admission, certified interval
refinement, the load frontier, cross-arm replay, and loss/time-layer
arcs have unknown costs. The previous mixed archives provide scale
references for scratch and retention. For example the grid-65
four-column package retained 374.6 MB and reached 1.062 GB with
scratch. The full fine mixed package retained 623.7 MB at a 1.826 GB
peak. Those observations do not qualify planar storage.

## First P03 smoke ceiling

Adopt one bounded local measurement envelope for the frozen
coarse P03 smoke, proposed before observing new route outcomes.

| Measured resource | Ceiling |
| --- | ---: |
| Aggregate CPU | 3,600 seconds |
| Primary worker share | 2,400 seconds |
| Independent replay share | 900 seconds |
| Supervisor, termination and settlement share | 300 seconds |
| Additional retained artifacts | 512 MiB |
| Additional combined peak including scratch | 2 GiB |
| Aggregate process-tree RSS | Lesser of 2 GiB and half verified host RAM |
| Concurrent numerical workers / BLAS threads per worker | 1 / 1 |

Use the coarse grid-33, 16-edge-sample setting for the initial
smoke under the prospective protocol. Check the retained B layout
and expanded seam separately. The cap applies to the total metered
workload, including setup, stopped work, replay and the final
receipt. It allows a typed censor with retained evidence. Each
later finer witness has its own bounded admission. The P00
registry currently lists the smoke as reserved before its runner
and watchdog have passed their gates.

## Qualification needed for larger scopes

Measure cold graph/lift construction, per-direction edge and
connector demand certification, per-task attachments, frontier
search, archive and independent readback/replay, restart overhead,
and overlap of scratch and retained bytes. Record host, volume,
worker counts, graph/edge/node counts and exact identities. Retain
unsuccessful, censored, and precision-limited attempts in the cost
account and the relevant scientific denominators.

Before opening calibration or the deterministic matrix, qualify
an upper envelope for every frozen case, domain, objective, and
level to be used. Include the independent verification reserve
and a bounded retry allowance. A remaining censor or unknown key
leaves the affected admission open. Calibration and the full
matrix need separate registered budgets. Report a prospectively
approved smaller study under its own identity if full coverage
is unaffordable.
