"""Mission-wide, non-mutating production and resume preflights.

The V4.8 completion mission has one registry for fresh evidence roots and one
set of immutable predecessor locks.  Writers call this module before their
first filesystem mutation.  The returned plans are immutable descriptions;
this module intentionally has no mkdir, delete, overwrite, or allow-dirty API.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

MISSION_REL = Path("docs/software/planning/codex/V4_8_COMPLETION/mission.json")
PLANAR_MISSION_REL = Path("docs/software/planning/codex/PLANAR_PATHS/mission.json")
PLANAR_RESULT_PARENT = Path("results/planar_paths/planar_2r_v1")
P05A_MISSION_REL = Path("docs/software/planning/codex/PLANAR_P05A/mission.json")
P05A_RESULT_PARENT = Path("results/planar_paths/planar_2r_p05a_v1")
FINITE_MISSION_REL = Path(
    "docs/software/planning/codex/PLANAR_2R_FINITE_CLOSEOUT/mission.json"
)
FINITE_PARENT = Path("results/planar_paths/planar_2r_finite_closeout_v1")
FINITE_MISSION_SHA = "49eadd789cde382e4923e6ee8179946aaf2f126ae24571004fd59874203c9b1f"
P05A_RESUME_SCHEMA = "planar.paths.resume.p05a.v1"
P05A_ATTEMPT_JOURNAL = "attempt_journal.jsonl"
_V4_RESULT_PARENT = Path("results/v4_review")
RESUME_LEDGER_NAME = "resume.json"
RESUME_SCHEMA = "v4.production.resume.v2"
MAX_PRODUCTION_METADATA_BYTES = 5_000_000
MAX_PRODUCTION_PACKAGE_ENTRIES = 2_000
MAX_PRODUCTION_SHARD_BYTES = 90_000_000
_HEX_OBJECT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
_PLANAR_RUN_ID = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*")


class V4ProductionGuardError(ValueError):
    """Base class for a failed production preflight."""

    failure_code = "v4_production_preflight_failed"


class MissionRegistryError(V4ProductionGuardError):
    """The mission registry or an immutable mission lock is invalid."""

    failure_code = "v4_mission_registry_invalid"


class ProductionPathError(V4ProductionGuardError):
    """A writer requested a path outside its exact registered root."""

    failure_code = "v4_production_path_forbidden"


class ProductionSourceError(V4ProductionGuardError):
    """Generation source is dirty, uncommitted, or at the wrong revision."""

    failure_code = "v4_production_source_invalid"


class ProductionResumeError(V4ProductionGuardError):
    """An incomplete package cannot be resumed without overwriting work."""

    failure_code = "v4_production_resume_invalid"


@dataclass(frozen=True, slots=True)
class GitLock:
    """One mission-declared immutable Git object."""

    path: str
    kind: Literal["tree", "blob"]
    object_id: str


@dataclass(frozen=True, slots=True)
class MissionRegistry:
    """Validated structural content of ``mission.json``."""

    mission_id: str
    base_commit: str
    branch: str
    result_roots: tuple[str, ...]
    locks: tuple[GitLock, ...]
    mission_path: Path


@dataclass(frozen=True, slots=True)
class CampaignInputs:
    """Prospectively frozen identities that distinguish one campaign."""

    config_digest: str
    bank_digest: str
    task_digest: str
    campaign_id: str


@dataclass(frozen=True, slots=True)
class ProductionIdentity:
    """Campaign inputs bound to the exact committed generation source."""

    source_revision: str
    config_digest: str
    bank_digest: str
    task_digest: str
    campaign_id: str


@dataclass(frozen=True, slots=True)
class FreshGenerationPlan:
    """A fully checked fresh generation destination; no directory was created."""

    mission_id: str
    registered_root: str
    destination: Path
    identity: ProductionIdentity
    verified_locks: tuple[GitLock, ...]


@dataclass(frozen=True, slots=True)
class ShardTarget:
    """One declared shard path inside an incomplete package."""

    shard_id: str
    relative_path: str
    path: Path


@dataclass(frozen=True, slots=True)
class VerifiedShard(ShardTarget):
    """A completed shard whose bytes match its retained SHA-256."""

    sha256: str


@dataclass(frozen=True, slots=True)
class PendingShard(ShardTarget):
    """One predeclared in-flight shard and its writer-owned temporary path."""

    temp_relative_path: str
    temp_path: Path
    temp_sha256: str | None


@dataclass(frozen=True, slots=True)
class ResumeGenerationPlan:
    """Verified append-only resume state for the still-missing shards."""

    mission_id: str
    registered_root: str
    destination: Path
    identity: ProductionIdentity
    verified_locks: tuple[GitLock, ...]
    completed_shards: tuple[VerifiedShard, ...]
    missing_shards: tuple[ShardTarget, ...]
    recovered_shards: tuple[VerifiedShard, ...] = ()
    pending_shard: PendingShard | None = None


@dataclass(frozen=True, slots=True)
class FinalizedCleanupPlan:
    """Read-only authorization to remove one duplicate final-marker hard link."""

    destination: Path
    manifest: Path
    duplicate: Path
    source_revision: str
    verified_locks: tuple[GitLock, ...]


@dataclass(frozen=True, slots=True)
class InitializationRecoveryPlan:
    """Checked recovery state before the first resume ledger was published."""

    mission_id: str
    registered_root: str
    destination: Path
    identity: ProductionIdentity
    verified_locks: tuple[GitLock, ...]
    initial_temp: Path | None
    initial_temp_sha256: str | None


def _duplicate_safe_json(path: Path) -> Any:
    def reject_constant(value: str) -> Any:
        raise MissionRegistryError(f"nonfinite JSON constant {value!r} in {path}")

    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in pairs:
            if key in result:
                raise MissionRegistryError(f"duplicate JSON key {key!r} in {path}")
            result[key] = value
        return result

    try:
        if not path.is_file() or path.is_symlink():
            raise MissionRegistryError(f"JSON document is not a regular file: {path}")
        declared_size = path.stat().st_size
        if declared_size > MAX_PRODUCTION_METADATA_BYTES:
            raise MissionRegistryError(
                f"JSON document {path} exceeds "
                f"{MAX_PRODUCTION_METADATA_BYTES}-byte ceiling"
            )
        with path.open("rb") as stream:
            raw = stream.read(MAX_PRODUCTION_METADATA_BYTES + 1)
        if len(raw) > MAX_PRODUCTION_METADATA_BYTES:
            raise MissionRegistryError(
                f"JSON document {path} exceeds "
                f"{MAX_PRODUCTION_METADATA_BYTES}-byte ceiling"
            )
        if len(raw) != declared_size:
            raise MissionRegistryError(f"JSON document changed while read: {path}")
        return json.loads(
            raw.decode("utf-8"),
            parse_constant=reject_constant,
            object_pairs_hook=unique_object,
        )
    except (OSError, TypeError, UnicodeError, ValueError) as exc:
        if isinstance(exc, MissionRegistryError):
            raise
        raise MissionRegistryError(f"invalid JSON document {path}: {exc}") from exc


def _bounded_tree_members(root: Path) -> tuple[set[str], set[str]]:
    """Inventory a package tree without following links or exceeding its budget."""
    files: set[str] = set()
    directories: set[str] = set()
    stack = [root]
    entries = 0
    try:
        while stack:
            directory = stack.pop()
            with os.scandir(directory) as stream:
                for entry in stream:
                    entries += 1
                    if entries > MAX_PRODUCTION_PACKAGE_ENTRIES:
                        raise ProductionResumeError(
                            "production package exceeds the 2000-entry ceiling"
                        )
                    path = Path(entry.path)
                    relative = path.relative_to(root).as_posix()
                    if entry.is_symlink():
                        raise ProductionResumeError(
                            f"production package contains a symlink: {relative}"
                        )
                    if entry.is_dir(follow_symlinks=False):
                        directories.add(relative)
                        stack.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        files.add(relative)
                    else:
                        raise ProductionResumeError(
                            "production package contains a non-regular member: "
                            f"{relative}"
                        )
    except OSError as exc:
        raise ProductionResumeError("unable to inventory production package") from exc
    return files, directories


def _parent_directories(paths: set[str]) -> set[str]:
    result: set[str] = set()
    for value in paths:
        parts = Path(value).parts[:-1]
        for index in range(1, len(parts) + 1):
            result.add(Path(*parts[:index]).as_posix())
    return result


def _validate_resume_topology(
    root: Path,
    *,
    completed_paths: set[str],
    expected_paths: set[str],
    pending: PendingShard | None,
    require_p05a_journal: bool = False,
) -> None:
    transaction_files = {
        ".v4_pending/resume.json.next",
        ".v4_pending/resume.json.initial",
        ".v4_pending/manifest.json.partial",
    }
    allowed_files = {RESUME_LEDGER_NAME, *completed_paths, *transaction_files}
    if require_p05a_journal:
        allowed_files.add(P05A_ATTEMPT_JOURNAL)
    if pending is not None:
        allowed_files.update({pending.relative_path, pending.temp_relative_path})
    allowed_directories = _parent_directories(expected_paths | allowed_files)
    actual_files, actual_directories = _bounded_tree_members(root)
    if require_p05a_journal and P05A_ATTEMPT_JOURNAL not in actual_files:
        raise ProductionResumeError("P05A durable attempt journal is absent")
    unexpected_files = actual_files - allowed_files
    unexpected_directories = actual_directories - allowed_directories
    if unexpected_files or unexpected_directories:
        raise ProductionResumeError(
            "unverified bytes occupy undeclared resume members: "
            f"files={sorted(unexpected_files)}, "
            f"directories={sorted(unexpected_directories)}"
        )


def _git(repo_root: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = ""
        if isinstance(exc, subprocess.CalledProcessError):
            stderr = exc.stderr
            if stderr:
                detail = str(stderr).strip()
        suffix = f": {detail}" if detail else ""
        raise MissionRegistryError(
            f"git {' '.join(args)} failed in {repo_root}{suffix}"
        ) from exc
    return str(result.stdout)


def _canonical_relative_path(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise MissionRegistryError(f"{label} must be a nonempty repository path")
    if "\\" in value or value.endswith("/"):
        raise MissionRegistryError(f"{label} must use canonical POSIX spelling")
    path = Path(value)
    if path.is_absolute() or path.as_posix() != value or ".." in path.parts:
        raise MissionRegistryError(f"{label} must be a canonical relative path")
    if any(part in {"", "."} for part in path.parts):
        raise MissionRegistryError(f"{label} must be a canonical relative path")
    return value


def _contained(repo_root: Path, relative: str) -> Path:
    candidate = repo_root / relative
    try:
        candidate.resolve(strict=False).relative_to(repo_root)
    except ValueError as exc:
        raise MissionRegistryError(
            f"mission path escapes the repository: {relative}"
        ) from exc
    return candidate


def _overlap(left: Path, right: Path) -> bool:
    left_r = left.resolve(strict=False)
    right_r = right.resolve(strict=False)
    return left_r == right_r or left_r in right_r.parents or right_r in left_r.parents


def _require_result_root(value: Any, *, parent: Path) -> str:
    relative = _canonical_relative_path(value, label="result root")
    path = Path(relative)
    if path.parent != parent or (
        parent in {PLANAR_RESULT_PARENT, P05A_RESULT_PARENT, FINITE_PARENT}
        and _PLANAR_RUN_ID.fullmatch(path.name) is None
    ):
        raise MissionRegistryError(
            f"result roots must be one exact package under {parent.as_posix()}"
        )
    return relative


def _require_object_id(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or _HEX_OBJECT.fullmatch(value) is None:
        raise MissionRegistryError(f"{label} must be a full hexadecimal Git object")
    return value


def load_mission_registry(
    repo_root: Path,
    *,
    mission_path: Path | None = None,
) -> MissionRegistry:
    """Read and structurally validate the mission registry without mutation."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    source = repo / MISSION_REL if mission_path is None else Path(mission_path)
    if not source.is_absolute():
        source = repo / source
    if ".." in source.parts:
        raise MissionRegistryError("mission.json may not contain '..'")
    source = Path(os.path.abspath(source))
    try:
        source.relative_to(repo)
    except ValueError as exc:
        raise MissionRegistryError(
            "mission.json must be inside the repository"
        ) from exc
    _assert_no_symlink_components(repo, source, label="mission registry")
    candidates = {
        repo / PLANAR_MISSION_REL: PLANAR_RESULT_PARENT,
        repo / P05A_MISSION_REL: P05A_RESULT_PARENT,
        repo / FINITE_MISSION_REL: FINITE_PARENT,
    }
    result_parent = candidates.get(source, _V4_RESULT_PARENT)
    payload = _duplicate_safe_json(source)
    if not isinstance(payload, Mapping):
        raise MissionRegistryError("mission.json must contain one JSON object")
    finite = source == repo / FINITE_MISSION_REL
    if finite != (
        payload.get("schema_version") == "planar.paths.finite.v1"
        or payload.get("study_id") == FINITE_PARENT.name
    ) or (
        finite and hashlib.sha256(source.read_bytes()).hexdigest() != FINITE_MISSION_SHA
    ):
        raise MissionRegistryError(
            "Finite 2R mission must match the pinned registration"
        )
    looks_like_p05a = (
        payload.get("schema_version") == "planar.paths.mission.p05a.v1"
        or payload.get("study_id") == P05A_RESULT_PARENT.name
    )
    if (source == repo / P05A_MISSION_REL) != looks_like_p05a or (
        looks_like_p05a
        and (
            payload.get("schema_version") != "planar.paths.mission.p05a.v1"
            or payload.get("study_id") != P05A_RESULT_PARENT.name
        )
    ):
        raise MissionRegistryError(
            "P05A mission schema, study and registry path must agree"
        )
    mission_id = payload.get("mission_id")
    branch = payload.get("branch")
    if not isinstance(mission_id, str) or not mission_id:
        raise MissionRegistryError("mission_id must be nonempty")
    if not isinstance(branch, str) or not branch:
        raise MissionRegistryError("branch must be nonempty")
    base_commit = _require_object_id(payload.get("base_commit"), label="base_commit")

    protected = payload.get("protected_roots")
    contracts = payload.get("frozen_contracts")
    stages = payload.get("stages")
    if not isinstance(protected, list) or not isinstance(contracts, list):
        raise MissionRegistryError("protected_roots and frozen_contracts must be lists")
    if not isinstance(stages, list) or not stages:
        raise MissionRegistryError("stages must be a nonempty list")

    locks: list[GitLock] = []
    for index, item in enumerate(protected):
        if not isinstance(item, Mapping):
            raise MissionRegistryError(f"protected_roots[{index}] must be an object")
        path = _canonical_relative_path(
            item.get("path"), label=f"protected_roots[{index}].path"
        )
        object_id = _require_object_id(
            item.get("baseline_git_tree"),
            label=f"protected_roots[{index}].baseline_git_tree",
        )
        locks.append(GitLock(path=path, kind="tree", object_id=object_id))
    for index, item in enumerate(contracts):
        if not isinstance(item, Mapping):
            raise MissionRegistryError(f"frozen_contracts[{index}] must be an object")
        path = _canonical_relative_path(
            item.get("path"), label=f"frozen_contracts[{index}].path"
        )
        object_id = _require_object_id(
            item.get("baseline_git_blob"),
            label=f"frozen_contracts[{index}].baseline_git_blob",
        )
        locks.append(GitLock(path=path, kind="blob", object_id=object_id))
    if len({lock.path for lock in locks}) != len(locks):
        raise MissionRegistryError("mission lock paths must be unique")

    roots: list[str] = []
    for stage_index, stage in enumerate(stages):
        if not isinstance(stage, Mapping):
            raise MissionRegistryError(f"stages[{stage_index}] must be an object")
        values = stage.get("result_roots")
        if not isinstance(values, list) or not values:
            raise MissionRegistryError(
                f"stages[{stage_index}].result_roots must be nonempty"
            )
        roots.extend(
            _require_result_root(value, parent=result_parent) for value in values
        )
    if len(set(roots)) != len(roots):
        raise MissionRegistryError("registered result roots must be unique")

    if result_parent in {PLANAR_RESULT_PARENT, P05A_RESULT_PARENT, FINITE_PARENT}:
        for value in roots:
            _assert_no_symlink_components(
                repo, repo / value, label="planar result root"
            )
    root_paths = [_contained(repo, value) for value in roots]
    lock_paths = [_contained(repo, lock.path) for lock in locks]
    for index, left in enumerate(root_paths):
        if any(_overlap(left, right) for right in root_paths[index + 1 :]):
            raise MissionRegistryError("registered result roots overlap")
        if any(_overlap(left, locked) for locked in lock_paths):
            raise MissionRegistryError(
                "registered result root overlaps frozen evidence"
            )

    return MissionRegistry(
        mission_id=mission_id,
        base_commit=base_commit,
        branch=branch,
        result_roots=tuple(roots),
        locks=tuple(locks),
        mission_path=source,
    )


