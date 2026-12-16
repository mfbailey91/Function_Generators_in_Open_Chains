# P05 planar 2R review

**The retained-evidence review is ready for owner review. Numerical
acceptance for the proposed 2R path study remains open.** The frozen
V4.6 runs establish a travel and terminal-force trade-off on 17 selected
cases. The V4.3B atlas shows where upward force capacity favors the
four-bar at sampled postures. A sustained-load route comparison, a
load–travel frontier, and a matched-duration loss comparison still
need evidence. [Full paired readback](readback.json) ·
[Review scope and frozen inputs](mission.json)

## Matched V4.6 tasks

Each bank contains 1,088 pairs from 17 cases and 64 tasks. The
four-bar, span-matched gearbox, and identity-on-shared-Q control
share the mounted endpoints and world-frame force direction. Both
planners succeeded for every arm and task. For either planner, the
paired reach counts per bank are 1,088 both, zero four-bar only, zero
gearbox only, and zero neither. Each arm has 1,088 finite travel
values. A* and Dijkstra agreed on all 6,528 represented arm–task
objectives. [V4.6 study manifest](../../../../../results/v4_review/v4_6_integrated_application_study/manifest.json)

| Bank | Four-bar mean travel | Gearbox mean travel | Identity mean travel | Four-bar minus gearbox | Four-bar reduction relative to gearbox mean | Four-bar shorter / tied / longer |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Neutral | 0.71085 | 0.94148 | 0.46355 | −0.23063 | 24.50% | 1,085 / 0 / 3 |
| Application | 0.68663 | 0.91819 | 0.45208 | −0.23155 | 25.22% | 1,088 / 0 / 0 |

Travel is normalized by the shared joint-box diagonal. The percentage
uses the gearbox mean as its denominator. The 129-point graph used 32
edge samples and retains the `resolution_limited` label. The differences
describe the graph and represented motion. The selected cases and
reused axes support a deterministic comparison.

| Bank | Four-bar / gearbox geometric mean at goal | Four-bar higher | Both meet unit load | Four-bar only | Gearbox only | Neither |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Neutral | 0.75176 | 53 | 707 | 0 | 282 | 99 |
| Application | 0.74205 | 3 | 321 | 0 | 676 | 91 |

Each force row has 1,088 paired finite positive capacities. The input
records retain the natural logarithm of capacity and the independent
unit-demand feasibility flag. The readback reconstructs physical
capacities and retains all four feasibility cells. The neutral tasks cycle
eight directions. The application tasks use world +Y and a different
goal region. The relative contributions of direction and goal region
remain unresolved. For the same arm at an exact goal and direction, all
routes give the same terminal capacity under the ideal static model.
[Corrected V4.8 evidence](../../../../../results/v4_review/v4_8_review_corrections/RESEARCH_REPORT.md)

## Where upward force favors the four-bar

Box B is the actual frozen V4.6 task and planning domain,
`[-0.6619575835, +0.6619575835]²` radians. The V4.3B archive contains
18,513 paired grid cells across the same 17 cases and 55,539 arm rows.
All 561 excluded cells retain their typed statuses. The four-bar row
is near singular and the gearbox and identity rows have an unbounded
ideal direction. The readback authenticated all 17 gzip shards and
recomputed 269,280 regular arm metrics. Maximum relative force-metric
discrepancy was $5.55\times10^{-15}$. All 18,513 cells in the supplied
HTML matched the archived display fields. [V4.3B atlas manifest](../../../../../results/v4_review/v4_3_intrinsic_static_wrench_followup/manifest.json)

| World +Y grid subset | Attempted | Regular | Four-bar higher | Gearbox higher | Ties | Excluded | Geometric mean ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| All stored postures | 18,513 | 17,952 | 4,053 | 13,899 | 0 | 561 | 0.84189 |
| Inside B | 6,001 | 5,682 | 472 | 5,210 | 0 | 319 | 0.77011 |
| Outside B | 12,512 | 12,270 | 3,581 | 8,689 | 0 | 242 | 0.87735 |

