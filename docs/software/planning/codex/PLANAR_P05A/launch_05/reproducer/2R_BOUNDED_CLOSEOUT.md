# Planar 2R · What the existing tests establish

17 December 2026 · [Frozen P05 review](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/docs/software/planning/codex/PLANAR_PATHS/P05_REVIEW.md) · [Paired data](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/blob/6e459d35f7b8487be3e42544e1ce6c64c061abea/results/planar_paths/planar_2r_v1/p05_review_v1/paired_smoke.json)

**The four-bar reduced actuator travel consistently on these tasks. It usually gave up sustained load capacity and increased modeled loss.** These are separately optimized routes for the same physical endpoints. A travel advantage alone would have missed the tradeoff.

## Results at the coarse setting

The study covered three mounted span cases, two tasks from each of two banks per case and two domains. Each of the 12 physical tasks appears in both domains. The graph used 33 grid points per axis and 16 edge samples. The table compares the four-bar to the span-matched gearbox. Each cell counts the stated outcome among pairs with finite values for both arms.

| Physical domain and task bank | Less actuator travel | Lower sustained capacity | Higher modeled loss | Loss optimum unresolved |
| --- | ---: | ---: | ---: | ---: |
| Historical B · application | 6/6 | 6/6 | 6/6 | 0 |
| Historical B · neutral | 6/6 | 5/6 | 5/6 | 0 |
| Expanded paired · application | 6/6 | 6/6 | 4/4 | 2 |
| Expanded paired · neutral | 6/6 | 5/6 | 4/5 | 1 |
| **Descriptive count across both domains** | **24/24** | **22/24** | **19/21** | **3** |

Every paired comparison had feasible routes for both mechanisms. In the expanded 95°/95° case, the four-bar retained feasible loss routes for application 000, application 001 and neutral 001. Their optimality remains unresolved. These three comparisons stay in the attempted denominator. The separate timing study also retains six unresolved optima in 144 timed attempts.

The 216 primary attempts cover three arms including the identity control, two domains and three objectives. The four-bar versus gearbox comparison comprises 72 pairs, of which 69 have two finite objective values. The paired domains reuse the same tasks, so the totals cannot be interpreted as independent trials. The loss calculation uses the specified quasistatic model. These data alone cannot establish hardware efficiency, continuous path optimality or a population effect.

## What can close

The coarse study is ready for a bounded review. Its strongest conclusion is that the choice of route objective mattered for these mechanisms. The original fine probes hit the process memory watchdog. Neither returned a verified witness. In the proposed successor, all five registrations remain reserved and zero scientific rows have been credited. The outstanding scientific question is whether the pattern survives numerical refinement and the broader prespecified task set.

The fresh archive check passed at [6e459d35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/6e459d35f7b8487be3e42544e1ce6c64c061abea), with all 33 historical locks and no missing shards in the **review package**. The full campaign retains `incomplete_execution`. Owner review is pending. No successor experiment was run.
