"""Independent read-only verifier for retained V4-406/407 tracking packages."""

from __future__ import annotations

import gzip
import math
import os
import subprocess
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    V4_4VerificationUnresolved,
    inventory_digest,
    read_json_text,
    sha256,
    strict_json,
)
from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    RESUME_SCHEMA,
    load_mission_registry,
)
from inequality_mechanisms.experiments.v4.velocity_tracking import (
    _resolved_arms,
    iter_tracking_run_specs,
    load_tracking_starts,
    tracking_selection_record,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    MAX_TRACKING_JSONL_RECORD_BYTES,
    MAX_TRACKING_METADATA_BYTES,
    MAX_TRACKING_PACKAGE_ENTRIES,
    MAX_TRAJECTORY_SHARD_BYTES,
    TRACKING_SMOKE_ROOT,
    TRACKING_STUDY_ROOT,
    bounded_tracking_file_digest,
    load_velocity_tracking_experiment,
    read_bounded_tracking_text,
    tracking_experiment_digest,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_contract import (
    FAILURE_CODES,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    load_effective_tracking_contract,
    tracking_reference_at,
)
from inequality_mechanisms.metrics.velocity import (
    NEAR_SINGULAR_CONDITION,
    differential_ik_from_snapshot,
)
from inequality_mechanisms.tracking.cartesian import (
    TRACKING_RESULT_SCHEMA,
    TRACKING_STEP_SCHEMA,
    OperatingBranchTrackingPlant,
    TrackingBoundaryExit,
    TrackingRunSpec,
)
from inequality_mechanisms.transmission_geometry.differential import RankReport
from inequality_mechanisms.transmission_geometry.errors import (
    DifferentialSingularityError,
)

TRACKING_MANIFEST_SCHEMA = "v4.4.velocity.tracking.manifest.v1"
TRACKING_PACKAGE_SCHEMA = "v4.4.velocity.tracking.package.v1"
TRACKING_TASK_BANK_SCHEMA = "v4.4.velocity.tracking.task_bank.v1"
TRACKING_AGGREGATE_SCHEMA = "v4.4.velocity.tracking.aggregate.v1"
TRACKING_VALIDATION_SCHEMA = "v4.4.velocity.tracking.validation.v1"
TRACKING_REFINEMENT_REPORT_SCHEMA = "v4.4.velocity.tracking.refinement_report.v1"
_FINAL_SHARD_ID = "final::manifest"
_ATOL = 1e-9
_RTOL = 1e-9
# Diagnostic roundoff allowance scaled by the matrix's largest singular value.
# The inherited rank tolerance and physical status thresholds are independent.
_SVD_ROUNDOFF_FACTOR = 8.0
_REPO_ROOT = Path(__file__).resolve().parents[3]
_RESULT_FAILURE_CODES = set(FAILURE_CODES) - {
    "rate_infeasible_report_only",
    "refinement_diverged",
}
_RESULT_FIELDS = {
    "schema_version",
    "run_id",
    "mechanism_id",
    "scaling_mode",
    "path_id",
    "scale_anchor_mechanism",
    "reference_isotropic_speed",
    "reference_speed",
    "path_length",
    "circle_radius",
    "start_identity",
    "start_u",
    "start_x",
    "isotropic_speeds",
    "policy",
    "dt",
    "duration",
    "kp",
    "initial_actuator_rate",
    "failure_code",
    "failure_message",
    "terminal_event",
    "final_t",
    "final_u",
    "final_q",
    "final_x",
    "final_x_ref",
    "completed_steps",
    "attempted_steps",
    "metrics",
    "diagnostic_counts",
    "steps",
}
_STEP_FIELDS = {
    "schema_version",
    "index",
    "t",
    "u",
    "q",
    "x",
    "x_ref",
    "v_ff",
    "tracking_error",
    "requested_velocity",
    "requested_rates",
    "commanded_rates",
    "requested_achieved_velocity",
    "achieved_velocity",
    "requested_residual",
    "residual",
    "requested_residual_norm",
    "residual_norm",
    "requested_peak_utilization",
    "commanded_peak_utilization",
    "requested_feasible",
    "commanded_feasible",
    "applied_scale",
    "command_delta_norm",
    "diagnostic_codes",
    "physical_status",
    "solver_status",
    "command_status",
    "j_g",
    "j_f",
    "j_xu",
    "rank_reports",
}
_MANIFEST_FIELDS = {
    "schema_version",
    "package_schema_version",
    "package",
    "scope",
    "mission_id",
    "registered_root",
    "source_git_revision",
    "source_git_dirty",
    "production_identity",
    "config_digest",
    "source_bank_digest",
    "task_bank_digest",
    "case_ids",
    "n_cases",
    "n_runs",
    "n_typed_terminal_outcomes",
    "retained_step_records",
    "resume_ledger_status",
    "n_files",
    "files",
    "files_digest",
}


def _require_mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise V4_4ArtifactError(f"{label} must be an object")
    return value


def _vector(value: Any, label: str) -> NDArray[np.float64]:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"{label} must be a finite 2-vector") from exc
    if result.shape != (2,) or not np.all(np.isfinite(result)):
        raise V4_4ArtifactError(f"{label} must be a finite 2-vector")
    return result


def _matrix(value: Any, label: str) -> NDArray[np.float64]:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"{label} must be a finite 2x2 matrix") from exc
    if result.shape != (2, 2) or not np.all(np.isfinite(result)):
        raise V4_4ArtifactError(f"{label} must be a finite 2x2 matrix")
    return result


def _close(left: Any, right: Any, label: str, *, atol: float = _ATOL) -> None:
    try:
        equal = np.allclose(
            np.asarray(left, dtype=np.float64),
            np.asarray(right, dtype=np.float64),
            atol=atol,
            rtol=_RTOL,
        )
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"{label} is not numeric") from exc
    if not bool(equal):
        raise V4_4ArtifactError(f"{label} mismatch")


def _read_json(
    path: Path,
    *,
    max_bytes: int = MAX_TRACKING_METADATA_BYTES,
) -> Mapping[str, Any]:
    payload = read_json_text(
        read_bounded_tracking_text(
            path,
            max_bytes=max_bytes,
            label=f"tracking JSON {path}",
        )
    )
    return _require_mapping(payload, str(path))


def _bounded_package_files(root: Path, *, max_entries: int) -> set[str]:
    if max_entries < 1:
        raise ValueError("tracking package entry ceiling must be positive")
    actual: set[str] = set()
    stack = [root]
    entries = 0
    try:
        while stack:
            directory = stack.pop()
            with os.scandir(directory) as stream:
                for entry in stream:
                    entries += 1
                    if entries > max_entries:
                        raise V4_4ArtifactError(
                            "tracking package exceeds the frozen entry ceiling"
                        )
                    path = Path(entry.path)
                    if entry.is_symlink():
                        raise V4_4ArtifactError(f"symlink in tracking package: {path}")
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        if path != root / "manifest.json":
                            relative = path.relative_to(root).as_posix()
                            if relative.startswith("/") or ".." in Path(relative).parts:
                                raise V4_4ArtifactError(
                                    "unsafe tracking inventory path"
                                )
                            actual.add(relative)
                    else:
                        raise V4_4ArtifactError(
                            f"non-regular member in tracking package: {path}"
                        )
    except OSError as exc:
        raise V4_4ArtifactError("unable to inventory tracking package") from exc
    return actual


