"""Qualification coverage and resource-event custody for a planar probe."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    _loss_observations,
    _meter_phase,
    _probe_task,
    _sampled_path_operands,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.search.widest import RouteResult


def test_probe_requires_a_frozen_task_and_single_refinement_axis() -> None:
    domain = CommonQDomain((-1.0, -1.0), (1.0, 1.0))
    task = {
        "task_id": "application_000",
        "q_start": [-0.125, 0.0],
        "q_goal": [0.5, -0.25],
        "x_start": [1.0, 0.0],
        "x_goal": [0.0, 1.0],
        "direction": [0.0, 1.0],
        "path_id": "fixture",
        "length_scale": 1,
        "required_q_domain": {"lower": [-1.0, -1.0], "upper": [1.0, 1.0]},
    }
    protocol = PlanarProtocol(
        {
            "matrix": {
                "scopes": {
                    "calibration": {
                        "case_ids": ["fixture"],
                        "task_ids_by_bank": {"application": [task["task_id"]]},
                    }
                }
            },
            "numerics": {
                "grid_ladder": [33, 65, 129],
                "edge_samples_ladder": [16, 32, 64],
                "timed_ticks_ladder": [32, 64, 128],
                "calibration_reference": {
                    "grid_n": 65,
                    "edge_samples": 32,
                    "timed_ticks": 64,
                },
            },
        },
        "",
        {"banks": [{"bank_id": "application", "tasks": [task]}]},
        {},
        domain,
        {"fixture": domain},
    )
    exact = _probe_task(
        protocol,
        "fixture",
        "application",
        "application_000",
        grid_n=129,
        edge_n=32,
        ticks=64,
    )
    assert exact.q_start == tuple(task["q_start"])
    assert exact.q_goal == tuple(task["q_goal"])
    assert exact.direction == tuple(task["direction"])
    with pytest.raises(ValueError, match="one frozen refinement axis"):
        _probe_task(
            protocol,
            "fixture",
            "application",
            "application_000",
            grid_n=129,
            edge_n=32,
            ticks=128,
        )
    with pytest.raises(ValueError, match="frozen calibration"):
        _probe_task(
            protocol,
            "fixture",
            "application",
            "application_010",
            grid_n=129,
            edge_n=32,
            ticks=64,
        )


def test_censor_leaves_an_open_stage_without_a_completion_row() -> None:
    events: list[dict[str, Any]] = []
    phases: list[dict[str, Any]] = []
    with pytest.raises(TimeoutError, match="censored"):
        with _meter_phase("cold_lattice", "fixture", phases, events.append) as stage:
            stage["nodes"] = 6
            raise TimeoutError("censored")
    assert [item["event"] for item in events] == ["stage_started"]
    assert phases == []


def test_partial_loss_stage_cannot_fill_the_expected_roster() -> None:
    with pytest.raises(ValueError, match="partially evaluated"):
        _loss_observations(
            [{"arm_id": "fixture", "domain": "historical_b"}], ("fixture",)
        )


def test_archived_sample_tie_and_rigorous_endpoint_bound_are_distinct() -> None:
    graph = {
        "q": np.asarray([(0.0, 0.0), (0.25, -0.25), (0.5, -0.5)]),
        "lower": np.asarray([[0.25, 0.49]]),
        "upper": np.asarray([[0.77, 0.52]]),
        "node_nominal": np.asarray([[0.5, 0.0, 0.4]]),
        "node_lower": np.asarray([[0.49, 0.0, 0.39]]),
        "node_upper": np.asarray([[0.51, 0.0, 0.41]]),
    }
    route = RouteResult("success", "sampled", (0, 1, 2), 0.5, 1.0, 2.0, "finite")
    witness = _sampled_path_operands(
        graph, 0, route, np.array([1, 0]), np.array([1, 5])
    )
    assert witness["route_witness"]["edge_indices"] == [1, 0]
    assert witness["route_witness"]["q_vertices"] == graph["q"].tolist()
    assert witness["endpoint_limit"]["sampled_endpoint_limited"]
    assert not witness["endpoint_limit"]["certified_exact_endpoint_limit_on_route"]
    assert witness["endpoint_limit"]["route_demand_upper"] == 0.77