def _assert_no_symlink_components(repo_root: Path, path: Path, *, label: str) -> None:
    try:
        relative = path.relative_to(repo_root)
    except ValueError as exc:
        raise ProductionPathError(f"{label} is outside the repository") from exc
    current = repo_root
    for component in relative.parts:
        current = current / component
        if current.is_symlink():
            raise ProductionPathError(f"{label} contains symlink component {current}")


def _working_lock_clean(repo_root: Path, lock: GitLock) -> None:
    output = _git(
        repo_root,
        "status",
        "--porcelain",
        "--untracked-files=all",
        "--ignored=matching",
        "--",
        lock.path,
    )
    assert isinstance(output, str)
    if output.strip():
        raise MissionRegistryError(
            f"working tree changed inside frozen path {lock.path}:\n{output.rstrip()}"
        )


def verify_mission_locks(
    repo_root: Path,
    registry: MissionRegistry,
) -> tuple[GitLock, ...]:
    """Verify every baseline/HEAD object and its materialized working path."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    verified: list[GitLock] = []
    for lock in registry.locks:
        path = _contained(repo, lock.path)
        _assert_no_symlink_components(repo, path, label=f"frozen path {lock.path}")
        if not path.exists():
            raise MissionRegistryError(f"frozen path is not materialized: {lock.path}")
        if lock.kind == "tree" and not path.is_dir():
            raise MissionRegistryError(f"frozen tree is not a directory: {lock.path}")
        if lock.kind == "blob" and not path.is_file():
            raise MissionRegistryError(f"frozen blob is not a file: {lock.path}")
        if lock.kind == "tree":
            symlinks = [item for item in path.rglob("*") if item.is_symlink()]
            if symlinks:
                raise MissionRegistryError(
                    f"frozen tree contains a symlink: {symlinks[0]}"
                )
        for revision in (registry.base_commit, "HEAD"):
            identity = _git(repo, "rev-parse", f"{revision}:{lock.path}")
            assert isinstance(identity, str)
            if identity.strip() != lock.object_id:
                raise MissionRegistryError(
                    f"{revision} identity mismatch for frozen path {lock.path}"
                )
        object_type = _git(repo, "cat-file", "-t", lock.object_id)
        assert isinstance(object_type, str)
        if object_type.strip() != lock.kind:
            raise MissionRegistryError(
                f"frozen path {lock.path} is not a Git {lock.kind}"
            )
        if lock.kind == "blob":
            working_blob = _git(repo, "hash-object", lock.path)
            assert isinstance(working_blob, str)
            if working_blob.strip() != lock.object_id:
                raise MissionRegistryError(
                    f"working blob differs from frozen identity: {lock.path}"
                )
        _working_lock_clean(repo, lock)
        verified.append(lock)
    return tuple(verified)


def _resolve_registered_destination(
    repo_root: Path,
    registry: MissionRegistry,
    *,
    registered_root: str,
    destination: Path | None,
) -> Path:
    if registered_root not in registry.result_roots:
        raise ProductionPathError(f"unregistered production root {registered_root!r}")
    expected = repo_root / registered_root
    requested = expected if destination is None else Path(destination).expanduser()
    if ".." in requested.parts:
        raise ProductionPathError("production destination may not contain '..'")
    if not requested.is_absolute():
        requested = repo_root / requested
    lexical = Path(os.path.abspath(requested))
    if lexical != expected:
        raise ProductionPathError(
            f"writer must target exact registered root {expected}, got {lexical}"
        )
    _assert_no_symlink_components(repo_root, expected, label="production destination")
    resolved = expected.resolve(strict=False)
    try:
        resolved.relative_to(repo_root)
    except ValueError as exc:
        raise ProductionPathError(
            "production destination resolves outside repository"
        ) from exc
    for lock in registry.locks:
        if _overlap(resolved, repo_root / lock.path):
            raise ProductionPathError(
                f"production destination overlaps frozen path {lock.path}"
            )
    for other in registry.result_roots:
        if other != registered_root and _overlap(resolved, repo_root / other):
            raise ProductionPathError(
                f"production destination overlaps other evidence root {other}"
            )
    dangerous = (
        repo_root,
        repo_root / ".git",
        repo_root / "results",
        repo_root / "results" / "v3_review",
        repo_root / "results" / "v4_review",
    )
    if any(resolved == path.resolve(strict=False) for path in dangerous):
        raise ProductionPathError("production destination is repository-dangerous")
    return expected


def _full_head(repo_root: Path) -> str:
    value = _git(repo_root, "rev-parse", "HEAD")
    assert isinstance(value, str)
    revision = value.strip()
    if _HEX_OBJECT.fullmatch(revision) is None:
        raise ProductionSourceError("HEAD is not a full hexadecimal revision")
    return revision


def _assert_mission_branch(repo_root: Path, registry: MissionRegistry) -> None:
    """Require generation on the exact attached branch frozen by the mission."""
    branch = _git(repo_root, "branch", "--show-current").strip()
    if branch != registry.branch:
        observed = branch or "detached HEAD"
        raise ProductionSourceError(
            f"generation requires mission branch {registry.branch!r}, got {observed!r}"
        )


def _assert_source_clean(repo_root: Path, *, exclude: str | None = None) -> str:
    args = ["status", "--porcelain", "--untracked-files=all", "--", "."]
    if exclude is not None:
        args.extend((f":(exclude){exclude}", f":(exclude){exclude}/**"))
    output = _git(repo_root, *args)
    assert isinstance(output, str)
    if output.strip():
        raise ProductionSourceError(
            "generation requires a clean committed source tree:\n" + output.rstrip()
        )
    return _full_head(repo_root)


def _require_digest(value: str, *, label: str) -> str:
    if not isinstance(value, str) or _HEX_DIGEST.fullmatch(value) is None:
        raise V4ProductionGuardError(f"{label} must be a 64-character SHA-256")
    return value


def _validate_campaign_inputs(inputs: CampaignInputs) -> None:
    _require_digest(inputs.config_digest, label="config_digest")
    _require_digest(inputs.bank_digest, label="bank_digest")
    _require_digest(inputs.task_digest, label="task_digest")
    if not inputs.campaign_id or len(inputs.campaign_id) > 256:
        raise V4ProductionGuardError("campaign_id must be 1..256 characters")


def _identity_from_inputs(
    source_revision: str, inputs: CampaignInputs
) -> ProductionIdentity:
    _validate_campaign_inputs(inputs)
    return ProductionIdentity(
        source_revision=source_revision,
        config_digest=inputs.config_digest,
        bank_digest=inputs.bank_digest,
        task_digest=inputs.task_digest,
        campaign_id=inputs.campaign_id,
    )


def _assert_planar_admission(
    repo: Path,
    registry: MissionRegistry,
    registered_root: str,
    inputs: CampaignInputs,
    *,
    expected_shards: Mapping[str, str] | None = None,
) -> None:
    run_id = Path(registered_root).name
    if registry.mission_path == repo / FINITE_MISSION_REL:
        from inequality_mechanisms.audits.finite_admission import admitted_inputs

        if expected_shards is not None or inputs != admitted_inputs(repo, run_id):
            raise ProductionSourceError("Finite 2R inputs differ from admission")
        return
    if registry.mission_path == repo / P05A_MISSION_REL:
        from inequality_mechanisms.audits.planar_p05a import (
            inspect_p05a_run,
            verify_p05a_admitted_inputs,
        )

        run = inspect_p05a_run(repo, run_id)
        qualified = verify_p05a_admitted_inputs(repo, run)
    elif registry.mission_path == repo / PLANAR_MISSION_REL:
        from inequality_mechanisms.audits.planar_paths import (
            _verify_admitted_inputs,
            inspect_planar_run,
        )

        run = inspect_planar_run(repo, run_id)
        qualified = _verify_admitted_inputs(repo, run)
    else:
        return
    if inputs != qualified:
        raise ProductionSourceError("planar identity differs from admitted inputs")
    if expected_shards is not None and dict(run.expected_shards) != dict(
        expected_shards
    ):
        raise ProductionResumeError("planar resume shard roster differs from admission")


def preflight_fresh_generation(
    repo_root: Path,
    *,
    registered_root: str,
    inputs: CampaignInputs,
    destination: Path | None = None,
    mission_path: Path | None = None,
) -> FreshGenerationPlan:
    """Validate a fresh campaign and return a plan without creating its root."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=mission_path)
    _assert_mission_branch(repo, registry)
    target = _resolve_registered_destination(
        repo,
        registry,
        registered_root=registered_root,
        destination=destination,
    )
    if target.exists() or target.is_symlink():
        raise ProductionPathError(
            f"fresh production root is already occupied: {target}"
        )
    _assert_planar_admission(repo, registry, registered_root, inputs)
    locks = verify_mission_locks(repo, registry)
    revision = _assert_source_clean(repo)
    identity = _identity_from_inputs(revision, inputs)
    return FreshGenerationPlan(
        mission_id=registry.mission_id,
        registered_root=registered_root,
        destination=target,
        identity=identity,
        verified_locks=locks,
    )


