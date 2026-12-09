"""V4-406/407 append-only tracking writer controls."""

from __future__ import annotations

import copy
import gzip
import json
import math
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_4_tracking_artifact as tracking_audit
from inequality_mechanisms.audits.v4_4_artifact import V4_4ArtifactError
from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    FreshGenerationPlan,
    PendingShard,
    ProductionIdentity,
    ResumeGenerationPlan,
    ShardTarget,
    VerifiedShard,
    sha256_file,
)
from inequality_mechanisms.experiments.v4 import velocity_tracking_artifact as artifact
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    load_velocity_tracking_experiment,
)


def test_task_and_shard_banks_are_outcome_independent_and_exact() -> None:
    config = load_velocity_tracking_experiment()
    smoke_bank = artifact.tracking_task_bank(config, scope="smoke")
    study_bank = artifact.tracking_task_bank(config, scope="study")
    assert smoke_bank["scope"] == "smoke"
    assert smoke_bank["expected_base_runs"] == 768
    assert "policy_ids" in smoke_bank and "refinement" not in smoke_bank
    assert study_bank["scope"] == "study"
    assert study_bank["refinement"]["expected_additional_runs"] == 4_080
    assert "policy_ids" not in study_bank

    smoke_shards = artifact.expected_tracking_shards(config, scope="smoke")
    study_shards = artifact.expected_tracking_shards(config, scope="study")
    assert len([key for key in smoke_shards if key.startswith("case::")]) == 12
    assert len([key for key in study_shards if key.startswith("case::")]) == 51
    first_case = config["smoke"]["case_ids"][0]
    assert smoke_shards[f"case::{first_case}::mechanism::fourbar"] == (
        f"cases/{first_case}/mechanisms/fourbar/runs.jsonl.gz"
    )
    assert smoke_shards["final::manifest"] == "manifest.json"
    assert study_shards["metadata::refinement"] == "refinement.json"
    assert "metadata::refinement" not in smoke_shards

    inputs = artifact.tracking_campaign_inputs(config, scope="study")
    assert len(inputs.config_digest) == 64
    assert inputs.bank_digest == config["source"]["files_digest"]
    assert len(inputs.task_digest) == 64
    assert inputs.campaign_id == "v4_4_velocity_tracking_study_v1"


def test_gzip_shards_are_deterministic_and_never_overwritten(tmp_path: Path) -> None:
    records = [{"z": 2, "a": 1.25}, {"failure_code": "domain_boundary_exit"}]
    left = tmp_path / "left.jsonl.gz"
    right = tmp_path / "right.jsonl.gz"
    assert artifact._write_gzip_records(left, records, expected_count=2) == 2
    assert artifact._write_gzip_records(right, records, expected_count=2) == 2
    assert left.read_bytes() == right.read_bytes()
    with gzip.open(left, "rt", encoding="utf-8") as stream:
        assert [json.loads(line) for line in stream] == records
    with pytest.raises(V4_4ArtifactError, match="overwrite"):
        artifact._write_gzip_records(left, records)

    mismatch = tmp_path / "mismatch.jsonl.gz"
    with pytest.raises(V4_4ArtifactError, match="expected 3 records"):
        artifact._write_gzip_records(mismatch, records, expected_count=3)
    assert not mismatch.exists()
    assert not any((tmp_path / ".v4_pending").glob("*.partial"))

    oversized = tmp_path / "oversized.jsonl.gz"
    with pytest.raises(V4_4ArtifactError, match="byte ceiling"):
        artifact._write_gzip_records(oversized, records, max_bytes=1)
    assert not oversized.exists()
    assert not any((tmp_path / ".v4_pending").glob("*.partial"))

    oversized_record = tmp_path / "oversized-record.jsonl.gz"
    with pytest.raises(V4_4ArtifactError, match="record exceeds frozen 64-byte"):
        artifact._write_gzip_records(
            oversized_record,
            [{"payload": "x" * 128}],
            max_record_bytes=64,
        )
    assert not oversized_record.exists()
    assert not any((tmp_path / ".v4_pending").glob("*.partial"))


