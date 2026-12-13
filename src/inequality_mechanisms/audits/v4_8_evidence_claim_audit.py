"""Independent V4.8 prerequisite-evidence and claim-identity audit.

The final report writer may project verified records, but it is not an
authority for evidence acceptance.  This module independently binds mission
roots, manifest inventories, generation/verifier/evidence commits, exact
source records, estimator denominators, and confirmation scope.  It also
retains honest pending/incomplete/historical rows without allowing them to
support a final scientific disposition.
"""

from __future__ import annotations

import hashlib
import math
import re
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, cast

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    CLAIM_FAMILIES,
    CLAIM_FIELDS,
    CLAIM_LEDGER_SCHEMA,
    CLAIM_SCOPE_FIELDS,
    CLAIM_SOURCE_CATALOG_SCHEMA,
    EVIDENCE_INVENTORY_SCHEMA,
    VERIFICATION_RECORD_SCHEMA,
    EvidenceProfile,
    canonical_digest,
    completed_eligibility,
    evidence_identity,
    prerequisite_profiles,
    source_identity,
    validate_claim_id,
)
from inequality_mechanisms.audits.v4_4_artifact import (
    inventory_digest,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.audits.v4_production_guard import (
    MAX_PRODUCTION_METADATA_BYTES,
    MAX_PRODUCTION_PACKAGE_ENTRIES,
    MAX_PRODUCTION_SHARD_BYTES,
    sha256_file,
)

_HEX_OBJECT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
_VERIFICATION_FIELDS = {
    "schema_version",
    "evidence_id",
    "stage_id",
    "registered_root",
    "files_digest",
    "generation_source_revision",
    "verifier_source_revision",
    "evidence_commit_revision",
    "verification_log_revision",
    "command",
    "exit_code",
    "log_path",
    "log_sha256",
}
_INVENTORY_ROW_FIELDS = {
    "evidence_id",
    "stage_id",
    "registered_root",
    "evidence_class",
    "evidence_role",
    "completion_status",
    "claim_eligibility",
    "manifest_schema",
    "package_id",
    "package_scope",
    "files_digest",
    "generation_source_revision",
    "verifier_source_revision",
    "evidence_commit_revision",
    "verification_log_revision",
    "git_tree_identity",
    "verification_log_path",
    "verification_log_sha256",
}
_SOURCE_DECLARATION_FIELDS = {
    "source_kind",
    "evidence_id",
    "relative_path",
    "selector",
}
_SOURCE_SCOPE_FIELDS = {
    "stage_id",
    "evidence_id",
    "cohort",
    "bank_id",
    "column_id",
    "policy_id",
    "metric_id",
    "unit",
}
_SOURCE_ROW_FIELDS = {
    "source_id",
    "source_kind",
    "source_identity",
    "scope",
    "estimator",
}
_ESTIMAND_FIELDS = {
    "formula",
    "normalization",
    "denominator",
    "failure_treatment",
    "primary_source_id",
    "status",
    "estimate",
    "denominators",
}
_UNCERTAINTY_FIELDS = {"source_id", "kind", "bounds", "status"}
_CONFIRMATION_FIELDS = {"status", "source_id", "scope"}
_POLICY_COLUMN = {
    "dijkstra": "planning",
    "astar": "planning",
    "dls_0_05_uniform_scale": "tracking",
    "unit_task_direction": "force",
    "u_euclidean": "flow",
    "q_euclidean": "flow",
    "u_covariant_q_control": "flow",
}
_METRIC_COLUMN = {
    "planning_actuator_travel": "planning",
    "tracking_rms_error": "tracking",
    "directional_force_log_ratio": "force",
    "flow_convergence_time": "flow",
}
_COLUMN_METRIC = {value: key for key, value in _METRIC_COLUMN.items()}
_METRIC_UNIT = {
    "planning_actuator_travel": "normalized_actuator_travel",
    "tracking_rms_error": "normalized_cartesian_rms_error",
    "directional_force_log_ratio": "log_capacity_ratio",
    "flow_convergence_time": "normalized_policy_time",
    "task_success": "success_probability_difference",
}
_DESCRIPTOR_SUMMARY_METRICS = {
    "equal_stratum_mean_prediction_minus_actual",
    "equal_stratum_mean_absolute_error",
    "equal_stratum_root_mean_squared_error",
    "equal_stratum_direction_consistency",
}


class V4_8EvidenceClaimAuditError(ValueError):
    """A dependency, source record, estimator, or claim failed closed."""


def _fail(message: str) -> None:
    raise V4_8EvidenceClaimAuditError(message)


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        _fail(f"{label} must be an object")
    return cast(Mapping[str, Any], value)


def _sequence(value: Any, label: str) -> Sequence[Any]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        _fail(f"{label} must be an array")
    return cast(Sequence[Any], value)


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        _fail(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        _fail(f"{label} must be finite")
    return result


def _integer(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or type(value) is not int or value < minimum:
        _fail(f"{label} must be an integer of at least {minimum}")
    return cast(int, value)


def _canonical_relative(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value:
        _fail(f"{label} is missing")
    path = Path(value)
    if (
        path.is_absolute()
        or path.as_posix() != value
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        _fail(f"{label} is not a canonical relative path")
    return cast(str, value)


def _member(
    root: Path, relative: str, *, label: str, require_file: bool = True
) -> Path:
    canonical = _canonical_relative(relative, label)
    candidate = root.joinpath(*Path(canonical).parts)
    current = root
    if root.is_symlink():
        _fail(f"{label} root is a symlink")
    for part in Path(canonical).parts:
        current = current / part
        if current.is_symlink():
            _fail(f"{label} uses a symlink")
    if require_file and (not candidate.is_file() or candidate.is_symlink()):
        _fail(f"{label} is missing or not a regular file")
    try:
        if not candidate.resolve(strict=require_file).is_relative_to(
            root.resolve(strict=True)
        ):
            _fail(f"{label} escapes its root")
    except OSError as exc:
        raise V4_8EvidenceClaimAuditError(f"unable to resolve {label}") from exc
    return candidate


def _read_json(path: Path, *, label: str) -> Mapping[str, Any]:
    if path.stat().st_size > MAX_PRODUCTION_METADATA_BYTES:
        _fail(f"{label} exceeds the metadata byte ceiling")
    try:
        payload = read_json_text(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        raise V4_8EvidenceClaimAuditError(f"{label} is invalid JSON") from exc
    return _mapping(payload, label)


def _git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo,
            text=True,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise V4_8EvidenceClaimAuditError(
            f"Git identity check failed: git {' '.join(args)}"
        ) from exc
    return result.stdout.strip()


def _commit(repo: Path, value: Any, *, label: str) -> str:
    if not isinstance(value, str) or _HEX_OBJECT.fullmatch(value) is None:
        _fail(f"{label} is not a full Git object identity")
    resolved = _git(repo, "rev-parse", f"{value}^{{commit}}")
    if _HEX_OBJECT.fullmatch(resolved) is None:
        _fail(f"{label} does not resolve to a commit")
    return resolved


def _git_path_object(repo: Path, revision: str, relative: str) -> str:
    canonical = _canonical_relative(relative, "Git path")
    value = _git(repo, "rev-parse", f"{revision}:{canonical}")
    if _HEX_OBJECT.fullmatch(value) is None:
        _fail("Git path identity is invalid")
    return value


def _git_blob_bytes(
    repo: Path, revision: str, relative: str, *, label: str
) -> tuple[str, bytes]:
    object_id = _git_path_object(repo, revision, relative)
    if _git(repo, "cat-file", "-t", object_id) != "blob":
        _fail(f"{label} is not a Git blob")
    try:
        result = subprocess.run(
            ["git", "cat-file", "blob", object_id],
            cwd=repo,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise V4_8EvidenceClaimAuditError(
            f"Git identity check failed while reading {label}"
        ) from exc
    if len(result.stdout) > MAX_PRODUCTION_METADATA_BYTES:
        _fail(f"{label} exceeds the metadata byte ceiling")
    return object_id, result.stdout


def _is_ancestor(repo: Path, ancestor: str, descendant: str) -> bool:
    try:
        result = subprocess.run(
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            cwd=repo,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise V4_8EvidenceClaimAuditError(
            "Git identity check failed while comparing commit ancestry"
        ) from exc
    if result.returncode not in (0, 1):
        _fail("Git identity check failed while comparing commit ancestry")
    return result.returncode == 0


def _assert_clean_path(repo: Path, relative: str) -> None:
    canonical = _canonical_relative(relative, "clean Git path")
    if _git(repo, "status", "--porcelain", "--untracked-files=all", "--", canonical):
        _fail(f"accepted evidence path has uncommitted changes: {canonical}")


def _manifest_source_revision(manifest: Mapping[str, Any]) -> str:
    values: list[str] = []
    direct = manifest.get("source_git_revision")
    if direct is not None:
        if not isinstance(direct, str):
            _fail("manifest source_git_revision is invalid")
        values.append(cast(str, direct))
    campaign_direct = manifest.get("source_revision")
    if campaign_direct is not None:
        if not isinstance(campaign_direct, str):
            _fail("manifest source_revision is invalid")
        values.append(cast(str, campaign_direct))
    identity = manifest.get("production_identity")
    if identity is not None:
        row = _mapping(identity, "manifest production identity")
        nested = row.get("source_revision")
        if not isinstance(nested, str):
            _fail("manifest production source revision is invalid")
        values.append(cast(str, nested))
    if not values or len(set(values)) != 1 or _HEX_OBJECT.fullmatch(values[0]) is None:
        _fail("manifest generation source identity is missing or inconsistent")
    return values[0]


def _manifest_scope(
    profile: EvidenceProfile, manifest: Mapping[str, Any]
) -> str | None:
    scope = manifest.get("scope")
    expected: str | None = None
    if profile.evidence_role.endswith("_smoke"):
        expected = "smoke"
    elif profile.evidence_role in {
        "tracking_study",
        "flow_study",
        "integrated_study",
    }:
        expected = "study"
    if scope is not None and not isinstance(scope, str):
        _fail("manifest package scope is invalid")
    if expected is not None and scope is not None and scope != expected:
        _fail("manifest package scope differs from the registered root role")
    return scope if isinstance(scope, str) else expected


def _verify_manifest(
    repo: Path,
    profile: EvidenceProfile,
    *,
    expected_files_digest: str,
) -> tuple[Mapping[str, Any], str, str, str, str | None]:
    root = _member(
        repo,
        profile.registered_root,
        label="registered evidence root",
        require_file=False,
    )
    if not root.is_dir() or root.is_symlink():
        _fail("registered evidence root is not a regular directory")
    manifest_path = _member(root, "manifest.json", label="evidence manifest")
    manifest = _read_json(manifest_path, label="evidence manifest")
    schema_value = manifest.get("schema_version")
    package_value = manifest.get("package")
    files_digest_value = manifest.get("files_digest")
    files_value = manifest.get("files")
    if (
        not isinstance(schema_value, str)
        or not schema_value
        or not isinstance(files_digest_value, str)
        or _HEX_DIGEST.fullmatch(files_digest_value) is None
        or not isinstance(files_value, Sequence)
        or isinstance(files_value, (str, bytes))
    ):
        _fail("manifest schema, package, or inventory is invalid")
    schema = cast(str, schema_value)
    files_digest = cast(str, files_digest_value)
    files = cast(Sequence[Any], files_value)
    if package_value is None and schema == "v4.7.population_campaign_manifest.v1":
        package_value = Path(profile.registered_root).name
    if not isinstance(package_value, str) or not package_value:
        _fail("manifest package identity is invalid")
    package_id = cast(str, package_value)
    declared: list[dict[str, str]] = []
    declared_paths: set[str] = set()
    if len(files) > MAX_PRODUCTION_PACKAGE_ENTRIES:
        _fail("manifest inventory exceeds the shared entry ceiling")
    for item in files:
        row = _mapping(item, "manifest file row")
        if not {"path", "sha256"}.issubset(row) or set(row) - {
            "path",
            "sha256",
            "byte_count",
        }:
            _fail("manifest file row fields changed")
        relative = _canonical_relative(row.get("path"), "manifest file path")
        digest = row.get("sha256")
        if (
            relative == "manifest.json"
            or relative in declared_paths
            or not isinstance(digest, str)
            or _HEX_DIGEST.fullmatch(digest) is None
        ):
            _fail("manifest file identity is invalid or duplicated")
        path = _member(root, relative, label="manifest-declared file")
        if sha256_file(path, max_bytes=MAX_PRODUCTION_SHARD_BYTES) != digest:
            _fail("manifest-declared file digest changed")
        byte_count = row.get("byte_count")
        if (
            byte_count is not None
            and _integer(byte_count, "manifest-declared byte count")
            != path.stat().st_size
        ):
            _fail("manifest-declared file byte count changed")
        declared_paths.add(relative)
        declared.append({"path": relative, "sha256": cast(str, digest)})
    actual = {
        path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()
    }
    if actual != declared_paths | {"manifest.json"}:
        _fail("finalized package has missing or undeclared files")
    recomputed = inventory_digest(declared)
    if recomputed != files_digest or files_digest != expected_files_digest:
        _fail("manifest files digest differs from the accepted evidence identity")
    registered = manifest.get("registered_root")
    if registered is not None and registered != profile.registered_root:
        _fail("manifest registered root changed")
    if manifest.get("source_git_dirty") not in (None, False):
        _fail("manifest claims a dirty generation source")
    source_revision = _manifest_source_revision(manifest)
    scope = _manifest_scope(profile, manifest)
    return manifest, schema, package_id, source_revision, scope


def _verify_verification_record(
    repo: Path,
    profile: EvidenceProfile,
    record: Mapping[str, Any],
    *,
    files_digest: str,
    generation_source_revision: str,
) -> tuple[str, str, str, str, str, str]:
    if set(record) != _VERIFICATION_FIELDS:
        _fail("verification record fields changed")
    if (
        record.get("schema_version") != VERIFICATION_RECORD_SCHEMA
        or record.get("evidence_id") != profile.evidence_id
        or record.get("stage_id") != profile.stage_id
        or record.get("registered_root") != profile.registered_root
        or record.get("files_digest") != files_digest
        or record.get("generation_source_revision") != generation_source_revision
        or record.get("exit_code") != 0
        or not isinstance(record.get("command"), str)
        or not record["command"]
    ):
        _fail("verification record identity or successful outcome changed")
    generation = _commit(
        repo, record["generation_source_revision"], label="generation source revision"
    )
    verifier = _commit(
        repo, record["verifier_source_revision"], label="verifier source revision"
    )
    evidence_commit = _commit(
        repo, record["evidence_commit_revision"], label="evidence commit revision"
    )
    verification_log_revision = _commit(
        repo,
        record["verification_log_revision"],
        label="verification log revision",
    )
    if not _is_ancestor(repo, evidence_commit, verification_log_revision):
        _fail("verification log checkpoint predates its evidence commit")
    root_at_evidence = _git_path_object(repo, evidence_commit, profile.registered_root)
    root_at_head = _git_path_object(repo, "HEAD", profile.registered_root)
    if root_at_evidence != root_at_head:
        _fail("accepted evidence tree differs from its evidence commit")
    if (
        _git_path_object(repo, verification_log_revision, profile.registered_root)
        != root_at_evidence
    ):
        _fail("verification log checkpoint changes its accepted evidence tree")
    _assert_clean_path(repo, profile.registered_root)
    log_relative = _canonical_relative(record.get("log_path"), "verification log path")
    log_digest = record.get("log_sha256")
    _, log_bytes = _git_blob_bytes(
        repo,
        verification_log_revision,
        log_relative,
        label="verification log",
    )
    if (
        not isinstance(log_digest, str)
        or _HEX_DIGEST.fullmatch(log_digest) is None
        or hashlib.sha256(log_bytes).hexdigest() != log_digest
    ):
        _fail("verification log digest changed")
    command = str(record["command"]).encode("utf-8")
    if command not in log_bytes:
        _fail("verification command is absent from its source-controlled log")
    return (
        generation,
        verifier,
        evidence_commit,
        verification_log_revision,
        root_at_head,
        log_relative,
    )


def _verify_progress_snapshot(
    repo: Path,
    progress: Mapping[str, Any],
    *,
    revision: Any,
    source_path: Any,
) -> tuple[str, str, str, str]:
    snapshot_revision = _commit(repo, revision, label="progress snapshot revision")
    relative = _canonical_relative(source_path, "progress snapshot source path")
    blob_id, blob_bytes = _git_blob_bytes(
        repo,
        snapshot_revision,
        relative,
        label="progress snapshot source",
    )
    try:
        source = _mapping(
            read_json_text(blob_bytes.decode("utf-8")), "progress snapshot source"
        )
    except (UnicodeError, ValueError) as exc:
        raise V4_8EvidenceClaimAuditError(
            "progress snapshot source is invalid JSON"
        ) from exc
    if strict_json(source, indent=None) != strict_json(progress, indent=None):
        _fail("frozen progress differs from its source-controlled checkpoint")
    return (
        snapshot_revision,
        relative,
        blob_id,
        hashlib.sha256(blob_bytes).hexdigest(),
    )


def _progress_stage(progress: Mapping[str, Any], stage_id: str) -> Mapping[str, Any]:
    stages = _mapping(progress.get("stages"), "progress stages")
    stage = _mapping(stages.get(stage_id), f"progress stage {stage_id}")
    required = {
        "state",
        "completed_work_packages",
        "evidence",
        "gate_records",
        "blockers",
    }
    if set(stage) != required:
        _fail(f"progress stage {stage_id} fields changed")
    if stage["state"] not in {
        "not_started",
        "in_progress",
        "incomplete_execution",
        "blocked",
        "internally_complete",
    }:
        _fail(f"progress stage {stage_id} state is invalid")
    return stage


def _progress_evidence(stage: Mapping[str, Any], root: str) -> Mapping[str, Any] | None:
    rows = _sequence(stage.get("evidence"), "progress evidence")
    matches = [
        _mapping(item, "progress evidence row")
        for item in rows
        if isinstance(item, Mapping) and item.get("root") == root
    ]
    if len(matches) > 1:
        _fail("progress evidence root is duplicated")
    if not matches:
        return None
    row = matches[0]
    if set(row) != {"root", "files_digest"}:
        _fail("progress evidence row fields changed")
    digest = row.get("files_digest")
    if not isinstance(digest, str) or _HEX_DIGEST.fullmatch(digest) is None:
        _fail("progress evidence files digest is invalid")
    return row


def _empty_inventory_row(
    profile: EvidenceProfile,
    *,
    completion_status: str,
) -> dict[str, Any]:
    if completion_status not in {"pending", "incomplete_execution", "blocked"}:
        _fail("nonfinal evidence status is invalid")
    return {
        "evidence_id": profile.evidence_id,
        "stage_id": profile.stage_id,
        "registered_root": profile.registered_root,
        "evidence_class": "proposed_unavailable",
        "evidence_role": profile.evidence_role,
        "completion_status": completion_status,
        "claim_eligibility": "none",
        "manifest_schema": None,
        "package_id": None,
        "package_scope": None,
        "files_digest": None,
        "generation_source_revision": None,
        "verifier_source_revision": None,
        "evidence_commit_revision": None,
        "verification_log_revision": None,
        "git_tree_identity": None,
        "verification_log_path": None,
        "verification_log_sha256": None,
    }


def _historical_rows(repo: Path, mission: Mapping[str, Any]) -> list[dict[str, Any]]:
    base = _commit(repo, mission.get("base_commit"), label="mission base commit")
    protected = _sequence(mission.get("protected_roots"), "protected roots")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in protected:
        lock = _mapping(item, "protected root lock")
        if set(lock) != {"path", "baseline_git_tree"}:
            _fail("protected root lock fields changed")
        relative = _canonical_relative(lock.get("path"), "protected root path")
        expected = lock.get("baseline_git_tree")
        if (
            relative in seen
            or not isinstance(expected, str)
            or _HEX_OBJECT.fullmatch(expected) is None
        ):
            _fail("protected root identity is invalid or duplicated")
        seen.add(relative)
        base_tree = _git_path_object(repo, base, relative)
        head_tree = _git_path_object(repo, "HEAD", relative)
        if base_tree != expected or head_tree != expected:
            _fail("historical retained tree differs from the mission lock")
        _assert_clean_path(repo, relative)
        rows.append(
            {
                "evidence_id": evidence_identity("historical", relative),
                "stage_id": "historical",
                "registered_root": relative,
                "evidence_class": "historical_retained",
                "evidence_role": "historical_context",
                "completion_status": "historical",
                "claim_eligibility": "historical_context",
                "manifest_schema": None,
                "package_id": None,
                "package_scope": None,
                "files_digest": None,
                "generation_source_revision": None,
                "verifier_source_revision": None,
                "evidence_commit_revision": base,
                "verification_log_revision": None,
                "git_tree_identity": expected,
                "verification_log_path": None,
                "verification_log_sha256": None,
            }
        )
    return rows


def build_v4_8_evidence_inventory(
    repo_root: Path,
    *,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    progress_snapshot_revision: str,
    progress_source_path: str,
    verification_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build the exact accepted, historical, pending, and incomplete inventory."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    profiles = prerequisite_profiles(mission)
    mission_id = mission.get("mission_id")
    if not isinstance(mission_id, str) or not mission_id:
        _fail("mission ID is missing")
    mission_id = cast(str, mission_id)
    if progress.get("mission_id") != mission_id:
        _fail("progress belongs to another mission")
    (
        frozen_progress_revision,
        frozen_progress_path,
        frozen_progress_blob,
        frozen_progress_sha256,
    ) = _verify_progress_snapshot(
        repo,
        progress,
        revision=progress_snapshot_revision,
        source_path=progress_source_path,
    )
    records: dict[str, Mapping[str, Any]] = {}
    for item in verification_records:
        row = _mapping(item, "verification record")
        evidence_id_value = row.get("evidence_id")
        if not isinstance(evidence_id_value, str) or evidence_id_value in records:
            _fail("verification record evidence ID is missing or duplicated")
        records[cast(str, evidence_id_value)] = row
    allowed_ids = {profile.evidence_id for profile in profiles}
    if set(records) - allowed_ids:
        _fail("verification record names a non-prerequisite root")

    rows = _historical_rows(repo, mission)
    for profile in profiles:
        stage = _progress_stage(progress, profile.stage_id)
        evidence = _progress_evidence(stage, profile.registered_root)
        root = repo.joinpath(*Path(profile.registered_root).parts)
        manifest_exists = (root / "manifest.json").is_file() and not (
            root / "manifest.json"
        ).is_symlink()
        record = records.get(profile.evidence_id)
        if evidence is not None and manifest_exists and record is not None:
            expected_digest = str(evidence["files_digest"])
            manifest, schema, package_id, source_revision, scope = _verify_manifest(
                repo, profile, expected_files_digest=expected_digest
            )
            (
                generation,
                verifier,
                evidence_commit,
                verification_log_revision,
                tree,
                log_relative,
            ) = _verify_verification_record(
                repo,
                profile,
                record,
                files_digest=expected_digest,
                generation_source_revision=source_revision,
            )
            if generation != _commit(
                repo, source_revision, label="manifest generation source revision"
            ):
                _fail("verification generation commit differs from the manifest")
            row = {
                "evidence_id": profile.evidence_id,
                "stage_id": profile.stage_id,
                "registered_root": profile.registered_root,
                "evidence_class": profile.evidence_class,
                "evidence_role": profile.evidence_role,
                "completion_status": "verified_complete",
                "claim_eligibility": completed_eligibility(
                    profile, "verified_complete"
                ),
                "manifest_schema": schema,
                "package_id": package_id,
                "package_scope": scope,
                "files_digest": manifest["files_digest"],
                "generation_source_revision": generation,
                "verifier_source_revision": verifier,
                "evidence_commit_revision": evidence_commit,
                "verification_log_revision": verification_log_revision,
                "git_tree_identity": tree,
                "verification_log_path": log_relative,
                "verification_log_sha256": record["log_sha256"],
            }
            if set(row) != _INVENTORY_ROW_FIELDS:
                _fail("internal accepted evidence row fields changed")
            rows.append(row)
            continue

        stage_state = stage["state"]
        exists = root.exists() or root.is_symlink()
        if stage_state == "internally_complete":
            _fail(
                f"completed {profile.stage_id} lacks verified {profile.registered_root}"
            )
        if evidence is not None and not manifest_exists:
            _fail("progress references evidence without a finalized manifest")
        if stage_state == "blocked":
            status = "blocked"
        elif stage_state == "incomplete_execution" or exists or evidence is not None:
            status = "incomplete_execution"
        else:
            status = "pending"
        rows.append(_empty_inventory_row(profile, completion_status=status))

    for row in rows:
        if row["completion_status"] != "verified_complete":
            continue
        evidence_commit = str(row["evidence_commit_revision"])
        log_revision = str(row["verification_log_revision"])
        if not _is_ancestor(repo, evidence_commit, frozen_progress_revision) or not (
            _is_ancestor(repo, log_revision, frozen_progress_revision)
        ):
            _fail("frozen progress checkpoint predates accepted evidence verification")
        if (
            _git_path_object(
                repo, frozen_progress_revision, str(row["registered_root"])
            )
            != row["git_tree_identity"]
        ):
            _fail("frozen progress checkpoint changes an accepted evidence tree")

    if len({row["evidence_id"] for row in rows}) != len(rows):
        _fail("evidence inventory ID is duplicated")
    counts = dict(
        sorted(Counter(str(row["completion_status"]) for row in rows).items())
    )
    body = {
        "schema_version": EVIDENCE_INVENTORY_SCHEMA,
        "mission_id": mission_id,
        "mission_digest": canonical_digest(mission),
        "progress_digest": canonical_digest(progress),
        "progress_snapshot_revision": frozen_progress_revision,
        "progress_source_path": frozen_progress_path,
        "progress_source_git_blob": frozen_progress_blob,
        "progress_source_sha256": frozen_progress_sha256,
        "profiles_digest": canonical_digest([item.to_dict() for item in profiles]),
        "evidence": rows,
        "status_counts": counts,
    }
    digest = canonical_digest(rows)
    return {
        **body,
        "inventory_digest": digest,
        "sha256": canonical_digest({**body, "inventory_digest": digest}),
    }


def verify_v4_8_evidence_inventory(
    inventory: Mapping[str, Any],
    *,
    repo_root: Path,
    mission: Mapping[str, Any],
    progress: Mapping[str, Any],
    progress_snapshot_revision: str,
    progress_source_path: str,
    verification_records: Sequence[Mapping[str, Any]],
) -> dict[str, int]:
    """Strictly rebuild an inventory rather than trusting stored acceptance flags."""
    expected = build_v4_8_evidence_inventory(
        repo_root,
        mission=mission,
        progress=progress,
        progress_snapshot_revision=progress_snapshot_revision,
        progress_source_path=progress_source_path,
        verification_records=verification_records,
    )
    if strict_json(inventory, indent=None) != strict_json(expected, indent=None):
        _fail("stored V4.8 evidence inventory differs from its dependencies")
    rows = expected["evidence"]
    return {
        "n_evidence_rows": len(rows),
        "n_verified_complete": sum(
            row["completion_status"] == "verified_complete" for row in rows
        ),
        "n_historical": sum(row["completion_status"] == "historical" for row in rows),
        "n_not_claim_eligible": sum(
            row["claim_eligibility"]
            not in {"deterministic_context", "population_confirmation"}
            for row in rows
        ),
    }


def _validated_inventory_rows(
    inventory: Mapping[str, Any],
) -> dict[str, Mapping[str, Any]]:
    expected_fields = {
        "schema_version",
        "mission_id",
        "mission_digest",
        "progress_digest",
        "progress_snapshot_revision",
        "progress_source_path",
        "progress_source_git_blob",
        "progress_source_sha256",
        "profiles_digest",
        "evidence",
        "status_counts",
        "inventory_digest",
        "sha256",
    }
    if (
        set(inventory) != expected_fields
        or inventory.get("schema_version") != EVIDENCE_INVENTORY_SCHEMA
    ):
        _fail("evidence inventory schema or fields changed")
    body = {key: value for key, value in inventory.items() if key != "sha256"}
    if inventory.get("sha256") != canonical_digest(body):
        _fail("evidence inventory digest changed")
    for field in (
        "mission_digest",
        "progress_digest",
        "progress_source_sha256",
        "profiles_digest",
        "inventory_digest",
    ):
        value = inventory.get(field)
        if not isinstance(value, str) or _HEX_DIGEST.fullmatch(value) is None:
            _fail("evidence inventory dependency digest is invalid")
    revision = inventory.get("progress_snapshot_revision")
    blob = inventory.get("progress_source_git_blob")
    if (
        not isinstance(revision, str)
        or _HEX_OBJECT.fullmatch(revision) is None
        or not isinstance(blob, str)
        or _HEX_OBJECT.fullmatch(blob) is None
    ):
        _fail("evidence inventory frozen-progress Git identity is invalid")
    _canonical_relative(
        inventory.get("progress_source_path"), "inventory progress source path"
    )
    rows = _sequence(inventory.get("evidence"), "evidence inventory rows")
    if inventory.get("inventory_digest") != canonical_digest(rows):
        _fail("evidence inventory row digest changed")
    indexed: dict[str, Mapping[str, Any]] = {}
    for item in rows:
        row = _mapping(item, "evidence inventory row")
        evidence_id_value = row.get("evidence_id")
        if (
            set(row) != _INVENTORY_ROW_FIELDS
            or not isinstance(evidence_id_value, str)
            or evidence_id_value in indexed
        ):
            _fail("evidence inventory row fields or identity changed")
        indexed[cast(str, evidence_id_value)] = row
    counts = dict(
        sorted(
            Counter(
                str(row.get("completion_status")) for row in indexed.values()
            ).items()
        )
    )
    if strict_json(inventory.get("status_counts"), indent=None) != strict_json(
        counts, indent=None
    ):
        _fail("evidence inventory status counts changed")
    return indexed


def _manifest_file(
    repo: Path, evidence: Mapping[str, Any], relative_path: str
) -> tuple[Path, Mapping[str, Any]]:
    if evidence.get("completion_status") != "verified_complete":
        _fail("claim source package is not verified complete")
    root_relative = _canonical_relative(
        evidence.get("registered_root"), "claim source registered root"
    )
    root = _member(repo, root_relative, label="claim source root", require_file=False)
    if not root.is_dir() or root.is_symlink():
        _fail("claim source root is missing")
    manifest = _read_json(
        _member(root, "manifest.json", label="claim source manifest"),
        label="claim source manifest",
    )
    if manifest.get("files_digest") != evidence.get("files_digest"):
        _fail("claim source manifest differs from the accepted inventory")
    rows = _sequence(manifest.get("files"), "claim source manifest files")
    matches = [
        _mapping(item, "claim source manifest file")
        for item in rows
        if isinstance(item, Mapping) and item.get("path") == relative_path
    ]
    if len(matches) != 1:
        _fail("claim source path is missing or aliased in the manifest")
    retained = matches[0]
    path = _member(root, relative_path, label="claim source file")
    if sha256_file(path, max_bytes=MAX_PRODUCTION_SHARD_BYTES) != retained.get(
        "sha256"
    ):
        _fail("claim source file bytes changed")
    return path, manifest


def _validated_selector(value: Any, *, fields: set[str], label: str) -> dict[str, str]:
    selector = _mapping(value, label)
    if set(selector) != fields or any(
        not isinstance(selector[field], str) or not selector[field] for field in fields
    ):
        _fail(f"{label} fields are invalid")
    return {field: str(selector[field]) for field in sorted(fields)}


def _population_estimand_source(
    *,
    evidence: Mapping[str, Any],
    relative_path: str,
    selector_value: Any,
    path: Path,
    manifest: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    selector = _validated_selector(
        selector_value,
        fields={"cohort", "bank_id", "metric_id", "policy_id"},
        label="population source selector",
    )
    cohort = selector["cohort"]
    expected_path = {
        "production": "production_analysis.json",
        "heldout": "heldout_analysis.json",
    }.get(cohort)
    if expected_path is None or relative_path != expected_path:
        _fail("population source cohort and report path differ")
    wrapper = _read_json(path, label="population analysis wrapper")
    if set(wrapper) != {"design_digest", "payload", "sha256"}:
        _fail("population analysis wrapper fields changed")
    design_digest = wrapper.get("design_digest")
    payload = _mapping(wrapper.get("payload"), "population analysis payload")
    if (
        not isinstance(design_digest, str)
        or _HEX_DIGEST.fullmatch(design_digest) is None
        or wrapper.get("sha256") != canonical_digest(payload)
        or manifest.get("design_digest") != design_digest
        or payload.get("schema_version") != "v4.7.population_cohort_analysis.v1"
        or payload.get("cohort") != cohort
    ):
        _fail("population analysis wrapper identity or scope changed")
    estimands = _sequence(payload.get("estimands"), "population estimands")
    matches = [
        _mapping(item, "population estimand")
        for item in estimands
        if isinstance(item, Mapping)
        and all(item.get(field) == selector[field] for field in selector)
    ]
    if len(matches) != 1:
        _fail("population estimand source identity is missing or duplicated")
    estimand = matches[0]
    if (
        estimand.get("schema_version") != "v4.7.paired_population_estimand.v1"
        or estimand.get("contrast") != "fourbar_minus_span_matched_gearbox"
        or estimand.get("independent_unit") != "two_axis_mechanism_pair"
    ):
        _fail("population estimand schema or comparison changed")
    expected_pairs = 128 if cohort == "production" else 32
    n_pairs = _integer(estimand.get("n_pairs"), "population pair count")
    n_defined_pairs = _integer(
        estimand.get("n_defined_pairs"), "population defined-pair count"
    )
    pair_rows = _sequence(estimand.get("pairs"), "population estimand pairs")
    if (
        n_pairs != expected_pairs
        or not 0 <= n_defined_pairs <= n_pairs
        or len(pair_rows) != n_pairs
    ):
        _fail("population estimand pair denominator changed")
    pair_ids: set[str] = set()
    attempted_tasks = 0
    defined_tasks = 0
    for item in pair_rows:
        pair = _mapping(item, "population estimand pair")
        pair_id = pair.get("pair_id")
        attempted = _integer(pair.get("n_attempted_tasks"), "pair attempted-task count")
        defined = _integer(pair.get("n_defined_tasks"), "pair defined-task count")
        if (
            not isinstance(pair_id, str)
            or pair_id in pair_ids
            or attempted != 64
            or not 0 <= defined <= attempted
        ):
            _fail("population pair denominator or identity changed")
        pair_ids.add(cast(str, pair_id))
        attempted_tasks += attempted
        defined_tasks += defined
    observed_defined = sum(
        _mapping(item, "population pair").get("mean") is not None for item in pair_rows
    )
    if observed_defined != n_defined_pairs:
        _fail("population defined-pair denominator changed")
    status = estimand.get("status")
    estimate = estimand.get("estimate")
    if estimate is not None:
        _finite(estimate, "population estimate")
    primary_ci = estimand.get("primary_ci")
    if cohort == "heldout":
        if (
            status != "heldout_descriptive"
            or primary_ci is not None
            or estimand.get("bootstrap") is not None
        ):
            _fail("heldout estimator was pooled with production inference")
        uncertainty: dict[str, Any] = {
            "kind": "none",
            "bounds": None,
            "status": "heldout_descriptive_no_primary_ci",
        }
    else:
        if status not in {"coverage_met", "coverage_limited"}:
            _fail("production estimator status changed")
        if primary_ci is None:
            if status != "coverage_limited":
                _fail("production coverage status and interval differ")
            bounds = None
        else:
            interval = _sequence(primary_ci, "production primary interval")
            if len(interval) != 2:
                _fail("production primary interval changed")
            bounds = [
                _finite(interval[0], "CI lower"),
                _finite(interval[1], "CI upper"),
            ]
            if bounds[1] < bounds[0] or status != "coverage_met":
                _fail("production primary interval or coverage status changed")
        uncertainty = {
            "kind": "stratified_pair_bootstrap_percentile_95" if bounds else "none",
            "bounds": bounds,
            "status": estimand.get("precision_status") or status,
        }

    policy_status: Mapping[str, Any] | None = None
    status_rows = _sequence(payload.get("policy_status"), "population policy status")
    if selector["metric_id"] != "task_success":
        selected = [
            _mapping(item, "population policy status row")
            for item in status_rows
            if isinstance(item, Mapping)
            and all(
                item.get(field) == selector[field]
                for field in ("bank_id", "metric_id", "policy_id")
            )
        ]
        if len(selected) != 1:
            _fail("population policy status denominator is missing or duplicated")
        policy_status = selected[0]
        retained_denominators = _mapping(
            policy_status.get("denominators"), "population policy denominators"
        )
        policy_denominators = {
            key: _integer(value, f"population policy denominator {key}")
            for key, value in retained_denominators.items()
        }
        if policy_denominators.get("attempted_tasks") != attempted_tasks:
            _fail("population attempted-task denominator changed")
        combinations = _sequence(
            policy_status.get("status_combinations"), "population status combinations"
        )
        combination_total = 0
        for item in combinations:
            row = _mapping(item, "population status combination")
            count = _integer(row.get("count"), "population status-combination count")
            combination_total += count
        if combination_total != attempted_tasks:
            _fail("population status combinations omit attempted tasks")
        retained_policy_denominators: dict[str, Any] | None = policy_denominators
    else:
        if (
            estimand.get("conditioning") != "all_attempted_tasks"
            or defined_tasks != attempted_tasks
        ):
            _fail("task-success estimator dropped attempted tasks")
        retained_policy_denominators = None
    denominators = {
        "n_pairs": n_pairs,
        "n_defined_pairs": n_defined_pairs,
        "n_attempted_tasks": attempted_tasks,
        "n_defined_tasks": defined_tasks,
        "policy_status": retained_policy_denominators,
    }
    metric = selector["metric_id"]
    column = _METRIC_COLUMN.get(metric, _POLICY_COLUMN.get(selector["policy_id"]))
    unit = _METRIC_UNIT.get(metric)
    if column is None or unit is None:
        _fail("population metric or policy is outside the frozen claim scope")
    column = cast(str, column)
    unit = cast(str, unit)
    scope = {
        "stage_id": "V4.7",
        "evidence_id": evidence["evidence_id"],
        "cohort": cohort,
        "bank_id": selector["bank_id"],
        "column_id": column,
        "policy_id": selector["policy_id"],
        "metric_id": metric,
        "unit": unit,
    }
    estimator = {
        "status": status,
        "estimate": estimate,
        "denominators": denominators,
        "uncertainty": uncertainty,
    }
    record = {"estimand": estimand, "policy_status": policy_status}
    return selector, scope, {"estimator": estimator, "record": record}


def _descriptor_direction(value: float) -> str:
    if value < 0.0:
        return "negative"
    if value > 0.0:
        return "positive"
    return "zero"


def _descriptor_error_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    actual_defined = [row for row in rows if row["actual"] is not None]
    evaluated = [row for row in actual_defined if row["error"] is not None]
    errors = [float(row["error"]) for row in evaluated]
    direction = [row for row in evaluated if row["direction_consistent"] is not None]
    return {
        "n_attempted_pairs": len(rows),
        "n_actual_defined_pairs": len(actual_defined),
        "n_prediction_evaluated_pairs": len(evaluated),
        "mean_prediction_minus_actual": (
            None if not errors else math.fsum(errors) / len(errors)
        ),
        "mean_absolute_error": (
            None
            if not errors
            else math.fsum(abs(error) for error in errors) / len(errors)
        ),
        "mean_squared_error": (
            None
            if not errors
            else math.fsum(error * error for error in errors) / len(errors)
        ),
        "root_mean_squared_error": (
            None
            if not errors
            else math.sqrt(math.fsum(error * error for error in errors) / len(errors))
        ),
        "n_direction_defined_pairs": len(direction),
        "n_direction_consistent_pairs": sum(
            bool(row["direction_consistent"]) for row in direction
        ),
        "direction_consistency": (
            None
            if not direction
            else sum(bool(row["direction_consistent"]) for row in direction)
            / len(direction)
        ),
    }


def _descriptor_stratified_summary(
    predictions: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    strata = [
        {
            "stratum": stratum,
            **_descriptor_error_summary(
                [row for row in predictions if row["stratum"] == stratum]
            ),
        }
        for stratum in range(4)
    ]

    def equal_mean(field: str) -> float | None:
        values = [row[field] for row in strata]
        if any(value is None for value in values):
            return None
        return math.fsum(float(value) for value in values) / 4.0

    mean_squared = equal_mean("mean_squared_error")
    return {
        "aggregation": "equal_weight_across_four_descriptor_strata",
        "strata": strata,
        "n_attempted_pairs": len(predictions),
        "n_actual_defined_pairs": sum(row["n_actual_defined_pairs"] for row in strata),
        "n_prediction_evaluated_pairs": sum(
            row["n_prediction_evaluated_pairs"] for row in strata
        ),
        "equal_stratum_mean_prediction_minus_actual": equal_mean(
            "mean_prediction_minus_actual"
        ),
        "equal_stratum_mean_absolute_error": equal_mean("mean_absolute_error"),
        "equal_stratum_root_mean_squared_error": (
            None if mean_squared is None else math.sqrt(mean_squared)
        ),
        "equal_stratum_direction_consistency": equal_mean("direction_consistency"),
        "direction_definition": (
            "exact sign of frozen prediction versus exact sign of heldout pair mean; "
            "zero is its own direction"
        ),
        "error_definition": "frozen_prediction_minus_heldout_actual_pair_mean",
    }


def _validated_descriptor_predictions(value: Any) -> list[dict[str, Any]]:
    rows = _sequence(value, "descriptor confirmation predictions")
    if len(rows) != 32:
        _fail("descriptor confirmation must retain all 32 heldout pairs")
    fields = {
        "pair_id",
        "stratum",
        "descriptor_sha256",
        "available_task_weight",
        "prediction",
        "actual",
        "error",
        "absolute_error",
        "squared_error",
        "predicted_direction",
        "actual_direction",
        "direction_consistent",
    }
    output: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in rows:
        row = _mapping(item, "descriptor confirmation prediction")
        pair_id = row.get("pair_id")
        stratum = row.get("stratum")
        digest = row.get("descriptor_sha256")
        if (
            set(row) != fields
            or not isinstance(pair_id, str)
            or not pair_id
            or pair_id in seen
            or type(stratum) is not int
            or stratum not in range(4)
            or not isinstance(digest, str)
            or _HEX_DIGEST.fullmatch(digest) is None
        ):
            _fail("descriptor confirmation prediction identity changed")
        pair_id = cast(str, pair_id)
        seen.add(pair_id)
        weight = _finite(
            row.get("available_task_weight"), "descriptor available task weight"
        )
        if weight < 0.0:
            _fail("descriptor available task weight cannot be negative")
        prediction_raw = row.get("prediction")
        actual_raw = row.get("actual")
        prediction = (
            None
            if prediction_raw is None
            else _finite(prediction_raw, "descriptor prediction")
        )
        actual = (
            None if actual_raw is None else _finite(actual_raw, "descriptor actual")
        )
        error = None if prediction is None or actual is None else prediction - actual
        expected = {
            "error": error,
            "absolute_error": None if error is None else abs(error),
            "squared_error": None if error is None else error * error,
            "predicted_direction": (
                None if prediction is None else _descriptor_direction(prediction)
            ),
            "actual_direction": None
            if actual is None
            else _descriptor_direction(actual),
            "direction_consistent": (
                None
                if prediction is None or actual is None
                else _descriptor_direction(prediction) == _descriptor_direction(actual)
            ),
        }
        if any(
            row.get(field) != expected_value
            for field, expected_value in expected.items()
        ):
            _fail("descriptor confirmation prediction algebra changed")
        output.append(dict(row))
    if Counter(int(row["stratum"]) for row in output) != Counter(
        {0: 8, 1: 8, 2: 8, 3: 8}
    ):
        _fail("descriptor confirmation heldout stratum allocation changed")
    return output


def _descriptor_confirmation_source(
    *,
    evidence: Mapping[str, Any],
    relative_path: str,
    selector_value: Any,
    path: Path,
    manifest: Mapping[str, Any],
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    selector = _validated_selector(
        selector_value,
        fields={"claim_id", "summary_metric"},
        label="descriptor confirmation selector",
    )
    if relative_path != "confirmation.json":
        _fail("descriptor confirmation source must use confirmation.json")
    if selector["summary_metric"] not in _DESCRIPTOR_SUMMARY_METRICS:
        _fail("descriptor confirmation summary metric is not frozen")
    wrapper = _read_json(path, label="descriptor confirmation wrapper")
    if set(wrapper) != {"design_digest", "payload", "sha256"}:
        _fail("descriptor confirmation wrapper fields changed")
    payload = _mapping(wrapper.get("payload"), "descriptor confirmation payload")
    design_digest = wrapper.get("design_digest")
    payload_fields = {
        "schema_version",
        "source_identity",
        "model_freeze_sha256",
        "claim_list_sha256",
        "cohort",
        "heldout_pair_ids",
        "heldout_descriptor_rows_sha256",
        "claims",
        "pooling_with_production_ci",
        "refit_performed",
        "sha256",
    }
    payload_body = {key: value for key, value in payload.items() if key != "sha256"}
    if (
        not isinstance(design_digest, str)
        or _HEX_DIGEST.fullmatch(design_digest) is None
        or design_digest != manifest.get("design_digest")
        or wrapper.get("sha256") != canonical_digest(payload)
        or set(payload) != payload_fields
        or payload.get("schema_version") != "v4.7.population_descriptor_confirmation.v1"
        or payload.get("sha256") != canonical_digest(payload_body)
        or payload.get("cohort") != "heldout"
        or payload.get("pooling_with_production_ci") is not False
        or payload.get("refit_performed") is not False
    ):
        _fail("descriptor confirmation wrapper identity or scope changed")
    for field in (
        "model_freeze_sha256",
        "claim_list_sha256",
        "heldout_descriptor_rows_sha256",
    ):
        value = payload.get(field)
        if not isinstance(value, str) or _HEX_DIGEST.fullmatch(value) is None:
            _fail("descriptor confirmation digest identity changed")
    source = _mapping(
        payload.get("source_identity"), "descriptor confirmation source identity"
    )
    source_fields = {
        "campaign_id",
        "source_git_revision",
        "config_digest",
        "population_bank_digest",
        "task_bank_digest",
    }
    if (
        set(source) != source_fields
        or source.get("source_git_revision")
        != evidence.get("generation_source_revision")
        or source.get("population_bank_digest") != manifest.get("geometry_bank_digest")
        or source.get("task_bank_digest") != manifest.get("task_bank_digest")
        or not isinstance(source.get("campaign_id"), str)
        or not source["campaign_id"]
    ):
        _fail("descriptor confirmation source identity changed")
    for field in ("config_digest", "population_bank_digest", "task_bank_digest"):
        value = source.get(field)
        if not isinstance(value, str) or _HEX_DIGEST.fullmatch(value) is None:
            _fail("descriptor confirmation source digest changed")
    heldout_ids = _sequence(payload.get("heldout_pair_ids"), "heldout pair IDs")
    if (
        len(heldout_ids) != 32
        or any(not isinstance(item, str) or not item for item in heldout_ids)
        or len(set(heldout_ids)) != len(heldout_ids)
    ):
        _fail("descriptor confirmation heldout pair identities changed")
    claims = _sequence(payload.get("claims"), "descriptor confirmation claims")
    matches = [
        _mapping(item, "descriptor confirmation claim")
        for item in claims
        if isinstance(item, Mapping) and item.get("claim_id") == selector["claim_id"]
    ]
    if len(matches) != 1:
        _fail("descriptor confirmation claim is missing or duplicated")
    claim = matches[0]
    claim_fields = {
        "claim_id",
        "bank_id",
        "metric_id",
        "policy_id",
        "production_report_sha256",
        "heldout_report_sha256",
        "model_sha256",
        "model_status",
        "status",
        "predictions",
        "summary",
        "primary_ci",
        "refit_performed",
    }
    if set(claim) != claim_fields:
        _fail("descriptor confirmation claim fields changed")
    for field in (
        "production_report_sha256",
        "heldout_report_sha256",
        "model_sha256",
    ):
        value = claim.get(field)
        if not isinstance(value, str) or _HEX_DIGEST.fullmatch(value) is None:
            _fail("descriptor confirmation claim digest changed")
    predictions = _validated_descriptor_predictions(claim.get("predictions"))
    if [row["pair_id"] for row in predictions] != list(heldout_ids):
        _fail("descriptor predictions differ from the heldout pair inventory")
    expected_summary = _descriptor_stratified_summary(predictions)
    if strict_json(claim.get("summary"), indent=None) != strict_json(
        expected_summary, indent=None
    ):
        _fail("descriptor confirmation summary differs from its predictions")
    model_status = claim.get("model_status")
    status = claim.get("status")
    allowed_model_statuses = {
        "frozen_available",
        "unavailable_zero_descriptor_variance",
        "unavailable_insufficient_defined_targets",
        "unavailable_rank_deficient_design",
    }
    if (
        model_status not in allowed_model_statuses
        or status
        not in {
            "heldout_prediction_evaluated",
            "heldout_prediction_unavailable_frozen_model",
        }
        or claim.get("primary_ci") is not None
        or claim.get("refit_performed") is not False
        or (
            status == "heldout_prediction_evaluated"
            and model_status != "frozen_available"
        )
        or (
            status == "heldout_prediction_unavailable_frozen_model"
            and (
                model_status == "frozen_available"
                or any(row["prediction"] is not None for row in predictions)
            )
        )
    ):
        _fail("descriptor confirmation model status or no-refit contract changed")
    metric = claim.get("metric_id")
    policy = claim.get("policy_id")
    bank = claim.get("bank_id")
    if (
        not isinstance(metric, str)
        or not isinstance(policy, str)
        or not isinstance(bank, str)
    ):
        _fail("descriptor confirmation claim scope is incomplete")
    metric = cast(str, metric)
    policy = cast(str, policy)
    bank = cast(str, bank)
    column = _METRIC_COLUMN.get(metric, _POLICY_COLUMN.get(policy))
    base_unit = _METRIC_UNIT.get(metric)
    if column is None or base_unit is None:
        _fail("descriptor confirmation claim is outside frozen metric scope")
    summary = expected_summary
    summary_metric = selector["summary_metric"]
    estimate = summary[summary_metric]
    if estimate is not None:
        _finite(estimate, "descriptor confirmation summary estimate")
    n_direction_defined = sum(
        int(row["n_direction_defined_pairs"]) for row in summary["strata"]
    )
    n_direction_consistent = sum(
        int(row["n_direction_consistent_pairs"]) for row in summary["strata"]
    )
    denominators = {
        "n_attempted_pairs": summary["n_attempted_pairs"],
        "n_actual_defined_pairs": summary["n_actual_defined_pairs"],
        "n_prediction_evaluated_pairs": summary["n_prediction_evaluated_pairs"],
        "n_direction_defined_pairs": n_direction_defined,
        "n_direction_consistent_pairs": n_direction_consistent,
    }
    scope = {
        "stage_id": "V4.7",
        "evidence_id": evidence["evidence_id"],
        "cohort": "heldout",
        "bank_id": bank,
        "column_id": column,
        "policy_id": policy,
        "metric_id": metric,
        "unit": (
            "proportion"
            if summary_metric == "equal_stratum_direction_consistency"
            else base_unit
        ),
    }
    estimator = {
        "status": status,
        "estimate": estimate,
        "denominators": denominators,
        "uncertainty": {
            "kind": "none",
            "bounds": None,
            "status": "heldout_prediction_descriptive_no_primary_ci",
        },
    }
    record = {
        "claim": claim,
        "summary_metric": summary_metric,
        "summary_value": estimate,
    }
    return selector, scope, {"estimator": estimator, "record": record}


def _integrated_summary_source(
    *,
    evidence: Mapping[str, Any],
    selector_value: Any,
    path: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    selector = _validated_selector(
        selector_value,
        fields={"bank_id", "column_id", "policy_id"},
        label="integrated summary selector",
    )
    payload = _read_json(path, label="integrated bank summary")
    if (
        payload.get("schema_version") != "v4.6.integrated_bank_summary.v1"
        or payload.get("bank_id") != selector["bank_id"]
    ):
        _fail("integrated summary bank or schema changed")
    policies = _sequence(payload.get("policies"), "integrated summary policies")
    matches = [
        _mapping(item, "integrated summary policy")
        for item in policies
        if isinstance(item, Mapping)
        and item.get("column_id") == selector["column_id"]
        and item.get("policy_id") == selector["policy_id"]
    ]
    if len(matches) != 1:
        _fail("integrated summary policy source is missing or duplicated")
    record = matches[0]
    denominator_fields = (
        "n_attempted_pairs",
        "n_defined_pairs",
        "n_joint_success",
        "n_fourbar_only_success",
        "n_gearbox_only_success",
        "n_joint_failure",
    )
    denominators: dict[str, int] = {}
    for field in denominator_fields:
        denominators[field] = _integer(
            record.get(field), f"integrated summary denominator {field}"
        )
    if (
        denominators["n_joint_success"]
        + denominators["n_fourbar_only_success"]
        + denominators["n_gearbox_only_success"]
        + denominators["n_joint_failure"]
        != denominators["n_attempted_pairs"]
        or denominators["n_defined_pairs"] > denominators["n_attempted_pairs"]
    ):
        _fail("integrated summary denominator accounting changed")
    estimate = record.get("conditional_mean_contrast")
    if estimate is not None:
        _finite(estimate, "integrated conditional contrast")
    column = selector["column_id"]
    metric = _COLUMN_METRIC.get(column)
    if metric is None or _POLICY_COLUMN.get(selector["policy_id"]) != column:
        _fail("integrated summary policy and column differ")
    metric = cast(str, metric)
    scope = {
        "stage_id": "V4.6",
        "evidence_id": evidence["evidence_id"],
        "cohort": "deterministic",
        "bank_id": selector["bank_id"],
        "column_id": column,
        "policy_id": selector["policy_id"],
        "metric_id": metric,
        "unit": _METRIC_UNIT[metric],
    }
    estimator = {
        "status": "deterministic_summary",
        "estimate": estimate,
        "denominators": denominators,
        "uncertainty": {
            "kind": "none",
            "bounds": None,
            "status": "deterministic_no_interval",
        },
    }
    return selector, scope, {"estimator": estimator, "record": record}


def build_v4_8_claim_source_catalog(
    inventory: Mapping[str, Any],
    declarations: Sequence[Mapping[str, Any]],
    *,
    repo_root: Path,
) -> dict[str, Any]:
    """Resolve canonical claim records from verified package bytes only."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    evidence_rows = _validated_inventory_rows(inventory)
    sources: list[dict[str, Any]] = []
    source_ids: set[str] = set()
    declarations_seen: set[str] = set()
    for item in declarations:
        declaration = _mapping(item, "claim source declaration")
        if set(declaration) != _SOURCE_DECLARATION_FIELDS:
            _fail("claim source declaration fields changed")
        kind = declaration.get("source_kind")
        evidence_id_value = declaration.get("evidence_id")
        if not isinstance(kind, str) or not isinstance(evidence_id_value, str):
            _fail("claim source kind or evidence ID is missing")
        kind = cast(str, kind)
        evidence_id_value = cast(str, evidence_id_value)
        evidence = evidence_rows.get(evidence_id_value)
        if evidence is None:
            _fail("claim source names missing evidence")
        evidence = cast(Mapping[str, Any], evidence)
        if evidence.get("claim_eligibility") not in {
            "deterministic_context",
            "population_confirmation",
        }:
            _fail(
                "historical, smoke, pending, or incomplete evidence cannot "
                "source claims"
            )
        relative = _canonical_relative(
            declaration.get("relative_path"), "claim source relative path"
        )
        declaration_digest = canonical_digest(declaration)
        if declaration_digest in declarations_seen:
            _fail("claim source declaration is duplicated")
        declarations_seen.add(declaration_digest)
        path, manifest = _manifest_file(repo, evidence, relative)
        if kind == "v4_7_population_estimand":
            if evidence.get("stage_id") != "V4.7":
                _fail("population estimand source uses another stage")
            selector, scope, values = _population_estimand_source(
                evidence=evidence,
                relative_path=relative,
                selector_value=declaration.get("selector"),
                path=path,
                manifest=manifest,
            )
        elif kind == "v4_7_descriptor_confirmation":
            if evidence.get("stage_id") != "V4.7":
                _fail("descriptor confirmation source uses another stage")
            selector, scope, values = _descriptor_confirmation_source(
                evidence=evidence,
                relative_path=relative,
                selector_value=declaration.get("selector"),
                path=path,
                manifest=manifest,
            )
        elif kind == "v4_6_integrated_bank_summary":
            if evidence.get("stage_id") != "V4.6":
                _fail("integrated summary source uses another stage")
            selector, scope, values = _integrated_summary_source(
                evidence=evidence,
                selector_value=declaration.get("selector"),
                path=path,
            )
        else:
            _fail("claim source kind is not independently supported")
        source_id_value = source_identity(
            evidence_id=evidence_id_value,
            relative_path=relative,
            record_kind=kind,
            selector=selector,
        )
        if source_id_value in source_ids:
            _fail("claim source ID is duplicated")
        source_ids.add(source_id_value)
        record_identity = {"relative_path": relative, "selector": selector}
        record_id = f"record::{canonical_digest(record_identity)}"
        record_sha = canonical_digest(values["record"])
        identity = {
            "stage_id": evidence["stage_id"],
            "evidence_id": evidence_id_value,
            "registered_root": evidence["registered_root"],
            "files_digest": evidence["files_digest"],
            "generation_source_revision": evidence["generation_source_revision"],
            "verification_source_revision": evidence["verifier_source_revision"],
            "evidence_commit_revision": evidence["evidence_commit_revision"],
            "relative_path": relative,
            "source_record_id": record_id,
            "source_record_sha256": record_sha,
        }
        if set(scope) != _SOURCE_SCOPE_FIELDS:
            _fail("internal claim source scope fields changed")
        source_row = {
            "source_id": source_id_value,
            "source_kind": kind,
            "source_identity": identity,
            "scope": scope,
            "estimator": values["estimator"],
        }
        if set(source_row) != _SOURCE_ROW_FIELDS:
            _fail("internal claim source fields changed")
        if manifest.get("files_digest") != identity["files_digest"]:
            _fail("claim source package identity changed during catalog build")
        sources.append(source_row)
    sources.sort(key=lambda row: str(row["source_id"]))
    body = {
        "schema_version": CLAIM_SOURCE_CATALOG_SCHEMA,
        "evidence_inventory_digest": inventory["inventory_digest"],
        "sources": sources,
    }
    digest = canonical_digest(sources)
    return {
        **body,
        "source_catalog_digest": digest,
        "sha256": canonical_digest({**body, "source_catalog_digest": digest}),
    }


def verify_v4_8_claim_source_catalog(
    catalog: Mapping[str, Any],
    *,
    inventory: Mapping[str, Any],
    declarations: Sequence[Mapping[str, Any]],
    repo_root: Path,
) -> dict[str, int]:
    expected = build_v4_8_claim_source_catalog(
        inventory, declarations, repo_root=repo_root
    )
    if strict_json(catalog, indent=None) != strict_json(expected, indent=None):
        _fail("stored claim source catalog differs from verified evidence")
    return {
        "n_sources": len(expected["sources"]),
        "n_production_sources": sum(
            row["scope"]["cohort"] == "production" for row in expected["sources"]
        ),
        "n_heldout_sources": sum(
            row["scope"]["cohort"] == "heldout" for row in expected["sources"]
        ),
    }


def _validated_source_rows(
    catalog: Mapping[str, Any], *, inventory_digest_value: str
) -> dict[str, Mapping[str, Any]]:
    fields = {
        "schema_version",
        "evidence_inventory_digest",
        "sources",
        "source_catalog_digest",
        "sha256",
    }
    if (
        set(catalog) != fields
        or catalog.get("schema_version") != CLAIM_SOURCE_CATALOG_SCHEMA
        or catalog.get("evidence_inventory_digest") != inventory_digest_value
    ):
        _fail("claim source catalog schema or inventory identity changed")
    body = {key: value for key, value in catalog.items() if key != "sha256"}
    if catalog.get("sha256") != canonical_digest(body):
        _fail("claim source catalog digest changed")
    rows = _sequence(catalog.get("sources"), "claim source rows")
    if catalog.get("source_catalog_digest") != canonical_digest(rows):
        _fail("claim source row digest changed")
    indexed: dict[str, Mapping[str, Any]] = {}
    identity_fields = {
        "stage_id",
        "evidence_id",
        "registered_root",
        "files_digest",
        "generation_source_revision",
        "verification_source_revision",
        "evidence_commit_revision",
        "relative_path",
        "source_record_id",
        "source_record_sha256",
    }
    estimator_fields = {"status", "estimate", "denominators", "uncertainty"}
    for item in rows:
        row = _mapping(item, "claim source row")
        source_id_value = row.get("source_id")
        identity = _mapping(row.get("source_identity"), "claim source identity")
        scope = _mapping(row.get("scope"), "claim source scope")
        estimator = _mapping(row.get("estimator"), "claim source estimator")
        if (
            set(row) != _SOURCE_ROW_FIELDS
            or not isinstance(source_id_value, str)
            or source_id_value in indexed
            or set(identity) != identity_fields
            or set(scope) != _SOURCE_SCOPE_FIELDS
            or set(estimator) != estimator_fields
        ):
            _fail("claim source row fields or identity changed")
        source_id_value = cast(str, source_id_value)
        for field in (
            "files_digest",
            "source_record_sha256",
        ):
            if (
                not isinstance(identity.get(field), str)
                or _HEX_DIGEST.fullmatch(identity[field]) is None
            ):
                _fail("claim source digest identity is invalid")
        for field in (
            "generation_source_revision",
            "verification_source_revision",
            "evidence_commit_revision",
        ):
            if (
                not isinstance(identity.get(field), str)
                or _HEX_OBJECT.fullmatch(identity[field]) is None
            ):
                _fail("claim source Git identity is invalid")
        indexed[source_id_value] = row
    return indexed


def _scope_values(value: Any, *, label: str) -> list[str]:
    rows = _sequence(value, label)
    if (
        not rows
        or any(not isinstance(item, str) or not item for item in rows)
        or list(rows) != sorted(set(rows))
    ):
        _fail(f"{label} must be a nonempty canonical string set")
    return [str(item) for item in rows]


def _validate_claim_scope(scope_value: Any) -> dict[str, Any]:
    scope = _mapping(scope_value, "claim scope")
    if set(scope) != CLAIM_SCOPE_FIELDS:
        _fail("claim scope fields changed")
    if scope.get("robot") != "planar_2r":
        _fail("claim scope exceeds the accepted planar 2R robot")
    if not isinstance(scope.get("population"), str) or not scope["population"]:
        _fail("claim population scope is missing")
    if scope.get("task_mode") not in {
        "common_physical",
        "capability_normalized_separate",
    }:
        _fail("claim task mode is invalid")
    if scope.get("comparison") != "fourbar_minus_span_matched_gearbox":
        _fail("claim comparison changed")
    for field in ("bank_ids", "cohorts", "columns", "policy_ids", "metric_ids"):
        _scope_values(scope.get(field), label=f"claim scope {field}")
    return dict(scope)


def _source_in_scope(source: Mapping[str, Any], scope: Mapping[str, Any]) -> None:
    retained = _mapping(source.get("scope"), "source scope")
    pairs = {
        "bank_id": "bank_ids",
        "cohort": "cohorts",
        "column_id": "columns",
        "policy_id": "policy_ids",
        "metric_id": "metric_ids",
    }
    for source_field, claim_field in pairs.items():
        if retained[source_field] not in scope[claim_field]:
            _fail(f"claim scope does not include source {source_field}")


def _validate_claim(
    claim_value: Any,
    *,
    sources: Mapping[str, Mapping[str, Any]],
    evidence_rows: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    claim = _mapping(claim_value, "claim")
    if set(claim) != CLAIM_FIELDS:
        _fail("claim fields changed")
    claim_id_value = validate_claim_id(claim.get("claim_id"))
    expected_sha = canonical_digest(
        {key: value for key, value in claim.items() if key != "claim_sha256"}
    )
    if claim.get("claim_sha256") != expected_sha:
        _fail("claim digest changed")
    if not isinstance(claim.get("text"), str) or not claim["text"].strip():
        _fail("claim text is missing")
    family = claim.get("claim_family")
    if family not in CLAIM_FAMILIES:
        _fail("claim family is invalid")
    family = cast(str, family)
    disposition = claim.get("disposition")
    if disposition not in {
        "supported",
        "qualified",
        "inconclusive",
        "contradicted",
        "not_tested",
    }:
        _fail("claim disposition is invalid")
    disposition = cast(str, disposition)
    limitations = _sequence(claim.get("limitations"), "claim limitations")
    if not limitations or any(
        not isinstance(item, str) or not item.strip() for item in limitations
    ):
        _fail("claim limitations must be explicit")
    scope = _validate_claim_scope(claim.get("scope"))
    if family == "tradeoff" and len(scope["columns"]) < 2:
        _fail("tradeoff claim requires at least two declared columns")
    single_column = {
        "planning_effect": "planning",
        "tracking_effect": "tracking",
        "force_effect": "force",
        "flow_effect": "flow",
    }.get(str(family))
    if single_column is not None and scope["columns"] != [single_column]:
        _fail("column-effect claim scope differs from its family")

    evidence = _sequence(claim.get("evidence"), "claim evidence")
    if any(not isinstance(item, str) for item in evidence) or len(set(evidence)) != len(
        evidence
    ):
        _fail("claim evidence source IDs are invalid or duplicated")
    retained_sources: dict[str, Mapping[str, Any]] = {}
    for source_id_value in evidence:
        source_key = str(source_id_value)
        source = sources.get(source_key)
        if source is None:
            _fail("claim references a missing source record")
        source = cast(Mapping[str, Any], source)
        source_scope = _mapping(source.get("scope"), "claim source scope")
        evidence_id_value = source_scope.get("evidence_id")
        if not isinstance(evidence_id_value, str):
            _fail("claim source evidence ID is missing")
        evidence_id_value = cast(str, evidence_id_value)
        accepted = evidence_rows.get(evidence_id_value)
        if accepted is None or accepted.get("claim_eligibility") not in {
            "deterministic_context",
            "population_confirmation",
        }:
            _fail("claim references historical, smoke, pending, or incomplete evidence")
        _source_in_scope(source, scope)
        retained_sources[source_key] = source

    estimand = _mapping(claim.get("estimand"), "claim estimand")
    if set(estimand) != _ESTIMAND_FIELDS:
        _fail("claim estimand fields changed")
    for field in ("formula", "normalization", "denominator", "failure_treatment"):
        if not isinstance(estimand.get(field), str) or not estimand[field].strip():
            _fail(f"claim estimand {field} is missing")
    primary_id = estimand.get("primary_source_id")
    if disposition == "not_tested":
        if (
            primary_id is not None
            or evidence
            or estimand.get("status") != "not_tested"
            or estimand.get("estimate") is not None
            or estimand.get("denominators") is not None
        ):
            _fail("not-tested claim cannot borrow executed evidence")
    else:
        if not isinstance(primary_id, str) or primary_id not in retained_sources:
            _fail("claim primary source is missing from exact evidence")
        primary_id = cast(str, primary_id)
        primary = retained_sources[primary_id]
        if primary["scope"]["cohort"] == "heldout" and (
            family != "descriptor_relationship"
            or primary.get("source_kind") != "v4_7_descriptor_confirmation"
        ):
            _fail("heldout confirmation cannot replace the primary estimator")
        source_estimator = _mapping(primary["estimator"], "primary source estimator")
        if (
            estimand.get("status") != source_estimator.get("status")
            or strict_json(estimand.get("estimate"), indent=None)
            != strict_json(source_estimator.get("estimate"), indent=None)
            or strict_json(estimand.get("denominators"), indent=None)
            != strict_json(source_estimator.get("denominators"), indent=None)
        ):
            _fail("claim estimator status, estimate, or denominator changed")

    uncertainty = _mapping(claim.get("uncertainty"), "claim uncertainty")
    if set(uncertainty) != _UNCERTAINTY_FIELDS:
        _fail("claim uncertainty fields changed")
    if disposition == "not_tested":
        if uncertainty != {
            "source_id": None,
            "kind": "none",
            "bounds": None,
            "status": "not_tested",
        }:
            _fail("not-tested claim uncertainty is invalid")
    else:
        assert isinstance(primary_id, str)
        expected_uncertainty = {
            "source_id": primary_id,
            **_mapping(
                retained_sources[primary_id]["estimator"]["uncertainty"],
                "source uncertainty",
            ),
        }
        if strict_json(uncertainty, indent=None) != strict_json(
            expected_uncertainty, indent=None
        ):
            _fail("claim uncertainty differs from the primary source")

    confirmation = _mapping(claim.get("confirmation"), "claim confirmation")
    if set(confirmation) != _CONFIRMATION_FIELDS:
        _fail("claim confirmation fields changed")
    confirmation_status = confirmation.get("status")
    if confirmation_status not in {"independent_heldout", "absent", "not_applicable"}:
        _fail("claim confirmation status is invalid")
    confirmation_id = confirmation.get("source_id")
    if confirmation_status == "independent_heldout":
        if (
            not isinstance(confirmation_id, str)
            or confirmation_id not in retained_sources
        ):
            _fail("independent confirmation source is missing")
        confirmation_id = cast(str, confirmation_id)
        if disposition == "not_tested" or not isinstance(primary_id, str):
            _fail("not-tested claim cannot have independent confirmation")
        primary_id = cast(str, primary_id)
        primary_scope = retained_sources[primary_id]["scope"]
        heldout_scope = retained_sources[confirmation_id]["scope"]
        if (
            family == "descriptor_relationship"
            and primary_scope["cohort"] == "heldout"
            and confirmation_id != primary_id
        ):
            _fail("descriptor confirmation must bind its combined frozen-model row")
        if heldout_scope["cohort"] != "heldout" or any(
            heldout_scope[field] != primary_scope[field]
            for field in ("bank_id", "column_id", "policy_id", "metric_id", "unit")
        ):
            _fail("confirmation scope differs from the primary claim")
        if strict_json(confirmation.get("scope"), indent=None) != strict_json(
            heldout_scope, indent=None
        ):
            _fail("stored confirmation scope changed")
    else:
        if confirmation_id is not None or confirmation.get("scope") is not None:
            _fail("absent or inapplicable confirmation cannot name a source")
        if (
            disposition != "not_tested"
            and isinstance(primary_id, str)
            and retained_sources[primary_id]["scope"]["cohort"] == "production"
            and disposition in {"supported", "contradicted"}
        ):
            _fail("population conclusion lacks independent heldout confirmation")
        if (
            disposition != "not_tested"
            and isinstance(primary_id, str)
            and retained_sources[primary_id]["scope"]["cohort"] == "deterministic"
            and confirmation_status != "not_applicable"
        ):
            _fail("deterministic claim confirmation must be explicitly inapplicable")
    return {"claim_id": claim_id_value, "disposition": str(disposition)}


def verify_v4_8_claim_ledger(
    ledger: Mapping[str, Any],
    *,
    inventory: Mapping[str, Any],
    source_catalog: Mapping[str, Any],
) -> dict[str, Any]:
    """Reject unsupported, aliased, scope-mismatched, or denominator-edited claims."""
    evidence_rows = _validated_inventory_rows(inventory)
    sources = _validated_source_rows(
        source_catalog, inventory_digest_value=str(inventory["inventory_digest"])
    )
    fields = {
        "schema_version",
        "evidence_inventory_digest",
        "source_catalog_digest",
        "claims",
        "sha256",
    }
    if (
        set(ledger) != fields
        or ledger.get("schema_version") != CLAIM_LEDGER_SCHEMA
        or ledger.get("evidence_inventory_digest") != inventory["inventory_digest"]
        or ledger.get("source_catalog_digest")
        != source_catalog["source_catalog_digest"]
    ):
        _fail("claim ledger schema or dependency identity changed")
    body = {key: value for key, value in ledger.items() if key != "sha256"}
    if ledger.get("sha256") != canonical_digest(body):
        _fail("claim ledger digest changed")
    claims = _sequence(ledger.get("claims"), "claims")
    if not claims:
        _fail("claim ledger cannot be empty")
    results = [
        _validate_claim(item, sources=sources, evidence_rows=evidence_rows)
        for item in claims
    ]
    claim_ids = [item["claim_id"] for item in results]
    if len(set(claim_ids)) != len(claim_ids):
        _fail("claim ID is duplicated")
    return {
        "n_claims": len(results),
        "disposition_counts": dict(
            sorted(Counter(item["disposition"] for item in results).items())
        ),
        "n_sources": len(sources),
    }


__all__ = [
    "V4_8EvidenceClaimAuditError",
    "build_v4_8_claim_source_catalog",
    "build_v4_8_evidence_inventory",
    "verify_v4_8_claim_ledger",
    "verify_v4_8_claim_source_catalog",
    "verify_v4_8_evidence_inventory",
]