def preflight_incomplete_campaign(
    repo_root: Path,
    *,
    registered_root: str,
    expected_identity: ProductionIdentity,
) -> Path:
    """Check shared locks for a phase-based runner with its own shard ledger.

    The caller must authenticate the campaign identity and each resumable phase
    ledger before writing any new phase or shard.
    """
    repo = Path(repo_root).expanduser().resolve(strict=True)
    registry = load_mission_registry(repo)
    _assert_mission_branch(repo, registry)
    target = _resolve_registered_destination(
        repo, registry, registered_root=registered_root, destination=None
    )
    if not target.is_dir() or target.is_symlink():
        raise ProductionResumeError("continuation requires the exact campaign root")
    manifest = target / "manifest.json"
    if manifest.exists() or manifest.is_symlink():
        raise ProductionResumeError("a finalized campaign may never be continued")
    _validate_production_identity(expected_identity)
    verify_mission_locks(repo, registry)
    revision = _assert_source_clean(repo, exclude=registered_root)
    if revision != expected_identity.source_revision:
        raise ProductionResumeError("campaign generation source has changed")
    return target


def sha256_file(path: Path, *, max_bytes: int | None = None) -> str:
    """Hash one shard without following any writer-controlled metadata."""
    if max_bytes is not None and max_bytes < 1:
        raise ValueError("production shard byte ceiling must be positive")
    try:
        declared_size = Path(path).stat().st_size
    except OSError as exc:
        raise ProductionResumeError(f"unable to stat production shard {path}") from exc
    if max_bytes is not None and declared_size > max_bytes:
        raise ProductionResumeError(
            f"production shard exceeds {max_bytes}-byte ceiling: {path}"
        )
    digest = hashlib.sha256()
    observed_size = 0
    try:
        with Path(path).open("rb") as stream:
            buffer = memoryview(bytearray(min(1024 * 1024, max(1, declared_size))))
            while block_size := stream.readinto(buffer):
                observed_size += block_size
                if max_bytes is not None and observed_size > max_bytes:
                    raise ProductionResumeError(
                        f"production shard exceeds {max_bytes}-byte ceiling: {path}"
                    )
                digest.update(buffer[:block_size])
    except OSError as exc:
        raise ProductionResumeError(f"unable to hash production shard {path}") from exc
    if observed_size != declared_size:
        raise ProductionResumeError(
            f"production shard changed while it was being hashed: {path}"
        )
    return digest.hexdigest()


