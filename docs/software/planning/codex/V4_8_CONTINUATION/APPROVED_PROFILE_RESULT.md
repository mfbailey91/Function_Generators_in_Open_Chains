# Approved V4.8 resource profiling

The owner approved the [profiling proposal](RESOURCE_BUDGET_PROPOSAL.md)
for up to 64,800 aggregate CPU seconds and 3 GiB of retained data. The
[manifest](PROFILE_MANIFEST.json) fixes all slot, task, policy, and replay
identities. The [run log](RUN_LOG.md) and [progress record](progress.json)
track later slots. The executable source is
`01584307e68e37ce3938d7cff1ddaf8e9e9b6a2b`.

## Block A — Cold setup and task overlays

The watchdog censored the last 129-grid survey pair during edge
compilation. Independent readback verified 720 of 780 planned primary
cells in 12 sealed archives. The remaining 60 cells all belong to
`a_fine_2276d867`, whose first cell was still in cold preparation at
interruption. Its setup and edge compilation have observed CPU lower
bounds of 59.458 and 35.959 seconds, respectively. The latter is
included in the former. Raw evidence was committed as `17bcd283`.
[Independent readback](verification/approved_profile/a.json)

| Per-pair metric, in CPU seconds | Grid 65, seven complete pairs | Grid 129, five complete pairs |
| --- | ---: | ---: |
| Cold lattice preparation | 105.305–107.207 | 403.991–423.884 |
| Paired edge compilation within cold preparation | 99.067–100.783 | 380.015–398.614 |
| Attachments and search across four tasks | 16.695–16.998 | 29.222–30.670 |
| Scientific validation inside the native worker | 15.468–16.404 | 31.918–34.972 |
| Pair ZIP publication | 0.700–1.744 | 3.243–4.721 |
| Native readback of the published pair ZIP | 7.944–8.702 | 16.071–17.939 |
| Total native generation | 255.336–257.920 | 699.719–732.839 |

These ranges come from the inclusive stage clocks in the independent
receipt. Some stages are nested inside others. Use the native generation
total for per-pair comparisons. Each complete pair and level incurred
one cold build and 20 warm accesses across 24 planning policy calls.
Reuse was observed within an evaluator. A fresh evaluator in replay
incurs its own setup. The five complete fine surveys include 180 flow
cells across the three policies. Their typed outcomes are 145 timeouts
and 35 stalls at the frozen `dt = 0.0025` and 20-unit horizon.

Generation charged 5,553 CPU seconds and the separate readback charged
21 CPU seconds. The raw slot retained 202,130,707 bytes. Its sampled
combined storage peak was at least 224,581,867 bytes at interruption.
The supervisor's aggregate RSS upper bound was 819,347,456 bytes.

## Block B1 — Fine mixed archive and fresh replay

The first frozen 128-task pair completed all 1,920 primary cells
(768 planning, 1,152 flow). The fresh evaluator reproduced every
archived input and result payload byte for byte. A separate readback
verified the sealed archive, all 1,920 retained payloads, and the full
replay witness. Raw evidence was committed as `95d22eaa`.
[Independent readback](verification/approved_profile/b1.json)

| Component | Primary CPU seconds | Fresh replay CPU seconds |
| --- | ---: | ---: |
| Cold lattice preparation | 437.530 | 396.427 |
| Task attachments | 106.557 | 104.805 |
| Planning search | 1,036.060 | 1,014.075 |
| Pair ZIP publication | 281.407 | |
| Archive readback with scientific validation | 451.418 | 449.946 |
| Inclusive worker total for generation or replay path | 8,939.364 | 7,609.166 |

The replay total combines the 7,159.220-second replay stage with
449.946 seconds of streamed archive reads. The table includes nested
measurements. On each evaluator, one cold build supported 768 planner
calls with 640 warm policy accesses. The pair ZIP occupied 601,222,433
bytes and total raw retention was 623,688,910 bytes. Slot B1 peaked at
1,825,886,423 combined incremental bytes. With prior profiling
retention, the peak accounted so far was 2,028,777,457 bytes. The
aggregate worker and supervisor RSS upper bound was 810,860,544 bytes.

Generation, validation and replay charged 16,833 CPU seconds. The
independent readback charged 11 CPU seconds. The two settled slots
charged 22,418 CPU seconds cumulatively and retained 825,819,617 raw
bytes, plus their compact receipts. B2 uses the next preselected
frozen pair.

## Block B2 — Low-gain fine pair

The preselected low-gain pair completed all 1,920 primary cells
(768 planning, 1,152 flow) and all 1,920 fresh replay comparisons.
Independent archive readback verified the complete native payloads and
the replay witness. The raw evidence commit is `bac70b3e`.
[Independent readback](verification/approved_profile/b2.json)

