"""P02 sampled force metrics and direct-curve parity."""

import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.travel_metrics import (
    OutputCurve,
    _q_geometry,
    _refine_q_arc,
    direct_curve,
    replay_curve,
    virtual_power_controls,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
    snapshot_at_shared_q,
    terminal_force,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.path_force import summarize_path_force


def _linear_demand(q, demands, **settings):
    composite = np.repeat(np.eye(2)[None, :, :], len(q), axis=0)
    composite[:, 0, 0] = demands
    return summarize_path_force(q, q, q, composite, (1, 0), **settings)


def test_capacity_quantile_uses_physical_arc_and_keeps_constant_segments():
    q = [[0, 0], [1, 0], [4, 0]]
    metric = _linear_demand(q, [1, 3, 3], loads=[1 / 3, 0.5], arc_quantile=0.9)
    assert metric["lengths"] == {"u": 4.0, "q": 4.0, "x": 4.0}
    assert metric["capacity_arc_quantile"]["value"] == pytest.approx(1.0 / 1.8)
    assert metric["sampled_capacity_minimum"]["value"] == pytest.approx(1.0 / 3.0)
    assert metric["first_weakest_point"]["index"] == 1
    assert metric["first_weakest_point"]["active_actuators"] == [0]
    assert [x["fraction"] for x in metric["arc_fractions_below_load"]] == [0.0, 0.875]


def test_zero_arc_first_point_and_directional_types_are_kept_separately():
    q = [[0, 0]]
    record = _linear_demand(q, [0], loads=[1.0])
    assert record["goal"]["capacity"] == {
        "status": "unbounded_ideal_direction",
        "value": None,
    }
    assert record["goal"]["whole_set_status"] == "unbounded_ideal_direction"
    assert record["capacity_arc_quantile"]["status"] == "undefined_zero_q_arc"
    assert record["arc_fractions_below_load"] == [{"load": 1.0, "fraction": None}]
    assert record["first_weakest_point"]["active_actuators"] == []
    json.dumps(record, allow_nan=False)


def test_singular_set_can_have_finite_signed_ray_and_ideal_arc_has_no_finite_cap():
    path = [[0, 0], [1, 0], [2, 0]]
    with_ideal_tail = _linear_demand(
        path, [1.0, 0.0, 0.0], loads=[1.0], arc_quantile=0.75
    )
    assert (
        with_ideal_tail["capacity_arc_quantile"]["status"]
        == "unbounded_ideal_direction"
    )
    metric = summarize_path_force(
        path,
        path,
        path,
        [[[2.0, 0.0], [0.0, 0.0]]] * 3,
        (-1, 0),
        loads=[1.0],
    )
    assert metric["goal"]["signed_effort"] == [-2.0, 0.0]
    assert metric["goal"]["whole_set_status"] == "unbounded_ideal_direction"
    assert metric["goal"]["capacity"] == {"status": "finite", "value": 0.5}
    assert metric["capacity_arc_quantile"]["value"] == 0.5
    assert not metric["goal"]["unit_load_feasible"]


@pytest.fixture(scope="module")
def mounted_case():
    repo = Path(__file__).resolve().parents[2]
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    case = next(
        row
        for row in realize_mounted_cases(registry)
        if row.case.case_id.endswith("145_j2_145")
    )
    return arms_for_realized(case, L1=1.0, L2=1.0)


def _task(model: Planar2R) -> IntegratedMotionTask:
    q0, q1 = (-0.54, -0.42), (0.55, 0.51)
    return IntegratedMotionTask(
        "fixture",
        q0,
        tuple(model.forward(q0)),
        q1,
        tuple(model.forward(q1)),
        (0.6, -0.8),
        "fixture_path",
        1.0,
        CommonQDomain((-0.66, -0.66), (0.66, 0.66)),
    )


def test_exact_task_ends_unchanged_and_archived_q_polyline_remains_raw(mounted_case):
    model = Planar2R()
    task = _task(model)
    curves = np.asarray([task.q_start, [0.1, -0.1], task.q_goal])
    curves[-1, 0] -= 5e-10
    for arm in mounted_case.values():
        metric = replay_curve(
            arm, task, OutputCurve(curves), loads=[1.0], keep_samples=True
        )
        terminal = terminal_force(
            task, snapshot_at_shared_q(arm.robot, q=task.q_goal, x=task.x_goal)
        )
        assert metric["status"] == "success"
        assert metric["goal"]["q"] == list(task.q_goal)
        assert metric["samples"][-1]["q"] == curves[-1].tolist()
        assert metric["lengths"]["q"] == pytest.approx(
            np.linalg.norm(np.diff(curves, axis=0), axis=1).sum(), abs=2e-15
        )
        assert metric["goal"]["capacity"]["value"] == pytest.approx(
            terminal["directional_capacity"]["value"], abs=2e-9
        )
        assert metric["goal"]["signed_effort"] == pytest.approx(
            terminal["unit_force_actuator_effort"], abs=2e-9
        )


def test_both_direct_curves_keep_endpoints_and_only_native_input_is_exact_chord(
    mounted_case,
):
    task = _task(Planar2R())
    native = mounted_case["fourbar"]
    input_line = direct_curve(native, task, "input_linear", n_samples=64)
    output_line = direct_curve(native, task, "output_linear", n_samples=64)
    assert input_line is not None and output_line is not None
    assert not np.allclose(input_line.q, output_line.q, atol=1e-6)
    assert np.array_equal(
        np.asarray(input_line.q)[[0, -1]], [task.q_start, task.q_goal]
    )
    for arm in mounted_case.values():
        input_row = replay_curve(
            arm, task, input_line, loads=[1.0], common_duration=3.0
        )
        output_row = replay_curve(arm, task, output_line, loads=[1.0])
        assert input_row["status"] == output_row["status"] == "success"
        assert {k: v for k, v in input_row["goal"].items() if k != "index"} == {
            k: v for k, v in output_row["goal"].items() if k != "index"
        }
        assert (
            input_row["refinement"]["physical_model"]
            == "sampled_q_polyline_of_input_linear_curve"
        )
        assert input_row["refinement"]["additional_sample_count"] > 0
        if arm is native:
            assert input_row["lengths"]["u"] == pytest.approx(
                input_line.reference_u_chord
            )
            assert (
                input_row["certified_input_linear_actuator_length"]
                == input_line.reference_u_chord
            )
            assert output_row["lengths"]["u"] > input_line.reference_u_chord
        else:
            assert "certified_input_linear_actuator_length" not in input_row
        assert input_row["timing"]["common_duration"]["duration"] == 3.0


def test_typed_failures_and_explicit_stationary_timing(mounted_case):
    arm = mounted_case["fourbar"]
    task = _task(Planar2R())
    bad = replay_curve(
        arm, task, OutputCurve([task.q_start, (2.0, 1.0), task.q_goal]), loads=[1.0]
    )
    assert bad["status"] == "outside_common_q"
    assert bad["invalid_sample_indices"] == [1]
    bad = replay_curve(arm, task, OutputCurve([task.q_start, (0.2, 0.3)]), loads=[1.0])
    assert bad["status"] == "q_endpoint_mismatch"
    still = dataclasses.replace(task, q_goal=task.q_start, x_goal=task.x_start)
    curve = direct_curve(arm, still, "input_linear", n_samples=32)
    assert curve is not None
    row = replay_curve(arm, still, curve, loads=[1.0], common_duration=1.5)
    assert row["status"] == "success"
    assert row["lengths"] == {"u": 0.0, "q": 0.0, "x": 0.0}
    assert row["timing"]["common_duration"]["duration"] == 1.5
    assert row["timing"]["common_duration"]["actuator_rate_peak_each_axis"] == [
        0.0,
        0.0,
    ]


def test_finite_difference_power_and_scalar_kinematics_independently(mounted_case):
    model = Planar2R()
    q = np.asarray([[-0.5, -0.2], [0.0, 0.0], [0.2, 0.4]])
    x, jac = _q_geometry(model, q)
    assert x == pytest.approx(np.stack([model.forward(row) for row in q]))
    assert jac == pytest.approx(np.stack([model.jacobian(row) for row in q]))
    for arm in mounted_case.values():
        assert virtual_power_controls(arm, _task(model).domain, seed=491601)["passed"]


def test_common_arc_grid_keeps_raw_corners_duplicate_samples_and_new_targets():
    q = np.array([[0.0, 0.0], [1.0, 0.0], [1.0, 0.0], [1.0, 3.0]])
    refined, original_indices = _refine_q_arc(q)
    assert np.array_equal(refined[original_indices], q)
    assert np.allclose(
        refined, [[0, 0], [1, 0], [1, 0], [1, 1 / 3], [1, 5 / 3], [1, 3]]
    )
    assert np.linalg.norm(np.diff(refined, axis=0), axis=1).sum() == pytest.approx(4.0)
