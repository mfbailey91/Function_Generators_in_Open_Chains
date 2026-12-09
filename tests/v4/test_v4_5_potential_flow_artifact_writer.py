"""V4.5 bounded artifact transport and append-only writer controls."""

from __future__ import annotations

import gzip
import inspect
import json
from dataclasses import replace
from itertools import chain
from pathlib import Path

import pytest
from tests.flows._fixtures import IDENTITY_PLANT, make_spec

from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    ProductionIdentity,
    sha256_file,
)
from inequality_mechanisms.experiments.v4 import potential_flow_artifact as artifact
from inequality_mechanisms.experiments.v4.potential_flow import (
    POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA,
    AdaptiveFlowRefinementPlan,
    AdaptiveFlowSelection,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    POTENTIAL_FLOW_SMOKE_ROOT,
    POTENTIAL_FLOW_STUDY_ROOT,
    load_potential_flow_contract,
    load_potential_flow_experiment,
)
from inequality_mechanisms.flows import run_potential_flow


def test_task_bank_and_shard_topology_are_exact_and_outcome_independent() -> None:
    config = load_potential_flow_experiment()
    contract = load_potential_flow_contract()
    smoke = artifact.potential_flow_task_bank(config, contract, scope="smoke")
    study = artifact.potential_flow_task_bank(config, contract, scope="study")

    assert smoke["expected_field_rows"] == 5_832
    assert smoke["expected_primary_trajectory_attempts"] == 648
    assert smoke["expected_retained_refinement_attempts"] == 0
    assert "refinement" not in smoke
    assert study["expected_field_rows"] == 24_786
    assert study["expected_primary_trajectory_attempts"] == 2_754
    assert study["expected_retained_refinement_attempts"] == 612
    assert study["refinement"]["start_grid_index"] == [8, 24]
    assert study["storage_bounds"]["max_adaptive_attempts_per_shard"] == 18

    smoke_shards = artifact.expected_potential_flow_shards(config, scope="smoke")
    study_shards = artifact.expected_potential_flow_shards(config, scope="study")
    assert len(smoke_shards) == 28 + len(artifact._view_shards(config, scope="smoke"))
    assert len(study_shards) == 440 + len(artifact._view_shards(config, scope="study"))
    assert sum(key.startswith("field::") for key in study_shards) == 17
    assert sum(key.startswith("primary::") for key in study_shards) == 51
    assert sum(key.startswith("calibration::") for key in study_shards) == 51
    assert sum(key.startswith("adaptive::") for key in study_shards) == 306
    assert "metadata::refinement" not in smoke_shards
    assert study_shards["metadata::refinement"] == "refinement.json"
    assert study_shards["metadata::paired"] == "paired_readout.jsonl.gz"
    assert study_shards["metadata::adaptive_selection"] == ("adaptive_selection.json")
    assert study_shards["metadata::adaptive_refinement"] == (
        "adaptive_refinement.jsonl.gz"
    )
    assert study_shards[
        "adaptive::span_j1_095_j2_095::fourbar::phi_q::q_euclidean"
    ] == (
        "cases/span_j1_095_j2_095/mechanisms/fourbar/adaptive/"
        "phi_q/q_euclidean.jsonl.gz"
    )
    assert study_shards["view::asset::css"] == ("views/assets/potential_flow.css")
    first_case = config["study"]["case_ids"][0]
    assert study_shards[f"view::case::{first_case}::fields"] == (
        f"views/cases/{first_case}/fields.json"
    )
    assert study_shards[f"view::case::{first_case}::trajectories"] == (
        f"views/cases/{first_case}/trajectories.json"
    )
    assert study_shards[f"view::case::{first_case}::inspector"] == (
        f"views/cases/{first_case}/inspector.json"
    )
    assert study_shards["final::manifest"] == "manifest.json"

    inputs = artifact.potential_flow_campaign_inputs(config, contract, scope="study")
    assert len(inputs.config_digest) == 64
    assert inputs.bank_digest == config["source"]["files_digest"]
    assert len(inputs.task_digest) == 64
    assert inputs.campaign_id == "v4_5_potential_flow_study_v1"


