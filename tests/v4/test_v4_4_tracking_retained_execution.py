"""Retained-source selection and live U->Q->X tracking execution."""

from __future__ import annotations

from dataclasses import dataclass, replace

import pytest

from inequality_mechanisms.audits.v4_4_artifact import V4_4ArtifactError
from inequality_mechanisms.experiments.v4.velocity_tracking import (
    TrackingStartArm,
    _assert_live_start_matches,
    _resolved_arms,
    iter_tracking_run_specs,
    load_tracking_starts,
    run_tracking_scope,
    tracking_selection_record,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    load_velocity_tracking_experiment,
)
from inequality_mechanisms.tracking.cartesian import OperatingBranchTrackingPlant
from inequality_mechanisms.transmission_geometry.snapshot import (
    KinematicGeometrySnapshot,
)


@dataclass(frozen=True)
class _FixedSnapshotPlant:
    snapshot: KinematicGeometrySnapshot

    def snapshot_at(self, _u: object) -> KinematicGeometrySnapshot:
        return self.snapshot


@pytest.fixture(scope="module")
def retained_center_start() -> tuple[
    TrackingStartArm,
    OperatingBranchTrackingPlant,
    KinematicGeometrySnapshot,
]:
    case_id = "span_j1_095_j2_095"
    start = load_tracking_starts((case_id,), ((16, 16),))[0]
    assert start.start_identity["grid_index"] == [16, 16]
    retained = start.arms["fourbar"]
    arm = _resolved_arms((case_id,))[case_id]["fourbar"]
    plant = OperatingBranchTrackingPlant(arm.robot)
    return retained, plant, plant.snapshot_at(retained.snapshot.u)


def test_smoke_selection_resolves_exact_retained_triplets_and_denominator() -> None:
    config = load_velocity_tracking_experiment()
    selected = config["smoke"]
    grids = tuple((int(row[0]), int(row[1])) for row in selected["grid_indices"])
    starts = load_tracking_starts(tuple(selected["case_ids"]), grids)
    assert len(starts) == 8
    assert all(
        set(start.arms) == set(config["common"]["mechanisms"]) for start in starts
    )
    assert all(
        start.start_identity["grid_index"] in selected["grid_indices"]
        for start in starts
    )
    record = tracking_selection_record(config, scope="smoke", starts=starts)
    assert record["expected_base_runs"] == 768
    assert len(record["selection_digest"]) == 64
    specs = list(iter_tracking_run_specs(config, scope="smoke", starts=starts))
    assert len(specs) == 768
    assert len({spec.run_id for _start, spec in specs}) == 768


def test_real_retained_run_uses_typed_terminal_boundary_without_clipping() -> None:
    result = next(run_tracking_scope(scope="smoke", limit=1))
    assert result.failure_code == "domain_boundary_exit"
    assert result.completed_steps == 51
    assert result.attempted_steps == 52
    assert result.terminal_event is not None
    assert result.terminal_event["attempted_u"] != result.terminal_event["accepted_u"]
    assert result.final_t == result.completed_steps * result.spec.dt
    assert len(result.steps) == result.attempted_steps
    assert result.steps[0].command_delta_norm == result.initial_command_jump
    assert result.steps[0].j_xu != result.steps[-1].j_xu


def test_live_start_replay_accepts_only_svd_diagnostic_drift(
    retained_center_start: tuple[
        TrackingStartArm,
        OperatingBranchTrackingPlant,
        KinematicGeometrySnapshot,
    ],
) -> None:
    retained, plant, live = retained_center_start
    assert live.j_u_to_x == retained.snapshot.j_u_to_x
    _assert_live_start_matches(plant, retained)

    diagnostic_drift = replace(
        live,
        rank_u_to_x=replace(
            live.rank_u_to_x,
            singular_values=tuple(
                value * (1.0 + 1e-12) for value in live.rank_u_to_x.singular_values
            ),
            condition_number=(
                None
                if live.rank_u_to_x.condition_number is None
                else live.rank_u_to_x.condition_number * (1.0 + 1e-12)
            ),
        ),
    )
    assert (
        diagnostic_drift.rank_u_to_x.to_dict()
        != retained.snapshot.rank_u_to_x.to_dict()
    )
    _assert_live_start_matches(_FixedSnapshotPlant(diagnostic_drift), retained)


def test_live_start_replay_rejects_rank_policy_and_status_changes(
    retained_center_start: tuple[
        TrackingStartArm,
        OperatingBranchTrackingPlant,
        KinematicGeometrySnapshot,
    ],
) -> None:
    retained, _plant, live = retained_center_start

    component_rank = replace(
        live,
        rank_u_to_q=replace(live.rank_u_to_q, rank=1, full_rank=False),
    )
    with pytest.raises(V4_4ArtifactError, match="U-to-Q rank decision"):
        _assert_live_start_matches(_FixedSnapshotPlant(component_rank), retained)

    changed_tolerance = replace(
        live,
        rank_u_to_x=replace(
            live.rank_u_to_x,
            tolerance=2.0 * live.rank_u_to_x.tolerance,
        ),
    )
    with pytest.raises(V4_4ArtifactError, match="U-to-X rank tolerance"):
        _assert_live_start_matches(_FixedSnapshotPlant(changed_tolerance), retained)

    changed_policy = replace(
        live,
        provenance={
            **live.provenance,
            "rank_tolerance_policy": {
                "mode": "absolute",
                "value": live.rank_u_to_x.tolerance,
            },
        },
    )
    with pytest.raises(V4_4ArtifactError, match="rank-tolerance policy"):
        _assert_live_start_matches(_FixedSnapshotPlant(changed_policy), retained)

    assert retained.snapshot.rank_u_to_x.condition_number is not None
    assert retained.snapshot.rank_u_to_x.condition_number >= 1e6
    changed_status = replace(
        live,
        rank_u_to_x=replace(live.rank_u_to_x, condition_number=1.0),
    )
    with pytest.raises(V4_4ArtifactError, match="physical rank status"):
        _assert_live_start_matches(_FixedSnapshotPlant(changed_status), retained)
