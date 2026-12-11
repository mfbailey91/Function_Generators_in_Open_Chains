"""V4.6 demonstration identities and the inherited exact-goal worker bridge."""

from __future__ import annotations

from collections import Counter

import numpy as np
import pytest

from inequality_mechanisms.benchmarks.ompl_process_worker_v4_2c import (
    PROBLEM_SOURCE_V4_6,
    request_digest,
)
from inequality_mechanisms.core.goals import ExactOutputGoal
from inequality_mechanisms.experiments.span_cases import generate_span_cases
from inequality_mechanisms.experiments.v4 import integrated_ompl
from inequality_mechanisms.kinematics.planar_2r import Planar2R


def _bank():
    fk = Planar2R()
    q_start, q_goal = (-0.15, 0.22), (0.21, 0.25)
    return {
        "sha256": "c" * 64,
        "geometry": {"case_ids": [case.case_id for case in generate_span_cases()]},
        "banks": [
            {
                "bank_id": tag,
                "tasks": [
                    {
                        "task_id": f"{tag}_{i:03}",
                        "q_start": list(q_start),
                        "q_goal": list(q_goal),
                        "x_start": fk.forward(q_start).tolist(),
                        "x_goal": fk.forward(q_goal).tolist(),
                        "required_q_domain": {
                            "lower": [-0.5, -0.5],
                            "upper": [0.5, 0.5],
                        },
                        "direction": [0.0, 1.0],
                        "path_id": "axis_y",
                        "length_scale": 2.0,
                    }
                    for i in range(64)
                ],
            }
            for tag in ("neutral", "application")
        ],
    }


def test_inherited_planner_budgets_and_demonstration_exact_denominators():
    bank = _bank()
    requests = list(integrated_ompl.iter_integrated_ompl_requests(bank))
    assert len({request_digest(request) for request in requests}) == 8928
    cases = {(r["case_id"], r["task_id"], r["mechanism"]) for r in requests}
    assert len(cases) == 144
    planners = Counter(request["planner_id"] for request in requests)
    assert planners["ompl_prm"] == planners["ompl_rrt_connect"] == 144
    assert all(request["problem_source"] == PROBLEM_SOURCE_V4_6 for request in requests)
    assert all(request["solve_time_s"] == 1.0 for request in requests)


def test_worker_problem_uses_fixed_q_goal_and_separate_shared_q_limits(monkeypatch):
    bank = _bank()
    monkeypatch.setattr(integrated_ompl, "load_integrated_task_bank", lambda: bank)
    request = next(integrated_ompl.iter_integrated_ompl_requests(bank))
    problem = integrated_ompl.build_integrated_ompl_problem(request)
    assert isinstance(problem.goal, ExactOutputGoal)
    np.testing.assert_allclose(problem.start.q, [-0.15, 0.22], atol=1e-9, rtol=0)
    np.testing.assert_array_equal(problem.goal.q_goal, [0.21, 0.25])
    outside_b = problem.robot.states_from_output([0.54, 0.25])[0].state
    assert not problem.scene.state_is_valid(outside_b)
    with pytest.raises(ValueError, match="another task bank"):
        integrated_ompl.build_integrated_ompl_problem(
            {**request, "task_bank_digest": "f" * 64}
        )
