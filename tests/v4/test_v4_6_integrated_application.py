"""Four-column end-to-end fixture, including an arm-specific terminal outcome."""

from __future__ import annotations

from dataclasses import replace

import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    IntegratedApplicationError,
    IntegratedCaseEvaluator,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R


def test_joined_envelope_binds_all_columns_to_exact_arm_and_task():
    case = realize_mounted_cases(load_frozen_v3_6d_registry())[0]
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    fk = Planar2R()
    start_q, goal_q = [-0.21, 0.11], [-0.24, 0.17]
    row = {
        "task_id": "fixture_001",
        "bank_id": "neutral",
        "weight": 1.0 / 64,
        "q_start": start_q,
        "q_goal": goal_q,
        "x_start": fk.forward(start_q).tolist(),
        "x_goal": fk.forward(goal_q).tolist(),
        "direction": [0.0, 1.0],
        "path_id": "axis_y",
        "length_scale": 2.0,
        "required_q_domain": {"lower": [-0.35, 0.06], "upper": [-0.14, 0.24]},
    }
    task = IntegratedMotionTask.from_bank_row(row)
    lattice = build_integrated_planning_lattice(
        arms, task.domain, n=5, edge_n_samples=8
    )
    evaluator = IntegratedCaseEvaluator(
        case.case.case_id,
        arms,
        lattice,
        "a" * 64,
        "b" * 64,
        flow_dt=0.01,
    )
    envelopes = tuple(evaluator.evaluate(row, include_step_records=False))
    assert len(envelopes) == 3
    attempt_ids: set[str] = set()
    for envelope in envelopes:
        joined = envelope.to_dict()
        assert joined["task_id"] == task.task_id
        assert joined["case_or_pair_id"] == case.case.case_id
        assert set(joined["columns"]) == {"planning", "tracking", "force", "flow"}
        assert len(envelope.attempts) == 7
        assert joined["direct_planning_reference"]["status"] == "success"
        for attempt in envelope.attempts:
            payload = attempt.to_dict()
            assert payload["status"] == attempt.status
            assert payload["arm_id"] == joined["arm_id"]
            assert payload["trial_id"] not in attempt_ids
            attempt_ids.add(payload["trial_id"])
            strict_json(payload)
        with pytest.raises(IntegratedApplicationError, match="missing or duplicate"):
            replace(envelope, attempts=envelope.attempts[:-1])
        with pytest.raises(IntegratedApplicationError, match="missing or duplicate"):
            replace(envelope, attempts=envelope.attempts[:-1] + envelope.attempts[:1])
    assert len(attempt_ids) == 21