def _identity_payload(identity: ProductionIdentity) -> dict[str, str]:
    return {
        "source_revision": identity.source_revision,
        "config_digest": identity.config_digest,
        "bank_digest": identity.bank_digest,
        "task_digest": identity.task_digest,
        "campaign_id": identity.campaign_id,
    }


def _validate_production_identity(identity: ProductionIdentity) -> None:
    if _HEX_OBJECT.fullmatch(identity.source_revision) is None:
        raise ProductionResumeError("source_revision must be a full Git revision")
    _validate_campaign_inputs(
        CampaignInputs(
            config_digest=identity.config_digest,
            bank_digest=identity.bank_digest,
            task_digest=identity.task_digest,
            campaign_id=identity.campaign_id,
        )
    )


def _shard_records(
    expected_shards: Mapping[str, str],
) -> tuple[tuple[str, str], ...]:
    records: list[tuple[str, str]] = []
    for shard_id, relative in expected_shards.items():
        if not isinstance(shard_id, str) or not shard_id or len(shard_id) > 256:
            raise ProductionResumeError("shard_id must be 1..256 characters")
        path = _canonical_relative_path(relative, label=f"shard {shard_id!r} path")
        if path == RESUME_LEDGER_NAME:
            raise ProductionResumeError("a shard may not replace the resume ledger")
        records.append((shard_id, path))
    if not records:
        raise ProductionResumeError("resume requires at least one expected shard")
    if len({path for _, path in records}) != len(records):
        raise ProductionResumeError("expected shard paths must be unique")
    return tuple(sorted(records))


