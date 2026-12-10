"""Retain actual shared-evaluator outcomes and reject edited sample shards."""

from __future__ import annotations

from dataclasses import replace

import numpy as np
import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_6_integrated_application_artifact import (
    verify_integrated_policy_numerics,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    _draw_axis,
    realize_population_pair,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_cell_records import (
    PopulationCellRecordError,
    pack_population_result,
    unpack_population_result,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluationError,
    PopulationEvaluator,
    load_population_result,
)
from inequality_mechanisms.experiments.v4.population_trajectory_codec import (
    PopulationTrajectoryCodecError,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R


@pytest.fixture(scope="module")
def evaluator():
    rng = np.random.Generator(np.random.PCG64(480701))
    a, _ = _draw_axis(rng, axis=0)
    b, _ = _draw_axis(rng, axis=1)
    assert a is not None and b is not None
    domain = CommonQDomain((-0.04, -0.06), (0.04, 0.06))
    pair = realize_population_pair((a, b), domain)
    box = {"lower": list(domain.lower), "upper": list(domain.upper)}
    geometry = {
        "required_q_domain": box,
        "pairs": [
            {
                "pair_id": pair.pair_id,
                "branches": {
                    name: arm.branch.to_dict() for name, arm in pair.arms.items()
                },
            }
        ],
    }
    fk = Planar2R()
    q_start, q_goal = [0.012, 0.025], [0.018, 0.029]
    task = {
        "task_id": "neutral_000",
        "bank_id": "neutral",
        "weight": 1.0 / 64,
        "q_start": q_start,
        "q_goal": q_goal,
        "x_start": fk.forward(q_start).tolist(),
        "x_goal": fk.forward(q_goal).tolist(),
        "direction": [0.0, 1.0],
        "path_id": "axis_y",
        "length_scale": 2.0,
        "required_q_domain": box,
    }
    solver = PopulationEvaluator(
        geometry,
        {"sha256": "a" * 64, "banks": [{"tasks": [task]}]},
        config_digest="b" * 64,
        planning_enabled=True,
    )
    return solver, pair.pair_id, task


@pytest.mark.parametrize(
    ("column", "policy"),
    [
        ("planning", "dijkstra"),
        ("planning", "astar"),
        ("tracking", "dls_0_05_uniform_scale"),
        ("force", "unit_task_direction"),
        ("flow", "u_euclidean"),
        ("flow", "q_euclidean"),
        ("flow", "u_covariant_q_control"),
    ],
)
def test_real_population_cells_bind_witness_and_numeric_payload(
    evaluator, column, policy
):
    solver, pair_id, task = evaluator
    cell = PopulationCell(
        "population_fixture",
        "calibration",
        pair_id,
        0,
        task["task_id"],
        "fourbar",
        column,
        policy,
        480703,
        "fixture",
        PopulationLevel(5, 8, 0.01, 0.01),
    )
    outcome, blobs = solver.evaluate(cell)
    solver.validate(cell, outcome, blobs)
    repeated, repeated_blobs = solver.evaluate(cell)
    assert strict_json(repeated) == strict_json(outcome)
    assert repeated_blobs == blobs
    with pytest.raises(PopulationEvaluationError, match="frozen cell"):
        solver.validate(replace(cell, seed=480705), outcome, blobs)
    if blobs:
        filename = next(iter(blobs))
        edited = {**blobs, filename: blobs[filename] + b"extra"}
        with pytest.raises((PopulationCellRecordError, PopulationTrajectoryCodecError)):
            solver.validate(cell, outcome, edited)
    result = load_population_result(cell, outcome, blobs, task_row=task)
    verify_integrated_policy_numerics(
        {
            "column_id": cell.column_id,
            "policy_id": cell.policy_id,
            "trial_id": cell.cell_id,
            "arm_id": cell.arm_id,
            "case_or_pair_id": cell.pair_id,
            "status": outcome["status"],
            "result": result,
        },
        task=IntegratedMotionTask.from_bank_row(task),
        live_robot=None,
        deep_stride=1,
        expected_source_identity=cell.to_dict(),
    )
    if column == "flow":
        assert result["states"]
        assert result["steps"]
    elif column == "tracking":
        assert result["tracking"]["steps"]


def test_lossless_chunks_keep_negative_zero_and_optional_samples():
    trajectory = {
        "states": [
            {
                "index": index,
                "t": index * 0.00125,
                "u": [-0.0, float(index)],
                "rank": {"condition": 1.0 if index % 2 else None},
                "codes": ["exit"] if index == 2050 else [],
            }
            for index in range(2051)
        ],
        "steps": [],
        "terminal_code": "domain_boundary_exit",
    }
    summary, inventory, blobs = pack_population_result(
        trajectory, column="flow", cell_id="fixture"
    )
    assert [row["count"] for row in inventory["flow_states"]["chunks"]] == [2048, 3]
    restored = unpack_population_result(
        summary, inventory, blobs, column="flow", cell_id="fixture"
    )
    assert strict_json(restored) == strict_json(trajectory)
