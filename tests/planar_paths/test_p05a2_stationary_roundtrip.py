"""Exercise real stationary motion evidence through the P05A reader."""

from __future__ import annotations

import json
from copy import deepcopy
from types import SimpleNamespace

import numpy as np
import pytest
from test_p05a1_stationary import _fixture

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    _loss_observations,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    evaluate_loss_task,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraph,
    GraphGeometry,
    graph_identity,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes,
    digest_operands,
    execution_operand,
    validate_execution_operand,
)


@pytest.mark.parametrize(
    ("force", "fixed_status", "timed_status", "feasible"),
    [
        (0.25, "zero_motion", "zero_motion", True),
        (0.5, "unresolved_feasibility", "unresolved", None),
        (0.501, "infeasible", "infeasible", False),
    ],
)
def test_stationary_certificates_through_serialized_outcomes(
    force, fixed_status, timed_status, feasible
):
    q, arm, task, arrays, config = _fixture(force)
    arms = {arm.mechanism_id: arm}
    arrays["axial_edges"] = np.ones(len(arrays["directed_edges"]), dtype=bool)
    case_id, bank_id = "isolated_case", "isolated_bank"
    frozen = {
        "task_id": task.task_id,
        "q_start": list(q),
        "q_goal": list(q),
        "direction": list(task.direction),
    }
    bank = {
        "banks": [{"bank_id": bank_id, "tasks": [frozen]}],
        "geometry_digest": "b" * 64,
        "sha256": digest_operands(frozen),
    }
    protocol = SimpleNamespace(
        config=config, task_bank=bank, domain=lambda _case, _domain: task.domain
    )
    geometry = GraphGeometry(
        case_id, "a" * 64, bank["geometry_digest"], "c" * 64, bank["sha256"], arms
    )
    graph = graph_identity(
        geometry, arrays, bank_id=bank_id, task=task, grid_n=5, edge_samples=16
    )
    expected = ExpectedGraph(graph, arrays, arms)
    measured = evaluate_loss_task(
        arrays,
        arms,
        task,
        config,
        edge_n=16,
        ticks=128,
        sensitivities=False,
        timelines=False,
        timing_engine=StreamedTiming(),
    )
    fixed, timed = _loss_observations(measured, tuple(arms), q=arrays["q"])
    assert len(fixed) == 2 and len(timed) == 4
    timed_names = {"with_waits": "timed_loss", "no_waits": "timed_loss_no_wait"}
    for row in [*fixed, *timed]:
        is_timed = "policy" in row
        objective = timed_names[row["policy"]] if is_timed else "loss"
        status = timed_status if is_timed else fixed_status
        score = 0.0 if feasible else None
        assert row["status"] == status
        assert row["loss" if is_timed else "value"] == score
        if is_timed:
            assert row["ticks"] == row["duration"] == 0
        key = AttemptKey(
            case_id, bank_id, task.task_id, row["arm_id"], row["domain"], objective
        )
        setting = RefinementSetting(5, 16, 128 if is_timed else None)
        attempt = Attempt(key, setting, "d" * 64, status, feasible, score)
        operand = json.loads(
            canonical_bytes(execution_operand(key, row=row, graph=graph, task=frozen))
        )
        checked = validate_execution_operand(
            protocol, attempt, operand, expected_graph=expected
        )
        assert (checked.status, checked.feasible, checked.value) == (
            status,
            feasible,
            score,
        )

        bad = deepcopy(operand)
        bad["witness"]["stationary_point"]["effort_upper"][0] = 0.0
        bad["witness_sha256"] = digest_operands(bad["witness"])
        with pytest.raises(ValueError, match="stationary.*certificate"):
            validate_execution_operand(protocol, attempt, bad, expected_graph=expected)


def test_stationary_solver_requires_one_mounted_graph_vertex():
    q, arm, task, arrays, config = _fixture(0.25)
    arrays["q"][1] = q
    arrays["endpoints"][1] = 1
    with pytest.raises(ValueError, match="one exact mounted graph vertex"):
        evaluate_loss_task(
            arrays,
            {arm.mechanism_id: arm},
            task,
            config,
            edge_n=16,
            ticks=128,
            sensitivities=False,
            timelines=False,
            timing_engine=StreamedTiming(),
        )
