"""Independent scientific replay for V4.6 integrated application artifacts.

The production analysis module is intentionally not used here.  This audit
reconstructs trial identities, shared physical witnesses, normalized metrics,
paired joins, and denominator summaries from the retained child records.
Transport hydration and the already-independent V4.4/V4.5 numerical replay
utilities are reused where their frozen contracts apply.
"""

from __future__ import annotations

import gzip
import hashlib
import math
import os
import subprocess
from collections import Counter, deque
from collections.abc import Generator, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from itertools import islice
from multiprocessing import get_context
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    inventory_digest,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.audits.v4_4_tracking_artifact import (
    _verify_result as _verify_tracking_result,
)
from inequality_mechanisms.audits.v4_5_potential_flow_artifact import (
    V4_5PotentialFlowArtifactError,
    verify_potential_flow_trajectory_records,
)
from inequality_mechanisms.audits.v4_production_guard import (
    RESUME_LEDGER_NAME,
    load_mission_registry,
    sha256_file,
)
from inequality_mechanisms.benchmarks.ompl_process_worker_v4_2c import request_digest
from inequality_mechanisms.experiments.v4.integrated_application import ArmTaskEnvelope
from inequality_mechanisms.experiments.v4.integrated_application_artifact import (
    INTEGRATED_APPLICATION_AGGREGATE_SCHEMA,
    INTEGRATED_APPLICATION_CALIBRATION_SCHEMA,
    INTEGRATED_APPLICATION_ENVIRONMENT_SCHEMA,
    INTEGRATED_APPLICATION_MANIFEST_SCHEMA,
    INTEGRATED_APPLICATION_PACKAGE_SCHEMA,
    INTEGRATED_APPLICATION_SELECTION_SCHEMA,
    INTEGRATED_APPLICATION_TASK_BANK_SCHEMA,
    INTEGRATED_APPLICATION_VALIDATION_SCHEMA,
    MAX_INTEGRATED_JSONL_RECORD_BYTES,
    MAX_INTEGRATED_METADATA_BYTES,
    MAX_INTEGRATED_PACKAGE_ENTRIES,
    MAX_INTEGRATED_SHARD_BYTES,
    expected_integrated_application_shards,
    integrated_application_campaign_inputs,
    integrated_application_task_bank,
    iter_integrated_ompl_records,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    INTEGRATED_CALIBRATION_REL,
    INTEGRATED_EVALUATION_DEFAULTS_REL,
    INTEGRATED_EVALUATION_REL,
    integrated_evaluation_digest,
    load_integrated_calibration_report,
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    COMMON_BOUNDARY_MESSAGE,
    TRACKING_SPEED_FACTOR,
    IntegratedMotionTask,
    load_integrated_tracking_reference,
    snapshot_at_shared_q,
)
from inequality_mechanisms.experiments.v4.integrated_ompl import (
    iter_integrated_ompl_requests,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    BANK_REL,
    load_integrated_task_bank,
    validate_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    SMOKE_ROOT,
    STUDY_ROOT,
    IntegratedTaskShard,
    integrated_task_shards,
    iter_hydrated_envelopes,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
    arms_for_realized,
)
from inequality_mechanisms.flows.records import FLOW_RESULT_SCHEMA
from inequality_mechanisms.tracking.cartesian import TrackingPolicy, TrackingRunSpec
from inequality_mechanisms.transmission_geometry import geometry_snapshot
from inequality_mechanisms.visualization.v4.integrated_application import (
    integrated_application_block_html,
    integrated_application_view_assets,
    integrated_application_view_index,
    integrated_application_view_shard_paths,
    verify_integrated_application_block_view,
)

TRIAL_SCHEMA = "v4.6.integrated_trial.v1"
PAIRED_TASK_SCHEMA = "v4.6.integrated_paired_task.v1"
BANK_SUMMARY_SCHEMA = "v4.6.integrated_bank_summary.v1"
MAX_INTEGRATED_REPLAY_WORKERS = 8

_ARMS = tuple(FROZEN_MECHANISM_IDS)
_FOURBAR = "fourbar"
_GEARBOX = "span_matched_gearbox"
_POLICY_CELLS = (
    ("planning", "dijkstra"),
    ("planning", "astar"),
    ("tracking", "dls_0_05_uniform_scale"),
    ("force", "unit_task_direction"),
    ("flow", "u_euclidean"),
    ("flow", "q_euclidean"),
    ("flow", "u_covariant_q_control"),
)
_TRIAL_IDENTITY_FIELDS = (
    "bank_digest",
    "task_id",
    "case_or_pair_id",
    "arm_id",
    "column_id",
    "policy_id",
    "config_digest",
)
_TRIAL_FIELDS = {
    "schema_version",
    "trial_id",
    *_TRIAL_IDENTITY_FIELDS,
    "status",
    "result",
}
_ATOL = 2e-9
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
    "calibration_sha256",
    "n_case_tasks",
    "n_envelopes",
    "n_trials",
    "n_ompl_attempts",
    "resume_ledger_status",
    "n_files",
    "files",
    "files_digest",
}


class V4_6IntegratedApplicationArtifactError(ValueError):
    """The V4.6 package is incomplete, misbound, or scientifically altered."""


def _registered_root(scope: str) -> str:
    if scope == "smoke":
        return SMOKE_ROOT.as_posix()
    if scope == "study":
        return STUDY_ROOT.as_posix()
    raise V4_6IntegratedApplicationArtifactError("integrated package scope is invalid")


def _read_bounded_json(path: Path, *, label: str) -> Mapping[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise V4_6IntegratedApplicationArtifactError(f"{label} is not a regular file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_INTEGRATED_METADATA_BYTES + 1)
    if len(raw) > MAX_INTEGRATED_METADATA_BYTES:
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} exceeds its byte ceiling"
        )
    try:
        value = read_json_text(raw.decode("utf-8"))
    except (UnicodeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} is not strict JSON"
        ) from exc
    return _mapping(value, label)


def _iter_bounded_gzip(
    path: Path, *, max_records: int = 2_000_000
) -> Iterator[dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        raise V4_6IntegratedApplicationArtifactError(
            "integrated data shard is not a regular file"
        )
    if path.stat().st_size > MAX_INTEGRATED_SHARD_BYTES:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated data shard exceeds its byte ceiling"
        )
    try:
        with gzip.open(path, "rb") as stream:
            lines = iter(
                lambda: stream.readline(MAX_INTEGRATED_JSONL_RECORD_BYTES + 1), b""
            )
            for index, line in enumerate(lines):
                if index >= max_records:
                    raise V4_6IntegratedApplicationArtifactError(
                        "integrated data shard exceeds its record ceiling"
                    )
                if len(line) > MAX_INTEGRATED_JSONL_RECORD_BYTES:
                    raise V4_6IntegratedApplicationArtifactError(
                        "integrated data record exceeds its byte ceiling"
                    )
                value = read_json_text(line.decode("utf-8"))
                yield dict(_mapping(value, "integrated data record"))
    except (OSError, UnicodeError, ValueError) as exc:
        if isinstance(exc, V4_6IntegratedApplicationArtifactError):
            raise
        raise V4_6IntegratedApplicationArtifactError(
            "unable to read integrated data shard"
        ) from exc


def _inventory(
    root: Path,
    *,
    manifest: Mapping[str, Any],
    shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    actual: set[str] = set()
    stack = [root]
    entries = 0
    while stack:
        directory = stack.pop()
        with os.scandir(directory) as stream:
            for entry in stream:
                entries += 1
                if entries > MAX_INTEGRATED_PACKAGE_ENTRIES:
                    raise V4_6IntegratedApplicationArtifactError(
                        "integrated package exceeds its entry ceiling"
                    )
                path = Path(entry.path)
                if entry.is_symlink():
                    raise V4_6IntegratedApplicationArtifactError(
                        "integrated package contains a symlink"
                    )
                if entry.is_dir(follow_symlinks=False):
                    stack.append(path)
                elif entry.is_file(follow_symlinks=False):
                    actual.add(path.relative_to(root).as_posix())
                else:
                    raise V4_6IntegratedApplicationArtifactError(
                        "integrated package contains a non-regular member"
                    )
    expected = set(shards.values()) | {RESUME_LEDGER_NAME}
    if actual != expected:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated package member inventory changed"
        )
    records: list[dict[str, Any]] = []
    for relative in sorted(actual - {"manifest.json"}):
        path = root / relative
        ceiling = (
            MAX_INTEGRATED_SHARD_BYTES
            if relative.endswith(".jsonl.gz")
            else MAX_INTEGRATED_METADATA_BYTES
        )
        if relative.startswith("views/") and relative.endswith(".json"):
            ceiling = 4_250_000
        byte_count = path.stat().st_size
        if byte_count > ceiling:
            raise V4_6IntegratedApplicationArtifactError(
                f"integrated member exceeds its byte ceiling: {relative}"
            )
        records.append(
            {
                "path": relative,
                "sha256": sha256_file(path, max_bytes=ceiling),
                "byte_count": byte_count,
            }
        )
    if (
        manifest.get("files") != records
        or manifest.get("n_files") != len(records)
        or manifest.get("files_digest") != inventory_digest(records)
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "manifest inventory or digest changed"
        )
    return records


def _verify_resume(
    root: Path,
    *,
    manifest: Mapping[str, Any],
    shards: Mapping[str, str],
    identity: Mapping[str, Any],
) -> None:
    resume = _read_bounded_json(
        root / RESUME_LEDGER_NAME, label="integrated resume journal"
    )
    expected_shards = [
        {"shard_id": shard_id, "path": relative}
        for shard_id, relative in sorted(shards.items())
    ]
    if (
        resume.get("mission_id") != manifest.get("mission_id")
        or resume.get("registered_root") != manifest.get("registered_root")
        or resume.get("package_status") != "incomplete"
        or resume.get("identity") != identity
        or resume.get("expected_shards") != expected_shards
        or resume.get("pending_shard") is not None
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "finalized package resume provenance changed"
        )
    completed = resume.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated completed-shard ledger is invalid"
        )
    expected_completed = {
        shard_id: relative
        for shard_id, relative in shards.items()
        if relative != "manifest.json"
    }
    observed: dict[str, Mapping[str, Any]] = {}
    for value in completed:
        row = _mapping(value, "integrated completed shard")
        shard_id = row.get("shard_id")
        relative = row.get("path")
        if (
            not isinstance(shard_id, str)
            or shard_id in observed
            or expected_completed.get(shard_id) != relative
            or not isinstance(relative, str)
            or row.get("sha256")
            != sha256_file(
                root / relative,
                max_bytes=(
                    MAX_INTEGRATED_SHARD_BYTES
                    if relative.endswith(".jsonl.gz")
                    else 4_250_000
                    if relative.startswith("views/") and relative.endswith(".json")
                    else MAX_INTEGRATED_METADATA_BYTES
                ),
            )
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "integrated completed-shard identity or hash changed"
            )
        observed[shard_id] = row
    if set(observed) != set(expected_completed):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated completed-shard ledger is incomplete"
        )


