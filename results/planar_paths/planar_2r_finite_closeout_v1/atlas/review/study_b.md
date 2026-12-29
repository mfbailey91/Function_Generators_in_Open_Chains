# Study B · loss depends on the tested resolution

**Execution verified, 256-tick loss resolution limited.** The two fresh
settings produced 24 timed records on one physical move. The reader
validated 48 proof records from the two writers. Each writer produced
the same scientific hashes with independent search. Both the
[authenticated](study_b-authenticated.json) and [portable](study_b-portable.json)
readbacks passed. The full P05A calibration and deterministic campaign
receive no credit.

## What changed

For `span_j1_175_j2_175/application/application_000`, the three arms
used the same mounted endpoints, direction, force and 9.293210426824375 s
deadline. The table shows full paired loss with waits allowed.

| Setting | Source | Four-bar | Matched gearbox | Shared-Q identity |
| --- | --- | ---: | ---: | ---: |
| 65/32/128 | B | 0.57910 | 0.38685 | 0.97006 |
| 65/32/256 | B | 0.40539 | 0.38378 | 0.55754 |
| 65/32/512 | v6 | 0.40268 | 0.36317 | 0.55204 |
| 129/32/256 | Study A | 0.57646 | 0.38575 | 0.96402 |

Each step has four groups, one for each domain and wait policy. Each
group needs all three arms within 2%. No statuses or arm rankings changed.

- **128 → 256 ticks.** One arm per group met the criterion. Six of
  twelve ordered Q paths changed after collapsing waits.
- **256 → 512 ticks.** Two arms per group met the criterion. Gearbox
  loss fell by 2.77% on historical B and 5.37% on the full paired domain
  with waits allowed. It exceeded the threshold without waits too.
  Eight of twelve paths changed.
- **65 → 129 grid at 256 ticks.** One arm per group met the criterion.
  Full paired loss with waits allowed rose 42.20% for the four-bar,
  0.51% for the gearbox and 72.91% for identity. All twelve vertex lists
  changed. Different grid sampling alone can change a vertex list.
  Inspect the trajectory distances before inferring a geometric detour.

The matched gearbox had the lowest modeled timed loss in all the tested
settings and domains. The changes show why a comparison of v6 and
Study A alone confounds clock and grid. These steps cannot establish a
general grid–clock interaction, fixed-feed behavior or population effect.

## Evidence and bounds

Use `finite2r report B` per the [runbook](reproduce.md). The
archive under `results/planar_paths/planar_2r_finite_closeout_v1/p05b_timed_01`
contains both writers, the seal, verification journal, 24 fresh and
24 archived operands, the wait substitutions, route distances,
comparisons and per-group decisions. The 12/12 limited groups stay
visible. The [terminal receipt](study_b-terminal.json) records one start and
32,193.766 CPU / 32,168.322 elapsed seconds. Generation, replay and
sealed readback used 9,936.50, 9,851.27 and 12,391.31 CPU seconds.
Peak sampled tree memory was 927,940,608 bytes with zero flagged
intervals. Sampling can miss transient peaks. No transfer or retry.
