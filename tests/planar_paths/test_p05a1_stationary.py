"""Stationary endpoints require a physical effort certificate."""

import math
from dataclasses import replace

import numpy as np
import pytest

from inequality_mechanisms.adapters import planar_2r_operating_branch_robot
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    evaluate_loss_task,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import P05A_STUDY_ID
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.mechanisms import unit_gearbox_branch
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossModel,
    prepare_loss_edges,
)


def _fixture(force):
    q = (0.0, 0.0)
    x = (2.0, 0.0)
    direction = (0.0, 1.0)
    box = CommonQDomain((-1.0, -1.0), (1.0, 1.0))
    branch = unit_gearbox_branch(2, input_lower=box.lower, input_upper=box.upper)
    robot = planar_2r_operating_branch_robot(branch, planar_fk=Planar2R(1.0, 1.0))
    arm = AtlasArm("identity_on_shared_q", branch, robot, {})
    task = IntegratedMotionTask("stationary", q, x, q, x, direction, "q-line", 1.0, box)
    arrays = {
        "q": np.array([q, (0.1, 0.0)]),
        "directed_edges": np.array([[0, 1], [1, 0]], dtype=np.int64),
        "endpoints": np.array([0, 0], dtype=np.int64),
        "travel": np.array([[0.1, 0.1]]),
        "b_nodes": np.ones(2, bool),
        "b_edges": np.ones(2, bool),
        "node_valid": np.ones(2, bool),
        "nominal": np.array([[2.0, 2.0]]),
        "node_nominal": np.array([[2.0, 2.0 * np.cos(0.1)]]),
    }
    config = {
        "study_id": P05A_STUDY_ID,
        "p04_losses": {
            "force_magnitude": force,
            "winding_coefficients": [1.0, 1.0],
            "viscous_coefficients": [0.05, 0.05],
            "q_feed": 0.10,
            "timed_sensitivity": {"duration_factor": 1.5},
        },
        "robot": {
            "effort_box_each_axis": [1.0, 1.0],
            "loss_model_rate_box_each_axis": [1.0, 1.0],
        },
    }
    return q, arm, task, arrays, config


@pytest.mark.parametrize(
    ("force", "point_status", "fixed_status", "timed_status", "reason"),
    [
        (
            0.25,
            "certified_feasible",
            "zero_motion",
            "zero_motion",
            "certified_stationary",
        ),
        (
            0.5,
            "unresolved_limit",
            "unresolved_feasibility",
            "unresolved",
            "unresolved_stationary_effort",
        ),
        (
            0.501,
            "certified_infeasible_effort",
            "infeasible",
            "infeasible",
            "proven_stationary_effort_failure",
        ),
    ],
)
@pytest.mark.parametrize("mode", ["dense", "streamed", "timed_only"])
def test_zero_motion_uses_the_actual_static_effort(
    force,
    point_status,
    fixed_status,
    timed_status,
    reason,
    mode,
):
    q, arm, task, arrays, config = _fixture(force)
    direct = prepare_loss_edges(arm, [q], [q], task.direction, edge_n_samples=16)
    evaluated = direct.evaluate(0.0, LossModel(force_magnitude=force))
    from inequality_mechanisms.metrics.quasistatic_losses import LossStatus

    assert LossStatus(int(evaluated.status[0])).name.lower() == point_status
    assert evaluated.effort_upper[0][0] == pytest.approx(2.0 * force)

    records = evaluate_loss_task(
        arrays,
        {arm.mechanism_id: arm},
        task,
        config,
        edge_n=16,
        ticks=128,
        sensitivities=False,
        timelines=True,
        timing_engine=None if mode == "dense" else StreamedTiming(),
        primary_loss=mode != "timed_only",
    )
    assert {row["domain"] for row in records} == {"historical_b", "full_paired"}
    for row in records:
        if mode != "timed_only":
            assert row["direct_output_linear"]["status"] == point_status
            assert row["status"] == fixed_status
            if fixed_status == "zero_motion":
                assert row["loss_route"]["q_vertices"] == [list(q)]
                assert row["loss_route"]["path"] == [0]
                assert row["loss_route"]["loss"] == row["loss_route"]["duration"] == 0
                assert row["torque_speed"]["status"] == "zero_motion"
            else:
                assert row["loss_route"] is None
                assert row["direct_output_linear"]["loss"] is None
        assert set(row["timed"]) == {"with_waits", "no_waits"}
        for timed in row["timed"].values():
            assert timed["status"] == timed_status
            assert (
                row["evaluated_edge_samples"] == timed["evaluated_edge_samples"] == 16
            )
            assert timed["steps"] == []
            assert timed["stationary_point"]["q"] == list(q)
            assert timed["stationary_point"]["status"] == point_status
            assert timed["p05a_reachability"]["reason"] == reason
            if timed_status == "zero_motion":
                assert timed["q_vertices"] == [list(q)]
                assert (
                    timed["horizon_ticks"]
                    == timed["move_ticks"]
                    == timed["wait_ticks"]
                    == 0
                )
                assert timed["loss"] == timed["duration"] == 0
            else:
                assert timed["loss"] is None
                assert timed["optimistic_loss"] is None
                assert timed["move_ticks"] is None