def _git_bytes(*args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=_REPO_ROOT,
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise V4_4ArtifactError(
            f"tracking source Git lookup failed: git {' '.join(args)}"
        ) from exc


def _verify_source_revision(revision: str, retained_config: Mapping[str, Any]) -> None:
    """Bind retained evidence to an existing committed generation source."""
    _git_bytes("cat-file", "-e", f"{revision}^{{commit}}")
    source_config = read_json_text(
        _git_bytes(
            "show", f"{revision}:configs/v4/velocity_tracking_experiment_v1.json"
        ).decode("utf-8")
    )
    if strict_json(source_config) != strict_json(retained_config):
        raise V4_4ArtifactError(
            "tracking retained config differs from its source revision"
        )
    for relative in (
        "src/inequality_mechanisms/tracking/cartesian.py",
        "src/inequality_mechanisms/experiments/v4/velocity_tracking.py",
        "src/inequality_mechanisms/experiments/v4/velocity_tracking_artifact.py",
        "src/inequality_mechanisms/audits/v4_4_tracking_artifact.py",
        "scripts/generate_v4_4_velocity_tracking.py",
    ):
        _git_bytes("cat-file", "-e", f"{revision}:{relative}")


def _iter_gzip(
    path: Path,
    *,
    max_record_bytes: int = MAX_TRACKING_JSONL_RECORD_BYTES,
) -> Iterator[Mapping[str, Any]]:
    if max_record_bytes < 1:
        raise ValueError("tracking JSONL record bound must be positive")
    try:
        with gzip.open(path, "rb") as stream:
            line_number = 0
            while True:
                raw_line = stream.readline(max_record_bytes + 1)
                if not raw_line:
                    break
                line_number += 1
                if len(raw_line) > max_record_bytes:
                    raise V4_4ArtifactError(
                        f"tracking JSONL record exceeds {max_record_bytes} bytes: "
                        f"{path}:{line_number}"
                    )
                if not raw_line.endswith(b"\n"):
                    raise V4_4ArtifactError(
                        f"tracking JSONL record lacks canonical newline: "
                        f"{path}:{line_number}"
                    )
                if not raw_line.strip():
                    raise V4_4ArtifactError(
                        f"blank tracking JSONL record: {path}:{line_number}"
                    )
                payload = read_json_text(raw_line.decode("utf-8"))
                yield _require_mapping(payload, f"{path}:{line_number}")
    except (OSError, EOFError, UnicodeError) as exc:
        raise V4_4ArtifactError(f"invalid gzip JSONL {path}: {exc}") from exc


def _iter_counted_gzip(
    path: Path,
    *,
    max_records: int,
    require_exact: bool,
    max_record_bytes: int = MAX_TRACKING_JSONL_RECORD_BYTES,
) -> Iterator[Mapping[str, Any]]:
    """Stop at the declared count and probe only one record beyond it."""
    if max_records < 0:
        raise ValueError("tracking JSONL record-count ceiling must be nonnegative")
    records = iter(_iter_gzip(path, max_record_bytes=max_record_bytes))
    observed = 0
    while observed < max_records:
        try:
            record = next(records)
        except StopIteration:
            if require_exact:
                raise V4_4ArtifactError(
                    f"tracking JSONL expected {max_records} records, got {observed}: "
                    f"{path}"
                ) from None
            return
        observed += 1
        yield record
    try:
        next(records)
    except StopIteration:
        return
    raise V4_4ArtifactError(
        f"tracking JSONL exceeds {max_records}-record ceiling: {path}"
    )


def _task_bank(config: Mapping[str, Any], scope: str) -> dict[str, Any]:
    scoped = config[scope]
    payload: dict[str, Any] = {
        "schema_version": TRACKING_TASK_BANK_SCHEMA,
        "scope": scope,
        "case_ids": list(scoped["case_ids"]),
        "grid_indices": [list(item) for item in scoped["grid_indices"]],
        "mechanisms": list(config["common"]["mechanisms"]),
        "modes": list(config["common"]["modes"]),
        "paths": list(config["common"]["paths"]),
        "policies": list(config["common"]["policies"]),
        "base_dt": config["common"]["base_dt"],
        "duration": config["common"]["duration"],
        "kp": config["common"]["kp"],
        "expected_base_runs": scoped["expected_base_runs"],
        "source": dict(config["source"]),
        "contract": dict(config["contract"]),
        "storage": dict(config["storage"]),
        "trajectory_shards": [
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(
                (
                    f"case::{case_id}::mechanism::{mechanism_id}",
                    f"cases/{case_id}/mechanisms/{mechanism_id}/runs.jsonl.gz",
                )
                for case_id in config[scope]["case_ids"]
                for mechanism_id in config["common"]["mechanisms"]
            )
        ],
    }
    if scope == "smoke":
        payload["policy_ids"] = list(scoped["policy_ids"])
    else:
        payload["refinement"] = dict(scoped["refinement"])
        payload["refinement_dt"] = list(config["common"]["refinement_dt"])
    return payload


def _expected_shards(config: Mapping[str, Any], scope: str) -> dict[str, str]:
    shards = {
        f"case::{case_id}::mechanism::{mechanism_id}": (
            f"cases/{case_id}/mechanisms/{mechanism_id}/runs.jsonl.gz"
        )
        for case_id in config[scope]["case_ids"]
        for mechanism_id in config["common"]["mechanisms"]
    }
    shards.update(
        {
            "metadata::aggregate": "aggregate.json",
            "metadata::config": "config.json",
            "metadata::failures": "failures.jsonl.gz",
            "metadata::index": "index.html",
            "metadata::identity": "production_identity.json",
            "metadata::readme": "README.md",
            "metadata::selection": "selection.json",
            "metadata::source": "source_lock.json",
            "metadata::summaries": "summaries.jsonl.gz",
            "metadata::task_bank": "task_bank.json",
            "metadata::validation": "validation.json",
        }
    )
    if scope == "study":
        shards["metadata::refinement"] = "refinement.json"
    shards[_FINAL_SHARD_ID] = "manifest.json"
    return shards


def _trajectory_expected_count(config: Mapping[str, Any], scope: str) -> int:
    denominator = len(config[scope]["case_ids"]) * len(config["common"]["mechanisms"])
    count = int(config[scope]["expected_base_runs"]) // denominator
    if scope == "study":
        count += (
            int(config[scope]["refinement"]["expected_additional_runs"]) // denominator
        )
    return count


def _inventory(
    root: Path,
    manifest: Mapping[str, Any],
    expected_shards: Mapping[str, str],
    *,
    max_metadata_bytes: int = MAX_TRACKING_METADATA_BYTES,
    max_shard_bytes: int = MAX_TRAJECTORY_SHARD_BYTES,
    max_entries: int = MAX_TRACKING_PACKAGE_ENTRIES,
) -> list[dict[str, Any]]:
    expected = {
        path for shard, path in expected_shards.items() if shard != _FINAL_SHARD_ID
    } | {RESUME_LEDGER_NAME}
    actual = _bounded_package_files(root, max_entries=max_entries)
    if actual != expected:
        raise V4_4ArtifactError(
            "tracking package member mismatch: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )
    gzip_shards = {relative for relative in expected if relative.endswith(".jsonl.gz")}
    records: list[dict[str, Any]] = []
    for relative in sorted(actual):
        ceiling = max_shard_bytes if relative in gzip_shards else max_metadata_bytes
        digest, byte_count = bounded_tracking_file_digest(
            root / relative,
            max_bytes=ceiling,
            label=f"tracking package member {relative}",
        )
        records.append({"path": relative, "sha256": digest, "byte_count": byte_count})
    retained = manifest.get("files")
    if strict_json(retained) != strict_json(records):
        raise V4_4ArtifactError("tracking manifest inventory mismatch")
    if manifest.get("n_files") != len(records):
        raise V4_4ArtifactError("tracking manifest file count mismatch")
    if manifest.get("files_digest") != inventory_digest(records):
        raise V4_4ArtifactError("tracking manifest files digest mismatch")
    return records


def _verify_resume(
    root: Path,
    *,
    manifest: Mapping[str, Any],
    shards: Mapping[str, str],
) -> None:
    ledger = _read_json(root / RESUME_LEDGER_NAME)
    if set(ledger) != {
        "schema_version",
        "mission_id",
        "registered_root",
        "package_status",
        "identity",
        "expected_shards",
        "completed_shards",
        "pending_shard",
    }:
        raise V4_4ArtifactError("tracking resume journal field set mismatch")
    if ledger.get("schema_version") != RESUME_SCHEMA:
        raise V4_4ArtifactError("tracking resume journal schema mismatch")
    for key in ("mission_id", "registered_root"):
        if ledger.get(key) != manifest.get(key):
            raise V4_4ArtifactError(f"tracking resume {key} mismatch")
    if ledger.get("package_status") != "incomplete":
        raise V4_4ArtifactError(
            "final tracking journal must preserve pre-manifest state"
        )
    if ledger.get("pending_shard") is not None:
        raise V4_4ArtifactError(
            "final tracking journal retains an unfinished pending shard"
        )
    if strict_json(ledger.get("identity")) != strict_json(
        manifest.get("production_identity")
    ):
        raise V4_4ArtifactError("tracking resume production identity mismatch")
    declared = [
        {"shard_id": shard_id, "path": path}
        for shard_id, path in sorted(shards.items())
    ]
    if strict_json(ledger.get("expected_shards")) != strict_json(declared):
        raise V4_4ArtifactError("tracking resume expected shard bank mismatch")
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_4ArtifactError("tracking resume completion list is invalid")
    expected_completed = set(shards) - {_FINAL_SHARD_ID}
    seen: set[str] = set()
    for row in completed:
        item = _require_mapping(row, "completed tracking shard")
        if set(item) != {"shard_id", "path", "sha256"}:
            raise V4_4ArtifactError("completed tracking shard field mismatch")
        shard_id = str(item["shard_id"])
        if shard_id in seen or shard_id not in expected_completed:
            raise V4_4ArtifactError("invalid completed tracking shard identity")
        relative = shards[shard_id]
        ceiling = (
            MAX_TRAJECTORY_SHARD_BYTES
            if relative.endswith(".jsonl.gz")
            else MAX_TRACKING_METADATA_BYTES
        )
        digest, _byte_count = bounded_tracking_file_digest(
            root / relative,
            max_bytes=ceiling,
            label=f"completed tracking shard {shard_id}",
        )
        if item["path"] != relative or item["sha256"] != digest:
            raise V4_4ArtifactError("completed tracking shard digest mismatch")
        seen.add(shard_id)
    if seen != expected_completed:
        raise V4_4ArtifactError("tracking resume journal is incomplete at finalization")


def _svd_roundoff(scale: float, dimension: int) -> float:
    if scale == 0.0:
        return 0.0
    ulp = max(math.ulp(scale), np.finfo(np.float64).eps * scale)
    return float(_SVD_ROUNDOFF_FACTOR * dimension * ulp)


def _rank_from_step(
    step: Mapping[str, Any], name: str, matrix: NDArray[np.float64]
) -> int:
    reports = _require_mapping(step.get("rank_reports"), "tracking rank reports")
    report = _require_mapping(reports.get(name), f"tracking rank report {name}")
    try:
        shape = report["shape"]
        rank_raw = report["rank"]
        required_raw = report["required_full_rank"]
        full_rank_raw = report["full_rank"]
        if type(rank_raw) is not int or type(required_raw) is not int:
            raise TypeError("rank fields must be exact integers")
        if type(full_rank_raw) is not bool:
            raise TypeError("full-rank field must be a boolean")
        rank = rank_raw
        required = required_raw
        tolerance = float(report["tolerance"])
        retained_singulars = np.asarray(report["singular_values"], dtype=np.float64)
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_4ArtifactError(
            f"invalid inherited tracking rank report {name}"
        ) from exc
    try:
        singulars = np.linalg.svd(matrix, compute_uv=False)
    except np.linalg.LinAlgError as exc:
        raise V4_4VerificationUnresolved(
            f"tracking {name} singular values unresolved for the retained Jacobian"
        ) from exc
    if not np.all(np.isfinite(singulars)):
        raise V4_4VerificationUnresolved(
            f"tracking {name} singular values unresolved for the retained Jacobian"
        )
    if (
        not isinstance(shape, Sequence)
        or isinstance(shape, (str, bytes))
        or list(shape) != list(matrix.shape)
        or required != min(matrix.shape)
    ):
        raise V4_4ArtifactError(f"tracking {name} rank shape mismatch")
    if (
        rank not in (0, 1, 2)
        or not math.isfinite(tolerance)
        or tolerance < 0.0
        or retained_singulars.shape != singulars.shape
        or not np.all(np.isfinite(retained_singulars))
        or not (retained_singulars[0] >= retained_singulars[1] >= 0.0)
    ):
        raise V4_4ArtifactError(f"invalid inherited tracking rank {name}")
    sigma_max, sigma_min = map(float, singulars)
    bound = _svd_roundoff(sigma_max, max(matrix.shape))
    if np.any(np.abs(retained_singulars - singulars) > bound):
        raise V4_4ArtifactError(f"tracking {name} singular values mismatch")
    if int(np.count_nonzero(singulars > tolerance)) != rank:
        raise V4_4ArtifactError(f"tracking {name} rank/tolerance mismatch")
    if full_rank_raw != (rank == required):
        raise V4_4ArtifactError(f"tracking {name} full-rank flag mismatch")

    condition = report.get("condition_number")
    if rank < required:
        if condition is not None:
            raise V4_4ArtifactError(f"tracking {name} condition availability mismatch")
        return rank
    if condition is None:
        raise V4_4ArtifactError(f"tracking {name} condition availability mismatch")
    try:
        condition_value = float(condition)
    except (TypeError, ValueError) as exc:
        raise V4_4ArtifactError(f"tracking {name} condition number is invalid") from exc
    if not math.isfinite(condition_value) or condition_value < 1.0:
        raise V4_4ArtifactError(f"tracking {name} condition number is invalid")
    if sigma_min <= bound:
        raise V4_4VerificationUnresolved(
            f"tracking {name} condition number unresolved for the retained Jacobian"
        )
    # A normwise perturbation shifts each singular value by at most its
    # spectral norm (Weyl). Bound their ratio using the recomputed endpoints.
    # Compare the reciprocal condition to keep the interval finite.
    scaled_min = sigma_min / sigma_max
    scaled_bound = bound / sigma_max
    lower = (scaled_min - scaled_bound) / (1.0 + scaled_bound)
    upper = (scaled_min + scaled_bound) / (1.0 - scaled_bound)
    if not lower <= 1.0 / condition_value <= upper:
        raise V4_4ArtifactError(f"tracking {name} condition number mismatch")
    return rank


def _requested_rates(
    jacobian: NDArray[np.float64],
    target: NDArray[np.float64],
    *,
    policy: str,
    damping: float | None,
    inherited_rank: int,
) -> tuple[NDArray[np.float64], str]:
    if policy == "exact":
        if inherited_rank != 2:
            raise V4_4ArtifactError("stored exact tracking step exists at rank loss")
        return np.asarray(np.linalg.solve(jacobian, target), dtype=np.float64), "exact"
    if policy == "minimum_norm":
        if inherited_rank == 2:
            return (
                np.asarray(np.linalg.solve(jacobian, target), dtype=np.float64),
                "exact",
            )
        left, singulars, right_t = np.linalg.svd(jacobian, full_matrices=False)
        if inherited_rank == 0:
            return np.zeros(2, dtype=np.float64), "projected"
        rates = right_t[:inherited_rank, :].T @ (
            (left[:, :inherited_rank].T @ target) / singulars[:inherited_rank]
        )
        return np.asarray(rates, dtype=np.float64), "projected"
    if policy != "damped_least_squares" or damping is None or damping <= 0.0:
        raise V4_4ArtifactError("invalid tracking inverse policy")
    left, singulars, right_t = np.linalg.svd(jacobian, full_matrices=False)
    scale = np.maximum(singulars, damping)
    filters = (
        (singulars / scale)
        / ((singulars / scale) ** 2 + (damping / scale) ** 2)
        / scale
    )
    rates = right_t.T @ (filters * (left.T @ target))
    return np.asarray(rates, dtype=np.float64), "regularized"


def _physical_status(rank: int, report: Mapping[str, Any]) -> str:
    if rank == 0:
        return "bounded_zero_rank"
    if rank == 1:
        return "bounded_rank_deficient"
    condition = report.get("condition_number")
    if condition is not None and float(condition) >= NEAR_SINGULAR_CONDITION:
        return "near_singular"
    return "regular"


def _assert_live_rank_replay(
    retained: Mapping[str, Any],
    live: RankReport,
    *,
    name: str,
) -> None:
    """Compare consumed rank decisions, not unstable SVD diagnostics."""
    try:
        shape = retained["shape"]
        rank = retained["rank"]
        required = retained["required_full_rank"]
        full_rank = retained["full_rank"]
        tolerance = float(retained["tolerance"])
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_4ArtifactError(
            f"invalid live-replay tracking rank report {name}"
        ) from exc
    retained_decision = (shape, rank, required, full_rank)
    live_decision = (
        list(live.shape),
        live.rank,
        live.required_full_rank,
        live.full_rank,
    )
    if retained_decision != live_decision:
        raise V4_4ArtifactError(f"live tracking {name} rank decision mismatch")
    if not math.isclose(
        tolerance,
        live.tolerance,
        rel_tol=1e-12,
        abs_tol=0.0,
    ):
        raise V4_4ArtifactError(f"live tracking {name} rank tolerance mismatch")
    if name == "u_to_x" and _physical_status(int(rank), retained) != _physical_status(
        live.rank, live.to_dict()
    ):
        raise V4_4ArtifactError("live tracking U-to-X physical rank status mismatch")


def _verify_step(
    step: Mapping[str, Any],
    *,
    record: Mapping[str, Any],
    effective_contract: Mapping[str, Any],
    previous_command: NDArray[np.float64],
) -> NDArray[np.float64]:
    if set(step) != _STEP_FIELDS:
        raise V4_4ArtifactError("tracking step field set mismatch")
    if step.get("schema_version") != TRACKING_STEP_SCHEMA:
        raise V4_4ArtifactError("tracking step schema mismatch")
    j_g = _matrix(step.get("j_g"), "tracking J_g")
    j_f = _matrix(step.get("j_f"), "tracking J_f")
    j_xu = _matrix(step.get("j_xu"), "tracking J_xu")
    _close(j_xu, j_f @ j_g, "tracking composite Jacobian", atol=1e-10)
    _rank_from_step(step, "u_to_q", j_g)
    _rank_from_step(step, "q_to_x", j_f)
    rank = _rank_from_step(step, "u_to_x", j_xu)

    start = _require_mapping(record.get("start_identity"), "tracking start identity")
    speeds = _require_mapping(record.get("isotropic_speeds"), "tracking speed bank")
    reference = tracking_reference_at(
        effective_contract,
        mode=str(record["scaling_mode"]),
        mechanism_id=str(record["mechanism_id"]),
        path_id=str(record["path_id"]),
        start_x=record.get("start_x"),
        isotropic_speeds={str(key): float(value) for key, value in speeds.items()},
        start_identity=start,
        t=float(step["t"]),
    )
    if reference["failure_code"] != "ok":
        raise V4_4ArtifactError("stored tracking step has undefined reference")
    x = _vector(step.get("x"), "tracking step X")
    x_ref = _vector(step.get("x_ref"), "tracking step X reference")
    v_ff = _vector(step.get("v_ff"), "tracking step feedforward")
    _close(x_ref, reference["x_ref"], "tracking step X reference")
    _close(v_ff, reference["v_ff"], "tracking step feedforward")
    error = x_ref - x
    target = v_ff + float(record["kp"]) * error
    _close(step.get("tracking_error"), error, "tracking step error")
    _close(step.get("requested_velocity"), target, "tracking requested velocity")

    policy = _require_mapping(record.get("policy"), "tracking policy")
    damping_value = policy.get("damping")
    damping = None if damping_value is None else float(damping_value)
    requested, expected_solver_status = _requested_rates(
        j_xu,
        target,
        policy=str(policy["ik_policy"]),
        damping=damping,
        inherited_rank=rank,
    )
    peak_requested = float(np.max(np.abs(requested)))
    scale = (
        1.0 / peak_requested
        if str(policy["rate_policy"]) == "uniform_scale" and peak_requested > 1.0
        else 1.0
    )
    commanded = scale * requested
    requested_achieved = j_xu @ requested
    achieved = j_xu @ commanded
    requested_residual = target - requested_achieved
    residual = target - achieved
    _close(step.get("requested_rates"), requested, "tracking requested rates")
    _close(step.get("commanded_rates"), commanded, "tracking commanded rates")
    _close(
        step.get("requested_achieved_velocity"),
        requested_achieved,
        "tracking requested achieved velocity",
    )
    _close(step.get("achieved_velocity"), achieved, "tracking achieved velocity")
    _close(
        step.get("requested_residual"),
        requested_residual,
        "tracking requested residual",
    )
    _close(step.get("residual"), residual, "tracking residual")
    _close(
        step.get("requested_residual_norm"),
        np.linalg.norm(requested_residual),
        "tracking requested residual norm",
    )
    _close(
        step.get("residual_norm"), np.linalg.norm(residual), "tracking residual norm"
    )
    _close(
        step.get("requested_peak_utilization"),
        peak_requested,
        "tracking requested utilization",
    )
    _close(
        step.get("commanded_peak_utilization"),
        np.max(np.abs(commanded)),
        "tracking commanded utilization",
    )
    _close(step.get("applied_scale"), scale, "tracking applied rate scale")
    tolerance = 32.0 * np.finfo(np.float64).eps
    requested_feasible = bool(peak_requested <= 1.0 + tolerance)
    commanded_feasible = bool(float(np.max(np.abs(commanded))) <= 1.0 + tolerance)
    if step.get("requested_feasible") is not requested_feasible:
        raise V4_4ArtifactError("tracking requested feasibility mismatch")
    if step.get("commanded_feasible") is not commanded_feasible:
        raise V4_4ArtifactError("tracking commanded feasibility mismatch")
    if step.get("solver_status") != expected_solver_status:
        raise V4_4ArtifactError("tracking solver status mismatch")
    rank_report = _require_mapping(
        _require_mapping(step["rank_reports"], "tracking rank reports")["u_to_x"],
        "tracking U-to-X rank report",
    )
    if step.get("physical_status") != _physical_status(rank, rank_report):
        raise V4_4ArtifactError("tracking physical status mismatch")
    expected_command_status = (
        "uniformly_scaled_to_rate_box"
        if scale < 1.0
        else "within_rate_box"
        if commanded_feasible
        else "outside_rate_box"
    )
    if step.get("command_status") != expected_command_status:
        raise V4_4ArtifactError("tracking command status mismatch")
    expected_diagnostics = (
        ["rate_infeasible_report_only"]
        if policy["rate_policy"] == "report_only" and not requested_feasible
        else []
    )
    if step.get("diagnostic_codes") != expected_diagnostics:
        raise V4_4ArtifactError("tracking step diagnostic code mismatch")
    delta = float(np.linalg.norm(commanded - previous_command))
    _close(step.get("command_delta_norm"), delta, "tracking command delta")
    return commanded


def _verify_live_snapshot(
    plant: OperatingBranchTrackingPlant,
    step: Mapping[str, Any],
) -> None:
    snapshot = plant.snapshot_at(_vector(step.get("u"), "tracking live U"))
    _close(step.get("q"), snapshot.q, "live tracking Q")
    _close(step.get("x"), snapshot.x, "live tracking X")
    retained_ranks = _require_mapping(step.get("rank_reports"), "tracking ranks")
    for name, field, live_j, live_rank in (
        ("u_to_q", "j_g", snapshot.j_u_to_q, snapshot.rank_u_to_q),
        ("q_to_x", "j_f", snapshot.j_q_to_x, snapshot.rank_q_to_x),
        ("u_to_x", "j_xu", snapshot.j_u_to_x, snapshot.rank_u_to_x),
    ):
        label = f"live tracking {field}"
        retained_j = _matrix(step.get(field), label)
        live_matrix = _matrix(live_j, label)
        _close(retained_j, live_matrix, label)
        retained_rank = _require_mapping(
            retained_ranks.get(name), f"tracking rank report {name}"
        )
        _assert_live_rank_replay(retained_rank, live_rank, name=name)
        # Check replay using the actual matrix discrepancy. The retained report
        # must also pass the stricter retained-matrix check in _verify_step.
        matrix_delta = float(np.linalg.norm(retained_j - live_matrix, ord=2))
        scale = live_rank.singular_values[0] + matrix_delta
        bound = matrix_delta + 2.0 * _svd_roundoff(scale, max(live_matrix.shape))
        retained_singulars = _vector(
            retained_rank.get("singular_values"), f"tracking {name} singular values"
        )
        if np.any(np.abs(retained_singulars - live_rank.singular_values) > bound):
            raise V4_4ArtifactError(f"live tracking {name} singular values mismatch")


def _metric_values(
    record: Mapping[str, Any], steps: Sequence[Mapping[str, Any]]
) -> dict[str, float]:
    errors = [
        float(np.linalg.norm(_vector(step["tracking_error"], "step error")))
        for step in steps
    ]
    final_t = float(record["final_t"])
    final_x_ref = record.get("final_x_ref")
    terminal_sampled = bool(steps) and math.isclose(
        float(steps[-1]["t"]), final_t, rel_tol=0.0, abs_tol=1e-15
    )
    if final_x_ref is not None and not terminal_sampled:
        errors.append(
            float(
                np.linalg.norm(
                    _vector(final_x_ref, "final X reference")
                    - _vector(record["final_x"], "final X")
                )
            )
        )
    u_states = [_vector(step["u"], "tracking U") for step in steps]
    q_states = [_vector(step["q"], "tracking Q") for step in steps]
    x_states = [_vector(step["x"], "tracking X") for step in steps]
    if steps:
        u_states.append(_vector(record["final_u"], "final U"))
        q_states.append(_vector(record["final_q"], "final Q"))
        x_states.append(_vector(record["final_x"], "final X"))

    def path_length(states: Sequence[NDArray[np.float64]]) -> float:
        return sum(
            float(np.linalg.norm(right - left))
            for left, right in zip(states, states[1:], strict=False)
        )

    command_deltas = [float(step["command_delta_norm"]) for step in steps]
    requested_peaks = [float(step["requested_peak_utilization"]) for step in steps]
    commanded_peaks = [float(step["commanded_peak_utilization"]) for step in steps]
    before = [float(step["requested_residual_norm"]) for step in steps]
    after = [float(step["residual_norm"]) for step in steps]
    return {
        "rms_cartesian_error": (
            math.sqrt(sum(value * value for value in errors) / len(errors))
            if errors
            else 0.0
        ),
        "peak_cartesian_error": max(errors, default=0.0),
        "peak_rate_utilization_requested": max(requested_peaks, default=0.0),
        "peak_rate_utilization_commanded": max(commanded_peaks, default=0.0),
        "residual_norm_before_scale": max(before, default=0.0),
        "residual_norm_after_scale": max(after, default=0.0),
        "command_continuity_max_delta_u_dot": max(command_deltas, default=0.0),
        "initial_command_jump": command_deltas[0] if command_deltas else 0.0,
        "path_length_u": path_length(u_states),
        "path_length_q": path_length(q_states),
        "path_length_x": path_length(x_states),
    }


def _terminal_reference(
    spec: TrackingRunSpec,
    effective_contract: Mapping[str, Any],
    *,
    t: float,
) -> Mapping[str, Any]:
    return tracking_reference_at(
        effective_contract,
        mode=spec.mode,
        mechanism_id=spec.mechanism_id,
        path_id=spec.path_id,
        start_x=spec.start_x,
        isotropic_speeds=spec.isotropic_speeds,
        start_identity=spec.start_identity,
        t=t,
    )


def _require_exact_event(
    event: Mapping[str, Any],
    expected: Mapping[str, Any],
    *,
    label: str,
) -> None:
    if strict_json(event) != strict_json(expected):
        raise V4_4ArtifactError(f"tracking {label} terminal event mismatch")


def _verify_boundary_failure(
    *,
    event: Mapping[str, Any],
    failure_message: str,
    steps: Sequence[Mapping[str, Any]],
    spec: TrackingRunSpec,
    completed: int,
    attempted: int,
    plant: OperatingBranchTrackingPlant | None,
) -> None:
    if not steps or completed != len(steps) - 1 or attempted != len(steps):
        raise V4_4ArtifactError(
            "tracking boundary exit attempt/completion counts mismatch"
        )
    terminal_step = steps[-1]
    accepted = _vector(terminal_step.get("u"), "tracking boundary accepted U")
    command = _vector(terminal_step.get("commanded_rates"), "tracking boundary command")
    attempted_u = accepted + float(spec.dt) * command
    terminal_t = float(terminal_step["t"])
    if set(event) != {"time_bracket", "accepted_u", "attempted_u", "attempted_q"}:
        raise V4_4ArtifactError("tracking boundary terminal event field mismatch")
    _close(
        event.get("time_bracket"),
        [terminal_t, terminal_t + float(spec.dt)],
        "tracking boundary time bracket",
    )
    _close(event.get("accepted_u"), accepted, "tracking boundary accepted U")
    _close(event.get("attempted_u"), attempted_u, "tracking boundary attempted U")
    if plant is None:
        return
    try:
        plant.snapshot_at(attempted_u)
    except TrackingBoundaryExit as exc:
        _close(
            event.get("attempted_u"),
            exc.attempted_u,
            "live tracking boundary attempted U",
        )
        if exc.attempted_q is None:
            if event.get("attempted_q") is not None:
                raise V4_4ArtifactError(
                    "live tracking boundary attempted Q availability mismatch"
                )
        else:
            _close(
                event.get("attempted_q"),
                exc.attempted_q,
                "live tracking boundary attempted Q",
            )
        if failure_message != str(exc):
            raise V4_4ArtifactError("live tracking boundary failure message mismatch")
    except (ValueError, ArithmeticError) as exc:
        raise V4_4ArtifactError(
            "tracking boundary event has a different live failure cause"
        ) from exc
    else:
        raise V4_4ArtifactError(
            "tracking boundary attempted state remains inside the live domain"
        )


def _verify_inverse_failure(
    *,
    failure_code: str,
    event: Mapping[str, Any],
    failure_message: str,
    spec: TrackingRunSpec,
    final_t: float,
    final_u: NDArray[np.float64],
    completed: int,
    attempted: int,
    steps: Sequence[Mapping[str, Any]],
    effective_contract: Mapping[str, Any],
    plant: OperatingBranchTrackingPlant | None,
) -> None:
    if spec.policy.ik_policy != "exact":
        raise V4_4ArtifactError("tracking inverse failure used a non-exact policy")
    if completed != len(steps) or attempted != completed + 1:
        raise V4_4ArtifactError(
            "tracking inverse failure attempt/completion counts mismatch"
        )
    if set(event) != {"time", "operation", "rank", "required_rank"}:
        raise V4_4ArtifactError("tracking inverse terminal event field mismatch")
    _close(event.get("time"), final_t, "tracking inverse terminal time")
    if event.get("operation") != "differential_ik_exact":
        raise V4_4ArtifactError("tracking inverse terminal operation mismatch")
    if event.get("required_rank") != 2:
        raise V4_4ArtifactError("tracking inverse required rank mismatch")
    rank = event.get("rank")
    if not isinstance(rank, int) or isinstance(rank, bool) or rank not in (0, 1):
        raise V4_4ArtifactError("tracking inverse terminal rank mismatch")
    if failure_message != "exact differential IK requires inherited full rank":
        raise V4_4ArtifactError("tracking inverse failure message mismatch")
    reference = _terminal_reference(spec, effective_contract, t=final_t)
    if reference.get("failure_code") != "ok":
        raise V4_4ArtifactError(
            "tracking inverse failure occurred with an unavailable reference"
        )
    if plant is None:
        return
    snapshot = plant.snapshot_at(final_u)
    expected_code = (
        "transmission_rank_deficient"
        if not snapshot.rank_u_to_q.full_rank
        else "exact_unavailable"
    )
    if failure_code != expected_code:
        raise V4_4ArtifactError("tracking inverse failure classification mismatch")
    if snapshot.rank_u_to_x.full_rank:
        raise V4_4ArtifactError("tracking inverse failure retained at full rank")
    expected_event = {
        "time": final_t,
        "operation": "differential_ik_exact",
        "rank": snapshot.rank_u_to_x.rank,
        "required_rank": 2,
    }
    _require_exact_event(event, expected_event, label="inverse")


def _verify_reference_failure(
    *,
    failure_code: str,
    event: Mapping[str, Any],
    failure_message: str,
    spec: TrackingRunSpec,
    final_t: float,
    completed: int,
    attempted: int,
    steps: Sequence[Mapping[str, Any]],
    effective_contract: Mapping[str, Any],
) -> None:
    if completed != len(steps) or attempted != completed:
        raise V4_4ArtifactError(
            "tracking reference failure attempt/completion counts mismatch"
        )
    reference = _terminal_reference(spec, effective_contract, t=final_t)
    if reference.get("failure_code") != failure_code:
        raise V4_4ArtifactError("tracking reference failure classification mismatch")
    expected_event: dict[str, Any] = {"reference": dict(reference)}
    if completed:
        expected_event["time"] = final_t
        expected_message = "tracking reference became unavailable"
    else:
        expected_message = "tracking reference is unavailable at the retained start"
    if failure_message != expected_message:
        raise V4_4ArtifactError("tracking reference failure message mismatch")
    _require_exact_event(event, expected_event, label="reference")


def _verify_snapshot_failure(
    *,
    event: Mapping[str, Any],
    failure_message: str,
    spec: TrackingRunSpec,
    completed: int,
    attempted: int,
    steps: Sequence[Mapping[str, Any]],
    reference_zero: Mapping[str, Any],
    effective_contract: Mapping[str, Any],
    plant: OperatingBranchTrackingPlant | None,
) -> None:
    if "reference" in event:
        _verify_reference_failure(
            failure_code="snapshot_invalid",
            event=event,
            failure_message=failure_message,
            spec=spec,
            final_t=0.0,
            completed=completed,
            attempted=attempted,
            steps=steps,
            effective_contract=effective_contract,
        )
        return
    if completed != 0 or attempted != 0 or steps:
        raise V4_4ArtifactError("tracking start snapshot failure retained after motion")
    if set(event) != {"retained_x", "live_x"}:
        raise V4_4ArtifactError("tracking snapshot terminal event field mismatch")
    _close(
        event.get("retained_x"),
        reference_zero.get("x_ref"),
        "tracking snapshot retained X",
    )
    if failure_message != "live start X does not match the retained physical reference":
        raise V4_4ArtifactError("tracking snapshot failure message mismatch")
    if plant is not None:
        snapshot = plant.snapshot_at(spec.start_u)
        _close(event.get("live_x"), snapshot.x, "live tracking snapshot terminal X")
        if np.allclose(
            np.asarray(snapshot.x, dtype=np.float64),
            np.asarray(reference_zero["x_ref"], dtype=np.float64),
            atol=1e-9,
            rtol=0.0,
        ):
            raise V4_4ArtifactError(
                "tracking snapshot failure retained despite matching live start"
            )


def _verify_integration_failure(
    *,
    event: Mapping[str, Any],
    failure_message: str,
    spec: TrackingRunSpec,
    final_t: float,
    final_u: NDArray[np.float64],
    completed: int,
    attempted: int,
    steps: Sequence[Mapping[str, Any]],
    effective_contract: Mapping[str, Any],
    plant: OperatingBranchTrackingPlant | None,
) -> None:
    if set(event) == {"time", "phase"}:
        if event.get("phase") != "inverse_policy":
            raise V4_4ArtifactError("tracking integration failure phase mismatch")
        _close(event.get("time"), final_t, "tracking integration terminal time")
        if completed != len(steps) or attempted != completed + 1:
            raise V4_4ArtifactError(
                "tracking integration inverse attempt/completion counts mismatch"
            )
        if plant is None:
            return
        snapshot = plant.snapshot_at(final_u)
        reference = _terminal_reference(spec, effective_contract, t=final_t)
        if reference.get("failure_code") != "ok":
            raise V4_4ArtifactError(
                "tracking integration failure has unavailable reference"
            )
        x_ref = np.asarray(reference["x_ref"], dtype=np.float64)
        v_ff = np.asarray(reference["v_ff"], dtype=np.float64)
        target = v_ff + float(spec.kp) * (
            x_ref - np.asarray(snapshot.x, dtype=np.float64)
        )
        try:
            differential_ik_from_snapshot(
                snapshot,
                target,
                policy=spec.policy.ik_policy,
                rate_policy=spec.policy.rate_policy,
                damping=spec.policy.damping,
                actuator_weight=np.eye(2),
                rate_limits=(1.0, 1.0),
            )
        except DifferentialSingularityError as exc:
            raise V4_4ArtifactError(
                "tracking integration failure should be a typed inverse failure"
            ) from exc
        except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
            if failure_message != str(exc):
                raise V4_4ArtifactError("tracking integration failure message mismatch")
            return
        raise V4_4ArtifactError(
            "tracking integration inverse policy recomputes successfully"
        )
    if set(event) != {"time_bracket", "accepted_u", "attempted_u"}:
        raise V4_4ArtifactError("tracking integration terminal event field mismatch")
    if not steps or completed != len(steps) - 1 or attempted != len(steps):
        raise V4_4ArtifactError(
            "tracking integration advance attempt/completion counts mismatch"
        )
    terminal_step = steps[-1]
    accepted = _vector(terminal_step.get("u"), "tracking integration accepted U")
    attempted_u = accepted + float(spec.dt) * _vector(
        terminal_step.get("commanded_rates"), "tracking integration command"
    )
    terminal_t = float(terminal_step["t"])
    _close(
        event.get("time_bracket"),
        [terminal_t, terminal_t + float(spec.dt)],
        "tracking integration time bracket",
    )
    _close(event.get("accepted_u"), accepted, "tracking integration accepted U")
    _close(event.get("attempted_u"), attempted_u, "tracking integration attempted U")
    if plant is None:
        return
    try:
        plant.snapshot_at(attempted_u)
    except TrackingBoundaryExit as exc:
        raise V4_4ArtifactError(
            "tracking integration failure should be a boundary exit"
        ) from exc
    except (ValueError, ArithmeticError) as exc:
        if failure_message != str(exc):
            raise V4_4ArtifactError("tracking integration failure message mismatch")
        return
    raise V4_4ArtifactError(
        "tracking integration attempted state recomputes successfully"
    )


def _verify_result(
    record: Mapping[str, Any],
    *,
    spec: TrackingRunSpec,
    effective_contract: Mapping[str, Any],
    plant: OperatingBranchTrackingPlant | None,
    deep_stride: int,
) -> dict[str, Any]:
    if set(record) != _RESULT_FIELDS:
        raise V4_4ArtifactError("tracking result field set mismatch")
    if record.get("schema_version") != TRACKING_RESULT_SCHEMA:
        raise V4_4ArtifactError("tracking result schema mismatch")
    if record.get("run_id") != spec.run_id:
        raise V4_4ArtifactError("tracking run identity mismatch")
    for key, expected in (
        ("mechanism_id", spec.mechanism_id),
        ("scaling_mode", spec.mode),
        ("path_id", spec.path_id),
    ):
        if record.get(key) != expected:
            raise V4_4ArtifactError(f"tracking {key} mismatch")
    if strict_json(record.get("start_identity")) != strict_json(spec.start_identity):
        raise V4_4ArtifactError("tracking retained start identity mismatch")
    _close(record.get("start_u"), spec.start_u, "tracking start U")
    if spec.start_x is None:
        if record.get("start_x") is not None:
            raise V4_4ArtifactError("tracking start X availability mismatch")
    else:
        _close(record.get("start_x"), spec.start_x, "tracking start X")
    if strict_json(record.get("isotropic_speeds")) != strict_json(
        {str(key): float(value) for key, value in spec.isotropic_speeds.items()}
    ):
        raise V4_4ArtifactError("tracking retained speed bank mismatch")
    if strict_json(record.get("policy")) != strict_json(spec.policy.to_dict()):
        raise V4_4ArtifactError("tracking policy identity mismatch")
    for key, expected_number in (
        ("dt", spec.dt),
        ("duration", spec.duration),
        ("kp", spec.kp),
    ):
        _close(record.get(key), expected_number, f"tracking {key}")
    if record.get("initial_actuator_rate") != [0.0, 0.0]:
        raise V4_4ArtifactError("tracking initial actuator rate mismatch")
    reference_zero = tracking_reference_at(
        effective_contract,
        mode=spec.mode,
        mechanism_id=spec.mechanism_id,
        path_id=spec.path_id,
        start_x=spec.start_x,
        isotropic_speeds=spec.isotropic_speeds,
        start_identity=spec.start_identity,
        t=0.0,
    )
    if record.get("scale_anchor_mechanism") != reference_zero.get(
        "scale_anchor_mechanism"
    ):
        raise V4_4ArtifactError("tracking scale anchor provenance mismatch")
    for key in (
        "reference_isotropic_speed",
        "reference_speed",
        "path_length",
        "circle_radius",
    ):
        expected_reference_value = reference_zero.get(key)
        if expected_reference_value is None:
            if record.get(key) is not None:
                raise V4_4ArtifactError(f"tracking {key} provenance mismatch")
        else:
            _close(
                record.get(key),
                expected_reference_value,
                f"tracking {key} provenance",
            )

    raw_steps = record.get("steps")
    if not isinstance(raw_steps, list):
        raise V4_4ArtifactError("tracking result must retain raw steps")
    steps = [_require_mapping(step, "tracking step") for step in raw_steps]
    previous_command = np.zeros(2, dtype=np.float64)
    previous_u: NDArray[np.float64] | None = None
    previous_dt_command: NDArray[np.float64] | None = None
    for index, step in enumerate(steps):
        step_index = step.get("index")
        if type(step_index) is not int or step_index != index:
            raise V4_4ArtifactError("tracking step index mismatch")
        _close(step.get("t"), index * spec.dt, "tracking step time")
        u = _vector(step.get("u"), "tracking step U")
        if index == 0:
            _close(u, spec.start_u, "tracking first-step start U")
        elif previous_u is not None and previous_dt_command is not None:
            _close(u, previous_u + previous_dt_command, "tracking Euler transition")
        if plant is not None and index % deep_stride == 0:
            _verify_live_snapshot(plant, step)
        command = _verify_step(
            step,
            record=record,
            effective_contract=effective_contract,
            previous_command=previous_command,
        )
        previous_command = command
        previous_u = u
        previous_dt_command = spec.dt * command

    completed_raw = record.get("completed_steps")
    attempted_raw = record.get("attempted_steps")
    if type(completed_raw) is not int or type(attempted_raw) is not int:
        raise V4_4ArtifactError(
            "tracking attempted/completed step counts must be exact integers"
        )
    completed = completed_raw
    attempted = attempted_raw
    if completed < 0 or attempted < completed or attempted > completed + 1:
        raise V4_4ArtifactError("tracking attempted/completed step counts invalid")
    if completed not in {len(steps), max(0, len(steps) - 1)}:
        raise V4_4ArtifactError("tracking completed step count disagrees with raw rows")
    final_u = _vector(record.get("final_u"), "tracking final U")
    if steps:
        assert previous_u is not None and previous_dt_command is not None
        expected_final_u = (
            previous_u + previous_dt_command if completed == len(steps) else previous_u
        )
        _close(final_u, expected_final_u, "tracking final Euler state")
    else:
        _close(final_u, spec.start_u, "empty tracking final U")
    _close(record.get("final_t"), completed * spec.dt, "tracking final time")
    failure_code = record.get("failure_code")
    if failure_code not in FAILURE_CODES:
        raise V4_4ArtifactError("tracking result failure code is outside the catalog")
    if failure_code not in _RESULT_FAILURE_CODES:
        raise V4_4ArtifactError("tracking diagnostic-only code used as terminal result")
    failure_message = record.get("failure_message")
    terminal_event = record.get("terminal_event")
    if failure_code == "ok":
        if failure_message is not None or terminal_event is not None:
            raise V4_4ArtifactError("successful tracking result has a failure event")
    else:
        if not isinstance(failure_message, str) or not isinstance(
            terminal_event, Mapping
        ):
            raise V4_4ArtifactError(
                "failed tracking result lacks a typed terminal event"
            )
        final_t = float(record["final_t"])
        if failure_code == "domain_boundary_exit":
            _verify_boundary_failure(
                event=terminal_event,
                failure_message=failure_message,
                steps=steps,
                spec=spec,
                completed=completed,
                attempted=attempted,
                plant=plant,
            )
        elif failure_code in {"exact_unavailable", "transmission_rank_deficient"}:
            _verify_inverse_failure(
                failure_code=failure_code,
                event=terminal_event,
                failure_message=failure_message,
                spec=spec,
                final_t=final_t,
                final_u=final_u,
                completed=completed,
                attempted=attempted,
                steps=steps,
                effective_contract=effective_contract,
                plant=plant,
            )
        elif failure_code in {"start_unavailable", "path_undefined"}:
            _verify_reference_failure(
                failure_code=failure_code,
                event=terminal_event,
                failure_message=failure_message,
                spec=spec,
                final_t=final_t,
                completed=completed,
                attempted=attempted,
                steps=steps,
                effective_contract=effective_contract,
            )
        elif failure_code == "snapshot_invalid":
            _verify_snapshot_failure(
                event=terminal_event,
                failure_message=failure_message,
                spec=spec,
                completed=completed,
                attempted=attempted,
                steps=steps,
                reference_zero=reference_zero,
                effective_contract=effective_contract,
                plant=plant,
            )
        elif failure_code == "integration_nonfinite":
            _verify_integration_failure(
                event=terminal_event,
                failure_message=failure_message,
                spec=spec,
                final_t=final_t,
                final_u=final_u,
                completed=completed,
                attempted=attempted,
                steps=steps,
                effective_contract=effective_contract,
                plant=plant,
            )
        elif failure_code == "task_ineligible":
            raise V4_4ArtifactError(
                "tracking task_ineligible is not emitted by the frozen runner"
            )
        else:  # pragma: no cover - guarded by the frozen code catalog above
            raise V4_4ArtifactError("unverified tracking terminal failure code")
    if failure_code == "ok":
        n_steps = int(round(spec.duration / spec.dt))
        if completed != n_steps or attempted != n_steps or len(steps) != n_steps:
            raise V4_4ArtifactError("successful tracking result is incomplete")

    reference = tracking_reference_at(
        effective_contract,
        mode=spec.mode,
        mechanism_id=spec.mechanism_id,
        path_id=spec.path_id,
        start_x=spec.start_x,
        isotropic_speeds=spec.isotropic_speeds,
        start_identity=spec.start_identity,
        t=min(float(record["final_t"]), spec.duration),
    )
    expected_final_reference = (
        None
        if reference["failure_code"] != "ok"
        or (failure_code == "snapshot_invalid" and attempted == 0)
        else reference["x_ref"]
    )
    if expected_final_reference is None:
        if record.get("final_x_ref") is not None:
            raise V4_4ArtifactError("tracking final reference availability mismatch")
    else:
        _close(
            record.get("final_x_ref"),
            expected_final_reference,
            "tracking final X reference",
        )
    if plant is not None:
        live_final = plant.snapshot_at(final_u)
        _close(record.get("final_q"), live_final.q, "live tracking final Q")
        _close(record.get("final_x"), live_final.x, "live tracking final X")

    expected_metrics = _metric_values(record, steps)
    metrics = _require_mapping(record.get("metrics"), "tracking metrics")
    if set(metrics) != set(expected_metrics):
        raise V4_4ArtifactError("tracking metric field set mismatch")
    for name, expected_metric in expected_metrics.items():
        _close(metrics[name], expected_metric, f"tracking metric {name}", atol=2e-9)
    diagnostics: Counter[str] = Counter()
    for step in steps:
        codes = step.get("diagnostic_codes")
        if not isinstance(codes, list):
            raise V4_4ArtifactError("tracking diagnostic code list is invalid")
        diagnostics.update(str(code) for code in codes)
    if strict_json(record.get("diagnostic_counts")) != strict_json(dict(diagnostics)):
        raise V4_4ArtifactError("tracking diagnostic summary mismatch")
    summary = dict(record)
    summary.pop("steps")
    summary["retained_step_records"] = len(steps)
    return summary


def verify_v4_4_tracking_case_shard(
    path: Path | str,
    *,
    config: Mapping[str, Any],
    scope: str,
    case_id: str,
    mechanism_id: str | None = None,
    deep: bool = True,
    deep_stride: int = 1,
) -> list[dict[str, Any]]:
    """Exhaustively validate one prospective case shard before adoption."""
    if scope not in ("smoke", "study"):
        raise ValueError("tracking scope must be smoke or study")
    if deep_stride < 1:
        raise ValueError("deep_stride must be positive")
    grids = tuple(
        (int(item[0]), int(item[1])) for item in config[scope]["grid_indices"]
    )
    starts = load_tracking_starts((case_id,), grids)
    expected_specs = [
        spec
        for _start, spec in iter_tracking_run_specs(config, scope=scope, starts=starts)
        if mechanism_id is None or spec.mechanism_id == mechanism_id
    ]
    if not expected_specs:
        raise V4_4ArtifactError("tracking case shard has an empty expected bank")
    shard = Path(path)
    max_shard_bytes = int(config["storage"]["max_trajectory_shard_bytes"])
    if (
        not shard.is_file()
        or shard.is_symlink()
        or shard.stat().st_size > max_shard_bytes
    ):
        raise V4_4ArtifactError("tracking case shard is not a bounded regular file")
    records = iter(
        _iter_gzip(
            shard,
            max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
        )
    )
    effective_contract = load_effective_tracking_contract()
    arms = _resolved_arms((case_id,))[case_id] if deep else {}
    summaries: list[dict[str, Any]] = []
    for spec in expected_specs:
        try:
            record = next(records)
        except StopIteration as exc:
            raise V4_4ArtifactError("tracking case shard is truncated") from exc
        plant = None
        if deep:
            plant = OperatingBranchTrackingPlant(arms[spec.mechanism_id].robot)
        summaries.append(
            _verify_result(
                record,
                spec=spec,
                effective_contract=effective_contract,
                plant=plant,
                deep_stride=deep_stride,
            )
        )
    try:
        next(records)
    except StopIteration:
        pass
    else:
        raise V4_4ArtifactError("tracking case shard has undeclared extra rows")
    return summaries


def _aggregate(
    summaries: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    scope: str,
) -> dict[str, Any]:
    failures = Counter(str(record["failure_code"]) for record in summaries)
    mechanisms = Counter(str(record["mechanism_id"]) for record in summaries)
    modes = Counter(str(record["scaling_mode"]) for record in summaries)
    policies = Counter(str(record["policy"]["policy_id"]) for record in summaries)
    metric_names = (
        tuple(str(key) for key in summaries[0]["metrics"]) if summaries else ()
    )
    base_dt = float(config["common"]["base_dt"])
    grouped: dict[tuple[str, str, float, str, str, str], list[Mapping[str, Any]]] = {}
    for record in summaries:
        dt = float(record["dt"])
        role = "base" if math.isclose(dt, base_dt, abs_tol=1e-15) else "refinement"
        policy = _require_mapping(record["policy"], "tracking aggregate policy")
        key = (
            role,
            str(record["scaling_mode"]),
            dt,
            str(record["mechanism_id"]),
            str(record["path_id"]),
            str(policy["policy_id"]),
        )
        grouped.setdefault(key, []).append(record)
    metric_strata: list[dict[str, Any]] = []
    for key in sorted(grouped):
        records = grouped[key]
        completed = [record for record in records if record["failure_code"] == "ok"]
        completed_metrics: dict[str, dict[str, float]] | None = None
        if completed:
            completed_metrics = {}
            for name in metric_names:
                values = [float(record["metrics"][name]) for record in completed]
                if not all(math.isfinite(value) for value in values):
                    raise V4_4ArtifactError(f"nonfinite tracking metric {name}")
                completed_metrics[name] = {
                    "mean": sum(values) / len(values),
                    "maximum": max(values),
                }
        metric_strata.append(
            {
                "population_role": "unconditional_per_mechanism_status_and_survivors",
                "matrix_role": key[0],
                "scaling_mode": key[1],
                "scientific_role": (
                    "primary_same_physical_task"
                    if key[0] == "base" and key[1] == "common_physical"
                    else "secondary_capability_normalized"
                    if key[0] == "base"
                    else "numerical_refinement"
                ),
                "dt": key[2],
                "mechanism_id": key[3],
                "path_id": key[4],
                "policy_id": key[5],
                "n_runs": len(records),
                "n_completed_ok": len(completed),
                "n_typed_terminal_outcomes": len(records) - len(completed),
                "failure_code_counts": dict(
                    sorted(Counter(str(row["failure_code"]) for row in records).items())
                ),
                "completed_ok_metric_population": (
                    "full-duration completed runs only; typed terminal outcomes "
                    "remain in the denominator and failure counts"
                ),
                "completed_ok_metrics": completed_metrics,
            }
        )
    mechanism_order = tuple(str(item) for item in config["common"]["mechanisms"])
    paired_cells: dict[
        tuple[str, str, float, str, str, str, str, int, int],
        dict[str, Mapping[str, Any]],
    ] = {}
    for record in summaries:
        if record["scaling_mode"] != "common_physical":
            continue
        start = _require_mapping(
            record["start_identity"], "tracking paired aggregate start"
        )
        policy = _require_mapping(record["policy"], "tracking paired aggregate policy")
        grid = start.get("grid_index")
        if not isinstance(grid, Sequence) or len(grid) != 2:
            raise V4_4ArtifactError("tracking paired aggregate grid is invalid")
        dt = float(record["dt"])
        role = "base" if math.isclose(dt, base_dt, abs_tol=1e-15) else "refinement"
        paired_key = (
            role,
            str(record["scaling_mode"]),
            dt,
            str(record["path_id"]),
            str(policy["policy_id"]),
            str(start["case_id"]),
            str(start["q_sample_id"]),
            int(grid[0]),
            int(grid[1]),
        )
        mechanism_id = str(record["mechanism_id"])
        cell = paired_cells.setdefault(paired_key, {})
        if mechanism_id in cell:
            raise V4_4ArtifactError("duplicate tracking paired mechanism cell")
        cell[mechanism_id] = record
    expected_mechanisms = set(mechanism_order)
    paired_by_stratum: dict[
        tuple[str, str, float, str, str],
        list[dict[str, Mapping[str, Any]]],
    ] = {}
    for paired_key, cell in paired_cells.items():
        if set(cell) != expected_mechanisms:
            raise V4_4ArtifactError("tracking paired cell lacks an exact arm triplet")
        paired_by_stratum.setdefault(paired_key[:5], []).append(cell)
    paired_strata: list[dict[str, Any]] = []
    for stratum_key in sorted(paired_by_stratum):
        cells = paired_by_stratum[stratum_key]
        common_success = [
            cell
            for cell in cells
            if all(
                cell[mechanism]["failure_code"] == "ok" for mechanism in mechanism_order
            )
        ]
        pattern_counts: Counter[tuple[str, ...]] = Counter(
            tuple(str(cell[mechanism]["failure_code"]) for mechanism in mechanism_order)
            for cell in cells
        )
        common_metrics: dict[str, dict[str, dict[str, float]]] | None = None
        if common_success:
            common_metrics = {}
            for mechanism in mechanism_order:
                mechanism_metrics: dict[str, dict[str, float]] = {}
                for name in metric_names:
                    values = [
                        float(cell[mechanism]["metrics"][name])
                        for cell in common_success
                    ]
                    if not all(math.isfinite(value) for value in values):
                        raise V4_4ArtifactError(f"nonfinite paired metric {name}")
                    mechanism_metrics[name] = {
                        "mean": sum(values) / len(values),
                        "maximum": max(values),
                    }
                common_metrics[mechanism] = mechanism_metrics
        paired_strata.append(
            {
                "population_role": "exact_common_success_paired_arm_comparison",
                "matrix_role": stratum_key[0],
                "scaling_mode": stratum_key[1],
                "scientific_role": (
                    "primary_same_physical_task"
                    if stratum_key[0] == "base" and stratum_key[1] == "common_physical"
                    else "secondary_capability_normalized"
                    if stratum_key[0] == "base"
                    else "numerical_refinement"
                ),
                "dt": stratum_key[2],
                "path_id": stratum_key[3],
                "policy_id": stratum_key[4],
                "mechanism_order": list(mechanism_order),
                "n_paired_tasks": len(cells),
                "n_common_success": len(common_success),
                "n_excluded_noncommon_success": len(cells) - len(common_success),
                "outcome_pattern_counts": [
                    {
                        "failure_codes_by_mechanism": {
                            mechanism: pattern[index]
                            for index, mechanism in enumerate(mechanism_order)
                        },
                        "count": count,
                    }
                    for pattern, count in sorted(pattern_counts.items())
                ],
                "common_success_population": (
                    "exact shared case/q/grid/mode/path/policy/dt tasks for which "
                    "all declared mechanisms completed the full duration"
                ),
                "common_success_metrics_by_mechanism": common_metrics,
            }
        )
    return {
        "schema_version": TRACKING_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_runs": len(summaries),
        "n_completed_ok": failures.get("ok", 0),
        "n_typed_terminal_outcomes": len(summaries) - failures.get("ok", 0),
        "failure_code_counts": dict(sorted(failures.items())),
        "mechanism_counts": dict(sorted(mechanisms.items())),
        "scaling_mode_counts": dict(sorted(modes.items())),
        "policy_counts": dict(sorted(policies.items())),
        "retained_step_records": sum(
            int(record["retained_step_records"]) for record in summaries
        ),
        "metric_aggregation_contract": (
            "never_pool_scaling_modes_or timesteps; unconditional per-mechanism "
            "status strata are separate from exact common-physical common-success "
            "paired strata; capability-normalized trajectories are never paired"
        ),
        "metric_strata": metric_strata,
        "paired_common_success_strata": paired_strata,
    }


def _refinement_identity(record: Mapping[str, Any]) -> tuple[str, ...]:
    start = _require_mapping(record["start_identity"], "refinement start")
    policy = _require_mapping(record["policy"], "refinement policy")
    grid = start["grid_index"]
    if not isinstance(grid, Sequence) or len(grid) != 2:
        raise V4_4ArtifactError("refinement grid identity is invalid")
    return (
        str(start["case_id"]),
        str(start["q_sample_id"]),
        f"{int(grid[0])},{int(grid[1])}",
        str(record["mechanism_id"]),
        str(record["scaling_mode"]),
        str(record["path_id"]),
        str(policy["policy_id"]),
    )


def _expected_refinement(
    summaries: Sequence[Mapping[str, Any]], config: Mapping[str, Any]
) -> dict[str, Any]:
    selected = config["study"]["refinement"]
    grids = {tuple(int(value) for value in item) for item in selected["grid_indices"]}
    modes = {str(item) for item in selected["modes"]}
    paths = {str(item) for item in selected["paths"]}
    timesteps = (
        float(config["common"]["base_dt"]),
        *(float(value) for value in config["common"]["refinement_dt"]),
    )
    grouped: dict[tuple[str, ...], dict[float, Mapping[str, Any]]] = {}
    for record in summaries:
        start = _require_mapping(record["start_identity"], "refinement start")
        grid = tuple(int(value) for value in start["grid_index"])
        dt = float(record["dt"])
        if (
            grid not in grids
            or str(record["scaling_mode"]) not in modes
            or str(record["path_id"]) not in paths
            or dt not in timesteps
        ):
            continue
        key = _refinement_identity(record)
        if dt in grouped.setdefault(key, {}):
            raise V4_4ArtifactError("duplicate verifier refinement cell")
        grouped[key][dt] = record

    rows: list[dict[str, Any]] = []
    diverged = 0
    changed = 0
    floor = 1e-12
    for key in sorted(grouped):
        samples = grouped[key]
        if set(samples) != set(timesteps):
            raise V4_4ArtifactError("incomplete verifier refinement triplet")
        coarse, half, quarter = (samples[dt] for dt in timesteps)
        points = [
            _vector(item["final_x"], "refinement final X")
            for item in (coarse, half, quarter)
        ]
        # The exact JSON report records the canonical binary64 distance.
        # Replaying it through a BLAS norm can round adjacent points one ULP
        # differently even when every input and classification agrees.
        coarse_half = math.dist(points[0], points[1])
        half_quarter = math.dist(points[1], points[2])
        ratio = None if half_quarter <= floor else coarse_half / half_quarter
        codes = [str(item["failure_code"]) for item in (coarse, half, quarter)]
        stable = len(set(codes)) == 1
        nonincreasing = half_quarter <= coarse_half + floor
        if not stable:
            classification = "inconclusive_status_changed"
            changed += 1
        elif nonincreasing:
            classification = "stable_nonincreasing_endpoint_change"
        else:
            classification = "refinement_diverged"
            diverged += 1
        rows.append(
            {
                "identity": {
                    "case_id": key[0],
                    "q_sample_id": key[1],
                    "grid_index": [int(value) for value in key[2].split(",")],
                    "mechanism_id": key[3],
                    "scaling_mode": key[4],
                    "path_id": key[5],
                    "policy_id": key[6],
                },
                "run_ids": [str(item["run_id"]) for item in (coarse, half, quarter)],
                "dt": list(timesteps),
                "failure_codes": codes,
                "failure_status_stable": stable,
                "endpoint_x_coarse_half": coarse_half,
                "endpoint_x_half_quarter": half_quarter,
                "successive_error_ratio": ratio,
                "endpoint_change_nonincreasing": nonincreasing,
                "classification": classification,
                "rms_cartesian_error": [
                    float(item["metrics"]["rms_cartesian_error"])
                    for item in (coarse, half, quarter)
                ],
                "terminal_time": [
                    float(item["final_t"]) for item in (coarse, half, quarter)
                ],
            }
        )
    return {
        "schema_version": TRACKING_REFINEMENT_REPORT_SCHEMA,
        "criterion": {
            "endpoint_change": "successive_halving_must_be_nonincreasing",
            "roundoff_floor": floor,
            "status_change": "inconclusive_not_forced_to_common_success",
        },
        "n_triplets": len(rows),
        "n_refinement_diverged": diverged,
        "n_status_changed": changed,
        "records": rows,
    }


def _verify_refinement_report(
    retained: Mapping[str, Any],
    summaries: Sequence[Mapping[str, Any]],
    config: Mapping[str, Any],
) -> dict[str, Any]:
    expected = _expected_refinement(summaries, config)
    if strict_json(retained) != strict_json(expected):
        raise V4_4ArtifactError("tracking refinement report mismatch")
    return expected


def verify_v4_4_tracking_artifact(
    root: Path | str,
    *,
    deep: bool = True,
    deep_stride: int = 1,
) -> dict[str, Any]:
    """Verify one finalized package without trusting its claimed scope or flags."""
    package = Path(root).expanduser().resolve(strict=True)
    if not package.is_dir() or package.is_symlink():
        raise V4_4ArtifactError("tracking package root must be a regular directory")
    if deep_stride < 1:
        raise ValueError("deep_stride must be positive")
    manifest = _read_json(package / "manifest.json")
    if set(manifest) != _MANIFEST_FIELDS:
        raise V4_4ArtifactError("tracking manifest field set mismatch")
    if manifest.get("schema_version") != TRACKING_MANIFEST_SCHEMA:
        raise V4_4ArtifactError("tracking manifest schema mismatch")
    if manifest.get("package_schema_version") != TRACKING_PACKAGE_SCHEMA:
        raise V4_4ArtifactError("tracking package schema mismatch")
    scope = manifest.get("scope")
    if scope not in ("smoke", "study"):
        raise V4_4ArtifactError("tracking manifest scope is invalid")
    assert isinstance(scope, str)
    expected_root = (
        TRACKING_SMOKE_ROOT.as_posix()
        if scope == "smoke"
        else TRACKING_STUDY_ROOT.as_posix()
    )
    if manifest.get("registered_root") != expected_root:
        raise V4_4ArtifactError(
            "tracking registered root disagrees with inferred scope"
        )
    registry = load_mission_registry(_REPO_ROOT)
    if manifest.get("mission_id") != registry.mission_id:
        raise V4_4ArtifactError("tracking mission identity mismatch")
    if expected_root not in registry.result_roots:
        raise V4_4ArtifactError("tracking root is absent from the mission registry")
    if manifest.get("package") != f"v4_4_velocity_tracking_{scope}":
        raise V4_4ArtifactError("tracking package identity mismatch")
    if manifest.get("source_git_dirty") is not False:
        raise V4_4ArtifactError("tracking manifest does not declare clean generation")
    revision = manifest.get("source_git_revision")
    if (
        not isinstance(revision, str)
        or len(revision) not in (40, 64)
        or any(character not in "0123456789abcdef" for character in revision)
    ):
        raise V4_4ArtifactError("tracking generation revision is invalid")

    canonical_config = load_velocity_tracking_experiment()
    retained_config = _read_json(package / "config.json")
    if strict_json(retained_config) != strict_json(canonical_config):
        raise V4_4ArtifactError("tracking retained config differs from frozen config")
    _verify_source_revision(revision, retained_config)
    config = canonical_config
    config_digest = tracking_experiment_digest(config)
    task_bank = _task_bank(config, scope)
    task_digest = sha256(strict_json(task_bank, indent=None).encode("utf-8"))
    if strict_json(_read_json(package / "task_bank.json")) != strict_json(task_bank):
        raise V4_4ArtifactError("tracking retained task bank mismatch")
    if manifest.get("config_digest") != config_digest:
        raise V4_4ArtifactError("tracking manifest config digest mismatch")
    if manifest.get("source_bank_digest") != config["source"]["files_digest"]:
        raise V4_4ArtifactError("tracking source bank digest mismatch")
    if manifest.get("task_bank_digest") != task_digest:
        raise V4_4ArtifactError("tracking task bank digest mismatch")
    identity = _require_mapping(
        manifest.get("production_identity"), "tracking production identity"
    )
    expected_identity = {
        "source_revision": revision,
        "config_digest": config_digest,
        "bank_digest": config["source"]["files_digest"],
        "task_digest": task_digest,
        "campaign_id": f"v4_4_velocity_tracking_{scope}_v1",
    }
    if strict_json(identity) != strict_json(expected_identity):
        raise V4_4ArtifactError("tracking production identity mismatch")
    identity_file = _read_json(package / "production_identity.json")
    expected_identity_file = {
        "mission_id": manifest["mission_id"],
        "registered_root": expected_root,
        "production_identity": expected_identity,
    }
    if strict_json(identity_file) != strict_json(expected_identity_file):
        raise V4_4ArtifactError("tracking production identity file mismatch")
    source_file = _read_json(package / "source_lock.json")
    expected_source_file = {
        "source": dict(config["source"]),
        "contracts": dict(config["contract"]),
        **expected_identity_file,
    }
    if strict_json(source_file) != strict_json(expected_source_file):
        raise V4_4ArtifactError("tracking source lock file mismatch")

    shards = _expected_shards(config, scope)
    inventory = _inventory(
        package,
        manifest,
        shards,
        max_metadata_bytes=int(config["storage"]["max_metadata_bytes"]),
        max_shard_bytes=int(config["storage"]["max_trajectory_shard_bytes"]),
        max_entries=int(config["storage"]["max_package_entries"]),
    )
    inventory_sizes = {str(row["path"]): int(row["byte_count"]) for row in inventory}
    max_trajectory_bytes = int(config["storage"]["max_trajectory_shard_bytes"])
    for shard_id, relative in shards.items():
        if shard_id.startswith("case::") and (
            inventory_sizes.get(relative, max_trajectory_bytes + 1)
            > max_trajectory_bytes
        ):
            raise V4_4ArtifactError(
                "tracking trajectory shard exceeds the frozen byte ceiling"
            )
    _verify_resume(package, manifest=manifest, shards=shards)

    case_ids = tuple(str(item) for item in config[scope]["case_ids"])
    if manifest.get("case_ids") != list(case_ids) or manifest.get("n_cases") != len(
        case_ids
    ):
        raise V4_4ArtifactError("tracking manifest case bank mismatch")
    grids = tuple(
        (int(item[0]), int(item[1])) for item in config[scope]["grid_indices"]
    )
    effective_contract = load_effective_tracking_contract()
    arms_by_case = _resolved_arms(case_ids) if deep else {}
    summaries: list[dict[str, Any]] = []
    expected_shard_count = _trajectory_expected_count(config, scope)
    mechanism_ids = tuple(str(item) for item in config["common"]["mechanisms"])
    for case_id in case_ids:
        starts = load_tracking_starts((case_id,), grids)
        all_specs = [
            spec
            for _start, spec in iter_tracking_run_specs(
                config, scope=scope, starts=starts
            )
        ]
        for mechanism_id in mechanism_ids:
            expected_specs = [
                spec for spec in all_specs if spec.mechanism_id == mechanism_id
            ]
            if len(expected_specs) != expected_shard_count:
                raise V4_4ArtifactError(
                    "reconstructed tracking shard denominator mismatch"
                )
            shard_id = f"case::{case_id}::mechanism::{mechanism_id}"
            records = iter(_iter_gzip(package / shards[shard_id]))
            for spec in expected_specs:
                try:
                    record = next(records)
                except StopIteration as exc:
                    raise V4_4ArtifactError(
                        "tracking trajectory shard is truncated"
                    ) from exc
                plant = None
                if deep:
                    arm = arms_by_case[case_id][spec.mechanism_id]
                    plant = OperatingBranchTrackingPlant(arm.robot)
                summaries.append(
                    _verify_result(
                        record,
                        spec=spec,
                        effective_contract=effective_contract,
                        plant=plant,
                        deep_stride=deep_stride,
                    )
                )
            try:
                next(records)
            except StopIteration:
                pass
            else:
                raise V4_4ArtifactError(
                    "tracking trajectory shard has undeclared extra rows"
                )

    expected_total = int(config[scope]["expected_base_runs"])
    if scope == "study":
        expected_total += int(config[scope]["refinement"]["expected_additional_runs"])
    if len(summaries) != expected_total:
        raise V4_4ArtifactError("tracking full matrix denominator mismatch")
    run_ids = [str(record["run_id"]) for record in summaries]
    if len(set(run_ids)) != len(run_ids):
        raise V4_4ArtifactError("tracking full matrix has duplicate run ids")

    retained_summaries = _iter_counted_gzip(
        package / "summaries.jsonl.gz",
        max_records=len(summaries),
        require_exact=True,
        max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
    )
    for expected, retained in zip(summaries, retained_summaries, strict=True):
        if strict_json(retained) != strict_json(expected):
            raise V4_4ArtifactError("tracking raw/summary record mismatch")
    expected_failures = [
        record for record in summaries if record["failure_code"] != "ok"
    ]
    retained_failures = _iter_counted_gzip(
        package / "failures.jsonl.gz",
        max_records=len(expected_failures),
        require_exact=True,
        max_record_bytes=int(config["storage"]["max_jsonl_record_bytes"]),
    )
    for expected, retained in zip(expected_failures, retained_failures, strict=True):
        if strict_json(retained) != strict_json(expected):
            raise V4_4ArtifactError("tracking failure ledger mismatch")

    aggregate = _aggregate(summaries, config=config, scope=scope)
    retained_aggregate = _read_json(package / "aggregate.json")
    if strict_json(retained_aggregate) != strict_json(aggregate):
        raise V4_4ArtifactError("tracking aggregate mismatch")
    all_starts = load_tracking_starts(case_ids, grids)
    selection = tracking_selection_record(config, scope=scope, starts=all_starts)
    if strict_json(_read_json(package / "selection.json")) != strict_json(selection):
        raise V4_4ArtifactError("tracking selection record mismatch")

    validation: dict[str, Any] = {
        "schema_version": TRACKING_VALIDATION_SCHEMA,
        "scope": scope,
        "expected_runs": aggregate["n_runs"],
        "observed_runs": len(summaries),
        "unique_run_ids": len(set(run_ids)),
        "n_typed_terminal_outcomes": len(expected_failures),
        "n_silent_drops": 0,
        "all_declared_cases_present": len(case_ids),
        "raw_trajectory_rows_equal_summary_rows": True,
        "source_lock": dict(config["source"]),
        **expected_identity_file,
    }
    refinement: dict[str, Any] | None = None
    if scope == "study":
        refinement = _verify_refinement_report(
            _read_json(package / "refinement.json"), summaries, config
        )
        validation["refinement"] = {
            key: refinement[key]
            for key in (
                "n_triplets",
                "n_refinement_diverged",
                "n_status_changed",
            )
        }
    if strict_json(_read_json(package / "validation.json")) != strict_json(validation):
        raise V4_4ArtifactError("tracking validation report mismatch")

    for key, expected in (
        ("n_runs", aggregate["n_runs"]),
        ("n_typed_terminal_outcomes", aggregate["n_typed_terminal_outcomes"]),
        ("retained_step_records", aggregate["retained_step_records"]),
    ):
        if manifest.get(key) != expected:
            raise V4_4ArtifactError(f"tracking manifest {key} mismatch")
    if manifest.get("resume_ledger_status") != "superseded_by_atomic_manifest":
        raise V4_4ArtifactError("tracking manifest resume disposition mismatch")
    return {
        "package": manifest["package"],
        "scope": scope,
        "source_git_revision": revision,
        "files_digest": manifest["files_digest"],
        "n_cases": len(case_ids),
        "n_runs": aggregate["n_runs"],
        "retained_step_records": aggregate["retained_step_records"],
        "n_typed_terminal_outcomes": aggregate["n_typed_terminal_outcomes"],
        "deep_live_geometry": deep,
        "deep_stride": deep_stride if deep else None,
        "refinement": (
            None
            if refinement is None
            else {
                "n_triplets": refinement["n_triplets"],
                "n_refinement_diverged": refinement["n_refinement_diverged"],
                "n_status_changed": refinement["n_status_changed"],
            }
        ),
    }


__all__ = [
    "TRACKING_AGGREGATE_SCHEMA",
    "TRACKING_MANIFEST_SCHEMA",
    "TRACKING_PACKAGE_SCHEMA",
    "TRACKING_REFINEMENT_REPORT_SCHEMA",
    "TRACKING_TASK_BANK_SCHEMA",
    "TRACKING_VALIDATION_SCHEMA",
    "verify_v4_4_tracking_case_shard",
    "verify_v4_4_tracking_artifact",
]
