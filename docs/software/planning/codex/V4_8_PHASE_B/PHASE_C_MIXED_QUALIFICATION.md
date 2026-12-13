# Phase C mixed-pair qualification

The next diagnostic uses the mechanism pair already measured in Phase B,
with all 128 frozen physical tasks in native production order. The primary
lane combines planning and flow in one evaluator and one pair archive.
It has 1,920 cells, including both planning policies, all three flow
policies and all three arms. The 129×129 planning lattice, 32 edge samples,
and flow timestep and horizon stay frozen. A fresh evaluator replays the
native archive if it seals and the measurement allowance permits.

The original unresolved comparison, all 15,360 fine calibration IDs, the
prior censor, and the Phase B split archives retain their existing
provenance. A complete diagnostic would provide direct mixed-archive costs
for one pair. Cold costs across the other seven pairs and a justified
full-matrix bound would still require evidence.
[Partial Phase C work](PHASE_C_PARTIAL_WORK.md)

## Frozen experiment controls

| Control | Ceiling |
| --- | ---: |
| All-in CPU, including launch, monitoring and worker | 3,600 CPU seconds |
| Retained logical storage | 1.5 GiB |
| Temporary logical storage | 2.5 GiB |
| Combined logical storage | 3.5 GiB |
| Aggregate peak RSS | 4 GiB |

The diagnostic uses the native archive writer and the existing independent
CPU and storage enforcement. The CPU allowance comes from unreserved
campaign time. Review and replay reserves stay available for the original
campaign. The diagnostic records completed work, interrupted observations
and the unsettled portion of the fixed roster. It uses a fresh registered
sibling destination, which preserves the original writable-resume and
population resource admission gates.
[Experiment limits and locks](phase_c_mixed_manifest.json) ·
[Destination registry](phase_c_mixed_mission.json)

## Launch and readback

Use the verified numerical runtime in [REPRODUCE.md](REPRODUCE.md). Set
`phase_c_retained_calibration` to the authenticated raw calibration root.
Start with a clean checkout and the read-only launch check.

```sh
python scripts/generate_v4_7_phase_c_mixed_diagnostic.py --check \
  --retained-calibration "$phase_c_retained_calibration"
```

The `--run` mode uses the same arguments and requires the fresh registered
root. Its terminal settlement records the charge, bytes, and disposition.
Treat a capped worker's open observations as bounds on work already spent.
A completed prefix remains diagnostic evidence even when the full archive
or replay cannot finish.

```sh
python docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_mixed_readback.py \
  results/v4_review/v4_7_fine_mixed_qualification
```