def _git_bytes(repo_root: Path, *args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=repo_root,
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            f"source Git lookup failed: git {' '.join(args)}"
        ) from exc


def _verify_source_revision(
    repo_root: Path,
    revision: str,
    *,
    retained_bank: Mapping[str, Any],
    retained_config: Mapping[str, Any],
) -> None:
    _git_bytes(repo_root, "cat-file", "-e", f"{revision}^{{commit}}")
    for relative, retained in (
        (BANK_REL.as_posix(), retained_bank),
        (INTEGRATED_EVALUATION_REL.as_posix(), retained_config),
    ):
        committed = read_json_text(
            _git_bytes(repo_root, "show", f"{revision}:{relative}").decode("utf-8")
        )
        if strict_json(committed) != strict_json(retained):
            raise V4_6IntegratedApplicationArtifactError(
                f"retained {relative} differs from the generation revision"
            )
    for relative in (
        "src/inequality_mechanisms/experiments/v4/integrated_application.py",
        "src/inequality_mechanisms/experiments/v4/integrated_application_artifact.py",
        "src/inequality_mechanisms/analysis/v4/integrated_application.py",
        "src/inequality_mechanisms/audits/v4_6_integrated_application_artifact.py",
        "src/inequality_mechanisms/visualization/v4/integrated_application.py",
    ):
        _git_bytes(repo_root, "cat-file", "-e", f"{revision}:{relative}")


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        raise V4_6IntegratedApplicationArtifactError(f"{label} must be an object")
    return value


def _finite(value: Any, label: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise V4_6IntegratedApplicationArtifactError(f"{label} must be finite")
    return float(value)


def _vector(value: Any, label: str, *, size: int = 2) -> NDArray[np.float64]:
    try:
        vector = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} must be a finite vector"
        ) from exc
    if vector.shape != (size,) or not np.all(np.isfinite(vector)):
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} must be a finite {size}-vector"
        )
    return vector


def _matrix(
    value: Any, label: str, *, shape: tuple[int, int] = (2, 2)
) -> NDArray[np.float64]:
    try:
        matrix = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} must be a finite matrix"
        ) from exc
    if matrix.shape != shape or not np.all(np.isfinite(matrix)):
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} must be a finite {shape[0]}-by-{shape[1]} matrix"
        )
    return matrix


def _close(actual: Any, expected: Any, label: str, *, atol: float = _ATOL) -> None:
    try:
        left = np.asarray(actual, dtype=np.float64)
        right = np.asarray(expected, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(f"{label} is not numeric") from exc
    if (
        left.shape != right.shape
        or not np.all(np.isfinite(left))
        or not np.all(np.isfinite(right))
        or not np.allclose(left, right, rtol=1e-9, atol=atol)
    ):
        raise V4_6IntegratedApplicationArtifactError(f"{label} changed")


def _path_length(values: NDArray[np.float64]) -> float:
    return (
        0.0
        if len(values) < 2
        else float(np.linalg.norm(np.diff(values, axis=0), axis=1).sum())
    )


def _expected_boundary_scope(code: Any, message: Any) -> str | None:
    if code != "domain_boundary_exit":
        return None
    return (
        "common_q_domain"
        if message == COMMON_BOUNDARY_MESSAGE
        else "branch_certificate"
    )


def _trial_identity(record: Mapping[str, Any]) -> dict[str, str]:
    identity: dict[str, str] = {}
    for field in _TRIAL_IDENTITY_FIELDS:
        value = record.get(field)
        if not isinstance(value, str) or not value:
            raise V4_6IntegratedApplicationArtifactError(
                "integrated trial identity is incomplete"
            )
        identity[field] = value
    return identity


def _trial_id(identity: Mapping[str, str]) -> str:
    return hashlib.sha256(
        strict_json(dict(identity), indent=None).encode("utf-8")
    ).hexdigest()


def _task(task_row: Mapping[str, Any]) -> IntegratedMotionTask:
    try:
        return IntegratedMotionTask.from_bank_row(task_row)
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated physical task row is invalid"
        ) from exc


def _verify_trace(
    trajectory: Any,
    *,
    task: IntegratedMotionTask,
    label: str,
    expected_cost: Any,
) -> None:
    trace = _mapping(trajectory, f"{label} trajectory")
    if set(trace) != {
        "u",
        "q",
        "x",
        "path_length_u",
        "path_length_q",
        "path_length_x",
    }:
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} trajectory fields changed"
        )
    arrays: dict[str, NDArray[np.float64]] = {}
    for coordinate in ("u", "q", "x"):
        try:
            values = np.asarray(trace[coordinate], dtype=np.float64)
        except (TypeError, ValueError) as exc:
            raise V4_6IntegratedApplicationArtifactError(
                f"{label} {coordinate} trace is invalid"
            ) from exc
        if (
            values.ndim != 2
            or values.shape[1] != 2
            or values.shape[0] == 0
            or not np.all(np.isfinite(values))
        ):
            raise V4_6IntegratedApplicationArtifactError(
                f"{label} {coordinate} trace is invalid"
            )
        arrays[coordinate] = values
    if len({len(values) for values in arrays.values()}) != 1:
        raise V4_6IntegratedApplicationArtifactError(
            f"{label} coordinate trace lengths changed"
        )
    _close(arrays["q"][0], task.q_start, f"{label} Q start")
    _close(arrays["q"][-1], task.q_goal, f"{label} Q goal")
    _close(arrays["x"][0], task.x_start, f"{label} X start")
    _close(arrays["x"][-1], task.x_goal, f"{label} X goal")
    q = arrays["q"]
    expected_x = np.column_stack(
        (
            np.cos(q[:, 0]) + np.cos(q[:, 0] + q[:, 1]),
            np.sin(q[:, 0]) + np.sin(q[:, 0] + q[:, 1]),
        )
    )
    _close(arrays["x"], expected_x, f"{label} forward kinematics", atol=1e-9)
    for coordinate, values in arrays.items():
        _close(
            trace[f"path_length_{coordinate}"],
            _path_length(values),
            f"{label} {coordinate} path length",
        )
    _close(expected_cost, trace["path_length_u"], f"{label} actuator objective")


def _verify_planning(record: Mapping[str, Any], *, task: IntegratedMotionTask) -> None:
    result = _mapping(record["result"], "planning result")
    status = record["status"]
    if result.get("status") != status or status not in {"success", "unsolved"}:
        raise V4_6IntegratedApplicationArtifactError(
            "planning status differs from its retained result"
        )
    for key in ("expanded", "generated", "reopened_or_stale"):
        if type(result.get(key)) is not int or int(result[key]) < 0:
            raise V4_6IntegratedApplicationArtifactError(
                f"planning {key} is not a nonnegative integer"
            )
    for key in (
        "base_candidate_topology_digest",
        "base_admitted_topology_digest",
    ):
        value = result.get(key)
        if not isinstance(value, str) or len(value) != 64:
            raise V4_6IntegratedApplicationArtifactError(
                "planning topology identity is invalid"
            )
    if status != "success":
        if (
            result.get("objective_cost") is not None
            or result.get("trajectory") is not None
            or result.get("path_node_ids") != []
            or "reached_q" in result
            or "q_goal_residual" in result
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "unsolved planning row retains a fabricated optimum"
            )
        return
    cost = _finite(result.get("objective_cost"), "planning objective")
    if cost < 0.0:
        raise V4_6IntegratedApplicationArtifactError(
            "planning objective must be nonnegative"
        )
    _verify_trace(
        result.get("trajectory"),
        task=task,
        label="planning",
        expected_cost=cost,
    )
    _close(result.get("reached_q"), task.q_goal, "planning reached Q")
    residual = _finite(result.get("q_goal_residual"), "planning goal residual")
    if residual < 0.0 or residual > 1e-8:
        raise V4_6IntegratedApplicationArtifactError(
            "planning goal residual is outside the exact-goal tolerance"
        )


def _verify_direct_reference(
    value: Mapping[str, Any], *, task: IntegratedMotionTask
) -> None:
    status = value.get("status")
    if status == "success":
        cost = _finite(value.get("objective_cost"), "direct planning objective")
        if cost < 0.0:
            raise V4_6IntegratedApplicationArtifactError(
                "direct planning objective must be nonnegative"
            )
        _verify_trace(
            value.get("trajectory"),
            task=task,
            label="direct planning",
            expected_cost=cost,
        )
    elif status == "unavailable_local_motion":
        if (
            value.get("objective_cost") is not None
            or value.get("trajectory") is not None
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "unavailable direct planning reference retains a fabricated path"
            )
    else:
        raise V4_6IntegratedApplicationArtifactError(
            "direct planning reference status changed"
        )


