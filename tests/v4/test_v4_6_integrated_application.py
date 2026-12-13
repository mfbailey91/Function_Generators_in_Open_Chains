"""Four-column end-to-end fixture, including an arm-specific terminal outcome."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest

from inequality_mechanisms.analysis.v4.integrated_application import (
    IntegratedJoinError,
    join_integrated_task,
    summarize_integrated_bank,
)
from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TradeSpaceComparisonError,
    build_integrated_trade_space_rows,
    trade_space_denominators,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4 import (
    integrated_application_artifact as artifact,
)
from inequality_mechanisms.experiments.v4 import (
    trade_space_sources,
)
from inequality_mechanisms.experiments.v4.integrated_application import (
    IntegratedApplicationError,
    IntegratedCaseEvaluator,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    integrated_evaluation_digest,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    COMPACT_FLOW_SCHEMA,
    IntegratedTaskShard,
    IntegratedTransportError,
    iter_integrated_envelope_records,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R


def test_joined_envelope_binds_all_columns_to_exact_arm_and_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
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
    config = {"schema_version": "integrated-summary-transport-fixture"}
    config_digest = integrated_evaluation_digest(config)
    evaluator = IntegratedCaseEvaluator(
        case.case.case_id,
        arms,
        lattice,
        "a" * 64,
        config_digest,
        flow_dt=0.01,
    )
    envelopes = tuple(evaluator.evaluate(row))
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
    records = [attempt.to_dict() for item in envelopes for attempt in item.attempts]
    context = {
        "task_row": row,
        "case_or_pair_id": case.case.case_id,
        "bank_digest": "a" * 64,
        "config_digest": config_digest,
    }
    paired = join_integrated_task(records, **context)
    trade_space_context = {**context, "case_id": context["case_or_pair_id"]}
    del trade_space_context["case_or_pair_id"]
    trade_space = build_integrated_trade_space_rows(records, **trade_space_context)
    assert len(trade_space) == 3
    shard = IntegratedTaskShard(case.case.case_id, "neutral", 0, (task.task_id,))
    bank = {"sha256": context["bank_digest"], "banks": [{"tasks": [row]}]}
    monkeypatch.setattr(artifact, "_raw_shards", lambda _bank, *, scope: (shard,))
    plain_rows = [
        raw
        for envelope in envelopes
        for raw in iter_integrated_envelope_records(envelope)
    ]
    compact_rows = [
        raw
        for envelope in envelopes
        for raw in iter_integrated_envelope_records(envelope, compact_flow=True)
    ]
    assert any(raw["stream_schema"] == COMPACT_FLOW_SCHEMA for raw in compact_rows)
    smoke_root = tmp_path / "smoke"
    study_root = tmp_path / "study"
    artifact._write_gzip_records(smoke_root / shard.relative_path, plain_rows)
    artifact._write_gzip_records(study_root / shard.relative_path, compact_rows)
    plain = list(
        artifact.iter_integrated_application_trial_summaries(
            smoke_root, scope="smoke", bank=bank
        )
    )
    compact = list(
        artifact.iter_integrated_application_trial_summaries(
            study_root, scope="study", bank=bank
        )
    )
    assert plain == compact
    assert len(compact) == 21
    (study_root / "manifest.json").write_text(strict_json({"n_envelopes": 3}))
    monkeypatch.setattr(
        trade_space_sources, "load_integrated_task_bank", lambda _repo: bank
    )
    monkeypatch.setattr(
        trade_space_sources, "load_integrated_evaluation", lambda _repo: config
    )
    evidence = {
        "evidence": [
            {
                "stage_id": "V4.6",
                "completion_status": "verified_complete",
                "claim_eligibility": "deterministic_context",
                "evidence_role": "integrated_study",
                "registered_root": "study",
            }
        ]
    }
    assert trade_space_sources.load_integrated_trade_space(tmp_path, evidence) == [
        {**result, "raw_shard": shard.relative_path} for result in trade_space
    ]
    chunk = next(
        raw for raw in compact_rows if raw["stream_schema"] == COMPACT_FLOW_SCHEMA
    )
    chunk["inventory"]["chunks"][0]["float64"]["inventory"]["compressed_sha256"] = (
        "0" * 64
    )
    bad_root = tmp_path / "tampered"
    artifact._write_gzip_records(bad_root / shard.relative_path, compact_rows)
    with pytest.raises(
        IntegratedTransportError, match="compressed bytes or digest changed"
    ):
        list(
            artifact.iter_integrated_application_trial_summaries(
                bad_root, scope="study", bank=bank
            )
        )
    assert {item["tracking_reference"]["mode"] for item in trade_space} == {
        "common_physical"
    }
    assert all(
        item["n_attempted_tasks"] == 1 for item in trade_space_denominators(trade_space)
    )
    changed_witness = deepcopy(records)
    force = next(item for item in changed_witness if item["column_id"] == "force")
    force["result"]["u"][0] += 0.125
    with pytest.raises(TradeSpaceComparisonError, match="witness u changed"):
        build_integrated_trade_space_rows(changed_witness, **trade_space_context)
    outcome = summarize_integrated_bank([paired])
    assert all(item["n_attempted_pairs"] == 1 for item in outcome["policies"])
    strict_json(outcome)
    with pytest.raises(IntegratedJoinError, match="incomplete"):
        join_integrated_task(records[:-1], **context)
    foreign = deepcopy(records)
    copied = next(r for r in foreign if r["column_id"] == "force")
    copied["result"]["witness_identity"]["case_or_pair_id"] = "another_case"
    with pytest.raises(IntegratedJoinError, match="force witness"):
        join_integrated_task(foreign, **context)
    asymmetric = deepcopy(records)
    failed = next(
        r
        for r in asymmetric
        if r["column_id"] == "planning"
        and r["arm_id"] == "fourbar"
        and r["policy_id"] == "dijkstra"
    )
    failed["status"] = "unsolved"
    failed["result"] = {"objective_cost": None}
    trial = join_integrated_task(asymmetric, **context)
    dijkstra = summarize_integrated_bank([trial])["policies"][0]
    assert dijkstra["n_gearbox_only_success"] == 1
    assert dijkstra["n_defined_pairs"] == 0
    assert dijkstra["unconditional_success_contrast"] == -1.0
