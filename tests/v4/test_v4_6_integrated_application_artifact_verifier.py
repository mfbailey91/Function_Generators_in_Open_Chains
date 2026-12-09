"""Independent V4.6 package replay and named adversarial mutations."""

from __future__ import annotations

import copy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inequality_mechanisms.audits import (
    v4_6_integrated_application_artifact as audit,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    IntegratedCaseEvaluator,
    TrialKey,
)
from inequality_mechanisms.experiments.v4.integrated_application_artifact import (
    INTEGRATED_APPLICATION_MANIFEST_SCHEMA,
    INTEGRATED_APPLICATION_PACKAGE_SCHEMA,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    IntegratedMotionTask,
    snapshot_at_shared_q,
    terminal_velocity,
)
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    IntegratedTaskShard,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
    arms_for_realized,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.visualization.v4.integrated_application import (
    build_integrated_application_block_view,
)


@pytest.fixture(scope="module")
def integrated_fixture() -> dict[str, Any]:
    cases = realize_mounted_cases(load_frozen_v3_6d_registry())
    case = cases[0]
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    fk = Planar2R()
    q_start, q_goal = [-0.21, 0.11], [-0.24, 0.17]
    row = {
        "task_id": "neutral_000",
        "bank_id": "neutral",
        "weight": 1.0 / 64.0,
        "q_start": q_start,
        "q_goal": q_goal,
        "x_start": fk.forward(q_start).tolist(),
        "x_goal": fk.forward(q_goal).tolist(),
        "direction": [0.0, 1.0],
        "path_id": "axis_y",
        "length_scale": 2.0,
        "required_q_domain": {
            "lower": [-0.35, 0.06],
            "upper": [-0.14, 0.24],
        },
    }
    task = IntegratedMotionTask.from_bank_row(row)
    lattice = build_integrated_planning_lattice(
        arms, task.domain, n=5, edge_n_samples=8
    )
    bank_digest, config_digest = "a" * 64, "b" * 64
    evaluator = IntegratedCaseEvaluator(
        case.case.case_id,
        arms,
        lattice,
        bank_digest,
        config_digest,
        flow_dt=0.01,
    )
    envelopes = tuple(evaluator.evaluate(row, include_step_records=True))
    records = [attempt.to_dict() for item in envelopes for attempt in item.attempts]
    shard = IntegratedTaskShard(case.case.case_id, "neutral", 0, (str(row["task_id"]),))
    source_identity = {
        "scope": "smoke",
        "mission_id": "v4_8_completion",
        "source_git_revision": "c" * 40,
        "config_digest": config_digest,
        "bank_digest": bank_digest,
        "task_digest": "d" * 64,
        "campaign_id": "v4_6_integrated_application_smoke_v1",
        "calibration_sha256": "e" * 64,
        "raw_shard_sha256": "f" * 64,
    }
    view = build_integrated_application_block_view(
        shard,
        task_rows=[row],
        envelopes=envelopes,
        source_identity=source_identity,
    )
    return {
        "cases": cases,
        "case_id": case.case.case_id,
        "arms": arms,
        "row": row,
        "task": task,
        "bank_digest": bank_digest,
        "config_digest": config_digest,
        "envelopes": envelopes,
        "records": records,
        "shard": shard,
        "source_identity": source_identity,
        "view": view,
    }


def _record(
    fixture: dict[str, Any], *, arm: str, column: str, policy: str
) -> dict[str, Any]:
    return next(
        row
        for row in fixture["records"]
        if row["arm_id"] == arm
        and row["column_id"] == column
        and row["policy_id"] == policy
    )


