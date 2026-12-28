# Study A · 129/32/256 spatial probe

**Budget decision pending. No launch, 0/30 verified spatial rows.** I recommend
one fresh attempt on the same M4 Max with **80 aggregate CPU-hours, 100 elapsed
hours and zero numerical retries**. This proposal also requests a spatial-only
sampled memory policy with a **4 GiB process-tree ceiling and 3.5 GiB stop**.
The existing 2 GiB rule still applies. Approving CPU and time alone leaves
the memory gate closed.

[Admission draft](admission.draft.json) · [Host hold](hold.json) ·
[Calculation](worksheet.py) · [Verified v6 evidence](../timing_v6/REVIEW.md)

## What the budget buys

One physical task, `span_j1_175_j2_175/application/application_000`, on the
same mounted U → Q → X geometry. Use 129 grid points per axis, 32 samples
per edge and the 256-tick reference of the proposed 128/256/512 ladder.
The deadline remains 1.5 times straight joint distance divided by 0.10,
or 9.293210426824375 s. Preserve the model, rank tests, tolerances and
all adverse or unresolved outcomes.

The four-bar, span-matched gearbox and identity arm each use historical B
and full paired routes. Each pair has travel, load, fixed-feed loss and two
timed losses, with and without waits. That makes **18 primary + 12 timed**
keys. Replay must rebuild the graph, repeat the solves and generate its own
proofs. The sealed reader verifies both sets. No phase inherits numerical
results or caches from v6 or another phase.

| Phase | v6 aggregate CPU h | v6 elapsed h | Proposed CPU h | Proposed elapsed h |
| --- | ---: | ---: | ---: | ---: |
| Generation | 14.008 | 13.890 | 26 | 32 |
| Independent replay | 13.994 | 13.827 | 26 | 32 |
| Sealed numerical readback | 15.555 | 15.501 | 26 | 32 |
| Handoffs and required offline check | 0.022 | 0.023 | 2 | 4 |
| **Total** | **43.579** | **43.240** | **80** | **100** |

Each numerical phase has 90,000 worker CPU seconds, 3,000 for supervision
and 600 for termination. Keep the last 12 elapsed seconds for shutdown.
Charge the whole process tree including starts and exits, reconcile after
reaping, and count each charge once. The two writer reservations total
187,200 CPU seconds. Their recovery ledger allows exactly two starts
combined, one per writer. The sealed reader gets a separate single start.
No borrowing between phases. Include handoff delays, any authorized
geometry-only identity preparation and offline validation in the total.
The clock runs through final verification. An interruption spends the start.

## What changes from v6

[Timing measurements](../timing_v6/verification/generation-measurements.json),
[replay](../timing_v6/verification/independent_replay-measurements.json),
[monitor](../timing_v6/verification/terminal-status.json) and
[offline settlement](../timing_v6/verification/offline-accounting.json)
supply the phase costs above. Inner meter charges overlap the outer totals.
The [earlier spatial attempt](../../../../../../results/planar_paths/planar_2r_v1/p05_probe_spatial_fine_v1/resource.jsonl)
used **64 ticks** and stopped on RSS at 604.674 CPU seconds and 600.113
elapsed seconds. Its 96.398 s of loss work is a lower bound. We transfer
only the four completed setup stages, 500.473 CPU seconds per writer.
The old numerical implementation and runtime differ.

| Conditional work | v6 timing | Proposed spatial |
| --- | ---: | ---: |
| Nodes after attachments | 22,203 | 88,211 |
| Directed edges | 159,456 | 636,592 |
| Edge-duration pairs | 81,641,472 | 162,967,552 |
| Unpruned full-domain moves per pass | 20,941,037,568 | 20,941,330,432 |
| Padded proof requests per full-domain pass | 22,206,742,528 | 23,467,385,280 |

A fourfold increase in edges nearly cancels the reduction in possible
departure-duration pairs. Shorter horizons still change pruning, reachability,
cache misses, label storage and proof padding. These scenarios transfer one
measured task. They give no confidence interval or guaranteed completion time.

| Producer passes per writer | Dynamic cost factor | Generation worker h | Replay worker h | Reader worker h | Aggregate CPU h | Elapsed h |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 as in v6 | 1.00 | 14.83 | 14.80 | 16.84 | 46.89 | 46.53 |
| 24 | 1.00 | 16.70 | 16.69 | 16.84 | 50.69 | 50.29 |
| 24 | 1.25 | 20.70 | 20.67 | 20.88 | 62.82 | 62.32 |
| 24 | 1.50 | 24.69 | 24.65 | 24.93 | 74.96 | 74.36 |
| 24 | 2.00 | 32.69 | 32.62 | 33.02 | 99.22 | 98.43 |

**Readback sets the tightest limit.** At 1.5×, the 25-hour worker cap
leaves about four minutes of reader CPU. At 2×, generation alone would
exceed its cap. The last line shows uncapped demand. Stop at the first
limit even when the aggregate total has room.

### How the scenarios were calculated

- Each writer has 12 terminal search counters. The 16 v6 passes include
  four optimistic passes. For 24 passes, assign the same cost once more to
  each of the other eight keys. Both proof sets already include two passes
  per key. Count each proof once per input.
- Scale search CPU by the ratio of domain edges times H(H+1)/2. Use
  66,048 historical B edges plus at most 16 attachment edges as a proxy
  for B. Scale proof CPU excluding setup by the ratio of padded requests.
  Apply the dynamic factor only to these search and proof costs.
