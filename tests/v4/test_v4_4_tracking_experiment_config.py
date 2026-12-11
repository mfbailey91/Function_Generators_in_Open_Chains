"""Prospective V4-406/407 selection and denominator locks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from inequality_mechanisms.audits.v4_4_artifact import V4_4ArtifactError
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    MAX_TRACKING_METADATA_BYTES,
    TRACKING_SMOKE_ROOT,
    TRACKING_STUDY_ROOT,
    load_velocity_tracking_experiment,
    tracking_experiment_digest,
    tracking_policies,
)


def test_tracking_matrix_is_frozen_before_outcomes() -> None:
    config = load_velocity_tracking_experiment()
    assert config["outputs"] == {
        "smoke": TRACKING_SMOKE_ROOT.as_posix(),
        "study": TRACKING_STUDY_ROOT.as_posix(),
    }
    assert config["smoke"]["expected_base_runs"] == 768
    assert config["study"]["expected_base_runs"] == 36_720
    assert config["study"]["refinement"]["expected_additional_runs"] == 4_080
    assert len(tracking_policies(config)) == 10
    assert len(tracking_experiment_digest(config)) == 64
    assert "before comparative tracking outcomes" in config["selection_statement"]
    assert config["storage"] == {
        "trajectory_transport": "gzip_jsonl",
        "trajectory_shard_axes": ["case_id", "mechanism_id"],
        "expected_trajectory_shards": {"smoke": 12, "study": 51},
        "max_jsonl_record_bytes": 16_000_000,
        "max_metadata_bytes": 5_000_000,
        "max_package_entries": 2_000,
        "max_trajectory_shard_bytes": 90_000_000,
        "retain_every_accepted_step": True,
        "retain_failed_attempts": True,
        "strict_finite_json": True,
    }


def _copy_config(tmp_path: Path) -> tuple[Path, dict[str, object]]:
    source = Path("configs/v4/velocity_tracking_experiment_v1.json")
    payload = json.loads(source.read_text(encoding="utf-8"))
    target = tmp_path / "config.json"
    target.write_text(json.dumps(payload), encoding="utf-8")
    return target, payload


def test_arbitrary_config_is_bounded_before_json_parsing(tmp_path: Path) -> None:
    path = tmp_path / "oversized-config.json"
    path.write_bytes(b" " * (MAX_TRACKING_METADATA_BYTES + 1))
    with pytest.raises(V4_4ArtifactError, match="byte ceiling"):
        load_velocity_tracking_experiment(path)


def test_count_or_policy_mutations_fail_closed(tmp_path: Path) -> None:
    path, payload = _copy_config(tmp_path)
    payload["study"]["expected_base_runs"] -= 1  # type: ignore[index]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="run count"):
        load_velocity_tracking_experiment(path)

    path, payload = _copy_config(tmp_path)
    payload["common"]["policies"][0]["damping"] = 0.05  # type: ignore[index]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises((V4_4ArtifactError, ValueError)):
        load_velocity_tracking_experiment(path)


def test_grid_boolean_and_contract_digest_mutations_fail(tmp_path: Path) -> None:
    path, payload = _copy_config(tmp_path)
    payload["smoke"]["grid_indices"][0][0] = True  # type: ignore[index]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="integer pairs"):
        load_velocity_tracking_experiment(path)

    path, payload = _copy_config(tmp_path)
    payload["contract"]["base_sha256"] = "0" * 64  # type: ignore[index]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="digest"):
        load_velocity_tracking_experiment(path)


def test_structurally_valid_alternate_selection_is_rejected(tmp_path: Path) -> None:
    path, payload = _copy_config(tmp_path)
    payload["smoke"]["case_ids"] = list(  # type: ignore[index]
        reversed(payload["smoke"]["case_ids"])  # type: ignore[index]
    )
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="canonical config"):
        load_velocity_tracking_experiment(path)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("trajectory_shard_axes", ["case_id"]),
        ("expected_trajectory_shards", {"smoke": 4, "study": 17}),
        ("max_jsonl_record_bytes", 16_000_001),
        ("max_metadata_bytes", 5_000_001),
        ("max_package_entries", 2_001),
        ("max_trajectory_shard_bytes", 100_000_001),
    ],
)
def test_storage_topology_and_blob_ceiling_mutations_fail_closed(
    tmp_path: Path, field: str, value: object
) -> None:
    path, payload = _copy_config(tmp_path)
    payload["storage"][field] = value  # type: ignore[index]
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(V4_4ArtifactError, match="storage topology"):
        load_velocity_tracking_experiment(path)
