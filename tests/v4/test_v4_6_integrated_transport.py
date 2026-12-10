"""Complete campaign inventories and lossless per-attempt transport."""

from __future__ import annotations

from dataclasses import replace

import pytest

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.experiments.span_cases import generate_span_cases
from inequality_mechanisms.experiments.v4.integrated_application import (
    ArmTaskEnvelope,
    IntegratedAttempt,
    TrialKey,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    COMPACT_FLOW_SCHEMA,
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
    assert len(smoke) == 6 and len(study) == 374
    assert len({row.relative_path for row in study}) == 374
    assert 3 * sum(len(row.task_ids) for row in smoke) == 36
    assert 3 * sum(len(row.task_ids) for row in study) == 6528
    for shard in smoke:
        assert shard.block == 0
        assert (
            shard.relative_path == f"cases/{shard.case_id}/{shard.bank_id}/00.jsonl.gz"
        )
        assert shard.task_ids == (f"{shard.bank_id}_000", f"{shard.bank_id}_001")
    for case_id in bank["geometry"]["case_ids"]:
        for corpus in bank["banks"]:
            blocks = [
                shard
                for shard in study
                if shard.case_id == case_id and shard.bank_id == corpus["bank_id"]
            ]
            assert [shard.block for shard in blocks] == list(range(11))
            assert [len(shard.task_ids) for shard in blocks] == [6] * 10 + [4]
            assert [task for shard in blocks for task in shard.task_ids] == [
                row["task_id"] for row in corpus["tasks"]
            ]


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


@pytest.fixture(scope="module")
def long_flow_envelope():
    envelope = _envelope()
    flow = envelope.attempts[-3]
    states = [
        {"index": index, "u": [-0.0, index * 0.01], "t": index * 0.01}
        for index in range(514)
    ]
    steps = [
        {"step_index": index, "t": row["t"], "policy": {"status": "available"}}
        for index, row in enumerate(states[:-1])
    ]
    long_flow = replace(
        flow,
        result={
            **flow.result,
            "states": states,
            "steps": steps,
            "completed_steps": len(steps),
            "attempted_steps": len(steps),
        },
    )
    return replace(
        envelope, attempts=(*envelope.attempts[:-3], long_flow, *envelope.attempts[-2:])
    )


def test_study_compact_flow_expands_to_exact_plain_smoke_rows(long_flow_envelope):
    expected = list(iter_integrated_envelope_records(long_flow_envelope))
    compact = list(
        iter_integrated_envelope_records(long_flow_envelope, compact_flow=True)
    )
    chunks = [item for item in compact if item["stream_schema"] == COMPACT_FLOW_SCHEMA]
    assert [(chunk["first_index"], chunk["sample_count"]) for chunk in chunks] == [
        (0, 512),
        (512, 2),
        (0, 512),
        (512, 1),
        (0, 1),
        (0, 1),
    ]
    restored = list(iter_hydrated_envelopes(compact, compact_flow=True))
    assert len(restored) == 1
    assert strict_json(
        list(iter_integrated_envelope_records(restored[0]))
    ) == strict_json(expected)
    with pytest.raises(IntegratedTransportError, match="flow_state"):
        list(iter_hydrated_envelopes(compact))
    with pytest.raises(IntegratedTransportError, match="compact flow chunk"):
        list(iter_hydrated_envelopes(expected, compact_flow=True))


@pytest.mark.parametrize(
    "mutation", ["trial", "count", "sample_digest", "base64", "order"]
)
def test_study_compact_flow_rejects_changed_chunks(long_flow_envelope, mutation):
    rows = list(iter_integrated_envelope_records(long_flow_envelope, compact_flow=True))
    position = next(
        index
        for index, row in enumerate(rows)
        if row["stream_schema"] == COMPACT_FLOW_SCHEMA
    )
    row = rows[position]
    if mutation == "trial":
        row["trial_id"] = "different-trial"
    elif mutation == "count":
        row["sample_count"] -= 1
    elif mutation == "sample_digest":
        row["inventory"]["chunks"][0]["original_samples_sha256"] = "0" * 64
    elif mutation == "base64":
        row["blobs"]["flow_state-00000.schema"] = "!invalid-base64"
    else:
        rows[position], rows[position + 1] = rows[position + 1], rows[position]
    with pytest.raises(IntegratedTransportError, match="compact flow"):
        list(iter_hydrated_envelopes(rows, compact_flow=True))
