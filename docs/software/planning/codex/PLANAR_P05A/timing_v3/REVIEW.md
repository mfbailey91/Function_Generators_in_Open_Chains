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