def _tracking_spec(
    result: Mapping[str, Any],
    *,
    record: Mapping[str, Any],
    task: IntegratedMotionTask,
) -> TrackingRunSpec:
    tracking = _mapping(result.get("tracking"), "tracking result")
    policy = _mapping(tracking.get("policy"), "tracking policy")
    if policy != {
        "policy_id": "damped_least_squares__uniform_scale__damping_0.05",
        "ik_policy": "damped_least_squares",
        "rate_policy": "uniform_scale",
        "damping": 0.05,
    }:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated tracking policy changed"
        )
    if (
        tracking.get("mechanism_id") != record["arm_id"]
        or tracking.get("scaling_mode") != "common_physical"
        or tracking.get("path_id") != task.path_id
        or tracking.get("run_id") != record["trial_id"]
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "tracking run identity or common path changed"
        )
    start_identity = _mapping(tracking.get("start_identity"), "tracking start identity")
    if (
        start_identity.get("case_id") != record["case_or_pair_id"]
        or start_identity.get("physical_task_id") != task.task_id
        or start_identity.get("q_sample_id") != f"{task.task_id}/goal"
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "tracking shared physical witness changed"
        )
    _close(tracking.get("start_x"), task.x_goal, "tracking start X")
    if (
        not math.isclose(
            _finite(result.get("reference_speed_factor"), "reference speed factor"),
            TRACKING_SPEED_FACTOR,
            rel_tol=0.0,
            abs_tol=0.0,
        )
        or tracking.get("scale_anchor_mechanism") != "identity_on_shared_q"
        or tracking.get("duration") != 1.0
        or tracking.get("kp") != 5.0
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "tracking common physical controller contract changed"
        )
    isotropic = _mapping(tracking.get("isotropic_speeds"), "tracking speed anchor")
    if set(isotropic) != {"identity_on_shared_q"}:
        raise V4_6IntegratedApplicationArtifactError("tracking speed anchor changed")
    return TrackingRunSpec(
        run_id=str(record["trial_id"]),
        mechanism_id=str(record["arm_id"]),
        mode="common_physical",
        path_id=task.path_id,
        start_identity=dict(start_identity),
        start_u=tuple(_vector(tracking.get("start_u"), "tracking start U")),
        start_x=task.x_goal,
        isotropic_speeds={
            "identity_on_shared_q": _finite(
                isotropic["identity_on_shared_q"], "tracking identity speed"
            )
        },
        policy=TrackingPolicy(
            ik_policy="damped_least_squares",
            rate_policy="uniform_scale",
            damping=0.05,
        ),
        dt=_finite(tracking.get("dt"), "tracking dt"),
        duration=1.0,
        kp=5.0,
    )


def _verify_tracking(record: Mapping[str, Any], *, task: IntegratedMotionTask) -> None:
    result = _mapping(record["result"], "tracking payload")
    tracking = _mapping(result.get("tracking"), "tracking result")
    if record["status"] != tracking.get("failure_code"):
        raise V4_6IntegratedApplicationArtifactError("tracking terminal status changed")
    if result.get("boundary_scope") != _expected_boundary_scope(
        tracking.get("failure_code"), tracking.get("failure_message")
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "tracking boundary attribution changed"
        )
    spec = _tracking_spec(result, record=record, task=task)
    capability = _mapping(
        _mapping(result.get("terminal_velocity"), "terminal velocity").get(
            "capability"
        ),
        "terminal velocity capability",
    )
    _close(capability.get("q"), task.q_goal, "terminal velocity Q witness")
    _close(capability.get("x"), task.x_goal, "terminal velocity X witness")
    directions = _mapping(capability.get("directions"), "terminal velocity directions")
    _close(directions.get("task"), task.direction, "terminal velocity direction")
    j_g = _matrix(capability.get("j_g"), "terminal velocity J_g")
    j_f = _matrix(capability.get("j_f"), "terminal velocity J_f")
    j_xu = _matrix(capability.get("j_xu"), "terminal velocity J_xu")
    _close(j_xu, j_f @ j_g, "terminal velocity composite Jacobian")
    try:
        _verify_tracking_result(
            tracking,
            spec=spec,
            effective_contract=load_integrated_tracking_reference(),
            plant=None,
            deep_stride=1,
        )
    except (V4_4ArtifactError, KeyError, TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated tracking algebra or metrics changed"
        ) from exc


def _rank_report(
    report_value: Any,
    matrix: NDArray[np.float64],
    label: str,
) -> None:
    report = _mapping(report_value, label)
    if report.get("shape") != list(matrix.shape):
        raise V4_6IntegratedApplicationArtifactError(f"{label} shape changed")
    tolerance = _finite(report.get("tolerance"), f"{label} tolerance")
    singulars = np.linalg.svd(matrix, compute_uv=False)
    rank = int(np.count_nonzero(singulars > tolerance))
    required = min(matrix.shape)
    if (
        report.get("rank") != rank
        or report.get("required_full_rank") != required
        or report.get("full_rank") is not (rank == required)
    ):
        raise V4_6IntegratedApplicationArtifactError(f"{label} decision changed")


def _rank_physical_status(report: Mapping[str, Any]) -> str:
    rank = int(report["rank"])
    required = int(report["required_full_rank"])
    if rank == 0:
        return "bounded_zero_rank"
    if rank < required:
        return "bounded_rank_deficient"
    condition = report.get("condition_number")
    if condition is not None and float(condition) >= 1e6:
        return "near_singular"
    return "regular"


def _verify_live_rank(
    retained_value: Any, live_value: Mapping[str, Any], label: str
) -> None:
    retained = _mapping(retained_value, label)
    for key in ("shape", "rank", "required_full_rank", "full_rank"):
        if retained.get(key) != live_value.get(key):
            raise V4_6IntegratedApplicationArtifactError(f"{label} {key} changed")
    tolerance = _finite(retained.get("tolerance"), f"{label} tolerance")
    live_tolerance = _finite(live_value.get("tolerance"), f"{label} live tolerance")
    if not math.isclose(tolerance, live_tolerance, rel_tol=1e-12, abs_tol=0.0):
        raise V4_6IntegratedApplicationArtifactError(f"{label} tolerance changed")
    if _rank_physical_status(retained) != _rank_physical_status(live_value):
        raise V4_6IntegratedApplicationArtifactError(f"{label} physical status changed")


def _verify_force(record: Mapping[str, Any], *, task: IntegratedMotionTask) -> None:
    result = _mapping(record["result"], "force result")
    identity = _mapping(result.get("witness_identity"), "force witness identity")
    if (
        identity.get("case_or_pair_id") != record["case_or_pair_id"]
        or identity.get("task_id") != task.task_id
        or identity.get("arm_id") != record["arm_id"]
        or not isinstance(identity.get("branch_id"), str)
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "force witness belongs to another case, task, arm, or branch"
        )
    _close(result.get("q"), task.q_goal, "force Q witness")
    _close(result.get("x"), task.x_goal, "force X witness")
    direction = _vector(result.get("direction"), "force direction")
    _close(direction, task.direction, "force task direction")
    j_g = _matrix(result.get("j_g"), "force J_g")
    j_f = _matrix(result.get("j_f"), "force J_f")
    j_xu = _matrix(result.get("j_xu"), "force J_xu")
    _close(j_xu, j_f @ j_g, "force composite Jacobian")
    reports = _mapping(result.get("rank_reports"), "force rank reports")
    if set(reports) != {"u_to_q", "q_to_x", "u_to_x"}:
        raise V4_6IntegratedApplicationArtifactError(
            "force rank-report inventory changed"
        )
    _rank_report(reports["u_to_q"], j_g, "force U-to-Q rank")
    _rank_report(reports["q_to_x"], j_f, "force Q-to-X rank")
    _rank_report(reports["u_to_x"], j_xu, "force U-to-X rank")
    effort = j_xu.T @ direction
    _close(result.get("unit_force_actuator_effort"), effort, "unit-force effort")
    utilization = np.abs(effort)
    _close(
        result.get("unit_force_effort_utilization"),
        utilization,
        "unit-force utilization",
    )
    _close(
        result.get("unit_force_peak_effort_utilization"),
        float(np.max(utilization)),
        "unit-force peak utilization",
    )
    capacity = _mapping(result.get("directional_capacity"), "directional capacity")
    if record["status"] != capacity.get("status"):
        raise V4_6IntegratedApplicationArtifactError(
            "force status differs from directional capacity"
        )
    nonzero = np.abs(effort) > 0.0
    expected_capacity = (
        math.inf
        if not np.any(nonzero)
        else float(np.min(1.0 / np.abs(effort[nonzero])))
    )
    if math.isfinite(expected_capacity):
        if capacity.get("status") != "finite":
            raise V4_6IntegratedApplicationArtifactError(
                "finite directional force capacity was reclassified"
            )
        _close(capacity.get("value"), expected_capacity, "directional force capacity")
    elif capacity.get("status") != "unbounded" or capacity.get("value") is not None:
        raise V4_6IntegratedApplicationArtifactError(
            "unbounded directional force capacity was reclassified"
        )


def _flow_records(result_value: Any) -> list[dict[str, Any]]:
    result = dict(_mapping(deepcopy(result_value), "flow result"))
    result.pop("boundary_scope", None)
    states_value = result.pop("states", None)
    steps_value = result.pop("steps", None)
    terminal_event = result.pop("terminal_event", None)
    if not isinstance(states_value, list) or not isinstance(steps_value, list):
        raise V4_6IntegratedApplicationArtifactError(
            "flow result does not retain all raw states and steps"
        )
    spec = deepcopy(dict(_mapping(result.get("spec"), "flow spec")))
    source = dict(_mapping(spec.get("source_identity"), "flow source identity"))
    source["run_kind"] = "integrated_primary"
    spec["source_identity"] = source
    result["spec"] = spec
    result["retained_state_records"] = len(states_value)
    result["retained_step_records"] = len(steps_value)

    def envelope(kind: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "schema_version": "v4.5.potential_flow.trajectory_record.v1",
            "record_kind": kind,
            "run_id": spec["run_id"],
            "case_id": spec["case_id"],
            "mechanism_id": spec["mechanism_id"],
            "potential_id": spec["potential_id"],
            "policy_id": spec["policy_id"],
            "run_kind": "integrated_primary",
            "dt": spec["dt"],
            "payload": dict(payload),
        }

    records = [envelope("attempt_summary", result)]
    records.extend(
        envelope("state", _mapping(row, "flow state")) for row in states_value
    )
    records.extend(envelope("step", _mapping(row, "flow step")) for row in steps_value)
    records.append(envelope("terminal_event", _mapping(terminal_event, "flow event")))
    return records


