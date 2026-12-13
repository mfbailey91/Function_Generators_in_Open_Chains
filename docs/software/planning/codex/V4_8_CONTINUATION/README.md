# V4.8 final continuation

The December 12 execution plan supplies gates C1 through C5. The
[gate checklist](GATES.json) records their disposition, and
[progress.json](progress.json) and [RUN_LOG.md](RUN_LOG.md) record the
actual work. Owner review is pending.

The remote review base is draft PR #33 at
`b3d4496cb9d8cac6bbb7fa922ed5d4188ea9d8cf`. This branch adopts its
verified descendant `f2c332432118ea6eb6b71deee109db429c55ba36`.
That descendant includes the certification repairs, the five-cell
resource measurement, and the three-attempt mixed diagnostic with
a sealed 1,920-cell archive and full replay. The attached plan's
earlier CPU snapshot is historical. Use the settled campaign ledger
and current profiles for admission.

[Implementation closeout](../V4_8_PHASE_B/IMPLEMENTATION_CLOSEOUT.md) ·
[Verified mixed-pair diagnostic](../V4_8_PHASE_B/PHASE_C_MIXED_RETRY_RESULT.md) ·
[Prior restart handoff](../V4_8_PHASE_B/PHASE_C_HANDOFF.md)

The original scientific matrix, thresholds, archive roots, and cap
govern execution. Only the approved population entry points may
generate campaign data after admission. Read-only checks write their
receipts here. A completed diagnostic does not advance the scientific
fine-calibration cursor.

## Current disposition

The [review handoff](BLOCKER_DECISION.md) records the C3 admission
decision, exact outstanding workload, and options for owner review.
[Resource receipt](RESOURCE_DECISION.json) ·
[Calibration receipt](CALIBRATION_DECISION.json)

The [approved profiling results](APPROVED_PROFILE_RESULT.md) record the
settled diagnostic coverage, charges, and remaining resource gates.

## Repeat the read-only checks

Use the recorded one-thread numerical environment in
[Phase B reproduction](../V4_8_PHASE_B/REPRODUCE.md). Set
`phase_c_retained_calibration` to the verified, materialized corrective
calibration root. For source-specific receipts, use the tested commit
in [progress.json](progress.json).

```sh
packet=docs/software/planning/codex/V4_8_CONTINUATION
python "$packet/audit_campaign_ledger.py" --retained-calibration "$phase_c_retained_calibration"
python "$packet/reconstruct_workload.py" --gates "$packet/GATES.json"
python "$packet/read_observed_costs.py"
python -m pytest -q -p no:cacheprovider tests/v4/test_v4_7_population_cache_parity.py
```

The current allowance is settled in the resource decision. The
rehearsal receipt retains the older Phase B allowance used by that
specific check. Archive verification uses the exact original
checkpoints and the sealed native mixed pair. The tested source has
read-only tooling for those receipts.
[Archive readback commands](../V4_8_PHASE_B/PHASE_C_MIXED_CONTINUATION.md#retry-after-the-watchdog-censor) ·
[Regression partition](verification/regression_repartition.json)