def test_only_registered_roots_and_no_unsafe_generation_parameters() -> None:
    assert artifact._registered_root("smoke") == POTENTIAL_FLOW_SMOKE_ROOT
    assert artifact._registered_root("study") == POTENTIAL_FLOW_STUDY_ROOT
    with pytest.raises(ValueError, match="smoke or study"):
        artifact._registered_root("other")

    parameters = inspect.signature(artifact.generate_potential_flow_package).parameters
    assert "output" not in parameters
    assert "overwrite" not in parameters
    assert "allow_dirty" not in parameters

    script = artifact.REPO_ROOT / "scripts/generate_v4_5_potential_flow.py"
    text = script.read_text(encoding="utf-8")
    assert "--resume" in text and "--verify" in text
    assert "--output" not in text
    assert "--overwrite" not in text
    assert "--allow-dirty" not in text


def test_fresh_shared_preflight_runs_before_first_filesystem_mutation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = load_potential_flow_experiment()
    contract = load_potential_flow_contract()

    monkeypatch.setattr(
        artifact,
        "load_potential_flow_experiment",
        lambda *_args, **_kwargs: config,
    )
    monkeypatch.setattr(
        artifact,
        "load_potential_flow_contract",
        lambda *_args, **_kwargs: contract,
    )

    def stop_at_preflight(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("preflight reached")

    monkeypatch.setattr(artifact, "preflight_fresh_generation", stop_at_preflight)
    destination = tmp_path / POTENTIAL_FLOW_SMOKE_ROOT
    with pytest.raises(RuntimeError, match="preflight reached"):
        artifact.generate_potential_flow_package(
            scope="smoke",
            repo_root=tmp_path,
        )
    assert not destination.exists()


def test_trajectory_transport_flattens_states_steps_and_event() -> None:
    spec = make_spec(
        IDENTITY_PLANT,
        policy_id="q_euclidean",
        start_u=(0.5, -0.25),
        q_goal=(0.0, 0.0),
        dt=0.1,
        horizon=0.2,
        success_tolerance=1e-30,
        run_id="bounded-flow",
    )
    spec = replace(
        spec,
        source_identity={
            "sample_grid_index": [8, 24],
            "run_kind": "primary",
        },
    )
    result = run_potential_flow(IDENTITY_PLANT, spec)
    records = list(artifact.trajectory_records(result))
    kinds = [record["record_kind"] for record in records]
    assert kinds == [
        "attempt_summary",
        *(["state"] * len(result.states)),
        *(["step"] * len(result.steps)),
        "terminal_event",
    ]
    summary = records[0]["payload"]
    assert "states" not in summary
    assert "steps" not in summary
    assert "terminal_event" not in summary
    assert summary["retained_state_records"] == len(result.states)
    assert summary["retained_step_records"] == len(result.steps)
    assert records[-1]["payload"]["code"] == result.terminal_code
    assert all(record["run_id"] == spec.run_id for record in records)
    assert all(
        len((artifact.strict_json(record, indent=None) + "\n").encode())
        <= artifact.MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES
        for record in records
    )


def test_gzip_records_are_deterministic_bounded_and_never_overwritten(
    tmp_path: Path,
) -> None:
    records = [
        {"record_kind": "state", "index": 0},
        {"record_kind": "terminal_event", "code": "success"},
    ]
    left = tmp_path / "left.jsonl.gz"
    right = tmp_path / "right.jsonl.gz"
    assert artifact._write_gzip_records(left, records) == 2
    assert artifact._write_gzip_records(right, records) == 2
    assert left.read_bytes() == right.read_bytes()
    with gzip.open(left, "rt", encoding="utf-8") as stream:
        assert [json.loads(line) for line in stream] == records
    with pytest.raises(artifact.V4_5ArtifactError, match="overwrite"):
        artifact._write_gzip_records(left, records)

    oversized = tmp_path / "oversized.jsonl.gz"
    with pytest.raises(artifact.V4_5ArtifactError, match="record exceeds"):
        artifact._write_gzip_records(
            oversized,
            [{"payload": "x" * 128}],
            max_record_bytes=64,
        )
    assert not oversized.exists()

    compressed = tmp_path / "compressed.jsonl.gz"
    with pytest.raises(artifact.V4_5ArtifactError, match="shard exceeds"):
        artifact._write_gzip_records(compressed, records, max_bytes=1)
    assert not compressed.exists()

    empty = tmp_path / "empty.jsonl.gz"
    assert artifact._write_gzip_records(empty, ()) == 0
    assert list(artifact._iter_gzip_records(empty, max_records=0)) == []
    with pytest.raises(artifact.V4_5ArtifactError, match="record-count ceiling"):
        list(artifact._iter_gzip_records(left, max_records=0))


def test_bounded_reader_rejects_blank_truncation_and_record_bombs(
    tmp_path: Path,
) -> None:
    blank = tmp_path / "blank.jsonl.gz"
    with gzip.open(blank, "wb") as stream:
        stream.write(b"\n")
    with pytest.raises(artifact.V4_5ArtifactError, match="blank"):
        list(artifact._iter_gzip_records(blank, max_records=1))

    bomb = tmp_path / "bomb.jsonl.gz"
    with gzip.open(bomb, "wb") as stream:
        stream.write(b'{"payload":"' + b"x" * 128 + b'"}\n')
    with pytest.raises(artifact.V4_5ArtifactError, match="byte ceiling"):
        list(
            artifact._iter_gzip_records(
                bomb,
                max_records=1,
                max_record_bytes=64,
            )
        )

    too_many = tmp_path / "too-many.jsonl.gz"
    with gzip.open(too_many, "wt", encoding="utf-8") as stream:
        stream.write("{}\n{}\n")
    with pytest.raises(artifact.V4_5ArtifactError, match="record-count ceiling"):
        list(artifact._iter_gzip_records(too_many, max_records=1))


def test_refinement_gate_allows_event_sensitivity_but_blocks_divergence() -> None:
    artifact._assert_retained_refinement_gate(
        {
            "expected_groups": 3,
            "observed_groups": 3,
            "classification_counts": {"converged": 2, "event_sensitive": 1},
        }
    )
    with pytest.raises(
        artifact.V4_5ArtifactError,
        match="primary study bank was not started",
    ):
        artifact._assert_retained_refinement_gate(
            {
                "expected_groups": 3,
                "observed_groups": 3,
                "classification_counts": {
                    "converged": 1,
                    "event_sensitive": 1,
                    "refinement_diverged": 1,
                },
            }
        )
    with pytest.raises(artifact.V4_5ArtifactError, match="coverage changed"):
        artifact._assert_retained_refinement_gate(
            {
                "expected_groups": 3,
                "observed_groups": 3,
                "classification_counts": {"converged": 2},
            }
        )


def _paired_summary(
    mechanism_id: str,
    policy_id: str,
    *,
    terminal_code: str = "success",
) -> dict[str, object]:
    run_id = f"{mechanism_id}-{policy_id}"
    return {
        "run_id": run_id,
        "case_id": "case-a",
        "mechanism_id": mechanism_id,
        "start_id": "start-a",
        "goal_id": "goal-a",
        "potential_id": "phi_q",
        "policy_id": policy_id,
        "terminal_code": terminal_code,
        "final_t": 1.0,
        "final_q": [0.1, 0.2],
        "final_x": [0.3, 0.4],
        "spec": {
            "dt": 0.01,
            "length_scale": 2.0,
            "source_identity": {"run_kind": "primary"},
        },
        "metrics": {
            "terminal_error": 0.1,
            "normalized_terminal_error": 0.05,
            "path_length_u": 1.0,
            "path_length_q": 2.0,
            "path_length_x": 3.0,
            "peak_rate_utilization": 0.5,
            "potential_decrease": 0.25,
            "potential_increase_count": 0,
            "max_coordinate_realization_residual": 1e-15,
        },
    }


def test_paired_readout_keeps_non_success_and_separates_coordinate_control() -> None:
    mechanisms = (
        "fourbar",
        "span_matched_gearbox",
        "identity_on_shared_q",
    )
    policies = ("q_euclidean", "u_euclidean", "u_covariant_q_control")
    summaries = [
        _paired_summary(
            mechanism,
            policy,
            terminal_code=(
                "timeout"
                if mechanism == "span_matched_gearbox" and policy == "u_euclidean"
                else "success"
            ),
        )
        for mechanism in mechanisms
        for policy in policies
    ]
    records = artifact._paired_readout_records(summaries)
    mechanism_pairs = [row for row in records if row["record_kind"] == "mechanism_pair"]
    coordinate_pairs = [
        row for row in records if row["record_kind"] == "coordinate_control_pair"
    ]
    assert len(mechanism_pairs) == 3
    assert len(coordinate_pairs) == 3
    failed_pair = next(
        row for row in mechanism_pairs if row["policy_id"] == "u_euclidean"
    )
    assert failed_pair["pair_status"] == "paired_non_success"
    assert failed_pair["common_success_denominator_eligible"] is False
    assert failed_pair["fourbar_minus_span_matched_gearbox"] is None
    assert all(row["terminal_status_match"] for row in coordinate_pairs)
    assert all(row["endpoint_q_discrepancy"] == 0.0 for row in coordinate_pairs)


def test_adaptive_partition_transport_and_report_are_exact(tmp_path: Path) -> None:
    config = load_potential_flow_experiment()
    contract = load_potential_flow_contract()
    base_spec = make_spec(
        IDENTITY_PLANT,
        policy_id="q_euclidean",
        dt=0.01,
        horizon=0.02,
        success_tolerance=1e-30,
        run_id="primary-adaptive-source",
    )
    base_spec = replace(
        base_spec,
        mechanism_id="fourbar",
        arm_id="fourbar",
        source_identity={
            "run_kind": "primary",
            "sample_grid_index": [8, 8],
        },
    )
    primary = run_potential_flow(IDENTITY_PLANT, base_spec)
    selection = AdaptiveFlowSelection(
        predecessor_run_id=base_spec.run_id,
        case_id=base_spec.case_id,
        start_id=base_spec.start_id,
        goal_id=base_spec.goal_id,
        mechanism_id=base_spec.mechanism_id,
        potential_id=base_spec.potential_id,
        policy_id=base_spec.policy_id,
        primary_dt=base_spec.dt,
        terminal_code=primary.terminal_code,
        reason_codes=("primary_numerical_failure",),
        coordinate_pair_run_ids=(),
        trigger_diagnostics={"numerical_failure_terminal_code": primary.terminal_code},
    )
    successors = tuple(
        replace(
            base_spec,
            run_id=f"adaptive-{dt}",
            dt=dt,
            source_identity={
                **dict(base_spec.source_identity),
                "run_kind": "adaptive_refinement",
                "predecessor_run_id": base_spec.run_id,
                "adaptive_reason_codes": list(selection.reason_codes),
                "adaptive_coordinate_pair_run_ids": [],
                "adaptive_selection_schema": (POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA),
            },
        )
        for dt in (0.005, 0.0025)
    )
    plan = AdaptiveFlowRefinementPlan(
        selection=selection,
        successor_specs=successors,
    )
    adaptive_results = tuple(
        run_potential_flow(IDENTITY_PLANT, spec) for spec in successors
    )
    shard_id = artifact._adaptive_shard_id(
        case_id=base_spec.case_id,
        mechanism_id=base_spec.mechanism_id,
        potential_id=base_spec.potential_id,
        policy_id=base_spec.policy_id,
    )
    shards = {
        shard_id: "adaptive.jsonl.gz",
        artifact._ADAPTIVE_SELECTION_SHARD_ID: "adaptive_selection.json",
    }
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest="b" * 64,
        bank_digest="c" * 64,
        task_digest="d" * 64,
        campaign_id="v4_5_adaptive_test",
    )
    artifact._write_json_shard(
        tmp_path / RESUME_LEDGER_NAME,
        artifact._new_resume_payload(
            mission_id="adaptive-test",
            registered_root="results/v4_review/v4_5_potential_flow",
            identity=identity,
            shards=shards,
        ),
    )
    artifact._write_declared_shard(
        tmp_path,
        shard_id=artifact._ADAPTIVE_SELECTION_SHARD_ID,
        relative=shards[artifact._ADAPTIVE_SELECTION_SHARD_ID],
        kind="compact_json",
        payload={"plans": [plan.to_dict()]},
    )
    artifact._write_declared_shard(
        tmp_path,
        shard_id=shard_id,
        relative=shards[shard_id],
        kind="gzip",
        payload=chain.from_iterable(
            artifact.trajectory_records(result) for result in adaptive_results
        ),
    )
    records = artifact._adaptive_refinement_records(
        tmp_path,
        (plan,),
        (primary.to_dict(include_states=False, include_steps=False),),
        config=config,
        contract=contract,
        shards=shards,
    )
    assert records[0]["record_kind"] == "report_header"
    assert records[0]["expected_adaptive_attempts"] == 2
    assert records[0]["observed_adaptive_attempts"] == 2
    assert records[1]["record_kind"] == "refinement_assessment"
    assert records[1]["predecessor_run_id"] == base_spec.run_id
    assert records[1]["reason_codes"] == ["primary_numerical_failure"]
    assert records[1]["run_ids"] == [
        base_spec.run_id,
        *(spec.run_id for spec in successors),
    ]