def _verify_flow(
    record: Mapping[str, Any],
    *,
    task: IntegratedMotionTask,
    live_robot: Any | None,
    deep_stride: int,
    expected_source_identity: Mapping[str, Any] | None = None,
) -> None:
    result = _mapping(record["result"], "flow result")
    if (
        result.get("schema_version") != FLOW_RESULT_SCHEMA
        or record["status"] != result.get("terminal_code")
        or result.get("run_id") != record["trial_id"]
        or result.get("mechanism_id") != record["arm_id"]
        or result.get("arm_id") != record["arm_id"]
        or result.get("case_id") != record["case_or_pair_id"]
        or result.get("potential_id") != "phi_x"
        or result.get("policy_id") != record["policy_id"]
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "flow envelope identity or terminal status changed"
        )
    if result.get("boundary_scope") != _expected_boundary_scope(
        result.get("terminal_code"), result.get("terminal_message")
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "flow boundary attribution changed"
        )
    spec = _mapping(result.get("spec"), "flow spec")
    identity = (
        _trial_identity(record)
        if expected_source_identity is None
        else expected_source_identity
    )
    if spec.get("source_identity") != identity:
        raise V4_6IntegratedApplicationArtifactError("flow source identity changed")
    if (
        spec.get("start_id") != f"{task.task_id}/start"
        or spec.get("goal_id") != f"{task.task_id}/goal"
        or spec.get("q_goal") != list(task.q_goal)
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "flow start or goal identity changed"
        )
    _close(spec.get("start_q"), task.q_start, "flow start Q")
    _close(spec.get("start_x"), task.x_start, "flow start X")
    _close(spec.get("x_goal"), task.x_goal, "flow X goal")
    _close(spec.get("length_scale"), task.length_scale, "flow length scale")
    try:
        replay_records = _flow_records(result)
        replay_summary = _mapping(replay_records[0]["payload"], "flow replay summary")
        replay_spec = _mapping(replay_summary.get("spec"), "flow replay spec")
        verify_potential_flow_trajectory_records(
            replay_records,
            expected_spec=replay_spec,
            live_robot=live_robot,
            deep_stride=deep_stride,
        )
    except (V4_5PotentialFlowArtifactError, KeyError, TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated flow algebra or metrics changed"
        ) from exc


def _verify_live_witness(
    record: Mapping[str, Any],
    *,
    task: IntegratedMotionTask,
    live_robot: Any,
    deep_stride: int,
) -> None:
    try:
        goal = snapshot_at_shared_q(live_robot, q=task.q_goal, x=task.x_goal)
    except (ValueError, ArithmeticError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            "declared shared goal is not live-realizable"
        ) from exc
    column = record["column_id"]
    result = _mapping(record["result"], f"live {column} result")
    if column == "tracking":
        tracking = _mapping(result["tracking"], "live tracking result")
        capability = _mapping(
            _mapping(result["terminal_velocity"], "live terminal velocity")[
                "capability"
            ],
            "live velocity capability",
        )
        _close(tracking["start_u"], goal.u, "live tracking start U")
        for retained, live, label in (
            (capability["u"], goal.u, "live velocity U"),
            (capability["q"], goal.q, "live velocity Q"),
            (capability["x"], goal.x, "live velocity X"),
            (capability["j_g"], goal.j_u_to_q, "live velocity J_g"),
            (capability["j_f"], goal.j_q_to_x, "live velocity J_f"),
            (capability["j_xu"], goal.j_u_to_x, "live velocity J_xu"),
        ):
            _close(retained, live, label)
        ranks = _mapping(capability["rank_reports"], "live velocity ranks")
        for key, live_report in (
            ("u_to_q", goal.rank_u_to_q.to_dict()),
            ("q_to_x", goal.rank_q_to_x.to_dict()),
            ("u_to_x", goal.rank_u_to_x.to_dict()),
        ):
            _verify_live_rank(ranks[key], live_report, f"live velocity {key} rank")
        steps = tracking.get("steps")
        if not isinstance(steps, list):
            raise V4_6IntegratedApplicationArtifactError(
                "live tracking steps are missing"
            )
        for index, step_value in enumerate(steps):
            if index % deep_stride != 0 and index != len(steps) - 1:
                continue
            step = _mapping(step_value, "live tracking step")
            try:
                state = live_robot.state_from_input(step["u"])
                snapshot = geometry_snapshot(live_robot, state)
            except (ValueError, ArithmeticError) as exc:
                raise V4_6IntegratedApplicationArtifactError(
                    "stored tracking state is not live-realizable"
                ) from exc
            for retained, live, label in (
                (step["q"], snapshot.q, "live tracking step Q"),
                (step["x"], snapshot.x, "live tracking step X"),
                (step["j_g"], snapshot.j_u_to_q, "live tracking step J_g"),
                (step["j_f"], snapshot.j_q_to_x, "live tracking step J_f"),
                (step["j_xu"], snapshot.j_u_to_x, "live tracking step J_xu"),
            ):
                _close(retained, live, label)
    elif column == "force":
        for retained, live, label in (
            (result["u"], goal.u, "live force U"),
            (result["q"], goal.q, "live force Q"),
            (result["x"], goal.x, "live force X"),
            (result["j_g"], goal.j_u_to_q, "live force J_g"),
            (result["j_f"], goal.j_q_to_x, "live force J_f"),
            (result["j_xu"], goal.j_u_to_x, "live force J_xu"),
        ):
            _close(retained, live, label)
        ranks = _mapping(result["rank_reports"], "live force ranks")
        for key, live_report in (
            ("u_to_q", goal.rank_u_to_q.to_dict()),
            ("q_to_x", goal.rank_q_to_x.to_dict()),
            ("u_to_x", goal.rank_u_to_x.to_dict()),
        ):
            _verify_live_rank(ranks[key], live_report, f"live force {key} rank")
    elif column == "flow":
        try:
            start = snapshot_at_shared_q(live_robot, q=task.q_start, x=task.x_start)
        except (ValueError, ArithmeticError) as exc:
            raise V4_6IntegratedApplicationArtifactError(
                "declared shared start is not live-realizable"
            ) from exc
        spec = _mapping(result["spec"], "live flow spec")
        _close(spec["start_u"], start.u, "live flow start U")


def verify_integrated_trial(
    record: Mapping[str, Any],
    *,
    task_row: Mapping[str, Any],
    bank_digest: str,
    config_digest: str,
    case_or_pair_id: str,
    arm_id: str,
    live_robot: Any | None = None,
    deep_stride: int = 1,
) -> dict[str, Any]:
    """Independently verify one of the seven retained policy attempts."""
    if deep_stride < 1:
        raise ValueError("deep_stride must be positive")
    if set(record) != _TRIAL_FIELDS or record.get("schema_version") != TRIAL_SCHEMA:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated trial schema or fields changed"
        )
    identity = _trial_identity(record)
    task = _task(task_row)
    expected_prefix = (
        bank_digest,
        task.task_id,
        case_or_pair_id,
        arm_id,
        config_digest,
    )
    actual_prefix = (
        identity["bank_digest"],
        identity["task_id"],
        identity["case_or_pair_id"],
        identity["arm_id"],
        identity["config_digest"],
    )
    if actual_prefix != expected_prefix:
        raise V4_6IntegratedApplicationArtifactError(
            "trial bank, task, case, arm, or configuration changed"
        )
    cell = (identity["column_id"], identity["policy_id"])
    if cell not in _POLICY_CELLS:
        raise V4_6IntegratedApplicationArtifactError(
            "trial column or policy is outside the frozen matrix"
        )
    if record.get("trial_id") != _trial_id(identity):
        raise V4_6IntegratedApplicationArtifactError(
            "trial digest does not bind its exact join key"
        )
    if not isinstance(record.get("status"), str) or not record["status"]:
        raise V4_6IntegratedApplicationArtifactError(
            "trial status must be a retained typed outcome"
        )
    verify_integrated_policy_numerics(
        record, task=task, live_robot=live_robot, deep_stride=deep_stride
    )
    return dict(record)


def verify_integrated_policy_numerics(
    record: Mapping[str, Any],
    *,
    task: IntegratedMotionTask,
    live_robot: Any | None,
    deep_stride: int,
    expected_source_identity: Mapping[str, Any] | None = None,
) -> None:
    """Replay saved physics after the caller has checked the enclosing cell identity."""
    column = record["column_id"]
    if column == "planning":
        _verify_planning(record, task=task)
    elif column == "tracking":
        _verify_tracking(record, task=task)
    elif column == "force":
        _verify_force(record, task=task)
    elif column == "flow":
        _verify_flow(
            record,
            task=task,
            live_robot=live_robot,
            deep_stride=deep_stride,
            expected_source_identity=expected_source_identity,
        )
    else:
        raise V4_6IntegratedApplicationArtifactError("unknown integrated column")
    if live_robot is not None:
        _verify_live_witness(
            record,
            task=task,
            live_robot=live_robot,
            deep_stride=deep_stride,
        )


def _metric(
    record: Mapping[str, Any], *, task: IntegratedMotionTask
) -> tuple[float | None, bool]:
    column = str(record["column_id"])
    result = _mapping(record["result"], f"{column} result")
    status = record["status"]
    if column == "planning":
        success = status == "success"
        diagonal = math.dist(task.domain.lower, task.domain.upper)
        return (
            _finite(result["objective_cost"], "planning paired objective") / diagonal
            if success
            else None,
            success,
        )
    if column == "tracking":
        success = status == "ok"
        metrics = _mapping(
            _mapping(result["tracking"], "tracking result").get("metrics"),
            "tracking metrics",
        )
        return (
            _finite(metrics["rms_cartesian_error"], "tracking paired RMS")
            / task.length_scale
            if success
            else None,
            success,
        )
    if column == "force":
        capacity = _mapping(result.get("directional_capacity"), "force capacity")
        utilization = _finite(
            result.get("unit_force_peak_effort_utilization"),
            "force paired utilization",
        )
        feasible = (
            capacity.get("status") in {"finite", "unbounded"} and utilization <= 1.0
        )
        value = capacity.get("value") if status == "finite" else None
        if value is None:
            return None, feasible
        finite_value = _finite(value, "force paired capacity")
        return (math.log(finite_value) if finite_value > 0.0 else None), feasible
    success = status == "success"
    horizon = _finite(_mapping(result["spec"], "flow spec")["horizon"], "flow horizon")
    if horizon <= 0.0:
        raise V4_6IntegratedApplicationArtifactError(
            "flow paired horizon must be positive"
        )
    return (
        _finite(result["final_t"], "flow paired time") / horizon if success else None,
        success,
    )


