"""V4.5 bounded artifact transport and append-only writer controls."""

from __future__ import annotations

import gzip
import inspect
import json
from dataclasses import replace
from pathlib import Path

import pytest
from tests.flows._fixtures import IDENTITY_PLANT, make_spec

from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    ProductionIdentity,
    sha256_file,
)
from inequality_mechanisms.experiments.v4 import potential_flow_artifact as artifact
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

    smoke_shards = artifact.expected_potential_flow_shards(config, scope="smoke")
    study_shards = artifact.expected_potential_flow_shards(config, scope="study")
    assert len(smoke_shards) == 38
    assert len(study_shards) == 168
    assert sum(key.startswith("field::") for key in study_shards) == 17
    assert sum(key.startswith("primary::") for key in study_shards) == 51
    assert sum(key.startswith("calibration::") for key in study_shards) == 51
    assert "metadata::refinement" not in smoke_shards
    assert study_shards["metadata::refinement"] == "refinement.json"
    assert study_shards["view::asset::css"] == ("views/assets/potential_flow.css")
    first_case = config["study"]["case_ids"][0]
    assert study_shards[f"view::case::{first_case}::payload"] == (
        f"views/cases/{first_case}/payload.json"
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