def _package_member(root: Path, relative: str, *, label: str) -> Path:
    candidate = root / relative
    _assert_no_symlink_components(root, candidate, label=label)
    resolved = candidate.resolve(strict=False)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ProductionResumeError(f"{label} escapes the package root") from exc
    return candidate


def preflight_resume_generation(
    repo_root: Path,
    *,
    registered_root: str,
    expected_identity: ProductionIdentity,
    expected_shards: Mapping[str, str],
    recoverable_shards: Mapping[str, str] | None = None,
    pending_temp_sha256: str | None = None,
    destination: Path | None = None,
    mission_path: Path | None = None,
) -> ResumeGenerationPlan:
    """Verify an incomplete package and return only its absent shard targets."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=mission_path)
    _assert_mission_branch(repo, registry)
    root = _resolve_registered_destination(
        repo,
        registry,
        registered_root=registered_root,
        destination=destination,
    )
    if not root.is_dir() or root.is_symlink():
        raise ProductionResumeError("resume requires the exact existing package root")
    if (root / "manifest.json").exists() or (root / "manifest.json").is_symlink():
        raise ProductionResumeError("a finalized package may never be resumed")
    ledger_path = root / RESUME_LEDGER_NAME
    if not ledger_path.is_file() or ledger_path.is_symlink():
        raise ProductionResumeError("resume requires a regular resume.json ledger")

    _validate_production_identity(expected_identity)
    if registry.mission_path == repo / FINITE_MISSION_REL:
        raise ProductionResumeError("Finite closeout does not permit retries")
    is_p05a = registry.mission_path == repo / P05A_MISSION_REL
    is_planar_v1 = registry.mission_path == repo / PLANAR_MISSION_REL
    if is_planar_v1 and (recoverable_shards or pending_temp_sha256 is not None):
        raise ProductionResumeError("planar resume requires absent shard targets")
    if is_planar_v1 or is_p05a:
        _assert_planar_admission(
            repo,
            registry,
            registered_root,
            CampaignInputs(
                config_digest=expected_identity.config_digest,
                bank_digest=expected_identity.bank_digest,
                task_digest=expected_identity.task_digest,
                campaign_id=expected_identity.campaign_id,
            ),
            expected_shards=expected_shards,
        )
    declared_shards = _shard_records(expected_shards)
    declared_by_id = dict(declared_shards)
    recovery = {} if recoverable_shards is None else dict(recoverable_shards)
    for shard_id, digest in recovery.items():
        if shard_id not in declared_by_id:
            raise ProductionResumeError(
                "recoverable shard is not in the frozen shard bank"
            )
        _require_digest(digest, label=f"recoverable shard {shard_id!r} sha256")
    payload = _duplicate_safe_json(ledger_path)
    if not isinstance(payload, Mapping):
        raise ProductionResumeError("resume ledger must be one JSON object")
    required_keys = {
        "schema_version",
        "mission_id",
        "registered_root",
        "package_status",
        "identity",
        "expected_shards",
        "completed_shards",
        "pending_shard",
    }
    if is_p05a:
        required_keys.add("p05a")
    if set(payload) != required_keys:
        raise ProductionResumeError("resume ledger field set mismatch")
    if payload.get("schema_version") != (
        P05A_RESUME_SCHEMA if is_p05a else RESUME_SCHEMA
    ):
        raise ProductionResumeError("resume ledger schema mismatch")
    if payload.get("mission_id") != registry.mission_id:
        raise ProductionResumeError("resume ledger mission identity mismatch")
    if payload.get("registered_root") != registered_root:
        raise ProductionResumeError("resume ledger root identity mismatch")
    if payload.get("package_status") != "incomplete":
        raise ProductionResumeError("only an explicitly incomplete package may resume")
    if payload.get("identity") != _identity_payload(expected_identity):
        raise ProductionResumeError("resume source/config/bank/task/campaign mismatch")

    declared_payload = [
        {"shard_id": shard_id, "path": relative}
        for shard_id, relative in declared_shards
    ]
    if payload.get("expected_shards") != declared_payload:
        raise ProductionResumeError("resume expected-shard identity mismatch")
    completed_payload = payload.get("completed_shards")
    if not isinstance(completed_payload, list):
        raise ProductionResumeError("completed_shards must be a list")
    expected_by_id = dict(declared_shards)
    completed: list[VerifiedShard] = []
    completed_ids: set[str] = set()
    for index, item in enumerate(completed_payload):
        if not isinstance(item, Mapping) or set(item) != {"shard_id", "path", "sha256"}:
            raise ProductionResumeError(f"completed_shards[{index}] field mismatch")
        raw_shard_id = item.get("shard_id")
        raw_relative = item.get("path")
        raw_digest = item.get("sha256")
        if not isinstance(raw_shard_id, str) or raw_shard_id in completed_ids:
            raise ProductionResumeError("completed shard ids must be unique strings")
        shard_id = raw_shard_id
        if shard_id not in expected_by_id or raw_relative != expected_by_id[shard_id]:
            raise ProductionResumeError(
                "completed shard is not in the frozen shard bank"
            )
        if not isinstance(raw_digest, str) or _HEX_DIGEST.fullmatch(raw_digest) is None:
            raise ProductionResumeError("completed shard sha256 is invalid")
        digest = raw_digest
        path = _package_member(root, expected_by_id[shard_id], label="completed shard")
        if not path.is_file() or path.is_symlink():
            raise ProductionResumeError(f"completed shard is missing: {shard_id}")
        if sha256_file(path, max_bytes=MAX_PRODUCTION_SHARD_BYTES) != digest:
            raise ProductionResumeError(f"completed shard hash mismatch: {shard_id}")
        completed_ids.add(shard_id)
        completed.append(
            VerifiedShard(
                shard_id=shard_id,
                relative_path=expected_by_id[shard_id],
                path=path,
                sha256=digest,
            )
        )
    pending_payload = payload.get("pending_shard")
    if is_p05a:
        additional = payload["p05a"]
        if not isinstance(additional, Mapping) or "pending_sha256" not in additional:
            raise ProductionResumeError(
                "P05A resume ledger lacks a pending digest field"
            )
        authenticated = additional["pending_sha256"]
        if authenticated is not None:
            _require_digest(authenticated, label="P05A pending publication sha256")
        if (
            authenticated is not None
            and pending_payload is None
            or any(digest != authenticated for digest in recovery.values())
        ):
            raise ProductionResumeError(
                "P05A recovered bytes lack a durable pending hash"
            )
    pending: PendingShard | None = None
    if pending_payload is not None:
        if not isinstance(pending_payload, Mapping) or set(pending_payload) != {
            "shard_id",
            "path",
            "temp_path",
        }:
            raise ProductionResumeError("pending_shard field mismatch")
        pending_id = pending_payload.get("shard_id")
        pending_relative = pending_payload.get("path")
        pending_temp_relative = _canonical_relative_path(
            pending_payload.get("temp_path"), label="pending shard temp_path"
        )
        if (
            not isinstance(pending_id, str)
            or pending_id not in expected_by_id
            or pending_relative != expected_by_id[pending_id]
        ):
            raise ProductionResumeError("pending shard is not in the frozen shard bank")
        if pending_id in completed_ids:
            raise ProductionResumeError("pending shard is already completed")
        if Path(pending_temp_relative).parts[0] != ".v4_pending":
            raise ProductionResumeError(
                "pending shard temp_path must be inside .v4_pending"
            )
        if pending_temp_relative in expected_by_id.values():
            raise ProductionResumeError("pending temp_path aliases an evidence shard")
        pending_path = _package_member(
            root, pending_relative, label="pending shard target"
        )
        pending_temp_path = _package_member(
            root, pending_temp_relative, label="pending shard temp"
        )
        temp_digest: str | None = None
        if pending_temp_path.exists() or pending_temp_path.is_symlink():
            if pending_temp_sha256 is None:
                raise ProductionResumeError(
                    "occupied pending temp requires a stable caller digest"
                )
            _require_digest(pending_temp_sha256, label="pending shard temp sha256")
            if not pending_temp_path.is_file() or pending_temp_path.is_symlink():
                raise ProductionResumeError("pending temp is not a regular file")
            temp_digest = sha256_file(
                pending_temp_path, max_bytes=MAX_PRODUCTION_SHARD_BYTES
            )
            if temp_digest != pending_temp_sha256:
                raise ProductionResumeError(
                    "pending temp hash changed during preflight"
                )
        elif pending_temp_sha256 is not None:
            raise ProductionResumeError("declared pending temp digest is absent")
        pending = PendingShard(
            shard_id=pending_id,
            relative_path=pending_relative,
            path=pending_path,
            temp_relative_path=pending_temp_relative,
            temp_path=pending_temp_path,
            temp_sha256=temp_digest,
        )
    elif pending_temp_sha256 is not None:
        raise ProductionResumeError("pending temp digest requires pending_shard")

    pending_id = None if pending is None else pending.shard_id
    if set(recovery) - ({pending_id} if pending_id is not None else set()):
        raise ProductionResumeError(
            "only the predeclared pending shard may be recovered"
        )
    if completed_ids & set(recovery):
        raise ProductionResumeError("completed shard cannot also require recovery")

    _validate_resume_topology(
        root,
        completed_paths={item.relative_path for item in completed},
        expected_paths=set(expected_by_id.values()),
        pending=pending,
        require_p05a_journal=is_p05a,
    )

    missing: list[ShardTarget] = []
    recovered: list[VerifiedShard] = []
    for shard_id, relative in declared_shards:
        if shard_id in completed_ids:
            continue
        path = _package_member(root, relative, label="missing shard")
        if path.exists() or path.is_symlink():
            if shard_id != pending_id or shard_id not in recovery:
                raise ProductionResumeError(
                    f"unverified bytes occupy missing shard target: {shard_id}"
                )
            if not path.is_file() or path.is_symlink():
                raise ProductionResumeError(
                    f"recoverable shard is not a regular file: {shard_id}"
                )
            digest = sha256_file(path, max_bytes=MAX_PRODUCTION_SHARD_BYTES)
            if digest != recovery[shard_id]:
                raise ProductionResumeError(
                    f"recoverable shard hash changed during preflight: {shard_id}"
                )
            recovered.append(
                VerifiedShard(
                    shard_id=shard_id,
                    relative_path=relative,
                    path=path,
                    sha256=digest,
                )
            )
            continue
        if shard_id in recovery:
            raise ProductionResumeError(
                f"declared recoverable shard is absent: {shard_id}"
            )
        missing.append(
            ShardTarget(shard_id=shard_id, relative_path=relative, path=path)
        )
    if not is_p05a and not missing and not recovered:
        raise ProductionResumeError("package has no missing shards and may not resume")

    locks = verify_mission_locks(repo, registry)
    head = _assert_source_clean(repo, exclude=registered_root)
    if head != expected_identity.source_revision:
        raise ProductionResumeError(
            "current source revision differs from resume identity"
        )
    return ResumeGenerationPlan(
        mission_id=registry.mission_id,
        registered_root=registered_root,
        destination=root,
        identity=expected_identity,
        verified_locks=locks,
        completed_shards=tuple(sorted(completed, key=lambda item: item.shard_id)),
        missing_shards=tuple(missing),
        recovered_shards=tuple(sorted(recovered, key=lambda item: item.shard_id)),
        pending_shard=pending,
    )


def preflight_finalized_duplicate_cleanup(
    repo_root: Path,
    *,
    registered_root: str,
    source_revision: str,
    duplicate_relative_path: str,
    destination: Path | None = None,
    mission_path: Path | None = None,
) -> FinalizedCleanupPlan:
    """Authorize cleanup of the final manifest's interrupted duplicate link."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=mission_path)
    if registry.mission_path in {
        repo / PLANAR_MISSION_REL,
        repo / P05A_MISSION_REL,
        repo / FINITE_MISSION_REL,
    }:
        raise ProductionResumeError("planar runs use append-only resume preflight")
    _assert_mission_branch(repo, registry)
    root = _resolve_registered_destination(
        repo,
        registry,
        registered_root=registered_root,
        destination=destination,
    )
    manifest = root / "manifest.json"
    if not manifest.is_file() or manifest.is_symlink():
        raise ProductionResumeError(
            "finalized cleanup requires a regular manifest.json"
        )
    duplicate_relative = _canonical_relative_path(
        duplicate_relative_path, label="finalized duplicate path"
    )
    duplicate = _package_member(root, duplicate_relative, label="finalized duplicate")
    if not duplicate.is_file() or duplicate.is_symlink():
        raise ProductionResumeError(
            "finalized cleanup requires a regular duplicate file"
        )
    if not os.path.samefile(manifest, duplicate):
        raise ProductionResumeError(
            "finalized cleanup files are not the same hard-linked bytes"
        )
    if _HEX_OBJECT.fullmatch(source_revision) is None:
        raise ProductionResumeError("finalized cleanup source revision is invalid")
    locks = verify_mission_locks(repo, registry)
    head = _assert_source_clean(repo, exclude=registered_root)
    if head != source_revision:
        raise ProductionResumeError(
            "current source revision differs from finalized package identity"
        )
    return FinalizedCleanupPlan(
        destination=root,
        manifest=manifest,
        duplicate=duplicate,
        source_revision=source_revision,
        verified_locks=locks,
    )