The four-bar led on 8.31% of regular cells inside B and 29.19% outside.
Equal weighting of the 17 cases gives 6.67% inside B. In the exploratory
145° × 145° case it led on 0 of 272 regular cells inside and 172 of 784
outside. These are counts on mounted joint grids. Their Cartesian images
keep the two elbow sheets, so a workspace position can occur on both.
Continuous-domain integrals, a unique-position area comparison, and
reachability to favorable postures under load are open.

The static comparison uses $U\to Q\to X$, the composite Jacobian
$A=JG$ and a normalized unit actuator effort box. Ray capacity is
$1/\lVert A^T d\rVert_\infty$ at a regular pose. Under full matched
monotone spans, the analytical integral of the regular force-polygon
area weighted by $|\det J|$ is four times the corresponding input
area per arm, counting each admissible posture. The cropped-box target
uses each arm’s own input preimage. The current grids are sampled
evidence. Independent full-span and cropped quadrature remain open.
[ADR-027](../../../architecture/adr/ADR-027-v4-kinematic-transmission-geometry.md) ·
[ADR-028](../../../architecture/adr/ADR-028-gravity-free-static-wrench.md) ·
[ADR-029](../../../architecture/adr/ADR-029-mounted-output-coordinate.md)

## Archived route and numerical witnesses

The two 145° × 145° block-00 shards cover the first six tasks per bank.
The independent witness checked exact attachments, 72 raw graph traces,
36 output-linear reference traces, 173,796 graph samples, and 36
terminal force records. The maximum graph endpoint discrepancy in Q
was $3.14\times10^{-16}$ rad, and the maximum absolute U/Q/X polyline
length discrepancy was $4.44\times10^{-16}$. All 36 sampled
A*/Dijkstra arm–task comparisons had equal cost with different node
routes. The recorded Dijkstra travel exceeded the U-space endpoint
chord in every checked trace. The chord is a lower bound and is
attainable in a convex certified U box. The witness retains the exact
archive references and graph excess by arm. [Neutral trajectories](../../../../../results/v4_review/v4_6_integrated_application_study/views/cases/span_j1_145_j2_145/neutral/00/index.html) ·
[Application trajectories](../../../../../results/v4_review/v4_6_integrated_application_study/views/cases/span_j1_145_j2_145/application/00/index.html)

For exploratory `application_000` at 145° × 145°, normalized travel was
0.48106, 0.71932, and 0.38142 for the four-bar, gearbox, and identity.
Terminal capacity was 0.73919, 1.02796, and 0.54507, respectively.
Only the gearbox met the unit demand at that endpoint. [Archived U/Q/X view](../../../../../results/v4_review/v4_6_integrated_application_study/views/cases/span_j1_145_j2_145/application/00/index.html)

| Historical V4.6 refinement | Common nonzero costs | Feasibility flips | Exceeded inherited 1% | Exceeded proposed 2% | Maximum change relative to finer |
| --- | ---: | ---: | ---: | ---: | ---: |
| Grid 33 → 65 at 32 samples | 72 | 0 | 45 | 27 | 2.5421% |
| Grid 65 → 129 at 32 samples | 72 | 0 | 18 | 1 | 2.0488% |
| Edge samples 32 → 64 at grid 129 | 72 | 0 | 0 | 0 | 2.33 × 10⁻⁹% |

The first two worst rows are the four-bar on `application_001` in
the 145° × 145° case. The edge-sampling worst row is the four-bar on
`neutral_003` in that case. The 2% column is an arithmetic look at the
same historical controls. The new objective and domain ladders and the
32 → 64 → 128 tick sensitivity remain open. The inherited 1% and the
absolute $10^{-8}$ zero-cost tolerance govern the V4.6 record.
[Historical calibration](../../../../../results/v4_review/v4_6_integrated_application_study/calibration/report.json)

## Representative examples