| Component | Primary CPU seconds | Fresh replay CPU seconds |
| --- | ---: | ---: |
| Cold lattice preparation | 400.124 | 400.394 |
| Task attachments | 105.555 | 104.584 |
| Planning search | 1,019.352 | 1,008.763 |
| Pair ZIP publication | 276.854 | |
| Archive readback with scientific validation | 437.162 | 445.332 |
| Inclusive worker total for generation or replay path | 8,759.860 | 7,602.574 |

As in B1, the replay total includes streamed archive reads. Each of
the two evaluators built one cold lattice and recorded 640 warm
accesses across 768 planner calls. Publication and archive validation
cost 714.016 CPU seconds, compared with 732.825 in B1. The B2 pair ZIP
occupied 607,558,868 bytes. The full slot retained 630,024,650 raw
bytes and reached 1,844,895,028 incremental bytes with scratch and
retention overlapping. The aggregate RSS upper bound was 865,746,944
bytes.

B2 charged 16,621 CPU seconds for generation and replay plus 12 for
independent readback. Blocks A, B1, and B2 together charged 39,051 CPU
seconds, retained 1,455,844,267 raw bytes plus compact receipts, and
accounted for a combined storage peak of 2,671,585,851 bytes. The two
128-task archives establish measured ranges for this diagnostic
layout and these two calibration pairs. Neither resolves the separate
A censor or supplies a completion bound for the frozen production
cohort.

## Block C — Four columns at the conditional levels

The selected calibration pair completed and exactly reproduced
2,688 cells across 768 planning, 384 tracking, 384 force, and 1,152 flow
cells. The separate readback verified all retained payloads and the
complete replay witness. Raw evidence was committed as `7a6b43d0`.
[Independent readback](verification/approved_profile/c.json)

Grid 65 cold setup took 102.556 CPU seconds in generation and 103.550
in replay. Primary attachment and search took 106.437 and 512.054 CPU
seconds, respectively. Pair ZIP publication took 199.550 CPU seconds
and primary native readback with validation took 220.495. The
generation path used 4,587.958 CPU seconds. Fresh replay and streamed
archive reads used 3,863.978 CPU seconds. These stages include nested
work. Tracking used `dt = 0.01` and flow used `dt = 0.005` under the
fixed horizon. Those levels are conditional on numerical calibration.

The pair ZIP occupied 343,946,637 bytes. Block C retained 374,554,134
raw bytes and peaked at 1,062,100,327 incremental bytes including
scratch. The aggregate worker and supervisor RSS upper bound was
775,815,168 bytes. Generation, validation and replay charged 8,618 CPU
seconds, and the independent readback charged 11. With Block C
settled, the cumulative charge was 47,680 CPU seconds and raw
retention was 1,830,398,401 bytes plus compact receipts.

## Block D — Fine refinement and interruption

Both refinement pairs from the calibration inventory sealed 144
primary cells each.
Independent readback verified all 288 retained payloads and all 288
fresh replay matches. D1 stopped at exactly 64 durable emissions and
resumed the frozen suffix of 80 IDs. The retained checkpoint hash is
`dd0e4de14e65b8880cdd250ec6fdd91672a9f17c4aaed45b8343c32ebc690260`.
Its fresh replay reproduced the full 144-cell archive. Raw evidence
was committed as `5026145a`.
[Independent readback](verification/approved_profile/d.json)

D1 spent 402.434 CPU seconds on initial cold preparation, 405.775 on
the resumed evaluator's new lattice, and 403.667 on the fresh replay
lattice. D2's primary cold lattice took 404.638 CPU seconds. D2 uses the
same physical pair and planning grid and edge sampling as the censored
A survey, in the prescribed three-column refinement layout. This
supplies an observed setup cost for that pair. The original A cutoff
and its 60 open survey cells remain in the record. D charged 3,943 CPU
seconds and the independent readback charged 9. The raw slot retained
80,400,644 bytes.

## Block E — Reconciliation and independent review

The metered reconciliation completed. Its initial independent readback
failed because the verifier compared decoded JSON arrays against
Python tuples. The saved reproducer found this representation mismatch
in all 39 rows and confirmed byte-identical canonical JSON after
serialization. The auditor-only correction in `859e04d9` normalizes
the recomputed array representation. The frozen report, generation
source, and numerical inputs stayed byte-identical. The failed readback
charged 5 CPU seconds and the recovered readback charged 4. E generation
charged 11. The successful receipt and original raw evidence were
committed as `9241dc05`.
[Initial readback](verification/approved_profile/e.initial_readback.json) ·
[Failure reproducer](verification/approved_profile/e.failure_reproducer.log) ·
[Canonical comparison](verification/approved_profile/e.representation_diff.log) ·
[Verified reconciliation](verification/approved_profile/e.json)

