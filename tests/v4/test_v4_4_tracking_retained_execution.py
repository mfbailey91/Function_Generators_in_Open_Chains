"""Retained-source selection and live U->Q->X tracking execution."""

from __future__ import annotations

import copy
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from numpy.typing import ArrayLike

from inequality_mechanisms.audits import v4_4_tracking_artifact as audit
from inequality_mechanisms.audits.v4_4_artifact import V4_4ArtifactError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.v4 import velocity_tracking_artifact as writer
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
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    PRIMARY_MODE,
    load_effective_tracking_contract,
)
from inequality_mechanisms.tracking.cartesian import (
    OperatingBranchTrackingPlant,
    TrackingPolicy,
    TrackingRunSpec,
    run_cartesian_tracking,
)
from inequality_mechanisms.transmission_geometry.differential import rank_report
from inequality_mechanisms.transmission_geometry.snapshot import (
    METRIC_STATUS_AVAILABLE,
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


class _AnalyticTrackingPlant:
    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        identity = ((1.0, 0.0), (0.0, 1.0))
        jacobian = ((1.0, 0.0), (0.0, 1e-12))
        rank = rank_report(jacobian)
        x, y = np.asarray(u, dtype=np.float64)
        state = float(x), float(y)
        return KinematicGeometrySnapshot(
            u=state,
            q=state,
            x=(state[0], state[1] * 1e-12),
            j_u_to_q=identity,
            j_q_to_x=jacobian,
            j_u_to_x=jacobian,
            rank_u_to_q=rank_report(identity),
            rank_q_to_x=rank,
            rank_u_to_x=rank,
            actuator_weight=identity,
            actuator_metric_on_q=identity,
            mobility_on_q=identity,
            mobility_on_x=((1.0, 0.0), (0.0, 1e-24)),
            metric_status=METRIC_STATUS_AVAILABLE,
            provenance={"fixture": "analytic_diagonal"},
        )


def test_complete_analytic_tracking_package_checks_condition_diagnostics(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = {"case_id": "analytic", "q_sample_id": "origin", "grid_index": [0, 0]}
    mechanism = "identity_on_shared_q"
    policy = TrackingPolicy("exact", "report_only")
    spec = TrackingRunSpec(
        run_id="analytic-diagonal",
        mechanism_id=mechanism,
        mode=PRIMARY_MODE,
        path_id="axis_x",
        start_identity=start,
        start_u=(0.0, 0.0),
        start_x=(0.0, 0.0),
        isotropic_speeds={mechanism: 0.2},
        policy=policy,
        dt=0.01,
        duration=0.03,
    )
    plant = _AnalyticTrackingPlant()
    contract = load_effective_tracking_contract()
    raw = run_cartesian_tracking(plant, spec, contract).to_dict(include_steps=True)
    assert raw["failure_code"] == "ok"
    assert len(raw["steps"]) == 3
    assert all(step["physical_status"] == "near_singular" for step in raw["steps"])

    config = copy.deepcopy(load_velocity_tracking_experiment())
    config["smoke"].update(
        case_ids=[start["case_id"]],
        grid_indices=[start["grid_index"]],
        policy_ids=[policy.policy_id],
        expected_base_runs=1,
    )
    config["common"].update(
        mechanisms=[mechanism],
        modes=[spec.mode],
        paths=[spec.path_id],
        duration=spec.duration,
    )
    mission = audit.load_mission_registry(audit._REPO_ROOT)
    inputs = writer.tracking_campaign_inputs(config, scope="smoke")
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest=inputs.config_digest,
        bank_digest=inputs.bank_digest,
        task_digest=inputs.task_digest,
        campaign_id=inputs.campaign_id,
    )
    # Use an isolated analytic source. The real writer creates all shards,
    # hashes and the manifest, and the real verifier reads them back.
    for module in (writer, audit):
        monkeypatch.setattr(
            module, "load_velocity_tracking_experiment", lambda *a, **k: config
        )
        monkeypatch.setattr(module, "load_tracking_starts", lambda *a: ())
    monkeypatch.setattr(audit, "_verify_source_revision", lambda *a: None)
    monkeypatch.setattr(
        audit, "iter_tracking_run_specs", lambda *a, **k: [(None, spec)]
    )
    monkeypatch.setattr(
        audit,
        "_resolved_arms",
        lambda *a: {start["case_id"]: {mechanism: SimpleNamespace(robot=plant)}},
    )
    monkeypatch.setattr(audit, "OperatingBranchTrackingPlant", lambda robot: robot)
    monkeypatch.setattr(
        writer,
        "preflight_fresh_generation",
        lambda *a, **k: SimpleNamespace(
            identity=identity, mission_id=mission.mission_id
        ),
    )
    monkeypatch.setattr(
        writer,
        "preflight_resume_generation",
        lambda *a, **k: SimpleNamespace(
            missing_shards=[SimpleNamespace(shard_id=writer._FINAL_SHARD_ID)]
        ),
    )

    def write_package(name: str, row: dict[str, Any]) -> Path:
        root = tmp_path / name
        root.mkdir()
        monkeypatch.setattr(writer, "_validated_case_records", lambda **k: iter([row]))
        package = writer.generate_velocity_tracking_package(
            scope="smoke", repo_root=root
        )
        return Path(package["output"])

    authentic = write_package("authentic", raw)
    verified = audit.verify_v4_4_tracking_artifact(authentic)
    assert verified["n_runs"] == 1
    assert verified["retained_step_records"] == 3

    mutated = copy.deepcopy(raw)
    report = mutated["steps"][1]["rank_reports"]["u_to_x"]
    report["singular_values"][-1] = 1e-15
    report["condition_number"] = 1e15
    assert report["rank"] == 2
    assert mutated["steps"][1]["physical_status"] == "near_singular"
    package = write_package("mutated", mutated)
    for deep in (False, True):
        with pytest.raises(V4_4ArtifactError, match="u_to_x singular values mismatch"):
            audit.verify_v4_4_tracking_artifact(package, deep=deep)

    condition_only = copy.deepcopy(raw)
    condition_only["steps"][1]["rank_reports"]["u_to_x"]["condition_number"] = 1e15
    package = write_package("condition-only", condition_only)
    with pytest.raises(V4_4ArtifactError, match="u_to_x condition number mismatch"):
        audit.verify_v4_4_tracking_artifact(package)
