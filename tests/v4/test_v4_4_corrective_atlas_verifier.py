"""Source-only checks for the V4.4 corrective atlas verification profile."""

from __future__ import annotations

import copy
import gzip
import io
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_4_atlas_artifact as atlas
from inequality_mechanisms.audits import v4_production_guard as guard
from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    read_json_text,
    sha256,
    strict_json,
)
from inequality_mechanisms.experiments.v4 import (
    intrinsic_velocity_atlas_corrective as corrective,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)


def _write_json(path: Path, payload: Any) -> None:
    path.write_text(strict_json(payload) + "\n", encoding="utf-8")


def _corrective_identity_fixture(
    root: Path,
) -> tuple[
    dict[str, Any],
    dict[str, Any],
    dict[str, Any],
    str,
]:
    config = corrective.default_corrective_velocity_atlas_config()
    task_bank = corrective.corrective_task_bank()
    _write_json(root / "task_bank.json", task_bank)
    task_digest = sha256(strict_json(task_bank, indent=None).encode("utf-8"))
    config_digest = sha256(strict_json(config, indent=None).encode("utf-8"))
    revision = "d" * 40

    registry = guard.load_mission_registry(atlas.CANONICAL_REPO_ROOT)
    locks = guard.verify_mission_locks(atlas.CANONICAL_REPO_ROOT, registry)
    lock_payload = [
        {"path": lock.path, "kind": lock.kind, "object_id": lock.object_id}
        for lock in locks
    ]
    identity = {
        "source_revision": revision,
        "config_digest": config_digest,
        "bank_digest": config["source"]["files_digest"],
        "task_digest": task_digest,
        "campaign_id": corrective.CORRECTIVE_CAMPAIGN_ID,
    }
    envelope = {
        "mission_id": registry.mission_id,
        "registered_root": atlas.CORRECTIVE_ATLAS_OUTPUT_REL.as_posix(),
        "production_identity": identity,
        "verified_mission_locks": lock_payload,
    }
    manifest = {
        "schema_version": atlas.CORRECTIVE_ATLAS_MANIFEST_SCHEMA,
        "package": atlas.CORRECTIVE_ATLAS_PACKAGE,
        "mission_id": registry.mission_id,
        "registered_root": atlas.CORRECTIVE_ATLAS_OUTPUT_REL.as_posix(),
        "production_identity": identity,
        "source_git_revision": revision,
        "source_git_dirty": False,
        "predecessor": copy.deepcopy(corrective.CORRECTIVE_PREDECESSOR),
        "correction_findings": list(corrective.CORRECTIVE_FINDINGS),
        "inspector_transport": atlas._corrective_inspector_transport_contract(),
        "config_digest": config_digest,
        "task_bank_digest": task_digest,
        "case_ids": list(atlas.ATLAS_CASE_IDS),
        "n_rows": 55_539,
        "n_pairs": 18_513,
        "n_ik_requests": 55_539 * 24,
        "n_cases": 17,
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "n_files": 0,
        "files": [],
        "files_digest": "0" * 64,
    }
    source_lock = {
        "schema_version": corrective.CORRECTIVE_SOURCE_LOCK_SCHEMA,
        "generation_git_revision": revision,
        "frozen_source": config["source"],
        "verified_source": {},
        "predecessor": copy.deepcopy(corrective.CORRECTIVE_PREDECESSOR),
        **envelope,
    }
    _write_json(root / "production_identity.json", envelope)
    _write_json(
        root / "coverage.json",
        {
            "mode": "canonical_corrective_no_reselection",
            "correction_findings": list(corrective.CORRECTIVE_FINDINGS),
        },
    )
    _write_json(
        root / "validation.json",
        {
            "correction_findings": list(corrective.CORRECTIVE_FINDINGS),
            "inspector_schema_version": atlas.INSPECTOR_SHARD_SCHEMA_V1,
            "inspector_projection_profile": atlas.INSPECTOR_SHARDED_PROFILE_V1,
            "inspector_transport": atlas._corrective_inspector_transport_contract(),
            "grid_coordinate_contract": "grid[i,j]_maps_to_plot_x_i_y_j",
            "predecessor": copy.deepcopy(corrective.CORRECTIVE_PREDECESSOR),
            **envelope,
        },
    )
    return manifest, config, source_lock, revision


