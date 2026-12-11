"""Focused mutations for V4.8 source-controlled verification receipts."""

from __future__ import annotations

import hashlib
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    PREREQUISITE_PROFILES,
    EvidenceProfile,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4 import trade_space_provenance
from inequality_mechanisms.experiments.v4.trade_space_provenance import (
    TradeSpaceProvenanceError,
    read_stage_verification_records,
)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, text=True, capture_output=True, check=True
    )
    return result.stdout.strip()


def _commit(repo: Path, message: str) -> str:
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", message)
    return _git(repo, "rev-parse", "HEAD")


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(strict_json(value) + "\n", encoding="utf-8")


def _flow_profile() -> EvidenceProfile:
    return next(
        profile
        for profile in PREREQUISITE_PROFILES
        if profile.evidence_role == "flow_study"
    )


def _population_profile() -> EvidenceProfile:
    return next(
        profile
        for profile in PREREQUISITE_PROFILES
        if profile.evidence_role == "paired_population_and_confirmation"
    )


def _receipt_fixture(
    repo: Path,
    *,
    profile: EvidenceProfile | None = None,
    manifest_source_field: str = "source_git_revision",
    result_source_field: str = "source_git_revision",
    include_package_scope: bool = True,
    mutate: Callable[[dict[str, Any]], None] | None = None,
) -> tuple[EvidenceProfile, dict[str, Any], dict[str, Any], Path, str, str]:
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.name", "V4.8 Receipt Fixture")
    _git(repo, "config", "user.email", "v4-8-receipt@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "source.txt").write_text("frozen generation source\n", encoding="utf-8")
    generation_revision = _commit(repo, "freeze source")

    profile = _flow_profile() if profile is None else profile
    files_digest = "a" * 64
    package = Path(profile.registered_root).name
    manifest = {
        "schema_version": "v4.5.potential_flow.manifest.v1",
        "registered_root": profile.registered_root,
        "source_git_dirty": False,
        manifest_source_field: generation_revision,
        "files_digest": files_digest,
        "files": [],
    }
    if include_package_scope:
        manifest.update({"package": package, "scope": "study"})
    _write_json(repo / profile.registered_root / "manifest.json", manifest)

    receipt = {
        "schema_version": "v4.8.stage_verification_receipt.v1",
        "stage": profile.stage_id,
        "finished_at": "2026-12-09T16:49-08:00",
        "command": (
            "python scripts/generate_v4_5_potential_flow.py --scope study --verify"
        ),
        "exit_code": 0,
        "registered_root": profile.registered_root,
        "verifier_source_revision": generation_revision,
        "result": {
            result_source_field: generation_revision,
            "files_digest": files_digest,
        },
    }
    if include_package_scope:
        receipt["result"].update({"package": package, "scope": "study"})
    if mutate is not None:
        mutate(receipt)
    receipt_path = (
        repo
        / trade_space_provenance.MISSION_DIRECTORY
        / "verification"
        / f"{package}.json"
    )
    _write_json(receipt_path, receipt)
    evidence_commit = _commit(repo, "commit evidence and verification receipt")

    mission: dict[str, Any] = {}
    progress = {
        "stages": {
            profile.stage_id: {
                "evidence": [
                    {"root": profile.registered_root, "files_digest": files_digest}
                ]
            }
        }
    }
    return (
        profile,
        mission,
        progress,
        receipt_path,
        generation_revision,
        evidence_commit,
    )


def _read_single_record(
    repo: Path,
    *,
    profile: EvidenceProfile,
    mission: dict[str, Any],
    progress: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> dict[str, Any]:
    monkeypatch.setattr(
        trade_space_provenance,
        "prerequisite_profiles",
        lambda _mission: (profile,),
    )
    records = read_stage_verification_records(repo, mission=mission, progress=progress)
    assert len(records) == 1
    return records[0]


def test_structured_receipt_binds_stage_result_and_committed_bytes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    (
        profile,
        mission,
        progress,
        receipt_path,
        generation_revision,
        evidence_commit,
    ) = _receipt_fixture(repo)
    record = _read_single_record(
        repo,
        profile=profile,
        mission=mission,
        progress=progress,
        monkeypatch=monkeypatch,
    )
    assert record == {
        "schema_version": "v4.8.evidence_verification_record.v1",
        "evidence_id": profile.evidence_id,
        "stage_id": profile.stage_id,
        "registered_root": profile.registered_root,
        "files_digest": "a" * 64,
        "generation_source_revision": generation_revision,
        "verifier_source_revision": generation_revision,
        "evidence_commit_revision": evidence_commit,
        "verification_log_revision": evidence_commit,
        "command": (
            "python scripts/generate_v4_5_potential_flow.py --scope study --verify"
        ),
        "exit_code": 0,
        "log_path": receipt_path.relative_to(repo).as_posix(),
        "log_sha256": hashlib.sha256(receipt_path.read_bytes()).hexdigest(),
    }

    receipt_path.write_text(
        receipt_path.read_text(encoding="utf-8") + " ", encoding="utf-8"
    )
    with pytest.raises(
        TradeSpaceProvenanceError, match="receipt differs from its commit"
    ):
        _read_single_record(
            repo,
            profile=profile,
            mission=mission,
            progress=progress,
            monkeypatch=monkeypatch,
        )


def test_structured_receipt_accepts_v4_7_source_revision_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = tmp_path / "repo"
    profile, mission, progress, _, generation_revision, _ = _receipt_fixture(
        repo,
        profile=_population_profile(),
        manifest_source_field="source_revision",
        result_source_field="source_revision",
        include_package_scope=False,
    )
    record = _read_single_record(
        repo,
        profile=profile,
        mission=mission,
        progress=progress,
        monkeypatch=monkeypatch,
    )
    assert record["generation_source_revision"] == generation_revision
    assert record["stage_id"] == "V4.7"


@pytest.mark.parametrize(
    "mutate",
    [
        lambda receipt: receipt.__setitem__("stage", "V4.6"),
        lambda receipt: receipt.__setitem__("command", ""),
        lambda receipt: receipt.__setitem__("command", "   "),
        lambda receipt: receipt.__setitem__("finished_at", "not-a-time"),
        lambda receipt: receipt.__setitem__("verifier_source_revision", ""),
        lambda receipt: receipt.__setitem__("verifier_source_revision", "f" * 40),
        lambda receipt: receipt["result"].__setitem__("source_git_revision", "f" * 40),
        lambda receipt: receipt["result"].__setitem__("source_revision", "f" * 40),
        lambda receipt: receipt["result"].__setitem__("package", "wrong_package"),
        lambda receipt: receipt["result"].__setitem__("scope", "smoke"),
        lambda receipt: receipt.__setitem__("unexpected", True),
    ],
    ids=(
        "wrong-stage",
        "missing-command",
        "whitespace-command",
        "invalid-finished-at",
        "missing-verifier-revision",
        "unknown-verifier-revision",
        "wrong-generation-source",
        "conflicting-generation-source-aliases",
        "wrong-package",
        "wrong-scope",
        "extra-field",
    ),
)
def test_structured_receipt_rejects_semantic_mutations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mutate: Callable[[dict[str, Any]], None],
) -> None:
    repo = tmp_path / "repo"
    profile, mission, progress, _, _, _ = _receipt_fixture(repo, mutate=mutate)
    with pytest.raises(
        TradeSpaceProvenanceError, match="staged verification receipt changed"
    ):
        _read_single_record(
            repo,
            profile=profile,
            mission=mission,
            progress=progress,
            monkeypatch=monkeypatch,
        )
