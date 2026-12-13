# V4.7 calibration prefix checks

The two inventory receipts authenticate all sealed pair hashes and ordered
result records. The transport receipt authenticates every committed part
and the full tar digest. These records cover calibration custody.

The preliminary resource check uses the original
`population_campaign._design_projection` with the authenticated coarse
and middle phase manifests, 50,428.820480 settled CPU seconds, and
4,401,645,393 retained bytes. Its cohort counts are independent of the
unselected production resolution. The original projection formula
uses maximum measured per-column means and reserves an independent
verification pass.

| Frozen prospective matrix | Total projected CPU seconds | Total projected bytes |
| --- | ---: | ---: |
| Pilot and intentional replay | 311,655.845904 | 15,625,594,051 |
| All remaining cohorts | 1,683,095.990272 | 74,514,572,427 |

Both forecasts exceed the 86,400 CPU-second and 8 GiB ceilings. The
CPU and disk figures are projections. They include the settled usage
and precede the numerical comparison, any finer calibration, and the
native pilot resource gate. Neither production nor confirmation ran.

## Measured adjacent comparison

The independently replayed comparison verified 312 cells against live
geometry. Its full per-row report is `adjacent_numerical_replay.json.gz`.
The decompressed SHA-256 is
`e02973f09ac22c386bd71694247eed673c251c653d167d59ecb1279ef6fb1158`.

| Column | Attempted | Regular common successes | Within tolerance | Gate |
| --- | ---: | ---: | ---: | --- |
| Planning | 6,144 | 6,144 | 4,680 | Fine rung required |
| Tracking | 3,072 | 2,899 | 2,899 | Passed |
| Flow | 9,216 | 300 | 300 | Fine rung required due to one regular status flip |

Planning's maximum relative actuator cost change was 12.148%. The
regular flow flip occurred for the span-matched gearbox on neutral
task 025 under U-Euclidean flow. The coarse run stalled and the middle
run timed out. Both retained outcomes remain in the result inventory.

`calibration_disposition.json` preserves the exact resource comparison.
The replay brought measured CPU use to 56,607.685608 seconds. The 15,360
required fine cells and their verification project total CPU use of
120,794.605474 seconds under the predeclared formula. The ceiling is
86,400 seconds. The retained missing-ID inventory lists all required
fine cells. Pilot, interrupted pilot replay, production, heldout
confirmation, and heldout refinement remain unexecuted. The production
and heldout cell IDs will bind a numerical policy after calibration passes.
