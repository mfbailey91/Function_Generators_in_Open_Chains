# Study A · 129/32/256 spatial diagnostic

**30/30 distinct rows verified on one frozen physical task.** Generation
and independent replay gave the same scientific digest. The sealed reader
checked both sets of 12 fresh timing proofs. The required offline check
returned `verified` and exited 0 on 2026-12-28 at 19:32:12 UTC. One
numerical launch, zero retries. Human review is pending.

[Six result groups](verification/summary.json) · [Offline result](verification/terminal-cli-required-check.json) ·
[Archive](verification/archive/manifest.json) · [Cost ledger](verification/offline-accounting.json) ·
[Software checks](verification/software/NOTES.md) · [Launch record](EXECUTION.md)

## What changed on this task

The **identity arm** used the least actuator travel. The **span-matched
gearbox** sustained the largest load and had the lowest fixed-feed and
timed losses. The four-bar fell between them on each objective. Each
column optimizes its own route. For example, the four-bar attained its
minimum travel at 1.089151. Its maximum-capacity route used 1.107757
units of travel. The extrema cannot be assumed to occur simultaneously.

| Arm | Domain | Travel ↓ | Capacity ↑ | Fixed loss ↓ | Timed with waits ↓ | Timed without waits ↓ | Wait ticks used |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Four-bar | Historical B | 1.089151 | 0.713570 | 0.993036 | 0.848762 | 0.849255 | 38 |
| Four-bar | Full paired | 1.089151 | 0.713570 | 0.993036 | 0.576456 | 0.576456 | 0 |
| Span-matched gearbox | Historical B | 1.435772 | 1.043285 | 0.500338 | 0.484318 | 0.484341 | 8 |
| Span-matched gearbox | Full paired | 1.435772 | 1.043285 | 0.500338 | 0.385751 | 0.385751 | 0 |
| Identity on shared Q | Historical B | 0.714128 | 0.518912 | 1.935744 | 1.480543 | 1.481765 | 48 |
| Identity on shared Q | Full paired | 0.714128 | 0.518912 | 1.935744 | 0.964020 | 0.964020 | 0 |

**Route choice mattered more than waiting.** With waits allowed, the
move from historical B to the full paired domain reduced timed loss by
32.08% for the four-bar, 20.35% for the gearbox and 34.89% for identity.
Within B, allowing waits reduced loss by 0.0581%, 0.0046% and 0.0825%,
respectively. On the full paired domain, the wait-enabled routes used
zero wait ticks and each optimum equaled the no-wait value.

The mounted U → Q → X task was
`span_j1_175_j2_175/application/application_000`, direction (0, 1).
All arms shared the physical endpoints and the model's normalized rate
and effort limits. The grid used 129 points per axis and 32 edge samples.
The attached graph had 88,211 nodes and 636,592 directed edges, including
66,064 in B. Fixed-feed routes took 7.141283 s. Both timed policies used
the same 9.293210426824375 s deadline over 256 ticks. Travel, sampled
static capacity and quasistatic losses are model objectives.

### Limits on interpretation

All 18 primary rows and 12 timed rows succeeded. Each timed result was a
certified optimum on this discrete graph and clock. The separate four-bar
straight-line control `direct_output_linear` remained `unresolved_branch`
in both domains. Its numerical loss cannot establish feasibility. On
the full domain, the fixed-feed edge checks retained 9,448 unresolved
branch classifications for the four-bar and 4,732 for the gearbox.
The certified and optimistic fixed-feed objective values agreed to the
displayed precision. See the [primary records](verification/archive/batches/generation/primary.json)
and [timed witnesses](verification/archive/batches/generation/timed.json).

Relative to [v6](../timing_v6/REVIEW.md), travel changed by less than
1% and the load rankings persisted. Full-domain timed loss with waits
**increased** by 43.16% for the four-bar, 6.22% for the gearbox and
74.63% for identity. Both the grid and clock changed, from 65/32/512 to
129/32/256. The difference cannot isolate a spatial effect or establish
convergence. Replay, controls and grid cells add no independent tasks.
The population, hardware and continuous-limit questions remain open.
Calibration and deterministic runs remain reserved.

## Resource settlement

