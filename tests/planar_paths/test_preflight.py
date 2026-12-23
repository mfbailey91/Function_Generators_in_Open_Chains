from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits import planar_paths
from inequality_mechanisms.audits import v4_production_guard as shared
from inequality_mechanisms.experiments.planar_paths.protocol import (
    PLANAR_PROTOCOL_REL,
    PLANAR_STUDY_ID,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import BANK_REL
from inequality_mechanisms.experiments.v4.span_controlled_atlas_config import (
    FROZEN_V3_6D_REGISTRY_REL,
)

_SOURCE = Path(__file__).resolve().parents[2]
_RUN = "p03_load_smoke_v1"
_RESERVED = "deterministic_v1"
_HISTORY = "results/v4_review/historical"
_INPUTS = {
    "config": f"configs/planar_paths/{_RUN}.json",
    "bank": FROZEN_V3_6D_REGISTRY_REL.as_posix(),
    "task": BANK_REL.as_posix(),
}
_SHARDS = {"one": "shards/one.json", "two": "shards/two.json"}


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, check=True, text=True
    ).stdout.strip()


def _write(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


def _commit(repo: Path, label: str) -> None:
    _git(repo, "add", "--", ".")
    _git(repo, "commit", "-m", label)


def _root(run_id: str = _RUN) -> str:
    return (shared.PLANAR_RESULT_PARENT / run_id).as_posix()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _git(repo, "init", "-b", planar_paths.PLANAR_MISSION_BRANCH)
    _git(repo, "config", "user.name", "Planar Guard Test")
    _git(repo, "config", "user.email", "planar-guard@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    _write(repo / _HISTORY / "data.json", {"historical": True})
    for relative in (PLANAR_PROTOCOL_REL, FROZEN_V3_6D_REGISTRY_REL, BANK_REL):
        target = repo / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((_SOURCE / relative).read_bytes())
    _write(
        repo / _INPUTS["config"],
        {
            "schema_version": planar_paths.PLANAR_RUN_CONFIG_SCHEMA,
            "study_id": PLANAR_STUDY_ID,
            "run_id": _RUN,
            "protocol_sha256": shared.sha256_file(repo / PLANAR_PROTOCOL_REL),
        },
    )
    _commit(repo, "historical inputs")
    baseline = _git(repo, "rev-parse", "HEAD")
    registry = {
        "schema_version": 1,
        "mission_id": "planar_2r_test",
        "branch": planar_paths.PLANAR_MISSION_BRANCH,
        "base_commit": baseline,
        "protected_roots": [
            {
                "path": _HISTORY,
                "baseline_git_tree": _git(repo, "rev-parse", f"{baseline}:{_HISTORY}"),
            }
        ],
        "frozen_contracts": [],
        "stages": [{"id": "P03", "result_roots": [_root(), _root(_RESERVED)]}],
        "run_admissions": {
            _RUN: {
                "status": "admitted",
                "reason": "bounded native test fixture",
                "inputs": {
                    key: {"path": rel, "sha256": shared.sha256_file(repo / rel)}
                    for key, rel in _INPUTS.items()
                },
                "expected_shards": _SHARDS,
            },
            _RESERVED: {"status": "reserved", "reason": "resource envelope pending"},
        },
    }
    _write(repo / shared.PLANAR_MISSION_REL, registry)
    _commit(repo, "prospectively freeze mission registry")
    return repo


def _incomplete(
    repo: Path, run_id: str = _RUN
) -> tuple[Path, shared.ProductionIdentity]:
    plan = planar_paths.preflight_planar_fresh(repo, _RUN)
    root = repo / _root(run_id)
    _write(root / _SHARDS["one"], {"data": 1})
    _write(
        root / shared.RESUME_LEDGER_NAME,
        {
            "schema_version": shared.RESUME_SCHEMA,
            "mission_id": plan.mission_id,
            "registered_root": _root(run_id),
            "package_status": "incomplete",
            "identity": asdict(plan.identity),
            "expected_shards": [
                {"shard_id": shard, "path": path} for shard, path in _SHARDS.items()
            ],
            "completed_shards": [
                {
                    "shard_id": "one",
                    "path": _SHARDS["one"],
                    "sha256": shared.sha256_file(root / _SHARDS["one"]),
                }
            ],
            "pending_shard": None,
        },
    )
    return root, plan.identity


def test_exact_fresh_uses_committed_identity_and_never_creates_path(repo: Path) -> None:
    inspected = planar_paths.inspect_planar_run(repo, _RUN)
    assert inspected.status == "admitted"
    assert dict(inspected.expected_shards) == _SHARDS
    plan = planar_paths.preflight_planar_fresh(repo, _RUN, destination=Path(_root()))

    assert plan.destination == repo / _root()
    assert plan.identity.source_revision == _git(repo, "rev-parse", "HEAD")
    assert plan.identity.config_digest == shared.sha256_file(repo / _INPUTS["config"])
    assert plan.identity.bank_digest == shared.sha256_file(repo / _INPUTS["bank"])
    assert plan.identity.task_digest == shared.sha256_file(repo / _INPUTS["task"])
    assert [lock.path for lock in plan.verified_locks] == [_HISTORY]
    assert not (repo / shared.PLANAR_RESULT_PARENT.parent).exists()


def test_reserved_scope_denied_in_wrapper_and_shared_guard(repo: Path) -> None:
    assert planar_paths.inspect_planar_run(repo, _RESERVED).status == "reserved"
    with pytest.raises(
        planar_paths.RunAdmissionError, match="resource envelope pending"
    ):
        planar_paths.preflight_planar_fresh(repo, _RESERVED)
    inputs = shared.CampaignInputs("a" * 64, "b" * 64, "c" * 64, "diagnostic")
    with pytest.raises(
        planar_paths.RunAdmissionError, match="resource envelope pending"
    ):
        shared.preflight_fresh_generation(
            repo,
            registered_root=_root(_RESERVED),
            inputs=inputs,
            mission_path=shared.PLANAR_MISSION_REL,
        )
    _, identity = _incomplete(repo, _RESERVED)
    with pytest.raises(
        planar_paths.RunAdmissionError, match="resource envelope pending"
    ):
        shared.preflight_resume_generation(
            repo,
            registered_root=_root(_RESERVED),
            expected_identity=identity,
            expected_shards=_SHARDS,
            mission_path=shared.PLANAR_MISSION_REL,
        )


@pytest.mark.parametrize(
    "destination", ("results", _HISTORY, f"{_HISTORY}/child", f"{_root()}/child")
)
def test_nonexact_destination_rejected(repo: Path, destination: str) -> None:
    with pytest.raises(shared.ProductionPathError, match="exact registered root"):
        planar_paths.preflight_planar_fresh(repo, _RUN, destination=Path(destination))
    assert not (repo / _root()).exists()


def test_symlink_to_predecessor_is_rejected(repo: Path) -> None:
    family = repo / shared.PLANAR_RESULT_PARENT
    family.parent.mkdir()
    family.symlink_to(repo / _HISTORY, target_is_directory=True)
    with pytest.raises(shared.ProductionPathError, match="symlink"):
        planar_paths.preflight_planar_fresh(repo, _RUN)
    assert not (repo / _HISTORY / _RUN).exists()


def test_mission_alias_is_rejected_before_payload_is_read(repo: Path) -> None:
    alias = repo / "planar_alias"
    alias.symlink_to(
        (repo / shared.PLANAR_MISSION_REL).parent, target_is_directory=True
    )
    with pytest.raises(shared.ProductionPathError, match="mission registry.*symlink"):
        shared.load_mission_registry(repo, mission_path=alias / "mission.json")


def test_unrelated_registry_cannot_select_planar_family(repo: Path) -> None:
    alternate = repo / shared.MISSION_REL
    alternate.parent.mkdir(parents=True)
    alternate.write_bytes((repo / shared.PLANAR_MISSION_REL).read_bytes())
    with pytest.raises(shared.MissionRegistryError, match="results/v4_review"):
        shared.load_mission_registry(repo)


def test_other_planar_study_family_is_forbidden(repo: Path) -> None:
    path = repo / shared.PLANAR_MISSION_REL
    payload = json.loads(path.read_bytes())
    payload["stages"][0]["result_roots"][0] = f"results/planar_paths/other/{_RUN}"
    _write(path, payload)
    with pytest.raises(shared.MissionRegistryError, match="planar_2r_v1"):
        planar_paths.inspect_planar_run(repo, _RUN)


def test_unknown_run_and_already_occupied_run_are_rejected(repo: Path) -> None:
    with pytest.raises(shared.ProductionPathError, match="unregistered planar run"):
        planar_paths.preflight_planar_fresh(repo, "missing")
    (repo / _root()).mkdir(parents=True)
    with pytest.raises(shared.ProductionPathError, match="already occupied"):
        planar_paths.preflight_planar_fresh(repo, _RUN)


def test_fresh_requires_clean_head_and_mission_branch(repo: Path) -> None:
    untracked = repo / "dirty.log"
    untracked.touch()
    with pytest.raises(shared.ProductionSourceError, match="clean committed source"):
        planar_paths.preflight_planar_fresh(repo, _RUN)
    untracked.unlink()
    _git(repo, "switch", "-c", "other")
    with pytest.raises(shared.ProductionSourceError, match="mission branch"):
        planar_paths.preflight_planar_fresh(repo, _RUN)
    assert not (repo / _root()).exists()


def test_prospective_input_hashes_match_committed_bytes(repo: Path) -> None:
    _write(repo / _INPUTS["config"], {"unexpected": True})
    with pytest.raises(
        shared.ProductionSourceError, match="frozen file differs from HEAD"
    ):
        planar_paths.preflight_planar_fresh(repo, _RUN)
    _commit(repo, "drift away from frozen hash")
    with pytest.raises(
        shared.ProductionSourceError, match="frozen input SHA-256 changed"
    ):
        planar_paths.preflight_planar_fresh(repo, _RUN)


def test_resume_authenticates_existing_shards_and_returns_missing_only(
    repo: Path,
) -> None:
    root, identity = _incomplete(repo)
    before = {p: p.read_bytes() for p in root.rglob("*.json")}
    resumed = planar_paths.preflight_planar_resume(
        repo, _RUN, expected_identity=identity
    )
    assert [item.relative_path for item in resumed.completed_shards] == [_SHARDS["one"]]
    assert [item.relative_path for item in resumed.missing_shards] == [_SHARDS["two"]]
    assert {p: p.read_bytes() for p in root.rglob("*.json")} == before
    assert not (root / _SHARDS["two"]).exists()
    _write(root / _SHARDS["one"], {"data": 2})
    with pytest.raises(
        shared.ProductionResumeError, match="completed shard hash mismatch"
    ):
        planar_paths.preflight_planar_resume(repo, _RUN, expected_identity=identity)


def test_resume_rejects_drifted_identities_roster_and_completed_package(
    repo: Path,
) -> None:
    root, identity = _incomplete(repo)
    with pytest.raises(shared.ProductionSourceError, match="identity differs"):
        planar_paths.preflight_planar_resume(
            repo,
            _RUN,
            expected_identity=replace(identity, task_digest="d" * 64),
        )
    with pytest.raises(shared.ProductionResumeError, match="roster differs"):
        shared.preflight_resume_generation(
            repo,
            registered_root=_root(),
            expected_identity=identity,
            expected_shards={**_SHARDS, "extra": "shards/extra.json"},
            mission_path=shared.PLANAR_MISSION_REL,
        )
    _write(root / "manifest.json", {"package_status": "complete"})
    with pytest.raises(shared.ProductionResumeError, match="finalized package"):
        planar_paths.preflight_planar_resume(repo, _RUN, expected_identity=identity)
    assert not (root / _SHARDS["two"]).exists()


def test_shared_fresh_denies_unadmitted_identity_for_admitted_run(repo: Path) -> None:
    with pytest.raises(shared.ProductionSourceError, match="identity differs"):
        shared.preflight_fresh_generation(
            repo,
            registered_root=_root(),
            inputs=shared.CampaignInputs("a" * 64, "b" * 64, "c" * 64, "incorrect"),
            mission_path=shared.PLANAR_MISSION_REL,
        )


def _record_new_pin(repo: Path, role: str, relative: str) -> None:
    registry = repo / shared.PLANAR_MISSION_REL
    payload = json.loads(registry.read_bytes())
    pins = payload["run_admissions"][_RUN]["inputs"]
    pins[role] = {"path": relative, "sha256": shared.sha256_file(repo / relative)}
    _write(registry, payload)
    _commit(repo, f"Declare different committed {role} input")


@pytest.mark.parametrize("same_bytes_at_alternate_path", [False, True])
def test_admission_must_use_protocol_pinned_bank(
    repo: Path, same_bytes_at_alternate_path: bool
) -> None:
    relative = _INPUTS["bank"]
    if same_bytes_at_alternate_path:
        alias = "configs/planar_paths/alternate_registry.json"
        (repo / alias).write_bytes((repo / relative).read_bytes())
        relative = alias
    else:
        _write(repo / relative, {"unexpected": "modified geometry registry"})
    _record_new_pin(repo, "bank", relative)
    with pytest.raises(shared.ProductionSourceError, match="protocol-pinned input"):
        planar_paths.preflight_planar_fresh(repo, _RUN)
    assert not (repo / _root()).exists()


@pytest.mark.parametrize(
    "field", ["schema_version", "study_id", "run_id", "protocol_sha256"]
)
def test_admitted_config_must_name_exact_study_run_and_protocol(
    repo: Path, field: str
) -> None:
    relative = _INPUTS["config"]
    config = json.loads((repo / relative).read_bytes())
    config[field] = "wrong_identity"
    _write(repo / relative, config)
    _record_new_pin(repo, "config", relative)
    with pytest.raises(
        shared.ProductionSourceError, match="run configuration identity"
    ):
        planar_paths.preflight_planar_fresh(repo, _RUN)
    assert not (repo / _root()).exists()


def test_clean_protocol_changes_cannot_redefine_the_study(repo: Path) -> None:
    protocol = repo / PLANAR_PROTOCOL_REL
    payload = json.loads(protocol.read_bytes())
    payload["unexpected"] = "attempt to redefine the v1 protocol"
    _write(protocol, payload)
    _commit(repo, "Modify frozen protocol")
    with pytest.raises(shared.ProductionSourceError, match="frozen v1 protocol"):
        planar_paths.preflight_planar_fresh(repo, _RUN)
