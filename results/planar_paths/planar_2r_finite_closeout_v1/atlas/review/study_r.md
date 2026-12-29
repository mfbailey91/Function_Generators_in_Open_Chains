# Study R · primary routes

The generation and replay hashes agree for all nine case–setting
batches. Both writers and the sealed reader checked 1,296 slots. The
[authenticated](study_r-authenticated.json) and [portable](study_r-portable.json)
checks agree. Each run used the registered mounted coordinates, both
domains and all three arms. Each setting has 432 primary outcomes.

## Resolution and feasibility

| Step | Domain | Travel | Load | Fixed-feed loss |
| --- | --- | ---: | ---: | ---: |
| 33/16 → 65/16 | Historical B | 45/72 | 72/72 | 67/72 |
| 33/16 → 65/16 | Full paired | 45/72 | 72/72 | 58/63 + 9 open |
| 65/16 → 65/32 | Historical B | 72/72 | 72/72 | 72/72 |
| 65/16 → 65/32 | Full paired | 72/72 | 72/72 | 63/63 + 9 open |

Each fraction counts common finite nonzero optima meeting the 2%
relative threshold. A group of 72 needs at least 69. An unavailable
optimum blocks the group even when every comparable pair passes.
Seven of twelve groups passed. The same nine full-domain four-bar
loss optima were unresolved at each setting, leaving 27 feasible
incumbents across 1,296 observations. There were 1,269 successes.
The 18 comparisons involving those incumbents are classified as
unavailable. No infeasible observations or sign reversals were observed.

At 65/32 the nine affected blocks are the 95° case on `neutral_001`
through `neutral_003` and all four application moves, plus
`application_003` at 145° and 175°. The raw witnesses and bounds are
retained. Among 24 full-domain pairs, the travel-optimal Q path was
different for 20, and the load-optimal Q path was different for 22.
The four-bar won load once among neutral tasks and never among
application tasks. It won travel in both banks on every move.

## Full paired load examples

Signed differences below are four-bar minus gearbox in normalized
capacity units. The selection rule uses raw differences. Duplicate
labels point to the same block. Closest to zero does not imply a tie.

| Rule | Application | Neutral |
| --- | --- | --- |
| Fixed ID and sampled endpoint | 95° / 000, −0.30641 | 95° / 000, −0.84573 |
| Closest to zero | 95° / 001, −0.22270 | 175° / 001, −0.09446 |
| Most adverse | 145° / 001, −0.33130 | 175° / 000, −1.08439 |
| Exploratory | 145° / 000, −0.24115 | 145° / 000, −0.48639 |

The 144 separate control bundles comprise 24 blocks by three arms
and two domains. 138 were sample-limited at an endpoint, none had
an exact continuous endpoint certificate, and 18 direct control
paths had unresolved branch checks. The remaining 126 direct paths
were certified feasible. Direct controls do not replace primary
optima. The atlas shows each path and its fixed-route comparison.

## Cost

[Terminal accounting](study_r-terminal.json) recorded one start, no retries,
22,416.459 CPU and 22,363.545 elapsed seconds. Phase CPU times were
6,828.35, 6,770.32 and 8,801.54 seconds. The largest sampled tree was
1,862,451,200 bytes. No gaps were flagged. Sampling can miss brief
peaks. The sealed archive in
`results/planar_paths/planar_2r_finite_closeout_v1/p05r_primary_01`
is separate from private custody.