def _verify(fixture: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    return audit.verify_integrated_trial(
        record,
        task_row=fixture["row"],
        bank_digest=fixture["bank_digest"],
        config_digest=fixture["config_digest"],
        case_or_pair_id=fixture["case_id"],
        arm_id=record["arm_id"],
        live_robot=fixture["arms"][record["arm_id"]].robot,
        deep_stride=10,
    )


def test_authentic_matrix_and_asymmetric_failure_are_retained(
    integrated_fixture: dict[str, Any],
) -> None:
    fixture = integrated_fixture
    verified = [_verify(fixture, copy.deepcopy(row)) for row in fixture["records"]]
    joined = audit.rebuild_integrated_joined_row(
        verified,
        task_row=fixture["row"],
        bank_digest=fixture["bank_digest"],
        config_digest=fixture["config_digest"],
        case_or_pair_id=fixture["case_id"],
    )
    summary = audit.rebuild_integrated_bank_summary([joined])
    assert len(verified) == 21
    assert all(item["n_attempted_pairs"] == 1 for item in summary["policies"])

    asymmetric = copy.deepcopy(verified)
    failed = next(
        row
        for row in asymmetric
        if row["arm_id"] == "fourbar"
        and row["column_id"] == "planning"
        and row["policy_id"] == "dijkstra"
    )
    failed["status"] = "unsolved"
    failed["result"]["status"] = "unsolved"
    failed["result"]["objective_cost"] = None
    failed["result"]["trajectory"] = None
    failed["result"]["path_node_ids"] = []
    failed["result"].pop("reached_q")
    failed["result"].pop("q_goal_residual")
    _verify(fixture, failed)
    paired = audit.rebuild_integrated_joined_row(
        asymmetric,
        task_row=fixture["row"],
        bank_digest=fixture["bank_digest"],
        config_digest=fixture["config_digest"],
        case_or_pair_id=fixture["case_id"],
    )
    dijkstra = audit.rebuild_integrated_bank_summary([paired])["policies"][0]
    assert dijkstra["n_gearbox_only_success"] == 1
    assert dijkstra["n_defined_pairs"] == 0


def test_changed_direction_target_bank_and_config_are_rejected(
    integrated_fixture: dict[str, Any],
) -> None:
    fixture = integrated_fixture
    changed_direction = copy.deepcopy(fixture["row"])
    changed_direction["direction"] = [1.0, 0.0]
    force = copy.deepcopy(
        _record(
            fixture,
            arm="fourbar",
            column="force",
            policy="unit_task_direction",
        )
    )
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="direction"):
        audit.verify_integrated_trial(
            force,
            task_row=changed_direction,
            bank_digest=fixture["bank_digest"],
            config_digest=fixture["config_digest"],
            case_or_pair_id=fixture["case_id"],
            arm_id="fourbar",
        )

    flow = copy.deepcopy(
        _record(fixture, arm="fourbar", column="flow", policy="u_euclidean")
    )
    flow["result"]["spec"]["x_goal"][0] += 0.1
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="goal"):
        _verify(fixture, flow)

    false_bank = copy.deepcopy(force)
    false_bank["bank_digest"] = "0" * 64
    false_bank["trial_id"] = TrialKey(
        false_bank["bank_digest"],
        false_bank["task_id"],
        false_bank["case_or_pair_id"],
        false_bank["arm_id"],
        false_bank["column_id"],
        false_bank["policy_id"],
        false_bank["config_digest"],
    ).trial_id
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="bank"):
        _verify(fixture, false_bank)

    false_config = copy.deepcopy(force)
    false_config["config_digest"] = "1" * 64
    false_config["trial_id"] = TrialKey(
        false_config["bank_digest"],
        false_config["task_id"],
        false_config["case_or_pair_id"],
        false_config["arm_id"],
        false_config["column_id"],
        false_config["policy_id"],
        false_config["config_digest"],
    ).trial_id
    with pytest.raises(
        audit.V4_6IntegratedApplicationArtifactError, match="configuration"
    ):
        _verify(fixture, false_config)