def test_case_record_iteration_rejects_whitespace_bomb(tmp_path: Path) -> None:
    path = tmp_path / "cases/case/mechanisms/fourbar/runs.jsonl.gz"
    path.parent.mkdir(parents=True)
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            stream.write(b"\n" * 10_000)

    with pytest.raises(V4_4ArtifactError, match="blank tracking JSONL record"):
        list(
            artifact._iter_case_records(
                tmp_path,
                ("case",),
                ("fourbar",),
                expected_records_per_shard=1,
                max_record_bytes=64,
            )
        )


def test_case_record_iteration_stops_at_declared_count(tmp_path: Path) -> None:
    path = tmp_path / "cases/case/mechanisms/fourbar/runs.jsonl.gz"
    path.parent.mkdir(parents=True)
    with gzip.open(path, "wt", encoding="utf-8") as stream:
        for index in range(3):
            stream.write(json.dumps({"run_id": str(index)}) + "\n")

    with pytest.raises(V4_4ArtifactError, match="2-record ceiling"):
        list(
            artifact._iter_case_records(
                tmp_path,
                ("case",),
                ("fourbar",),
                expected_records_per_shard=2,
                max_record_bytes=64,
            )
        )


def test_pending_metadata_matching_uses_bounded_exact_reads(
    tmp_path: Path,
) -> None:
    text_path = tmp_path / "oversized.txt"
    text_path.write_bytes(b"012345678")
    assert (
        artifact._metadata_shard_matches(
            text_path,
            "text",
            "012345678",
            max_file_bytes=8,
        )
        is False
    )
    json_payload = {"value": "0123456789"}
    json_path = tmp_path / "oversized.json"
    json_bytes = (artifact.strict_json(json_payload) + "\n").encode("utf-8")
    json_path.write_bytes(json_bytes)
    assert (
        artifact._metadata_shard_matches(
            json_path,
            "json",
            json_payload,
            max_file_bytes=len(json_bytes) - 1,
        )
        is False
    )

    bomb = tmp_path / "bomb.jsonl.gz"
    with bomb.open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream:
            stream.write(b"{" + b'"bomb":0,' * 1024)
    assert (
        artifact._metadata_shard_matches(
            bomb,
            "gzip",
            [{"expected": "short"}],
            max_file_bytes=1024,
            max_record_bytes=64,
        )
        is False
    )


def test_writer_bounds_resume_and_final_aggregate_json_reads(tmp_path: Path) -> None:
    path = tmp_path / "oversized.json"
    path.write_bytes(b" " * (artifact.MAX_TRACKING_METADATA_BYTES + 1))
    with pytest.raises(V4_4ArtifactError, match="byte ceiling"):
        artifact._load_resume(path)
    with pytest.raises(V4_4ArtifactError, match="byte ceiling"):
        artifact._read_tracking_json(path, label="tracking aggregate at finalization")


def _refinement_config() -> dict[str, Any]:
    config = copy.deepcopy(load_velocity_tracking_experiment())
    config["study"]["refinement"]["expected_additional_runs"] = 2
    config["study"]["refinement"]["grid_indices"] = [[8, 24]]
    config["study"]["refinement"]["modes"] = ["common_physical"]
    config["study"]["refinement"]["paths"] = ["axis_x"]
    return config


def _refinement_row(
    run_id: str,
    dt: float,
    final_x: tuple[float, float],
    *,
    failure_code: str = "ok",
) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "mechanism_id": "fourbar",
        "scaling_mode": "common_physical",
        "path_id": "axis_x",
        "start_identity": {
            "case_id": "case_a",
            "q_sample_id": "sample_a",
            "grid_index": [8, 24],
        },
        "policy": {"policy_id": "exact__uniform_scale__damping_none"},
        "dt": dt,
        "failure_code": failure_code,
        "final_x": list(final_x),
        "final_t": 1.0,
        "metrics": {"rms_cartesian_error": abs(final_x[0])},
    }


