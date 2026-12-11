"""Bounded V4.8 replay package and exact registered-campaign dispatch.

The small validation package is deliberately not a replacement for any frozen
campaign.  It evaluates one retained mounted-Q witness through all three V4
arms, records the actual U -> Q -> X geometry, and independently rebuilds the
records before publishing a manifest.  Campaign helpers in this module are
read-only until the existing guarded stage CLI is invoked.
"""

from __future__ import annotations

import hashlib
import importlib.metadata
import math
import os
import platform
import re
import subprocess
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Literal, cast

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.potential_flow import (
    OperatingBranchFlowPlant,
    RetainedFlowSample,
    assert_flow_start_matches,
    load_potential_flow_case_banks,
    resolve_potential_flow_arms,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    flow_case_ids,
    load_potential_flow_experiment,
    potential_flow_experiment_digest,
)
from inequality_mechanisms.transmission_geometry import (
    pullback_covector,
    pushforward_vector,
)

VALIDATION_IDENTITY_SCHEMA = "v4.8.reproducibility_validation_identity.v1"
VALIDATION_RECORD_SCHEMA = "v4.8.reproducibility_uqx_record.v1"
VALIDATION_AUDIT_SCHEMA = "v4.8.reproducibility_validation_audit.v1"
VALIDATION_ENVIRONMENT_SCHEMA = "v4.8.reproducibility_environment.v1"
VALIDATION_MANIFEST_SCHEMA = "v4.8.reproducibility_validation_manifest.v1"

_VALIDATION_PACKAGE_ID = "v4_8_small_deterministic_uqx_validation_v1"
_MISSION_ID = "v4_8_completion_2026_12_08"
_RETAINED_MATCH_ATOL = 1e-9
_ALGEBRA_ATOL = 1e-12
_MAX_METADATA_BYTES = 16 * 1024**2
_MAX_STAGE_MEMBER_BYTES = 100 * 1024**2
_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_HEX_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


class V4_8ReproducibilityError(ValueError):
    """A validation package or registered dispatch failed closed."""


@dataclass(frozen=True, slots=True)
class RegisteredCampaign:
    """One exact existing campaign entry and its guarded CLI arguments."""

    campaign_id: str
    stage_id: str
    registered_root: str | None
    script: str
    resume_args: tuple[str, ...] | None
    verify_args: tuple[str, ...]
    resume_kind: Literal["journal", "population", "none"]


_REGISTERED_CAMPAIGNS: dict[str, RegisteredCampaign] = {
    "v4.4-smoke": RegisteredCampaign(
        "v4.4-smoke",
        "V4.4",
        "results/v4_review/v4_4_velocity_tracking_smoke",
        "scripts/generate_v4_4_velocity_tracking.py",
        ("--scope", "smoke", "--resume"),
        ("--scope", "smoke", "--verify"),
        "journal",
    ),
    "v4.4-study": RegisteredCampaign(
        "v4.4-study",
        "V4.4",
        "results/v4_review/v4_4_velocity_tracking_study",
        "scripts/generate_v4_4_velocity_tracking.py",
        ("--scope", "study", "--resume"),
        ("--scope", "study", "--verify"),
        "journal",
    ),
    "v4.5-smoke": RegisteredCampaign(
        "v4.5-smoke",
        "V4.5",
        "results/v4_review/v4_5_potential_flow_smoke",
        "scripts/generate_v4_5_potential_flow.py",
        ("--scope", "smoke", "--resume"),
        ("--scope", "smoke", "--verify"),
        "journal",
    ),
    "v4.5-study": RegisteredCampaign(
        "v4.5-study",
        "V4.5",
        "results/v4_review/v4_5_potential_flow",
        "scripts/generate_v4_5_potential_flow.py",
        ("--scope", "study", "--resume"),
        ("--scope", "study", "--verify"),
        "journal",
    ),
    "v4.6-smoke": RegisteredCampaign(
        "v4.6-smoke",
        "V4.6",
        "results/v4_review/v4_6_integrated_application_smoke",
        "scripts/generate_v4_6_integrated_application.py",
        ("--scope", "smoke", "--resume"),
        ("--scope", "smoke", "--verify"),
        "journal",
    ),
    "v4.6-study": RegisteredCampaign(
        "v4.6-study",
        "V4.6",
        "results/v4_review/v4_6_integrated_application_study",
        "scripts/generate_v4_6_integrated_application.py",
        ("--scope", "study", "--resume"),
        ("--scope", "study", "--verify"),
        "journal",
    ),
    "v4.7-population": RegisteredCampaign(
        "v4.7-population",
        "V4.7",
        "results/v4_review/v4_7_paired_population_corrective",
        "scripts/generate_v4_7_paired_population.py",
        ("--resume",),
        ("--verify",),
        "population",
    ),
    "v4.8-closeout": RegisteredCampaign(
        "v4.8-closeout",
        "V4.8",
        None,
        "scripts/generate_v4_8_trade_space_closeout.py",
        None,
        ("--verify",),
        "none",
    ),
}


def registered_campaign_ids(*, resumable_only: bool = False) -> tuple[str, ...]:
    """Return the closed selector inventory used by the public driver."""
    return tuple(
        campaign_id
        for campaign_id, spec in _REGISTERED_CAMPAIGNS.items()
        if not resumable_only or spec.resume_args is not None
    )


