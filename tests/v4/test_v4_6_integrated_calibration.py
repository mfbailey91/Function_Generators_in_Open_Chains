"""Fixed calibration subset and resolution accounting controls."""

from __future__ import annotations

import gzip
from copy import deepcopy

import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.span_cases import generate_span_cases
from inequality_mechanisms.experiments.v4 import integrated_calibration
from inequality_mechanisms.experiments.v4.integrated_calibration import (
    IntegratedCalibrationError,
    calibration_case_ids,
    compare_integrated_planning_levels,
    iter_integrated_planning_calibration,
    resolve_integrated_planning_calibration,
    select_calibration_tasks,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    INTEGRATED_CALIBRATION_REL,
    INTEGRATED_CALIBRATION_STREAM_SCHEMA,
    INTEGRATED_EVALUATION_SCHEMA,
    IntegratedEvaluationConfigError,
    load_integrated_calibration_report,
    validate_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionError
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R


def _fixture():
    return {
        "sha256": "a" * 64,
        "geometry": {"case_ids": [f"case_{i:02d}" for i in reversed(range(17))]},
        "banks": [
            {
                "bank_id": bank,
                "tasks": [{"task_id": f"{bank}_{i:03d}"} for i in range(64)],
            }
            for bank in ("neutral", "application")
        ],
    }


def _rows(bank, n, cost, *, samples=32):
    return [
        {
            "bank_digest": bank["sha256"],
            "task_id": task["task_id"],
            "case_id": case,
            "arm_id": arm,
            "grid_n": n,
            "edge_n_samples": samples,
            "policies": {
                solver: {"status": "success", "objective_cost": cost}
                for solver in ("dijkstra", "astar")
            },
        }
        for case in calibration_case_ids(bank["geometry"]["case_ids"])
        for task in select_calibration_tasks(bank)
        for arm in FROZEN_MECHANISM_IDS
    ]


def test_spawned_case_workers_preserve_records_and_propagate_faults(monkeypatch):
    # A small synthetic task fixture uses the authenticated mounted mechanisms.
    bank = _fixture()
    case_ids = [case.case_id for case in generate_span_cases()]
    bank["geometry"]["case_ids"] = list(reversed(case_ids))
    fk = Planar2R()
    for i, row in enumerate(select_calibration_tasks(bank)):
        q_start, q_goal = [-0.23, 0.19 + i * 0.01], [0.42, -0.26]
        row.update(
            q_start=q_start,
            q_goal=q_goal,
            x_start=fk.forward(q_start).tolist(),
            x_goal=fk.forward(q_goal).tolist(),
            direction=[1.0, 0.0],
            path_id="axis_x",
            length_scale=2.0,
            required_q_domain={"lower": [-0.6, -0.6], "upper": [0.6, 0.6]},
        )
    monkeypatch.setattr(integrated_calibration, "GRID_LADDER", (5, 9, 13))
    monkeypatch.setattr(integrated_calibration, "EDGE_SAMPLE_LADDER", (8, 16))

    options = {"grid_n": 5, "edge_n_samples": 8}
    serial = list(iter_integrated_planning_calibration(bank, **options))
    parallel = list(iter_integrated_planning_calibration(bank, **options, workers=3))
    assert strict_json(parallel, indent=None) == strict_json(serial, indent=None)
    assert [(row["case_id"], row["task_id"], row["arm_id"]) for row in parallel] == [
        (case_id, task["task_id"], arm_id)
        for case_id in calibration_case_ids(case_ids)
        for task in select_calibration_tasks(bank)
        for arm_id in FROZEN_MECHANISM_IDS
    ]
    # A physical validation error raised during case replay reaches the writer.
    select_calibration_tasks(bank)[1]["q_goal"] = [0.8, 0.8]
    with pytest.raises(IntegratedMotionError, match="endpoint lies outside B"):
        next(iter_integrated_planning_calibration(bank, **options, workers=2))


def test_exact_calibration_denominator_and_no_mixed_resolutions():
    bank = _fixture()
    low, high = _rows(bank, 33, 1.001), _rows(bank, 65, 1.0)
    result = compare_integrated_planning_levels(low, high, bank=bank, axis="grid")
    assert result["passes"]
    assert result["n_attempted_arm_tasks"] == result["n_common_success"] == 72
    assert calibration_case_ids(bank["geometry"]["case_ids"]) == (
        "case_00",
        "case_08",
        "case_16",
    )
    with pytest.raises(IntegratedCalibrationError, match="missing, duplicate"):
        compare_integrated_planning_levels(low[:-1], high, bank=bank, axis="grid")
    with pytest.raises(IntegratedCalibrationError, match="one adjacent"):
        compare_integrated_planning_levels(
            low, _rows(bank, 129, 1), bank=bank, axis="grid"
        )


def test_cost_and_feasibility_changes_are_retained_in_exact_denominator():
    bank = _fixture()
    low, high = _rows(bank, 33, 1.0), _rows(bank, 65, 1.0)
    for policy in low[0]["policies"].values():
        policy["objective_cost"] = 1.015
    for policy in low[1]["policies"].values():
        policy.update(status="unsolved", objective_cost=None)
    result = compare_integrated_planning_levels(low, high, bank=bank, axis="grid")
    assert result["n_attempted_arm_tasks"] == 72
    assert result["n_common_success"] == 71
    assert result["n_cost_resolution_limited"] == result["n_feasibility_changed"] == 1
    assert not result["passes"]
    bad = deepcopy(low)
    bad[0]["policies"]["astar"]["objective_cost"] += 0.01
    with pytest.raises(IntegratedCalibrationError, match="Dijkstra disagree"):
        compare_integrated_planning_levels(bad, high, bank=bank, axis="grid")


def test_zero_cost_uses_absolute_tolerance_and_quadrature_is_separate():
    bank = _fixture()
    low = _rows(bank, 65, 5e-9)
    high = _rows(bank, 65, 0.0, samples=64)
    result = compare_integrated_planning_levels(
        low, high, bank=bank, axis="edge_quadrature"
    )
    assert result["passes"]
    assert all(row["relative_cost_change_to_fine"] is None for row in result["records"])
    with pytest.raises(IntegratedCalibrationError, match="one adjacent"):
        compare_integrated_planning_levels(low, high, bank=bank, axis="grid")


def test_calibration_executes_required_retry_and_preserves_resolution_limit():
    bank = _fixture()
    levels = {
        (33, 32): _rows(bank, 33, 1.2),
        (65, 32): _rows(bank, 65, 1.1),
        (129, 32): _rows(bank, 129, 1.0),
        (129, 64): _rows(bank, 129, 1.0, samples=64),
    }
    result = resolve_integrated_planning_calibration(levels, bank=bank)
    assert result["grid_n"] == 129
    assert result["edge_n_samples"] == 32
    assert result["planning_resolution_status"] == "resolution_limited"
    assert len(result["grid_comparisons"]) == 2
    with pytest.raises(IntegratedCalibrationError, match="129-grid retry"):
        resolve_integrated_planning_calibration(
            {key: data for key, data in levels.items() if key[0] != 129}, bank=bank
        )


def test_raw_calibration_stream_rejects_a_rehashed_claim(tmp_path):
    bank = _fixture()
    levels = {
        (33, 32): _rows(bank, 33, 1.001),
        (65, 32): _rows(bank, 65, 1.0),
        (33, 64): _rows(bank, 33, 1.001, samples=64),
    }
    decision = resolve_integrated_planning_calibration(levels, bank=bank)
    identity = {
        "schema_version": INTEGRATED_EVALUATION_SCHEMA,
        "source_revision": "b" * 40,
        "task_bank_digest": bank["sha256"],
        "defaults_sha256": "c" * 64,
        "flow_package_digest": "d" * 64,
        "tracking_dt": 0.01,
        "flow_dt": 0.01,
        "ompl": {
            "status": "capability_not_available",
            "version": None,
            "portfolio_selection_sha256": None,
        },
    }
    path = tmp_path / INTEGRATED_CALIBRATION_REL
    path.parent.mkdir(parents=True)
    rows = [
        ("identity", identity),
        *(("arm_task", item) for data in levels.values() for item in data),
        ("decision", decision),
    ]

    def write_rows():
        with gzip.open(path, "wt", encoding="utf-8") as stream:
            for kind, payload in rows:
                stream.write(
                    strict_json(
                        {
                            "schema_version": INTEGRATED_CALIBRATION_STREAM_SCHEMA,
                            "record_kind": kind,
                            "payload": payload,
                        },
                        indent=None,
                    )
                    + "\n"
                )
        return sha256_file(path)

    config = {
        **identity,
        "grid_n": 33,
        "edge_n_samples": 32,
        "planning_resolution_status": "within_tolerance",
        "calibration_sha256": write_rows(),
    }
    validate_integrated_evaluation(config)
    assert (
        load_integrated_calibration_report(config, bank, repo_root=tmp_path) == decision
    )
    rows[-1] = ("decision", {**decision, "grid_n": 65})
    config["calibration_sha256"] = write_rows()
    with pytest.raises(IntegratedEvaluationConfigError, match="decision differs"):
        load_integrated_calibration_report(config, bank, repo_root=tmp_path)