def test_corrective_profile_dispatches_without_historical_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake(root: Path | str, **kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        return {"root": str(root)}

    monkeypatch.setattr(atlas, "_verify_v4_4_atlas_profile", fake)
    assert atlas.verify_v4_4_corrective_atlas_artifact("candidate") == {
        "root": "candidate"
    }
    assert captured["manifest_schema"] == atlas.CORRECTIVE_ATLAS_MANIFEST_SCHEMA
    assert captured["package"] == atlas.CORRECTIVE_ATLAS_PACKAGE
    assert captured["allow_pinned_historical"] is False
    assert captured["corrective"] is True
    assert callable(captured["config_loader"])


def test_corrective_verifier_rejects_symlinked_package_root(tmp_path: Path) -> None:
    package = tmp_path / "package"
    package.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(package, target_is_directory=True)
    with pytest.raises(V4_4ArtifactError, match="root cannot be a symlink"):
        atlas.verify_v4_4_corrective_atlas_artifact(alias)


def test_corrective_identity_documents_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(atlas, "_verify_corrective_source_revision", lambda *_: None)
    manifest, config, source_lock, revision = _corrective_identity_fixture(tmp_path)
    atlas._verify_corrective_package_identity(
        tmp_path,
        manifest=manifest,
        config=config,
        source_lock=source_lock,
        revision=revision,
    )


@pytest.mark.parametrize(
    "damage",
    ("manifest_predecessor", "source_schema", "task_bank", "validation_marker"),
)
def test_corrective_identity_tampering_is_rejected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    damage: str,
) -> None:
    monkeypatch.setattr(atlas, "_verify_corrective_source_revision", lambda *_: None)
    manifest, config, source_lock, revision = _corrective_identity_fixture(tmp_path)
    if damage == "manifest_predecessor":
        manifest["predecessor"]["baseline_git_tree"] = "0" * 40
    elif damage == "source_schema":
        source_lock["schema_version"] = "wrong"
    elif damage == "task_bank":
        task_bank = corrective.corrective_task_bank()
        task_bank["case_ids"].pop()
        _write_json(tmp_path / "task_bank.json", task_bank)
    else:
        validation_path = tmp_path / "validation.json"
        validation = read_json_text(validation_path.read_text())
        validation["inspector_schema_version"] = "markerless"
        _write_json(validation_path, validation)
    with pytest.raises(V4_4ArtifactError):
        atlas._verify_corrective_package_identity(
            tmp_path,
            manifest=manifest,
            config=config,
            source_lock=source_lock,
            revision=revision,
        )


def test_corrective_source_revision_must_exist_in_git() -> None:
    with pytest.raises(V4_4ArtifactError, match="source Git lookup failed"):
        atlas._verify_corrective_source_revision(
            "d" * 40,
            corrective.default_corrective_velocity_atlas_config(),
        )


def test_sharded_inspector_rejects_gzip_expansion_beyond_canonical_payload(
    tmp_path: Path,
) -> None:
    expected = {"schema_version": "small", "rows": []}
    path = tmp_path / "bomb.json.gz"
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
    ):
        stream.write((strict_json(expected) + "\n").encode("utf-8"))
        stream.write(b"x" * 5_000_000)
    with pytest.raises(V4_4ArtifactError, match="deterministic canonical gzip"):
        atlas._read_exact_gzip_inspector(path, expected)


@pytest.mark.parametrize("suffix_kind", ("zero_padding", "second_member"))
def test_sharded_inspector_rejects_trailing_gzip_transport(
    tmp_path: Path,
    suffix_kind: str,
) -> None:
    expected = {"schema_version": "small", "rows": []}
    canonical = (strict_json(expected) + "\n").encode("utf-8")
    path = tmp_path / "trailing.json.gz"
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
    ):
        stream.write(canonical)
    if suffix_kind == "zero_padding":
        with path.open("ab") as raw:
            raw.write(b"\0" * 1_024)
    else:
        member = io.BytesIO()
        with gzip.GzipFile(filename="", fileobj=member, mode="wb", mtime=0) as stream:
            stream.write(b"{}\n")
        with path.open("ab") as raw:
            raw.write(member.getvalue())
    with pytest.raises(V4_4ArtifactError, match="deterministic canonical gzip"):
        atlas._read_exact_gzip_inspector(path, expected)


def test_case_row_reader_rejects_oversize_decompressed_record(
    tmp_path: Path,
) -> None:
    path = tmp_path / "oversize.jsonl.gz"
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
    ):
        stream.write(b'{"payload":"')
        stream.write(b"x" * atlas.ATLAS_MAX_JSONL_RECORD_BYTES)
        stream.write(b'"}\n')
    with pytest.raises(V4_4ArtifactError, match="decompressed byte ceiling"):
        list(atlas.iter_case_rows(path))


@pytest.mark.parametrize(
    ("payload", "message"),
    ((b"{}", "end with a newline"), (b"  \n", "blank records")),
)
def test_case_row_reader_rejects_noncanonical_record_framing(
    tmp_path: Path,
    payload: bytes,
    message: str,
) -> None:
    path = tmp_path / "noncanonical.jsonl.gz"
    with (
        path.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as stream,
    ):
        stream.write(payload)
    with pytest.raises(V4_4ArtifactError, match=message):
        list(atlas.iter_case_rows(path))


def test_bounded_metadata_reader_rejects_before_unbounded_read(tmp_path: Path) -> None:
    path = tmp_path / "metadata.json"
    path.write_bytes(b'{"too_large":true}')
    with pytest.raises(V4_4ArtifactError, match="8-byte ceiling"):
        atlas._read_bounded_json(path, max_bytes=8, label="test metadata")


def test_inventory_hash_enforces_member_ceiling_before_streaming(
    tmp_path: Path,
) -> None:
    path = tmp_path / "member.bin"
    path.write_bytes(b"oversize")
    with pytest.raises(V4_4ArtifactError, match="4-byte ceiling"):
        atlas._streaming_file_record(path, rel="member.bin", max_bytes=4)