The retained report passed the focused readback regression. The
regression rejected a changed phase-column order, a removed observation,
a changed denominator, and an asserted completion bound. Its first
adversarial invocation hit the system's temporary-path alias guard.
The fixture now resolves its isolated directory before creating the
mutated copies. A separate metadata audit verified the original report's
hashes and terminal journal and reconciled every predecessor debit,
inventory, and resource peak. A Git staging timeout in B2 was resolved
by staging the same independently verified files again.
[Readback regression](verification/approved_profile/e.regression_pass.log) ·
[Initial fixture log](verification/approved_profile/e.regression_temp_alias.log) ·
[Orchestration log](verification/approved_profile/operation.log) ·
[Closeout checks](verification/approved_profile/approved_closeout.log)

## Final settlement

| Slot | Verified primary / planned | Exact replay / planned | Charged run CPU seconds | Charged successful readback CPU seconds |
| --- | ---: | ---: | ---: | ---: |
| A, censored | 720 / 780 | 0 / 0 | 5,553 | 21 |
| B1 | 1,920 / 1,920 | 1,920 / 1,920 | 16,833 | 11 |
| B2 | 1,920 / 1,920 | 1,920 / 1,920 | 16,621 | 12 |
| C | 2,688 / 2,688 | 2,688 / 2,688 | 8,618 | 11 |
| D | 288 / 288 | 288 / 288 | 3,943 | 9 |
| E | 0 / 0 | 0 / 0 | 11 | 4 |
| **Total** | **7,536 / 7,596** | **6,816 / 6,816** | **51,579** | **68** |

Total charged CPU was **51,666 seconds out of 64,800** (14.35 of 18
CPU-hours). The E review allocation carries the extra 19 seconds
for the failed metered readback, its two diagnostic commands, the
focused tests, both regression invocations, and the custody and
package checks. The charge rounds each observed recovery command up
with the existing 0.25-second margin. E used 98 of 2,800 allocated CPU
seconds including all independent readbacks. The unused 13,134 CPU
seconds expire with this profiling authorization.

Raw slots retained 1,910,869,850 bytes. The six successful receipts
and recovery logs brought accounted retention to 1,912,331,823 bytes
(1.78 GiB of the 3 GiB cap). Accounted peak combined storage was
2,671,585,851 bytes (2.49 GiB of the 6 GiB cap) and the aggregate RSS
upper bound peaked at 865,746,944 bytes (0.81 GiB). There were zero new
scientific campaign cells.

All 2,425 repository tests passed with zero skips on the pinned
generating source. The verifier-only correction passed the
13 focused profiling tests, the adversarial regression, and the
completion-package check. The package status is
`incomplete_execution`. The pinned generating source, frozen configurations, and inherited
evidence matched their Git baselines.
[Source regression](verification/approved_profile/full_source_regression.json) ·
[Recovery tests](verification/approved_profile/e.focused_recovery.log) ·
[Final gate receipt](verification/approved_profile/approved_closeout.log)

## Admission

The applicability inventory accounts for all 549,888 outstanding
attempts.

| Applicability | Workload keys | Planned attempts | Qualified bounds |
| --- | ---: | ---: | ---: |
| Same key observed on a diagnostic calibration subset | 5 | 15,360 | 0 |
| Numerical controls and archive layout observed on calibration pairs, cohort transfer unqualified | 34 | 534,528 | 0 |
| **Total** | **39** | **549,888** | **0** |

The two full fine pairs measured 16,633–16,844 charged CPU seconds
each for native generation, validation, fresh replay and independent
readback. Primary cold setup was 400–438 CPU seconds per pair, with
one cold build per evaluator. Publication and primary native
validation took 714–733 CPU seconds. Fresh replay, including the
streamed archive reads, took about 7,603–7,609 worker CPU seconds.
These observations describe the chosen cases. They leave open the
cohort transfer, production storage and retry envelopes, and
completion bounds for censored work, including the historical
257.523927-second fine A* lower bound. The proposal's lower to stress
scenario range of 444–926 CPU-hours for remaining scientific work
remains a sensitivity range. Replacing the profiling cap with the
settled charge reduces each modeled cumulative figure by about 3.65
CPU-hours, with no change to the uncertain scientific remainder.

**Decision: `insufficient_profile`.** All 15,360 frozen fine
calibration cells remain outstanding. The earlier planning comparison
passed 4,680 of 6,144 regular common successes within 2% (76.17%
against 95%), and the regular flow status flip remains open. No
numerical configuration has been selected. Full-study admission still
requires qualified bounds across the frozen workload and an approved
feasibility envelope. C4 remains closed until calibration passes and
the owner explicitly approves the full campaign budget. The existing
deterministic travel-versus-force result remains the partial
scientific readout. Owner review is pending.
[Resource decision](RESOURCE_DECISION.json) ·
[Calibration decision](CALIBRATION_DECISION.json) ·
[Budget assumptions](RESOURCE_BUDGET_PROPOSAL.md) ·
[Deterministic result](../V4_8_PHASE_B/CONTINUATION_DECISION.md#deterministic-result-to-retain)
