"""Resolve V4.8 provenance from verified stage receipts and committed raw evidence."""

from __future__ import annotations

import hashlib
import re
import subprocess
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from typing import Any

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    VERIFICATION_RECORD_SCHEMA,
    prerequisite_profiles,
)
from inequality_mechanisms.audits.v4_4_artifact import read_json_text

MISSION_DIRECTORY = Path("docs/software/planning/codex/V4_8_COMPLETION")
MISSION_PATH = MISSION_DIRECTORY / "mission.json"
PROGRESS_PATH = MISSION_DIRECTORY / "progress.json"
_RUN_LOG = MISSION_DIRECTORY / "RUN_LOG.md"
_LEGACY = {
    "v4_4_velocity_atlas_corrective": (
        "5d79df7b9b091d354c0de3528ef8c6983565a624",
        "c880af3b08af2e24ea9489883e6d9d7f3745d4ef",
        "scripts/generate_v4_4_velocity_atlas_corrective.py --verify",
    ),
    "v4_4_velocity_tracking_smoke": (
        "5dff2f93c19ee5d10dbe07ebb787fecf9b5cba2f",
        "98c79b2136c5bc16484b7f77ddc89cf28c2503c7",
        "scripts/generate_v4_4_velocity_tracking.py --scope smoke --verify",
    ),
}
_RECEIPT_OVERRIDES = {
    "v4_4_velocity_tracking_study": "v4_4_tracking_study",
}
_RECEIPT_FIELDS = {
    "schema_version",
    "stage",
    "finished_at",
    "command",
    "exit_code",
    "registered_root",
    "verifier_source_revision",
    "result",
}
_FULL_COMMIT = re.compile(r"[0-9a-f]{40}")


class TradeSpaceProvenanceError(ValueError):
    """A stage receipt or evidence commit is missing or inconsistent."""


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", "-C", str(repo), *args])


def _object(path: Path, *, bytes_limit: int = 4 * 1024**2) -> dict[str, Any]:
    if path.is_symlink() or path.resolve(strict=True) != path or not path.is_file():
        raise TradeSpaceProvenanceError("stage input must be a canonical regular file")
    with path.open("rb") as stream:
        data = stream.read(bytes_limit + 1)
    if len(data) > bytes_limit:
        raise TradeSpaceProvenanceError("stage input exceeds the metadata ceiling")
    value = read_json_text(data.decode())
    if not isinstance(value, dict):
        raise TradeSpaceProvenanceError("stage input must be an object")
    return value


