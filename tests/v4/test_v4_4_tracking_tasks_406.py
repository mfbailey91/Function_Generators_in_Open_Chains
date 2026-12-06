"""V4-406 analytical controls for task identity and circle geometry (no runner)."""

from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.audits.v4_4_artifact import V4_4ArtifactError, strict_json
from inequality_mechanisms.experiments.v4 import velocity_tracking_tasks as tasks
from inequality_mechanisms.experiments.v4.velocity_tracking_contract import (
    default_tracking_contract,
    load_tracking_contract,
)

ARMS = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
START = {"case_id": "analytic_control", "q_sample_id": "origin", "grid_index": [0, 0]}
X0 = (3.0, -2.0)
SPEEDS = {"fourbar": 0.5, "span_matched_gearbox": 1.5, "identity_on_shared_q": 1.0}


def _ref(effective, arm, path, t, *, mode="common_physical", speeds=SPEEDS):
    return tasks.tracking_reference_at(
        effective,
        mode=mode,
        mechanism_id=arm,
        path_id=path,
        start_x=X0,
        isotropic_speeds=speeds,
        start_identity=START,
        t=t,
    )


@pytest.fixture
def effective_contract():
    return tasks.load_effective_tracking_contract()


def test_v4_405_remains_accepted_and_overlay_matches_exact_json(effective_contract):
    assert load_tracking_contract() == default_tracking_contract()
    assert effective_contract["v4_405"]["paths"]["scale_rule"] == (
        "isotropic_speed_times_duration"
    )
    assert effective_contract["v4_406"] == tasks.default_tracking_task_conventions()
    assert effective_contract["v4_406"]["primary_mode"] == "common_physical"
    assert effective_contract["v4_406"]["secondary_mode"] == "capability_normalized"


def test_overlay_mutation_rejected(tmp_path: Path):
    mutated = deepcopy(tasks.default_tracking_task_conventions())
    mutated["trajectory"]["circle_ccw"]["radius"] = "reference_speed_times_duration"
    path = tmp_path / "mutated.json"
    path.write_text(strict_json(mutated) + "\n", encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="task-convention"):
        tasks.load_tracking_task_conventions(path)


@pytest.mark.parametrize("path", ("axis_x", "axis_y", "diagonal", "circle_ccw"))
@pytest.mark.parametrize("t", (0.0, 0.25, 0.5, 1.0))
def test_common_physical_reference_is_identical_across_arms(
    effective_contract, path, t
):
    records = [_ref(effective_contract, arm, path, t) for arm in ARMS]
    assert all(row["failure_code"] == "ok" for row in records)
    assert all(
        row["scale_anchor_mechanism"] == "identity_on_shared_q" for row in records
    )
    assert all(row["reference_speed"] == 1.0 for row in records)
    assert all(row["start_identity"] == START for row in records)
    for row in records[1:]:
        assert row["x_ref"] == records[0]["x_ref"]
        assert row["v_ff"] == records[0]["v_ff"]
        assert row["circle_radius"] == records[0]["circle_radius"]


def test_normalized_tasks_differ_and_must_not_be_paired_as_same_task(
    effective_contract,
):
    rows = [
        _ref(effective_contract, arm, "axis_y", 1.0, mode="capability_normalized")
        for arm in ARMS
    ]
    assert [row["reference_speed"] for row in rows] == [0.5, 1.5, 1.0]
    assert [row["scale_anchor_mechanism"] for row in rows] == list(ARMS)
    assert [row["x_ref"][1] for row in rows] == pytest.approx([-1.5, -0.5, -1.0])


@pytest.mark.parametrize("path", ("axis_x", "axis_y", "diagonal", "circle_ccw"))
def test_every_reference_starts_at_physical_start(effective_contract, path):
    row = _ref(effective_contract, "fourbar", path, 0.0)
    assert row["x_ref"] == pytest.approx(X0, abs=1e-14)
    assert np.linalg.norm(row["v_ff"]) == pytest.approx(1.0)


def test_circle_arc_length_center_ccw_and_endpoint(effective_contract):
    r = 1.0 / (2.0 * math.pi)
    at_0 = _ref(effective_contract, "fourbar", "circle_ccw", 0.0)
    at_quarter = _ref(effective_contract, "fourbar", "circle_ccw", 0.25)
    at_half = _ref(effective_contract, "fourbar", "circle_ccw", 0.5)
    at_end = _ref(effective_contract, "fourbar", "circle_ccw", 1.0)
    assert at_0["circle_radius"] == pytest.approx(r)
    assert at_0["circle_center"] == pytest.approx((X0[0], X0[1] + r))
    assert at_0["path_length"] == pytest.approx(1.0)
    assert at_0["x_ref"] == pytest.approx(X0)
    assert at_0["v_ff"] == pytest.approx((1.0, 0.0), abs=1e-14)
    assert at_quarter["x_ref"] == pytest.approx((X0[0] + r, X0[1] + r))
    assert at_quarter["v_ff"] == pytest.approx((0.0, 1.0), abs=1e-14)
    assert at_half["x_ref"] == pytest.approx((X0[0], X0[1] + 2 * r))
    assert at_half["v_ff"] == pytest.approx((-1.0, 0.0), abs=1e-14)
    assert at_end["x_ref"] == pytest.approx(X0, abs=1e-14)
    for t in np.linspace(0, 1, 21):
        row = _ref(effective_contract, "fourbar", "circle_ccw", float(t))
        assert np.linalg.norm(row["v_ff"]) == pytest.approx(1.0)
        assert np.linalg.norm(
            np.asarray(row["x_ref"]) - np.asarray(row["circle_center"])
        ) == pytest.approx(r)