def test_resume_journal_records_pending_intent_and_completed_hash(
    tmp_path: Path,
) -> None:
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest="b" * 64,
        bank_digest="c" * 64,
        task_digest="d" * 64,
        campaign_id="v4_5_test",
    )
    shards = {
        "field::case": "cases/case/fields.jsonl.gz",
        "final::manifest": "manifest.json",
    }
    payload = artifact._new_resume_payload(
        mission_id="mission",
        registered_root="results/v4_review/v4_5_potential_flow_smoke",
        identity=identity,
        shards=shards,
    )
    assert payload["package_status"] == "incomplete"
    assert payload["pending_shard"] is None
    assert payload["expected_shards"] == [
        {
            "shard_id": "field::case",
            "path": "cases/case/fields.jsonl.gz",
        },
        {"shard_id": "final::manifest", "path": "manifest.json"},
    ]

    root = tmp_path / "package"
    root.mkdir()
    artifact._write_json_shard(root / RESUME_LEDGER_NAME, payload)
    relative = shards["field::case"]
    temp = artifact._record_pending(root, "field::case", relative)
    ledger = json.loads((root / RESUME_LEDGER_NAME).read_text(encoding="utf-8"))
    assert ledger["pending_shard"]["temp_path"] == temp.relative_to(root).as_posix()
    artifact._write_gzip_records(
        root / relative,
        [{"record_kind": "field", "field_id": "one", "case_id": "case"}],
        temp_path=temp,
    )
    artifact._record_completed(root, "field::case", relative)
    ledger = json.loads((root / RESUME_LEDGER_NAME).read_text(encoding="utf-8"))
    assert ledger["pending_shard"] is None
    assert ledger["completed_shards"] == [
        {
            "shard_id": "field::case",
            "path": relative,
            "sha256": sha256_file(root / relative),
        }
    ]


def test_inventory_rejects_extra_nested_manifest_and_symlink(tmp_path: Path) -> None:
    (tmp_path / "aggregate.json").write_text("{}\n", encoding="utf-8")
    (tmp_path / RESUME_LEDGER_NAME).write_text("{}\n", encoding="utf-8")
    nested = tmp_path / "cases/x/manifest.json"
    nested.parent.mkdir(parents=True)
    nested.write_text("{}\n", encoding="utf-8")
    shards = {
        "metadata::aggregate": "aggregate.json",
        "final::manifest": "manifest.json",
    }
    with pytest.raises(artifact.V4_5ArtifactError, match="extra=.*manifest"):
        artifact._inventory(tmp_path, shards)


def test_manifest_is_the_only_final_marker_and_is_declared_last() -> None:
    source = inspect.getsource(artifact.generate_potential_flow_package)
    assert source.rfind('destination / "manifest.json"') > source.rfind(
        "preflight_resume_generation"
    )
    assert source.rfind('destination / "manifest.json"') > source.rfind(
        "_inventory(destination, shards)"
    )
