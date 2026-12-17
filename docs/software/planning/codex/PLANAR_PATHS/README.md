# Planar load and loss paths — P00–P05

On 2026-12-16 the owner explicitly activated the original planar 2R
implementation sequence from **P00 through P05** and returned the work
to **P00**. The implementation branch is `codex/planar-load-paths`.
The dated activation applies to this branch and its independent
scientific run registry. Owner review remains pending.
[Mission](mission.json) · [Progress](progress.json) · [Run log](RUN_LOG.md)

The original design was prepared against `b7e2f125`. The new branch
starts from `848fc6c8`, which adds only the historical P05 audit packet.
The frozen results, configurations, and executable source match the
roadmap baseline. The baseline audit retains its original
`incomplete_execution` disposition and is available on
`codex/planar-load-paths-p05`.
[Historical results index](../PLANAR_P05/index.html) ·
[Original implementation plan](inputs/Codex_Planar_Implementation.md) ·
[Original roadmap](inputs/Planar_Transmission_Roadmap.md)

V4.7 remains `incomplete_execution` at `insufficient_profile`, with
15,360 fine calibration cells and 549,888 planned attempts outstanding.
Its resource holds, thresholds, and C4 decision still govern that
campaign. This planar 2R study has a separate resource ledger.
[V4.7 resource settlement](../V4_8_CONTINUATION/APPROVED_PROFILE_RESULT.md)

## Activated sequence

| Stage | Deliverable | Internal gate |
| --- | --- | --- |
| P00 | Prospective protocol, frozen inputs, independent mission, and resource estimate | Verify predecessor Git locks, exact task and case inventory, and guarded run registration. |
| P01 | Archived force reconciliation, full-span and cropped quadrature, and spatial controls | Reproduce atlas status/counts and pass non-affine, reflected, affine, and cropped integration checks. Keep joint samples and Cartesian measures distinct. |
| P02 | Recover retained V4.6 routes and cross-replay identical physical curves | Match archived endpoints, travel and terminal force. Recheck every evaluating arm, including failed cross-replays and the two direct references. |
| P03 | Sustained-load planner and load–travel frontier in B and the expanded shared domain | Agree with an independent threshold-reachability oracle, verify endpoint and interior bottlenecks, and retain unresolved edge certificates. |
| P04 | Separate quasistatic loss model, matched feasible graph and timing sensitivity | Verify signed power balance, winding and drag integrals, effort/rate limits, and exact-duration path and wait controls. |
| P05 | Finite paired 2R acceptance and review packet | Run the declared objective-by-domain refinement gates and report typed status, all denominators, model dependence, and remaining uncertainty. |

The first review unit is **P00–P03**. P04's model contract and synthetic
fixtures can proceed in parallel after P00. Full P05 review depends on
actual evidence through P04. P06–P08, 3R, dynamics, obstacles, and hardware
remain outside the activated scope.

## P00 protocol and provenance

The preserved Markdown implements the source proposal for this
activation. The companion names `proposal.json` and `Launch_Codex.md`
were absent from the supplied material. The versioned protocol
resolves the documented defaults prospectively and records the rule
for choices the Markdown leaves open. The original offline atlas
remains identified by its supplied SHA-256 and its historical
independent readback.
[Versioned protocol](../../../../../configs/planar_paths/planar_2r_v1.json) ·
[Historical atlas receipt](../PLANAR_P05/readback.json)

Keep the same mounted `U → Q → X` geometry, branch certificates,
world-frame directions, actuator-effort normalization, and
historical planning box B. Expand the shared certified domain by
retaining B's graph and connectors and extending at the frozen
physical spacing. The P04 winding and shaft-drag model is a separate
dimensionless quasistatic contract. ADR-028 continues to govern the
historical gravity-free wrench API. An executable P04 result needs
its own schema and model decision under that ADR.
[ADR-027](../../../architecture/adr/ADR-027-v4-kinematic-transmission-geometry.md) ·
[ADR-028](../../../architecture/adr/ADR-028-gravity-free-static-wrench.md) ·
[ADR-029](../../../architecture/adr/ADR-029-mounted-output-coordinate.md) ·
[ADR-031](../../../architecture/adr/ADR-031-ompl-planner-geometry-contract.md)

## Run registration and verification

The shared preflight accepts exact admitted paths in
`results/planar_paths/planar_2r_v1/<run_id>/`. The P00 registry
reserves the scopes and protects all predecessor trees. Each run
config binds its run ID and the frozen study protocol. The admission
pins the case registry, task bank, and complete shard inventory.
Before its first write, the runner verifies the stage prerequisites
and binds the resource envelope and metering implementation. Fresh
runs require a clean committed source and unused destination.
Append-only resume authenticates the existing source, inputs and
every completed shard. Independent readback precedes the separate
evidence commit. An admitted run can settle as capped, incomplete,
or numerically unresolved.

P00 verifies the activated record and protocol without creating a
result root or launching a new solver. The first local smoke has a
prospective censorable ceiling and measurement plan. Advance to
larger workloads after qualification of the applicable costs,
storage, independent replay, and retries.
[Budget estimate and ceilings](RESOURCES.md) ·
[Machine-readable resource plan](resource_plan.json)

From the attached worktree with the repository dependencies installed:

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python scripts/check_planar_paths_protocol.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m pytest -q -p no:cacheprovider \
    tests/planar_paths tests/v4/test_v4_production_guard.py
