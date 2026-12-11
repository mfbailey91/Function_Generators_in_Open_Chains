# V4.8 completion review

The mission is in `incomplete_execution`. V4.4–V4.6 passed their internal
gates. V4.7 retained two calibration rungs. The required finer rung
projects CPU use beyond the accepted allowance. The V4.8 partial review reconstructs
the deterministic evidence and its claim limits. Owner review is pending.

- [Research report](../../../../results/v4_review/v4_8_incomplete_review/RESEARCH_REPORT.md)
  and [review handoff](../../../../results/v4_review/v4_8_incomplete_review/REVIEW_HANDOFF.md)
- [Trade-space inspector](../../../../results/v4_review/v4_8_incomplete_review/inspector/index.html)
  and [claim ledger](../../../../results/v4_review/v4_8_incomplete_review/claims.json)
- [Mission progress](../../planning/codex/V4_8_COMPLETION/progress.json)
  and [execution log](../../planning/codex/V4_8_COMPLETION/RUN_LOG.md)

## Evidence available for review

| Stage | Disposition | Retained scope |
| --- | --- | --- |
| V4.4 | Internally complete | Corrective atlas over 17 cases and full tracking study with 40,800 trajectories and 3,794,474 retained steps |
| V4.5 | Internally complete | 2,754 primary continuous-flow trajectories and 612 finer runs, with 247 converged and 59 event-sensitive refinement comparisons |
| V4.6 | Internally complete | Frozen neutral and application banks, 2,176 case tasks, 45,696 native policy cells, and 8,928 supplemental OMPL attempts |
| V4.7 | Incomplete | Eight calibration pairs at each of two resolutions, 39,936 retained cells, and 312 direct live-geometry replays |
| V4.8 | Partial review | Verified deterministic cross-column joins, scoped claims, report, inspector, and bounded reproduction |

The [evidence inventory](../../../../results/v4_review/v4_8_incomplete_review/evidence_inventory.json)
and [verification records](../../../../results/v4_review/v4_8_incomplete_review/verification_records.json)
identify the exact source, evidence and verifier revisions and file digests
for the seven accepted packages.

The V4.4 corrections have executable regression controls.

| Finding | Independent regression control |
| --- | --- |
| F44-01 near-singular bounded quantities | Recompute physical status and reject altered bounded quantities. [Verifier tests](../../../../tests/v4/test_v4_4_artifact_f44_01.py) |
| F44-02 grid identity reassociation | Reject exchanged grid identities even when the source snapshots remain valid. [Atlas tests](../../../../tests/v4/test_v4_4_atlas_f44_02_03.py) |
| F44-03 inspector transport | Check browser transport against each canonical stored record. [Atlas tests](../../../../tests/v4/test_v4_4_atlas_f44_02_03.py) |
| F44-04 status-map orientation | Check the displayed coordinate layout against its indexed grid. [View tests](../../../../tests/v4/test_v4_4_visualization_f44_04_05.py) |
| F44-05 paired inspector coverage | Exercise the required comparison cells, statuses, and controls. [View tests](../../../../tests/v4/test_v4_4_visualization_f44_04_05.py) |

The [findings register](../../planning/codex/V4_8_COMPLETION/KNOWN_V4_4_FINDINGS.md)
and the mission log describe the original defects and their corrective
atlas acceptance.

## Scientific scope

The shared planar map is `U → Q → X`, with `J_xu = J_f J_g`. The retained
comparisons distinguish actuator travel, velocity and inverse demand, force
pullback, and flow mobility. Equal physical tasks and their direction
witnesses stay paired between arms. Neutral and application-conditioned
outcomes retain separate denominators, and normalized tracking stays
separate from common-physical tracking.

V4.6 showed different coverage by policy and bank. Gearbox-only successes
under unit-force demand occurred for 282 neutral and 676 application case
tasks. The U-Euclidean flow comparisons had one neutral and 13 application
joint successes, which limits continuous comparisons among successful runs.
The packet's V4.6 estimates apply to the frozen task banks and 17 cases.
Population effects, descriptor confirmation, and a dimensional extension
decision remain open.

## Open population work

Tracking passed the adjacent calibration checks in 2,899 of 2,899 regular
common successes. Planning met its per-row tolerance for 4,680 of 6,144
eligible results, below the required 95%. Flow had one unexplained regular
stall-to-timeout status flip. The frozen rule therefore requests 6,144
planning and 9,216 flow fine cells.

The retained campaign and read-only replay consumed 56,607.685608 CPU
seconds. Fine calibration and its verification project a total of
120,794.605474 CPU seconds under the implemented resource rule, beyond
the 86,400-second ceiling. Fine calibration, pilot and pilot replay,
production, heldout confirmation, and heldout refinement remain unexecuted.
The population task banks and cohort assignments remain frozen.
[Calibration receipts](../../planning/codex/V4_8_COMPLETION/verification/v4_7_calibration_prefix/README.md)
[Exact archive recovery](../../../../results/v4_review/v4_7_calibration_prefix_transport/README.md)

## Reproduce the retained review

The packet generator and verifier used source
`8bab6b2f5c0a543550dae9c1de5f8e999d466e0f` on a clean checkout. Use the
retained Python and package versions in the
[environment record](../../../../results/v4_review/v4_8_incomplete_review/environment.json).

Export the two review directories from the evidence commit into a new
directory before switching a separate clean checkout to the source
revision. The verifier requires the exact generating commit and the
frozen progress record from that commit.

```sh
v48_export=$(mktemp -d)
v48_export=$(cd "$v48_export" && pwd -P)
git archive HEAD results/v4_review/v4_8_incomplete_review \
  results/v4_review/v4_8_bounded_validation | tar -xf - -C "$v48_export"
```

Run the following commands from the clean V4.8 source checkout using
the retained environment.

```sh
export PYTHONPATH="$PWD/src"
python scripts/generate_v4_8_trade_space_closeout.py --verify-partial \
  --output "$v48_export/results/v4_review/v4_8_incomplete_review"
python scripts/reproduce_v4_8.py verify-validation \
  --root "$v48_export/results/v4_review/v4_8_bounded_validation"
```

To rebuild the deterministic packet into a fresh destination, run
`python scripts/generate_v4_8_trade_space_closeout.py --partial --output PATH`.
Use a canonical absolute path outside the checkout. The small validation
command replays one retained physical witness through all three arms.
[Execution runbook](../../planning/codex/V4_8_COMPLETION/EXECUTION_RUNBOOK.md)

## Verification

The independent renderer replay checked 405 inventoried files, 6,528 joined arm/task rows, and 27 deterministic claims. The full committed-source regression passed 2,262 tests. The bounded three-arm replay and the actual browser review passed.
[Verification receipt](../../planning/codex/V4_8_COMPLETION/verification/v4_8_incomplete_review.json)

The review packet files digest is `7e60bb142e6b5afd7bc583216bd949aa0935c0c6cd3755aa9fbd35775349ff9a`.