def test_atlas_inventory_rejects_entry_flood_before_accumulation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for index in range(3):
        (tmp_path / f"extra-{index}.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(atlas, "ATLAS_MAX_PACKAGE_ENTRIES", 2)
    with pytest.raises(V4_4ArtifactError, match="entry ceiling"):
        atlas.inventory_atlas_files(tmp_path, ())


def test_sharded_inspector_rejects_envelope_profile_mutation() -> None:
    expected = {
        "schema_version": atlas.INSPECTOR_SHARD_SCHEMA_V1,
        "projection_profile": atlas.INSPECTOR_SHARDED_PROFILE_V1,
        "case_id": "case",
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "directions": ["positive_x"],
        "ik_policies": ["exact"],
        "rate_policies": ["report_only"],
        "units": {},
        "rows": [
            {
                "q_sample_id": "sample",
                "grid_index": [0, 0],
                "mechanism_id": "fourbar",
            }
        ],
    }
    actual = copy.deepcopy(expected)
    actual["projection_profile"] = "wrong"
    with pytest.raises(V4_4ArtifactError, match="metadata"):
        atlas._verify_inspector_payload(
            actual,
            expected,
            label="mutated sharded",
            legacy=False,
            sharded=True,
        )


@pytest.mark.parametrize(
    "damage",
    (
        "coverage_case_count",
        "coverage_mechanisms",
        "coverage_statuses",
        "validation_failure_count",
        "case_identity",
        "case_summary_count",
    ),
)
def test_corrective_closeout_documents_are_fully_recomputed(
    tmp_path: Path,
    damage: str,
) -> None:
    manifest, config, _source_lock, _revision = _corrective_identity_fixture(tmp_path)
    per_arm = {mechanism: 18_513 for mechanism in FROZEN_MECHANISM_IDS}
    statuses = {"regular": 55_539}
    live_source: dict[str, Any] = {}
    case_catalog = [
        {
            "case_id": case_id,
            "n_records": 3_267,
            "href": f"cases/{case_id}/index.html",
            "assets": {"sentinel": case_id},
            "color_limits": {},
        }
        for case_id in atlas.ATLAS_CASE_IDS
    ]
    coverage = {
        "mode": "canonical_corrective_no_reselection",
        "n_rows": 55_539,
        "n_cases": 17,
        "n_pairs": 18_513,
        "n_ik_requests": 55_539 * 24,
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "n_rows_per_arm": per_arm,
        "mechanisms": list(FROZEN_MECHANISM_IDS),
        "status_counts": statuses,
        "correction_findings": list(corrective.CORRECTIVE_FINDINGS),
    }
    production = read_json_text((tmp_path / "production_identity.json").read_text())
    validation = {
        "source_lock": live_source,
        "no_inference_statement": config["no_inference_statement"],
        "n_typed_failures": 0,
        "n_silent_drops": 0,
        "status_counts": statuses,
        "require_full_corpus": True,
        "n_ik_requests": 55_539 * 24,
        "correction_findings": list(corrective.CORRECTIVE_FINDINGS),
        "inspector_schema_version": atlas.INSPECTOR_SHARD_SCHEMA_V1,
        "inspector_projection_profile": atlas.INSPECTOR_SHARDED_PROFILE_V1,
        "inspector_transport": atlas._corrective_inspector_transport_contract(),
        "grid_coordinate_contract": "grid[i,j]_maps_to_plot_x_i_y_j",
        "predecessor": corrective.CORRECTIVE_PREDECESSOR,
        **production,
    }
    if damage == "coverage_case_count":
        coverage["n_cases"] = 16
    elif damage == "coverage_mechanisms":
        coverage["mechanisms"] = list(reversed(FROZEN_MECHANISM_IDS))
    elif damage == "coverage_statuses":
        coverage["status_counts"] = {"regular": 55_538, "singular": 1}
    elif damage == "validation_failure_count":
        validation["n_silent_drops"] = 1
    elif damage == "case_identity":
        case_catalog[0]["case_id"] = "wrong"
    else:
        case_catalog[0]["n_records"] = 3_266
    _write_json(tmp_path / "coverage.json", coverage)
    _write_json(tmp_path / "validation.json", validation)
    _write_json(tmp_path / "cases.json", case_catalog)
    with pytest.raises(V4_4ArtifactError, match="corrective .* mismatch"):
        atlas._verify_corrective_closeout_documents(
            tmp_path,
            config=config,
            manifest=manifest,
            live_source=live_source,
            n_rows=55_539,
            n_pairs=18_513,
            n_ik=55_539 * 24,
            per_arm=per_arm,
            statuses=statuses,
            case_catalog=[
                {
                    "case_id": case_id,
                    "n_records": 3_267,
                    "href": f"cases/{case_id}/index.html",
                    "assets": {"sentinel": case_id},
                    "color_limits": {},
                }
                for case_id in atlas.ATLAS_CASE_IDS
            ],
        )
