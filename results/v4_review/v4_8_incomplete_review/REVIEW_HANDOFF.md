# V4.8 completion review handoff

The execution disposition is `incomplete_execution`. Owner review and acceptance remain pending.

The handoff SHA-256 is `bdb7d805531f67c029d4d7b510aa8528320b0a322032d61f92a006f3e168a887`. Scientific conclusions remain `claim_specific`. The disposition counts are `{"qualified": 27}`.

## Exact source and evidence identities

| Identity | SHA-256 |
| --- | --- |
| claim_ledger_sha256 | `81e04e1a1f72e8654cf7c704ef7b26bfae6a3441a69d670ccfd278bc87c67bd4` |
| confirmation_sha256 | `not present` |
| inventory_sha256 | `9e4d1279d817e5f0ccc3e86987a00107053e41d90c6da69f94b82cf974d2ad8d` |
| joint_denominators_sha256 | `7b01ba43b15d0c62b302a1aec31551dbe1bbf4453037c388e730706c2927b58f` |
| readout_sha256 | `155fabb6fe7fc796bd34e487a971b90a3c6cff6b524f3cea07907f1d5c567305` |
| refinement_sha256 | `not present` |
| report_identity | `1c28089f6fe32e1210ba0b973dd82885a67526a8d9f59d9250ce7db2ae8a2acd` |

## Exact status and denominator handoff

The inventory status counts are `{"historical": 14, "incomplete_execution": 1, "verified_complete": 7}`. The pending evidence roles are `["paired_population_and_confirmation"]`.

The joint comparison matrix contains 36 / 36 rows. It reports 39168 attempted comparisons, 25644 jointly defined, 12802 asymmetrically defined, and 722 with neither defined. The status counts are `{"defined/finite": 6528, "domain_boundary_exit/domain_boundary_exit": 490, "domain_boundary_exit/stalled": 2, "domain_boundary_exit/success": 42, "domain_boundary_exit/timeout": 230, "ok/domain_boundary_exit": 1850, "ok/stalled": 908, "ok/success": 296, "ok/timeout": 9238, "success/domain_boundary_exit": 764, "success/finite": 6528, "success/ok": 12292}`.

| Bank | Rows | Attempted | Joint | Asymmetric | Neither | Statuses |
| --- | --- | --- | --- | --- | --- | --- |
| application | 18 | 19584 | 13242 | 6342 | 0 | `{"defined/finite": 3264, "ok/domain_boundary_exit": 734, "ok/stalled": 596, "ok/success": 186, "ok/timeout": 5012, "success/finite": 3264, "success/ok": 6528}` |
| neutral | 18 | 19584 | 12402 | 6460 | 722 | `{"defined/finite": 3264, "domain_boundary_exit/domain_boundary_exit": 490, "domain_boundary_exit/stalled": 2, "domain_boundary_exit/success": 42, "domain_boundary_exit/timeout": 230, "ok/domain_boundary_exit": 1116, "ok/stalled": 312, "ok/success": 110, "ok/timeout": 4226, "success/domain_boundary_exit": 764, "success/finite": 3264, "success/ok": 5764}` |

The independent confirmation inventory records 0 claims and 0 heldout pairs. The status counts are `{}`.

The numerical refinement inventory records 0 heldout pairs and 0 claim-sensitivity rows. The column results are `{}`.

## Review checklist

- [ ] **uqx_maps_and_jacobians** (`blocked_by_incomplete_execution`) — Reconstruct selected U/Q/X maps and Jacobians from serialized mechanisms. Evidence required for review is Serialized mechanism rows, validation replay, and Jacobian audit records.
- [ ] **paired_task_reference_equality** (`blocked_by_incomplete_execution`) — Challenge paired physical-task and reference equality across every arm. Evidence required for review is Task-bank identities, pair joins, mounts, references, and normalization fields.
- [ ] **representative_quantities** (`blocked_by_incomplete_execution`) — Recompute representative force, velocity, and inverse-demand quantities. Evidence required for review is Canonical source rows, policies, units, rank/status fields, and exact IDs.
- [ ] **trajectory_metrics** (`blocked_by_incomplete_execution`) — Recompute tracking and flow metrics from retained trajectories. Evidence required for review is Lossless trajectory records, integration policies, terminal codes, and summaries.
- [ ] **population_estimators** (`blocked_by_incomplete_execution`) — Rebuild population estimates, denominators, and confidence intervals. Evidence required for review is Frozen paired matrix, failure rows, stratum weights, and estimator configuration.
- [ ] **headline_traceability** (`blocked_by_incomplete_execution`) — Trace each headline figure, table, and claim to exact retained records. Evidence required for review is Claim ledger, readout rows, figure catalogs, table rows, and source digests.
- [ ] **ui_and_join_observation** (`blocked_by_incomplete_execution`) — Observe retained HTML joins, paired scales, labels, legends, keyboard use, and empty/error states. Evidence required for review is Canonical inspector and a record of observed browser interactions.
- [ ] **preservation_and_resume** (`blocked_by_incomplete_execution`) — Verify predecessor preservation and fail-closed reproduction/resume dispatch. Evidence required for review is Protected-root checks, source/evidence commits, manifests, failed audits, and resume identities.

Complete the open checklist using the recorded browser observations, independent replay, and scientific audit.

## Reproduction, verification, and resume commands

```text
python scripts/reproduce_v4_8.py validate --output /ABSOLUTE/FRESH/DISJOINT/validation
python scripts/reproduce_v4_8.py verify-validation --root /ABSOLUTE/validation
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.4-study
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.5-study
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.6-study
python scripts/reproduce_v4_8.py verify-evidence --campaign v4.7-population
python scripts/reproduce_v4_8.py inspect-resume --campaign <explicit-selector>
python scripts/reproduce_v4_8.py resume --campaign <same-explicit-selector>
python scripts/generate_v4_8_trade_space_closeout.py --verify
python scripts/generate_v4_8_trade_space_closeout.py --verify-partial --output /ABSOLUTE/PARTIAL
python scripts/reproduce_v4_8.py render --output /ABSOLUTE/FRESH/DISJOINT/report
```

## Next-extension disposition

Every extension is deferred until incomplete execution is resolved.
