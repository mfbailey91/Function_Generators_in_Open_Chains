# P05A v4 timing review

**The single full-size attempt settled as `censored` with 0 of 30 verified rows.** Offline verification reported `incomplete`. Zero numerical retries were authorized or used.

## Identities and execution

| Item | Recorded value |
| --- | --- |
| Source | `80ee79a9445f398b816cc7a013eb941553bae1e9` |
| Admission | `f449f27e061a93c9cca5c3406df31a441c50038f` |
| Driver observer repair | `f3c40e1a726560fa227dfb0e424777854f2966e3` |
| Run | `p05a_probe_timing_v4` |
| Start | 2026-12-19T18:32:26.035991+00:00 · coordinator PID 52468 |
| Setting | 65 grid points per axis, 32 edge samples, 512 ticks |
| Frozen physical task | `span_j1_175_j2_175/application/application_000` · deadline 9.2932104268 s |
| Total metered by the coordinator | 18,156.796251 aggregate CPU seconds · 18,019.947010 elapsed seconds |
| Largest sampled RSS and sample gap | 1,166,999,552 bytes · 0.302767 seconds |
| Verified unique rows | 0/30 |
| Required offline command exit | 1 |

| Phase | Aggregate CPU seconds | Wall seconds | Peak sampled RSS bytes | Outer driver exit |
| --- | ---: | ---: | ---: | ---: |
| generation | 18,156.796153 | 18,019.946946 | 1,166,999,552 | 1 |

The inner phase charges and enclosing coordinator times overlap. Peak
RSS is sampled. The owner-authorized caps are 64,800 aggregate CPU
seconds and 86,400 wall seconds, with zero numerical retries.

- generation · `interrupted` · 18,116.816865 metered CPU seconds.
- independent_replay · ProductionResumeError: P05A phase has no authenticated reservation.
- verify · ProductionResumeError: P05A has no sealed verification reservation.

[Authenticated status](verification/terminal-status.json) ·
[Phase receipts](verification/terminal-authority-receipts.json) ·
[Archive inventory](verification/terminal-archive-inventory.json) ·
[Offline verification](verification/terminal-cli-required-check.json)

## Stopping evidence

The coordinator recorded `TimeoutError: worker_cpu`.

Last available worker telemetry follows.

```json
{
  "arm_id": "identity_on_shared_q",
  "attempted_relaxations": 3144786125,
  "diagnostic_phase": "generation",
  "domain": "full_paired",
  "evaluated_cells": 3148484261,
  "monotonic": 774497.317311208,
  "pid": 52916,
  "policy": "with_waits",
  "stage": "certified",
  "tick": 191,
  "worker_cpu_seconds": 17991.390876
}
```

The terminal archive inventory has 0 published shards. The accompanying inventory preserves the exact on-disk files and their hashes.

## Observed timing work

The enclosing coordinator enforced the 18,000-second worker cap. Its sampled
worker counter reached 18,000.169921 seconds before teardown. The inner
attempt journal records `interrupted` because termination occurred before
worker publication. The outer disposition is `censored` with stop code
`worker_cpu`. Peak sampled memory stayed below the registered stop, and all
86,601 process-tree samples were collected with a maximum gap of 0.302767
seconds.

The first watcher observation of each arm, domain and policy is shown below.
These cumulative readings come from the once-per-minute watcher and
establish which passes were reached. Scientific credit requires the
complete authenticated output roster.

| Arm | Domain | Policy | Elapsed seconds | Aggregate CPU seconds |
| --- | --- | --- | ---: | ---: |
| `fourbar` | `historical_b` | `with_waits` | 301.8 | 306.5 |
| `fourbar` | `historical_b` | `no_waits` | 724.0 | 732.7 |
| `fourbar` | `full_paired` | `with_waits` | 1,086.3 | 1,097.3 |
| `fourbar` | `full_paired` | `no_waits` | 5,189.5 | 5,229.0 |
| `span_matched_gearbox` | `historical_b` | `with_waits` | 9,292.5 | 9,360.6 |
| `span_matched_gearbox` | `historical_b` | `no_waits` | 9,594.9 | 9,664.9 |
| `span_matched_gearbox` | `full_paired` | `with_waits` | 9,896.1 | 9,968.1 |
| `span_matched_gearbox` | `full_paired` | `no_waits` | 13,217.8 | 13,321.4 |
| `identity_on_shared_q` | `historical_b` | `with_waits` | 16,415.8 | 16,541.9 |
| `identity_on_shared_q` | `historical_b` | `no_waits` | 16,778.1 | 16,906.4 |
| `identity_on_shared_q` | `full_paired` | `with_waits` | 17,139.5 | 17,270.2 |

The observer never saw identity full paired no-waits begin. The repaired
driver maintained supervision from graph setup through the CPU stop.

## Reproduction and scope

The exact checkout passed 249 focused, 56 external, and 67 committed
admission tests. The full regression reconciled 3,163 cases. One V4.7
fixture needed six checksum-verified archival inputs. The focused
driver test initially could not send SIGKILL in the restricted process
environment. The same test passed with native process access. The
separate reduced software rehearsal verified 30 rows and is distinct
from this scientific archive.

The preflight authenticated all 36 predecessor locks and the prior v1
through v3 settlements. The driver repair comparison reproduced the
old worker-snapshot failure on v3 and passed using the repaired independent
driver. The prior attempts, original archives and their host authorities
remain in custody.

The offline gate below reads the original archive on the host from the
exact admission checkout. Set `P05A_PYTHON` to the qualified interpreter
and `P05A_CUSTODY` to the original v4 authority folder. This run is
expected to return exit 1 with `state=incomplete`.

```sh
"$P05A_PYTHON" -I -B -c '
import runpy
import sys
from pathlib import Path
repo = Path.cwd()
sys.path[:0] = [str(repo / "src"), str(repo / "scripts")]
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
' scripts/check_planar_p05a_timing_evidence.py --run-id p05a_probe_timing_v4 \
  --authority "$P05A_CUSTODY/authority.json" --key-file "$P05A_CUSTODY/key" \
  --require-verified
```

The first unmet gate remains verified timing generation, independent
replay, and sealed readback for the frozen task. The spatial diagnostic,
calibration, and deterministic execution remain reserved.
The failed generation prefix supplies a measured cost for the work it
reached. A complete timing budget requires measurements of the remaining
work, replay, and readback. Owner
review remains pending on
[draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35).

[Software gates](verification/launch-checks.json) ·
[Admission readiness](verification/preflight-A.json) ·
[Disposable heartbeat comparison](verification/heartbeat-reproduced.json) ·
[Evidence checksums](verification/SHA256SUMS)
