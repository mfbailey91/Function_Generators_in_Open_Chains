# V4.4 implementation roadmap

Use [ACTIVE_SPRINT.md](../../ACTIVE_SPRINT.md) for current authorization and [the sprint](SPRINT_V4_4_VELOCITY_DIFFERENTIAL_IK.md) for acceptance. [ADR-033](../../../architecture/adr/ADR-033-normalized-velocity-and-explicit-inverse-policies.md) owns the scientific policy.

**2026-12-08 execution amendment:** The owner authorized the [continuous V4.8
completion mission](../../codex/V4_8_COMPLETION/README.md). Repair the [five later
V4.4 findings](../../codex/V4_8_COMPLETION/KNOWN_V4_4_FINDINGS.md), finish tracking,
and advance after internal gates. Prior separate-activation holds do not apply
to this mission. Historical result roots remain frozen.

## 1. Accept the instantaneous slice

Review `metrics/velocity.py` and the 60-row retained-source consumer. Check support versus ray speed, raw versus inherited-rank maps, weighted minimum norm, positive-damping DLS, and the requested/commanded distinction. Run:

```bash
python scripts/check_v4_3a_quality.py
python scripts/check_v4_4_quality.py
pytest -q tests/v4/test_v4_4_velocity.py tests/v4/test_v4_4_smoke.py
pytest -q
```

Use the retained smoke's `index.html`, records, and manifest for review. Do not rerun generation into its occupied tree. The production script is `scripts/generate_v4_4_velocity_smoke.py`; it requires a clean source commit and an absent or empty authorized result root. Verification is read-only and can be repeated.

## 2. Extend the same objects to the intrinsic atlas — V4-404

Consume all 17 cases through the existing frozen-row adapter. Add a distinct guarded atlas root and schema before generation. Preserve every source row and the physical pairing key. Show true-scale common-axis polygons, direction-specific support and ray-speed fields, actuator demand, physical rank/conditioning, and explicit diagnostic views. Provide cell inspection and paired differences from canonical data, not recomputed browser geometry. Regular scales must not be flattened by near-singular extremes.

Production entry points: `scripts/generate_v4_4_velocity_atlas.py` writes only `results/v4_review/v4_4_intrinsic_velocity_atlas/` from a clean source into an empty root. The smoke package remains frozen and is refused by atlas preflight. V4-404 is retained; see [atlas readout](../../../architecture/notes/V4_4_INTRINSIC_VELOCITY_ATLAS_READOUT.md).

Accept analytic controls and complete counts first. Generate only from a clean source commit, then verify independently and retain evidence separately.

## 3. Specify tracking before building it — V4-405

Accepted in [ADR-034](../../../architecture/adr/ADR-034-cartesian-tracking-task-and-integration-contract.md) and frozen as `configs/v4/velocity_tracking_contract_v1.json` with loader `experiments/v4/velocity_tracking_contract.py`. Declared Cartesian paths, start matching, timing/refinement, feedforward/feedback, domain-boundary handling, failure taxonomy, and the damping/rate-policy factorial are locked. No tracking result root was written.

The instantaneous smoke is not a tracking benchmark. Do not infer RMS error, temporal stability, or command continuity from it.

## 4. Implement, compare, and close — V4-406–V4-409

Implement the runner against the effective contract; add analytic and timestep controls; then run paired tasks and summarize requested versus achieved motion. Review the independent artifact verifier and all visual semantics. Keep source and evidence commits separate, publish the exact source and package digests, and rerun regression gates on the committed closeout. The 2026-12-08 mission authorizes automatic continuation to V4.5 after these gates; reset authorization only at the V4.8 handoff.

## V4.3B acceptance dependency

The [acceptance addendum](../../../architecture/notes/V4_3B_ACCEPTANCE_ADDENDUM.md) records the remaining verifier and diagnostic-selector fixes after the frozen B package. It preserves the original B files and numerical diagnostics. Do not regenerate B to make its frozen HTML look like newer source.

**V4-406 interpretation guard:** Before a tracking runner or retained smoke,
load the accepted V4-405 contract together with the new exact-validated
`configs/v4/velocity_tracking_task_conventions_v1.json` through
`velocity_tracking_tasks.load_effective_tracking_contract()`. Use its
`common_physical` mode for the paired same-reference study and retain
`capability_normalized` only as a separately labeled comparison. Use the
start-continuous, arc-length-normalized `circle_ccw` reference helper.
Run `pytest -q tests/v4/test_v4_4_tracking_tasks_406.py` and the scoped
V4.4 quality gate first. This patch is a V4-406 contract/test correction,
not V4-406 runner/evidence acceptance. V4.5 follows the V4.4 internal closeout
gate under the new mission authorization.