def read_trade_space_mission(repo: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read the mission and live predecessor checkpoint with strict JSON parsing."""
    return _object(repo / MISSION_PATH), _object(repo / PROGRESS_PATH)


def _manifest_revision(manifest: Mapping[str, Any]) -> str:
    revision = manifest.get("source_git_revision") or manifest.get("source_revision")
    if revision is None:
        revision = manifest.get("production_identity", {}).get("source_revision")
    if not isinstance(revision, str) or not revision:
        raise TradeSpaceProvenanceError("evidence manifest has no generation revision")
    return revision


def _receipt_source_revision(result: Mapping[str, Any]) -> str | None:
    """Normalize exact verifier source keys used by V4.4--V4.7 audits."""
    values = [
        result[key]
        for key in ("source_git_revision", "source_revision")
        if key in result
    ]
    if (
        not values
        or any(not isinstance(value, str) or not value for value in values)
        or len(set(values)) != 1
    ):
        return None
    return str(values[0])


def _aware_iso_datetime(value: Any) -> bool:
    if not isinstance(value, str) or not value or value != value.strip():
        return False
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def _exact_commit(repo: Path, value: Any) -> bool:
    if not isinstance(value, str) or _FULL_COMMIT.fullmatch(value) is None:
        return False
    try:
        resolved = _git(repo, "rev-parse", "--verify", f"{value}^{{commit}}")
    except subprocess.CalledProcessError:
        return False
    return resolved.decode().strip() == value


def read_stage_verification_records(
    repo: Path,
    *,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Bind each accepted artifact to frozen verification bytes and its first commit."""
    records = []
    interpreter = "/usr/bin/caffeinate -i venv/v48-py311/bin/python "
    for profile in prerequisite_profiles(mission):
        path = Path(profile.registered_root)
        state = progress["stages"][profile.stage_id]
        found = [
            row for row in state["evidence"] if row["root"] == profile.registered_root
        ]
        if not found:
            continue
        evidence = found[0]
        manifest_path = path / "manifest.json"
        manifest = _object(repo / manifest_path)
        if manifest.get("files_digest") != evidence["files_digest"]:
            raise TradeSpaceProvenanceError(
                "progress digest differs from stage evidence"
            )
        history = _git(
            repo, "log", "--format=%H", "--diff-filter=A", "--", str(manifest_path)
        )
        revisions = history.decode().splitlines()
        if len(revisions) != 1:
            raise TradeSpaceProvenanceError(
                "evidence manifest needs one original Git commit"
            )
        evidence_commit = revisions[0]
        generation = _manifest_revision(manifest)
        if path.name in _LEGACY:
            old_commit, verifier_revision, old_command = _LEGACY[path.name]
            command = interpreter + old_command
            log_path = _RUN_LOG
            log_revision = old_commit
            if evidence_commit != old_commit:
                raise TradeSpaceProvenanceError("legacy evidence commit changed")
            log_bytes = _git(repo, "show", f"{log_revision}:{log_path.as_posix()}")
            if command.encode() not in log_bytes:
                raise TradeSpaceProvenanceError(
                    "legacy verification command is missing"
                )
        else:
            receipt_name = _RECEIPT_OVERRIDES.get(path.name, path.name)
            log_path = MISSION_DIRECTORY / "verification" / f"{receipt_name}.json"
            receipt = _object(repo / log_path)
            result = receipt.get("result")
            command_value = receipt.get("command")
            verifier_value = receipt.get("verifier_source_revision")
            if (
                set(receipt) != _RECEIPT_FIELDS
                or receipt.get("schema_version") != "v4.8.stage_verification_receipt.v1"
                or receipt.get("stage") != profile.stage_id
                or not _aware_iso_datetime(receipt.get("finished_at"))
                or receipt.get("registered_root") != profile.registered_root
                or receipt.get("exit_code") != 0
                or not isinstance(command_value, str)
                or not command_value.strip()
                or command_value != command_value.strip()
                or not isinstance(verifier_value, str)
                or not _exact_commit(repo, verifier_value)
                or not isinstance(result, Mapping)
                or result.get("files_digest") != evidence["files_digest"]
                or _receipt_source_revision(result) != generation
                or (
                    manifest.get("package") is not None
                    and result.get("package") != manifest["package"]
                )
                or (
                    manifest.get("scope") is not None
                    and result.get("scope") != manifest["scope"]
                )
            ):
                raise TradeSpaceProvenanceError("staged verification receipt changed")
            command = command_value
            verifier_revision = verifier_value
            log_revision = evidence_commit
            log_bytes = _git(repo, "show", f"{log_revision}:{log_path.as_posix()}")
            if log_bytes != (repo / log_path).read_bytes():
                raise TradeSpaceProvenanceError(
                    "verification receipt differs from its commit"
                )
        records.append(
            {
                "schema_version": VERIFICATION_RECORD_SCHEMA,
                "evidence_id": profile.evidence_id,
                "stage_id": profile.stage_id,
                "registered_root": profile.registered_root,
                "files_digest": evidence["files_digest"],
                "generation_source_revision": generation,
                "verifier_source_revision": verifier_revision,
                "evidence_commit_revision": evidence_commit,
                "verification_log_revision": log_revision,
                "command": command,
                "exit_code": 0,
                "log_path": log_path.as_posix(),
                "log_sha256": hashlib.sha256(log_bytes).hexdigest(),
            }
        )
    return records
