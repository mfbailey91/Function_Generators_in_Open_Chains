"""Numerical choices and exact V4.7 denominators are locked prospectively."""

from __future__ import annotations

import pytest

from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationMatrixError,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    NUMERICAL_COLUMNS,
    calibration_phases,
    fine_calibration_columns,
    freeze_numerical_choice,
    population_campaign_design,
    post_calibration_phases,
)


def _design(*, flow_dt=0.01):
    return population_campaign_design(
        task_bank_digest="a" * 64,
        geometry_bank_digest="b" * 64,
        integrated_config={
            "edge_n_samples": 32,
            "tracking_dt": 0.01,
            "flow_dt": flow_dt,
        },
    )


def _comparison(column, *, passes=True, **counts):
    return {"column": column, "passes": passes, "counts": counts}


def test_calibration_and_confirmation_inventory_and_exact_ladder():
    design = _design()
    coarse = {name: _comparison(name) for name in NUMERICAL_COLUMNS}
    coarse["tracking"] = _comparison("tracking", boundary_or_rank_event=2)
    coarse["planning"] = _comparison("planning", passes=False)
    assert fine_calibration_columns(design, coarse) == ("planning", "tracking")
    fine = {
        name: _comparison(name) for name in fine_calibration_columns(design, coarse)
    }
    phases = calibration_phases(design, finer_columns=tuple(fine))
    assert [sum(phase.counts().values()) for phase in phases] == [21504, 18432, 9216]
    choice = freeze_numerical_choice(
        design, coarse_to_middle=coarse, middle_to_fine=fine
    )
    assert choice["selected_ladder_indices"] == {
        "planning": 1,
        "tracking": 0,
        "flow": 0,
    }
    assert choice["production_level"] == {
        "planning_n": 65,
        "edge_n_samples": 32,
        "tracking_dt": 0.01,
        "flow_dt": 0.01,
    }
    assert choice["heldout_refinement_level"]["planning_n"] == 129
    assert choice["heldout_refinement_level"]["tracking_dt"] == 0.005
    pilot, production, heldout, refinement = post_calibration_phases(design, choice)
    assert [
        sum(phase.counts().values())
        for phase in (pilot, production, heldout, refinement)
    ] == [43008, 344064, 86016, 18432]
    assert refinement.counts()["force"] == 0
    with pytest.raises(PopulationMatrixError, match="numerical gate"):
        post_calibration_phases(design, {**choice, "sha256": "a" * 64})


def test_fine_reports_resolve_event_changes_before_any_policy_selection():
    design = _design()
    coarse = {name: _comparison(name) for name in NUMERICAL_COLUMNS}
    coarse["tracking"] = _comparison("tracking", boundary_or_rank_event=2)
    with pytest.raises(PopulationMatrixError, match="finest comparison"):
        freeze_numerical_choice(design, coarse_to_middle=coarse, middle_to_fine={})
    unresolved = freeze_numerical_choice(
        design,
        coarse_to_middle=coarse,
        middle_to_fine={
            "tracking": _comparison(
                "tracking", passes=False, unexplained_regular_status_flip=1
            )
        },
    )
    assert unresolved["status"] == "resolution_limited"
    assert unresolved["production_level"] is None
    with pytest.raises(PopulationMatrixError, match="numerical gate"):
        post_calibration_phases(design, unresolved)


def test_production_timestep_respects_inherited_integrated_calibration():
    design = _design(flow_dt=0.005)
    coarse = {name: _comparison(name) for name in NUMERICAL_COLUMNS}
    assert fine_calibration_columns(design, coarse) == ("flow",)
    choice = freeze_numerical_choice(
        design,
        coarse_to_middle=coarse,
        middle_to_fine={"flow": _comparison("flow")},
    )
    assert choice["production_level"]["flow_dt"] == 0.005
    assert choice["heldout_refinement_level"]["flow_dt"] == 0.0025