def test_refinement_classifies_convergence_divergence_and_status_change() -> None:
    config = _refinement_config()
    stable = [
        _refinement_row("coarse", 0.01, (0.04, 0.0)),
        _refinement_row("half", 0.005, (0.02, 0.0)),
        _refinement_row("quarter", 0.0025, (0.01, 0.0)),
    ]
    report = artifact._refinement_report(stable, config)
    assert report["n_triplets"] == 1
    assert report["n_refinement_diverged"] == 0
    assert report["records"][0]["classification"] == (
        "stable_nonincreasing_endpoint_change"
    )
    assert report["records"][0]["successive_error_ratio"] == pytest.approx(2.0)

    diverged = copy.deepcopy(stable)
    diverged[2]["final_x"] = [-0.02, 0.0]
    report = artifact._refinement_report(diverged, config)
    assert report["n_refinement_diverged"] == 1
    assert report["records"][0]["classification"] == "refinement_diverged"

    changed = copy.deepcopy(stable)
    changed[2]["failure_code"] = "domain_boundary_exit"
    report = artifact._refinement_report(changed, config)
    assert report["n_status_changed"] == 1
    assert report["records"][0]["classification"] == ("inconclusive_status_changed")


def test_refinement_report_replays_retained_binary64_endpoint_distances() -> None:
    config = _refinement_config()
    # Endpoints from the first production refinement triplet. The fine
    # distance differs by one ULP if it is reconstructed with a BLAS norm.
    summaries = [
        _refinement_row("coarse", 0.01, (1.9790954699332732, -0.26793313343745667)),
        _refinement_row("half", 0.005, (1.9778779370771873, -0.2948369590819426)),
        _refinement_row("quarter", 0.0025, (1.9663387703287958, -0.3653927205423477)),
    ]
    report = artifact._refinement_report(summaries, config)
    assert report["records"][0]["endpoint_x_half_quarter"] == 0.07149313144984473
    assert tracking_audit._verify_refinement_report(report, summaries, config) == report

    changed = copy.deepcopy(report)
    distance = changed["records"][0]["endpoint_x_half_quarter"]
    changed["records"][0]["endpoint_x_half_quarter"] = math.nextafter(distance, 0.0)
    with pytest.raises(V4_4ArtifactError, match="refinement report mismatch"):
        tracking_audit._verify_refinement_report(changed, summaries, config)


