# Phase C mixed-pair watchdog retry result

The diagnostic completed both task banks in native order on the
preselected pair. A fresh evaluator reproduced all 1,920 archived
results and their payloads. The 795- and 1,155-cell checkpoints retain
their censored work and the earlier interrupted attempt. The original
fine calibration still has 15,360 cells outstanding at
`insufficient_profile`.

| Observation | Verified result |
| --- | ---: |
| Inherited cells | 1,155 |
| New primary results observed | 765 |
| Durable primary archive cells | 1,920 of 1,920 |
| Independent replay | 1,920 of 1,920 |
| Archive state | `sealed_native_inventory_verified` |
| Verified pair archive bytes | 601,217,791 |
| Charged CPU seconds | 12,955 of 14,000 |
| Observed aggregate CPU seconds | 12,954.617636 |
| Retained retry bytes | 616,689,682 |
| Peak temporary bytes | 1,202,194,898 |
| Peak combined retained and temporary bytes | 1,818,876,517 |
| Aggregate process RSS upper bound in bytes | 938,786,816 |

| Measured stage | Primary CPU seconds | Replay CPU seconds |
| --- | ---: | ---: |
| Verified checkpoint copy | 0.473269 | — |
| Cold planning lattice | 417.992306 | 412.080832 |
| New-task attachments | 42.692290 | 108.056843 |
| Planning search | 403.228968 | 1,045.140974 |
| Task archive consolidation | 111.887006 | — |
| Complete pair publication | 246.548073 | — |
| Published pair readback | 492.553908 | — |
| Archive inventory verification | — | 0.283581 |
| Archive reading and scientific validation | — | 513.411527 |
| Independent cell replay | — | 7,533.314629 |

Stage times are inclusive and can overlap. The lattice is reused within
one evaluator for its pair and resolution. New tasks need their own
attachments and search before a compatible policy can reuse that result.
The prior restart and the fresh replay each require separate cold
preparation. The observed timing and archive footprint describe one
preselected pair under the authenticated runtime. The retry journal
observed 895 cached policy accesses across the two lanes. All three
attempts charged 18,674 CPU seconds across interrupted work, restarts,
publication, validation, and replay. Launch checks and closeout were
metered separately.

Source `7d3dab26146cc3d369cf1ab6c38c4e4c087ff663` passed 25 focused tests and all
2,409 repository tests with zero skips.
The V4.7 and V4.8 quality checks and completion package check passed.
Independent readback authenticated both predecessors, the exact suffix,
the original interrupted attempt and this settlement. All
8 raw retry files matched evidence commit `c24a6c36dd55a87750de6bb59dee6759b96d6c4f`.
[Independent readback](verification/phase_c_mixed_retry/readback.json) ·
[Committed archive custody](verification/phase_c_mixed_retry/git_custody.json) ·
[Full regression](verification/phase_c_mixed_retry/full_regression.json)

The retry is an incremental debit. The settlements for the previous two
diagnostic attempts remain separate. After a further 89 closeout
CPU seconds, **1,365.314392 CPU seconds** remain outside the reserves
of 6,200 for independent campaign replay and
836 for closeout. The remaining retained-artifact
allowance is **3,000,150,313 bytes**.
Resource admission requires a bound that covers all eight frozen
pairs under the same source and runtime. A measured shortfall would
determine the size of a cap increase. A smaller study needs a separate
protocol fixed before outcomes.
[Settled CPU and storage ledger](verification/phase_c_mixed_retry/ledger.json) ·
[Phase C decision](CONTINUATION_DECISION.md)

## Reproduce the readback

Use the one-thread numerical runtime recorded in the launch receipt.
The [continuation protocol](PHASE_C_MIXED_CONTINUATION.md#retry-after-the-watchdog-censor)
gives the read-only audit command. Run it with the committed raw
evidence and both retained checkpoints. To compare the exact file
contents against the committed Git blobs, run the custody checker
from the checkout root.

```sh
python docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_retry/verify_git_custody.py \
  results/v4_review/v4_7_fine_mixed_qualification_retry \
  c24a6c36dd55a87750de6bb59dee6759b96d6c4f
```
