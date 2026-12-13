# V4.6 integrated application study readout

The study attempted all 6,528 arm/task envelopes across 17 deterministic
cases, 128 frozen physical tasks, and three arms. Independent numerical
replay checked all 45,696 native policy cells. The package audit also
authenticated the 8,928 supplementary OMPL requests and outcomes.
The generation revision is `4431f5c9aab23bff6bd23c3a1a958fe5899fbb5b`.
The files digest is `7c61afc4a604fd3653e6cc414b524a059ce439caff1539eba72abc796458c179`.

The neutral bank draws starts and goals uniformly in the common Q box.
The application bank fixes the +Y direction and emphasizes a designated
work region. Each bank contributes 1,088 case/task comparisons, and
each policy table uses its own bank. These 17 deterministic controls provide finite-case comparisons.

The conditional mean compares four-bar minus span-matched gearbox among
pairs with a defined metric. The unconditional contrast compares their
success fractions over every declared case/task. Force success means a
feasible unit force under the unit-effort box. Its conditional metric
uses finite positive directional capacities and remains distinct from
unit-force feasibility.

## Neutral bank

| Policy | Conditional mean (unit) | Defined pairs | Both succeed | Four-bar only | Gearbox only | Neither succeeds | Success contrast (pp) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Dijkstra | -0.230631 (travel / Q-box diagonal) | 1,088 | 1,088 | 0 | 0 | 0 | +0.000 |
| A* | -0.230631 (travel / Q-box diagonal) | 1,088 | 1,088 | 0 | 0 | 0 | +0.000 |
| DLS tracking | -0.000274227 (Cartesian RMS / link length) | 961 | 961 | 0 | 8 | 119 | -0.735 |
| Directional force | -0.285335 (log capacity ratio) | 1,088 | 707 | 0 | 282 | 99 | -25.919 |
| Actuator-Euclidean flow | -0.4585 (convergence time / horizon) | 1 | 1 | 19 | 4 | 1,064 | +1.379 |
| Q-Euclidean flow | +0 (convergence time / horizon) | 51 | 51 | 0 | 0 | 1,037 | +0.000 |
| Covariant Q control | +0.000441176 (convergence time / horizon) | 51 | 51 | 0 | 0 | 1,037 | +0.000 |

## Application bank

| Policy | Conditional mean (unit) | Defined pairs | Both succeed | Four-bar only | Gearbox only | Neither succeeds | Success contrast (pp) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Dijkstra | -0.231554 (travel / Q-box diagonal) | 1,088 | 1,088 | 0 | 0 | 0 | +0.000 |
| A* | -0.231554 (travel / Q-box diagonal) | 1,088 | 1,088 | 0 | 0 | 0 | +0.000 |
| DLS tracking | -0.000334488 (Cartesian RMS / link length) | 1,088 | 1,088 | 0 | 0 | 0 | +0.000 |
| Directional force | -0.298333 (log capacity ratio) | 1,088 | 321 | 0 | 676 | 91 | -62.132 |
| Actuator-Euclidean flow | -0.343154 (convergence time / horizon) | 13 | 13 | 29 | 4 | 1,042 | +2.298 |
| Q-Euclidean flow | +0 (convergence time / horizon) | 34 | 34 | 0 | 0 | 1,054 | +0.000 |
| Covariant Q control | +7.35294e-05 (convergence time / horizon) | 34 | 34 | 0 | 0 | 1,054 | +0.000 |

## Observed tradeoffs

Both graph planners succeeded for all 1,088 four-bar/gearbox comparisons in
each bank. Their mean normalized travel contrast was -0.231 for the neutral
bank and -0.232 for the application bank. The gearbox alone met the
unit-force request in 282 neutral and 676 application comparisons. The
four-bar alone met that force request in zero comparisons in either bank.

Actuator-Euclidean flow produced 19 four-bar-only and four gearbox-only
successes in the neutral bank. The application bank had 29 and four. The
conditional convergence-time comparison uses one jointly successful pair in
the neutral bank and 13 in the application bank. Both Q-control policies had
identical paired success counts within each bank.

## Scientific scope

The planning resolution decision remained `resolution_limited`. The study
uses 129×129 grid nodes and 32 edge samples. The grid calibration retained
cost shifts above the 1% tolerance at the finest rung. Its planning optima
apply to the represented graph. Force diagnostics use the frozen physical
goal witness. The unit effort and rate budgets are mathematical
normalizations. Flow outcomes retain timeout, boundary, and other typed
terminal statuses at the declared horizon. An undefined conditional contrast
is shown as an em dash.

## Supplementary OMPL demonstration

The fixed OMPL demonstration uses a separate denominator and retains the portfolio's typed outcomes.

| Planner | Attempts | Outcomes |
| --- | ---: | --- |
| `ompl_bit_star` | 1,440 | success 1,440 |
| `ompl_fmt` | 1,440 | success 1,288, unsolved 152 |
| `ompl_kpiece_q` | 1,440 | success 1,440 |
| `ompl_kpiece_u` | 1,440 | success 1,440 |
| `ompl_kpiece_x` | 1,440 | success 1,440 |
| `ompl_prm` | 144 | success 144 |
| `ompl_rrt_connect` | 144 | success 144 |
| `ompl_rrt_star` | 1,440 | success 1,440 |

[Study manifest](../../../../results/v4_review/v4_6_integrated_application_study/manifest.json) · [Inspector index](../../../../results/v4_review/v4_6_integrated_application_study/views/index.html) · [Independent verification receipt](../../planning/codex/V4_8_COMPLETION/verification/v4_6_integrated_application_study.json)

Human review remains pending.
