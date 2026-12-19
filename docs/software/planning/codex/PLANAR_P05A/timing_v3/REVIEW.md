# P05A timing v3 · 65/32/512

**Generation stopped while building the lattice.** The authenticated ledger and offline evidence checks give **0 of 30 verified rows**. Zero shards were published. No independent replay or sealed reader was reserved. The single permitted start has been spent.

| Measurement | Recorded value |
| --- | --- |
| Task | `span_j1_175_j2_175/application/application_000` |
| Source | `016b7244234e4c526e59a84ba19c6e9e8a5df198` |
| Admission | `b1d50e123b5c1274f2988fa803aa2d6be65f16a6` |
| Start | December 19, 2026 at 01:54:21 Pacific |
| Worker, driver, coordinator | 46566 exited 75, 45537 exited 1, 45530 recorded failure |
| Generation charge | 165.218479 CPU seconds |
| Total including generation | 188.097511 CPU seconds in 216.238282 elapsed seconds |
| Process tree | 1,041 samples, 458,997,760 peak observed bytes, longest interval 0.712730 seconds |

## What stopped the calculation

During `cold_lattice`, the worker began checking a heartbeat that was 0.286 seconds old. The replacement timestamp advanced by 4.134 seconds. By the time the worker evaluated it, the replacement was 2.252 seconds old, exceeding the two-second freshness limit. The check took 6.100 seconds in all. The observer reported no sample-gap, memory or CPU stop.

A delay in the numerical interpreter is a possible cause. The record does not identify what delayed the check. The coordinator's memory sampling interval measures something different from its heartbeat publication interval. The prior v2 failure did not record the specific failed check.

[Worker](verification/worker_progress.json) · [Heartbeat times](verification/heartbeat.json) · [Coordinator](verification/terminal-status.json) · [Charges](verification/terminal-authority-receipts.json) · [Archive hashes](verification/terminal-archive-inventory.json) · [Independent verification](verification/verified-cli.json)

## Verification and limits

All 191 focused checks, 56 external cases and the 5/4/16 rehearsal passed. The first standalone evidence CLI invocation omitted isolated mode and failed before reading the archive. Repeating the offline check using qualified isolated Python with the checkout on its import path returned the expected exit 1 for an incomplete archive. It agreed with the authenticated inspection.

Both partial files and all private authority records remain in their original locations. No estimate for the whole campaign follows from the failed prefix. No other campaign was opened.

## Repair after the stop

The [post-run checks](verification/validation-final.json) distinguish the launched source from the repair at `f3c40e1a726560fa227dfb0e424777854f2966e3`. The separate phase driver now checks the coordinator while the worker computes. It checks at 200 ms intervals when polling and at each critical boundary. The two-second deadline still applies. A lost observer triggers termination, reaping and accounting. The worker retains checks on its parent and the coordinator process. The change authorizes no additional start.

In a disposable comparison, two back-to-back 2.25-second holds produced the same expired second heartbeat on the launched code and exit 75. The repaired driver performed 41 checks and the same worker workload exited normally. With a 120 ms pause between the two holds, both versions passed. A separate true-loss control froze the publisher. The driver stopped and reaped the worker within 2.5 seconds of the final heartbeat, kept the last progress counters and charged the actual CPU use. This reproduces a failure mechanism in isolation. Whether the live delay had exactly that cause remains unknown.

The repaired code passed 234 focused tests. A separate 5/4/16 rehearsal verified all 30 rows, matching the earlier reduced digest. The repair has **not** been exercised in a new 65/32/512 scientific run.

## Regression accounting

On the launched source, the full suite collected 3,122 cases. Of these, 3,116 passed directly, 5 skipped and 1 failed in the first pass. All exceptions passed individually using the matching dependencies or historical files. The JavaScript checks used the installed Node.js runtime. The inherited V4.7 case used six SHA-256-verified archival inputs. The exact test identities are in the validation record. These counts overlap the focused suite and must not be added together.