def test_aggregate_never_pools_modes_timesteps_or_failed_runs() -> None:
    mechanisms = ["fourbar", "span_matched_gearbox", "identity_on_shared_q"]
    config = {
        "common": {"base_dt": 0.01, "mechanisms": mechanisms},
        "study": {
            "expected_base_runs": 6,
            "refinement": {"expected_additional_runs": 6},
        },
    }

    def row(
        run_id: str,
        mechanism: str,
        mode: str,
        dt: float,
        value: float,
        *,
        start_index: int = 0,
        failure: str = "ok",
    ) -> dict[str, Any]:
        return {
            "run_id": run_id,
            "failure_code": failure,
            "mechanism_id": mechanism,
            "scaling_mode": mode,
            "path_id": "axis_x",
            "start_identity": {
                "case_id": "case_a",
                "q_sample_id": f"sample_{start_index}",
                "grid_index": [8 + start_index, 24],
            },
            "policy": {"policy_id": "exact"},
            "dt": dt,
            "metrics": {"rms_cartesian_error": value},
            "retained_step_records": 1,
        }

    rows: list[dict[str, Any]] = []
    for index, mechanism in enumerate(mechanisms, start=1):
        rows.append(
            row(f"primary-{mechanism}", mechanism, "common_physical", 0.01, index)
        )
        rows.append(
            row(
                f"secondary-{mechanism}",
                mechanism,
                "capability_normalized",
                0.01,
                index * 100.0,
            )
        )
        rows.append(
            row(
                f"refinement-ok-{mechanism}",
                mechanism,
                "common_physical",
                0.005,
                index * 10.0,
            )
        )
        rows.append(
            row(
                f"refinement-mixed-{mechanism}",
                mechanism,
                "common_physical",
                0.005,
                index * 1000.0,
                start_index=1,
                failure=("domain_boundary_exit" if mechanism == "fourbar" else "ok"),
            )
        )
    aggregate = artifact._aggregate_records(
        rows,
        config=config,
        scope="study",
    )
    assert "metric_summary" not in aggregate
    strata = aggregate["metric_strata"]
    assert len(strata) == 9
    primary = next(
        item
        for item in strata
        if item["scientific_role"] == "primary_same_physical_task"
        and item["mechanism_id"] == "fourbar"
    )
    assert primary["completed_ok_metrics"]["rms_cartesian_error"]["mean"] == 1.0
    secondary = next(
        item
        for item in strata
        if item["scientific_role"] == "secondary_capability_normalized"
        and item["mechanism_id"] == "fourbar"
    )
    assert secondary["completed_ok_metrics"]["rms_cartesian_error"]["mean"] == 100.0
    refinement = next(
        item
        for item in strata
        if item["scientific_role"] == "numerical_refinement"
        and item["mechanism_id"] == "fourbar"
    )
    assert refinement["n_runs"] == 2
    assert refinement["n_completed_ok"] == 1
    assert refinement["completed_ok_metrics"]["rms_cartesian_error"]["mean"] == 10.0
    paired = aggregate["paired_common_success_strata"]
    assert len(paired) == 2
    assert {item["scaling_mode"] for item in paired} == {"common_physical"}
    paired_refinement = next(
        item for item in paired if item["scientific_role"] == "numerical_refinement"
    )
    assert paired_refinement["n_paired_tasks"] == 2
    assert paired_refinement["n_common_success"] == 1
    assert paired_refinement["n_excluded_noncommon_success"] == 1
    assert (
        paired_refinement["common_success_metrics_by_mechanism"]["fourbar"][
            "rms_cartesian_error"
        ]["mean"]
        == 10.0
    )


def test_resume_journal_matches_shared_guard_shape_and_hashes(tmp_path: Path) -> None:
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest="b" * 64,
        bank_digest="c" * 64,
        task_digest="d" * 64,
        campaign_id="campaign-a",
    )
    shards = {"final::manifest": "manifest.json", "case::a": "cases/a.json"}
    payload = artifact._new_resume_payload(
        mission_id="mission-a",
        registered_root="results/v4_review/package_a",
        identity=identity,
        shards=shards,
    )
    assert set(payload) == {
        "schema_version",
        "mission_id",
        "registered_root",
        "package_status",
        "identity",
        "expected_shards",
        "completed_shards",
        "pending_shard",
    }
    assert payload["pending_shard"] is None
    assert payload["expected_shards"] == [
        {"shard_id": "case::a", "path": "cases/a.json"},
        {"shard_id": "final::manifest", "path": "manifest.json"},
    ]

    root = tmp_path / "package"
    root.mkdir()
    artifact._write_json_shard(root / RESUME_LEDGER_NAME, payload)
    artifact._record_pending(root, "case::a", "cases/a.json")
    artifact._write_json_shard(root / "cases/a.json", {"run_id": "a"})
    artifact._record_completed(root, "case::a", "cases/a.json")
    ledger = json.loads((root / RESUME_LEDGER_NAME).read_text(encoding="utf-8"))
    assert ledger["completed_shards"] == [
        {
            "shard_id": "case::a",
            "path": "cases/a.json",
            "sha256": sha256_file(root / "cases/a.json"),
        }
    ]