| Phase | CPU h | Elapsed h | CPU / elapsed cap h | Peak sampled MiB | Longest sample interval s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Generation | 3.4523 | 3.4150 | 26 / 32 | 2,438.20 | 0.5720 |
| Independent replay | 3.4319 | 3.3846 | 26 / 32 | 2,496.20 | 0.3075 |
| Sealed readback | 4.3835 | 4.3622 | 26 / 32 | 2,439.20 | 0.2161 |
| Preparation, handoffs and offline checks | 0.1546 | 0.4915 | 2 / 4 | — | — |
| **Total** | **11.4223** | **11.6532** | **80 / 100** | **2,496.20** | **0.5720** |

The full cost was 41,120.133974 CPU-seconds and 41,951.378495 elapsed
seconds from geometry preparation through offline settlement. Totals use
unrounded counters. The coordinator charged 38 microseconds beyond the
three phase charges. The 556.423463 CPU-seconds outside the coordinator
already include 491.823680 administrative CPU-seconds, including geometry.
The offline procedure itself took 67.126 s elapsed. The original seven
archive members total 2,065,230 bytes.

The numerical monitor took 193,509 samples with no flagged gaps. Its
2.438 GiB peak exceeded the previous timing run's 2 GiB ceiling. The
spatial-only stop was 3.5 GiB, below the approved 4 GiB ceiling. Sampling
can miss brief peaks. These readings provide no continuous upper bound.
[Terminal observations](verification/terminal-status.json) ·
[Authenticated receipt export](verification/export-receipts.json) ·
[Phase receipts](verification/terminal-authority-receipts.json)

### Why the work cost less than projected

The [budget worksheet](REVIEW.md) projected 46.89 aggregate CPU-hours
for 16 producer passes with v6 costs scaled by the graph and horizon.
Actual aggregate CPU was 75.64% lower. The model captured the increase
in setup cost, but potential moves substantially overstated the work
that reached the search and proof routines.

| Generation measurement | v6 | Study A |
| --- | ---: | ---: |
| Cold lattice CPU s | 106.02 | 423.75 |
| Completed producer passes | 16 | 16 |
| Attempted search relaxations | 74,827,114,709 | 12,231,009,317 |
| Search CPU s | 21,695.49 | 3,547.61 |
| Evaluated proof cells | 120,604,386,746 | 26,772,433,429 |
| Proof CPU s including setup | 27,710.23 | 6,578.58 |
| Minimum optimistic hops | 35 | 70 |
| Structurally eligible full-domain timing edges | 159,456 | 309,546 |

The full graph grew about fourfold, but the eligible timing edge count
grew only 1.94-fold. Minimum hops doubled while the tick count halved.
Measured search relaxations fell 83.65% and proof evaluations fell 77.80%.
The producer counts use one terminal event per key. Proof CPU includes
setup. These are nested measurements within the phase totals. The
[comparison](verification/comparison.json) includes both writers and
the matched task identities. This single observation does not qualify
a campaign-wide cost multiplier.

## Verify the published evidence

The [execution record](EXECUTION.md) identifies the qualified Mac,
source, admission and clock. Execution stayed at `4a2b3d6e` while
reporting used a separate checkout. Both writers produced
`d8659e6ec53e259c96465c52178cd1ddd6a84d057eb89ab79cf71af17e53f1c7`.
The [graph identity](../admissions/p05a_probe_spatial_v1_geometry.json)
matches both writers. The [admission](verification/registration-S.json)
lists all eight registration hashes.

From the repository root, use Python 3.11 with assertions enabled.

```sh
set -e
D=docs/software/planning/codex/PLANAR_P05A
(cd "$D/timing_v6/verification" && shasum -a 256 -c SHA256SUMS && python3 -IB procedures/reconcile.py.txt)
cd "$D/spatial_v1/verification"
shasum -a 256 -c SHA256SUMS
python3 -IB procedures/reconcile.py.txt
python3 -IB procedures/compare.py.txt | cmp - comparison.json
```

The public checks compare the archived bytes, journal, charges, proof
keys, work counts, objective rows and digests. The independent numerical
replay, sealed readback and authenticated offline verification ran on
the original host. Private credentials remain outside Git. The only
authorized start has been spent. Do not launch or retry this identity.