def test_arm_specific_reference_and_wrong_case_capability_are_rejected(
    integrated_fixture: dict[str, Any],
) -> None:
    fixture = integrated_fixture
    changed = copy.deepcopy(fixture["records"])
    tracking = next(
        row
        for row in changed
        if row["arm_id"] == "fourbar" and row["column_id"] == "tracking"
    )
    tracking["result"]["tracking"]["steps"][0]["x_ref"][0] += 1e-4
    with pytest.raises(
        audit.V4_6IntegratedApplicationArtifactError, match="reference path"
    ):
        audit.rebuild_integrated_joined_row(
            changed,
            task_row=fixture["row"],
            bank_digest=fixture["bank_digest"],
            config_digest=fixture["config_digest"],
            case_or_pair_id=fixture["case_id"],
        )

    wrong_case = fixture["cases"][1]
    wrong_arms = arms_for_realized(wrong_case, L1=1.0, L2=1.0)
    wrong_goal = snapshot_at_shared_q(
        wrong_arms["fourbar"].robot,
        q=fixture["task"].q_goal,
        x=fixture["task"].x_goal,
    )
    copied = copy.deepcopy(
        _record(
            fixture,
            arm="fourbar",
            column="tracking",
            policy="dls_0_05_uniform_scale",
        )
    )
    copied["result"]["terminal_velocity"] = terminal_velocity(
        fixture["task"], wrong_goal
    )
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="live"):
        _verify(fixture, copied)


def test_missing_failed_row_and_duplicate_join_key_are_rejected(
    integrated_fixture: dict[str, Any],
) -> None:
    fixture = integrated_fixture
    rows = copy.deepcopy(fixture["records"])
    failed = next(
        row
        for row in rows
        if row["arm_id"] == "fourbar"
        and row["column_id"] == "planning"
        and row["policy_id"] == "dijkstra"
    )
    failed["status"] = "unsolved"
    failed["result"]["status"] = "unsolved"
    failed["result"]["objective_cost"] = None
    failed["result"]["trajectory"] = None
    failed["result"]["path_node_ids"] = []
    failed["result"].pop("reached_q")
    failed["result"].pop("q_goal_residual")
    omitted = [row for row in rows if row is not failed]
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="omits"):
        audit.rebuild_integrated_joined_row(
            omitted,
            task_row=fixture["row"],
            bank_digest=fixture["bank_digest"],
            config_digest=fixture["config_digest"],
            case_or_pair_id=fixture["case_id"],
        )
    duplicate = copy.deepcopy(fixture["records"])
    duplicate.append(copy.deepcopy(duplicate[0]))
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="duplicate"):
        audit.rebuild_integrated_joined_row(
            duplicate,
            task_row=fixture["row"],
            bank_digest=fixture["bank_digest"],
            config_digest=fixture["config_digest"],
            case_or_pair_id=fixture["case_id"],
        )


def test_nonfinite_json_and_fabricated_view_are_rejected(
    integrated_fixture: dict[str, Any], tmp_path: Path
) -> None:
    bad_json = tmp_path / "bad.json"
    bad_json.write_text('{"value": NaN}\n', encoding="utf-8")
    with pytest.raises(
        audit.V4_6IntegratedApplicationArtifactError, match="strict JSON"
    ):
        audit._read_bounded_json(bad_json, label="nonfinite fixture")

    fixture = integrated_fixture
    stale = copy.deepcopy(fixture["view"])
    stale["source_identity"]["raw_shard_sha256"] = "0" * 64
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="view"):
        audit.verify_integrated_block_view_payload(
            stale,
            shard=fixture["shard"],
            task_rows=[fixture["row"]],
            envelopes=fixture["envelopes"],
            source_identity=fixture["source_identity"],
        )
    fabricated = copy.deepcopy(fixture["view"])
    fabricated["inspector"]["default_selection_id"] = "fabricated"
    with pytest.raises(audit.V4_6IntegratedApplicationArtifactError, match="view"):
        audit.verify_integrated_block_view_payload(
            fabricated,
            shard=fixture["shard"],
            task_rows=[fixture["row"]],
            envelopes=fixture["envelopes"],
            source_identity=fixture["source_identity"],
        )


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(strict_json(value) + "\n", encoding="utf-8")