def rebuild_integrated_joined_row(
    records: Sequence[Mapping[str, Any]],
    *,
    task_row: Mapping[str, Any],
    bank_digest: str,
    config_digest: str,
    case_or_pair_id: str,
) -> dict[str, Any]:
    """Rebuild the exact three-arm, seven-policy paired row from raw trials."""
    task = _task(task_row)
    indexed: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for record in records:
        identity = _trial_identity(record)
        if (
            identity["bank_digest"],
            identity["config_digest"],
            identity["task_id"],
            identity["case_or_pair_id"],
        ) != (bank_digest, config_digest, task.task_id, case_or_pair_id):
            raise V4_6IntegratedApplicationArtifactError(
                "paired row mixes bank, configuration, task, or case"
            )
        selector = (
            identity["arm_id"],
            identity["column_id"],
            identity["policy_id"],
        )
        if selector in indexed:
            raise V4_6IntegratedApplicationArtifactError(
                "paired row contains a duplicate exact join key"
            )
        indexed[selector] = record
    expected = {
        (arm, column, policy) for arm in _ARMS for column, policy in _POLICY_CELLS
    }
    if set(indexed) != expected:
        raise V4_6IntegratedApplicationArtifactError(
            "paired row omits or adds a required trial"
        )
    per_policy: list[dict[str, Any]] = []
    for column, policy in _POLICY_CELLS:
        arms: dict[str, Any] = {}
        for arm in _ARMS:
            record = indexed[arm, column, policy]
            value, success = _metric(record, task=task)
            arms[arm] = {
                "trial_id": record["trial_id"],
                "status": record["status"],
                "value": value,
                "success": success,
            }
        left = arms[_FOURBAR]
        right = arms[_GEARBOX]
        contrast = (
            None
            if left["value"] is None or right["value"] is None
            else left["value"] - right["value"]
        )
        per_policy.append(
            {
                "column_id": column,
                "policy_id": policy,
                "arms": arms,
                "paired_continuous_contrast": contrast,
                "paired_success_contrast": int(left["success"]) - int(right["success"]),
            }
        )
    tracking = [
        _mapping(
            _mapping(
                indexed[arm, "tracking", "dls_0_05_uniform_scale"]["result"],
                "tracking payload",
            )["tracking"],
            "tracking result",
        )
        for arm in _ARMS
    ]
    reference_fields = (
        "scale_anchor_mechanism",
        "scaling_mode",
        "reference_isotropic_speed",
        "reference_speed",
        "path_id",
        "duration",
        "dt",
    )
    reference = {name: tracking[0].get(name) for name in reference_fields}
    if (
        reference["scale_anchor_mechanism"] != "identity_on_shared_q"
        or reference["scaling_mode"] != "common_physical"
        or any(
            {name: result.get(name) for name in reference_fields} != reference
            for result in tracking
        )
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "tracking physical reference differs across arms"
        )
    reference_paths = [
        [
            (step["index"], step["t"], step["x_ref"], step["v_ff"])
            for step in result["steps"]
        ]
        for result in tracking
    ]
    # Each arm's replay validates its absolute reference. Boundary exits can
    # end its retained prefix sooner than the other arms.
    longest_path = max(reference_paths, key=len)
    if any(path != longest_path[: len(path)] for path in reference_paths):
        raise V4_6IntegratedApplicationArtifactError(
            "tracking retained reference path differs across arms"
        )
    return {
        "schema_version": PAIRED_TASK_SCHEMA,
        "bank_id": task_row["bank_id"],
        "bank_digest": bank_digest,
        "config_digest": config_digest,
        "case_or_pair_id": case_or_pair_id,
        "task_id": task.task_id,
        "task_weight": task_row["weight"],
        "policies": per_policy,
    }


