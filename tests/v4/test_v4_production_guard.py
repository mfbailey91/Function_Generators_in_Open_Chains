"""Mission-wide production and append-only resume guard tests."""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_production_guard as guard

ROOT_A = "results/v4_review/v4_4_new_evidence"
ROOT_B = "results/v4_review/v4_7_population"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")


@pytest.fixture
def mission_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", "mission")
    _git(repo, "config", "user.name", "V4 Guard Test")
    _git(repo, "config", "user.email", "v4-guard@example.invalid")

    protected = (
        "results/v3_review/baseline",
        "results/v4_review/v4_4_frozen",
    )
    contracts = (
        "configs/v4/contract_a.json",
        "configs/v4/contract_b.json",
    )
    for index, relative in enumerate(protected):
        path = repo / relative / "data.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"protected-{index}\n")
    for index, relative in enumerate(contracts):
        path = repo / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"contract": index}) + "\n")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "baseline locks")
    base = _git(repo, "rev-parse", "HEAD")

    mission = {
        "schema_version": 1,
        "mission_id": "test_v4_completion",
        "branch": "mission",
        "base_commit": base,
        "protected_roots": [
            {
                "path": relative,
                "baseline_git_tree": _git(repo, "rev-parse", f"{base}:{relative}"),
            }
            for relative in protected
        ],
        "frozen_contracts": [
            {
                "path": relative,
                "baseline_git_blob": _git(repo, "rev-parse", f"{base}:{relative}"),
            }
            for relative in contracts
        ],
        "stages": [
            {"id": "V4.4", "result_roots": [ROOT_A]},
            {"id": "V4.7", "result_roots": [ROOT_B]},
        ],
    }
    _write_json(repo / guard.MISSION_REL, mission)
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "mission registry")
    assert not _git(repo, "status", "--porcelain")
    return repo


def _inputs() -> guard.CampaignInputs:
    return guard.CampaignInputs(
        config_digest=DIGEST_A,
        bank_digest=DIGEST_B,
        task_digest=DIGEST_C,
        campaign_id="campaign-fixed-before-generation",
    )


def _identity(repo: Path) -> guard.ProductionIdentity:
    return guard.ProductionIdentity(
        source_revision=_git(repo, "rev-parse", "HEAD"),
        config_digest=DIGEST_A,
        bank_digest=DIGEST_B,
        task_digest=DIGEST_C,
        campaign_id="campaign-fixed-before-generation",
    )


def _resume_payload(
    repo: Path,
    *,
    status: str = "incomplete",
    completed_digest: str | None = None,
    pending_shard: dict[str, str] | None = None,
) -> tuple[dict[str, Any], dict[str, str]]:
    expected = {"shard-000": "shards/000.json", "shard-001": "shards/001.json"}
    digest = (
        guard.sha256_file(repo / ROOT_B / expected["shard-000"])
        if completed_digest is None
        else completed_digest
    )
    identity = _identity(repo)
    payload = {
        "schema_version": guard.RESUME_SCHEMA,
        "mission_id": "test_v4_completion",
        "registered_root": ROOT_B,
        "package_status": status,
        "identity": {
            "source_revision": identity.source_revision,
            "config_digest": identity.config_digest,
            "bank_digest": identity.bank_digest,
            "task_digest": identity.task_digest,
            "campaign_id": identity.campaign_id,
        },
        "expected_shards": [
            {"shard_id": shard_id, "path": relative}
            for shard_id, relative in sorted(expected.items())
        ],
        "completed_shards": [
            {
                "shard_id": "shard-000",
                "path": expected["shard-000"],
                "sha256": digest,
            }
        ],
        "pending_shard": pending_shard,
    }
    return payload, expected


def _incomplete_package(repo: Path) -> tuple[Path, dict[str, str]]:
    root = repo / ROOT_B
    completed = root / "shards/000.json"
    completed.parent.mkdir(parents=True)
    completed.write_text('{"shard": 0}\n')
    payload, expected = _resume_payload(repo)
    _write_json(root / guard.RESUME_LEDGER_NAME, payload)
    return root, expected


