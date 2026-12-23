# Planar 2R first review · P00–P03

The bounded P03 smoke compared travel and sustained load for the
first, middle and last frozen span cases. Each used the first two
tasks in each bank, three arms, and the historical B and expanded
paired domains. The 72 primary cells yielded 144 route attempts.
The expanded axial-only control added 36 cells and 72 attempts.
The numerical run used a 33-point B grid and 16 samples per edge.
Independent path replay used 32 and 64 samples per edge, with
additional local extrema and actuator-switch probes.

## Sustained load on the frozen graphs

| Bank | Load-optimal paths at the start capacity ceiling, per primary domain | Sampled load improvement over the travel route, per primary domain |
| --- | ---: | ---: |
| Application | 18 of 18 | 11 of 18 |
| Neutral | 18 of 18 | 1 of 18 |

Every primary load-optimal route had its weakest point at the
start in the 64-sample replay. The expanded and B graphs tied
on sampled optimal load and load-optimal travel in all 36
paired comparisons under each expanded stencil. In the
145°/145° case, the matched gearbox's load-aware route for
`application_000` inside B gained 0.0156 normalized force
units and added 0.1088 radians of actuator travel.

The inherited B grid is axial. The expanded primary graph preserves
all B vertices, weights and exact task attachments and adds
eight-neighbor edges touching the exterior. The axial-only
expansion shares the same vertices and attachments and gives
the same observed load outcome.

For each primary domain, 114 of the 144 requested-load tests
had a certified feasible path and 30 were certified infeasible
on the represented graph. The axial control gave the same counts.
The minimax demand enclosures are finite in all 72 primary cells,
with a maximum interval width of 3.98e−14. The 64-sample replay
reproduced each load-optimal route's sampled peak demand. The
exterior retains 34,080 unresolved chart-winding observations and
19,888 unresolved input-endpoint brackets, counted per directed
edge, arm, and task.
The optimum intervals bound sustained load on the represented graph.
Continuous travel ties remain a separate question.

## Evidence and reproduction

- [Frozen P00 protocol](../../../../../configs/planar_paths/planar_2r_v1.json)
- [P01 spatial and conservation readback](verification/p01_readback.json)
- [P02 corrected replay readback](verification/p02_readback.json)
- [P03 run manifest](../../../../../results/planar_paths/planar_2r_v1/p03_load_smoke_v1/manifest.json)
- [P03 counts and interval summary](verification/p03_summary_readback.json)
- [P03 independent verification](verification/p03_readback.json)
- [P03 regression reconciliation](verification/p03_regression.json)
- [Historical P05 audit](../PLANAR_P05/index.html)

P03 source is `20897a37`. The generation command on that clean
source used Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1 and one
numerical thread. It charged 98.336 CPU seconds through publication. The fresh
readback charged 104.345 CPU seconds and verified all 12 task
blocks, including 432 requested-load certificates.
The smoke archives retain the admitted directed graphs, per-arm
travel and effort bounds, typed edge states, both sampled solvers,
requested and limiting-load frontiers, and dense replay data.
The full regression accounted for 2,506 passing tests with zero
skips, including one inherited custody check replayed with exact
archived receipts in an isolated fixture.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python scripts/check_planar_paths_protocol.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python scripts/check_planar_p03.py
```

Claims cover the frozen three-case smoke and the represented
continuous edge bounds. P04 loss modeling, P05 refinement and
campaign comparison, and the separate V4.7 population claim
remain pending. Owner review is pending.
