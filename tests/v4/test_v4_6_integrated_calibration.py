"""Fixed calibration subset and resolution accounting controls."""

from __future__ import annotations

from copy import deepcopy

import pytest

from inequality_mechanisms.experiments.v4.integrated_calibration import (
    IntegratedCalibrationError,
    calibration_case_ids,
    compare_integrated_planning_levels,
    select_calibration_tasks,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)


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