def _declare_pending(
    root: Path,
    expected: dict[str, str],
    *,
    temp_path: str = ".v4_pending/shard-001.partial",
) -> Path:
    ledger_path = root / guard.RESUME_LEDGER_NAME
    payload = json.loads(ledger_path.read_text(encoding="utf-8"))
    payload["pending_shard"] = {
        "shard_id": "shard-001",
        "path": expected["shard-001"],
        "temp_path": temp_path,
    }
    _write_json(ledger_path, payload)
    return root / temp_path


def test_fresh_preflight_verifies_every_lock_without_mutation(
    mission_repo: Path,
) -> None:
    destination = mission_repo / ROOT_A
    plan = guard.preflight_fresh_generation(
        mission_repo,
        registered_root=ROOT_A,
        inputs=_inputs(),
    )
    assert plan.destination == destination
    assert not destination.exists()
    assert plan.identity.source_revision == _git(mission_repo, "rev-parse", "HEAD")
    assert {(item.kind, item.path) for item in plan.verified_locks} == {
        ("tree", "results/v3_review/baseline"),
        ("tree", "results/v4_review/v4_4_frozen"),
        ("blob", "configs/v4/contract_a.json"),
        ("blob", "configs/v4/contract_b.json"),
    }


@pytest.mark.parametrize("checkout", ["other_branch", "detached"])
def test_fresh_requires_exact_attached_mission_branch(
    mission_repo: Path,
    checkout: str,
) -> None:
    if checkout == "other_branch":
        _git(mission_repo, "switch", "-c", "other")
    else:
        _git(mission_repo, "switch", "--detach")
    with pytest.raises(guard.ProductionSourceError, match="mission branch"):
        guard.preflight_fresh_generation(
            mission_repo,
            registered_root=ROOT_A,
            inputs=_inputs(),
        )
    assert not (mission_repo / ROOT_A).exists()


@pytest.mark.parametrize(
    "registered,destination",
    [
        ("results/v4_review/not_registered", None),
        (ROOT_A, Path("results/v4_review")),
        (ROOT_A, Path(ROOT_A) / "child"),
        (ROOT_A, Path("results/v4_review/../v4_review/v4_4_new_evidence")),
    ],
)
def test_fresh_requires_the_exact_registered_destination(
    mission_repo: Path,
    registered: str,
    destination: Path | None,
) -> None:
    with pytest.raises(guard.ProductionPathError):
        guard.preflight_fresh_generation(
            mission_repo,
            registered_root=registered,
            inputs=_inputs(),
            destination=destination,
        )
    assert not (mission_repo / ROOT_A).exists()


def test_fresh_rejects_symlink_alias_into_frozen_evidence(mission_repo: Path) -> None:
    target = mission_repo / ROOT_A
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(
        mission_repo / "results/v3_review/baseline", target_is_directory=True
    )
    with pytest.raises(
        guard.V4ProductionGuardError, match="symlink|overlaps frozen evidence"
    ):
        guard.preflight_fresh_generation(
            mission_repo,
            registered_root=ROOT_A,
            inputs=_inputs(),
        )
    assert target.is_symlink()


def test_fresh_rejects_even_an_empty_occupied_root(mission_repo: Path) -> None:
    target = mission_repo / ROOT_A
    target.mkdir(parents=True)
    with pytest.raises(guard.ProductionPathError, match="occupied"):
        guard.preflight_fresh_generation(
            mission_repo,
            registered_root=ROOT_A,
            inputs=_inputs(),
        )
    assert target.is_dir() and not list(target.iterdir())


def test_fresh_rejects_dirty_source_before_creating_destination(
    mission_repo: Path,
) -> None:
    (mission_repo / "dirty.py").write_text("dirty\n")
    with pytest.raises(guard.ProductionSourceError, match="clean committed"):
        guard.preflight_fresh_generation(
            mission_repo,
            registered_root=ROOT_A,
            inputs=_inputs(),
        )
    assert not (mission_repo / ROOT_A).exists()