def test_inventory_rejects_undeclared_nested_manifest(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    (tmp_path / RESUME_LEDGER_NAME).write_text("{}\n", encoding="utf-8")
    nested = tmp_path / "cases/x/manifest.json"
    nested.parent.mkdir(parents=True)
    nested.write_text("{}\n", encoding="utf-8")
    shards = {"metadata::a": "a.txt", "final::manifest": "manifest.json"}
    with pytest.raises(V4_4ArtifactError, match="extra=.*manifest"):
        artifact._inventory(tmp_path, shards)


def test_inventory_stops_at_entry_ceiling(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("a\n", encoding="utf-8")
    (tmp_path / RESUME_LEDGER_NAME).write_text("{}\n", encoding="utf-8")
    (tmp_path / "extra").mkdir()
    shards = {"metadata::a": "a.txt", "final::manifest": "manifest.json"}
    with pytest.raises(V4_4ArtifactError, match="entry ceiling"):
        artifact._inventory(tmp_path, shards, max_entries=2)


def test_pending_inspection_rejects_symlinked_transaction_parent(
    tmp_path: Path,
) -> None:
    root = tmp_path / "package"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    victim = outside / "resume.json.next"
    victim.write_text("must survive\n", encoding="utf-8")
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest="b" * 64,
        bank_digest="c" * 64,
        task_digest="d" * 64,
        campaign_id="campaign-a",
    )
    ledger = artifact._new_resume_payload(
        mission_id="mission-a",
        registered_root="results/v4_review/package-a",
        identity=identity,
        shards={"final::manifest": "manifest.json"},
    )
    (root / RESUME_LEDGER_NAME).write_text(
        artifact.strict_json(ledger) + "\n", encoding="utf-8"
    )
    (root / ".v4_pending").symlink_to(outside, target_is_directory=True)
    with pytest.raises(V4_4ArtifactError, match="symlink component"):
        artifact._inspect_pending_recovery(
            root=root,
            config=_tiny_config(),
            scope="smoke",
            identity=identity,
            registered_root="results/v4_review/package-a",
        )
    assert victim.read_text(encoding="utf-8") == "must survive\n"


def _tiny_config() -> dict[str, Any]:
    return {
        "schema_version": "test",
        "source": {"files_digest": "1" * 64},
        "contract": {"base_sha256": "2" * 64},
        "storage": {
            "trajectory_transport": "gzip_jsonl",
            "trajectory_shard_axes": ["case_id", "mechanism_id"],
            "expected_trajectory_shards": {"smoke": 1, "study": 1},
            "max_jsonl_record_bytes": 16_000_000,
            "max_metadata_bytes": 5_000_000,
            "max_package_entries": 2_000,
            "max_trajectory_shard_bytes": 90_000_000,
            "retain_every_accepted_step": True,
            "retain_failed_attempts": True,
            "strict_finite_json": True,
        },
        "common": {
            "mechanisms": ["fourbar"],
            "modes": ["common_physical"],
            "paths": ["axis_x"],
            "policies": [{"policy_id": "policy-a"}],
            "base_dt": 0.01,
            "refinement_dt": [0.005, 0.0025],
            "duration": 1.0,
            "kp": 5.0,
        },
        "smoke": {
            "case_ids": ["case_a"],
            "grid_indices": [[8, 24]],
            "policy_ids": ["policy-a"],
            "expected_base_runs": 1,
        },
    }


@pytest.mark.parametrize(
    "crash_window",
    [
        "initial_publish",
        "after_journal",
        "after_publish",
        "during_write",
        "final_publish",
    ],
)
def test_fresh_interruption_resumes_without_rewriting_completed_case(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    crash_window: str,
) -> None:
    config = _tiny_config()
    relative_root = "results/v4_review/v4_4_velocity_tracking_smoke"
    destination = tmp_path / relative_root
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest=artifact.tracking_experiment_digest(config),
        bank_digest="1" * 64,
        task_digest=artifact.tracking_campaign_inputs(
            config, scope="smoke"
        ).task_digest,
        campaign_id="v4_4_velocity_tracking_smoke_v1",
    )

    monkeypatch.setattr(
        artifact,
        "load_velocity_tracking_experiment",
        lambda *_args, **_kwargs: config,
    )
    monkeypatch.setattr(
        artifact,
        "preflight_fresh_generation",
        lambda *_args, **_kwargs: FreshGenerationPlan(
            mission_id="mission-a",
            registered_root=relative_root,
            destination=destination,
            identity=identity,
            verified_locks=(),
        ),
    )

    case_calls = 0

    def fake_case_stream(**_kwargs: Any) -> Any:
        nonlocal case_calls
        case_calls += 1
        yield {
            "run_id": "run-a",
            "mechanism_id": "fourbar",
            "start_identity": {"case_id": "case_a"},
            "steps": [],
        }

    monkeypatch.setattr(artifact, "_case_record_stream", fake_case_stream)

    def fake_pending_validation(path: Path, **_kwargs: Any) -> bool:
        return not (crash_window == "during_write" and path.suffix == ".partial")

    monkeypatch.setattr(artifact, "_pending_shard_is_valid", fake_pending_validation)

    def fake_resume_plan(
        _repo: Path,
        *,
        expected_shards: dict[str, str],
        destination: Path,
        **_kwargs: Any,
    ) -> ResumeGenerationPlan:
        ledger = json.loads(
            (destination / RESUME_LEDGER_NAME).read_text(encoding="utf-8")
        )
        completed = tuple(
            VerifiedShard(
                shard_id=row["shard_id"],
                relative_path=row["path"],
                path=destination / row["path"],
                sha256=row["sha256"],
            )
            for row in ledger["completed_shards"]
        )
        done = {item.shard_id for item in completed}
        pending_payload = ledger["pending_shard"]
        pending = None
        recovered: tuple[VerifiedShard, ...] = ()
        if pending_payload is not None:
            pending = PendingShard(
                shard_id=pending_payload["shard_id"],
                relative_path=pending_payload["path"],
                path=destination / pending_payload["path"],
                temp_relative_path=pending_payload["temp_path"],
                temp_path=destination / pending_payload["temp_path"],
                temp_sha256=_kwargs.get("pending_temp_sha256"),
            )
            digest = _kwargs.get("recoverable_shards", {}).get(pending.shard_id)
            if digest is not None:
                recovered = (
                    VerifiedShard(
                        shard_id=pending.shard_id,
                        relative_path=pending.relative_path,
                        path=pending.path,
                        sha256=digest,
                    ),
                )
                done.add(pending.shard_id)
        missing = tuple(
            ShardTarget(
                shard_id=shard_id,
                relative_path=relative,
                path=destination / relative,
            )
            for shard_id, relative in sorted(expected_shards.items())
            if shard_id not in done
        )
        return ResumeGenerationPlan(
            mission_id="mission-a",
            registered_root=relative_root,
            destination=destination,
            identity=identity,
            verified_locks=(),
            completed_shards=completed,
            missing_shards=missing,
            recovered_shards=recovered,
            pending_shard=pending,
        )

    monkeypatch.setattr(artifact, "preflight_resume_generation", fake_resume_plan)

    def fake_metadata(**_kwargs: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        aggregate = {
            "n_runs": 1,
            "n_typed_terminal_outcomes": 0,
            "retained_step_records": 0,
            "failure_code_counts": {"ok": 1},
        }
        payloads: dict[str, tuple[str, Any]] = {}
        for shard_id in artifact.expected_tracking_shards(config, scope="smoke"):
            if not shard_id.startswith("metadata::") or shard_id in {
                "metadata::readme",
                "metadata::index",
            }:
                continue
            if shard_id in {"metadata::failures", "metadata::summaries"}:
                payloads[shard_id] = ("gzip", [])
            else:
                payloads[shard_id] = ("json", aggregate)
        return aggregate, payloads

    monkeypatch.setattr(artifact, "_metadata_payloads", fake_metadata)

    original_write_gzip = artifact._write_gzip_records
    interrupted_during_write = False

    def maybe_interrupt_write(
        path: Path,
        records: Any,
        **kwargs: Any,
    ) -> int:
        nonlocal interrupted_during_write
        if crash_window == "during_write" and not interrupted_during_write:
            interrupted_during_write = True
            temp = kwargs["temp_path"]
            temp.parent.mkdir(parents=True, exist_ok=True)
            temp.write_bytes(b"truncated gzip")
            raise RuntimeError("simulated interruption")
        return original_write_gzip(path, records, **kwargs)

    monkeypatch.setattr(artifact, "_write_gzip_records", maybe_interrupt_write)

    original_record_completed = artifact._record_completed
    interrupted_before_journal = False

    def maybe_interrupt_record(root: Path, shard_id: str, relative_path: str) -> None:
        nonlocal interrupted_before_journal
        if (
            crash_window == "after_publish"
            and shard_id.startswith("case::")
            and not interrupted_before_journal
        ):
            interrupted_before_journal = True
            raise RuntimeError("simulated interruption")
        original_record_completed(root, shard_id, relative_path)

    monkeypatch.setattr(artifact, "_record_completed", maybe_interrupt_record)

    original_publish = artifact._publish_atomic
    interrupted_final_publish = False

    def maybe_interrupt_publish(temp: Path, path: Path) -> None:
        nonlocal interrupted_final_publish
        if (
            crash_window == "final_publish"
            and path.name == "manifest.json"
            or crash_window == "initial_publish"
            and path.name == RESUME_LEDGER_NAME
        ) and not interrupted_final_publish:
            interrupted_final_publish = True
            os.link(temp, path)
            raise RuntimeError("simulated interruption")
        original_publish(temp, path)

    monkeypatch.setattr(artifact, "_publish_atomic", maybe_interrupt_publish)
    monkeypatch.setattr(
        artifact,
        "preflight_finalized_duplicate_cleanup",
        lambda *_args, destination, **_kwargs: SimpleNamespace(
            manifest=destination / "manifest.json",
            duplicate=artifact._final_manifest_temp_path(destination),
        ),
    )
    monkeypatch.setattr(
        tracking_audit,
        "verify_v4_4_tracking_artifact",
        lambda *_args, **_kwargs: {
            "package": "v4_4_velocity_tracking_smoke",
            "scope": "smoke",
            "source_git_revision": identity.source_revision,
            "files_digest": "f" * 64,
            "n_runs": 1,
            "n_typed_terminal_outcomes": 0,
            "retained_step_records": 0,
        },
    )

    def interrupt(_case_id: str, _count: int) -> None:
        raise RuntimeError("simulated interruption")

    with pytest.raises(RuntimeError, match="simulated interruption"):
        artifact.generate_velocity_tracking_package(
            scope="smoke",
            repo_root=tmp_path,
            on_case_complete=(interrupt if crash_window == "after_journal" else None),
        )
    case_path = destination / "cases/case_a/mechanisms/fourbar/runs.jsonl.gz"
    case_digest = sha256_file(case_path) if case_path.exists() else None
    assert case_calls == (
        0 if crash_window in {"during_write", "initial_publish"} else 1
    )
    if crash_window == "during_write":
        assert any((destination / ".v4_pending").glob("*.partial"))
    assert (destination / "manifest.json").exists() is (crash_window == "final_publish")

    result = artifact.generate_velocity_tracking_package(
        scope="smoke", repo_root=tmp_path, resume=True
    )
    assert result["n_runs"] == 1
    assert case_calls == 1
    if case_digest is not None:
        assert sha256_file(case_path) == case_digest
    assert not any((destination / ".v4_pending").glob("*.partial"))
    assert (destination / "manifest.json").is_file()
