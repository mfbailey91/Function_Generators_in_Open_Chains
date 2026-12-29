# Less actuator travel, usually less sustained load

**Reduced planar 2R study · verified with numerical limitations.** Three
symmetric cases shared eight physical moves. At 65 grid points per axis
and 32 samples per edge, the four-bar required less actuator travel on
all 24 paired moves. The matched gearbox sustained more directional
load on 23. Each objective used its own optimized route.

| Full paired domain | Four-bar favored | Gearbox favored | Unresolved | Median difference |
| --- | ---: | ---: | ---: | ---: |
| Minimum actuator travel | 24 | 0 | 0 | −26.42% |
| Maximum sampled load | 1 | 23 | 0 | −24.09% |
| Minimum fixed-feed loss | 1 | 14 | 9 | +85.31% |

Differences are four-bar minus gearbox, divided by gearbox. Medians
use comparable optima only. The 15 comparable loss pairs represent
a subset. Nine four-bar routes were feasible but their optimality
bounds remained open. In historical B, all 24 loss pairs were
comparable and the gearbox won 23. The 24 blocks reuse eight moves
across three mechanisms. They cannot support a population estimate.

## Where the result changes

- The 95° four-bar carried **10.20% more** on `neutral_001`. On that
  same move the 145° case carried **37.75% less**. The 95° case on
  `neutral_000` was the lone fixed-feed loss win, by 11.94%.
- Extending historical B left all travel values unchanged. Gearbox load
  increased on `application_003` in all three cases. Full-domain
  capacity was sample-limited at an endpoint on all 72 arm–move
  combinations. No exact continuous endpoint certificate followed.
- Only **load capacity** passed both grid and edge refinement in both
  domains. Travel passed the edge step, while only 45 of 72 values
  per domain met the 2% grid tolerance. The observed paired directions
  did not reverse. Precise travel and loss magnitudes remain sensitive.

## The single timed move

For 175° `application_000`, the gearbox retained the lowest exact-deadline
loss across the tested settings. At grid 65, refining 256 to 512 ticks
lowered its full-domain loss by **5.37%** with waits allowed. At 256 ticks,
refining the grid from 65 to 129 raised four-bar loss by **42.20%**.
None of the 12 timing groups passed. The 256-tick loss estimate
remains resolution limited. Timed and fixed-feed losses answer different
questions. Both use a normalized model without motor or hardware validation.

[Explore the routes](index.html) · [Paired values](R-contrasts.csv) ·
[Refinement decisions](decision.json) · [Reproduction](reproduce.md)

The two archives contain 1,320 fresh outcomes, 144 separate control
bundles and 900 comparisons. The 24 historical timed references are
separate. No full-campaign credit. Owner review remains pending.