Selection uses ascending case and task IDs to break ties. Travel
selection uses the Dijkstra four-bar minus gearbox contrast. The most
adverse terminal case minimizes the four-bar to gearbox capacity ratio.

| Selection | Neutral case and task | Application case and task |
| --- | --- | --- |
| First by ID | 95° × 95°, `neutral_000` | 95° × 95°, `application_000` |
| Smallest absolute travel difference | 95° × 175°, `neutral_063` | 135° × 135°, `application_061` |
| Largest four-bar travel disadvantage | 95° × 145°, `neutral_063` | None among the 1,088 pairs |
| Largest four-bar terminal capacity disadvantage | 145° × 95°, `neutral_028` | 150° × 145°, `application_011` |
| Exploratory 145° × 145° | `neutral_000` | `application_000` |
| Endpoint-limited loaded route | Open | Open |
| Smallest absolute transmission gain on a comparable loaded route | Open | Open |

The existing V4.6 viewer supplies the synchronized historical U/Q/X
paths. The atlas supplies posture-level capacity views. The review
receipt contains the 2,176 paired task records, all three arm trial
identities, both graph policies, the terminal-force operands, per-case
summaries, and inherited numerical worst rows.
[V4.6 U/Q/X viewer](../../../../../results/v4_review/v4_6_integrated_application_study/views/index.html) ·
[Arithmetic readback](readback.json)

## Open acceptance criteria

| Work | Evidence still required |
| --- | --- |
| P00 protocol | A prospective run manifest with the load and loss objectives, task coverage, approvals, and measured replay and storage envelope. |
| P01 spatial and conservation checks | Independent full-span and cropped quadrature, unique-X accounting and the crossed direction/goal-region control. |
| P02 same-route effects | Inverse-lift the identical physical curves through each evaluating arm. Retain worst path load, failed cross-replays, and both direct references for the full comparison. |
| P03 load planning | Independent minimax and threshold-reachability agreement, a load–travel frontier, and matched B and full-domain routes. Certify continuous edge maxima or retain unresolved intervals. |
| P04 loss and timing | Signed work and loss balance, common-duration and model sensitivities, effort/rate feasibility, and a matched feasible route comparison. |
| P05 finite chapter acceptance | Apply the prospective adjacent-level gates per objective and domain. Classify unresolved flips and zero-cost changes. Retain loaded-path examples, capacity and load traces, weakest point, effort, speed and loss or typed absence. |

Ideal signed work at a constant world force depends on the endpoints
through $F^T(x_g-x_s)$. A path-dependent loss comparison needs the
specified dimensionless winding and drag model, the timing rule and its
limits. Travel and force results alone supply no measured loss or hardware
load rating.

V4.7 remains `incomplete_execution` at `insufficient_profile` with
15,360 frozen fine calibration cells outstanding. C4 still requires a
passing numerical calibration and explicit full-campaign budget approval.
The finite chapter and the population study have distinct evidence gates.
[V4.7 resource settlement](../V4_8_CONTINUATION/APPROVED_PROFILE_RESULT.md) ·
[Machine-readable progress](progress.json)

## Reproduce the review

From the pinned P05 checkout, use Python 3.11 or later and the supplied
offline atlas. The command reads authenticated historical files and
emits the review JSON on standard output. The exact byte comparison used
Python 3.14.0 on arm64. For a checkout without the
attachment, omit the HTML argument. Its receipt then omits the display
cross-check.

```sh
packet=docs/software/planning/codex/PLANAR_P05
PYTHONDONTWRITEBYTECODE=1 python3 "$packet/readback.py" \
    --atlas-html "/Users/mikebailey/Downloads/Force_Atlas_2R.html" \
    > /tmp/planar_p05_reproduced.json
cmp "$packet/readback.json" /tmp/planar_p05_reproduced.json
python3 scripts/check_v4_8_completion_package.py
```

[Execution log](RUN_LOG.md) · [Review evidence manifest](evidence_manifest.json)