```

These checks exercise the registered study inputs, output custody,
and frozen operation-count rosters. The P00 receipt records which
run IDs remain reserved.

- [Verified P00 protocol receipt](verification/p00_preflight.json)
- [Full regression and replay reconciliation](verification/regression_reconciliation.json)

The P00 protocol and custody gate passed on the committed candidate.
P01 is the first outstanding implementation stage. The P00
verification records the successful checks and the two recovered
inherited regression failures.

## P01 force redistribution results

The P01 package reproduces 18,513 historical atlas pairs. The regular
comparison contains 17,952 pairs and retains the 561 excluded pairs
with their complete statuses. In exact world +Y the four-bar has
higher ray capacity in 4,053 regular pairs. The corresponding counts
are 472 of 5,682 inside B and 3,581 of 12,270 outside B. These are
archived joint-grid comparisons.

The 17 full paired domains agree with the equal-input-area force
polygon integral. For the same cropped B, the independently inverted
four-bar to gearbox input area ratios range from 0.481 to 0.807,
with per-case equalities assessed against those individual targets.
The largest relative difference between the highest quadrature order
and independently inverted rectangle targets is 2.31e−10. The
largest relative discrepancy across the two highest levels and their
targets is 8.76e−7, within the frozen 1e−6 threshold. Regular
force polygon vertices provide a separate geometric cross-check.

The package keeps uniform joint area, Cartesian area counted per
elbow, unique Cartesian bins, and each goal bank as separate measures.
The 64, 128 and 256 Cartesian bins per axis carry the admissible
elbows, state statuses and raw actuator-to-tip maps. The accompanying
figure uses exact +Y on the first sorted case. Its capacity scales
are common across arms and domains. The ratio is centered at one
on a logarithmic scale across the two domains. The best admissible
elbow at each bin defines a pointwise envelope. Route connectivity
will be measured in P03.

- [Run manifest](../../../../../results/planar_paths/planar_2r_v1/p01_static_controls_v1/manifest.json)
- [Independent P01 readback](verification/p01_readback.json)
- [First-case spatial map](verification/p01_spatial_plus_y.png)

Run the independent check with the recorded Python 3.11.15 numerical
environment and one numerical thread. The plan's local 660 aggregate
CPU-second allowance includes supervised generation and independent
readback. The measurements apply to this P01 workload.

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python scripts/check_planar_p01.py
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python scripts/plot_planar_p01.py \
    docs/software/planning/codex/PLANAR_PATHS/verification/p01_spatial_reproduction.png
```

## P02 travel and same-curve force replay

P02 evaluated 78,336 rows across 17 cases, 128 physical tasks, three
origin arms, three evaluating arms, and four route records per
origin. The archived A* and Dijkstra paths and the archived
output-linear reference retain their exact physical sample sequences.
The fourth record is the certified input-linear chord. Replaying
both direct controls and every archived path under all three arms
isolates the transmission contrast on the same physical route.
Each row retains endpoint effort, sampled peak demand, first weakest
point, joint-arc-weighted force statistics, and timed controls.
The additional arc samples preserve the original length operands.
End-to-end arc metrics remain sampled, in the inherited 129-grid,
32-edge-sample `resolution_limited` study.

For the two paired native Dijkstra routes in B, the four-bar's
actuator travel was shorter in 1,085 of 1,088 neutral comparisons
and all 1,088 application comparisons. Its sampled bottleneck force
was greater in 53 neutral and one application comparison. Those
counts describe travel-optimized routes for the frozen tasks.
Among equal-travel alternatives, the sampled bottleneck can vary.
P03 tests optimization for sustained load directly.

The initial P02 package retained 36 terminal comparisons rejected
by a stricter comparator than the one used in the original V4.6
verifier. The successor independently applied the inherited rule
and confirmed that only those verdicts changed. It also retained
every failure from the original audit in the predecessor package.

- [P02 initial package](../../../../../results/planar_paths/planar_2r_v1/p02_travel_replay_v1/manifest.json)
- [P02 corrected package](../../../../../results/planar_paths/planar_2r_v1/p02_travel_replay_v2/manifest.json)
- [Independent P02 readback](verification/p02_readback.json)

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python scripts/check_planar_p02.py
```

## P03 sustained-load smoke

The frozen smoke covered 72 primary cells and 36 same-stencil
sensitivity cells. All primary load-optimal routes reached their
start-point capacity ceiling on the sampled graph. The two
expansion controls tied B in all 36 paired load comparisons.
Load-aware routing improved the sampled bottleneck in 11 of 18
application cells and one of 18 neutral cells per primary domain.
The first review includes the continuous enclosure scope, all
threshold outcomes, and the unresolved exterior edge certificates.

- [P00–P03 first review](P03_REVIEW.md)
- [P03 independent readback](verification/p03_readback.json)

## P04 quasistatic loss and timing

The separate dimensionless loss scenario passed the analytic power,
reverse, rate-limit and timed-allocation controls. The bounded smoke
retains 432 fixed-feed attempts, including the declared sensitivities,
and 144 exact-duration wait/no-wait attempts. Independent readback
reproduced all twelve graph blocks. Three of 72 nominal fixed-feed
comparisons and six of 144 timed comparisons retain unresolved
optimality. Each retained a certified feasible route. The
uncertainty arises in the expanded domain.

[P04 run manifest](../../../../../results/planar_paths/planar_2r_v1/p04_loss_fixtures_v1/manifest.json) ·
[P04 independent readback](verification/p04_readback.json) ·
[P04 regression](verification/p04_regression.json)

## P05 bounded review

The fine spatial and fine timing probes both reached the process-tree
RSS watchdog. The original calibration and deterministic scopes remain
reserved. The bounded review publishes the attempted coverage, both
censors and the verified coarse comparisons for owner review.

[Review packet](P05_REVIEW.md) ·
[Offline HTML readout](../../../../../results/planar_paths/planar_2r_v1/p05_review_v1/index.html)