def rebuild_integrated_bank_summary(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Recompute exact status and defined-pair denominators for one bank."""
    if not rows:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated bank summary cannot be empty"
        )
    scopes = {
        (row.get("bank_id"), row.get("bank_digest"), row.get("config_digest"))
        for row in rows
    }
    if len(scopes) != 1:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated summary pools banks or configurations"
        )
    identities = {(row.get("case_or_pair_id"), row.get("task_id")) for row in rows}
    if len(identities) != len(rows):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated summary duplicates a paired case/task"
        )
    policies: list[dict[str, Any]] = []
    for index, (column, policy) in enumerate(_POLICY_CELLS):
        retained: list[Mapping[str, Any]] = []
        for row in rows:
            row_policies = row.get("policies")
            if not isinstance(row_policies, Sequence) or isinstance(row_policies, str):
                raise V4_6IntegratedApplicationArtifactError(
                    "paired policy matrix is invalid"
                )
            try:
                item = _mapping(row_policies[index], "paired policy row")
            except IndexError as exc:
                raise V4_6IntegratedApplicationArtifactError(
                    "paired policy matrix is incomplete"
                ) from exc
            if (item.get("column_id"), item.get("policy_id")) != (column, policy):
                raise V4_6IntegratedApplicationArtifactError(
                    "paired policy ordering changed"
                )
            retained.append(item)
        defined = [
            _finite(item["paired_continuous_contrast"], "paired contrast")
            for item in retained
            if item.get("paired_continuous_contrast") is not None
        ]
        outcomes = Counter(
            f"{int(bool(_mapping(item['arms'], 'paired arms')[_FOURBAR]['success']))}"
            f"{int(bool(_mapping(item['arms'], 'paired arms')[_GEARBOX]['success']))}"
            for item in retained
        )
        policies.append(
            {
                "column_id": column,
                "policy_id": policy,
                "n_attempted_pairs": len(retained),
                "n_defined_pairs": len(defined),
                "n_joint_success": outcomes["11"],
                "n_fourbar_only_success": outcomes["10"],
                "n_gearbox_only_success": outcomes["01"],
                "n_joint_failure": outcomes["00"],
                "conditional_mean_contrast": (
                    math.fsum(defined) / len(defined) if defined else None
                ),
                "unconditional_success_contrast": math.fsum(
                    _finite(item["paired_success_contrast"], "paired success contrast")
                    for item in retained
                )
                / len(retained),
                "per_arm_status_counts": {
                    arm: dict(
                        sorted(
                            Counter(
                                str(
                                    _mapping(item["arms"], "paired arms")[arm]["status"]
                                )
                                for item in retained
                            ).items()
                        )
                    )
                    for arm in _ARMS
                },
            }
        )
    first = rows[0]
    return {
        "schema_version": BANK_SUMMARY_SCHEMA,
        "bank_id": first["bank_id"],
        "bank_digest": first["bank_digest"],
        "config_digest": first["config_digest"],
        "policies": policies,
    }


def _task_rows(bank: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    rows: dict[str, Mapping[str, Any]] = {}
    for group in bank.get("banks", ()):
        corpus = _mapping(group, "integrated task corpus")
        tasks = corpus.get("tasks")
        if not isinstance(tasks, list):
            raise V4_6IntegratedApplicationArtifactError(
                "integrated task corpus is invalid"
            )
        for value in tasks:
            row = _mapping(value, "integrated task row")
            task_id = row.get("task_id")
            if not isinstance(task_id, str) or task_id in rows:
                raise V4_6IntegratedApplicationArtifactError(
                    "integrated task identity is missing or duplicated"
                )
            rows[task_id] = row
    if len(rows) != 128:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated task population changed"
        )
    return rows


def _verify_group_reference(records: Sequence[Mapping[str, Any]]) -> None:
    tracking = [record for record in records if record["column_id"] == "tracking"]
    if len(tracking) != 3:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated group lacks three tracking rows"
        )
    identity = next(
        record for record in tracking if record["arm_id"] == "identity_on_shared_q"
    )
    identity_result = _mapping(identity["result"], "identity tracking payload")
    capability = _mapping(
        _mapping(identity_result["terminal_velocity"], "identity terminal velocity")[
            "capability"
        ],
        "identity velocity capability",
    )
    anchor = _finite(capability.get("isotropic_speed"), "identity isotropic speed")
    for record in tracking:
        result = _mapping(record["result"], "paired tracking payload")
        stored = _mapping(result["tracking"], "paired tracking result")
        speeds = _mapping(stored["isotropic_speeds"], "paired tracking speeds")
        _close(
            speeds.get("identity_on_shared_q"),
            anchor,
            "tracking identity capability anchor",
        )


@dataclass(frozen=True, slots=True)
class _BlockReplayJob:
    root: Path
    repository: Path
    shard: IntegratedTaskShard
    scope: str
    rows: Mapping[str, Mapping[str, Any]]
    bank_digest: str
    config_digest: str
    config: Mapping[str, Any]
    deep: bool
    deep_stride: int
    view_paths: Mapping[str, str]
    view_source: Mapping[str, Any]
    raw_inventory: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class _BlockReplayResult:
    shard_id: str
    joined: list[dict[str, Any]]
    statuses: Counter[str]
    column_statuses: dict[str, Counter[str]]


def _realized_replay_cases(repo_root: Path) -> dict[str, Any]:
    return {
        case.case.case_id: case
        for case in realize_mounted_cases(
            load_frozen_v3_6d_registry(repo_root=repo_root)
        )
    }


@lru_cache(maxsize=1)
def _worker_replay_cases(repo_root: Path) -> dict[str, Any]:
    return _realized_replay_cases(repo_root)


@lru_cache(maxsize=4)
def _worker_replay_arms(repo_root: Path, case_id: str) -> Mapping[str, Any]:
    # These caches belong to one spawned process and expire when its pool closes.
    return arms_for_realized(_worker_replay_cases(repo_root)[case_id], L1=1.0, L2=1.0)


def _replay_integrated_block(
    job: _BlockReplayJob,
    *,
    serial_arms: Mapping[str, Any] | None = None,
) -> _BlockReplayResult:
    shard = job.shard
    live_arms = serial_arms
    if job.deep and live_arms is None:
        live_arms = _worker_replay_arms(job.repository, shard.case_id)
    statuses: Counter[str] = Counter()
    column_statuses: dict[str, Counter[str]] = {
        column: Counter() for column in ("planning", "tracking", "force", "flow")
    }
    expected_order = [
        (task_id, arm_id) for task_id in shard.task_ids for arm_id in _ARMS
    ]
    envelopes = list(
        islice(
            iter_hydrated_envelopes(
                _iter_bounded_gzip(job.root / shard.relative_path),
                compact_flow=job.scope == "study",
            ),
            len(expected_order) + 1,
        )
    )
    if [
        (envelope.attempts[0].key.task_id, envelope.attempts[0].key.arm_id)
        for envelope in envelopes
    ] != expected_order:
        raise V4_6IntegratedApplicationArtifactError(
            "raw shard envelope inventory or order changed"
        )
    grouped: dict[str, list[dict[str, Any]]] = {
        task_id: [] for task_id in shard.task_ids
    }
    for envelope in envelopes:
        key = envelope.attempts[0].key
        task_row = job.rows[key.task_id]
        task = _task(task_row)
        if (
            key.case_or_pair_id != shard.case_id
            or envelope.bank_id != shard.bank_id
            or not math.isclose(
                envelope.task_weight,
                float(task_row["weight"]),
                rel_tol=0.0,
                abs_tol=0.0,
            )
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "raw envelope case, bank, task, or weight changed"
            )
        _verify_direct_reference(envelope.direct_reference, task=task)
        attempt_records: list[dict[str, Any]] = []
        for attempt in envelope.attempts:
            record = attempt.to_dict()
            robot = live_arms[key.arm_id].robot if live_arms is not None else None
            verified = verify_integrated_trial(
                record,
                task_row=task_row,
                bank_digest=job.bank_digest,
                config_digest=job.config_digest,
                case_or_pair_id=shard.case_id,
                arm_id=key.arm_id,
                live_robot=robot,
                deep_stride=job.deep_stride,
            )
            result = _mapping(verified["result"], "integrated trial result")
            if verified["column_id"] == "planning" and (
                result.get("grid_n") != job.config["grid_n"]
                or result.get("edge_n_samples") != job.config["edge_n_samples"]
            ):
                raise V4_6IntegratedApplicationArtifactError(
                    "planning resolution differs from the frozen config"
                )
            if (
                verified["column_id"] == "tracking"
                and _mapping(result["tracking"], "tracking result").get("dt")
                != job.config["tracking_dt"]
            ):
                raise V4_6IntegratedApplicationArtifactError(
                    "tracking timestep differs from the frozen config"
                )
            if (
                verified["column_id"] == "flow"
                and _mapping(result["spec"], "flow spec").get("dt")
                != job.config["flow_dt"]
            ):
                raise V4_6IntegratedApplicationArtifactError(
                    "flow timestep differs from the frozen config"
                )
            attempt_records.append(verified)
            status = str(verified["status"])
            column = str(verified["column_id"])
            statuses[status] += 1
            column_statuses[column][status] += 1
        plans = [item for item in attempt_records if item["column_id"] == "planning"]
        left, right = (_mapping(item["result"], "planning result") for item in plans)
        if left["status"] != right["status"] or (
            left["objective_cost"] is not None
            and not math.isclose(
                float(left["objective_cost"]),
                float(right["objective_cost"]),
                rel_tol=0.0,
                abs_tol=1e-8,
            )
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "Dijkstra and A* disagree on the represented optimum"
            )
        grouped[key.task_id].extend(attempt_records)
    joined = []
    for task_id, records in grouped.items():
        _verify_group_reference(records)
        joined.append(
            rebuild_integrated_joined_row(
                records,
                task_row=job.rows[task_id],
                bank_digest=job.bank_digest,
                config_digest=job.config_digest,
                case_or_pair_id=shard.case_id,
            )
        )
    _verify_view_block(
        job.root,
        shard=shard,
        task_rows=[job.rows[task_id] for task_id in shard.task_ids],
        envelopes=envelopes,
        paths=job.view_paths,
        source_identity=job.view_source,
        inventory_by_path={shard.relative_path: job.raw_inventory},
    )
    return _BlockReplayResult(shard.shard_id, joined, statuses, column_statuses)


def _iter_integrated_block_replays(
    jobs: Iterable[_BlockReplayJob],
    *,
    workers: int,
    serial_arms_by_case: Mapping[str, Mapping[str, Any]],
) -> Generator[_BlockReplayResult, None, None]:
    if workers == 1:
        for job in jobs:
            yield _replay_integrated_block(
                job, serial_arms=serial_arms_by_case.get(job.shard.case_id)
            )
        return

    remaining = iter(jobs)
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn")
    ) as pool:
        pending: deque[Future[_BlockReplayResult]] = deque()
        try:
            pending.extend(
                pool.submit(_replay_integrated_block, job)
                for job in islice(remaining, 2 * workers)
            )
            while pending:
                result = pending.popleft().result()
                next_job = next(remaining, None)
                if next_job is not None:
                    pending.append(pool.submit(_replay_integrated_block, next_job))
                yield result
        finally:
            for future in pending:
                future.cancel()


def _verify_raw_population(
    root: Path,
    *,
    repo_root: Path,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    deep: bool,
    deep_stride: int,
    view_paths: Mapping[str, str],
    view_source: Mapping[str, Any],
    inventory_by_path: Mapping[str, Mapping[str, Any]],
    workers: int = 1,
) -> tuple[
    dict[tuple[str, str], list[dict[str, Any]]],
    Counter[str],
    dict[str, Counter[str]],
]:
    """Replay declared blocks with bounded memory and join results in order."""
    rows = _task_rows(bank)
    bank_digest = str(bank["sha256"])
    config_digest = integrated_evaluation_digest(config)
    selected = integrated_task_shards(bank, scope=scope)
    serial_arms_by_case: dict[str, Mapping[str, Any]] = {}
    if deep and workers == 1:
        realized = _realized_replay_cases(repo_root)
        serial_arms_by_case = {
            case_id: arms_for_realized(realized[case_id], L1=1.0, L2=1.0)
            for case_id in {item.case_id for item in selected}
        }

    def jobs() -> Iterator[_BlockReplayJob]:
        for shard in selected:
            raw_inventory = inventory_by_path.get(shard.relative_path)
            if raw_inventory is None:
                raise V4_6IntegratedApplicationArtifactError(
                    "integrated view lacks its raw source shard"
                )
            prefix = f"view::{shard.shard_id}::"
            yield _BlockReplayJob(
                root=root,
                repository=repo_root,
                shard=shard,
                scope=scope,
                rows={task_id: rows[task_id] for task_id in shard.task_ids},
                bank_digest=bank_digest,
                config_digest=config_digest,
                config=config,
                deep=deep,
                deep_stride=deep_stride,
                view_paths={
                    key: view_paths[key]
                    for key in (prefix + "payload", prefix + "html")
                    if key in view_paths
                },
                view_source=view_source,
                raw_inventory=raw_inventory,
            )

    statuses: Counter[str] = Counter()
    column_statuses: dict[str, Counter[str]] = {
        column: Counter() for column in ("planning", "tracking", "force", "flow")
    }
    joined_by_pair: dict[tuple[str, str], list[dict[str, Any]]] = {}
    results = _iter_integrated_block_replays(
        jobs(), workers=workers, serial_arms_by_case=serial_arms_by_case
    )
    try:
        for shard, result in zip(selected, results, strict=True):
            if result.shard_id != shard.shard_id:
                raise V4_6IntegratedApplicationArtifactError(
                    "integrated replay response differs from its declared block"
                )
            joined_by_pair.setdefault((shard.case_id, shard.bank_id), []).extend(
                result.joined
            )
            statuses.update(result.statuses)
            for column, counts in result.column_statuses.items():
                column_statuses[column].update(counts)
    finally:
        results.close()
    return joined_by_pair, statuses, column_statuses


def _verify_joined_population(
    root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    joined_by_pair: Mapping[tuple[str, str], Sequence[Mapping[str, Any]]],
) -> list[Mapping[str, Any]]:
    by_pair: dict[tuple[str, str], list[str]] = {}
    for shard in integrated_task_shards(bank, scope=scope):
        by_pair.setdefault((shard.case_id, shard.bank_id), []).extend(shard.task_ids)
    if set(joined_by_pair) != set(by_pair):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated paired case/task population changed"
        )
    joined: list[Mapping[str, Any]] = []
    for (case_id, bank_id), task_ids in sorted(by_pair.items()):
        rebuilt_rows = joined_by_pair[case_id, bank_id]
        if [row["task_id"] for row in rebuilt_rows] != task_ids:
            raise V4_6IntegratedApplicationArtifactError(
                "integrated paired case/task population changed"
            )
        stored = list(
            islice(
                _iter_bounded_gzip(root / f"joined/{case_id}/{bank_id}.jsonl.gz"),
                len(task_ids) + 1,
            )
        )
        if len(stored) != len(task_ids):
            raise V4_6IntegratedApplicationArtifactError(
                "joined shard row count changed"
            )
        for retained, rebuilt in zip(stored, rebuilt_rows, strict=True):
            if strict_json(retained) != strict_json(rebuilt):
                raise V4_6IntegratedApplicationArtifactError(
                    "stored paired row differs from independent reconstruction"
                )
            joined.append(rebuilt)
    return joined


def _verify_ompl_population(
    root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    repo_root: Path,
) -> tuple[int, Counter[str]]:
    if config["ompl"]["status"] != "demonstration_required":
        declared = integrated_application_task_bank(bank, config, scope=scope)[
            "supplementary_ompl"
        ]
        if declared != {
            "status": "capability_not_available",
            "expected_requests": 0,
            "request_bank_digest": None,
            "partition_counts": {},
        }:
            raise V4_6IntegratedApplicationArtifactError(
                "unavailable OMPL request-bank identity changed"
            )
        if any(
            shard_id.startswith("ompl::")
            for shard_id in expected_integrated_application_shards(
                bank, config, scope=scope
            )
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "unavailable OMPL unexpectedly has retained shards"
            )
        return 0, Counter()
    expected = tuple(iter_integrated_ompl_requests(bank, repo_root=repo_root))
    allowed_cases = {
        shard.case_id for shard in integrated_task_shards(bank, scope=scope)
    }
    allowed_tasks = {
        task_id
        for shard in integrated_task_shards(bank, scope=scope)
        for task_id in shard.task_ids
    }
    selected = [
        request
        for request in expected
        if request["case_id"] in allowed_cases and request["task_id"] in allowed_tasks
    ]
    request_digests = [request_digest(request) for request in selected]
    partitions = Counter(
        f"{request['case_id']}::{request['mechanism']}::"
        f"{str(request['task_id']).split('_', 1)[0]}"
        for request in selected
    )
    independent_identity = {
        "status": "demonstration_required",
        "expected_requests": len(request_digests),
        "request_bank_digest": hashlib.sha256(
            strict_json(request_digests, indent=None).encode("utf-8")
        ).hexdigest(),
        "partition_counts": dict(sorted(partitions.items())),
    }
    declared_identity = integrated_application_task_bank(bank, config, scope=scope)[
        "supplementary_ompl"
    ]
    if strict_json(declared_identity) != strict_json(independent_identity):
        raise V4_6IntegratedApplicationArtifactError(
            "supplementary OMPL request-bank identity changed"
        )
    stored = list(
        iter_integrated_ompl_records(root, scope=scope, bank=bank, config=config)
    )
    if len(stored) != len(selected):
        raise V4_6IntegratedApplicationArtifactError(
            "supplementary OMPL population changed"
        )
    expected_by_digest = dict(zip(request_digests, selected, strict=True))
    if len(expected_by_digest) != len(selected):
        raise V4_6IntegratedApplicationArtifactError(
            "supplementary OMPL request bank is not unique"
        )
    observed: set[str] = set()
    for record in stored:
        digest = record.get("request_digest")
        request = record.get("request")
        if (
            not isinstance(digest, str)
            or digest in observed
            or digest not in expected_by_digest
            or strict_json(request) != strict_json(expected_by_digest[digest])
            or request_digest(_mapping(request, "OMPL request")) != digest
            or not isinstance(record.get("worker"), Mapping)
        ):
            raise V4_6IntegratedApplicationArtifactError(
                "supplementary OMPL request or result binding changed"
            )
        observed.add(digest)
    if observed != set(expected_by_digest):
        raise V4_6IntegratedApplicationArtifactError(
            "supplementary OMPL request bank is incomplete"
        )
    statuses: Counter[str] = Counter()
    for record in stored:
        worker = _mapping(record["worker"], "OMPL worker result")
        status = worker.get("status")
        if not isinstance(status, str) or not status:
            raise V4_6IntegratedApplicationArtifactError(
                "supplementary OMPL worker status is missing"
            )
        statuses[status] += 1
    return len(stored), statuses


def _verify_view_block(
    root: Path,
    *,
    shard: IntegratedTaskShard,
    task_rows: Sequence[Mapping[str, Any]],
    envelopes: Sequence[ArmTaskEnvelope],
    paths: Mapping[str, str],
    source_identity: Mapping[str, Any],
    inventory_by_path: Mapping[str, Mapping[str, Any]],
) -> None:
    payload_id = f"view::{shard.shard_id}::payload"
    relative = paths.get(payload_id)
    if not isinstance(relative, str):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated view payload path is missing"
        )
    payload = _read_bounded_json(
        root / relative, label=f"integrated view {shard.shard_id}"
    )
    raw_inventory = inventory_by_path.get(shard.relative_path)
    if raw_inventory is None:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated view lacks its raw source shard"
        )
    verify_integrated_block_view_payload(
        payload,
        shard=shard,
        task_rows=task_rows,
        envelopes=envelopes,
        source_identity={
            **source_identity,
            "raw_shard_sha256": raw_inventory["sha256"],
        },
    )
    html_id = f"view::{shard.shard_id}::html"
    expected_html = integrated_application_block_html(payload)
    _verify_text(root / paths[html_id], expected_html, label=html_id)


def _verify_view_assets(
    root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    paths: Mapping[str, str],
) -> None:
    assets = integrated_application_view_assets()
    _verify_text(
        root / paths["view::asset::css"],
        assets["views/assets/integrated_application.css"],
        label="integrated view CSS",
    )
    _verify_text(
        root / paths["view::asset::js"],
        assets["views/assets/integrated_application.js"],
        label="integrated view JavaScript",
    )
    _verify_text(
        root / paths["view::index"],
        integrated_application_view_index(bank, scope=scope),
        label="integrated view index",
    )


def _verify_text(path: Path, expected: str, *, label: str) -> None:
    if path.is_symlink() or not path.is_file():
        raise V4_6IntegratedApplicationArtifactError(f"{label} is not a regular file")
    with path.open("rb") as stream:
        raw = stream.read(MAX_INTEGRATED_METADATA_BYTES + 1)
    try:
        retained = raw.decode("utf-8")
    except UnicodeError as exc:
        raise V4_6IntegratedApplicationArtifactError(f"{label} is not UTF-8") from exc
    if len(raw) > MAX_INTEGRATED_METADATA_BYTES or retained != expected:
        raise V4_6IntegratedApplicationArtifactError(f"{label} changed")


def verify_integrated_block_view_payload(
    payload: Mapping[str, Any],
    *,
    shard: IntegratedTaskShard,
    task_rows: Sequence[Mapping[str, Any]],
    envelopes: Sequence[ArmTaskEnvelope],
    source_identity: Mapping[str, Any],
) -> dict[str, Any]:
    """Strictly bind one stored V4.6 view block to canonical raw envelopes."""
    try:
        verify_integrated_application_block_view(
            payload,
            shard=shard,
            task_rows=task_rows,
            envelopes=envelopes,
            source_identity=source_identity,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_6IntegratedApplicationArtifactError(
            "stored integrated view differs from canonical records"
        ) from exc
    return dict(payload)


def _verify_prospective_selection(
    path: Path, *, task_bank: Mapping[str, Any], task_digest: str
) -> None:
    selection = {
        "schema_version": INTEGRATED_APPLICATION_SELECTION_SCHEMA,
        "task_bank_digest": task_digest,
        **{
            key: task_bank[key]
            for key in (
                "scope",
                "source_task_bank_digest",
                "config_digest",
                "case_ids",
                "task_ids_by_bank",
                "raw_shards",
                "supplementary_ompl",
            )
        },
    }
    retained = _read_bounded_json(path, label="integrated selection")
    if strict_json(retained) != strict_json(selection):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated prospective selection changed"
        )


def _verify_metadata(
    root: Path,
    *,
    scope: str,
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    manifest: Mapping[str, Any],
    identity: Mapping[str, Any],
    joined: Sequence[Mapping[str, Any]],
    statuses: Counter[str],
    column_statuses: Mapping[str, Counter[str]],
    ompl_count: int,
    ompl_statuses: Counter[str],
    calibration_decision: Mapping[str, Any],
) -> dict[str, Any]:
    task_bank = integrated_application_task_bank(bank, config, scope=scope)
    retained_task_bank = _read_bounded_json(
        root / "task_bank.json", label="integrated package task bank"
    )
    if retained_task_bank.get(
        "schema_version"
    ) != INTEGRATED_APPLICATION_TASK_BANK_SCHEMA or strict_json(
        retained_task_bank
    ) != strict_json(task_bank):
        raise V4_6IntegratedApplicationArtifactError(
            "retained integrated task bank changed"
        )
    summaries = {
        bank_id: rebuild_integrated_bank_summary(
            [row for row in joined if row["bank_id"] == bank_id]
        )
        for bank_id in ("neutral", "application")
    }
    for bank_id, expected in summaries.items():
        retained = _read_bounded_json(
            root / f"summaries/{bank_id}.json",
            label=f"integrated {bank_id} summary",
        )
        if strict_json(retained) != strict_json(expected):
            raise V4_6IntegratedApplicationArtifactError(
                "stored integrated summary differs from independent reconstruction"
            )
    n_trials = sum(statuses.values())
    aggregate = {
        "schema_version": INTEGRATED_APPLICATION_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_cases": len(task_bank["case_ids"]),
        "n_case_tasks": task_bank["expected_case_tasks"],
        "n_envelopes": task_bank["expected_envelopes"],
        "n_trials": n_trials,
        "n_ompl_attempts": ompl_count,
        "policy_cells_per_envelope": 7,
        "status_counts": dict(sorted(statuses.items())),
        "column_status_counts": {
            key: dict(sorted(value.items())) for key, value in column_statuses.items()
        },
        "ompl_worker_status_counts": dict(sorted(ompl_statuses.items())),
        "summary_paths": {
            key: f"summaries/{key}.json" for key in ("neutral", "application")
        },
    }
    retained_aggregate = _read_bounded_json(
        root / "aggregate.json", label="integrated aggregate"
    )
    if strict_json(retained_aggregate) != strict_json(aggregate):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated aggregate was fabricated or changed"
        )
    expected_trials = int(task_bank["expected_trials"])
    expected_ompl = int(task_bank["supplementary_ompl"]["expected_requests"])
    validation = {
        "schema_version": INTEGRATED_APPLICATION_VALIDATION_SCHEMA,
        "scope": scope,
        "exact_population_complete": (
            len(joined) == int(task_bank["expected_case_tasks"])
            and n_trials == expected_trials
        ),
        "expected_case_tasks": task_bank["expected_case_tasks"],
        "observed_case_tasks": len(joined),
        "expected_envelopes": task_bank["expected_envelopes"],
        "observed_envelopes": n_trials // 7,
        "expected_trials": expected_trials,
        "observed_trials": n_trials,
        "observed_ompl_attempts": ompl_count,
        "expected_ompl_attempts": expected_ompl,
        "exact_ompl_population_complete": ompl_count == expected_ompl,
        "failed_or_unavailable_trials_retained": n_trials
        - sum(
            count
            for status, count in statuses.items()
            if status in {"success", "ok", "finite", "unbounded"}
        ),
        "calibration_replay_matches_config": all(
            calibration_decision[key] == config[key]
            for key in ("grid_n", "edge_n_samples", "planning_resolution_status")
        ),
    }
    if (
        not validation["exact_population_complete"]
        or not validation["exact_ompl_population_complete"]
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated fixed population is incomplete"
        )
    retained_validation = _read_bounded_json(
        root / "validation.json", label="integrated validation"
    )
    if strict_json(retained_validation) != strict_json(validation):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated validation counts changed"
        )
    source_lock = {
        "schema_version": "v4.6.integrated_application.source_lock.v1",
        "mission_id": manifest["mission_id"],
        "registered_root": manifest["registered_root"],
        "generation_source_revision": identity["source_revision"],
        "calibration_source_revision": config["source_revision"],
        "task_bank_path": BANK_REL.as_posix(),
        "task_bank_digest": bank["sha256"],
        "evaluation_config_path": INTEGRATED_EVALUATION_REL.as_posix(),
        "evaluation_config_digest": integrated_evaluation_digest(config),
        "evaluation_defaults_path": INTEGRATED_EVALUATION_DEFAULTS_REL.as_posix(),
        "evaluation_defaults_sha256": config["defaults_sha256"],
        "calibration_source_path": INTEGRATED_CALIBRATION_REL.as_posix(),
        "calibration_sha256": config["calibration_sha256"],
        "flow_package_digest": config["flow_package_digest"],
    }
    retained_source = _read_bounded_json(
        root / "source_lock.json", label="integrated source lock"
    )
    if strict_json(retained_source) != strict_json(source_lock):
        raise V4_6IntegratedApplicationArtifactError("integrated source lock changed")
    _verify_prospective_selection(
        root / "selection.json",
        task_bank=task_bank,
        task_digest=identity["task_digest"],
    )
    environment = _read_bounded_json(
        root / "environment.json", label="integrated environment"
    )
    if (
        environment.get("schema_version") != INTEGRATED_APPLICATION_ENVIRONMENT_SCHEMA
        or environment.get("declared_ompl") != config["ompl"]
        or not isinstance(environment.get("python"), str)
        or not isinstance(environment.get("implementation"), str)
        or not isinstance(environment.get("platform"), str)
        or not isinstance(environment.get("packages"), Mapping)
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated environment record changed"
        )
    readme = (
        f"# V4.6 integrated application {scope}\n\n"
        "This package retains the exact shared physical tasks across all three arms "
        "and all seven planning, tracking, force, and flow policy cells. Failed, "
        "unavailable, and boundary outcomes remain in the attempted population. "
        "Unit rate and effort budgets are scientific normalizations, not motor "
        "models. OMPL results are a separately labeled supplementary demonstration.\n\n"
        f"- arm/task envelopes: {aggregate['n_envelopes']}\n"
        f"- policy trials: {aggregate['n_trials']}\n"
        f"- supplementary OMPL attempts: {aggregate['n_ompl_attempts']}\n"
        f"- generation revision: `{identity['source_revision']}`\n"
    )
    _verify_text(root / "README.md", readme, label="integrated README")
    return aggregate


def _verify_v4_6_package_contents(
    package: Path,
    *,
    repository: Path,
    scope: str,
    manifest: Mapping[str, Any],
    identity: Mapping[str, Any],
    bank: Mapping[str, Any],
    config: Mapping[str, Any],
    revision: str,
    deep: bool,
    deep_stride: int,
    workers: int,
) -> dict[str, Any]:
    shards = expected_integrated_application_shards(bank, config, scope=scope)
    inventory = _inventory(package, manifest=manifest, shards=shards)
    inventory_by_path = {str(item["path"]): item for item in inventory}
    _verify_resume(
        package,
        manifest=manifest,
        shards=shards,
        identity=identity,
    )
    if (
        sha256_file(
            package / "calibration/raw.jsonl.gz",
            max_bytes=MAX_INTEGRATED_SHARD_BYTES,
        )
        != config["calibration_sha256"]
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "retained integrated calibration bytes changed"
        )
    calibration_decision = load_integrated_calibration_report(
        config, bank, repo_root=repository
    )
    calibration_report = {
        "schema_version": INTEGRATED_APPLICATION_CALIBRATION_SCHEMA,
        "raw_path": "calibration/raw.jsonl.gz",
        "raw_sha256": config["calibration_sha256"],
        "decision": calibration_decision,
    }
    retained_calibration = _read_bounded_json(
        package / "calibration/report.json",
        label="integrated calibration report",
    )
    if strict_json(retained_calibration) != strict_json(calibration_report):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated calibration replay report changed"
        )
    view_paths = integrated_application_view_shard_paths(bank, scope=scope)
    view_source = {
        "scope": scope,
        "mission_id": manifest["mission_id"],
        "source_git_revision": manifest["source_git_revision"],
        "config_digest": identity["config_digest"],
        "bank_digest": identity["bank_digest"],
        "task_digest": identity["task_digest"],
        "campaign_id": identity["campaign_id"],
        "calibration_sha256": config["calibration_sha256"],
    }
    joined_by_pair, statuses, column_statuses = _verify_raw_population(
        package,
        repo_root=repository,
        scope=scope,
        bank=bank,
        config=config,
        deep=deep,
        deep_stride=deep_stride,
        view_paths=view_paths,
        view_source=view_source,
        inventory_by_path=inventory_by_path,
        workers=workers,
    )
    joined = _verify_joined_population(
        package,
        scope=scope,
        bank=bank,
        joined_by_pair=joined_by_pair,
    )
    ompl_count, ompl_statuses = _verify_ompl_population(
        package,
        scope=scope,
        bank=bank,
        config=config,
        repo_root=repository,
    )
    _verify_view_assets(package, scope=scope, bank=bank, paths=view_paths)
    aggregate = _verify_metadata(
        package,
        scope=scope,
        bank=bank,
        config=config,
        manifest=manifest,
        identity=identity,
        joined=joined,
        statuses=statuses,
        column_statuses=column_statuses,
        ompl_count=ompl_count,
        ompl_statuses=ompl_statuses,
        calibration_decision=calibration_decision,
    )
    for key in ("n_case_tasks", "n_envelopes", "n_trials", "n_ompl_attempts"):
        if manifest.get(key) != aggregate[key]:
            raise V4_6IntegratedApplicationArtifactError(
                f"integrated manifest {key} count changed"
            )
    if manifest.get("resume_ledger_status") != "superseded_by_atomic_manifest":
        raise V4_6IntegratedApplicationArtifactError(
            "integrated finalization status changed"
        )
    return {
        "package": manifest["package"],
        "scope": scope,
        "source_git_revision": revision,
        "files_digest": manifest["files_digest"],
        "n_case_tasks": aggregate["n_case_tasks"],
        "n_envelopes": aggregate["n_envelopes"],
        "n_trials": aggregate["n_trials"],
        "n_ompl_attempts": aggregate["n_ompl_attempts"],
    }


def verify_v4_6_integrated_application_artifact(
    root: Path | str,
    *,
    repo_root: Path | None = None,
    deep: bool = True,
    deep_stride: int = 1,
    workers: int = 1,
) -> dict[str, Any]:
    """Verify one finalized V4.6 package from its immutable raw records."""
    if deep_stride < 1:
        raise ValueError("deep_stride must be positive")
    if type(workers) is not int or not 1 <= workers <= MAX_INTEGRATED_REPLAY_WORKERS:
        raise ValueError(
            f"workers must be between 1 and {MAX_INTEGRATED_REPLAY_WORKERS}"
        )
    repository = (
        Path(__file__).resolve().parents[3]
        if repo_root is None
        else Path(repo_root).expanduser().resolve(strict=True)
    )
    package = Path(root).expanduser().resolve(strict=True)
    if not package.is_dir() or package.is_symlink():
        raise V4_6IntegratedApplicationArtifactError(
            "integrated package root must be a regular directory"
        )
    manifest = _read_bounded_json(
        package / "manifest.json", label="integrated manifest"
    )
    if (
        set(manifest) != _MANIFEST_FIELDS
        or manifest.get("schema_version") != INTEGRATED_APPLICATION_MANIFEST_SCHEMA
        or manifest.get("package_schema_version")
        != INTEGRATED_APPLICATION_PACKAGE_SCHEMA
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated manifest schema or fields changed"
        )
    scope = manifest.get("scope")
    if scope not in {"smoke", "study"}:
        raise V4_6IntegratedApplicationArtifactError(
            "integrated manifest scope changed"
        )
    assert isinstance(scope, str)
    if workers > 1 and (scope != "study" or not deep or deep_stride != 1):
        raise ValueError(
            "parallel replay requires stride-one live geometry for the study"
        )
    registered_root = _registered_root(scope)
    if (
        manifest.get("registered_root") != registered_root
        or manifest.get("package") != f"v4_6_integrated_application_{scope}"
        or package != (repository / registered_root).resolve(strict=True)
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated registered package root or identity changed"
        )
    registry = load_mission_registry(repository)
    if (
        manifest.get("mission_id") != registry.mission_id
        or registered_root not in registry.result_roots
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated package is outside the registered mission"
        )
    revision = manifest.get("source_git_revision")
    if (
        not isinstance(revision, str)
        or len(revision) not in {40, 64}
        or any(character not in "0123456789abcdef" for character in revision)
        or manifest.get("source_git_dirty") is not False
    ):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated package lacks a clean full source revision"
        )
    bank = load_integrated_task_bank(repository)
    validate_integrated_task_bank(bank, repo_root=repository)
    config = load_integrated_evaluation(repository)
    retained_bank = _read_bounded_json(
        package / "task_bank.json", label="retained integrated task bank"
    )
    retained_config = _read_bounded_json(
        package / "config.json", label="retained integrated config"
    )
    expected_task_bank = integrated_application_task_bank(bank, config, scope=scope)
    if strict_json(retained_bank) != strict_json(expected_task_bank):
        raise V4_6IntegratedApplicationArtifactError(
            "retained integrated task bank is not canonical"
        )
    if strict_json(retained_config) != strict_json(config):
        raise V4_6IntegratedApplicationArtifactError(
            "retained integrated config is not canonical"
        )
    _verify_source_revision(
        repository,
        revision,
        retained_bank=bank,
        retained_config=config,
    )
    inputs = integrated_application_campaign_inputs(bank, config, scope=scope)
    expected_identity = {
        "source_revision": revision,
        "config_digest": inputs.config_digest,
        "bank_digest": inputs.bank_digest,
        "task_digest": inputs.task_digest,
        "campaign_id": inputs.campaign_id,
    }
    identity = _mapping(
        manifest.get("production_identity"), "integrated production identity"
    )
    if strict_json(identity) != strict_json(expected_identity):
        raise V4_6IntegratedApplicationArtifactError(
            "integrated production identity changed"
        )
    for key, expected in (
        ("config_digest", inputs.config_digest),
        ("source_bank_digest", inputs.bank_digest),
        ("task_bank_digest", inputs.task_digest),
        ("calibration_sha256", config["calibration_sha256"]),
    ):
        if manifest.get(key) != expected:
            raise V4_6IntegratedApplicationArtifactError(
                f"integrated manifest {key} changed"
            )
    return _verify_v4_6_package_contents(
        package,
        repository=repository,
        scope=scope,
        manifest=manifest,
        identity=identity,
        bank=bank,
        config=config,
        revision=revision,
        deep=deep,
        deep_stride=deep_stride,
        workers=workers,
    )


__all__ = [
    "V4_6IntegratedApplicationArtifactError",
    "rebuild_integrated_bank_summary",
    "rebuild_integrated_joined_row",
    "verify_integrated_block_view_payload",
    "verify_integrated_trial",
    "verify_v4_6_integrated_application_artifact",
]