def test_package_entrypoint_binds_manifest_source_and_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    root = repo / "results/v4_review/v4_6_integrated_application_smoke"
    root.mkdir(parents=True)
    revision = "a" * 40
    config = {"calibration_sha256": "c" * 64}
    source_bank = {"sha256": "b" * 64}
    task_bank = {"schema_version": "fixture-task-bank"}
    identity = {
        "source_revision": revision,
        "config_digest": "d" * 64,
        "bank_digest": source_bank["sha256"],
        "task_digest": "e" * 64,
        "campaign_id": "v4_6_integrated_application_smoke_v1",
    }
    manifest = {
        "schema_version": INTEGRATED_APPLICATION_MANIFEST_SCHEMA,
        "package_schema_version": INTEGRATED_APPLICATION_PACKAGE_SCHEMA,
        "package": "v4_6_integrated_application_smoke",
        "scope": "smoke",
        "mission_id": "v4_8_completion",
        "registered_root": "results/v4_review/v4_6_integrated_application_smoke",
        "source_git_revision": revision,
        "source_git_dirty": False,
        "production_identity": identity,
        "config_digest": identity["config_digest"],
        "source_bank_digest": identity["bank_digest"],
        "task_bank_digest": identity["task_digest"],
        "calibration_sha256": config["calibration_sha256"],
        "n_case_tasks": 1,
        "n_envelopes": 3,
        "n_trials": 21,
        "n_ompl_attempts": 0,
        "resume_ledger_status": "superseded_by_atomic_manifest",
        "n_files": 0,
        "files": [],
        "files_digest": "f" * 64,
    }
    _write_json(root / "manifest.json", manifest)
    _write_json(root / "task_bank.json", task_bank)
    _write_json(root / "config.json", config)
    monkeypatch.setattr(
        audit,
        "load_mission_registry",
        lambda _repo: SimpleNamespace(
            mission_id="v4_8_completion",
            result_roots={manifest["registered_root"]},
        ),
    )
    monkeypatch.setattr(audit, "load_integrated_task_bank", lambda _repo: source_bank)
    monkeypatch.setattr(audit, "validate_integrated_task_bank", lambda *_a, **_k: None)
    monkeypatch.setattr(audit, "load_integrated_evaluation", lambda _repo: config)
    monkeypatch.setattr(
        audit,
        "integrated_application_task_bank",
        lambda *_a, **_k: task_bank,
    )
    monkeypatch.setattr(audit, "_verify_source_revision", lambda *_a, **_k: None)
    monkeypatch.setattr(
        audit,
        "integrated_application_campaign_inputs",
        lambda *_a, **_k: SimpleNamespace(
            config_digest=identity["config_digest"],
            bank_digest=identity["bank_digest"],
            task_digest=identity["task_digest"],
            campaign_id=identity["campaign_id"],
        ),
    )
    expected = {
        "package": manifest["package"],
        "scope": "smoke",
        "source_git_revision": revision,
        "files_digest": manifest["files_digest"],
        "n_case_tasks": 1,
        "n_envelopes": 3,
        "n_trials": 21,
        "n_ompl_attempts": 0,
    }
    monkeypatch.setattr(
        audit, "_verify_v4_6_package_contents", lambda *_a, **_k: expected
    )
    assert (
        audit.verify_v4_6_integrated_application_artifact(
            root, repo_root=repo, deep=False
        )
        == expected
    )

    changed = copy.deepcopy(manifest)
    changed["config_digest"] = "0" * 64
    _write_json(root / "manifest.json", changed)
    with pytest.raises(
        audit.V4_6IntegratedApplicationArtifactError, match="config_digest"
    ):
        audit.verify_v4_6_integrated_application_artifact(
            root, repo_root=repo, deep=False
        )
