"""V4.8 bounded replay and exact registered-dispatch adversarial checks."""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_8_reproducibility import (
    V4_8ReproducibilityError,
    generate_small_uqx_validation_package,
    inspect_registered_resume,
    iter_registered_remaining_ids,
    registered_render_command,
    registered_resume_command,
    registered_verify_command,
    verify_small_uqx_validation_package,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def real_validation_package(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[tuple[Path, dict[str, Any]]]:
    parent = tmp_path_factory.mktemp("v4_8_real_validation")
    package = parent / "package"
    result = generate_small_uqx_validation_package(REPO_ROOT, package)
    yield package, result


def _digest(value: Any) -> str:
    return hashlib.sha256(strict_json(value, indent=None).encode()).hexdigest()


def _write_json(path: Path, value: Any) -> None:
    path.write_text(strict_json(value) + "\n", encoding="utf-8")


def test_real_small_validation_replays_all_three_mounted_arms(
    real_validation_package: tuple[Path, dict[str, Any]],
) -> None:
    package, generated = real_validation_package
    assert generated["status"] == "passed"
    assert generated["bounded_validation_only"] is True
    assert generated["n_records"] == 3
    assert [path.name for path in package.iterdir()].count("manifest.json") == 1
    manifest = json.loads((package / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["bounded_validation_only"] is True
    assert [row["path"] for row in manifest["files"]] == [
        "identity.json",
        "records.json",
        "audit.json",
        "environment.json",
    ]
    members = [package / row["path"] for row in manifest["files"]]
    assert (package / "manifest.json").stat().st_mtime_ns >= max(
        path.stat().st_mtime_ns for path in members
    )
    audit = json.loads((package / "audit.json").read_text(encoding="utf-8"))
    assert audit["status"] == "passed"
    assert audit["full_campaign_claim"] is False
    assert audit["max_residuals"]["retained_u_max_abs"] <= 1e-9
    assert audit["max_residuals"]["virtual_power_abs"] <= 1e-12
    assert verify_small_uqx_validation_package(REPO_ROOT, package) == {
        key: generated[key] for key in generated if key != "root"
    }


def test_validation_replay_rejects_semantic_mutation_even_with_rehashed_file(
    real_validation_package: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    source, _ = real_validation_package
    mutated = tmp_path / "mutated"
    shutil.copytree(source, mutated)
    records_path = mutated / "records.json"
    records = json.loads(records_path.read_text(encoding="utf-8"))
    records[0]["tangent_probe"]["u"][0] += 0.01
    _write_json(records_path, records)
    manifest_path = mutated / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for row in manifest["files"]:
        if row["path"] == "records.json":
            payload = records_path.read_bytes()
            row["sha256"] = hashlib.sha256(payload).hexdigest()
            row["byte_count"] = len(payload)
    manifest["files_digest"] = _digest(manifest["files"])
    manifest["sha256"] = _digest(
        {key: value for key, value in manifest.items() if key != "sha256"}
    )
    _write_json(manifest_path, manifest)
    with pytest.raises(V4_8ReproducibilityError, match="U/Q/X replay changed"):
        verify_small_uqx_validation_package(REPO_ROOT, mutated)


def test_validation_verifier_rejects_root_symlink(
    real_validation_package: tuple[Path, dict[str, Any]], tmp_path: Path
) -> None:
    package, _ = real_validation_package
    alias = tmp_path / "alias"
    alias.symlink_to(package, target_is_directory=True)
    with pytest.raises(V4_8ReproducibilityError, match="package root is invalid"):
        verify_small_uqx_validation_package(REPO_ROOT, alias)


def _journal_fixture(repo: Path) -> tuple[Path, dict[str, Any]]:
    root = repo / "results/v4_review/v4_5_potential_flow_smoke"
    (root / "shards").mkdir(parents=True)
    completed = root / "shards/a.json"
    completed.write_bytes(b"retained completed shard\n")
    completed_digest = hashlib.sha256(completed.read_bytes()).hexdigest()
    identity = {
        "source_revision": "a" * 40,
        "config_digest": "b" * 64,
        "bank_digest": "c" * 64,
        "task_digest": "d" * 64,
        "campaign_id": "v4_5_potential_flow_smoke_v1",
    }
    journal = {
        "schema_version": "v4.production.resume.v2",
        "mission_id": "v4_8_completion_2026_12_08",
        "registered_root": "results/v4_review/v4_5_potential_flow_smoke",
        "package_status": "incomplete",
        "identity": identity,
        "expected_shards": [
            {"shard_id": "a", "path": "shards/a.json"},
            {"shard_id": "b", "path": "shards/b.json"},
            {"shard_id": "c", "path": "shards/c.json"},
        ],
        "completed_shards": [
            {
                "shard_id": "a",
                "path": "shards/a.json",
                "sha256": completed_digest,
            }
        ],
        "pending_shard": {
            "shard_id": "c",
            "path": "shards/c.json",
            "temp_path": ".v4_pending/c.partial",
        },
    }
    _write_json(root / "resume.json", journal)
    script = repo / "scripts/generate_v4_5_potential_flow.py"
    script.parent.mkdir()
    script.write_text(
        "raise SystemExit('fixture must not execute')\n", encoding="utf-8"
    )
    return completed, journal


def test_journal_resume_inspection_hashes_completed_and_lists_exact_remainder(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    _journal_fixture(repo)
    report = inspect_registered_resume(repo, "v4.5-smoke")
    assert report["status"] == "incomplete_active_work"
    assert report["n_remaining"] == 2
    assert list(iter_registered_remaining_ids(repo, "v4.5-smoke")) == ["b", "c"]
    command = registered_resume_command(repo, "v4.5-smoke")
    assert command == (
        sys.executable,
        str(repo / "scripts/generate_v4_5_potential_flow.py"),
        "--scope",
        "smoke",
        "--resume",
    )
    missing = repo / "results/v4_review/v4_5_potential_flow_smoke/shards/b.json"
    assert not missing.exists()


def test_journal_resume_inspection_rejects_changed_completed_bytes(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    completed, _ = _journal_fixture(repo)
    completed.write_bytes(b"changed\n")
    with pytest.raises(V4_8ReproducibilityError, match="digest changed"):
        inspect_registered_resume(repo, "v4.5-smoke")


def test_closeout_dispatch_uses_only_approved_verify_and_retained_render_args(
    tmp_path: Path,
) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    script = repo / "scripts/generate_v4_8_trade_space_closeout.py"
    script.parent.mkdir()
    script.write_text(
        "raise SystemExit('fixture must not execute')\n", encoding="utf-8"
    )
    assert registered_verify_command(repo, "v4.8-closeout") == (
        sys.executable,
        str(script),
        "--verify",
    )
    output = tmp_path / "derived"
    assert registered_render_command(repo, output) == (
        sys.executable,
        str(script),
        "--render-retained",
        "--output",
        str(output),
    )
    assert not output.exists()
    with pytest.raises(V4_8ReproducibilityError, match="disjoint"):
        registered_render_command(repo, repo / "derived")
    output.mkdir()
    with pytest.raises(V4_8ReproducibilityError, match="occupied"):
        registered_render_command(repo, output)
