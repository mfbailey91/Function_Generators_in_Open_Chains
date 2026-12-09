"""Complete campaign inventories and lossless per-attempt transport."""

from __future__ import annotations

import pytest

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.experiments.span_cases import generate_span_cases
from inequality_mechanisms.experiments.v4.integrated_application import (
    ArmTaskEnvelope,
    IntegratedAttempt,
    TrialKey,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    IntegratedTransportError,
    integrated_task_shards,
    iter_hydrated_envelopes,
    iter_integrated_envelope_records,
)


def test_smoke_and_study_register_distinct_complete_task_inventory():
    bank = {
        "geometry": {"case_ids": [case.case_id for case in generate_span_cases()]},
        "banks": [
            {
                "bank_id": tag,
                "tasks": [{"task_id": f"{tag}_{i:03d}"} for i in range(64)],
            }
            for tag in ("neutral", "application")
        ],
    }
    smoke = integrated_task_shards(bank, scope="smoke")
    study = integrated_task_shards(bank, scope="study")
    assert len(smoke) == 6 and len(study) == 272
    assert len({row.relative_path for row in study}) == 272
    assert 3 * sum(len(row.task_ids) for row in smoke) == 36
    assert 3 * sum(len(row.task_ids) for row in study) == 6528


def _envelope():
    planning = {
        "status": "success",
        "trajectory": {
            "u": [[1, 2]],
            "q": [[3, 4]],
            "x": [[5, 6]],
            "path_length_u": 0.0,
        },
    }
    flow = {
        "attempted_steps": 0,
        "completed_steps": 0,
        "terminal_code": "success",
        "states": [{"step_index": 0}],
        "steps": [],
    }
    policies = (
        ("planning", "dijkstra", "success", planning),
        ("planning", "astar", "unsolved", {"trajectory": None}),
        (
            "tracking",
            "dls_0_05_uniform_scale",
            "domain_boundary_exit",
            {"tracking": {"attempted_steps": 1, "steps": [{"index": 0}]}},
        ),
        ("force", "unit_task_direction", "unbounded", {"status": "unbounded"}),
        ("flow", "u_euclidean", "success", flow),
        ("flow", "q_euclidean", "success", flow),
        ("flow", "u_covariant_q_control", "success", flow),
    )
    return ArmTaskEnvelope(
        "neutral",
        1 / 64,
        tuple(
            IntegratedAttempt(
                TrialKey(
                    "a" * 64, "neutral_000", "case", "fourbar", column, policy, "b" * 64
                ),
                status,
                record,
            )
            for column, policy, status, record in policies
        ),
        planning,
    )


def test_trajectory_round_trip_and_missing_failed_row_rejection():
    envelope = _envelope()
    records = list(iter_integrated_envelope_records(envelope))
    streamed = (read_json_text(strict_json(item, indent=None)) for item in records)
    assert list(iter_hydrated_envelopes(streamed)) == [envelope]
    failed = next(
        i for i, item in enumerate(records) if item["record_kind"] == "tracking_step"
    )
    with pytest.raises(IntegratedTransportError, match="tracking_step"):
        list(iter_hydrated_envelopes([*records[:failed], *records[failed + 1 :]]))
    with pytest.raises(IntegratedTransportError, match="flow_state"):
        list(iter_hydrated_envelopes(records[:-1]))