def test_positive_time_wait_cost_and_moving_solver_provenance():
    q, arm, task, arrays, config = _fixture(0.25)
    goal = (0.1, 0.0)
    task = replace(task, q_goal=goal, x_goal=(2 * math.cos(0.1), 2 * math.sin(0.1)))
    arrays["endpoints"] = np.array([0, 1], dtype=np.int64)
    events = []
    rows = evaluate_loss_task(
        arrays,
        {arm.mechanism_id: arm},
        task,
        config,
        edge_n=16,
        ticks=8,
        sensitivities=False,
        timelines=False,
        timing_engine=StreamedTiming(edge_block_size=1),
        emit=events.append,
    )
    assert len(rows) == 2
    preparation = [
        event for event in events if event.get("phase") == "wait_cost_preparation"
    ]
    assert len(preparation) == 2
    assert all(e["completed"] and e["wait_cells_evaluated"] == 2 for e in preparation)
    replays = {
        (e["domain"], e["policy"]): e
        for e in events
        if e.get("phase") == "timing_witness_replay"
    }
    assert len(replays) == 4
    for row in rows:
        assert row["evaluated_edge_samples"] == 16
        for mode, timed in row["timed"].items():
            assert timed["evaluated_edge_samples"] == 16
            assert timed["status"] == "success"
            assert timed["horizon_ticks"] == 8
            assert timed["duration"] == pytest.approx(1.5)
            assert timed["loss"] == pytest.approx(
                math.fsum(step["loss"] for step in timed["steps"])
            )
            replay = replays[row["domain"], mode]
            assert replay["completed"]
            assert replay["move_cells_evaluated"] == sum(
                step["edge_index"] is not None for step in timed["steps"]
            )
            assert replay["wait_cells_evaluated"] == timed["wait_ticks"]
            if mode == "no_waits":
                assert timed["wait_ticks"] == 0
    hold = prepare_loss_edges(arm, [q], [q], task.direction, edge_n_samples=16)
    assert hold.evaluate(0.5, LossModel()).copper[0] == pytest.approx(0.15625)


def test_streamed_wait_preparation_accounting_survives_partial_failure(monkeypatch):
    from inequality_mechanisms.experiments.planar_paths import loss_study

    _, arm, task, arrays, config = _fixture(0.25)
    goal = (0.1, 0.0)
    task = replace(task, q_goal=goal, x_goal=(2 * math.cos(0.1), 2 * math.sin(0.1)))
    arrays["endpoints"] = np.array([0, 1], dtype=np.int64)
    calls = []
    events = []
    evaluate = loss_study._timeout_cost

    def fail_second(constraints, dt, indices):
        calls.append(len(indices))
        if len(calls) == 2:
            raise ValueError("injected block failure")
        return evaluate(constraints, dt, indices)

    monkeypatch.setattr(loss_study, "_timeout_cost", fail_second)
    with pytest.raises(ValueError, match="injected block failure"):
        evaluate_loss_task(
            arrays,
            {arm.mechanism_id: arm},
            task,
            config,
            edge_n=16,
            ticks=8,
            sensitivities=False,
            timelines=False,
            timing_engine=StreamedTiming(edge_block_size=1),
            emit=events.append,
        )
    assert calls == [1, 1]
    (prep,) = [
        entry for entry in events if entry.get("phase") == "wait_cost_preparation"
    ]
    assert prep["wait_cells_attempted"] == 2
    assert prep["wait_cells_evaluated"] == 1
    assert prep["completed"] is False
