# P05A 65/32/512 timing successor review

The single authorized successor stopped during generation when its worker rejected
an outer-observer check. The offline reader established **0 of 30 verified rows**.
No shard was published, and independent replay and sealed readback had no
reservation. The attempt is spent. Owner review remains pending in
[draft PR #35](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/pull/35).

## Execution and custody

| Item | Recorded value |
| --- | --- |
| Executable source S | `7b260f9c272a7e450bbbe0b1ad09a9c1ddf51a0b` |
| Live admission A | `b22c871d881a84d0e2797224bbbd804cecf603d6` |
| Run and attempt | `p05a_probe_timing_v2` · generation `attempt_0001` |
| Started | 2026-12-19 05:28:16.432434 UTC · coordinator PID 775 |
| Frozen task | `span_j1_175_j2_175/application/application_000` |
| Setting and clock | 65 grid points per axis, 32 edge samples, 512 ticks · 9.2932104268 s |
| Registered graph | 22,203 nodes, 159,456 directed edges, 16,656 historical B directed edges |
| Registered graph SHA-256 | `30ff646d0c932f4652d18704bcc7a1e9b3f5b473ccc46de60096c7ca724f7d4c` |
| Final process exit | Numerical worker 75 · generation driver 1 · coordinator `failed` |
| Last worker stage | `stage_started` · generation · 123.805814 worker CPU seconds at failure report |
| Settled generation meter | 124.809852 CPU seconds · `failed` |
| Enclosing total | 139.080164 aggregate CPU seconds · 136.309562 wall seconds |
| Process-tree observation | 652 samples · peak 375,357,440 bytes · maximum sample gap 0.517738291 s |
| Published and verified | 0 of 4 shards · 0 of 18 primary rows · 0 of 12 timed rows |
| Subsequent starts | 0 independent replay · 0 sealed numerical readback · 0 numerical retries |

The predecessor v1 retains its separately authenticated operator interruption,
505.667569 metered CPU seconds, and zero published shards. The v2 enclosing CPU
total includes its generation charge. The authenticated failure has no final
archive seal. V2 has only an attempt journal and an incomplete resume ledger.
Their original bytes and SHA-256 values are in the review packet. Both live
archive roots and their private original authorities were preserved.
[Original v1 receipt](../admissions/p05a_probe_timing_v2_predecessor.json) ·
[Authenticated v2 status](verification/terminal-status.json) ·
[V2 phase settlements](verification/terminal-authority-receipts.json) ·
[Archive inventory](verification/terminal-archive-inventory.json)

## Failure and diagnostic limit

The worker's lifetime guard emitted `P05A worker requires its live outer observer`.
The coordinator continued sampling through driver exit. The outer report has no
observed RSS breach or sample-gap stop. The worker message combines the progress
filename, run ID, running state, parent PID, and the age of the specific heartbeat
snapshot it read. The failing snapshot and comparison values were never recorded.
The normal process path makes an aged heartbeat snapshot plausible. The actual
predicate that failed remains unconfirmed. The last event has no arm, domain,
policy, tick, or solver result.
[Worker report](verification/worker_progress.json) ·
[Driver traceback](verification/generation.log) ·
[Coordinator traceback](verification/coordinator.log)

A disposable non-numerical check exercised the same guard with a live dummy
publisher. An injected delay let the worker's original snapshot age past two
seconds. The same exception occurred while the latest published heartbeat was
0.103 seconds old and the largest publication interval was 0.112 seconds. Both
fresh-snapshot controls passed. This reproduces a possible mechanism. It cannot
attribute the scientific stop to that mechanism without the original snapshot.
Future timing qualification needs an independently captured rejected snapshot,
worker-evaluation time, parent identity, and contemporaneous publisher heartbeat.
[Disposable reproducer](verification/reproduce-observer-snapshot.py) ·
[Observed result](verification/disposable-observer-snapshot.json)

## Verification and continuation

All 154 focused checks and 56 external review cases passed. The full regression
reconciled 3,066 cases. The direct run passed 3,065, and the inherited V4.7 test
that lacked `launch.json` passed against six verified archival inputs. The
coordinator verified 30 disposable rows at the reduced 5/4/16 setting. Live
readiness passed all 36 predecessor locks on the M4 Max. The live archive's
`--require-verified` command exited 1 with `state=incomplete`, as expected from
the absence of a final authenticated seal. The RSS measurements cover sampled
observations and provide no static process-tree bound.
[Exact-source gates](verification/software-gates.json) ·
[Admission readiness](verification/preflight-A.json) ·
[Required offline check](verification/terminal-cli-required-check.json)

The first unmet numerical gate is a verified timing generation, independent replay,
and sealed readback for this frozen task. The 139.080164 CPU seconds measure the
failed generation prefix with supervision. They provide no full timing, replay,
or readback cost. The spatial 129/32/256 diagnostic, 2,880-attempt calibration,
and 39,168-attempt deterministic campaign remain reserved. This work provides no
new comparative results or campaign budget estimate.

## Read-only reproduction

The evidence checksum manifest applies inside `verification/`. The local
qualified interpreter can run the offline check from the exact admission
checkout with access to the original successor authority. Set `P05A_CUSTODY`
to the original host custody folder and `P05A_PYTHON` to the admitted Python.
The source import path is set explicitly for isolated mode. This command reads
custody and is expected to exit 1 with `state=incomplete` for this archive.

```sh
"$P05A_PYTHON" -I -B -c '
import runpy
import sys
from pathlib import Path
repo = Path.cwd()
sys.path[:0] = [str(repo / "src"), str(repo / "scripts")]
sys.argv = sys.argv[1:]
runpy.run_path(sys.argv[0], run_name="__main__")
' scripts/check_planar_p05a_timing_evidence.py --run-id p05a_probe_timing_v2 \
  --authority "$P05A_CUSTODY/authority.json" --key-file "$P05A_CUSTODY/key" \
  --require-verified
```

The initial direct invocation in isolated mode could not import the checkout's
package. The explicit checkout import path above allowed the actual CLI gate to
run, and its JSON matched the authenticated capture. Run the disposable guard
reproducer by passing it the path to a checkout at A with the same interpreter.
It uses a temporary status file and a dummy process.
[Checksum manifest](verification/SHA256SUMS)
