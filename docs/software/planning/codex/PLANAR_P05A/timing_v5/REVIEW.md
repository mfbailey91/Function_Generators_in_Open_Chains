# P05A v5 timing review

**The single full-size attempt was censored during independent replay with 0 of 30 rows verified.** Generation completed and published both shards. Replay published zero shards, and the sealed numerical reader had zero starts. The required offline check returned `incomplete`. Zero numerical retries were used.

## Identities and execution

| Item | Recorded value |
| --- | --- |
| Source | `072e549f9a88a2eb75038c50b8a26350d3c9f9f2` |
| Admission | `236e76badcb8cc2d2e41a5fdab44beec85c29c9a` |
| Driver observer repair | `f3c40e1a726560fa227dfb0e424777854f2966e3` |
| Run | `p05a_probe_timing_v5` |
| Start | 2026-12-20T03:15:35.878125+00:00 · coordinator PID 47721 |
| Coordinator stop | 2026-12-21T07:03:10.700115+00:00 · independent replay |
| Setting | 65 grid points per axis, 32 edge samples, 512 ticks |
| Frozen physical task | `span_j1_175_j2_175/application/application_000` · deadline 9.2932104268 s |
| Total metered by the coordinator | 100,713.959768 aggregate CPU seconds · 100,054.821990 elapsed seconds |
| Largest sampled RSS and sample gap | 1,147,797,504 bytes · 2.535593 seconds |
| Verified unique rows | 0/30 |
| Offline verification | 14.522410 CPU seconds · 19.609818 wall seconds |
| Lifecycle total including offline | 100,728.482178 CPU seconds · 100,125.839079 elapsed seconds |
| Required offline command exit | 1 |

| Phase | Aggregate CPU seconds | Wall seconds | Peak sampled RSS bytes | Outer driver exit |
| --- | ---: | ---: | ---: | ---: |
| generation | 51,591.839316 | 51,498.392347 | 1,101,496,320 | 0 |
| independent_replay | 49,122.120164 | 48,556.429012 | 1,147,797,504 | 1 |

The inner phase charges and enclosing coordinator times overlap. Peak
RSS is sampled. The owner-authorized caps are 230,400 aggregate CPU
seconds and 288,000 wall seconds, with zero numerical retries. The table includes the independently bounded handoff and offline computation.

- generation · `completed` · 51,498.733212 metered CPU seconds.
- independent_replay · `censored` · 49,030.127577 metered CPU seconds.
- sealed numerical readback · no reservation or debit.

[Authenticated status](verification/terminal-status.json) ·
[Phase receipts](verification/terminal-authority-receipts.json) ·
[Archive inventory](verification/terminal-archive-inventory.json) ·
[Offline verification](verification/terminal-cli-required-check.json) ·
[Offline cost](verification/offline-accounting.json)

## Stopping evidence

Replay stopped at the registered two-second observer-gap limit. The coordinator measured a 2.535593-second gap. Independently, the phase driver began its heartbeat check with a 2.035755-second-old heartbeat and reaped the worker. The records establish the timing breach. The underlying scheduling cause remains undetermined. Both observed CPU and memory use stayed below the phase caps.
[Driver and reaping receipt](verification/replay-observer-stop.json)

Last available worker telemetry follows.

```json
{
  "arm_id": "identity_on_shared_q",
  "attempted_relaxations": 5535996556,
  "domain": "full_paired",
  "evaluated_cells": 6615621632,
  "monotonic": 887922.286719875,
  "pid": 88306,
  "policy": "no_waits",
  "stage": "proof_certified",
  "tick": 391,
  "worker_cpu_seconds": 48354.285986
}
```

The retained archive contains `generation/primary`, `generation/timed`, the attempt journal, and the incomplete resume ledger. Both shard hashes match the authenticated generation checkpoint. The archive has no final manifest, replay science digest, or sealed reader receipt. [Generation checkpoint](verification/generation-checkpoint.json)

## Reproduction and scope

The exact checkout reconciled 288 focused, 56
external, and 98 committed admission tests. The full
regression reconciled 3,202 cases. One V4.7
fixture needed six checksum-verified archival inputs. The
separate reduced software rehearsal verified 30 rows and is distinct
from this scientific archive.

The preflight authenticated all 36 predecessor locks and the prior v1
through v4 settlements. The driver repair comparison reproduced the
old worker-snapshot failure on v3 and passed using the repaired independent
driver. The prior attempts, original archives and their host authorities
remain in custody.

The following command checks the original host archive from the exact admission checkout. Set `P05A_PYTHON` to the qualified interpreter and `P05A_CUSTODY` to the original v5 authority directory. The command reads the archive and returns exit 1 with `state=incomplete` for this settlement.

```sh
"$P05A_PYTHON" -I -B -c '
import runpy
import sys
from pathlib import Path
repo = Path.cwd()
sys.path[:0] = [str(repo / "src"), str(repo / "scripts")]
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
' scripts/check_planar_p05a_timing_evidence.py --run-id p05a_probe_timing_v5 \
  --authority "$P05A_CUSTODY/authority.json" --key-file "$P05A_CUSTODY/key" \
  --require-verified
```

Verified timing remains the first unmet numerical gate. The spatial diagnostic,
calibration, and deterministic campaigns remain reserved. The measured costs
cover full generation, the replay prefix, and offline inspection of the
incomplete archive. Full replay and sealed readback costs are still unmeasured.
Owner
review remains pending on
[draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35).

[Software gates](verification/launch-checks.json) ·
[Admission readiness](verification/preflight-A.json) ·
[Disposable heartbeat comparison](verification/heartbeat-reproduced.json) ·
[Evidence checksums](verification/SHA256SUMS)
