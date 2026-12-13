"""Prospectively frozen V4-406/407 tracking experiment selection."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_2b_artifact import expected_case_ids
from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
    FROZEN_V3_6D_REGISTRY_DIGEST,
    FROZEN_V4_2B_CONFIG_DIGEST,
    FROZEN_V4_2B_FILES_DIGEST,
    FROZEN_V4_2B_SOURCE_REVISION,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_contract import (
    BASE_DT,
    FEEDBACK_GAIN,
    PATH_IDS,
    REFINEMENT_DT,
    TASK_DURATION,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import MODES
from inequality_mechanisms.tracking.cartesian import (
    TrackingPolicy,
    documented_tracking_policies,
)

TRACKING_EXPERIMENT_SCHEMA = "v4.4.velocity.tracking.experiment.v1"
TRACKING_EXPERIMENT_REL = Path("configs/v4/velocity_tracking_experiment_v1.json")
TRACKING_SMOKE_ROOT = Path("results/v4_review/v4_4_velocity_tracking_smoke")
TRACKING_STUDY_ROOT = Path("results/v4_review/v4_4_velocity_tracking_study")
MAX_TRAJECTORY_SHARD_BYTES = 90_000_000
MAX_TRACKING_JSONL_RECORD_BYTES = 16_000_000
MAX_TRACKING_METADATA_BYTES = 5_000_000
MAX_TRACKING_PACKAGE_ENTRIES = 2_000
_HASH_CHUNK_BYTES = 1024 * 1024


def read_bounded_tracking_bytes(
    path: Path,
    *,
    max_bytes: int = MAX_TRACKING_METADATA_BYTES,
    label: str = "tracking metadata",
) -> bytes:
    """Read a regular tracking input with both stat and N+1 byte checks."""
    if max_bytes < 1:
        raise ValueError("tracking file byte ceiling must be positive")
    try:
        if not path.is_file() or path.is_symlink():
            raise V4_4ArtifactError(f"{label} is not a regular file")
        declared_size = path.stat().st_size
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to stat {label}") from exc
    if declared_size > max_bytes:
        raise V4_4ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
    try:
        with path.open("rb") as stream:
            payload = stream.read(max_bytes + 1)
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to read {label}") from exc
    if len(payload) > max_bytes:
        raise V4_4ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
    if len(payload) != declared_size:
        raise V4_4ArtifactError(f"{label} changed while it was being read")
    return payload


def read_bounded_tracking_text(
    path: Path,
    *,
    max_bytes: int = MAX_TRACKING_METADATA_BYTES,
    label: str = "tracking metadata",
) -> str:
    """Decode one bounded regular tracking input as strict UTF-8."""
    try:
        return read_bounded_tracking_bytes(
            path, max_bytes=max_bytes, label=label
        ).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise V4_4ArtifactError(f"{label} is not valid UTF-8") from exc


def bounded_tracking_file_digest(
    path: Path,
    *,
    max_bytes: int,
    label: str,
) -> tuple[str, int]:
    """Hash a regular tracking file while enforcing a frozen byte ceiling."""
    if max_bytes < 1:
        raise ValueError("tracking file byte ceiling must be positive")
    try:
        if not path.is_file() or path.is_symlink():
            raise V4_4ArtifactError(f"{label} is not a regular file")
        declared_size = path.stat().st_size
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to stat {label}") from exc
    if declared_size > max_bytes:
        raise V4_4ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
    digest = hashlib.sha256()
    observed_size = 0
    try:
        with path.open("rb") as stream:
            while chunk := stream.read(_HASH_CHUNK_BYTES):
                observed_size += len(chunk)
                if observed_size > max_bytes:
                    raise V4_4ArtifactError(f"{label} exceeds {max_bytes}-byte ceiling")
                digest.update(chunk)
    except OSError as exc:
        raise V4_4ArtifactError(f"unable to hash {label}") from exc
    if observed_size != declared_size:
        raise V4_4ArtifactError(f"{label} changed while it was being hashed")
    return digest.hexdigest(), observed_size


def _sha256(path: Path) -> str:
    digest, _size = bounded_tracking_file_digest(
        path,
        max_bytes=MAX_TRACKING_METADATA_BYTES,
        label=f"tracking contract {path}",
    )
    return digest


def _grid_indices(value: Any, *, label: str) -> tuple[tuple[int, int], ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise V4_4ArtifactError(f"{label} must be a sequence")
    result: list[tuple[int, int]] = []
    for raw in value:
        if (
            not isinstance(raw, Sequence)
            or isinstance(raw, (str, bytes))
            or len(raw) != 2
            or any(not isinstance(v, int) or isinstance(v, bool) for v in raw)
        ):
            raise V4_4ArtifactError(f"{label} entries must be integer pairs")
        pair = (int(raw[0]), int(raw[1]))
        if any(v < 0 or v > 32 for v in pair):
            raise V4_4ArtifactError(f"{label} entry outside the frozen 33x33 grid")
        result.append(pair)
    if not result or len(set(result)) != len(result):
        raise V4_4ArtifactError(f"{label} must be nonempty and unique")
    return tuple(result)


def _policy_records(value: Any) -> tuple[TrackingPolicy, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise V4_4ArtifactError("tracking policies must be a sequence")
    try:
        policies = tuple(
            TrackingPolicy(
                ik_policy=str(row["ik_policy"]),
                rate_policy=str(row["rate_policy"]),
                damping=(None if row.get("damping") is None else float(row["damping"])),
            )
            for row in value
            if isinstance(row, Mapping)
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_4ArtifactError("invalid tracking policy record") from exc
    expected = documented_tracking_policies()
    if tuple(policy.to_dict() for policy in policies) != tuple(
        policy.to_dict() for policy in expected
    ):
        raise V4_4ArtifactError("tracking policy factorial changed or reordered")
    return policies


def _require_case_ids(value: Any, *, label: str) -> tuple[str, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise V4_4ArtifactError(f"{label} must be a sequence")
    ids = tuple(str(item) for item in value)
    if not ids or len(ids) != len(set(ids)):
        raise V4_4ArtifactError(f"{label} must be nonempty and unique")
    if not set(ids).issubset(expected_case_ids()):
        raise V4_4ArtifactError(f"{label} contains an unknown retained case")
    return ids


def _expected_runs(
    *,
    n_cases: int,
    n_starts: int,
    n_modes: int,
    n_paths: int,
    n_policies: int,
    n_dt: int = 1,
) -> int:
    return (
        n_cases
        * n_starts
        * len(FROZEN_MECHANISM_IDS)
        * n_modes
        * n_paths
        * n_policies
        * n_dt
    )


def load_velocity_tracking_experiment(
    path: Path | None = None,
    *,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """Load and fail closed on the prospective tracking matrix."""
    root = Path(__file__).resolve().parents[4] if repo_root is None else Path(repo_root)
    source = root / TRACKING_EXPERIMENT_REL if path is None else Path(path)
    payload = read_json_text(
        read_bounded_tracking_text(source, label=f"tracking config {source}")
    )
    if not isinstance(payload, dict):
        raise V4_4ArtifactError("tracking experiment config must be an object")
    if payload.get("schema_version") != TRACKING_EXPERIMENT_SCHEMA:
        raise V4_4ArtifactError("tracking experiment schema mismatch")

    contracts = payload.get("contract")
    if not isinstance(contracts, Mapping):
        raise V4_4ArtifactError("tracking contract lock required")
    for prefix in ("base", "conventions"):
        relative = contracts.get(f"{prefix}_path")
        expected_digest = contracts.get(f"{prefix}_sha256")
        if not isinstance(relative, str) or not isinstance(expected_digest, str):
            raise V4_4ArtifactError("tracking contract path/digest lock missing")
        locked_path = root / relative
        if not locked_path.is_file() or _sha256(locked_path) != expected_digest:
            raise V4_4ArtifactError(f"{prefix} tracking contract digest mismatch")

    source_lock = payload.get("source")
    if not isinstance(source_lock, Mapping):
        raise V4_4ArtifactError("tracking source lock required")
    expected_source = {
        "package": "v4_2b_span_controlled_corrective_closeout",
        "source_revision": FROZEN_V4_2B_SOURCE_REVISION,
        "files_digest": FROZEN_V4_2B_FILES_DIGEST,
        "config_digest": FROZEN_V4_2B_CONFIG_DIGEST,
        "registry_digest": FROZEN_V3_6D_REGISTRY_DIGEST,
    }
    if strict_json(source_lock) != strict_json(expected_source):
        raise V4_4ArtifactError("tracking source lock mismatch")

    outputs = payload.get("outputs")
    if not isinstance(outputs, Mapping) or outputs != {
        "smoke": TRACKING_SMOKE_ROOT.as_posix(),
        "study": TRACKING_STUDY_ROOT.as_posix(),
    }:
        raise V4_4ArtifactError("tracking output roots changed")
    common = payload.get("common")
    if not isinstance(common, Mapping):
        raise V4_4ArtifactError("tracking common matrix required")
    if tuple(common.get("mechanisms") or ()) != FROZEN_MECHANISM_IDS:
        raise V4_4ArtifactError("tracking mechanism order mismatch")
    if tuple(common.get("modes") or ()) != MODES:
        raise V4_4ArtifactError("tracking scaling modes mismatch")
    if tuple(common.get("paths") or ()) != PATH_IDS:
        raise V4_4ArtifactError("tracking path order mismatch")
    if float(common.get("base_dt", -1.0)) != BASE_DT:
        raise V4_4ArtifactError("tracking base timestep mismatch")
    if tuple(common.get("refinement_dt") or ()) != REFINEMENT_DT:
        raise V4_4ArtifactError("tracking refinement timesteps mismatch")
    if float(common.get("duration", -1.0)) != TASK_DURATION:
        raise V4_4ArtifactError("tracking duration mismatch")
    if float(common.get("kp", -1.0)) != FEEDBACK_GAIN:
        raise V4_4ArtifactError("tracking feedback gain mismatch")
    policies = _policy_records(common.get("policies"))
    policy_ids = tuple(policy.policy_id for policy in policies)

    smoke = payload.get("smoke")
    study = payload.get("study")
    if not isinstance(smoke, Mapping) or not isinstance(study, Mapping):
        raise V4_4ArtifactError("tracking smoke and study selections required")
    smoke_cases = _require_case_ids(smoke.get("case_ids"), label="smoke.case_ids")
    smoke_grids = _grid_indices(smoke.get("grid_indices"), label="smoke.grid_indices")
    smoke_policy_ids = tuple(str(v) for v in smoke.get("policy_ids") or ())
    if not smoke_policy_ids or not set(smoke_policy_ids).issubset(policy_ids):
        raise V4_4ArtifactError("smoke policy selection is invalid")
    smoke_expected = _expected_runs(
        n_cases=len(smoke_cases),
        n_starts=len(smoke_grids),
        n_modes=len(MODES),
        n_paths=len(PATH_IDS),
        n_policies=len(smoke_policy_ids),
    )
    if int(smoke.get("expected_base_runs", -1)) != smoke_expected:
        raise V4_4ArtifactError("smoke expected run count mismatch")

    study_cases = _require_case_ids(study.get("case_ids"), label="study.case_ids")
    if study_cases != expected_case_ids():
        raise V4_4ArtifactError("full tracking study must preserve all 17 cases")
    study_grids = _grid_indices(study.get("grid_indices"), label="study.grid_indices")
    study_expected = _expected_runs(
        n_cases=len(study_cases),
        n_starts=len(study_grids),
        n_modes=len(MODES),
        n_paths=len(PATH_IDS),
        n_policies=len(policies),
    )
    if int(study.get("expected_base_runs", -1)) != study_expected:
        raise V4_4ArtifactError("study expected run count mismatch")

    refinement = study.get("refinement")
    if not isinstance(refinement, Mapping):
        raise V4_4ArtifactError("tracking refinement selection required")
    refinement_grids = _grid_indices(
        refinement.get("grid_indices"), label="study.refinement.grid_indices"
    )
    refinement_modes = tuple(str(v) for v in refinement.get("modes") or ())
    refinement_paths = tuple(str(v) for v in refinement.get("paths") or ())
    if not refinement_modes or not set(refinement_modes).issubset(MODES):
        raise V4_4ArtifactError("refinement scaling modes invalid")
    if not refinement_paths or not set(refinement_paths).issubset(PATH_IDS):
        raise V4_4ArtifactError("refinement paths invalid")
    if refinement.get("policy_ids") != "all":
        raise V4_4ArtifactError("refinement must retain the full policy factorial")
    refinement_expected = _expected_runs(
        n_cases=len(study_cases),
        n_starts=len(refinement_grids),
        n_modes=len(refinement_modes),
        n_paths=len(refinement_paths),
        n_policies=len(policies),
        n_dt=len(REFINEMENT_DT),
    )
    if int(refinement.get("expected_additional_runs", -1)) != refinement_expected:
        raise V4_4ArtifactError("refinement expected run count mismatch")
    storage = payload.get("storage")
    expected_storage = {
        "trajectory_transport": "gzip_jsonl",
        "trajectory_shard_axes": ["case_id", "mechanism_id"],
        "expected_trajectory_shards": {
            "smoke": len(smoke_cases) * len(FROZEN_MECHANISM_IDS),
            "study": len(study_cases) * len(FROZEN_MECHANISM_IDS),
        },
        "max_jsonl_record_bytes": MAX_TRACKING_JSONL_RECORD_BYTES,
        "max_metadata_bytes": MAX_TRACKING_METADATA_BYTES,
        "max_package_entries": MAX_TRACKING_PACKAGE_ENTRIES,
        "max_trajectory_shard_bytes": MAX_TRAJECTORY_SHARD_BYTES,
        "retain_every_accepted_step": True,
        "retain_failed_attempts": True,
        "strict_finite_json": True,
    }
    if strict_json(storage) != strict_json(expected_storage):
        raise V4_4ArtifactError("tracking storage topology changed")
    canonical_source = root / TRACKING_EXPERIMENT_REL
    canonical = read_json_text(
        read_bounded_tracking_text(
            canonical_source, label="canonical tracking experiment config"
        )
    )
    if strict_json(payload) != strict_json(canonical):
        raise V4_4ArtifactError(
            "tracking experiment must exactly match the committed canonical config"
        )
    return payload


def tracking_experiment_digest(config: Mapping[str, Any]) -> str:
    """Return the canonical prospective-config identity."""
    return hashlib.sha256(strict_json(config, indent=None).encode()).hexdigest()


def tracking_policies(config: Mapping[str, Any]) -> tuple[TrackingPolicy, ...]:
    """Restore the already validated full policy list."""
    return _policy_records(config["common"]["policies"])


__all__ = [
    "MAX_TRAJECTORY_SHARD_BYTES",
    "MAX_TRACKING_JSONL_RECORD_BYTES",
    "MAX_TRACKING_METADATA_BYTES",
    "MAX_TRACKING_PACKAGE_ENTRIES",
    "TRACKING_EXPERIMENT_REL",
    "TRACKING_EXPERIMENT_SCHEMA",
    "TRACKING_SMOKE_ROOT",
    "TRACKING_STUDY_ROOT",
    "bounded_tracking_file_digest",
    "load_velocity_tracking_experiment",
    "read_bounded_tracking_bytes",
    "read_bounded_tracking_text",
    "tracking_experiment_digest",
    "tracking_policies",
]
