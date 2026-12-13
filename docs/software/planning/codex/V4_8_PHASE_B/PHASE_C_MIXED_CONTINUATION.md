# Phase C mixed-pair continuation

The original mixed-pair diagnostic retained 795 of its 1,920 cells.
The continuation starts at the first interrupted cell on `neutral_053`
and uses the exact 1,125-cell suffix of the frozen roster. The diagnostic
retains its calibrated planar geometry, production task order, and native
archive representation. Work proceeds in a fresh, registered sibling of
the original checkpoint. [Mixed-pair result](PHASE_C_MIXED_RESULT.md) ·
[Original file custody](verification/phase_c_mixed/git_custody.json)

The launch verifies the committed parent files and matches the original
scientific software and live numerical runtime. The native archive in the
new destination carries that historical scientific identity. The launch
records the new orchestration source and the explicit cumulative resource
limits. The original attempt and its charged CPU stay in the history. The
new settlement charges the incremental CPU and the bytes retained in the
new destination.

## Resource ceiling

| Additional resource | Ceiling |
| --- | ---: |
| Aggregate CPU | 16,000 CPU seconds |
| Retained logical storage | 1.75 GiB |
| Temporary logical storage | 2.75 GiB |
| Combined logical storage | 3.5 GiB |
| Aggregate peak RSS | 4 GiB |

The source preflight reconciles the current ledger before writing. The
additional CPU ceiling is below the 16,489.314392 CPU seconds available
after reserves. If sufficient resources remain after publication, a fresh
evaluator independently replays every cell in the sealed pair archive.
The terminal journal distinguishes an unsealed checkpoint, a sealed
primary archive, and completed replay.

## Execution and verification

Use the same one-thread numerical runtime described in
[REPRODUCE.md](REPRODUCE.md). Use the authenticated raw calibration folder as
`phase_c_retained_calibration`. From the committed continuation source:

```sh
python scripts/generate_v4_7_phase_c_mixed_resume.py --check \
  --retained-calibration "$phase_c_retained_calibration"
```

The `--run` mode repeats the preflight before creating the fresh output.
The bounded supervisor retains events and actual charge on interruption.
Inspect the settled package with the independent readback.

```sh
python docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_resume_readback.py \
  results/v4_review/v4_7_fine_mixed_qualification_resume
```

This diagnostic covers the preselected pair only. The original scientific
fine-calibration roster and its admission requirement remain open.

## Retry after the watchdog censor

The continuation stopped with 1,155 cells verified and both task
archives for `application_012` intact. On Python 3.11 a directory
removed during consolidation can disappear between directory listing and
recursive descent. The supervisor now tolerates that specific race for
descendants during concurrent sampling. Startup, worker prewrite
checks, the final census, and unexpected access or file-type errors
still fail closed. The live censor remains in the archive.
[Settled continuation](PHASE_C_MIXED_CONTINUATION_RESULT.md)

The registered retry authenticates both prior archives and copies the
latest native checkpoint into a fresh sibling. It starts on
`application_013`, evaluates the exact 765-cell suffix, and attempts
complete publication and fresh independent replay. Its additional ceiling
is 14,000 CPU seconds, including replay, below the 14,320.314392 seconds
available after reserves. It retains the 6,200-second campaign replay
reserve and the 925-second closeout reserve. The lower storage ceilings
are 1.5 GiB retained, 2.5 GiB temporary, and 3.25 GiB combined. Both
predecessor roots and their closeout receipts remain locked.

```sh
python scripts/generate_v4_7_phase_c_mixed_resume.py --check --retry \
  --retained-calibration "$phase_c_retained_calibration"
```

The `--run --retry` invocation repeats this preflight. Verify a settled
retry independently.

```sh
python docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_retry_readback.py \
  results/v4_review/v4_7_fine_mixed_qualification_retry
```
