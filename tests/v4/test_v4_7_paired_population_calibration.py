"""Numerical coverage and explicit event dispositions for V4.7 calibration."""

from __future__ import annotations

from dataclasses import replace

import pytest

from inequality_mechanisms.experiments.v4.paired_population_calibration import (
    PopulationCalibrationError,
    PopulationCalibrationObservation,
    compare_population_calibration,
)


def test_exact_95_percent_cost_gate_keeps_resolution_sensitive_row():
    observations = [
        PopulationCalibrationObservation(
            ("pair", f"task_{i}", "fourbar", "planning", "astar"),
            "success",
            True,
            1.0,
        )
        for i in range(20)
    ]
    higher_resolution = [replace(observations[0], actuator_cost=0.9), *observations[1:]]
    keys = [row.key for row in observations]
    result = compare_population_calibration(
        observations,
        higher_resolution,
        expected_keys=keys,
        column="planning",
    )
    assert result["passes"]
    assert result["n_regular_common_success"] == 20
    assert result["n_within_tolerance"] == 19
    assert result["counts"]["numerical_resolution_changed"] == 1
    higher_resolution[1] = replace(higher_resolution[1], actuator_cost=0.9)
    assert not compare_population_calibration(
        observations,
        higher_resolution,
        expected_keys=keys,
        column="planning",
    )["passes"]
    with pytest.raises(PopulationCalibrationError, match="missing"):
        compare_population_calibration(
            observations,
            higher_resolution[:-1],
            expected_keys=keys,
            column="planning",
        )


def test_integration_status_flip_kept_outside_common_success_gate():
    rows = [
        PopulationCalibrationObservation(
            ("p", f"t{i}", "fourbar", "tracking", "dls"),
            "ok",
            True,
            final_x=(1.0, 0.0),
            rms_error=0.002,
        )
        for i in range(2)
    ]
    fine = [
        replace(rows[0], status="domain_boundary_exit"),
        replace(rows[1], final_x=(1.001, 0.0)),
    ]
    keys = [row.key for row in rows]
    result = compare_population_calibration(
        rows, fine, expected_keys=keys, column="tracking"
    )
    assert result["passes"]
    assert result["counts"]["boundary_or_rank_event"] == 1
    assert result["n_regular_common_success"] == 1
    fine[0] = replace(fine[0], status="snapshot_invalid")
    result = compare_population_calibration(
        rows, fine, expected_keys=keys, column="tracking"
    )
    assert not result["passes"]
    assert result["counts"]["unexplained_regular_status_flip"] == 1
