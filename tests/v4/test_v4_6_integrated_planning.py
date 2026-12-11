"""Exact non-grid endpoints over one paired Q planning topology."""

from __future__ import annotations

import numpy as np
import pytest

from inequality_mechanisms.adapters.operating_branch_robot import (
    OperatingBranchRobotModel,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
    solve_integrated_planning,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R


def test_integrated_exact_output_plans_keep_physical_endpoints(monkeypatch):
    case = realize_mounted_cases(load_frozen_v3_6d_registry())[0]
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    fk = Planar2R()
    q_start, q_goal = [-0.23, 0.19], [0.42, -0.26]
    task = IntegratedMotionTask.from_bank_row(
        {
            "task_id": "fixture_000",
            "q_start": q_start,
            "q_goal": q_goal,
            "x_start": fk.forward(q_start).tolist(),
            "x_goal": fk.forward(q_goal).tolist(),
            "direction": [1.0, 0.0],
            "path_id": "axis_x",
            "length_scale": 2.0,
            "required_q_domain": {"lower": [-0.6, -0.6], "upper": [0.6, 0.6]},
        }
    )
    lattice = build_integrated_planning_lattice(
        arms, task.domain, n=5, edge_n_samples=8
    )
    assert lattice.compiled.graph.node_count == 25
    assert len(lattice.compiled.admitted_edge_ids) == 80
    result = solve_integrated_planning(arms, lattice, task)
    with monkeypatch.context() as baseline:
        baseline.setattr(
            OperatingBranchRobotModel, "with_cached_inverse", lambda self: self
        )
        uncached = build_integrated_planning_lattice(
            arms, task.domain, n=5, edge_n_samples=8
        )
    assert lattice.compiled.candidate_edge_ids == uncached.compiled.candidate_edge_ids
    assert lattice.compiled.admitted_edge_ids == uncached.compiled.admitted_edge_ids
    assert lattice.compiled.rejected_candidates == uncached.compiled.rejected_candidates
    for name, cost in lattice.compiled.edge_costs.items():
        uncached_cost = uncached.compiled.edge_costs[name]
        assert all(
            cost(*edge).hex() == uncached_cost(*edge).hex()
            for edge in lattice.compiled.admitted_edge_ids
        )
    assert strict_json(result) == strict_json(
        solve_integrated_planning(arms, uncached, task)
    )
    assert result["shared_attachments"]
    assert not result["rejected_query_attachments"]
    for arm_result in result["arms"].values():
        assert arm_result["astar"]["objective_cost"] == pytest.approx(
            arm_result["dijkstra"]["objective_cost"], abs=1e-8
        )
        for policy in ("astar", "dijkstra", "direct_output_linear"):
            record = arm_result[policy]
            assert record["status"] == "success"
            trajectory = record["trajectory"]
            np.testing.assert_allclose(
                trajectory["q"][0], task.q_start, rtol=0, atol=1e-9
            )
            np.testing.assert_allclose(
                trajectory["q"][-1], task.q_goal, rtol=0, atol=1e-9
            )
            np.testing.assert_allclose(
                trajectory["x"][-1], task.x_goal, rtol=0, atol=1e-9
            )
            assert all(task.domain.contains(q) for q in trajectory["q"])