def test_initialization_recovery_allows_only_the_fixed_writer_temp(
    mission_repo: Path,
) -> None:
    root = mission_repo / ROOT_A
    temp = root / ".v4_pending/resume.json.initial"
    temp.parent.mkdir(parents=True)
    temp.write_text("partial writer transaction\n")
    plan = guard.preflight_initialization_recovery(
        mission_repo,
        registered_root=ROOT_A,
        inputs=_inputs(),
        initial_temp_relative_path=".v4_pending/resume.json.initial",
    )
    assert plan.destination == root
    assert plan.initial_temp == temp
    assert plan.initial_temp_sha256 == guard.sha256_file(temp)
    assert temp.read_text() == "partial writer transaction\n"


def test_initialization_recovery_rejects_undeclared_or_symlinked_bytes(
    mission_repo: Path,
) -> None:
    root = mission_repo / ROOT_A
    root.mkdir(parents=True)
    extra = root / "unexpected.bin"
    extra.write_bytes(b"not writer-owned")
    with pytest.raises(guard.ProductionResumeError, match="undeclared bytes"):
        guard.preflight_initialization_recovery(
            mission_repo,
            registered_root=ROOT_A,
            inputs=_inputs(),
            initial_temp_relative_path=".v4_pending/resume.json.initial",
        )
    assert extra.read_bytes() == b"not writer-owned"
    extra.unlink()
    outside = mission_repo.parent / "outside-initialization"
    outside.mkdir()
    victim = outside / "resume.json.initial"
    victim.write_bytes(b"outside")
    (root / ".v4_pending").symlink_to(outside, target_is_directory=True)
    with pytest.raises(guard.V4ProductionGuardError, match="symlink"):
        guard.preflight_initialization_recovery(
            mission_repo,
            registered_root=ROOT_A,
            inputs=_inputs(),
            initial_temp_relative_path=".v4_pending/resume.json.initial",
        )
    assert victim.read_bytes() == b"outside"


def test_lock_verification_rejects_tampered_frozen_blob(mission_repo: Path) -> None:
    registry = guard.load_mission_registry(mission_repo)
    (mission_repo / "configs/v4/contract_b.json").write_text("tampered\n")
    with pytest.raises(guard.MissionRegistryError, match="working blob"):
        guard.verify_mission_locks(mission_repo, registry)


def test_lock_verification_rejects_new_descendant_in_protected_tree(
    mission_repo: Path,
) -> None:
    registry = guard.load_mission_registry(mission_repo)
    extra = mission_repo / "results/v3_review/baseline/untracked.txt"
    extra.write_text("not frozen\n")
    with pytest.raises(guard.MissionRegistryError, match="working tree changed"):
        guard.verify_mission_locks(mission_repo, registry)