def _sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _canonical_digest(value: Any) -> str:
    return _sha256_bytes(strict_json(value, indent=None).encode("utf-8"))


def _bounded_bytes(path: Path, *, max_bytes: int, label: str) -> bytes:
    if path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path:
        raise V4_8ReproducibilityError(f"{label} is missing, aliased, or not a file")
    with path.open("rb") as stream:
        payload = stream.read(max_bytes + 1)
    if len(payload) > max_bytes:
        raise V4_8ReproducibilityError(f"{label} exceeds its byte ceiling")
    return payload


def _bounded_json(path: Path, *, label: str) -> dict[str, Any]:
    try:
        value = read_json_text(
            _bounded_bytes(path, max_bytes=_MAX_METADATA_BYTES, label=label).decode(
                "utf-8"
            )
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise V4_8ReproducibilityError(f"{label} is not strict JSON") from exc
    if not isinstance(value, dict):
        raise V4_8ReproducibilityError(f"{label} must be a JSON object")
    return value


def _safe_relative(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or not value:
        raise V4_8ReproducibilityError(f"{label} is not a relative path")
    path = PurePosixPath(value)
    if path.is_absolute() or any(part in {"", ".", ".."} for part in path.parts):
        raise V4_8ReproducibilityError(f"{label} is not a canonical relative path")
    if path.as_posix() != value:
        raise V4_8ReproducibilityError(f"{label} is not a canonical relative path")
    return value


def _hash_bounded_file(path: Path, *, label: str) -> tuple[str, int]:
    if path.is_symlink() or not path.is_file() or path.resolve(strict=True) != path:
        raise V4_8ReproducibilityError(f"{label} is missing, aliased, or not a file")
    digest = hashlib.sha256()
    count = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            count += len(block)
            if count > _MAX_STAGE_MEMBER_BYTES:
                raise V4_8ReproducibilityError(f"{label} exceeds its byte ceiling")
            digest.update(block)
    return digest.hexdigest(), count


def _exact_child(root: Path, relative: str, *, label: str) -> Path:
    path = root.joinpath(*PurePosixPath(_safe_relative(relative, label=label)).parts)
    if path.resolve(strict=True) != path:
        raise V4_8ReproducibilityError(f"{label} aliases another path")
    return path


def _repo(path: Path) -> Path:
    raw = Path(path).expanduser()
    resolved = raw.resolve(strict=True)
    if raw != resolved or raw.is_symlink() or not resolved.is_dir():
        raise V4_8ReproducibilityError("repository root is not a real directory")
    return resolved


def _campaign(campaign_id: str) -> RegisteredCampaign:
    try:
        return _REGISTERED_CAMPAIGNS[campaign_id]
    except KeyError as exc:
        raise V4_8ReproducibilityError(
            f"campaign selector is not registered: {campaign_id!r}"
        ) from exc


def _registered_root(repo: Path, spec: RegisteredCampaign) -> Path:
    if spec.registered_root is None:
        raise V4_8ReproducibilityError(
            f"{spec.campaign_id} has no resumable evidence root"
        )
    root = repo.joinpath(*PurePosixPath(spec.registered_root).parts)
    if root.is_symlink() or not root.is_dir() or root.resolve(strict=True) != root:
        raise V4_8ReproducibilityError(
            f"registered root is absent or aliased: {spec.registered_root}"
        )
    return root


def _validated_journal_rows(
    root: Path, spec: RegisteredCampaign
) -> tuple[list[dict[str, str]], set[str], str | None]:
    ledger = _bounded_json(root / "resume.json", label="production resume journal")
    required = {
        "schema_version",
        "mission_id",
        "registered_root",
        "package_status",
        "identity",
        "expected_shards",
        "completed_shards",
        "pending_shard",
    }
    if (
        set(ledger) != required
        or ledger.get("schema_version") != "v4.production.resume.v2"
        or ledger.get("mission_id") != _MISSION_ID
        or ledger.get("registered_root") != spec.registered_root
        or ledger.get("package_status") != "incomplete"
    ):
        raise V4_8ReproducibilityError("production resume journal identity changed")
    identity = ledger.get("identity")
    if not isinstance(identity, Mapping) or set(identity) != {
        "source_revision",
        "config_digest",
        "bank_digest",
        "task_digest",
        "campaign_id",
    }:
        raise V4_8ReproducibilityError("production resume identity fields changed")
    if (
        not isinstance(identity.get("source_revision"), str)
        or _HEX_REVISION.fullmatch(str(identity["source_revision"])) is None
        or any(
            not isinstance(identity.get(key), str)
            or _HEX_SHA256.fullmatch(str(identity[key])) is None
            for key in ("config_digest", "bank_digest", "task_digest")
        )
        or not isinstance(identity.get("campaign_id"), str)
        or not identity["campaign_id"]
    ):
        raise V4_8ReproducibilityError("production resume identity is invalid")
    expected_raw = ledger.get("expected_shards")
    completed_raw = ledger.get("completed_shards")
    if not isinstance(expected_raw, list) or not isinstance(completed_raw, list):
        raise V4_8ReproducibilityError("production resume shard inventory is invalid")
    expected: list[dict[str, str]] = []
    expected_by_id: dict[str, str] = {}
    expected_paths: set[str] = set()
    for item in expected_raw:
        if not isinstance(item, Mapping) or set(item) != {"shard_id", "path"}:
            raise V4_8ReproducibilityError("expected shard row changed")
        shard_id = item.get("shard_id")
        if not isinstance(shard_id, str) or not shard_id or shard_id in expected_by_id:
            raise V4_8ReproducibilityError("expected shard ID is invalid or duplicated")
        relative = _safe_relative(item.get("path"), label="expected shard path")
        if relative in expected_paths:
            raise V4_8ReproducibilityError("expected shard path is duplicated")
        expected_by_id[shard_id] = relative
        expected_paths.add(relative)
        expected.append({"shard_id": shard_id, "path": relative})
    if not expected:
        raise V4_8ReproducibilityError("expected shard inventory is empty")
    completed: set[str] = set()
    for item in completed_raw:
        if not isinstance(item, Mapping) or set(item) != {
            "shard_id",
            "path",
            "sha256",
        }:
            raise V4_8ReproducibilityError("completed shard row changed")
        shard_id = item.get("shard_id")
        completed_relative = item.get("path")
        digest = item.get("sha256")
        if (
            not isinstance(shard_id, str)
            or shard_id in completed
            or not isinstance(completed_relative, str)
            or expected_by_id.get(shard_id) != completed_relative
            or not isinstance(digest, str)
            or _HEX_SHA256.fullmatch(digest) is None
        ):
            raise V4_8ReproducibilityError("completed shard identity is invalid")
        path = _exact_child(root, completed_relative, label="completed shard path")
        actual, _ = _hash_bounded_file(path, label=f"completed shard {shard_id}")
        if actual != digest:
            raise V4_8ReproducibilityError(
                f"completed shard digest changed: {shard_id}"
            )
        completed.add(shard_id)
    pending = ledger.get("pending_shard")
    pending_id: str | None = None
    if pending is not None:
        if not isinstance(pending, Mapping) or set(pending) != {
            "shard_id",
            "path",
            "temp_path",
        }:
            raise V4_8ReproducibilityError("pending shard row changed")
        shard_id = pending.get("shard_id")
        if (
            not isinstance(shard_id, str)
            or shard_id in completed
            or expected_by_id.get(shard_id) != pending.get("path")
        ):
            raise V4_8ReproducibilityError("pending shard identity is invalid")
        temp_relative = _safe_relative(
            pending.get("temp_path"), label="pending shard temporary path"
        )
        temp = root.joinpath(*PurePosixPath(temp_relative).parts)
        if temp.exists() or temp.is_symlink():
            _hash_bounded_file(temp, label=f"pending shard temporary {shard_id}")
        pending_id = shard_id
    return expected, completed, pending_id


def _iter_journal_remaining_ids(repo: Path, spec: RegisteredCampaign) -> Iterator[str]:
    root = _registered_root(repo, spec)
    if (root / "manifest.json").exists() or (root / "manifest.json").is_symlink():
        raise V4_8ReproducibilityError("completed package cannot be resumed")
    expected, completed, _ = _validated_journal_rows(root, spec)
    for row in expected:
        if row["shard_id"] not in completed:
            yield row["shard_id"]


def _population_phase_roots(root: Path) -> tuple[Path, ...]:
    phases = root / "phases"
    if (
        phases.is_symlink()
        or not phases.is_dir()
        or phases.resolve(strict=True) != phases
    ):
        raise V4_8ReproducibilityError("population phase root is absent or aliased")
    result: list[Path] = []
    for path in sorted(phases.iterdir(), key=lambda item: item.name):
        if path.name.startswith("."):
            continue
        if path.is_symlink() or not path.is_dir() or path.resolve(strict=True) != path:
            raise V4_8ReproducibilityError("population phase directory is aliased")
        result.append(path)
    return tuple(result)


def _validate_population_campaign(root: Path) -> tuple[Path, ...]:
    identity = _bounded_json(
        root / "campaign_identity.json", label="population campaign identity"
    )
    required = {
        "schema_version",
        "source_revision",
        "design",
        "design_digest",
        "environment",
        "geometry_cpu_seconds",
        "ram_capacity_bytes",
    }
    source_revision = identity.get("source_revision")
    design = identity.get("design")
    if (
        set(identity) != required
        or identity.get("schema_version") != "v4.7.population_campaign_identity.v1"
        or not isinstance(source_revision, str)
        or _HEX_REVISION.fullmatch(source_revision) is None
        or not isinstance(design, Mapping)
        or design.get("campaign_id") != "v4.7_paired_population_v1"
        or not isinstance(identity.get("design_digest"), str)
        or _HEX_SHA256.fullmatch(str(identity["design_digest"])) is None
    ):
        raise V4_8ReproducibilityError("population campaign identity changed")
    if (root / "manifest.json").exists() or (root / "manifest.json").is_symlink():
        raise V4_8ReproducibilityError("completed population campaign cannot resume")
    return _population_phase_roots(root)


def _verify_incomplete_population_phase_files(phase: Path) -> None:
    """Hash the durable matrix ledger's finalized pair prefix without decoding it."""
    identity = _bounded_json(
        phase / "phase_identity.json", label="population phase identity"
    )
    ledger = _bounded_json(phase / "phase_ledger.json", label="population phase ledger")
    pairs = identity.get("pairs")
    completed = ledger.get("completed_pairs")
    if not isinstance(pairs, list) or not isinstance(completed, list):
        raise V4_8ReproducibilityError("population phase pair inventory changed")
    pair_ids: list[str] = []
    pair_sizes: dict[str, int] = {}
    for descriptor in pairs:
        if not isinstance(descriptor, Mapping):
            raise V4_8ReproducibilityError("population pair descriptor changed")
        pair_id = descriptor.get("pair_id")
        n_cells = descriptor.get("n_cells")
        if (
            not isinstance(pair_id, str)
            or not pair_id
            or pair_id in pair_sizes
            or type(n_cells) is not int
            or n_cells <= 0
        ):
            raise V4_8ReproducibilityError("population pair descriptor is invalid")
        pair_ids.append(pair_id)
        pair_sizes[pair_id] = n_cells
    completed_ids: list[str] = []
    required = {
        "pair_id",
        "path",
        "sha256",
        "byte_count",
        "n_cells",
        "n_attempts",
        "scientific_digest",
        "resources_by_column",
    }
    for record in completed:
        if not isinstance(record, Mapping) or set(record) != required:
            raise V4_8ReproducibilityError("completed population pair row changed")
        pair_id = record.get("pair_id")
        relative = record.get("path")
        digest = record.get("sha256")
        if (
            not isinstance(pair_id, str)
            or pair_id in completed_ids
            or relative != f"pairs/{pair_id}.zip"
            or pair_sizes.get(pair_id) != record.get("n_cells")
            or not isinstance(digest, str)
            or _HEX_SHA256.fullmatch(digest) is None
            or type(record.get("byte_count")) is not int
            or int(record["byte_count"]) < 0
        ):
            raise V4_8ReproducibilityError("completed population pair identity changed")
        path = _exact_child(
            phase,
            _safe_relative(relative, label="population pair path"),
            label="population pair path",
        )
        actual_digest, actual_bytes = _hash_bounded_file(
            path, label=f"completed population pair {pair_id}"
        )
        if actual_digest != digest or actual_bytes != record["byte_count"]:
            raise V4_8ReproducibilityError(
                f"completed population pair bytes changed: {pair_id}"
            )
        completed_ids.append(pair_id)
    if completed_ids != pair_ids[: len(completed_ids)]:
        raise V4_8ReproducibilityError(
            "completed population pairs are not an exact matrix prefix"
        )


def _iter_population_remaining_ids(
    repo: Path, spec: RegisteredCampaign
) -> Iterator[str]:
    from inequality_mechanisms.experiments.v4.population_phase_artifact import (
        iter_remaining_population_cell_ids,
    )

    root = _registered_root(repo, spec)
    phases = _validate_population_campaign(root)
    incomplete: list[Path] = []
    for phase in phases:
        manifest = phase / "phase_manifest.json"
        ledger = phase / "phase_ledger.json"
        if manifest.exists() or manifest.is_symlink():
            if manifest.is_symlink() or not manifest.is_file():
                raise V4_8ReproducibilityError("population phase manifest is invalid")
            continue
        if ledger.is_symlink() or not ledger.is_file():
            raise V4_8ReproducibilityError("population phase lacks ledger or manifest")
        incomplete.append(phase)
    if len(incomplete) > 1:
        raise V4_8ReproducibilityError(
            "population campaign has multiple incomplete active phases"
        )
    if incomplete:
        _verify_incomplete_population_phase_files(incomplete[0])
        for cell_id in iter_remaining_population_cell_ids(incomplete[0]):
            yield f"{incomplete[0].name}::{cell_id}"


def iter_registered_remaining_ids(repo_root: Path, campaign_id: str) -> Iterator[str]:
    """Yield exact durable remaining identities without changing the package."""
    repo = _repo(repo_root)
    spec = _campaign(campaign_id)
    if spec.resume_kind == "journal":
        yield from _iter_journal_remaining_ids(repo, spec)
        return
    if spec.resume_kind == "population":
        yield from _iter_population_remaining_ids(repo, spec)
        return
    raise V4_8ReproducibilityError(f"{campaign_id} is not resumable")


def inspect_registered_resume(repo_root: Path, campaign_id: str) -> dict[str, Any]:
    """Authenticate an incomplete package and summarize its exact remainder."""
    repo = _repo(repo_root)
    spec = _campaign(campaign_id)
    if spec.resume_args is None:
        raise V4_8ReproducibilityError(f"{campaign_id} is not resumable")
    digest = hashlib.sha256()
    count = 0
    preview: list[str] = []
    tail: list[str] = []
    for remaining_id in iter_registered_remaining_ids(repo, campaign_id):
        digest.update(remaining_id.encode("utf-8"))
        digest.update(b"\n")
        count += 1
        if len(preview) < 8:
            preview.append(remaining_id)
        tail.append(remaining_id)
        if len(tail) > 8:
            tail.pop(0)
    if spec.resume_kind == "journal" and count == 0:
        raise V4_8ReproducibilityError(
            "incomplete package declares no remaining shards"
        )
    return {
        "schema_version": "v4.8.registered_resume_inspection.v1",
        "campaign_id": campaign_id,
        "stage_id": spec.stage_id,
        "registered_root": spec.registered_root,
        "resume_kind": spec.resume_kind,
        "n_remaining": count,
        "remaining_ids_sha256": digest.hexdigest(),
        "first_remaining_ids": preview,
        "last_remaining_ids": tail,
        "exact_remaining_iterator": (
            "iter_registered_remaining_ids(repo_root, campaign_id)"
        ),
        "status": (
            "incomplete_active_work" if count else "initialized_no_active_phase"
        ),
    }


def _script_path(repo: Path, spec: RegisteredCampaign) -> Path:
    script = repo.joinpath(*PurePosixPath(spec.script).parts)
    if (
        script.is_symlink()
        or not script.is_file()
        or script.resolve(strict=True) != script
    ):
        raise V4_8ReproducibilityError(
            f"registered CLI is missing or aliased: {spec.script}"
        )
    return script


def registered_resume_command(repo_root: Path, campaign_id: str) -> tuple[str, ...]:
    """Return the only allowed resume command after read-only authentication."""
    repo = _repo(repo_root)
    spec = _campaign(campaign_id)
    if spec.resume_args is None:
        raise V4_8ReproducibilityError(f"{campaign_id} is not resumable")
    inspect_registered_resume(repo, campaign_id)
    return (sys.executable, str(_script_path(repo, spec)), *spec.resume_args)


def registered_verify_command(repo_root: Path, campaign_id: str) -> tuple[str, ...]:
    """Return one explicit read-only stage verification command."""
    repo = _repo(repo_root)
    spec = _campaign(campaign_id)
    if spec.registered_root is not None:
        root = _registered_root(repo, spec)
        manifest = root / "manifest.json"
        _bounded_json(manifest, label="completed package manifest")
    return (sys.executable, str(_script_path(repo, spec)), *spec.verify_args)


def _fresh_disjoint_output(repo_root: Path, output: Path) -> Path:
    repo = _repo(repo_root)
    raw = Path(output).expanduser()
    if not raw.is_absolute() or raw.name in {"", ".", ".."}:
        raise V4_8ReproducibilityError("output must be an absolute fresh root")
    parent = raw.parent.resolve(strict=True)
    if raw.parent != parent:
        raise V4_8ReproducibilityError("output parent may not use a symlink alias")
    resolved = parent / raw.name
    if resolved.exists() or resolved.is_symlink():
        raise V4_8ReproducibilityError("output root is already occupied")
    if resolved == repo or repo in resolved.parents or resolved in repo.parents:
        raise V4_8ReproducibilityError(
            "output root must be disjoint from the repository"
        )
    return resolved


def registered_render_command(repo_root: Path, output: Path) -> tuple[str, ...]:
    """Build the approved retained-row closeout render command."""
    repo = _repo(repo_root)
    destination = _fresh_disjoint_output(repo, output)
    spec = _campaign("v4.8-closeout")
    return (
        sys.executable,
        str(_script_path(repo, spec)),
        "--render-retained",
        "--output",
        str(destination),
    )


def _run_exact(repo_root: Path, command: Sequence[str]) -> int:
    repo = _repo(repo_root)
    result = subprocess.run(tuple(command), cwd=repo, check=False)  # noqa: S603
    return int(result.returncode)


def dispatch_registered_resume(repo_root: Path, campaign_id: str) -> int:
    """Authenticate and invoke only one selected existing guarded resume CLI."""
    return _run_exact(repo_root, registered_resume_command(repo_root, campaign_id))


def dispatch_registered_verification(repo_root: Path, campaign_id: str) -> int:
    """Invoke only one selected existing independent evidence verifier."""
    return _run_exact(repo_root, registered_verify_command(repo_root, campaign_id))


def dispatch_registered_render(repo_root: Path, output: Path) -> int:
    """Invoke only the approved retained-row renderer after output preflight."""
    return _run_exact(repo_root, registered_render_command(repo_root, output))


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ("git", *args),
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
        timeout=15.0,
    )
    if result.returncode != 0:
        raise V4_8ReproducibilityError(
            f"git {' '.join(args)} failed: {result.stderr.strip()}"
        )
    return result.stdout


def _source_state(repo: Path) -> dict[str, Any]:
    revision = _git(repo, "rev-parse", "HEAD").strip()
    if _HEX_REVISION.fullmatch(revision) is None:
        raise V4_8ReproducibilityError("source revision is not a Git object")
    status = _git(repo, "status", "--porcelain=v1", "--untracked-files=all")
    return {
        "source_revision": revision,
        "source_tree_clean": status == "",
        "source_status_sha256": _sha256_bytes(status.encode("utf-8")),
    }


def _finite_list(values: Any, *, label: str) -> list[float]:
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 1 or not np.all(np.isfinite(array)):
        raise V4_8ReproducibilityError(f"{label} is not a finite vector")
    return [float(value) for value in array]


def _max_abs(values: Any) -> float:
    array = np.asarray(values, dtype=np.float64)
    if not np.all(np.isfinite(array)):
        raise V4_8ReproducibilityError("validation residual is nonfinite")
    return float(np.max(np.abs(array))) if array.size else 0.0


def _selection(
    repo: Path,
) -> tuple[dict[str, Any], RetainedFlowSample, Mapping[str, Any]]:
    config = load_potential_flow_experiment(repo_root=repo)
    case_id = flow_case_ids(config, "smoke")[0]
    common = config["common"]
    target_raw = common["target_grid_index"]
    target = (int(target_raw[0]), int(target_raw[1]))
    bank = load_potential_flow_case_banks(
        (case_id,),
        field_grid_indices=(target,),
        trajectory_start_indices=(target,),
        target_grid_index=target,
        verify_source=True,
    )[0]
    live = resolve_potential_flow_arms((case_id,))[case_id]
    return config, bank.target, live


def _validation_identity(
    repo: Path,
) -> tuple[dict[str, Any], RetainedFlowSample, Mapping[str, Any]]:
    config, sample, live = _selection(repo)
    source_state = _source_state(repo)
    body = {
        "schema_version": VALIDATION_IDENTITY_SCHEMA,
        "package_id": _VALIDATION_PACKAGE_ID,
        "selection_policy": (
            "first prospectively frozen V4.5 smoke case at its exact declared target"
        ),
        "case_id": sample.case_id,
        "q_sample_id": sample.q_sample_id,
        "grid_index": list(sample.grid_index),
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "experiment_digest": potential_flow_experiment_digest(config),
        "retained_source": dict(config["source"]),
        "retained_sample": sample.to_dict(),
        "probe_contract": {
            "tangent_u": [0.125, -0.2],
            "covector_x": [0.75, -0.5],
            "retained_match_atol": _RETAINED_MATCH_ATOL,
            "algebra_atol": _ALGEBRA_ATOL,
        },
        "bounded_scope": {
            "n_cases": 1,
            "n_q_samples": 1,
            "n_mechanisms": len(FROZEN_MECHANISM_IDS),
            "performs_time_integration": False,
            "performs_planning": False,
            "full_campaign_substitute": False,
        },
        **source_state,
    }
    return {**body, "sha256": _canonical_digest(body)}, sample, live


def _record_for_arm(
    sample: RetainedFlowSample, mechanism_id: str, live_arm: Any
) -> dict[str, Any]:
    retained = sample.arms[mechanism_id]
    plant = OperatingBranchFlowPlant(live_arm.robot)
    assert_flow_start_matches(plant, retained)
    snapshot = plant.snapshot_at_q(sample.shared_q)
    j_g = np.asarray(snapshot.j_u_to_q, dtype=np.float64)
    j_f = np.asarray(snapshot.j_q_to_x, dtype=np.float64)
    j_xu = np.asarray(snapshot.j_u_to_x, dtype=np.float64)
    tangent_u = np.asarray((0.125, -0.2), dtype=np.float64)
    covector_x = np.asarray((0.75, -0.5), dtype=np.float64)
    tangent_q = pushforward_vector(j_g, tangent_u)
    tangent_x_via_q = pushforward_vector(j_f, tangent_q)
    tangent_x_direct = pushforward_vector(j_xu, tangent_u)
    covector_q = pullback_covector(j_f, covector_x)
    covector_u_via_q = pullback_covector(j_g, covector_q)
    covector_u_direct = pullback_covector(j_xu, covector_x)
    residuals = {
        "retained_u_max_abs": _max_abs(
            np.asarray(snapshot.u) - np.asarray(retained.snapshot.u)
        ),
        "retained_q_max_abs": _max_abs(
            np.asarray(snapshot.q) - np.asarray(retained.snapshot.q)
        ),
        "retained_x_max_abs": _max_abs(
            np.asarray(snapshot.x) - np.asarray(retained.snapshot.x)
        ),
        "jacobian_composition_max_abs": _max_abs(j_xu - j_f @ j_g),
        "tangent_composition_max_abs": _max_abs(tangent_x_direct - tangent_x_via_q),
        "covector_composition_max_abs": _max_abs(covector_u_direct - covector_u_via_q),
        "virtual_power_abs": abs(
            float(covector_x @ tangent_x_direct) - float(covector_u_direct @ tangent_u)
        ),
    }
    return {
        "schema_version": VALIDATION_RECORD_SCHEMA,
        "record_id": f"{sample.q_sample_id}::{mechanism_id}",
        "case_id": sample.case_id,
        "q_sample_id": sample.q_sample_id,
        "grid_index": list(sample.grid_index),
        "mechanism_id": mechanism_id,
        "retained_source_identity": {
            "source_relpath": retained.source.identity.source_relpath,
            "source_revision": retained.source.identity.source_revision,
            "config_digest": retained.source.identity.config_digest,
        },
        "retained_snapshot": retained.snapshot.to_dict(),
        "replayed_snapshot": snapshot.to_dict(),
        "tangent_probe": {
            "u": _finite_list(tangent_u, label="tangent U"),
            "q": _finite_list(tangent_q, label="tangent Q"),
            "x_via_q": _finite_list(tangent_x_via_q, label="tangent X via Q"),
            "x_direct": _finite_list(tangent_x_direct, label="tangent X direct"),
        },
        "covector_probe": {
            "x": _finite_list(covector_x, label="X covector"),
            "q": _finite_list(covector_q, label="Q covector"),
            "u_via_q": _finite_list(covector_u_via_q, label="U covector via Q"),
            "u_direct": _finite_list(covector_u_direct, label="U covector direct"),
        },
        "residuals": residuals,
    }


def build_small_uqx_validation(
    repo_root: Path,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Evaluate the real bounded three-arm mounted-coordinate validation."""
    repo = _repo(repo_root)
    identity, sample, live = _validation_identity(repo)
    records = [
        _record_for_arm(sample, mechanism_id, live[mechanism_id])
        for mechanism_id in FROZEN_MECHANISM_IDS
    ]
    return identity, records


def _validation_audit(
    identity: Mapping[str, Any], records: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    if len(records) != len(FROZEN_MECHANISM_IDS):
        raise V4_8ReproducibilityError("validation record count changed")
    expected_ids = [
        f"{identity['q_sample_id']}::{mechanism_id}"
        for mechanism_id in FROZEN_MECHANISM_IDS
    ]
    if [record.get("record_id") for record in records] != expected_ids:
        raise V4_8ReproducibilityError("validation record order changed")
    maxima = {
        key: max(
            float(cast(Mapping[str, Any], row["residuals"])[key]) for row in records
        )
        for key in (
            "retained_u_max_abs",
            "retained_q_max_abs",
            "retained_x_max_abs",
            "jacobian_composition_max_abs",
            "tangent_composition_max_abs",
            "covector_composition_max_abs",
            "virtual_power_abs",
        )
    }
    if any(not math.isfinite(value) or value < 0.0 for value in maxima.values()):
        raise V4_8ReproducibilityError("validation residual summary is invalid")
    if any(
        maxima[key] > _RETAINED_MATCH_ATOL
        for key in (
            "retained_u_max_abs",
            "retained_q_max_abs",
            "retained_x_max_abs",
        )
    ):
        raise V4_8ReproducibilityError("live replay differs from retained U/Q/X")
    if any(
        maxima[key] > _ALGEBRA_ATOL
        for key in (
            "jacobian_composition_max_abs",
            "tangent_composition_max_abs",
            "covector_composition_max_abs",
            "virtual_power_abs",
        )
    ):
        raise V4_8ReproducibilityError("U/Q/X differential identity failed")
    body = {
        "schema_version": VALIDATION_AUDIT_SCHEMA,
        "status": "passed",
        "identity_sha256": identity["sha256"],
        "n_records": len(records),
        "record_ids": expected_ids,
        "records_sha256": _canonical_digest(list(records)),
        "max_residuals": maxima,
        "thresholds": {
            "retained_match_atol": _RETAINED_MATCH_ATOL,
            "algebra_atol": _ALGEBRA_ATOL,
        },
        "full_campaign_claim": False,
    }
    return {**body, "sha256": _canonical_digest(body)}


def _environment() -> dict[str, Any]:
    packages: dict[str, str | None] = {}
    for name in ("numpy", "scipy"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    return {
        "schema_version": VALIDATION_ENVIRONMENT_SCHEMA,
        "python": sys.version,
        "python_implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "packages": packages,
        "optional_capabilities": {
            "ompl": "not_requested_by_bounded_validation",
            "matplotlib": "not_requested_by_bounded_validation",
        },
    }


def _exclusive_write(path: Path, payload: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    descriptor = os.open(path, flags, 0o644)
    try:
        with os.fdopen(descriptor, "wb", closefd=True) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            os.close(descriptor)
        except OSError:
            pass
        raise


def _json_bytes(value: Any) -> bytes:
    return (strict_json(value) + "\n").encode("utf-8")


def _manifest_inventory(root: Path, relatives: Sequence[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for relative in relatives:
        digest, byte_count = _hash_bounded_file(
            _exact_child(root, relative, label="validation member"),
            label=f"validation member {relative}",
        )
        rows.append({"path": relative, "sha256": digest, "byte_count": byte_count})
    return rows


def generate_small_uqx_validation_package(
    repo_root: Path, output: Path
) -> dict[str, Any]:
    """Write and immediately replay-audit one fresh disjoint package."""
    repo = _repo(repo_root)
    destination = _fresh_disjoint_output(repo, output)
    identity, records = build_small_uqx_validation(repo)
    audit = _validation_audit(identity, records)
    environment = _environment()
    destination.mkdir(mode=0o755)
    members = {
        "identity.json": identity,
        "records.json": records,
        "audit.json": audit,
        "environment.json": environment,
    }
    for relative, payload in members.items():
        _exclusive_write(destination / relative, _json_bytes(payload))
    inventory = _manifest_inventory(destination, tuple(members))
    scientific_digest = _canonical_digest(
        {
            "identity_sha256": identity["sha256"],
            "records_sha256": audit["records_sha256"],
            "audit_sha256": audit["sha256"],
        }
    )
    body = {
        "schema_version": VALIDATION_MANIFEST_SCHEMA,
        "package_id": _VALIDATION_PACKAGE_ID,
        "package_status": "complete",
        "bounded_validation_only": True,
        "n_files": len(inventory),
        "files": inventory,
        "files_digest": _canonical_digest(inventory),
        "scientific_digest": scientific_digest,
    }
    manifest = {**body, "sha256": _canonical_digest(body)}
    _exclusive_write(destination / "manifest.json", _json_bytes(manifest))
    result = verify_small_uqx_validation_package(repo, destination)
    return {"root": str(destination), **result}


def _load_validation_members(
    root: Path,
) -> tuple[dict[str, Any], list[Any], dict[str, Any], dict[str, Any]]:
    identity = _bounded_json(root / "identity.json", label="validation identity")
    records_value = read_json_text(
        _bounded_bytes(
            root / "records.json",
            max_bytes=_MAX_METADATA_BYTES,
            label="validation records",
        ).decode("utf-8")
    )
    if not isinstance(records_value, list):
        raise V4_8ReproducibilityError("validation records must be a JSON array")
    audit = _bounded_json(root / "audit.json", label="validation audit")
    environment = _bounded_json(
        root / "environment.json", label="validation environment"
    )
    return identity, records_value, audit, environment


def verify_small_uqx_validation_package(
    repo_root: Path, package_root: Path
) -> dict[str, Any]:
    """Read-only verify all bytes and independently rebuild every U/Q/X row."""
    repo = _repo(repo_root)
    raw_root = Path(package_root).expanduser()
    root = raw_root.resolve(strict=True)
    if (
        raw_root != root
        or raw_root.is_symlink()
        or not root.is_dir()
        or root == repo
        or repo in root.parents
    ):
        raise V4_8ReproducibilityError("validation package root is invalid")
    manifest = _bounded_json(root / "manifest.json", label="validation manifest")
    expected_manifest_fields = {
        "schema_version",
        "package_id",
        "package_status",
        "bounded_validation_only",
        "n_files",
        "files",
        "files_digest",
        "scientific_digest",
        "sha256",
    }
    if (
        set(manifest) != expected_manifest_fields
        or manifest.get("schema_version") != VALIDATION_MANIFEST_SCHEMA
        or manifest.get("package_id") != _VALIDATION_PACKAGE_ID
        or manifest.get("package_status") != "complete"
        or manifest.get("bounded_validation_only") is not True
    ):
        raise V4_8ReproducibilityError("validation manifest schema changed")
    files = manifest.get("files")
    if not isinstance(files, list) or manifest.get("n_files") != len(files):
        raise V4_8ReproducibilityError("validation manifest inventory is invalid")
    expected_paths = [
        "identity.json",
        "records.json",
        "audit.json",
        "environment.json",
    ]
    listed_paths = [
        item.get("path") if isinstance(item, Mapping) else None for item in files
    ]
    if listed_paths != expected_paths:
        raise V4_8ReproducibilityError("validation manifest path order changed")
    for item in files:
        if not isinstance(item, Mapping) or set(item) != {
            "path",
            "sha256",
            "byte_count",
        }:
            raise V4_8ReproducibilityError("validation inventory row changed")
        relative = _safe_relative(item.get("path"), label="validation file path")
        actual_digest, byte_count = _hash_bounded_file(
            _exact_child(root, relative, label="validation file path"),
            label=f"validation file {relative}",
        )
        if actual_digest != item.get("sha256") or byte_count != item.get("byte_count"):
            raise V4_8ReproducibilityError(f"validation member changed: {relative}")
    if manifest.get("files_digest") != _canonical_digest(files):
        raise V4_8ReproducibilityError("validation inventory digest changed")
    body = {key: value for key, value in manifest.items() if key != "sha256"}
    if manifest.get("sha256") != _canonical_digest(body):
        raise V4_8ReproducibilityError("validation manifest digest changed")

    identity, records_raw, audit, _environment_payload = _load_validation_members(root)
    source = _source_state(repo)
    if any(identity.get(key) != value for key, value in source.items()):
        raise V4_8ReproducibilityError(
            "validation source revision or disclosed working tree changed"
        )
    expected_identity, expected_records = build_small_uqx_validation(repo)
    if strict_json(identity, indent=None) != strict_json(
        expected_identity, indent=None
    ):
        raise V4_8ReproducibilityError("validation identity replay changed")
    if strict_json(records_raw, indent=None) != strict_json(
        expected_records, indent=None
    ):
        raise V4_8ReproducibilityError("validation U/Q/X replay changed")
    expected_audit = _validation_audit(expected_identity, expected_records)
    if strict_json(audit, indent=None) != strict_json(expected_audit, indent=None):
        raise V4_8ReproducibilityError("validation audit replay changed")
    scientific_digest = _canonical_digest(
        {
            "identity_sha256": expected_identity["sha256"],
            "records_sha256": expected_audit["records_sha256"],
            "audit_sha256": expected_audit["sha256"],
        }
    )
    if manifest.get("scientific_digest") != scientific_digest:
        raise V4_8ReproducibilityError("validation scientific digest changed")
    actual_names = sorted(path.name for path in root.iterdir())
    if actual_names != sorted((*expected_paths, "manifest.json")):
        raise V4_8ReproducibilityError("validation package has unregistered members")
    return {
        "schema_version": "v4.8.reproducibility_validation_verification.v1",
        "status": "passed",
        "n_records": len(expected_records),
        "record_ids": [record["record_id"] for record in expected_records],
        "files_digest": manifest["files_digest"],
        "scientific_digest": scientific_digest,
        "bounded_validation_only": True,
    }


__all__ = [
    "RegisteredCampaign",
    "V4_8ReproducibilityError",
    "build_small_uqx_validation",
    "dispatch_registered_render",
    "dispatch_registered_resume",
    "dispatch_registered_verification",
    "generate_small_uqx_validation_package",
    "inspect_registered_resume",
    "iter_registered_remaining_ids",
    "registered_campaign_ids",
    "registered_render_command",
    "registered_resume_command",
    "registered_verify_command",
    "verify_small_uqx_validation_package",
]