def preflight_initialization_recovery(
    repo_root: Path,
    *,
    registered_root: str,
    inputs: CampaignInputs,
    initial_temp_relative_path: str,
    destination: Path | None = None,
    mission_path: Path | None = None,
) -> InitializationRecoveryPlan:
    """Recover an exact root interrupted before ``resume.json`` publication."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=mission_path)
    if registry.mission_path in {
        repo / PLANAR_MISSION_REL,
        repo / P05A_MISSION_REL,
        repo / FINITE_MISSION_REL,
    }:
        raise ProductionResumeError("planar runs use append-only resume preflight")
    _assert_mission_branch(repo, registry)
    root = _resolve_registered_destination(
        repo,
        registry,
        registered_root=registered_root,
        destination=destination,
    )
    if not root.is_dir() or root.is_symlink():
        raise ProductionResumeError(
            "initialization recovery requires the exact existing package root"
        )
    if (root / RESUME_LEDGER_NAME).exists() or (root / RESUME_LEDGER_NAME).is_symlink():
        raise ProductionResumeError("initialization recovery found a resume ledger")
    if (root / "manifest.json").exists() or (root / "manifest.json").is_symlink():
        raise ProductionResumeError("initialization recovery found a final manifest")
    initial_relative = _canonical_relative_path(
        initial_temp_relative_path, label="initial resume temp path"
    )
    if Path(initial_relative).parts[0] != ".v4_pending":
        raise ProductionResumeError("initial resume temp must be inside .v4_pending")
    initial = _package_member(root, initial_relative, label="initial resume temp")
    actual_files, actual_directories = _bounded_tree_members(root)
    allowed_files = {initial_relative}
    allowed_directories = _parent_directories(allowed_files)
    if actual_directories - allowed_directories:
        raise ProductionResumeError(
            "initialization recovery root contains an undeclared directory"
        )
    if actual_files - allowed_files:
        raise ProductionResumeError(
            "initialization recovery root contains undeclared bytes"
        )
    initial_digest: str | None = None
    initial_path: Path | None = None
    if initial.exists() or initial.is_symlink():
        if not initial.is_file() or initial.is_symlink():
            raise ProductionResumeError("initial resume temp is not a regular file")
        initial_path = initial
        initial_digest = sha256_file(initial, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
    locks = verify_mission_locks(repo, registry)
    revision = _assert_source_clean(repo, exclude=registered_root)
    identity = _identity_from_inputs(revision, inputs)
    return InitializationRecoveryPlan(
        mission_id=registry.mission_id,
        registered_root=registered_root,
        destination=root,
        identity=identity,
        verified_locks=locks,
        initial_temp=initial_path,
        initial_temp_sha256=initial_digest,
    )


__all__ = [
    "CampaignInputs",
    "FinalizedCleanupPlan",
    "FreshGenerationPlan",
    "GitLock",
    "InitializationRecoveryPlan",
    "MAX_PRODUCTION_METADATA_BYTES",
    "MAX_PRODUCTION_PACKAGE_ENTRIES",
    "MAX_PRODUCTION_SHARD_BYTES",
    "MISSION_REL",
    "PLANAR_MISSION_REL",
    "PLANAR_RESULT_PARENT",
    "MissionRegistry",
    "MissionRegistryError",
    "PendingShard",
    "ProductionIdentity",
    "ProductionPathError",
    "ProductionResumeError",
    "ProductionSourceError",
    "RESUME_LEDGER_NAME",
    "RESUME_SCHEMA",
    "ResumeGenerationPlan",
    "ShardTarget",
    "V4ProductionGuardError",
    "VerifiedShard",
    "load_mission_registry",
    "preflight_fresh_generation",
    "preflight_finalized_duplicate_cleanup",
    "preflight_resume_generation",
    "preflight_initialization_recovery",
    "sha256_file",
    "verify_mission_locks",
]