def test_resume_returns_only_verified_missing_shards_without_mutation(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    plan = guard.preflight_resume_generation(
        mission_repo,
        registered_root=ROOT_B,
        expected_identity=_identity(mission_repo),
        expected_shards=expected,
    )
    assert [item.shard_id for item in plan.completed_shards] == ["shard-000"]
    assert [item.shard_id for item in plan.missing_shards] == ["shard-001"]
    assert plan.missing_shards[0].path == root / "shards/001.json"
    assert not plan.missing_shards[0].path.exists()


def test_duplicate_safe_json_rejects_oversized_metadata(tmp_path: Path) -> None:
    path = tmp_path / "oversized.json"
    path.write_bytes(b" " * (guard.MAX_PRODUCTION_METADATA_BYTES + 1))
    with pytest.raises(guard.MissionRegistryError, match="byte ceiling"):
        guard._duplicate_safe_json(path)


def test_resume_rejects_extra_and_symlink_members_before_mutation(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    extra = root / "unexpected.bin"
    extra.write_bytes(b"must survive")
    with pytest.raises(guard.ProductionResumeError, match="undeclared"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )
    assert extra.read_bytes() == b"must survive"
    extra.unlink()

    outside = mission_repo.parent / "outside-resume-extra"
    outside.write_bytes(b"outside")
    link = root / "unexpected-link"
    link.symlink_to(outside)
    with pytest.raises(guard.ProductionResumeError, match="symlink"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )
    assert outside.read_bytes() == b"outside"


def test_resume_rejects_package_entry_flood_before_mutation(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    flood = root / "entry-flood"
    flood.mkdir()
    for index in range(guard.MAX_PRODUCTION_PACKAGE_ENTRIES):
        (flood / f"{index:04d}").touch()
    sentinel = flood / "0000"
    with pytest.raises(guard.ProductionResumeError, match="2000-entry ceiling"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )
    assert sentinel.exists()


def test_resume_requires_exact_attached_mission_branch(mission_repo: Path) -> None:
    _, expected = _incomplete_package(mission_repo)
    identity = _identity(mission_repo)
    _git(mission_repo, "switch", "-c", "other")
    with pytest.raises(guard.ProductionSourceError, match="mission branch"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=identity,
            expected_shards=expected,
        )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("source_revision", "1" * 40),
        ("config_digest", "2" * 64),
        ("bank_digest", "3" * 64),
        ("task_digest", "4" * 64),
        ("campaign_id", "different-campaign"),
    ],
)
def test_resume_rejects_any_source_config_bank_task_or_campaign_mismatch(
    mission_repo: Path,
    field: str,
    value: str,
) -> None:
    _, expected = _incomplete_package(mission_repo)
    identity = replace(_identity(mission_repo), **{field: value})
    with pytest.raises(guard.ProductionResumeError, match="mismatch"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=identity,
            expected_shards=expected,
        )


def test_resume_rejects_tampered_completed_shard(mission_repo: Path) -> None:
    root, expected = _incomplete_package(mission_repo)
    (root / expected["shard-000"]).write_text("tampered after ledger\n")
    with pytest.raises(guard.ProductionResumeError, match="hash mismatch"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )


def test_resume_never_overwrites_an_unverified_missing_shard(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    pending = root / expected["shard-001"]
    pending.write_text("unverified partial bytes\n")
    with pytest.raises(guard.ProductionResumeError, match="occupy"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )
    assert pending.read_text() == "unverified partial bytes\n"


def test_resume_can_report_an_opt_in_hash_stable_recoverable_shard(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    temp = _declare_pending(root, expected)
    pending = root / expected["shard-001"]
    pending.write_text('{"shard": 1}\n')
    digest = guard.sha256_file(pending)
    plan = guard.preflight_resume_generation(
        mission_repo,
        registered_root=ROOT_B,
        expected_identity=_identity(mission_repo),
        expected_shards=expected,
        recoverable_shards={"shard-001": digest},
    )
    assert plan.missing_shards == ()
    assert [(item.shard_id, item.sha256) for item in plan.recovered_shards] == [
        ("shard-001", digest)
    ]
    assert plan.pending_shard is not None
    assert plan.pending_shard.shard_id == "shard-001"
    assert plan.pending_shard.temp_path == temp
    assert pending.read_text() == '{"shard": 1}\n'

    with pytest.raises(guard.ProductionResumeError, match="hash changed"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
            recoverable_shards={"shard-001": "0" * 64},
        )


def test_resume_recovery_requires_predeclared_pending_provenance(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    candidate = root / expected["shard-001"]
    candidate.write_text('{"shard": 1}\n')
    with pytest.raises(guard.ProductionResumeError, match="predeclared pending"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
            recoverable_shards={"shard-001": guard.sha256_file(candidate)},
        )


def test_resume_hash_checks_predeclared_pending_temp_without_adopting_it(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    temp = _declare_pending(root, expected)
    temp.parent.mkdir(parents=True)
    temp.write_text("complete pending transport bytes\n")
    digest = guard.sha256_file(temp)
    plan = guard.preflight_resume_generation(
        mission_repo,
        registered_root=ROOT_B,
        expected_identity=_identity(mission_repo),
        expected_shards=expected,
        pending_temp_sha256=digest,
    )
    assert plan.recovered_shards == ()
    assert [item.shard_id for item in plan.missing_shards] == ["shard-001"]
    assert plan.pending_shard is not None
    assert plan.pending_shard.temp_path == temp
    assert plan.pending_shard.temp_sha256 == digest
    assert temp.read_text() == "complete pending transport bytes\n"

    with pytest.raises(guard.ProductionResumeError, match="hash changed"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
            pending_temp_sha256="0" * 64,
        )


def test_resume_rejects_unscoped_or_unbound_pending_temp(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    _declare_pending(root, expected, temp_path="shards/shard-001.partial")
    with pytest.raises(guard.ProductionResumeError, match="inside .v4_pending"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )

    payload, _ = _resume_payload(mission_repo)
    _write_json(root / guard.RESUME_LEDGER_NAME, payload)
    with pytest.raises(guard.ProductionResumeError, match="requires pending_shard"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
            pending_temp_sha256="0" * 64,
        )


def test_resume_rejects_incomplete_ledger_with_no_missing_shards(
    mission_repo: Path,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    second = root / expected["shard-001"]
    second.write_text('{"shard": 1}\n')
    payload = json.loads((root / guard.RESUME_LEDGER_NAME).read_text())
    payload["completed_shards"].append(
        {
            "shard_id": "shard-001",
            "path": expected["shard-001"],
            "sha256": guard.sha256_file(second),
        }
    )
    _write_json(root / guard.RESUME_LEDGER_NAME, payload)
    with pytest.raises(guard.ProductionResumeError, match="no missing shards"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )


@pytest.mark.parametrize("completed_marker", ["ledger", "manifest"])
def test_resume_rejects_completed_packages(
    mission_repo: Path,
    completed_marker: str,
) -> None:
    root, expected = _incomplete_package(mission_repo)
    if completed_marker == "ledger":
        payload = json.loads((root / guard.RESUME_LEDGER_NAME).read_text())
        payload["package_status"] = "complete"
        _write_json(root / guard.RESUME_LEDGER_NAME, payload)
    else:
        _write_json(root / "manifest.json", {"status": "complete"})
    with pytest.raises(guard.ProductionResumeError, match="complete|finalized"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )


def test_finalized_cleanup_preflight_accepts_only_same_manifest_hard_link(
    mission_repo: Path,
) -> None:
    root = mission_repo / ROOT_B
    manifest = root / "manifest.json"
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{"complete": true}\n', encoding="utf-8")
    duplicate = root / ".v4_pending/manifest.json.partial"
    duplicate.parent.mkdir(parents=True)
    duplicate.hardlink_to(manifest)

    plan = guard.preflight_finalized_duplicate_cleanup(
        mission_repo,
        registered_root=ROOT_B,
        source_revision=_git(mission_repo, "rev-parse", "HEAD"),
        duplicate_relative_path=".v4_pending/manifest.json.partial",
    )
    assert plan.destination == root
    assert plan.manifest == manifest
    assert plan.duplicate == duplicate
    assert manifest.stat().st_ino == duplicate.stat().st_ino
    assert duplicate.is_file()


def test_finalized_cleanup_rejects_equal_but_independent_bytes(
    mission_repo: Path,
) -> None:
    root = mission_repo / ROOT_B
    manifest = root / "manifest.json"
    duplicate = root / ".v4_pending/manifest.json.partial"
    duplicate.parent.mkdir(parents=True)
    manifest.write_text('{"complete": true}\n', encoding="utf-8")
    duplicate.write_bytes(manifest.read_bytes())

    with pytest.raises(guard.ProductionResumeError, match="same hard-linked"):
        guard.preflight_finalized_duplicate_cleanup(
            mission_repo,
            registered_root=ROOT_B,
            source_revision=_git(mission_repo, "rev-parse", "HEAD"),
            duplicate_relative_path=".v4_pending/manifest.json.partial",
        )


def test_resume_rejects_dirty_source_outside_incomplete_package(
    mission_repo: Path,
) -> None:
    _, expected = _incomplete_package(mission_repo)
    (mission_repo / "source_change.py").write_text("not committed\n")
    with pytest.raises(guard.ProductionSourceError, match="clean committed"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )


def test_resume_rejects_symlinked_shard_escape(mission_repo: Path) -> None:
    root, expected = _incomplete_package(mission_repo)
    completed = root / expected["shard-000"]
    completed.unlink()
    completed.symlink_to(mission_repo / "configs/v4/contract_a.json")
    payload, _ = _resume_payload(
        mission_repo,
        completed_digest=guard.sha256_file(mission_repo / "configs/v4/contract_a.json"),
    )
    _write_json(root / guard.RESUME_LEDGER_NAME, payload)
    with pytest.raises(guard.ProductionPathError, match="symlink"):
        guard.preflight_resume_generation(
            mission_repo,
            registered_root=ROOT_B,
            expected_identity=_identity(mission_repo),
            expected_shards=expected,
        )
