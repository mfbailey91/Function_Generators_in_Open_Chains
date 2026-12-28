# P05A v6 · 65/32/512 timing diagnostic

**30 of 30 distinct rows verified on one physical task.** The generation
and independent replay produced matching science digests. One sealed
numerical reader checked both phases. The required offline check
returned `state=verified`, `verified_unique_rows=30` and **exit 0**.
The run used its single start and zero numerical retries.

[Six-group data](verification/summary.json) ·
[Required offline result](verification/terminal-cli-required-check.json) ·
[Phase receipts](verification/terminal-authority-receipts.json) ·
[Public checks](#how-to-check-the-evidence)

## What changed on this task

On both domains, the identity arm required the least actuator travel.
The span-matched gearbox had the largest sustained load capacity and
the smallest modeled loss for each tested timing policy. The four-bar
used less travel than the gearbox and carried less load. Those comparisons
use the same start, goal and force direction for each arm.

**Expanding the route domain mattered more than allowing waits.** With
waits available, moving from historical B to the full paired domain
reduced timed loss by 42.88% for the four-bar, 22.55% for the gearbox
and 50.55% for identity. Within the full paired domain the four-bar and
gearbox attained identical values with and without waits. Identity used
61 wait ticks and its loss fell from 0.552064 to 0.552039.

| Arm | Domain | Travel ↓ | Capacity ↑ | Fixed-feed loss ↓ | Timed loss with waits ↓ | Timed loss without waits ↓ | Wait ticks used |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Four-bar | Historical B | 1.079510 | 0.713570 | 0.990108 | 0.704959 | 0.708751 | 253 |
| Four-bar | Full paired | 1.079510 | 0.713570 | 0.990108 | 0.402676 | 0.402676 | 0 |
| Span-matched gearbox | Historical B | 1.423399 | 1.043285 | 0.500335 | 0.468906 | 0.468928 | 16 |
| Span-matched gearbox | Full paired | 1.423399 | 1.043285 | 0.500335 | 0.363170 | 0.363170 | 0 |
| Identity on shared Q | Historical B | 0.707974 | 0.518912 | 1.936225 | 1.116395 | 1.124540 | 291 |
| Identity on shared Q | Full paired | 0.707974 | 0.518912 | 1.936225 | 0.552039 | 0.552064 | 61 |

Each of the five objective columns reports a separate optimization.
Travel and load can use different routes. Capacity is the sampled static
load objective. Loss uses the registered normalized quasistatic model.
The fixed-feed routes took 7.079740 s. Both timed policies use the full
9.293210426824375 s deadline. Wait ticks describe the selected
wait-enabled route. They add no rows to the denominator.

**Limits on interpretation.** All 18 primary and 12 timed objectives
reported success. All 12 timed rows report certified exact-horizon
optima on the discrete graph. The separate straight-line
`direct_output_linear` control for the four-bar remains
`unresolved_branch` in both domains. Its modeled loss does not establish
feasibility. Replay, readback, controls, grid cells and the disposable
rehearsal provide no additional independent observations. This diagnostic
establishes neither continuous convergence nor a population or hardware
result.

## Physical and execution identities

| Item | Value |
| --- | --- |
| Run | `p05a_probe_timing_v6` |
| Frozen task | `span_j1_175_j2_175/application/application_000` |
| Mounted geometry | U → Q → X, direction (0, 1), 65 points per axis, 32 samples per edge, 512 ticks |
| Graph | 22,203 nodes, 159,456 directed edges, 16,656 eligible in historical B |
| Source S | [`5a352b743e416395c49eaa26281c898f6519ed63`](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/5a352b743e416395c49eaa26281c898f6519ed63) |
| Admission A | [`2c1bb4ff26ac592c56771810f07757dc034bff7e`](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/commit/2c1bb4ff26ac592c56771810f07757dc034bff7e) |
| Host | Apple M4 Max, Python 3.11.15, NumPy 2.4.6, SciPy 1.17.1, threadpoolctl 3.6.0, one numerical thread |
| Start | 2026-12-21 23:27:42.976700 UTC, PID 938 |
| Coordinator completion | 2026-12-23 18:40:45.723 UTC, from start plus recorded elapsed |
| Offline completion | 2026-12-23 18:42:08.309730 UTC |
| Both science digests | `02fbcf7e03d0e770a4e5869f992db4c405c86d82d8b4d99c68be6981b1a6eb4c` |
| Final manifest SHA-256 | `e8d2551ce79842bb34ca93cceb6b985c2e3e482d3786a97b88f4814b42fcff49` |

[Authorization and limits](../admissions/p05a_probe_timing_v6_authorization.json) ·
[Clock](../admissions/p05a_probe_timing_v6_clock.json) ·
[Preflight](verification/preflight-A.json) ·
[Start](verification/launch.json) ·
[Seal](verification/archive/manifest.json)

## Measured resources

**43.5791 CPU-hours of 64 and 43.2404 elapsed hours of 80** through
offline verification. The enclosing CPU column includes worker and
supervision. Each authenticated inner debit overlaps that interval.

| Phase | Enclosing CPU s | Worker CPU s | Supervision CPU s | Elapsed s | Inner debit µs | Peak tree MiB | Longest interval s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Generation | 50,429.181855 | 49,930.549918 | 498.631937 | 50,003.265046 | 50,269,094,983 | 1,120.83 | 0.484158 |
| Independent replay | 50,378.175708 | 49,738.510467 | 639.665241 | 49,776.579117 | 50,215,260,101 | 1,132.97 | 0.343733 |
| Sealed readback | 55,998.568351 | 55,786.274620 | 212.293731 | 55,802.901843 | 55,860,885,164 | 1,121.19 | 0.347808 |
| Online total | 156,805.926022 | | | 155,582.746043 | | | |
| Handoff and offline | 78.768136 | | | 82.587024 | | | |
| Recorded lifecycle | **156,884.694158** | | | **155,665.333067** | | | |

Online totals include the final coordinator bookkeeping. The elapsed
handoff includes the wait for the next watcher observation. The offline
process itself ran for 52.926122 s. The CPU receipt includes 26.350564 s
of launcher, watcher and transition checks. Interactive host maintenance
and subsequent report preparation are outside this meter. No inner debit
is added a second time.

Cold lattice construction used 106.022 CPU s in generation and 106.783 s
in replay. Direction bounds used 19.783 and 20.313 s, and exact
attachments used about 0.869 s each. The fixed and timed loss stage
used 21,748.595 and 21,490.928 s. The 12 proof events per writer
recorded 27,710.235 and 27,733.532 CPU s in total. Both writers built
the lattice independently. These measurements cover one task and
support no general reuse factor or full-campaign projection.

Across 745,049 tree samples the monitor flagged **zero** intervals
over 2 s. Neither the 5 s individual nor 10 s cumulative phase limit
was reached. The peak sampled tree RSS was 1,188,003,840 bytes.
The writer meter also compares its own samples with the sum of separate
parent and worker high-water marks. Its largest value was 1,221,918,720
bytes (1,165.31 MiB). Both were below the 1,792 MiB early stop.
**Sampling can miss transient peaks and short-lived children.** The
2,048 MiB ceiling remains an operating limit without a continuous
memory guarantee. Peak recorded retained, temporary and combined storage
were 1,434,455, 1,473,087 and 2,902,644 bytes.

[Terminal monitor](verification/terminal-status.json) ·
[Minute observations](verification/monitor-observations.jsonl.gz) ·
[Generation measurements](verification/generation-measurements.json) ·
[Replay measurements](verification/independent_replay-measurements.json) ·
[Offline accounting](verification/offline-accounting.json)

## Qualification and incidents

The five corrections separate sampling from reporting, separate CPU from
elapsed limits, settle final direct worker and supervisor costs after
reaping, bind all three exact charges, and correct the v5 launch label.
The registered jitter policy applies only to v6. The v5 censor, charges,
shards and historical thresholds remain unchanged.

At A, 427 focused cases passed directly. Of 3,341 regression cases, 3,340
passed directly and the inherited V4.7 case passed with six pinned
archival inputs. There were zero skips. The 56 external controls and
72 sampler controls passed at S. The 5/4/16 rehearsal verified 30
disposable rows and correctly flagged three long replay intervals.
[Qualification notes](verification/software/NOTES.md) retain the initial
failed rehearsal, concurrent test failures, unchanged isolated reruns
and OMPL shutdown warnings. [Gate receipts](verification/launch-checks.json)
keep those outcomes separate from the full-size run.

During readback, an isolated status query failed importing threadpoolctl.
The temporary environment had lost its configuration and package files.
The original reader and watcher continued. The base interpreter
regenerated the environment configuration, and 1,035 missing files
were restored from cached wheels with matching installation hashes.
The old SciPy installer URL metadata remains absent. The
[deployment and execution fingerprints](verification/runtime-recovery/attest.json)
matched admission before offline verification.
[Recovery details](verification/runtime-recovery/recovery.json)

All five predecessor settlements authenticated before launch. During
readback the original v1 and v2 temporary authority and archive directories
were found empty. The cause is unknown. Their historical signed checks
cannot be repeated from those locations. The [v1](../admissions/p05a_probe_timing_v2_predecessor.json)
and [v2](../admissions/p05a_probe_timing_v3_predecessor.json) charge records
remain pinned and the [v2 public archive](../timing_successor/verification/partial_archive)
matches its journal and ledger hashes. No authority was reconstructed.
The v3–v5 records authenticated individually again. Closed v3–v6
records were backed up privately on the original Mac. Copies cannot
replace the original path and inode bindings. The v6 offline verifier
used the original v6 authority and archive.

## How to check the evidence

The public packet includes all seven original archive members, two
writer measurement journals, all three receipts, both offline outputs
and the launch and gate records. From this directory, use Python 3.11
with assertions enabled. These commands read files only.

```sh
cd verification
shasum -a 256 -c SHA256SUMS
python3 -I -B procedures/reconcile.py.txt
```

The public comparison recomputes both science digests, checks the
manifest, ledger, writer measurements, charges and proof keys, and
rebuilds the 30-row denominator. Private host authentication and the
underlying numerical calculations are outside this public comparison.
[Archive inventory](verification/terminal-archive-inventory.json) ·
[Verified receipt export](verification/export-receipts.json) ·
[Independent offline capture](verification/terminal-offline-evidence.json.gz)

For the original host check, use the unmodified execution checkout at A
and the original owner-only custody folder while both remain available.
The [bounded handoff](verification/procedures/run-bounded-offline.py.txt)
resolved the folder via `job_path` and invoked the
[isolated CLI](verification/procedures/run-offline-cli.py.txt) with
`--require-verified`. The equivalent nonnumerical invocation follows.
Keep keys outside the checkout and never start a worker to inspect a run.

```sh
cd /private/tmp/p05a-v6.2b5WpfLw/work
export MPLBACKEND=Agg OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export VECLIB_MAXIMUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1
/tmp/p05a-timing-qualified-venv/bin/python -I -B -c '
from pathlib import Path
import runpy, sys
root = Path.cwd()
sys.path[:0] = [str(root / "src"), str(root / "scripts")]
from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import job_path
run = "p05a_probe_timing_v6"
folder = job_path(run)
sys.argv = ["check_planar_p05a_timing_evidence.py", "--run-id", run,
            "--authority", str(folder / "authority.json"),
            "--key-file", str(folder / "key"), "--require-verified"]
runpy.run_path("scripts/check_planar_p05a_timing_evidence.py", run_name="__main__")
'
```

The spatial probe, calibration (0/2,880), deterministic matrix
(0/39,168) and later studies remain reserved. Owner review is pending.