def test_original_centered_at_start_radius_rule_has_initial_error_and_2pi_speed():
    # Independent counterexample to the ambiguous V4-405 prose, not a new baseline.
    t_duration, r_iso = 1.0, 1.0
    old_radius = r_iso * t_duration
    old_initial_error = old_radius  # x0 is center, not on the circumference
    old_speed = 2.0 * math.pi * old_radius / t_duration
    assert old_initial_error == pytest.approx(1.0)
    assert old_speed / r_iso == pytest.approx(2.0 * math.pi)
    assert 5.0 * old_initial_error == pytest.approx(5.0)  # Kp=5 at t=0


def test_segments_are_constant_speed_with_common_path_length(effective_contract):
    vectors = {
        "axis_x": (1.0, 0.0),
        "axis_y": (0.0, 1.0),
        "diagonal": (1.0 / math.sqrt(2), 1.0 / math.sqrt(2)),
    }
    for path, unit in vectors.items():
        start = _ref(effective_contract, "fourbar", path, 0.0)
        end = _ref(effective_contract, "fourbar", path, 1.0)
        assert end["path_length"] == pytest.approx(1.0)
        assert np.asarray(end["x_ref"]) - X0 == pytest.approx(unit)
        assert start["v_ff"] == pytest.approx(unit)
        assert end["v_ff"] == pytest.approx(unit)


def test_constant_j_isotropic_speed_and_inverse_demand_control(effective_contract):
    # Identity anchor = 1, anisotropic four-bar control = 0.5, gearbox = 1.5.
    matrices = {
        "fourbar": np.diag([2.0, 0.5]),
        "span_matched_gearbox": np.diag([1.5, 1.5]),
        "identity_on_shared_q": np.eye(2),
    }
    iso = {
        name: min(1.0 / np.linalg.norm(row) for row in np.linalg.inv(j))
        for name, j in matrices.items()
    }
    assert iso == pytest.approx(SPEEDS)
    common_util, normalized_util = {}, {}
    for name, j in matrices.items():
        common = _ref(effective_contract, name, "axis_y", 0.0, speeds=iso)
        normalized = _ref(
            effective_contract,
            name,
            "axis_y",
            0.0,
            mode="capability_normalized",
            speeds=iso,
        )
        common_util[name] = np.max(np.abs(np.linalg.solve(j, common["v_ff"])))
        normalized_util[name] = np.max(np.abs(np.linalg.solve(j, normalized["v_ff"])))
    assert common_util == pytest.approx(
        {
            "fourbar": 2.0,
            "span_matched_gearbox": 2.0 / 3.0,
            "identity_on_shared_q": 1.0,
        }
    )
    assert normalized_util == pytest.approx({name: 1.0 for name in ARMS})


@pytest.mark.parametrize("bad", (0.0, -1.0, float("nan"), float("inf")))
def test_bad_isotropic_speed_is_a_retained_typed_result(effective_contract, bad):
    speeds = {**SPEEDS, "identity_on_shared_q": bad}
    for arm in ARMS:
        row = _ref(effective_contract, arm, "circle_ccw", 0.0, speeds=speeds)
        assert row["failure_code"] == "path_undefined"
        assert row["x_ref"] is None
        assert row["start_identity"] == START


def test_missing_anchor_and_invalid_start_have_distinct_codes(effective_contract):
    missing = _ref(effective_contract, "fourbar", "axis_x", 0.0, speeds={})
    assert missing["failure_code"] == "start_unavailable"
    invalid = tasks.tracking_reference_at(
        effective_contract,
        mode="common_physical",
        mechanism_id="fourbar",
        path_id="axis_x",
        start_x=(math.nan, 0.0),
        isotropic_speeds=SPEEDS,
        start_identity=START,
        t=0.0,
    )
    assert invalid["failure_code"] == "snapshot_invalid"
    zero_own = _ref(
        effective_contract,
        "fourbar",
        "axis_x",
        0.0,
        mode="capability_normalized",
        speeds={**SPEEDS, "fourbar": 0.0},
    )
    assert zero_own["failure_code"] == "path_undefined"
    assert (
        _ref(
            effective_contract,
            "identity_on_shared_q",
            "axis_x",
            0.0,
            mode="capability_normalized",
            speeds={**SPEEDS, "fourbar": 0.0},
        )["failure_code"]
        == "ok"
    )


def test_undeclared_mode_path_and_time_fail_closed(effective_contract):
    with pytest.raises(V4_4ArtifactError, match="scaling mode"):
        _ref(effective_contract, "fourbar", "axis_x", 0.0, mode="auto")
    with pytest.raises(V4_4ArtifactError, match="path id"):
        _ref(effective_contract, "fourbar", "spiral", 0.0)
    with pytest.raises(V4_4ArtifactError, match="time outside"):
        _ref(effective_contract, "fourbar", "axis_x", 1.01)