- Scale proof setup and the remaining worker costs by the full edge ratio.
  Estimate reader work from both writer proof sets plus its own residual
  of 342.508 CPU seconds scaled by that ratio. Transfer each phase’s
  measured aggregate-to-worker and elapsed-to-worker ratios. Add 78.768
  CPU seconds and 82.587 elapsed seconds for the v6 handoff and offline
  check. Real preparation, contention, sleep and I/O can take longer.
- For the hard work limits, allow the full graph for both domains. With
  T = H(H+1)/2, at most (2E + min(E, N−1))T producer requests cover two
  passes and traceback. A proof with 2,048-cell blocks uses 9,946 full
  64-edge tiles of stride 32 and a 48-edge tail of stride 42. Round each
  arrival up to its stride, capped at H. Count both proof passes cold and
  N hold preparations per slot. Allow 2(ET + NH) relaxations per solver
  or proof. The draft reserves 12 slots per writer and 24 reader proofs.
  Setup, controls, scans, witnesses and publication remain CPU-metered.

## Memory decision

The [conditional memory calculation](../qualification_04/P05A_4_SPATIAL_DECISION.md)
puts known simultaneous allocations at 1,674,998,855 bytes during readback.
That leaves just **194.6 MiB** to the current 1,792 MiB stop for the
interpreter, libraries, heap, children, serialization and other live costs.
The earlier 64-tick attempt reached 1,795.66 MiB as a sum of high-water
marks. The newer v6 sampled tree peaked at 1,132.97 MiB and the larger
writer high-water sum reached 1,165.31 MiB. These instruments measure
different quantities.

Adding the change in modeled components from v6 to its sampled peak gives
a **2,221 MiB stress illustration**. The peaks can occur at different stages.
There is no proven upper bound. The requested 3,584 MiB stop leaves
1,363 MiB above this illustration, with another 512 MiB for detection and
teardown on the 36 GiB host. **Sampling can miss brief peaks and children.**
The reserve cannot guarantee containment. If the owner requires continuous
enforcement, keep the probe held for independently verified deployment
bounds or an enforceable tree limit.

The proposed policy is confined to this spatial attempt. Use one numerical
worker and one thread. Keep the independent driver outside the worker.
Target 200 ms samples. Use the larger interval from monotonic and civil
clocks. Flag gaps over 2 s, charge the entire interval once, and stop above
5 s singly or above 10 s flagged per phase. The v6 maximum was 0.4842 s in
745,049 samples. Stop on the early RSS threshold, monitor loss, unaccounted
children, custody failure or exhausted allowance. Retain partial records.

Use 128 MiB retained, 128 MiB temporary and 256 MiB combined archive limits.
The v6 observed peaks were 1,434,455, 1,473,087 and 2,902,644 bytes respectively.
Preserve separate frame, authority and log limits in the draft. Keep the
checkout, environment, original archive and private owner-only custody on
durable storage outside temporary directories. No keys in Git.

## Admission sequence after explicit approval

The [read-only host check](hold.json) matched 16 baseline inputs and all 36
predecessor locks. It confirmed four outstanding gates. The draft has no
owner signature, active clock, source or deployment claim. It cannot be
used as an executable configuration.

1. **Whole-process bounds.** The current static path requires reviewed
   residual and growth bounds. The timing monitor accepts timing identities
   only. To use the proposed alternative, obtain explicit spatial-only
   approval of the changed memory limit and sampling risk. Implement that
   scope in the registry checks, worker, supervisor and independent reader.
   Keep prior contracts and their thresholds intact. Qualify the new path
   on disposable data, including overrun, interruption, zero restart, sealed
   readback, accounting and gap handling. Require clean software gates.
2. **Clock adoption.** Commit the 256-tick choice for this case alone.
   On the committed executable source, verify the actual graph arrays,
   pinned task, model, edge masks, dimensions and host. Reject differences
   before solving. The historical manifest hash identifies the old evidence.
   A fresh spatial graph digest is still required.
3. **Phase allowances.** Bind both work contracts, reader limits, one-shot
   ledger, monitor, archive volume and exact Python, numerical runtime,
   source and deployment fingerprints. Match the target M4 Max, Python
   3.11.15, NumPy 2.4.6, SciPy 1.17.1 and threadpoolctl 3.6.0. Record all
   limits prospectively, including the no-retry rule.
4. **Registered admission.** Pin the owner decision, source, clock, work,
   memory and qualification receipts in a separate admission commit.
   Recheck the clean branch, locks, fresh exact root, private custody and
   live admission before issuing a single claim. Reject any remaining
   blocker. Never reuse a timing authority or open a spent root.

Credit requires all four shards, identical science digests, both fresh
proof sets, settled phase charges, sealed numerical readback and a required
offline check returning verified with 30 distinct rows. Preserve any
failure or censor. Calibration, the deterministic matrix and later work
remain reserved. Human review is pending.

## Reproduce the review

From the repository root with the pinned Git history available, use
Python 3.11 with assertions enabled. The worksheet uses only Git and the
standard library. The host check also needs the project environment on the
target Mac and a clean proposal checkout on the review branch.

```sh
D=docs/software/planning/codex/PLANAR_P05A
(cd "$D/timing_v6/verification" && shasum -a 256 -c SHA256SUMS && python3 -IB procedures/reconcile.py.txt)
python3 -IB "$D/spatial_v1/worksheet.py"
export MPLBACKEND=Agg OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1
python3 -IB "$D/spatial_v1/check_hold.py"
```

The receipt pins the clean worksheet commit. The final packet commit will
show its own revision. A successful host check requires a **held** decision.
Public reconciliation rechecks the archived bytes. The original temporary
v6 key and execution archive are no longer available at their bound paths.
The private backup cannot recreate their path and inode bindings. The
successful original offline verification remains recorded. No new private
authentication or numerical rerun was performed.
