"""Independent read-only verifier for finalized V4.5 potential-flow packages.

Scientific replay here does not call the production potential, policy,
integration, aggregate, refinement, or view evaluators.  Frozen task selectors
may reconstruct identities; numerical claims are rebuilt from raw records.
"""

from __future__ import annotations

import gzip
import hashlib
import math
import os
import subprocess
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field, replace
from multiprocessing import get_context
from pathlib import Path
from typing import Any, TypeVar

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.audits.v4_4_artifact import (
    inventory_digest,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.audits.v4_production_guard import (
    MAX_PRODUCTION_METADATA_BYTES,
    MAX_PRODUCTION_PACKAGE_ENTRIES,
    MAX_PRODUCTION_SHARD_BYTES,
    RESUME_LEDGER_NAME,
    RESUME_SCHEMA,
    load_mission_registry,
)
from inequality_mechanisms.experiments.v4.potential_flow import (
    PotentialFlowCaseBank,
    RetainedFlowArm,
    iter_potential_flow_field_specs,
    iter_potential_flow_run_specs,
    load_configured_potential_flow_case_banks,
    resolve_potential_flow_arms,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    POTENTIAL_FLOW_SMOKE_ROOT,
    POTENTIAL_FLOW_STUDY_ROOT,
    expected_field_rows,
    expected_primary_trajectory_attempts,
    expected_retained_refinement_attempts,
    field_grid_indices,
    flow_case_ids,
    load_potential_flow_contract,
    load_potential_flow_experiment,
    policy_ids,
    potential_flow_contract_digest,
    potential_flow_experiment_digest,
    potential_ids,
    trajectory_start_indices,
)
from inequality_mechanisms.flows.records import FlowRunSpec
from inequality_mechanisms.metrics.velocity import NEAR_SINGULAR_CONDITION
from inequality_mechanisms.transmission_geometry import (
    KinematicGeometrySnapshot,
    geometry_snapshot,
)

POTENTIAL_FLOW_PACKAGE_SCHEMA = "v4.5.potential_flow.package.v1"
POTENTIAL_FLOW_MANIFEST_SCHEMA = "v4.5.potential_flow.manifest.v1"
POTENTIAL_FLOW_TASK_BANK_SCHEMA = "v4.5.potential_flow.task_bank.v1"
POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA = "v4.5.potential_flow.trajectory_record.v1"
POTENTIAL_FLOW_AGGREGATE_SCHEMA = "v4.5.potential_flow.aggregate.v1"
POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA = "v4.5.potential_flow.paired_readout.v1"
POTENTIAL_FLOW_REFINEMENT_SCHEMA = "v4.5.potential_flow.refinement.v1"
POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA = "v4.5.potential_flow.adaptive_selection.v1"
POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA = (
    "v4.5.potential_flow.adaptive_selection_artifact.v1"
)
POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA = "v4.5.potential_flow.adaptive_refinement.v1"
POTENTIAL_FLOW_VALIDATION_SCHEMA = "v4.5.potential_flow.validation.v1"
POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA = "v4.5.potential_flow.run_envelope.v1"
POTENTIAL_FLOW_FIELD_SPEC_SCHEMA = "v4.5.potential_flow.field_spec.v1"
FLOW_RESULT_SCHEMA = "v4.5.potential_flow.result.v1"
FLOW_STATE_SCHEMA = "v4.5.potential_flow.state.v1"
FLOW_STEP_SCHEMA = "v4.5.potential_flow.step.v1"
FLOW_STOPPING_EVENT_AUDIT_SCHEMA = "v4.5.potential_flow.stopping_event_audit.v1"

MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES = 1_000_000
MAX_POTENTIAL_FLOW_METADATA_BYTES = MAX_PRODUCTION_METADATA_BYTES
MAX_POTENTIAL_FLOW_SHARD_BYTES = MAX_PRODUCTION_SHARD_BYTES
MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES = MAX_PRODUCTION_PACKAGE_ENTRIES
MAX_POTENTIAL_FLOW_REPLAY_WORKERS = 8

_FINAL_SHARD_ID = "final::manifest"
_REFINEMENT_SHARD_ID = "metadata::refinement"
_ADAPTIVE_SELECTION_SHARD_ID = "metadata::adaptive_selection"
_ADAPTIVE_REFINEMENT_SHARD_ID = "metadata::adaptive_refinement"
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ATOL = 1e-12
_RTOL = 1e-10
_TERMINAL_CODES = {
    "success",
    "stationary_non_goal",
    "stalled",
    "timeout",
    "start_unavailable",
    "snapshot_invalid",
    "inverse_unavailable",
    "integration_nonfinite",
    "domain_boundary_exit",
}
_POLICY_STATUSES = {
    "available",
    "actuator_rate_unavailable",
    "covariance_unavailable",
    "unsupported_covariance_shape",
    "snapshot_invalid",
}
_ADAPTIVE_REASON_ORDER = (
    "primary_numerical_failure",
    "primary_domain_boundary_exit",
    "q_covariant_terminal_mismatch",
    "q_covariant_endpoint_q_above_tolerance",
    "q_covariant_endpoint_x_over_l_above_tolerance",
)
_Left = TypeVar("_Left")
_Right = TypeVar("_Right")
_POTENTIAL_FIELDS = {
    "potential_id",
    "value",
    "gradient_q",
    "error_vector",
    "error_norm",
    "normalized_error",
    "normalization_scale",
    "goal_reached",
}
_POLICY_FIELDS = {
    "policy_id",
    "integration_coordinate",
    "status",
    "available",
    "actuator_rate_status",
    "raw_coordinate_rate",
    "commanded_coordinate_rate",
    "raw_u_dot",
    "commanded_u_dot",
    "q_dot",
    "x_dot",
    "applied_scale",
    "peak_rate_utilization",
    "potential_derivative",
    "predicted_potential_derivative",
    "descent_identity_residual",
    "rank_u_to_q",
}
_RANK_FIELDS = {
    "shape",
    "rank",
    "required_full_rank",
    "singular_values",
    "tolerance",
    "full_rank",
    "condition_number",
}
_FIELD_SPEC_FIELDS = {
    "schema_version",
    "field_id",
    "case_id",
    "mechanism_id",
    "arm_id",
    "sample_id",
    "goal_id",
    "grid_index",
    "target_grid_index",
    "potential_id",
    "policy_id",
    "u",
    "q",
    "x",
    "q_goal",
    "x_goal",
    "length_scale",
    "gain",
    "actuator_weight",
    "rate_limits",
    "success_tolerance",
    "config_digest",
    "source_identity",
}
_FIELD_FIELDS = {
    "schema_version",
    "record_kind",
    "field_id",
    "case_id",
    "mechanism_id",
    "sample_id",
    "potential_id",
    "policy_id",
    "spec",
    "status",
    "failure_code",
    "failure_message",
    "potential",
    "policy",
    "geometry",
}
_GEOMETRY_FIELDS = {
    "j_u_to_q",
    "j_q_to_x",
    "j_u_to_x",
    "rank_reports",
    "provenance",
}
_SPEC_FIELDS = {
    "run_id",
    "mechanism_id",
    "arm_id",
    "case_id",
    "start_id",
    "goal_id",
    "potential_id",
    "policy_id",
    "integration_coordinate",
    "start_u",
    "start_q",
    "start_x",
    "q_goal",
    "x_goal",
    "length_scale",
    "dt",
    "horizon",
    "gain",
    "actuator_weight",
    "rate_limits",
    "success_tolerance",
    "stationary_gradient_tolerance",
    "stall_window",
    "stall_relative_tolerance",
    "state_match_tolerance",
    "source_identity",
}
_SUMMARY_FIELDS = {
    "schema_version",
    "spec",
    "run_id",
    "mechanism_id",
    "arm_id",
    "case_id",
    "start_id",
    "goal_id",
    "potential_id",
    "policy_id",
    "integration_coordinate",
    "terminal_code",
    "terminal_message",
    "final_t",
    "final_u",
    "final_q",
    "final_x",
    "completed_steps",
    "attempted_steps",
    "metrics",
    "retained_state_records",
    "retained_step_records",
}
_STATE_FIELDS = {
    "schema_version",
    "index",
    "t",
    "u",
    "q",
    "x",
    "potential",
    "coordinate_realization_residual",
}
_STEP_FIELDS = {
    "schema_version",
    "index",
    "t",
    "u",
    "q",
    "x",
    "potential",
    "policy",
    "j_u_to_q",
    "j_q_to_x",
    "j_u_to_x",
    "rank_reports",
    "coordinate_command_delta_norm",
    "actuator_command_delta_norm",
}
_EVENT_FIELDS = {
    "code",
    "time",
    "message",
    "time_bracket",
    "accepted_u",
    "accepted_q",
    "attempted_u",
    "attempted_q",
    "policy_status",
    "detail",
}
_METRIC_FIELDS = {
    "elapsed_policy_time",
    "terminal_error",
    "normalized_terminal_error",
    "initial_potential",
    "final_potential",
    "potential_decrease",
    "path_length_u",
    "path_length_q",
    "path_length_x",
    "peak_rate_utilization",
    "initial_coordinate_command_jump",
    "max_coordinate_command_delta",
    "initial_actuator_command_jump",
    "max_actuator_command_delta",
    "potential_increase_count",
    "max_potential_increase",
    "max_coordinate_realization_residual",
}
_ENVELOPE_FIELDS = {
    "schema_version",
    "record_kind",
    "run_id",
    "case_id",
    "mechanism_id",
    "potential_id",
    "policy_id",
    "run_kind",
    "dt",
    "payload",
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
    "n_field_rows",
    "n_primary_trajectory_attempts",
    "n_retained_refinement_attempts",
    "n_adaptive_refinement_attempts",
    "resume_ledger_status",
    "n_files",
    "files",
    "files_digest",
}


class V4_5PotentialFlowArtifactError(ValueError):
    """A retained V4.5 package or scientific record failed replay."""

    failure_code = "v4_5_potential_flow_artifact_invalid"


def _mapping(value: Any, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise V4_5PotentialFlowArtifactError(f"{label} must be an object")
    return value


def _exact_fields(value: Mapping[str, Any], expected: set[str], label: str) -> None:
    if set(value) != expected:
        raise V4_5PotentialFlowArtifactError(f"{label} field set changed")


def _finite_float(value: Any, label: str) -> float:
    if isinstance(value, bool):
        raise V4_5PotentialFlowArtifactError(f"{label} must be finite numeric")
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(f"{label} must be finite numeric") from exc
    if not math.isfinite(result):
        raise V4_5PotentialFlowArtifactError(f"{label} must be finite numeric")
    return result


def _vector(value: Any, label: str, *, size: int | None = None) -> NDArray[np.float64]:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(
            f"{label} must be a finite vector"
        ) from exc
    if (
        result.ndim != 1
        or result.size == 0
        or (size is not None and result.size != size)
        or not np.all(np.isfinite(result))
    ):
        raise V4_5PotentialFlowArtifactError(f"{label} must be a finite vector")
    return result


def _optional_vector(
    value: Any, label: str, *, size: int | None = None
) -> NDArray[np.float64] | None:
    return None if value is None else _vector(value, label, size=size)


def _matrix(
    value: Any, label: str, *, shape: tuple[int, int] | None = None
) -> NDArray[np.float64]:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(
            f"{label} must be a finite matrix"
        ) from exc
    if (
        result.ndim != 2
        or 0 in result.shape
        or (shape is not None and result.shape != shape)
        or not np.all(np.isfinite(result))
    ):
        raise V4_5PotentialFlowArtifactError(f"{label} must be a finite matrix")
    return result


def _close(left: Any, right: Any, label: str, *, atol: float = _ATOL) -> None:
    try:
        equal = np.allclose(
            np.asarray(left, dtype=np.float64),
            np.asarray(right, dtype=np.float64),
            rtol=_RTOL,
            atol=atol,
        )
    except (TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(f"{label} is not numeric") from exc
    if not bool(equal):
        raise V4_5PotentialFlowArtifactError(f"{label} mismatch")


def _optional_close(left: Any, right: float | None, label: str) -> None:
    if right is None:
        if left is not None:
            raise V4_5PotentialFlowArtifactError(f"{label} must be unavailable")
    elif left is None:
        raise V4_5PotentialFlowArtifactError(f"{label} is missing")
    else:
        _close(left, right, label)


def _rank_report(
    value: Any, matrix: NDArray[np.float64], label: str
) -> Mapping[str, Any]:
    report = _mapping(value, label)
    _exact_fields(report, _RANK_FIELDS, label)
    shape_raw = report.get("shape")
    if (
        not isinstance(shape_raw, Sequence)
        or isinstance(shape_raw, (str, bytes))
        or list(shape_raw) != [int(matrix.shape[0]), int(matrix.shape[1])]
    ):
        raise V4_5PotentialFlowArtifactError(f"{label} shape mismatch")
    tolerance = _finite_float(report.get("tolerance"), f"{label} tolerance")
    if tolerance < 0.0:
        raise V4_5PotentialFlowArtifactError(f"{label} tolerance is negative")
    required = min(matrix.shape)
    singular = np.linalg.svd(matrix, compute_uv=False)
    retained_singular = _vector(
        report.get("singular_values"),
        f"{label} retained singular values",
        size=required,
    )
    if np.any(retained_singular < 0.0) or np.any(np.diff(retained_singular) > 0.0):
        raise V4_5PotentialFlowArtifactError(f"{label} singular values are unordered")
    _close(retained_singular, singular, f"{label} singular values")
    rank = int(np.count_nonzero(singular > tolerance))
    if int(np.count_nonzero(retained_singular > tolerance)) != rank:
        raise V4_5PotentialFlowArtifactError(f"{label} retained rank mismatch")
    if type(report.get("rank")) is not int or int(report["rank"]) != rank:
        raise V4_5PotentialFlowArtifactError(f"{label} rank mismatch")
    if (
        type(report.get("required_full_rank")) is not int
        or int(report["required_full_rank"]) != required
    ):
        raise V4_5PotentialFlowArtifactError(f"{label} required rank mismatch")
    if type(report.get("full_rank")) is not bool or bool(report["full_rank"]) != (
        rank == required
    ):
        raise V4_5PotentialFlowArtifactError(f"{label} full-rank decision mismatch")
    # The ratio amplifies last-bit SVD differences at near-singular states.
    # Verify its value against the authenticated retained singular values.
    if rank < required:
        if report.get("condition_number") is not None:
            raise V4_5PotentialFlowArtifactError(
                f"{label} condition must be unavailable"
            )
    else:
        condition = _finite_float(report.get("condition_number"), f"{label} condition")
        _close(
            condition,
            float(retained_singular[0] / retained_singular[-1]),
            f"{label} condition",
            atol=0.0,
        )
    return report


def _potential_replay(
    value: Any,
    *,
    potential_id: str,
    q: NDArray[np.float64],
    x: NDArray[np.float64],
    q_goal: NDArray[np.float64],
    x_goal: NDArray[np.float64],
    length_scale: float,
    success_tolerance: float,
    j_q_to_x: NDArray[np.float64] | None,
) -> NDArray[np.float64]:
    record = _mapping(value, "potential record")
    _exact_fields(record, _POTENTIAL_FIELDS, "potential record")
    if record.get("potential_id") != potential_id:
        raise V4_5PotentialFlowArtifactError("potential identity mismatch")
    if potential_id == "phi_q":
        error, gradient, scale = q - q_goal, q - q_goal, 1.0
    elif potential_id == "phi_x":
        error, scale = x - x_goal, length_scale
        gradient = (
            _vector(record.get("gradient_q"), "stored X gradient", size=q.size)
            if j_q_to_x is None
            else j_q_to_x.T @ error / length_scale**2
        )
    else:
        raise V4_5PotentialFlowArtifactError("unknown potential identity")
    error_norm = float(np.linalg.norm(error))
    normalized = error_norm / scale
    _close(record.get("error_vector"), error, "potential error vector")
    _close(record.get("gradient_q"), gradient, "potential gradient")
    _close(record.get("value"), 0.5 * normalized**2, "potential value")
    _close(record.get("error_norm"), error_norm, "potential error norm")
    _close(record.get("normalized_error"), normalized, "normalized potential error")
    _close(record.get("normalization_scale"), scale, "potential normalization")
    reached = normalized <= success_tolerance
    if (
        type(record.get("goal_reached")) is not bool
        or record["goal_reached"] != reached
    ):
        raise V4_5PotentialFlowArtifactError("potential goal decision mismatch")
    return gradient


def _policy_replay(
    value: Any,
    *,
    policy_id: str,
    gradient_q: NDArray[np.float64],
    j_u_to_q: NDArray[np.float64],
    j_q_to_x: NDArray[np.float64],
    rank_u_to_q: Mapping[str, Any],
    gain: float,
    actuator_weight: NDArray[np.float64],
    rate_limits: NDArray[np.float64],
) -> dict[str, NDArray[np.float64] | float | None]:
    record = _mapping(value, "policy record")
    _exact_fields(record, _POLICY_FIELDS, "policy record")
    if record.get("policy_id") != policy_id:
        raise V4_5PotentialFlowArtifactError("policy identity mismatch")
    if strict_json(record.get("rank_u_to_q")) != strict_json(rank_u_to_q):
        raise V4_5PotentialFlowArtifactError("policy inherited rank report mismatch")
    if actuator_weight.shape != (j_u_to_q.shape[1], j_u_to_q.shape[1]):
        raise V4_5PotentialFlowArtifactError("policy actuator weight shape mismatch")
    if not np.allclose(actuator_weight, actuator_weight.T, rtol=0.0, atol=1e-14):
        raise V4_5PotentialFlowArtifactError("policy actuator weight is nonsymmetric")
    if float(np.min(np.linalg.eigvalsh(actuator_weight))) <= 0.0:
        raise V4_5PotentialFlowArtifactError("policy actuator weight is not positive")
    full_rank = bool(rank_u_to_q["full_rank"])
    square = j_u_to_q.shape[0] == j_u_to_q.shape[1]
    integration_coordinate = "q" if policy_id == "q_euclidean" else "u"
    status, actuator_status = "available", "available"
    u_dot: NDArray[np.float64] | None
    q_dot: NDArray[np.float64] | None
    coordinate_rate: NDArray[np.float64] | None
    predicted: float | None
    if policy_id == "q_euclidean":
        q_dot, coordinate_rate = -gain * gradient_q, -gain * gradient_q
        predicted = float(-gain * np.dot(gradient_q, gradient_q))
        if square and full_rank:
            u_dot = np.asarray(np.linalg.solve(j_u_to_q, q_dot), dtype=np.float64)
        else:
            u_dot, status, actuator_status = (
                None,
                "actuator_rate_unavailable",
                "actuator_rate_unavailable",
            )
    elif policy_id == "u_euclidean":
        pulled = j_u_to_q.T @ gradient_q
        u_dot = np.asarray(
            np.linalg.solve(actuator_weight, -gain * pulled), dtype=np.float64
        )
        q_dot, coordinate_rate = j_u_to_q @ u_dot, u_dot
        predicted = float(
            -gain * np.dot(pulled, np.linalg.solve(actuator_weight, pulled))
        )
    elif policy_id == "u_covariant_q_control":
        if not square:
            status = "unsupported_covariance_shape"
        elif not full_rank:
            status = "covariance_unavailable"
        if status != "available":
            u_dot = None
            q_dot = None
            coordinate_rate = None
            predicted = None
            actuator_status = "actuator_rate_unavailable"
        else:
            u_dot = np.asarray(
                np.linalg.solve(j_u_to_q, -gain * gradient_q), dtype=np.float64
            )
            q_dot, coordinate_rate = j_u_to_q @ u_dot, u_dot
            predicted = float(-gain * np.dot(gradient_q, gradient_q))
    else:
        raise V4_5PotentialFlowArtifactError("unknown policy identity")
    available = coordinate_rate is not None
    if record.get("integration_coordinate") != integration_coordinate:
        raise V4_5PotentialFlowArtifactError("policy integration coordinate mismatch")
    if record.get("status") != status:
        raise V4_5PotentialFlowArtifactError("policy status mismatch")
    if record.get("actuator_rate_status") != actuator_status:
        raise V4_5PotentialFlowArtifactError("actuator-rate status mismatch")
    if type(record.get("available")) is not bool or record["available"] != available:
        raise V4_5PotentialFlowArtifactError("policy availability mismatch")
    _close(record.get("applied_scale"), 1.0, "policy applied scale")
    expected_x = None if q_dot is None else j_q_to_x @ q_dot
    for key, expected in (
        ("raw_coordinate_rate", coordinate_rate),
        ("commanded_coordinate_rate", coordinate_rate),
        ("raw_u_dot", u_dot),
        ("commanded_u_dot", u_dot),
        ("q_dot", q_dot),
        ("x_dot", expected_x),
    ):
        if expected is None:
            if record.get(key) is not None:
                raise V4_5PotentialFlowArtifactError(
                    f"policy {key} must be unavailable"
                )
        else:
            _close(record.get(key), expected, f"policy {key}")
    utilization = None if u_dot is None else float(np.max(np.abs(u_dot) / rate_limits))
    derivative = None if q_dot is None else float(np.dot(gradient_q, q_dot))
    residual = (
        None if derivative is None or predicted is None else derivative - predicted
    )
    for key, expected_scalar in (
        ("peak_rate_utilization", utilization),
        ("potential_derivative", derivative),
        ("predicted_potential_derivative", predicted),
        ("descent_identity_residual", residual),
    ):
        _optional_close(record.get(key), expected_scalar, f"policy {key}")
    return {
        "coordinate_rate": coordinate_rate,
        "u_dot": u_dot,
        "q_dot": q_dot,
        "x_dot": expected_x,
        "utilization": utilization,
    }


def _geometry_replay(
    value: Any, *, expected_snapshot: KinematicGeometrySnapshot | None = None
) -> tuple[
    NDArray[np.float64], NDArray[np.float64], NDArray[np.float64], Mapping[str, Any]
]:
    geometry = _mapping(value, "field geometry")
    _exact_fields(geometry, _GEOMETRY_FIELDS, "field geometry")
    j_g, j_f, j_xu = (
        _matrix(geometry.get("j_u_to_q"), "J_g"),
        _matrix(geometry.get("j_q_to_x"), "J_f"),
        _matrix(geometry.get("j_u_to_x"), "J_xu"),
    )
    if j_f.shape[1] != j_g.shape[0] or j_xu.shape != (j_f.shape[0], j_g.shape[1]):
        raise V4_5PotentialFlowArtifactError("field Jacobian dimensions changed")
    _close(j_xu, j_f @ j_g, "composite Jacobian")
    reports = _mapping(geometry.get("rank_reports"), "field rank reports")
    if set(reports) != {"u_to_q", "q_to_x", "u_to_x"}:
        raise V4_5PotentialFlowArtifactError("field rank-report set changed")
    rank_u_to_q = _rank_report(reports["u_to_q"], j_g, "U-to-Q rank")
    _rank_report(reports["q_to_x"], j_f, "Q-to-X rank")
    _rank_report(reports["u_to_x"], j_xu, "U-to-X rank")
    _mapping(geometry.get("provenance"), "field geometry provenance")
    if expected_snapshot is not None:
        for observed, expected, label in (
            (j_g, expected_snapshot.j_u_to_q, "retained J_g"),
            (j_f, expected_snapshot.j_q_to_x, "retained J_f"),
            (j_xu, expected_snapshot.j_u_to_x, "retained J_xu"),
        ):
            _close(observed, expected, label)
        expected_ranks = {
            "u_to_q": expected_snapshot.rank_u_to_q.to_dict(),
            "q_to_x": expected_snapshot.rank_q_to_x.to_dict(),
            "u_to_x": expected_snapshot.rank_u_to_x.to_dict(),
        }
        for key in ("u_to_q", "q_to_x", "u_to_x"):
            _rank_decision_matches_live(
                _mapping(reports[key], f"retained {key} rank"),
                expected_ranks[key],
                f"retained {key} rank",
            )
        if strict_json(geometry.get("provenance")) != strict_json(
            expected_snapshot.provenance
        ):
            raise V4_5PotentialFlowArtifactError(
                "retained geometry provenance mismatch"
            )
    return j_g, j_f, j_xu, rank_u_to_q


def verify_potential_flow_field_record(
    record: Mapping[str, Any],
    *,
    expected_spec: Mapping[str, Any] | None = None,
    expected_snapshot: KinematicGeometrySnapshot | None = None,
) -> dict[str, Any]:
    """Independently replay one retained field record."""
    _exact_fields(record, _FIELD_FIELDS, "field record")
    if (
        record.get("schema_version") != POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA
        or record.get("record_kind") != "field"
    ):
        raise V4_5PotentialFlowArtifactError("field record schema changed")
    spec = _mapping(record.get("spec"), "field spec")
    _exact_fields(spec, _FIELD_SPEC_FIELDS, "field spec")
    if spec.get("schema_version") != POTENTIAL_FLOW_FIELD_SPEC_SCHEMA:
        raise V4_5PotentialFlowArtifactError("field spec schema changed")
    if expected_spec is not None and strict_json(spec) != strict_json(expected_spec):
        raise V4_5PotentialFlowArtifactError("field task identity mismatch")
    for key in (
        "field_id",
        "case_id",
        "mechanism_id",
        "sample_id",
        "potential_id",
        "policy_id",
    ):
        if record.get(key) != spec.get(key):
            raise V4_5PotentialFlowArtifactError(f"field envelope {key} mismatch")
    if record.get("status") not in _POLICY_STATUSES:
        raise V4_5PotentialFlowArtifactError("field status is untyped")
    if record.get("geometry") is None:
        if (
            record.get("status") != "snapshot_invalid"
            or record.get("potential") is not None
            or record.get("policy") is not None
            or not isinstance(record.get("failure_code"), str)
        ):
            raise V4_5PotentialFlowArtifactError("invalid field row is inconsistent")
        return {
            "field_id": spec["field_id"],
            "case_id": spec["case_id"],
            "status": "snapshot_invalid",
        }
    if (
        record.get("failure_code") is not None
        or record.get("failure_message") is not None
    ):
        raise V4_5PotentialFlowArtifactError("valid field row retains a failure")
    j_g, j_f, _j_xu, rank_u_to_q = _geometry_replay(
        record["geometry"], expected_snapshot=expected_snapshot
    )
    q, u, x = (
        _vector(spec.get("q"), "field Q", size=j_g.shape[0]),
        _vector(spec.get("u"), "field U", size=j_g.shape[1]),
        _vector(spec.get("x"), "field X", size=j_f.shape[0]),
    )
    q_goal = _vector(spec.get("q_goal"), "field Q goal", size=q.size)
    x_goal = _vector(spec.get("x_goal"), "field X goal", size=x.size)
    if expected_snapshot is not None:
        _close(u, expected_snapshot.u, "retained field U")
        _close(q, expected_snapshot.q, "retained field Q")
        _close(x, expected_snapshot.x, "retained field X")
    length_scale = _finite_float(spec.get("length_scale"), "field length scale")
    gain = _finite_float(spec.get("gain"), "field gain")
    tolerance = _finite_float(spec.get("success_tolerance"), "field success tolerance")
    if min(length_scale, gain, tolerance) <= 0.0:
        raise V4_5PotentialFlowArtifactError("field numerical contract has bad sign")
    weight = _matrix(
        spec.get("actuator_weight"), "field actuator weight", shape=(u.size, u.size)
    )
    limits = _vector(spec.get("rate_limits"), "field rate limits", size=u.size)
    if np.any(limits <= 0.0):
        raise V4_5PotentialFlowArtifactError("field rate limits must be positive")
    gradient = _potential_replay(
        record.get("potential"),
        potential_id=str(spec["potential_id"]),
        q=q,
        x=x,
        q_goal=q_goal,
        x_goal=x_goal,
        length_scale=length_scale,
        success_tolerance=tolerance,
        j_q_to_x=j_f,
    )
    _policy_replay(
        record.get("policy"),
        policy_id=str(spec["policy_id"]),
        gradient_q=gradient,
        j_u_to_q=j_g,
        j_q_to_x=j_f,
        rank_u_to_q=rank_u_to_q,
        gain=gain,
        actuator_weight=weight,
        rate_limits=limits,
    )
    policy = _mapping(record["policy"], "field policy")
    if record.get("status") != policy.get("status"):
        raise V4_5PotentialFlowArtifactError("field and policy status mismatch")
    return {
        "field_id": spec["field_id"],
        "case_id": spec["case_id"],
        "status": record["status"],
    }


def _rank_decision_matches_live(
    retained: Mapping[str, Any],
    live: Mapping[str, Any],
    label: str,
) -> None:
    """Compare inherited rank semantics without byte-comparing SVD diagnostics."""
    for key in ("shape", "rank", "required_full_rank", "full_rank"):
        if retained.get(key) != live.get(key):
            raise V4_5PotentialFlowArtifactError(f"{label} {key} changed")
    retained_tolerance = _finite_float(
        retained.get("tolerance"), f"{label} retained tolerance"
    )
    live_tolerance = _finite_float(live.get("tolerance"), f"{label} live tolerance")
    if not math.isclose(
        retained_tolerance,
        live_tolerance,
        rel_tol=1e-12,
        abs_tol=0.0,
    ):
        raise V4_5PotentialFlowArtifactError(f"{label} tolerance changed")
    if _rank_physical_status(retained) != _rank_physical_status(live):
        raise V4_5PotentialFlowArtifactError(f"{label} physical status changed")


def _rank_physical_status(report: Mapping[str, Any]) -> str:
    rank = int(report["rank"])
    required = int(report["required_full_rank"])
    if rank == 0:
        return "bounded_zero_rank"
    if rank < required:
        return "bounded_rank_deficient"
    condition = report.get("condition_number")
    if condition is not None and float(condition) >= NEAR_SINGULAR_CONDITION:
        return "near_singular"
    return "regular"


def _step_geometry(
    step: Mapping[str, Any],
) -> tuple[
    NDArray[np.float64],
    NDArray[np.float64],
    NDArray[np.float64],
    Mapping[str, Any],
]:
    j_g = _matrix(step.get("j_u_to_q"), "step J_g")
    j_f = _matrix(step.get("j_q_to_x"), "step J_f")
    j_xu = _matrix(step.get("j_u_to_x"), "step J_xu")
    if j_f.shape[1] != j_g.shape[0] or j_xu.shape != (
        j_f.shape[0],
        j_g.shape[1],
    ):
        raise V4_5PotentialFlowArtifactError("step Jacobian dimensions changed")
    _close(j_xu, j_f @ j_g, "step composite Jacobian")
    reports = _mapping(step.get("rank_reports"), "step rank reports")
    if set(reports) != {"u_to_q", "q_to_x", "u_to_x"}:
        raise V4_5PotentialFlowArtifactError("step rank-report set changed")
    rank_u_to_q = _rank_report(reports["u_to_q"], j_g, "step U-to-Q rank")
    _rank_report(reports["q_to_x"], j_f, "step Q-to-X rank")
    _rank_report(reports["u_to_x"], j_xu, "step U-to-X rank")
    return j_g, j_f, j_xu, rank_u_to_q


def _live_snapshot(robot: Any, u: NDArray[np.float64]) -> KinematicGeometrySnapshot:
    try:
        state = robot.state_from_input(u)
        return geometry_snapshot(robot, state)
    except (ValueError, ArithmeticError, np.linalg.LinAlgError) as exc:
        raise V4_5PotentialFlowArtifactError(
            "stored accepted U is not live-realizable"
        ) from exc


def _assert_live_snapshot(
    *,
    u: NDArray[np.float64],
    q: NDArray[np.float64],
    x: NDArray[np.float64],
    snapshot: KinematicGeometrySnapshot,
    step: Mapping[str, Any] | None,
) -> None:
    _close(u, snapshot.u, "live accepted U")
    _close(q, snapshot.q, "live accepted Q")
    _close(x, snapshot.x, "live accepted X")
    if step is None:
        return
    for stored, live, label in (
        (step["j_u_to_q"], snapshot.j_u_to_q, "live step J_g"),
        (step["j_q_to_x"], snapshot.j_q_to_x, "live step J_f"),
        (step["j_u_to_x"], snapshot.j_u_to_x, "live step J_xu"),
    ):
        _close(stored, live, label)
    reports = _mapping(step["rank_reports"], "step rank reports")
    live_reports = {
        "u_to_q": snapshot.rank_u_to_q.to_dict(),
        "q_to_x": snapshot.rank_q_to_x.to_dict(),
        "u_to_x": snapshot.rank_u_to_x.to_dict(),
    }
    for key in ("u_to_q", "q_to_x", "u_to_x"):
        _rank_decision_matches_live(
            _mapping(reports[key], f"stored {key} rank"),
            live_reports[key],
            f"live {key} rank",
        )


def _spec_dict(expected: Mapping[str, Any] | FlowRunSpec) -> Mapping[str, Any]:
    return expected.to_dict() if isinstance(expected, FlowRunSpec) else expected


def _envelope_identity(
    envelope: Mapping[str, Any],
    spec: Mapping[str, Any],
) -> None:
    _exact_fields(envelope, _ENVELOPE_FIELDS, "trajectory envelope")
    if envelope.get("schema_version") != POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA:
        raise V4_5PotentialFlowArtifactError("trajectory envelope schema changed")
    source = _mapping(spec.get("source_identity"), "flow source identity")
    expected = {
        "run_id": spec["run_id"],
        "case_id": spec["case_id"],
        "mechanism_id": spec["mechanism_id"],
        "potential_id": spec["potential_id"],
        "policy_id": spec["policy_id"],
        "run_kind": source.get("run_kind"),
    }
    for key, value in expected.items():
        if envelope.get(key) != value:
            raise V4_5PotentialFlowArtifactError(f"trajectory envelope {key} mismatch")
    _close(envelope.get("dt"), spec["dt"], "trajectory envelope dt")


def _attempt_parts(
    records: Sequence[Mapping[str, Any]],
) -> tuple[
    Mapping[str, Any],
    list[Mapping[str, Any]],
    list[Mapping[str, Any]],
    Mapping[str, Any],
]:
    if len(records) < 2:
        raise V4_5PotentialFlowArtifactError("trajectory attempt is truncated")
    if records[0].get("record_kind") != "attempt_summary":
        raise V4_5PotentialFlowArtifactError("trajectory summary must be first")
    if records[-1].get("record_kind") != "terminal_event":
        raise V4_5PotentialFlowArtifactError("trajectory terminal event must be last")
    summary = _mapping(records[0].get("payload"), "trajectory summary")
    states: list[Mapping[str, Any]] = []
    steps: list[Mapping[str, Any]] = []
    phase = "state"
    for envelope in records[1:-1]:
        kind = envelope.get("record_kind")
        payload = _mapping(envelope.get("payload"), "trajectory child payload")
        if kind == "state" and phase == "state":
            states.append(payload)
        elif kind == "step":
            phase = "step"
            steps.append(payload)
        else:
            raise V4_5PotentialFlowArtifactError(
                "trajectory child record order changed"
            )
    event = _mapping(records[-1].get("payload"), "trajectory terminal event")
    return summary, states, steps, event


def _path_length(values: Sequence[NDArray[np.float64]]) -> float:
    return sum(
        float(np.linalg.norm(right - left)) for left, right in zip(values, values[1:])
    )


def _metric_close(metrics: Mapping[str, Any], key: str, expected: float | None) -> None:
    _optional_close(metrics.get(key), expected, f"trajectory metric {key}")


def _empty_start_metrics(spec: Mapping[str, Any]) -> dict[str, float | int | None]:
    potential_id = str(spec["potential_id"])
    if potential_id == "phi_q":
        error = float(
            np.linalg.norm(
                _vector(spec["start_q"], "start Q") - _vector(spec["q_goal"], "Q goal")
            )
        )
        normalized = error
    else:
        error = float(
            np.linalg.norm(
                _vector(spec["start_x"], "start X") - _vector(spec["x_goal"], "X goal")
            )
        )
        normalized = error / _finite_float(spec["length_scale"], "length scale")
    potential = 0.5 * normalized**2
    return {
        "elapsed_policy_time": 0.0,
        "terminal_error": error,
        "normalized_terminal_error": normalized,
        "initial_potential": potential,
        "final_potential": potential,
        "potential_decrease": 0.0,
        "path_length_u": 0.0,
        "path_length_q": 0.0,
        "path_length_x": 0.0,
        "peak_rate_utilization": None,
        "initial_coordinate_command_jump": None,
        "max_coordinate_command_delta": None,
        "initial_actuator_command_jump": None,
        "max_actuator_command_delta": None,
        "potential_increase_count": 0,
        "max_potential_increase": 0.0,
        "max_coordinate_realization_residual": 0.0,
    }


def verify_potential_flow_trajectory_records(
    records: Sequence[Mapping[str, Any]],
    *,
    expected_spec: Mapping[str, Any] | FlowRunSpec | None = None,
    live_robot: Any | None = None,
    deep_stride: int = 1,
) -> dict[str, Any]:
    """Replay one flattened trajectory without the production flow evaluators."""
    if deep_stride < 1:
        raise ValueError("deep_stride must be positive")
    summary, states, steps, event = _attempt_parts(records)
    _exact_fields(summary, _SUMMARY_FIELDS, "trajectory summary")
    if summary.get("schema_version") != FLOW_RESULT_SCHEMA:
        raise V4_5PotentialFlowArtifactError("trajectory summary schema changed")
    spec = _mapping(summary.get("spec"), "trajectory spec")
    _exact_fields(spec, _SPEC_FIELDS, "trajectory spec")
    if expected_spec is not None and strict_json(spec) != strict_json(
        _spec_dict(expected_spec)
    ):
        raise V4_5PotentialFlowArtifactError("trajectory task identity mismatch")
    for envelope in records:
        _envelope_identity(envelope, spec)
    for key in (
        "run_id",
        "mechanism_id",
        "arm_id",
        "case_id",
        "start_id",
        "goal_id",
        "potential_id",
        "policy_id",
        "integration_coordinate",
    ):
        if summary.get(key) != spec.get(key):
            raise V4_5PotentialFlowArtifactError(f"trajectory summary {key} mismatch")
    policy_id = str(spec["policy_id"])
    potential_id = str(spec["potential_id"])
    expected_coordinate = "q" if policy_id == "q_euclidean" else "u"
    if spec.get("integration_coordinate") != expected_coordinate:
        raise V4_5PotentialFlowArtifactError(
            "trajectory integration coordinate changed"
        )
    code = summary.get("terminal_code")
    if code not in _TERMINAL_CODES or event.get("code") != code:
        raise V4_5PotentialFlowArtifactError("trajectory terminal code is invalid")
    _exact_fields(event, _EVENT_FIELDS, "trajectory terminal event")
    if summary.get("terminal_message") != event.get("message"):
        raise V4_5PotentialFlowArtifactError("trajectory terminal message changed")
    if type(summary.get("retained_state_records")) is not int or summary[
        "retained_state_records"
    ] != len(states):
        raise V4_5PotentialFlowArtifactError("trajectory retained state count changed")
    if type(summary.get("retained_step_records")) is not int or summary[
        "retained_step_records"
    ] != len(steps):
        raise V4_5PotentialFlowArtifactError("trajectory retained step count changed")
    completed = max(0, len(states) - 1)
    if summary.get("completed_steps") != completed or summary.get(
        "attempted_steps"
    ) != len(steps):
        raise V4_5PotentialFlowArtifactError("trajectory attempt counts changed")

    dt = _finite_float(spec.get("dt"), "trajectory dt")
    horizon = _finite_float(spec.get("horizon"), "trajectory horizon")
    length_scale = _finite_float(spec.get("length_scale"), "trajectory length scale")
    gain = _finite_float(spec.get("gain"), "trajectory gain")
    success_tolerance = _finite_float(
        spec.get("success_tolerance"), "trajectory success tolerance"
    )
    stationary_tolerance = _finite_float(
        spec.get("stationary_gradient_tolerance"),
        "trajectory stationary tolerance",
    )
    stall_window = _finite_float(spec.get("stall_window"), "trajectory stall window")
    stall_relative = _finite_float(
        spec.get("stall_relative_tolerance"), "trajectory stall tolerance"
    )
    state_tolerance = _finite_float(
        spec.get("state_match_tolerance"), "trajectory state-match tolerance"
    )
    if (
        min(
            dt,
            horizon,
            length_scale,
            gain,
            success_tolerance,
            stall_window,
            stall_relative,
        )
        <= 0.0
        or stationary_tolerance < 0.0
        or state_tolerance < 0.0
        or not math.isclose(horizon / dt, round(horizon / dt), abs_tol=1e-10)
    ):
        raise V4_5PotentialFlowArtifactError("trajectory numerical contract changed")
    start_u = _vector(spec.get("start_u"), "trajectory start U")
    start_q = _vector(spec.get("start_q"), "trajectory start Q")
    start_x = _vector(spec.get("start_x"), "trajectory start X")
    q_goal = _vector(spec.get("q_goal"), "trajectory Q goal", size=start_q.size)
    x_goal = _vector(spec.get("x_goal"), "trajectory X goal", size=start_x.size)
    weight = _matrix(
        spec.get("actuator_weight"),
        "trajectory actuator weight",
        shape=(start_u.size, start_u.size),
    )
    limits = _vector(
        spec.get("rate_limits"), "trajectory rate limits", size=start_u.size
    )
    if np.any(limits <= 0.0):
        raise V4_5PotentialFlowArtifactError("trajectory rate limits changed")

    state_u: list[NDArray[np.float64]] = []
    state_q: list[NDArray[np.float64]] = []
    state_x: list[NDArray[np.float64]] = []
    state_potential: list[Mapping[str, Any]] = []
    residuals: list[float] = []
    live_snapshots: list[KinematicGeometrySnapshot | None] = []
    for index, state in enumerate(states):
        _exact_fields(state, _STATE_FIELDS, f"trajectory state {index}")
        if (
            state.get("schema_version") != FLOW_STATE_SCHEMA
            or state.get("index") != index
        ):
            raise V4_5PotentialFlowArtifactError("trajectory state identity changed")
        _close(state.get("t"), index * dt, f"trajectory state {index} time")
        u = _vector(state.get("u"), f"trajectory state {index} U", size=start_u.size)
        q = _vector(state.get("q"), f"trajectory state {index} Q", size=start_q.size)
        x = _vector(state.get("x"), f"trajectory state {index} X", size=start_x.size)
        residual = _finite_float(
            state.get("coordinate_realization_residual"),
            f"trajectory state {index} realization residual",
        )
        if residual < 0.0:
            raise V4_5PotentialFlowArtifactError("negative realization residual")
        state_u.append(u)
        state_q.append(q)
        state_x.append(x)
        residuals.append(residual)
        state_potential.append(_mapping(state.get("potential"), "state potential"))
        snapshot: KinematicGeometrySnapshot | None = None
        if live_robot is not None and (
            index % deep_stride == 0 or index == len(states) - 1
        ):
            snapshot = _live_snapshot(live_robot, u)
            _assert_live_snapshot(
                u=u,
                q=q,
                x=x,
                snapshot=snapshot,
                step=steps[index] if index < len(steps) else None,
            )
            if expected_coordinate == "q":
                try:
                    inverse = tuple(live_robot.states_from_output(q))
                except (ValueError, ArithmeticError) as exc:
                    raise V4_5PotentialFlowArtifactError(
                        "stored Q no longer has a certified inverse"
                    ) from exc
                if len(inverse) != 1:
                    raise V4_5PotentialFlowArtifactError(
                        "stored Q inverse is not unique"
                    )
                _close(inverse[0].state.u, u, "stored Q inverse U")
        live_snapshots.append(snapshot)
    if states:
        _close(state_u[0], start_u, "trajectory retained start U", atol=state_tolerance)
        _close(state_q[0], start_q, "trajectory retained start Q", atol=state_tolerance)
        _close(state_x[0], start_x, "trajectory retained start X", atol=state_tolerance)
        _close(residuals[0], 0.0, "trajectory initial realization residual")
    elif code not in {"start_unavailable", "snapshot_invalid"}:
        raise V4_5PotentialFlowArtifactError(
            "trajectory silently omitted accepted states"
        )

    coordinate_deltas: list[float] = []
    actuator_deltas: list[float] = []
    rate_utilizations: list[float] = []
    previous_coordinate = np.zeros(
        start_q.size if expected_coordinate == "q" else start_u.size
    )
    previous_actuator = np.zeros(start_u.size)
    for index, step in enumerate(steps):
        _exact_fields(step, _STEP_FIELDS, f"trajectory step {index}")
        if step.get("schema_version") != FLOW_STEP_SCHEMA or step.get("index") != index:
            raise V4_5PotentialFlowArtifactError("trajectory step identity changed")
        if index >= len(states):
            raise V4_5PotentialFlowArtifactError(
                "trajectory step lacks an accepted source state"
            )
        _close(step.get("t"), index * dt, f"trajectory step {index} time")
        _close(step.get("u"), state_u[index], f"trajectory step {index} U")
        _close(step.get("q"), state_q[index], f"trajectory step {index} Q")
        _close(step.get("x"), state_x[index], f"trajectory step {index} X")
        if strict_json(step.get("potential")) != strict_json(state_potential[index]):
            raise V4_5PotentialFlowArtifactError("step/state potential record mismatch")
        j_g, j_f, _j_xu, rank_u_to_q = _step_geometry(step)
        gradient = _potential_replay(
            step.get("potential"),
            potential_id=potential_id,
            q=state_q[index],
            x=state_x[index],
            q_goal=q_goal,
            x_goal=x_goal,
            length_scale=length_scale,
            success_tolerance=success_tolerance,
            j_q_to_x=j_f,
        )
        replay = _policy_replay(
            step.get("policy"),
            policy_id=policy_id,
            gradient_q=gradient,
            j_u_to_q=j_g,
            j_q_to_x=j_f,
            rank_u_to_q=rank_u_to_q,
            gain=gain,
            actuator_weight=weight,
            rate_limits=limits,
        )
        coordinate = replay["coordinate_rate"]
        actuator = replay["u_dot"]
        expected_coordinate_delta = (
            None
            if coordinate is None
            else float(np.linalg.norm(coordinate - previous_coordinate))
        )
        expected_actuator_delta = (
            None
            if actuator is None
            else float(np.linalg.norm(actuator - previous_actuator))
        )
        _optional_close(
            step.get("coordinate_command_delta_norm"),
            expected_coordinate_delta,
            f"trajectory step {index} coordinate delta",
        )
        _optional_close(
            step.get("actuator_command_delta_norm"),
            expected_actuator_delta,
            f"trajectory step {index} actuator delta",
        )
        if expected_coordinate_delta is not None:
            coordinate_deltas.append(expected_coordinate_delta)
            assert isinstance(coordinate, np.ndarray)
            previous_coordinate = coordinate
        if expected_actuator_delta is not None:
            actuator_deltas.append(expected_actuator_delta)
            assert isinstance(actuator, np.ndarray)
            previous_actuator = actuator
        utilization = replay["utilization"]
        if utilization is not None:
            assert isinstance(utilization, float)
            rate_utilizations.append(utilization)
        if index < completed:
            assert isinstance(coordinate, np.ndarray)
            current = state_q[index] if expected_coordinate == "q" else state_u[index]
            realized = (
                state_q[index + 1] if expected_coordinate == "q" else state_u[index + 1]
            )
            candidate = current + dt * coordinate
            realization_residual = float(np.linalg.norm(realized - candidate))
            _close(
                realized,
                candidate,
                f"trajectory Euler transition {index}",
                atol=state_tolerance if expected_coordinate == "q" else _ATOL,
            )
            if expected_coordinate == "q" and realization_residual > state_tolerance:
                raise V4_5PotentialFlowArtifactError(
                    "trajectory Q inverse realization exceeds state-match tolerance"
                )
            _close(
                residuals[index + 1],
                realization_residual,
                f"trajectory realization residual {index + 1}",
            )
    if len(steps) not in {completed, completed + 1}:
        raise V4_5PotentialFlowArtifactError(
            "trajectory accepted/attempted step relation changed"
        )

    # The terminal state has no stored step geometry.  A deep replay supplies it;
    # otherwise value/error checks remain independent while the gradient is retained.
    for index, potential in enumerate(state_potential):
        state_j_f: NDArray[np.float64] | None = None
        if index < len(steps):
            state_j_f = _matrix(steps[index]["j_q_to_x"], "state J_f")
        elif live_snapshots[index] is not None:
            live_snapshot = live_snapshots[index]
            assert live_snapshot is not None
            state_j_f = np.asarray(live_snapshot.j_q_to_x, dtype=np.float64)
        _potential_replay(
            potential,
            potential_id=potential_id,
            q=state_q[index],
            x=state_x[index],
            q_goal=q_goal,
            x_goal=x_goal,
            length_scale=length_scale,
            success_tolerance=success_tolerance,
            j_q_to_x=state_j_f,
        )

    metrics = _mapping(summary.get("metrics"), "trajectory metrics")
    _exact_fields(metrics, _METRIC_FIELDS, "trajectory metrics")
    if not states:
        expected_metrics = _empty_start_metrics(spec)
    else:
        values = [float(item["value"]) for item in state_potential]
        increases = [
            right - left for left, right in zip(values, values[1:]) if right > left
        ]
        expected_metrics = {
            "elapsed_policy_time": (len(states) - 1) * dt,
            "terminal_error": float(state_potential[-1]["error_norm"]),
            "normalized_terminal_error": float(state_potential[-1]["normalized_error"]),
            "initial_potential": values[0],
            "final_potential": values[-1],
            "potential_decrease": values[0] - values[-1],
            "path_length_u": _path_length(state_u),
            "path_length_q": _path_length(state_q),
            "path_length_x": _path_length(state_x),
            "peak_rate_utilization": max(rate_utilizations, default=None),
            "initial_coordinate_command_jump": coordinate_deltas[0]
            if coordinate_deltas
            else None,
            "max_coordinate_command_delta": max(coordinate_deltas, default=None),
            "initial_actuator_command_jump": actuator_deltas[0]
            if actuator_deltas
            else None,
            "max_actuator_command_delta": max(actuator_deltas, default=None),
            "potential_increase_count": len(increases),
            "max_potential_increase": max(increases, default=0.0),
            "max_coordinate_realization_residual": max(residuals),
        }
    for key, expected in expected_metrics.items():
        if key == "potential_increase_count":
            if type(metrics.get(key)) is not int or metrics[key] != expected:
                raise V4_5PotentialFlowArtifactError(
                    f"trajectory metric {key} mismatch"
                )
        else:
            _metric_close(
                metrics,
                key,
                None if expected is None else float(expected),
            )

    final_u = start_u if not states else state_u[-1]
    final_q = start_q if not states else state_q[-1]
    final_x = start_x if not states else state_x[-1]
    final_t = 0.0 if not states else (len(states) - 1) * dt
    _close(summary.get("final_u"), final_u, "trajectory final U")
    _close(summary.get("final_q"), final_q, "trajectory final Q")
    _close(summary.get("final_x"), final_x, "trajectory final X")
    _close(summary.get("final_t"), final_t, "trajectory final time")
    _close(event.get("time"), final_t, "trajectory event time")
    if states:
        _close(event.get("accepted_u"), final_u, "trajectory event accepted U")
        _close(event.get("accepted_q"), final_q, "trajectory event accepted Q")
    else:
        if event.get("accepted_u") is not None or event.get("accepted_q") is not None:
            raise V4_5PotentialFlowArtifactError(
                "empty start has an accepted event state"
            )
        _close(event.get("attempted_u"), start_u, "empty event attempted U")
        _close(event.get("attempted_q"), start_q, "empty event attempted Q")

    if states:
        final_potential = state_potential[-1]
        goal_reached = bool(final_potential["goal_reached"])
        final_gradient = _vector(final_potential["gradient_q"], "terminal gradient")
        n_steps = int(round(horizon / dt))
        if code == "success" and not goal_reached:
            raise V4_5PotentialFlowArtifactError("false trajectory success")
        if code == "stationary_non_goal" and (
            goal_reached or float(np.linalg.norm(final_gradient)) > stationary_tolerance
        ):
            raise V4_5PotentialFlowArtifactError("false stationary terminal outcome")
        if code in {"stalled", "timeout"}:
            if completed != n_steps or goal_reached:
                raise V4_5PotentialFlowArtifactError("false horizon terminal outcome")
            start_time = max(0.0, final_t - stall_window)
            baseline = next(
                value
                for index, value in enumerate(state_potential)
                if index * dt >= start_time - 1e-15
            )
            change = abs(float(final_potential["value"]) - float(baseline["value"]))
            stall_limit = stall_relative * max(1.0, float(state_potential[0]["value"]))
            expected_code = "stalled" if change <= stall_limit else "timeout"
            if code != expected_code:
                raise V4_5PotentialFlowArtifactError(
                    "stall/timeout classification mismatch"
                )
        if code == "inverse_unavailable" and steps:
            last_policy = _mapping(steps[-1]["policy"], "terminal policy")
            if (
                event.get("time_bracket") is None
                and last_policy.get("available") is not False
            ):
                raise V4_5PotentialFlowArtifactError("fake inverse-unavailable outcome")
            status = last_policy.get("status")
            if (
                status in {"covariance_unavailable", "unsupported_covariance_shape"}
                and event.get("policy_status") != status
            ):
                raise V4_5PotentialFlowArtifactError(
                    "inverse failure status was hidden"
                )
    if (
        code in {"domain_boundary_exit", "inverse_unavailable"}
        and event.get("time_bracket") is not None
    ):
        _close(event["time_bracket"], [final_t, final_t + dt], "terminal time bracket")
        attempted_candidate: NDArray[np.float64] | None = None
        if (
            steps
            and _mapping(steps[-1]["policy"], "terminal policy").get(
                "commanded_coordinate_rate"
            )
            is not None
        ):
            command = _vector(
                steps[-1]["policy"]["commanded_coordinate_rate"],
                "terminal attempted command",
            )
            current = final_q if expected_coordinate == "q" else final_u
            attempted_candidate = current + dt * command
        if attempted_candidate is not None:
            attempted = (
                event.get("attempted_q")
                if expected_coordinate == "q"
                else event.get("attempted_u")
            )
            if attempted is not None:
                _close(
                    attempted,
                    attempted_candidate,
                    "terminal attempted coordinate",
                )
    return {
        "run_id": spec["run_id"],
        "case_id": spec["case_id"],
        "mechanism_id": spec["mechanism_id"],
        "start_id": spec["start_id"],
        "goal_id": spec["goal_id"],
        "potential_id": potential_id,
        "policy_id": policy_id,
        "run_kind": _mapping(spec["source_identity"], "source identity")["run_kind"],
        "dt": dt,
        "terminal_code": code,
        "final_t": final_t,
        "final_q": final_q.tolist(),
        "final_x": final_x.tolist(),
        "metrics": dict(metrics),
        "retained_state_records": len(states),
        "retained_step_records": len(steps),
        "spec": dict(spec),
    }


def _sha256_json(payload: Any) -> str:
    return hashlib.sha256(strict_json(payload, indent=None).encode("utf-8")).hexdigest()


def _registered_root(scope: str) -> str:
    if scope == "smoke":
        return str(POTENTIAL_FLOW_SMOKE_ROOT.as_posix())
    if scope == "study":
        return str(POTENTIAL_FLOW_STUDY_ROOT.as_posix())
    raise V4_5PotentialFlowArtifactError("potential-flow scope is invalid")


def _data_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    cases = flow_case_ids(config, scope)
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    result = {
        f"field::{case_id}": f"cases/{case_id}/fields.jsonl.gz" for case_id in cases
    }
    for case_id in cases:
        for mechanism_id in mechanisms:
            if scope == "study":
                result[f"calibration::{case_id}::{mechanism_id}"] = (
                    f"cases/{case_id}/mechanisms/{mechanism_id}/calibration.jsonl.gz"
                )
            result[f"primary::{case_id}::{mechanism_id}"] = (
                f"cases/{case_id}/mechanisms/{mechanism_id}/primary.jsonl.gz"
            )
            if scope == "study":
                for potential_id in potential_ids(config):
                    for policy_id in policy_ids(config):
                        result[
                            "adaptive::"
                            f"{case_id}::{mechanism_id}::{potential_id}::{policy_id}"
                        ] = (
                            f"cases/{case_id}/mechanisms/{mechanism_id}/adaptive/"
                            f"{potential_id}/{policy_id}.jsonl.gz"
                        )
    return result


def _view_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    from inequality_mechanisms.visualization.v4.potential_flow import (
        potential_flow_view_shard_paths,
    )

    raw = potential_flow_view_shard_paths(config, scope=scope)
    return {str(key): str(value) for key, value in raw.items()}


def _expected_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    shards = _data_shards(config, scope=scope)
    shards.update(_view_shards(config, scope=scope))
    shards.update(
        {
            "metadata::aggregate": "aggregate.json",
            "metadata::config": "config.json",
            "metadata::contract": "contract.json",
            "metadata::identity": "production_identity.json",
            "metadata::index": "index.html",
            "metadata::paired": "paired_readout.jsonl.gz",
            "metadata::readme": "README.md",
            "metadata::selection": "selection.json",
            "metadata::source": "source_lock.json",
            "metadata::task_bank": "task_bank.json",
            "metadata::validation": "validation.json",
        }
    )
    if scope == "study":
        shards[_REFINEMENT_SHARD_ID] = "refinement.json"
        shards[_ADAPTIVE_SELECTION_SHARD_ID] = "adaptive_selection.json"
        shards[_ADAPTIVE_REFINEMENT_SHARD_ID] = "adaptive_refinement.jsonl.gz"
    shards[_FINAL_SHARD_ID] = "manifest.json"
    return shards


def _task_bank(
    config: Mapping[str, Any], contract: Mapping[str, Any], *, scope: str
) -> dict[str, Any]:
    common = _mapping(config.get("common"), "common config")
    scoped = _mapping(config.get(scope), f"{scope} config")
    payload: dict[str, Any] = {
        "schema_version": POTENTIAL_FLOW_TASK_BANK_SCHEMA,
        "scope": scope,
        "registered_root": _registered_root(scope),
        "case_ids": list(flow_case_ids(config, scope)),
        "mechanisms": list(common["mechanisms"]),
        "potentials": list(potential_ids(config)),
        "policies": list(policy_ids(config)),
        "field_grid_indices": [list(item) for item in field_grid_indices(config)],
        "trajectory_start_indices": [
            list(item) for item in trajectory_start_indices(config)
        ],
        "target_grid_index": list(common["target_grid_index"]),
        "base_dt": common["base_dt"],
        "horizon": common["horizon"],
        "expected_field_rows": expected_field_rows(config, scope),
        "expected_primary_trajectory_attempts": (
            expected_primary_trajectory_attempts(config, scope)
        ),
        "expected_retained_refinement_attempts": (
            expected_retained_refinement_attempts(config, scope)
        ),
        "scope_selection": dict(scoped),
        "source": dict(_mapping(config.get("source"), "source config")),
        "contract_digest": potential_flow_contract_digest(contract),
        "selection_statement": config["selection_statement"],
        "storage_policy": dict(_mapping(config.get("storage"), "storage config")),
        "storage_bounds": {
            "max_jsonl_record_bytes": MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES,
            "max_metadata_bytes": MAX_POTENTIAL_FLOW_METADATA_BYTES,
            "max_package_entries": MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES,
            "max_shard_bytes": MAX_POTENTIAL_FLOW_SHARD_BYTES,
            "trajectory_layout": (
                "one bounded attempt summary followed by separate state, step, "
                "and terminal-event records"
            ),
            "adaptive_partition_layout": (
                "one shard per case, mechanism, potential, and policy"
            ),
            "max_adaptive_attempts_per_shard": (
                0 if scope == "smoke" else 2 * len(trajectory_start_indices(config))
            ),
        },
        "data_shards": [
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(_data_shards(config, scope=scope).items())
        ],
        "view_shards": [
            {"shard_id": shard_id, "path": path}
            for shard_id, path in sorted(_view_shards(config, scope=scope).items())
        ],
    }
    if "refinement" in scoped:
        payload["refinement"] = dict(
            _mapping(scoped["refinement"], "refinement config")
        )
    return payload


def _read_bounded(path: Path, *, max_bytes: int, label: str) -> bytes:
    try:
        if not path.is_file() or path.is_symlink():
            raise V4_5PotentialFlowArtifactError(f"{label} is not a regular file")
        size = path.stat().st_size
        if size > max_bytes:
            raise V4_5PotentialFlowArtifactError(f"{label} exceeds its byte ceiling")
        with path.open("rb") as stream:
            content = stream.read(max_bytes + 1)
    except OSError as exc:
        raise V4_5PotentialFlowArtifactError(f"unable to read {label}") from exc
    if len(content) > max_bytes or len(content) != size:
        raise V4_5PotentialFlowArtifactError(
            f"{label} changed or exceeded its byte ceiling"
        )
    return content


def _read_json(path: Path, *, label: str) -> Mapping[str, Any]:
    try:
        payload = read_json_text(
            _read_bounded(
                path,
                max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
                label=label,
            ).decode("utf-8")
        )
    except UnicodeError as exc:
        raise V4_5PotentialFlowArtifactError(f"{label} is not UTF-8") from exc
    return _mapping(payload, label)


def _iter_gzip(
    path: Path,
    *,
    max_records: int,
) -> Iterator[Mapping[str, Any]]:
    if max_records < 0:
        raise ValueError("JSONL record ceiling must be nonnegative")
    if not path.is_file() or path.is_symlink():
        raise V4_5PotentialFlowArtifactError(f"gzip shard is not regular: {path}")
    observed = 0
    try:
        with gzip.open(path, "rb") as stream:
            while True:
                line = stream.readline(MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES + 1)
                if not line:
                    break
                if len(
                    line
                ) > MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES or not line.endswith(b"\n"):
                    raise V4_5PotentialFlowArtifactError(
                        "JSONL record exceeds its byte ceiling"
                    )
                if not line.strip():
                    raise V4_5PotentialFlowArtifactError("blank JSONL record")
                observed += 1
                if observed > max_records:
                    raise V4_5PotentialFlowArtifactError(
                        "JSONL record count exceeds ceiling"
                    )
                yield _mapping(
                    read_json_text(line.decode("utf-8")), f"record {observed}"
                )
    except (OSError, EOFError, UnicodeError) as exc:
        raise V4_5PotentialFlowArtifactError(f"invalid gzip shard {path}") from exc


def _bounded_package_files(root: Path, *, max_entries: int) -> set[str]:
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
                        raise V4_5PotentialFlowArtifactError(
                            "potential-flow package exceeds entry ceiling"
                        )
                    path = Path(entry.path)
                    if entry.is_symlink():
                        raise V4_5PotentialFlowArtifactError(
                            f"symlink in potential-flow package: {path}"
                        )
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(path)
                    elif entry.is_file(follow_symlinks=False):
                        if path != root / "manifest.json":
                            relative = path.relative_to(root).as_posix()
                            if relative.startswith("/") or ".." in Path(relative).parts:
                                raise V4_5PotentialFlowArtifactError(
                                    "unsafe package inventory path"
                                )
                            actual.add(relative)
                    else:
                        raise V4_5PotentialFlowArtifactError(
                            f"non-regular package member: {path}"
                        )
    except OSError as exc:
        raise V4_5PotentialFlowArtifactError("unable to inventory package") from exc
    return actual


def _file_record(path: Path, *, relative: str) -> dict[str, Any]:
    ceiling = (
        MAX_POTENTIAL_FLOW_SHARD_BYTES
        if relative.endswith(".jsonl.gz")
        else MAX_POTENTIAL_FLOW_METADATA_BYTES
    )
    content = _read_bounded(path, max_bytes=ceiling, label=f"package member {relative}")
    return {
        "path": relative,
        "sha256": hashlib.sha256(content).hexdigest(),
        "byte_count": len(content),
    }


def _inventory(
    root: Path,
    manifest: Mapping[str, Any],
    shards: Mapping[str, str],
) -> list[dict[str, Any]]:
    expected = {
        path for shard_id, path in shards.items() if shard_id != _FINAL_SHARD_ID
    } | {RESUME_LEDGER_NAME}
    actual = _bounded_package_files(
        root, max_entries=MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES
    )
    if actual != expected:
        raise V4_5PotentialFlowArtifactError(
            "package member mismatch: "
            f"missing={sorted(expected - actual)}, extra={sorted(actual - expected)}"
        )
    records = [
        _file_record(root / relative, relative=relative) for relative in sorted(actual)
    ]
    if strict_json(manifest.get("files")) != strict_json(records):
        raise V4_5PotentialFlowArtifactError("manifest inventory mismatch")
    if manifest.get("n_files") != len(records):
        raise V4_5PotentialFlowArtifactError("manifest file count mismatch")
    if manifest.get("files_digest") != inventory_digest(records):
        raise V4_5PotentialFlowArtifactError("manifest inventory digest mismatch")
    return records


def _verify_resume(
    root: Path,
    *,
    manifest: Mapping[str, Any],
    shards: Mapping[str, str],
) -> None:
    ledger = _read_json(root / RESUME_LEDGER_NAME, label="resume journal")
    expected_fields = {
        "schema_version",
        "mission_id",
        "registered_root",
        "package_status",
        "identity",
        "expected_shards",
        "completed_shards",
        "pending_shard",
    }
    _exact_fields(ledger, expected_fields, "resume journal")
    if ledger.get("schema_version") != RESUME_SCHEMA:
        raise V4_5PotentialFlowArtifactError("resume journal schema changed")
    for key in ("mission_id", "registered_root"):
        if ledger.get(key) != manifest.get(key):
            raise V4_5PotentialFlowArtifactError(f"resume {key} mismatch")
    if (
        ledger.get("package_status") != "incomplete"
        or ledger.get("pending_shard") is not None
    ):
        raise V4_5PotentialFlowArtifactError("final resume state is invalid")
    if strict_json(ledger.get("identity")) != strict_json(
        manifest.get("production_identity")
    ):
        raise V4_5PotentialFlowArtifactError("resume production identity mismatch")
    declared = [
        {"shard_id": shard_id, "path": path}
        for shard_id, path in sorted(shards.items())
    ]
    if strict_json(ledger.get("expected_shards")) != strict_json(declared):
        raise V4_5PotentialFlowArtifactError("resume shard declaration changed")
    completed = ledger.get("completed_shards")
    if not isinstance(completed, list):
        raise V4_5PotentialFlowArtifactError("resume completion list is invalid")
    expected_ids = set(shards) - {_FINAL_SHARD_ID}
    seen: set[str] = set()
    completion_order: list[str] = []
    for raw in completed:
        row = _mapping(raw, "completed shard")
        _exact_fields(row, {"shard_id", "path", "sha256"}, "completed shard")
        shard_id = row.get("shard_id")
        if (
            not isinstance(shard_id, str)
            or shard_id not in expected_ids
            or shard_id in seen
        ):
            raise V4_5PotentialFlowArtifactError("completed shard identity is invalid")
        relative = shards[shard_id]
        retained = _file_record(root / relative, relative=relative)
        if row.get("path") != relative or row.get("sha256") != retained["sha256"]:
            raise V4_5PotentialFlowArtifactError("completed shard digest mismatch")
        seen.add(shard_id)
        completion_order.append(shard_id)
    if seen != expected_ids:
        raise V4_5PotentialFlowArtifactError("resume journal is incomplete")
    if _REFINEMENT_SHARD_ID in expected_ids:
        refinement_index = completion_order.index(_REFINEMENT_SHARD_ID)
        calibration_indices = [
            completion_order.index(item)
            for item in expected_ids
            if item.startswith("calibration::")
        ]
        primary_indices = [
            completion_order.index(item)
            for item in expected_ids
            if item.startswith("primary::")
        ]
        if (
            not calibration_indices
            or max(calibration_indices) >= refinement_index
            or min(primary_indices) <= refinement_index
        ):
            raise V4_5PotentialFlowArtifactError("refinement freeze order changed")
        selection_index = completion_order.index(_ADAPTIVE_SELECTION_SHARD_ID)
        adaptive_indices = [
            completion_order.index(item)
            for item in expected_ids
            if item.startswith("adaptive::")
        ]
        adaptive_report_index = completion_order.index(_ADAPTIVE_REFINEMENT_SHARD_ID)
        if (
            max((*calibration_indices, *primary_indices)) >= selection_index
            or not adaptive_indices
            or min(adaptive_indices) <= selection_index
            or max(adaptive_indices) >= adaptive_report_index
        ):
            raise V4_5PotentialFlowArtifactError(
                "adaptive selection/refinement freeze order changed"
            )


def _git_bytes(*args: str) -> bytes:
    try:
        return subprocess.run(
            ["git", *args],
            cwd=_REPO_ROOT,
            check=True,
            capture_output=True,
        ).stdout
    except (OSError, subprocess.CalledProcessError) as exc:
        raise V4_5PotentialFlowArtifactError(
            f"source Git lookup failed: git {' '.join(args)}"
        ) from exc


def _verify_source_revision(
    revision: str,
    *,
    retained_config: Mapping[str, Any],
    retained_contract: Mapping[str, Any],
) -> None:
    _git_bytes("cat-file", "-e", f"{revision}^{{commit}}")
    for relative, retained in (
        ("configs/v4/potential_flow_experiment_v1.json", retained_config),
        ("configs/v4/potential_flow_contract_v1.json", retained_contract),
    ):
        committed = read_json_text(
            _git_bytes("show", f"{revision}:{relative}").decode("utf-8")
        )
        if strict_json(committed) != strict_json(retained):
            raise V4_5PotentialFlowArtifactError(
                f"retained {relative} differs from source revision"
            )
    for relative in (
        "src/inequality_mechanisms/flows/potentials.py",
        "src/inequality_mechanisms/flows/policies.py",
        "src/inequality_mechanisms/flows/integration.py",
        "src/inequality_mechanisms/experiments/v4/potential_flow.py",
        "src/inequality_mechanisms/experiments/v4/potential_flow_artifact.py",
        "src/inequality_mechanisms/audits/v4_5_potential_flow_artifact.py",
        "src/inequality_mechanisms/visualization/v4/potential_flow.py",
        "scripts/generate_v4_5_potential_flow.py",
    ):
        _git_bytes("cat-file", "-e", f"{revision}:{relative}")


def _run_grid(spec: Mapping[str, Any]) -> tuple[int, int]:
    source = _mapping(spec.get("source_identity"), "run source identity")
    raw = source.get("sample_grid_index")
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)) or len(raw) != 2:
        raise V4_5PotentialFlowArtifactError("run start-grid identity is invalid")
    return int(raw[0]), int(raw[1])


def _run_kind(spec: Mapping[str, Any]) -> str:
    source = _mapping(spec.get("source_identity"), "run source identity")
    value = source.get("run_kind")
    if value not in {"primary", "retained_refinement"}:
        raise V4_5PotentialFlowArtifactError("run kind is invalid")
    return str(value)


def _belongs_to_partition(
    spec: Mapping[str, Any],
    *,
    scope: str,
    partition: str,
    config: Mapping[str, Any],
) -> bool:
    kind = _run_kind(spec)
    if scope == "smoke":
        return partition == "primary" and kind == "primary"
    refinement = _mapping(config["study"]["refinement"], "refinement config")
    calibration_grid = tuple(int(item) for item in refinement["start_grid_index"])
    calibration = _run_grid(spec) == calibration_grid
    if kind == "retained_refinement" and not calibration:
        raise V4_5PotentialFlowArtifactError("refinement escaped calibration start")
    if partition == "calibration":
        return calibration
    if partition == "primary":
        return kind == "primary" and not calibration
    raise V4_5PotentialFlowArtifactError("trajectory partition is invalid")


def _partition_attempt_count(
    config: Mapping[str, Any], *, scope: str, partition: str
) -> int:
    multiplier = len(potential_ids(config)) * len(policy_ids(config))
    if scope == "smoke" and partition == "primary":
        return len(trajectory_start_indices(config)) * multiplier
    if scope == "study" and partition == "calibration":
        refinement = _mapping(config["study"]["refinement"], "refinement config")
        return (1 + len(refinement["dt"])) * multiplier
    if scope == "study" and partition == "primary":
        return (len(trajectory_start_indices(config)) - 1) * multiplier
    raise V4_5PotentialFlowArtifactError("trajectory partition is invalid")


def _trajectory_record_ceiling(
    config: Mapping[str, Any], *, scope: str, partition: str
) -> int:
    horizon = float(config["common"]["horizon"])
    base_dt = float(config["common"]["base_dt"])

    def per_attempt(dt: float) -> int:
        return 2 * int(round(horizon / dt)) + 3

    multiplier = len(potential_ids(config)) * len(policy_ids(config))
    if partition == "primary":
        return _partition_attempt_count(
            config, scope=scope, partition=partition
        ) * per_attempt(base_dt)
    refinement = _mapping(config["study"]["refinement"], "refinement config")
    return multiplier * sum(
        per_attempt(dt) for dt in (base_dt, *(float(item) for item in refinement["dt"]))
    )


def _group_attempts(
    records: Iterator[Mapping[str, Any]],
) -> Iterator[list[Mapping[str, Any]]]:
    current: list[Mapping[str, Any]] = []
    for record in records:
        if record.get("record_kind") == "attempt_summary":
            if current:
                if current[-1].get("record_kind") != "terminal_event":
                    raise V4_5PotentialFlowArtifactError(
                        "trajectory attempt lacks terminal event"
                    )
                yield current
            current = [record]
        else:
            if not current:
                raise V4_5PotentialFlowArtifactError(
                    "trajectory child precedes attempt summary"
                )
            current.append(record)
    if current:
        if current[-1].get("record_kind") != "terminal_event":
            raise V4_5PotentialFlowArtifactError(
                "trajectory attempt lacks terminal event"
            )
        yield current


def _zip_exact(
    left: Iterable[_Left],
    right: Iterable[_Right],
    *,
    label: str,
) -> Iterator[tuple[_Left, _Right]]:
    """Pair two streams exactly without catching scientific validation errors."""
    left_iterator = iter(left)
    right_iterator = iter(right)
    while True:
        try:
            left_item = next(left_iterator)
        except StopIteration:
            try:
                next(right_iterator)
            except StopIteration:
                return
            raise V4_5PotentialFlowArtifactError(f"{label} count changed") from None
        try:
            right_item = next(right_iterator)
        except StopIteration:
            raise V4_5PotentialFlowArtifactError(f"{label} count changed") from None
        yield left_item, right_item


def _paired_summary_metrics(summary: Mapping[str, Any]) -> dict[str, Any]:
    metrics = _mapping(summary.get("metrics"), "paired summary metrics")
    return {
        "run_id": str(summary["run_id"]),
        "terminal_code": str(summary["terminal_code"]),
        "final_t": _finite_float(summary["final_t"], "paired final time"),
        "terminal_error": _finite_float(
            metrics["terminal_error"], "paired terminal error"
        ),
        "normalized_terminal_error": _finite_float(
            metrics["normalized_terminal_error"], "paired normalized error"
        ),
        "path_length_u": _finite_float(metrics["path_length_u"], "paired U path"),
        "path_length_q": _finite_float(metrics["path_length_q"], "paired Q path"),
        "path_length_x": _finite_float(metrics["path_length_x"], "paired X path"),
        "peak_rate_utilization": metrics["peak_rate_utilization"],
        "potential_decrease": _finite_float(
            metrics["potential_decrease"], "paired potential decrease"
        ),
        "potential_increase_count": int(metrics["potential_increase_count"]),
        "max_coordinate_realization_residual": _finite_float(
            metrics["max_coordinate_realization_residual"],
            "paired realization residual",
        ),
    }


def _paired_key_role(summary: Mapping[str, Any]) -> tuple[float, str]:
    spec = _mapping(summary.get("spec"), "paired run spec")
    return _finite_float(spec.get("dt"), "paired dt"), _run_kind(spec)


def _paired_endpoint_distance(left: Any, right: Any, label: str) -> float:
    left_vector = _vector(left, f"{label} left")
    right_vector = _vector(right, f"{label} right", size=left_vector.size)
    # The paired readout stores the binary64 square root of the component sum.
    return math.sqrt(
        sum((float(a) - float(b)) ** 2 for a, b in zip(left_vector, right_vector))
    )


def _paired_readout_records(
    summaries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    mechanism_groups: dict[tuple[Any, ...], dict[str, Mapping[str, Any]]] = {}
    coordinate_groups: dict[tuple[Any, ...], dict[str, Mapping[str, Any]]] = {}
    for summary in summaries:
        dt, run_kind = _paired_key_role(summary)
        mechanism_id = str(summary["mechanism_id"])
        if mechanism_id in {"fourbar", "span_matched_gearbox"}:
            key = (
                str(summary["case_id"]),
                str(summary["start_id"]),
                str(summary["goal_id"]),
                str(summary["potential_id"]),
                str(summary["policy_id"]),
                dt,
                run_kind,
            )
            arms = mechanism_groups.setdefault(key, {})
            if mechanism_id in arms:
                raise V4_5PotentialFlowArtifactError("duplicate mechanism-pair outcome")
            arms[mechanism_id] = summary
        policy_id = str(summary["policy_id"])
        if policy_id in {"q_euclidean", "u_covariant_q_control"}:
            key = (
                str(summary["case_id"]),
                str(summary["start_id"]),
                str(summary["goal_id"]),
                mechanism_id,
                str(summary["potential_id"]),
                dt,
                run_kind,
            )
            policies = coordinate_groups.setdefault(key, {})
            if policy_id in policies:
                raise V4_5PotentialFlowArtifactError(
                    "duplicate coordinate-control outcome"
                )
            policies[policy_id] = summary
    records: list[dict[str, Any]] = []
    for key, arms in sorted(mechanism_groups.items(), key=lambda item: str(item[0])):
        if set(arms) != {"fourbar", "span_matched_gearbox"}:
            raise V4_5PotentialFlowArtifactError("incomplete mechanism pair")
        left = _paired_summary_metrics(arms["fourbar"])
        right = _paired_summary_metrics(arms["span_matched_gearbox"])
        common_success = (
            left["terminal_code"] == "success" and right["terminal_code"] == "success"
        )
        differences = None
        if common_success:
            differences = {
                name: float(left[name]) - float(right[name])
                for name in (
                    "final_t",
                    "terminal_error",
                    "normalized_terminal_error",
                    "path_length_u",
                    "path_length_q",
                    "path_length_x",
                    "potential_decrease",
                )
            }
        records.append(
            {
                "schema_version": POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA,
                "record_kind": "mechanism_pair",
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "potential_id": key[3],
                "policy_id": key[4],
                "dt": key[5],
                "run_kind": key[6],
                "pair_status": (
                    "common_success" if common_success else "paired_non_success"
                ),
                "common_success_denominator_eligible": common_success,
                "fourbar": left,
                "span_matched_gearbox": right,
                "fourbar_minus_span_matched_gearbox": differences,
            }
        )
    for key, policies in sorted(
        coordinate_groups.items(), key=lambda item: str(item[0])
    ):
        if set(policies) != {"q_euclidean", "u_covariant_q_control"}:
            raise V4_5PotentialFlowArtifactError("incomplete coordinate-control pair")
        baseline = policies["q_euclidean"]
        covariant = policies["u_covariant_q_control"]
        baseline_metrics = _paired_summary_metrics(baseline)
        covariant_metrics = _paired_summary_metrics(covariant)
        spec = _mapping(baseline["spec"], "coordinate-control baseline spec")
        length_scale = _finite_float(spec["length_scale"], "paired length scale")
        records.append(
            {
                "schema_version": POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA,
                "record_kind": "coordinate_control_pair",
                "case_id": key[0],
                "start_id": key[1],
                "goal_id": key[2],
                "mechanism_id": key[3],
                "potential_id": key[4],
                "dt": key[5],
                "run_kind": key[6],
                "both_success": (
                    baseline_metrics["terminal_code"] == "success"
                    and covariant_metrics["terminal_code"] == "success"
                ),
                "terminal_status_match": (
                    baseline_metrics["terminal_code"]
                    == covariant_metrics["terminal_code"]
                ),
                "q_euclidean": baseline_metrics,
                "u_covariant_q_control": covariant_metrics,
                "endpoint_q_discrepancy": _paired_endpoint_distance(
                    baseline["final_q"], covariant["final_q"], "paired endpoint Q"
                ),
                "endpoint_x_normalized_discrepancy": (
                    _paired_endpoint_distance(
                        baseline["final_x"],
                        covariant["final_x"],
                        "paired endpoint X",
                    )
                    / length_scale
                ),
                "terminal_time_discrepancy": abs(
                    float(baseline["final_t"]) - float(covariant["final_t"])
                ),
                "path_length_q_discrepancy": abs(
                    float(baseline["metrics"]["path_length_q"])
                    - float(covariant["metrics"]["path_length_q"])
                ),
                "path_length_x_discrepancy": abs(
                    float(baseline["metrics"]["path_length_x"])
                    - float(covariant["metrics"]["path_length_x"])
                ),
            }
        )
    return records


def verify_potential_flow_paired_readout(
    stored: Sequence[Mapping[str, Any]],
    *,
    summaries: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    expected = _paired_readout_records(summaries)
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("paired readout mismatch")
    return expected


def _aggregate(
    *,
    scope: str,
    field_rows: Sequence[Mapping[str, Any]],
    summaries: Sequence[Mapping[str, Any]],
    adaptive_summaries: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    field_ids = [str(row["field_id"]) for row in field_rows]
    if len(set(field_ids)) != len(field_ids):
        raise V4_5PotentialFlowArtifactError("duplicate field IDs in package")
    all_summaries = [*summaries, *adaptive_summaries]
    run_ids = [str(row["run_id"]) for row in all_summaries]
    if len(set(run_ids)) != len(run_ids):
        raise V4_5PotentialFlowArtifactError("duplicate run IDs in package")
    field_statuses = Counter(str(row["status"]) for row in field_rows)
    terminal_codes = Counter(str(row["terminal_code"]) for row in all_summaries)
    run_kinds = Counter(str(row["run_kind"]) for row in summaries)
    adaptive_run_kinds = Counter(str(row["run_kind"]) for row in adaptive_summaries)
    if adaptive_run_kinds not in (
        Counter(),
        Counter({"adaptive_refinement": len(adaptive_summaries)}),
    ):
        raise V4_5PotentialFlowArtifactError("adaptive run kinds changed")
    paired = _paired_readout_records(summaries)
    mechanism_pairs = [
        item for item in paired if item["record_kind"] == "mechanism_pair"
    ]
    coordinate_pairs = [
        item for item in paired if item["record_kind"] == "coordinate_control_pair"
    ]
    expected_pairs = len(summaries) // 3
    if (
        len(summaries) % 3
        or len(mechanism_pairs) != expected_pairs
        or len(coordinate_pairs) != expected_pairs
    ):
        raise V4_5PotentialFlowArtifactError("paired readout denominator changed")
    return {
        "schema_version": POTENTIAL_FLOW_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_field_rows": len(field_rows),
        "field_status_counts": dict(sorted(field_statuses.items())),
        "n_trajectory_attempts": len(all_summaries),
        "n_fixed_trajectory_attempts": len(summaries),
        "n_primary_trajectory_attempts": run_kinds["primary"],
        "n_retained_refinement_attempts": run_kinds["retained_refinement"],
        "n_adaptive_refinement_attempts": len(adaptive_summaries),
        "terminal_code_counts": dict(sorted(terminal_codes.items())),
        "n_non_success_terminal_outcomes": (
            len(all_summaries) - terminal_codes.get("success", 0)
        ),
        "paired_readout": {
            "n_mechanism_pairs": len(mechanism_pairs),
            "n_mechanism_common_success": sum(
                bool(item["common_success_denominator_eligible"])
                for item in mechanism_pairs
            ),
            "n_coordinate_control_pairs": len(coordinate_pairs),
            "n_coordinate_terminal_status_match": sum(
                bool(item["terminal_status_match"]) for item in coordinate_pairs
            ),
            "n_coordinate_both_success": sum(
                bool(item["both_success"]) for item in coordinate_pairs
            ),
            "metric_contract": (
                "mechanism differences are reported only on exact common-success "
                "pairs; all paired non-success outcomes remain in the unconditional "
                "denominator; coordinate-control discrepancies remain separate"
            ),
        },
        "retained_state_records": sum(
            int(item["retained_state_records"]) for item in all_summaries
        ),
        "retained_step_records": sum(
            int(item["retained_step_records"]) for item in all_summaries
        ),
        "finite_start_measure_statement": (
            "Retained trajectory counts describe the declared nine-start, finite-"
            "horizon bank; they are not a continuous basin volume or global theorem."
        ),
    }


def verify_potential_flow_aggregate(
    stored: Mapping[str, Any],
    *,
    scope: str,
    field_rows: Sequence[Mapping[str, Any]],
    summaries: Sequence[Mapping[str, Any]],
    adaptive_summaries: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Strictly rebuild an aggregate from raw verified rows."""
    expected = _aggregate(
        scope=scope,
        field_rows=field_rows,
        summaries=summaries,
        adaptive_summaries=adaptive_summaries,
    )
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("potential-flow aggregate mismatch")
    return expected


def _verify_matrix_counts(
    *,
    config: Mapping[str, Any],
    scope: str,
    field_rows: Sequence[Mapping[str, Any]],
    summaries: Sequence[Mapping[str, Any]],
) -> tuple[int, int]:
    expected_fields = expected_field_rows(config, scope)
    expected_primary = expected_primary_trajectory_attempts(config, scope)
    expected_refinement = expected_retained_refinement_attempts(config, scope)
    if len(field_rows) != expected_fields:
        raise V4_5PotentialFlowArtifactError("full field matrix is incomplete")
    run_kinds = Counter(str(item.get("run_kind")) for item in summaries)
    if run_kinds != Counter(
        {
            "primary": expected_primary,
            "retained_refinement": expected_refinement,
        }
    ):
        raise V4_5PotentialFlowArtifactError(
            "primary/refinement trajectory denominator changed"
        )
    return expected_primary, expected_refinement


def _refinement_key(summary: Mapping[str, Any]) -> tuple[str, ...]:
    return tuple(
        str(summary[name])
        for name in (
            "case_id",
            "mechanism_id",
            "start_id",
            "potential_id",
            "policy_id",
        )
    )


def _refinement_contract(summary: Mapping[str, Any]) -> dict[str, Any]:
    spec = dict(_mapping(summary.get("spec"), "refinement spec"))
    spec.pop("run_id", None)
    spec.pop("dt", None)
    source = dict(_mapping(spec.get("source_identity"), "refinement source identity"))
    source.pop("run_kind", None)
    spec["source_identity"] = source
    return spec


def _norm_difference(left: Any, right: Any, label: str) -> float:
    left_vector = _vector(left, f"{label} left")
    right_vector = _vector(right, f"{label} right", size=left_vector.size)
    return float(np.linalg.norm(left_vector - right_vector))


@dataclass(slots=True)
class _VerifierCalibrationTrace:
    run_id: str
    case_id: str
    mechanism_id: str
    stride: int
    coarse_dt: float
    stop_time: float | None = None
    length_scale: float | None = None
    states: list[tuple[float, float, float, float]] = field(default_factory=list)

    def _verify_envelope(self, envelope: Mapping[str, Any], kind: str) -> None:
        _exact_fields(envelope, _ENVELOPE_FIELDS, "calibration trace envelope")
        if (
            envelope.get("schema_version") != POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA
            or envelope.get("record_kind") != kind
            or envelope.get("run_id") != self.run_id
            or envelope.get("case_id") != self.case_id
            or envelope.get("mechanism_id") != self.mechanism_id
        ):
            raise V4_5PotentialFlowArtifactError(
                "calibration trace envelope identity changed"
            )
        _close(
            envelope.get("dt"),
            self.coarse_dt / self.stride,
            "calibration trace envelope dt",
        )

    def add_summary(self, envelope: Mapping[str, Any]) -> None:
        self._verify_envelope(envelope, "attempt_summary")
        summary = _mapping(envelope.get("payload"), "calibration trace summary")
        _exact_fields(summary, _SUMMARY_FIELDS, "calibration trace summary")
        spec = _mapping(summary.get("spec"), "calibration trace spec")
        _exact_fields(spec, _SPEC_FIELDS, "calibration trace spec")
        if (
            self.stop_time is not None
            or summary.get("schema_version") != FLOW_RESULT_SCHEMA
            or summary.get("run_id") != self.run_id
            or summary.get("case_id") != self.case_id
            or summary.get("mechanism_id") != self.mechanism_id
            or summary.get("terminal_code") != "success"
            or spec.get("run_id") != self.run_id
        ):
            raise V4_5PotentialFlowArtifactError(
                "calibration stopping summary identity changed"
            )
        _close(
            spec.get("dt"),
            self.coarse_dt / self.stride,
            "calibration stopping summary dt",
        )
        self.stop_time = _finite_float(summary.get("final_t"), "calibration stop time")
        self.length_scale = _finite_float(spec.get("length_scale"), "calibration reach")

    def add_state(self, envelope: Mapping[str, Any]) -> None:
        self._verify_envelope(envelope, "state")
        state = _mapping(envelope.get("payload"), "calibration trace state")
        _exact_fields(state, _STATE_FIELDS, "calibration trace state")
        index = state.get("index")
        if (
            self.stop_time is None
            or state.get("schema_version") != FLOW_STATE_SCHEMA
            or type(index) is not int
            or index < 0
        ):
            raise V4_5PotentialFlowArtifactError(
                "invalid retained calibration state index"
            )
        if index % self.stride:
            return
        time = _finite_float(state.get("t"), "calibration state time")
        if index != len(self.states) * self.stride or not math.isclose(
            time,
            len(self.states) * self.coarse_dt,
            abs_tol=1e-12,
            rel_tol=0.0,
        ):
            raise V4_5PotentialFlowArtifactError(
                "calibration trajectories lack aligned samples"
            )
        q = _vector(state.get("q"), "aligned calibration Q", size=2)
        x = _vector(state.get("x"), "aligned calibration X", size=2)
        self.states.append((float(q[0]), float(q[1]), float(x[0]), float(x[1])))


def _verify_stopping_event_witness(
    traces: Sequence[_VerifierCalibrationTrace],
    *,
    roundoff_floor: float,
    q_tolerance: float,
    x_normalized_tolerance: float,
) -> dict[str, Any]:
    stop_times = [trace.stop_time for trace in traces if trace.stop_time is not None]
    reach = traces[0].length_scale
    if (
        len(stop_times) != 3
        or reach is None
        or reach <= 0.0
        or any(trace.length_scale != reach or not trace.states for trace in traces)
    ):
        raise V4_5PotentialFlowArtifactError("incomplete calibration stopping traces")
    coarse_dt = traces[0].coarse_dt
    if any(
        len(trace.states) != 1 + math.floor((stop_time + 1e-12) / coarse_dt)
        for trace, stop_time in zip(traces, stop_times, strict=True)
    ):
        raise V4_5PotentialFlowArtifactError(
            "calibration trace coverage disagrees with stop time"
        )
    sample_count = min(len(trace.states) for trace in traces)
    if (sample_count - 1) * coarse_dt >= min(stop_times) - 1e-12:
        sample_count -= 1
    witness: dict[str, Any] = {
        "schema_version": FLOW_STOPPING_EVENT_AUDIT_SCHEMA,
        "terminal_times": stop_times,
        "aligned_sample_count": sample_count,
        "last_aligned_time": ((sample_count - 1) * coarse_dt if sample_count else None),
    }
    if sample_count < 2:
        return {**witness, "status": "insufficient_common_pre_event_samples"}
    coarse, half, fine = (
        np.asarray(trace.states[:sample_count], dtype=np.float64) for trace in traces
    )
    q_coarse = np.linalg.norm(coarse[:, :2] - half[:, :2], axis=1)
    q_fine = np.linalg.norm(half[:, :2] - fine[:, :2], axis=1)
    x_coarse = np.linalg.norm(coarse[:, 2:] - half[:, 2:], axis=1) / reach
    x_fine = np.linalg.norm(half[:, 2:] - fine[:, 2:], axis=1) / reach
    checks = {
        "q_fine_max_within_tolerance": bool(np.max(q_fine) <= q_tolerance),
        "x_fine_max_within_tolerance": bool(np.max(x_fine) <= x_normalized_tolerance),
        "q_refinement_decreased_at_aligned_samples": bool(
            np.all(q_fine <= q_coarse + roundoff_floor)
        ),
        "x_refinement_decreased_at_aligned_samples": bool(
            np.all(x_fine <= x_coarse + roundoff_floor)
        ),
    }
    return {
        **witness,
        **checks,
        "maximum_aligned_q_discrepancy": [
            float(np.max(q_coarse)),
            float(np.max(q_fine)),
        ],
        "maximum_aligned_x_over_l_discrepancy": [
            float(np.max(x_coarse)),
            float(np.max(x_fine)),
        ],
        "status": (
            "success_stop_time_sensitive" if all(checks.values()) else "unresolved"
        ),
    }


def _classify_retained_success_stopping_events(
    assessments: Sequence[dict[str, Any]],
    *,
    calibration_records: Callable[[str, str], Iterable[Mapping[str, Any]]],
    roundoff_floor: float,
    q_tolerance: float,
    x_normalized_tolerance: float,
) -> None:
    candidates: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in assessments:
        terminal_times_changed = (
            max(
                _finite_float(
                    row.get("terminal_time_coarse_half"),
                    "calibration coarse-half terminal time discrepancy",
                ),
                _finite_float(
                    row.get("terminal_time_half_quarter"),
                    "calibration half-quarter terminal time discrepancy",
                ),
            )
            > 1e-12
        )
        if (
            row.get("classification") == "refinement_diverged"
            and row.get("terminal_codes") == ["success"] * 3
            and row.get("finest_q_within_tolerance") is True
            and row.get("finest_x_within_tolerance") is True
            and row.get("potential_increase_counts") == [0, 0, 0]
            and terminal_times_changed
        ):
            case_id = str(row.get("case_id"))
            mechanism_id = str(row.get("mechanism_id"))
            candidates.setdefault((case_id, mechanism_id), []).append(row)

    for (case_id, mechanism_id), rows in candidates.items():
        traces: dict[str, _VerifierCalibrationTrace] = {}
        for row in rows:
            run_ids = row.get("run_ids")
            dt = row.get("dt")
            if (
                not isinstance(run_ids, Sequence)
                or isinstance(run_ids, (str, bytes))
                or len(run_ids) != 3
                or any(not isinstance(run_id, str) or not run_id for run_id in run_ids)
                or len(set(run_ids)) != 3
                or not isinstance(dt, Sequence)
                or isinstance(dt, (str, bytes))
                or len(dt) != 3
            ):
                raise V4_5PotentialFlowArtifactError(
                    "calibration stopping identity changed"
                )
            coarse_dt = _finite_float(dt[0], "calibration stopping coarse dt")
            if not (
                math.isclose(
                    _finite_float(dt[1], "calibration stopping half dt") * 2.0,
                    coarse_dt,
                    abs_tol=1e-15,
                    rel_tol=0.0,
                )
                and math.isclose(
                    _finite_float(dt[2], "calibration stopping quarter dt") * 4.0,
                    coarse_dt,
                    abs_tol=1e-15,
                    rel_tol=0.0,
                )
            ):
                raise V4_5PotentialFlowArtifactError(
                    "calibration stopping timesteps changed"
                )
            for stride, run_id in zip((1, 2, 4), run_ids, strict=True):
                if run_id in traces:
                    raise V4_5PotentialFlowArtifactError(
                        "calibration stopping run ID is duplicated"
                    )
                traces[run_id] = _VerifierCalibrationTrace(
                    run_id=run_id,
                    case_id=case_id,
                    mechanism_id=mechanism_id,
                    stride=stride,
                    coarse_dt=coarse_dt,
                )

        for envelope_value in calibration_records(case_id, mechanism_id):
            envelope = _mapping(envelope_value, "calibration trace envelope")
            run_id = envelope.get("run_id")
            trace = traces.get(run_id) if isinstance(run_id, str) else None
            if trace is None:
                continue
            kind = envelope.get("record_kind")
            if kind == "attempt_summary":
                trace.add_summary(envelope)
            elif kind == "state":
                trace.add_state(envelope)
            elif kind not in {"step", "terminal_event"}:
                raise V4_5PotentialFlowArtifactError(
                    "calibration trace record kind changed"
                )
            else:
                trace._verify_envelope(envelope, str(kind))

        for row in rows:
            run_ids = [str(run_id) for run_id in row["run_ids"]]
            witness = _verify_stopping_event_witness(
                [traces[run_id] for run_id in run_ids],
                roundoff_floor=roundoff_floor,
                q_tolerance=q_tolerance,
                x_normalized_tolerance=x_normalized_tolerance,
            )
            row["stopping_event_audit"] = witness
            if witness["status"] == "success_stop_time_sensitive":
                row["classification"] = "event_sensitive"
                row["event_sensitive"] = True
                row["retained_convergence_pass"] = None


def _refinement_report(
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    summaries: Sequence[Mapping[str, Any]],
    calibration_inventory: Sequence[Mapping[str, str]],
    calibration_records: Callable[[str, str], Iterable[Mapping[str, Any]]]
    | None = None,
) -> dict[str, Any]:
    cases = flow_case_ids(config, "study")
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    refinement = _mapping(config["study"]["refinement"], "refinement config")
    calibration_grid = tuple(int(item) for item in refinement["start_grid_index"])
    grouped: dict[tuple[str, ...], dict[float, Mapping[str, Any]]] = {}
    for summary in summaries:
        spec = _mapping(summary.get("spec"), "refinement summary spec")
        if _run_grid(spec) != calibration_grid:
            continue
        key = _refinement_key(summary)
        dt = _finite_float(spec.get("dt"), "refinement dt")
        if dt in grouped.setdefault(key, {}):
            raise V4_5PotentialFlowArtifactError("duplicate refinement timestep")
        grouped[key][dt] = summary
    expected_dt = (
        float(config["common"]["base_dt"]),
        *(float(item) for item in refinement["dt"]),
    )
    convergence = _mapping(contract.get("convergence"), "convergence contract")
    floor = float(convergence["roundoff_floor"])
    q_limit = float(convergence["finest_q_discrepancy_max"])
    x_limit = float(convergence["finest_x_over_L_discrepancy_max"])
    records: list[dict[str, Any]] = []
    for key in sorted(grouped):
        by_dt = grouped[key]
        if set(by_dt) != set(expected_dt):
            raise V4_5PotentialFlowArtifactError(
                "refinement timestep bank is incomplete"
            )
        coarse, half, fine = (by_dt[dt] for dt in expected_dt)
        if not (
            _refinement_contract(coarse)
            == _refinement_contract(half)
            == _refinement_contract(fine)
        ):
            raise V4_5PotentialFlowArtifactError(
                "refinement scientific contract changed"
            )
        spec = _mapping(coarse["spec"], "coarse refinement spec")
        length_scale = _finite_float(spec["length_scale"], "refinement length scale")
        q_coarse = _norm_difference(coarse["final_q"], half["final_q"], "Q coarse-half")
        q_fine = _norm_difference(half["final_q"], fine["final_q"], "Q half-fine")
        x_coarse = (
            _norm_difference(coarse["final_x"], half["final_x"], "X coarse-half")
            / length_scale
        )
        x_fine = (
            _norm_difference(half["final_x"], fine["final_x"], "X half-fine")
            / length_scale
        )
        terminal_codes = [str(item["terminal_code"]) for item in (coarse, half, fine)]
        event_sensitive = len(set(terminal_codes)) != 1
        q_decreased = q_fine <= q_coarse + floor
        x_decreased = x_fine <= x_coarse + floor
        q_within = q_fine <= q_limit
        x_within = x_fine <= x_limit
        valid = (
            not event_sensitive
            and q_decreased
            and x_decreased
            and q_within
            and x_within
        )
        classification = (
            "event_sensitive"
            if event_sensitive
            else "converged"
            if valid
            else "refinement_diverged"
        )
        metrics = [
            _mapping(item["metrics"], "refinement metrics")
            for item in (coarse, half, fine)
        ]
        records.append(
            {
                "case_id": key[0],
                "mechanism_id": key[1],
                "start_id": key[2],
                "potential_id": key[3],
                "policy_id": key[4],
                "schema_version": POTENTIAL_FLOW_REFINEMENT_SCHEMA,
                "run_ids": [str(item["run_id"]) for item in (coarse, half, fine)],
                "dt": list(expected_dt),
                "terminal_codes": terminal_codes,
                "terminal_status_stable": not event_sensitive,
                "event_sensitive": event_sensitive,
                "endpoint_q_coarse_half": q_coarse,
                "endpoint_q_half_quarter": q_fine,
                "endpoint_x_normalized_coarse_half": x_coarse,
                "endpoint_x_normalized_half_quarter": x_fine,
                "q_successive_error_ratio": None
                if q_fine <= floor
                else q_coarse / q_fine,
                "x_successive_error_ratio": None
                if x_fine <= floor
                else x_coarse / x_fine,
                "terminal_time_coarse_half": abs(
                    float(coarse["final_t"]) - float(half["final_t"])
                ),
                "terminal_time_half_quarter": abs(
                    float(half["final_t"]) - float(fine["final_t"])
                ),
                "path_differences_coarse_half": [
                    abs(float(metrics[0][name]) - float(metrics[1][name]))
                    for name in ("path_length_u", "path_length_q", "path_length_x")
                ],
                "path_differences_half_quarter": [
                    abs(float(metrics[1][name]) - float(metrics[2][name]))
                    for name in ("path_length_u", "path_length_q", "path_length_x")
                ],
                "potential_increase_counts": [
                    int(item["potential_increase_count"]) for item in metrics
                ],
                "max_realization_residuals": [
                    float(item["max_coordinate_realization_residual"])
                    for item in metrics
                ],
                "successive_q_discrepancy_decreased": q_decreased,
                "successive_x_discrepancy_decreased": x_decreased,
                "finest_q_within_tolerance": q_within,
                "finest_x_within_tolerance": x_within,
                "expected_first_order": False,
                "first_order_pass": True,
                "retained_convergence_pass": None if event_sensitive else valid,
                "classification": classification,
            }
        )
    expected_groups = (
        len(cases)
        * len(mechanisms)
        * len(potential_ids(config))
        * len(policy_ids(config))
    )
    if len(records) != expected_groups:
        raise V4_5PotentialFlowArtifactError("refinement group count changed")
    if calibration_records is not None:
        _classify_retained_success_stopping_events(
            records,
            calibration_records=calibration_records,
            roundoff_floor=floor,
            q_tolerance=q_limit,
            x_normalized_tolerance=x_limit,
        )
    counts = Counter(str(item["classification"]) for item in records)
    return {
        "schema_version": POTENTIAL_FLOW_REFINEMENT_SCHEMA,
        "scope": "study",
        "freeze_order": (
            "all retained calibration shards and this report precede remaining "
            "primary trajectory shards"
        ),
        "calibration_inventory": [dict(item) for item in calibration_inventory],
        "expected_groups": expected_groups,
        "observed_groups": len(records),
        "classification_counts": dict(sorted(counts.items())),
        "records": records,
    }


def verify_potential_flow_refinement(
    stored: Mapping[str, Any],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    summaries: Sequence[Mapping[str, Any]],
    calibration_inventory: Sequence[Mapping[str, str]],
    calibration_records: Callable[[str, str], Iterable[Mapping[str, Any]]]
    | None = None,
) -> dict[str, Any]:
    expected = _refinement_report(
        config=config,
        contract=contract,
        summaries=summaries,
        calibration_inventory=calibration_inventory,
        calibration_records=calibration_records,
    )
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("potential-flow refinement mismatch")
    return expected


def _adaptive_rules(
    config: Mapping[str, Any], contract: Mapping[str, Any]
) -> tuple[float, tuple[float, ...], float, float, Mapping[str, Any]]:
    study = _mapping(config.get("study"), "adaptive study config")
    refinement = _mapping(study.get("refinement"), "adaptive refinement config")
    adaptive = _mapping(
        refinement.get("adaptive_selection"), "adaptive selection config"
    )
    coordinate = _mapping(
        adaptive.get("coordinate_disagreement"),
        "adaptive coordinate-disagreement config",
    )
    timing = _mapping(contract.get("timing"), "adaptive timing contract")
    convergence = _mapping(contract.get("convergence"), "adaptive convergence contract")
    numerical_codes = tuple(
        str(item) for item in adaptive.get("numerical_failure_codes", ())
    )
    event_codes = tuple(str(item) for item in adaptive.get("event_sensitive_codes", ()))
    successor_dt = tuple(float(item) for item in adaptive.get("successor_dt", ()))
    refinement_dt = tuple(float(item) for item in refinement.get("dt", ()))
    contract_dt = tuple(float(item) for item in timing.get("refinement_dt", ()))
    base_dt = _finite_float(config["common"]["base_dt"], "adaptive base dt")
    contract_base_dt = _finite_float(timing.get("base_dt"), "contract base dt")
    endpoint_q = _finite_float(
        coordinate.get("endpoint_q_max"), "adaptive endpoint Q threshold"
    )
    endpoint_x = _finite_float(
        coordinate.get("endpoint_x_over_l_max"),
        "adaptive normalized endpoint X threshold",
    )
    if (
        numerical_codes
        != ("snapshot_invalid", "inverse_unavailable", "integration_nonfinite")
        or event_codes != ("domain_boundary_exit",)
        or coordinate.get("terminal_status_mismatch") is not True
        or adaptive.get("select_both_coordinate_pair_members") is not True
        or adaptive.get("run_kind") != "adaptive_refinement"
        or successor_dt != refinement_dt
        or successor_dt != contract_dt
        or len(successor_dt) != 2
        or not math.isclose(base_dt, contract_base_dt, rel_tol=0.0, abs_tol=1e-15)
        or not (successor_dt[1] < successor_dt[0] < base_dt)
        or not math.isclose(
            endpoint_q,
            _finite_float(
                convergence.get("finest_q_discrepancy_max"),
                "accepted endpoint Q threshold",
            ),
            rel_tol=0.0,
            abs_tol=0.0,
        )
        or not math.isclose(
            endpoint_x,
            _finite_float(
                convergence.get("finest_x_over_L_discrepancy_max"),
                "accepted endpoint X threshold",
            ),
            rel_tol=0.0,
            abs_tol=0.0,
        )
        or endpoint_q <= 0.0
        or endpoint_x <= 0.0
    ):
        raise V4_5PotentialFlowArtifactError("adaptive selection contract changed")
    return base_dt, successor_dt, endpoint_q, endpoint_x, adaptive


def _adaptive_physical_contract(spec: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(spec)
    for key in ("run_id", "policy_id", "integration_coordinate"):
        result.pop(key, None)
    return result


def _stable_flow_id(*parts: object) -> str:
    text = "|".join(str(part) for part in parts)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _independent_adaptive_plans(
    primary_summaries: Sequence[Mapping[str, Any]],
    *,
    primary_specs_by_run_id: Mapping[str, FlowRunSpec],
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    require_complete_bank: bool = True,
) -> list[tuple[dict[str, Any], tuple[FlowRunSpec, ...]]]:
    """Rebuild adaptive triggers and successor specs without production selectors."""
    base_dt, successor_dt, endpoint_q_max, endpoint_x_max, _ = _adaptive_rules(
        config, contract
    )
    if require_complete_bank and len(primary_summaries) != (
        expected_primary_trajectory_attempts(config, "study")
    ):
        raise V4_5PotentialFlowArtifactError(
            "adaptive selector requires the complete primary bank"
        )
    primaries: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    identity_names = (
        "run_id",
        "case_id",
        "start_id",
        "goal_id",
        "mechanism_id",
        "potential_id",
        "policy_id",
    )
    for order, summary in enumerate(primary_summaries):
        spec = _mapping(summary.get("spec"), "adaptive primary spec")
        source = _mapping(spec.get("source_identity"), "adaptive primary source")
        if source.get("run_kind") != "primary":
            raise V4_5PotentialFlowArtifactError(
                "adaptive selection received a non-primary summary"
            )
        identity: dict[str, str] = {}
        for name in identity_names:
            value = summary.get(name)
            if not isinstance(value, str) or not value or spec.get(name) != value:
                raise V4_5PotentialFlowArtifactError(
                    f"adaptive primary {name} identity changed"
                )
            identity[name] = value
        run_id = identity["run_id"]
        if run_id in by_id:
            raise V4_5PotentialFlowArtifactError("duplicate adaptive primary run ID")
        expected_spec = primary_specs_by_run_id.get(run_id)
        if expected_spec is None or strict_json(spec) != strict_json(
            expected_spec.to_dict()
        ):
            raise V4_5PotentialFlowArtifactError(
                "adaptive primary disagrees with the frozen task bank"
            )
        dt = _finite_float(spec.get("dt"), "adaptive primary dt")
        length_scale = _finite_float(
            spec.get("length_scale"), "adaptive primary length scale"
        )
        terminal_code = summary.get("terminal_code")
        if (
            terminal_code not in _TERMINAL_CODES
            or not math.isclose(dt, base_dt, rel_tol=0.0, abs_tol=1e-15)
            or length_scale <= 0.0
        ):
            raise V4_5PotentialFlowArtifactError(
                "adaptive primary numerical identity changed"
            )
        primary = {
            "order": order,
            **identity,
            "dt": dt,
            "terminal_code": str(terminal_code),
            "final_q": _vector(summary.get("final_q"), "adaptive final Q"),
            "final_x": _vector(summary.get("final_x"), "adaptive final X"),
            "length_scale": length_scale,
            "physical_contract": _adaptive_physical_contract(spec),
        }
        primaries.append(primary)
        by_id[run_id] = primary

    reasons: dict[str, set[str]] = {}
    pair_ids: dict[str, tuple[str, ...]] = {}
    diagnostics: dict[str, dict[str, Any]] = {}
    for primary in primaries:
        run_id = str(primary["run_id"])
        terminal_code = str(primary["terminal_code"])
        if terminal_code in {
            "snapshot_invalid",
            "inverse_unavailable",
            "integration_nonfinite",
        }:
            reasons.setdefault(run_id, set()).add("primary_numerical_failure")
            diagnostics.setdefault(run_id, {})["numerical_failure_terminal_code"] = (
                terminal_code
            )
        if terminal_code == "domain_boundary_exit":
            reasons.setdefault(run_id, set()).add("primary_domain_boundary_exit")
            diagnostics.setdefault(run_id, {})["event_sensitive_terminal_code"] = (
                terminal_code
            )

    coordinate_groups: dict[tuple[Any, ...], dict[str, dict[str, Any]]] = {}
    for primary in primaries:
        policy_id = str(primary["policy_id"])
        if policy_id not in {"q_euclidean", "u_covariant_q_control"}:
            continue
        key = (
            primary["case_id"],
            primary["start_id"],
            primary["goal_id"],
            primary["mechanism_id"],
            primary["potential_id"],
            primary["dt"],
        )
        policies = coordinate_groups.setdefault(key, {})
        if policy_id in policies:
            raise V4_5PotentialFlowArtifactError(
                "duplicate adaptive coordinate-control primary"
            )
        policies[policy_id] = primary
    for key, policies in sorted(
        coordinate_groups.items(), key=lambda item: str(item[0])
    ):
        if set(policies) != {"q_euclidean", "u_covariant_q_control"}:
            raise V4_5PotentialFlowArtifactError(
                "incomplete adaptive coordinate-control primary pair"
            )
        q_control = policies["q_euclidean"]
        covariant = policies["u_covariant_q_control"]
        if strict_json(q_control["physical_contract"]) != strict_json(
            covariant["physical_contract"]
        ):
            raise V4_5PotentialFlowArtifactError(
                "adaptive coordinate-control physical contract changed"
            )
        endpoint_q = float(np.linalg.norm(q_control["final_q"] - covariant["final_q"]))
        endpoint_x = float(
            np.linalg.norm(q_control["final_x"] - covariant["final_x"])
            / float(q_control["length_scale"])
        )
        pair_reasons: list[str] = []
        if q_control["terminal_code"] != covariant["terminal_code"]:
            pair_reasons.append("q_covariant_terminal_mismatch")
        if endpoint_q > endpoint_q_max:
            pair_reasons.append("q_covariant_endpoint_q_above_tolerance")
        if endpoint_x > endpoint_x_max:
            pair_reasons.append("q_covariant_endpoint_x_over_l_above_tolerance")
        if not pair_reasons:
            continue
        ids = (str(q_control["run_id"]), str(covariant["run_id"]))
        comparison = {
            "q_run_id": ids[0],
            "covariant_run_id": ids[1],
            "terminal_codes": [
                q_control["terminal_code"],
                covariant["terminal_code"],
            ],
            "endpoint_q_discrepancy": endpoint_q,
            "endpoint_q_max": endpoint_q_max,
            "endpoint_x_over_l_discrepancy": endpoint_x,
            "endpoint_x_over_l_max": endpoint_x_max,
        }
        for primary in (q_control, covariant):
            run_id = str(primary["run_id"])
            reasons.setdefault(run_id, set()).update(pair_reasons)
            pair_ids[run_id] = ids
            diagnostics.setdefault(run_id, {})["coordinate_disagreement"] = comparison

    plans: list[tuple[dict[str, Any], tuple[FlowRunSpec, ...]]] = []
    successor_ids: set[str] = set()
    for primary in primaries:
        run_id = str(primary["run_id"])
        selected_reasons = reasons.get(run_id)
        if not selected_reasons:
            continue
        reason_codes = tuple(
            reason for reason in _ADAPTIVE_REASON_ORDER if reason in selected_reasons
        )
        selection = {
            "schema_version": POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA,
            "predecessor_run_id": run_id,
            "case_id": primary["case_id"],
            "start_id": primary["start_id"],
            "goal_id": primary["goal_id"],
            "mechanism_id": primary["mechanism_id"],
            "potential_id": primary["potential_id"],
            "policy_id": primary["policy_id"],
            "primary_dt": primary["dt"],
            "terminal_code": primary["terminal_code"],
            "reason_codes": list(reason_codes),
            "coordinate_pair_run_ids": list(pair_ids.get(run_id, ())),
            "trigger_diagnostics": dict(diagnostics.get(run_id, {})),
        }
        primary_spec = primary_specs_by_run_id[run_id]
        successors: list[FlowRunSpec] = []
        for dt in successor_dt:
            successor_id = _stable_flow_id(
                "adaptive_refinement", run_id, format(dt, ".17g")
            )
            if successor_id in successor_ids:
                raise V4_5PotentialFlowArtifactError(
                    "duplicate adaptive successor run ID"
                )
            successor_ids.add(successor_id)
            successors.append(
                replace(
                    primary_spec,
                    run_id=successor_id,
                    dt=dt,
                    source_identity={
                        **dict(primary_spec.source_identity),
                        "run_kind": "adaptive_refinement",
                        "predecessor_run_id": run_id,
                        "adaptive_reason_codes": list(reason_codes),
                        "adaptive_coordinate_pair_run_ids": list(
                            pair_ids.get(run_id, ())
                        ),
                        "adaptive_selection_schema": (
                            POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA
                        ),
                    },
                )
            )
        plans.append((selection, tuple(successors)))
    return plans


def _adaptive_shard_id(spec: FlowRunSpec) -> str:
    return (
        f"adaptive::{spec.case_id}::{spec.mechanism_id}::"
        f"{spec.potential_id}::{spec.policy_id}"
    )


def _adaptive_selection_payload(
    plans: Sequence[tuple[Mapping[str, Any], Sequence[FlowRunSpec]]],
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
    primary_inventory: Sequence[Mapping[str, str]],
    production_identity: Mapping[str, Any],
    mission_id: str,
) -> dict[str, Any]:
    _, _, _, _, selector_contract = _adaptive_rules(config, contract)
    declared = {key for key in shards if key.startswith("adaptive::")}
    partition_counts = Counter[str]()
    reason_counts = Counter[str]()
    rows: list[dict[str, Any]] = []
    successor_ids: set[str] = set()
    for selection, successors in plans:
        row = dict(selection)
        row.update(
            {
                "successor_run_ids": [spec.run_id for spec in successors],
                "successor_dt": [spec.dt for spec in successors],
                "successor_run_kind": "adaptive_refinement",
            }
        )
        rows.append(row)
        for reason in selection["reason_codes"]:
            reason_counts[str(reason)] += 1
        for spec in successors:
            if spec.run_id in successor_ids:
                raise V4_5PotentialFlowArtifactError(
                    "adaptive successor run ID is duplicated"
                )
            successor_ids.add(spec.run_id)
            shard_id = _adaptive_shard_id(spec)
            if shard_id not in declared:
                raise V4_5PotentialFlowArtifactError(
                    "adaptive plan escaped the declared shard bank"
                )
            partition_counts[shard_id] += 1
    max_partition_attempts = len(trajectory_start_indices(config)) * len(
        config["study"]["refinement"]["dt"]
    )
    if any(
        count < 0 or count > max_partition_attempts or count % 2
        for count in partition_counts.values()
    ):
        raise V4_5PotentialFlowArtifactError(
            "adaptive partition exceeds its frozen bound"
        )
    return {
        "schema_version": POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA,
        "scope": "study",
        "mission_id": mission_id,
        "production_identity": dict(production_identity),
        "experiment_config_digest": potential_flow_experiment_digest(config),
        "contract_digest": potential_flow_contract_digest(contract),
        "selector_contract": dict(selector_contract),
        "primary_attempt_count": expected_primary_trajectory_attempts(config, "study"),
        "primary_shards": [dict(item) for item in primary_inventory],
        "selected_predecessor_count": len(plans),
        "expected_adaptive_attempts": len(successor_ids),
        "reason_counts": dict(sorted(reason_counts.items())),
        "partition_attempt_counts": {
            shard_id: partition_counts.get(shard_id, 0) for shard_id in sorted(declared)
        },
        "plans": rows,
    }


def verify_potential_flow_adaptive_selection(
    stored: Mapping[str, Any],
    *,
    primary_summaries: Sequence[Mapping[str, Any]],
    primary_specs_by_run_id: Mapping[str, FlowRunSpec],
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
    primary_inventory: Sequence[Mapping[str, str]],
    production_identity: Mapping[str, Any],
    mission_id: str,
) -> list[tuple[dict[str, Any], tuple[FlowRunSpec, ...]]]:
    """Recompute and verify the outcome-selected adaptive bank exactly."""
    plans = _independent_adaptive_plans(
        primary_summaries,
        primary_specs_by_run_id=primary_specs_by_run_id,
        config=config,
        contract=contract,
    )
    expected = _adaptive_selection_payload(
        plans,
        config=config,
        contract=contract,
        shards=shards,
        primary_inventory=primary_inventory,
        production_identity=production_identity,
        mission_id=mission_id,
    )
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("adaptive selection mismatch")
    return plans


def _adaptive_refinement_contract(spec: Mapping[str, Any]) -> dict[str, Any]:
    result = dict(spec)
    result.pop("run_id", None)
    result.pop("dt", None)
    source = dict(_mapping(result.get("source_identity"), "adaptive source identity"))
    for key in (
        "run_kind",
        "predecessor_run_id",
        "adaptive_reason_codes",
        "adaptive_coordinate_pair_run_ids",
        "adaptive_selection_schema",
    ):
        source.pop(key, None)
    result["source_identity"] = source
    return result


def _independent_adaptive_assessment(
    coarse: Mapping[str, Any],
    half: Mapping[str, Any],
    quarter: Mapping[str, Any],
    *,
    selection: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> dict[str, Any]:
    summaries = (coarse, half, quarter)
    specs = tuple(
        _mapping(item.get("spec"), "adaptive assessment spec") for item in summaries
    )
    if not (
        _adaptive_refinement_contract(specs[0])
        == _adaptive_refinement_contract(specs[1])
        == _adaptive_refinement_contract(specs[2])
    ):
        raise V4_5PotentialFlowArtifactError(
            "adaptive refinement scientific contract changed"
        )
    sources = tuple(
        _mapping(spec.get("source_identity"), "adaptive assessment source")
        for spec in specs
    )
    predecessor = str(selection["predecessor_run_id"])
    expected_reason_codes = selection["reason_codes"]
    expected_pair_ids = selection["coordinate_pair_run_ids"]
    if sources[0].get("run_kind") != "primary":
        raise V4_5PotentialFlowArtifactError(
            "adaptive assessment predecessor is not primary"
        )
    for source in sources[1:]:
        if (
            source.get("run_kind") != "adaptive_refinement"
            or source.get("predecessor_run_id") != predecessor
            or strict_json(source.get("adaptive_reason_codes"))
            != strict_json(expected_reason_codes)
            or strict_json(source.get("adaptive_coordinate_pair_run_ids"))
            != strict_json(expected_pair_ids)
            or source.get("adaptive_selection_schema")
            != POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA
        ):
            raise V4_5PotentialFlowArtifactError(
                "adaptive refinement provenance changed"
            )
    dt = tuple(
        _finite_float(spec.get("dt"), "adaptive assessment dt") for spec in specs
    )
    if not (
        math.isclose(dt[0] / 2.0, dt[1], rel_tol=0.0, abs_tol=1e-15)
        and math.isclose(dt[1] / 2.0, dt[2], rel_tol=0.0, abs_tol=1e-15)
    ):
        raise V4_5PotentialFlowArtifactError(
            "adaptive refinement timesteps are not successive halvings"
        )
    convergence = _mapping(contract.get("convergence"), "convergence contract")
    floor = _finite_float(convergence.get("roundoff_floor"), "roundoff floor")
    q_limit = _finite_float(
        convergence.get("finest_q_discrepancy_max"), "adaptive Q tolerance"
    )
    x_limit = _finite_float(
        convergence.get("finest_x_over_L_discrepancy_max"),
        "adaptive normalized X tolerance",
    )
    length_scale = _finite_float(specs[0].get("length_scale"), "adaptive length scale")
    if min(floor, q_limit, x_limit) < 0.0 or length_scale <= 0.0:
        raise V4_5PotentialFlowArtifactError(
            "adaptive convergence thresholds are invalid"
        )
    q_coarse = _norm_difference(
        coarse["final_q"], half["final_q"], "adaptive Q coarse-half"
    )
    q_fine = _norm_difference(
        half["final_q"], quarter["final_q"], "adaptive Q half-quarter"
    )
    x_coarse = (
        _norm_difference(coarse["final_x"], half["final_x"], "adaptive X coarse-half")
        / length_scale
    )
    x_fine = (
        _norm_difference(half["final_x"], quarter["final_x"], "adaptive X half-quarter")
        / length_scale
    )
    terminal_codes = [str(item["terminal_code"]) for item in summaries]
    stable = len(set(terminal_codes)) == 1
    event_sensitive = not stable
    q_decreased = q_fine <= q_coarse + floor
    x_decreased = x_fine <= x_coarse + floor
    q_within = q_fine <= q_limit
    x_within = x_fine <= x_limit
    retained_pass = q_decreased and x_decreased and q_within and x_within
    classification = (
        "event_sensitive"
        if event_sensitive
        else "converged"
        if retained_pass
        else "refinement_diverged"
    )
    metrics = tuple(
        _mapping(item.get("metrics"), "adaptive assessment metrics")
        for item in summaries
    )
    path_values = {
        name: tuple(
            _finite_float(metric.get(name), f"adaptive {name}") for metric in metrics
        )
        for name in ("path_length_u", "path_length_q", "path_length_x")
    }
    potential_counts = [
        int(metric.get("potential_increase_count", -1)) for metric in metrics
    ]
    if any(value < 0 for value in potential_counts):
        raise V4_5PotentialFlowArtifactError(
            "adaptive potential-increase count changed"
        )
    residuals = [
        _finite_float(
            metric.get("max_coordinate_realization_residual"),
            "adaptive realization residual",
        )
        for metric in metrics
    ]
    return {
        "schema_version": POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA,
        "run_ids": [str(item["run_id"]) for item in summaries],
        "dt": list(dt),
        "terminal_codes": terminal_codes,
        "terminal_status_stable": stable,
        "event_sensitive": event_sensitive,
        "endpoint_q_coarse_half": q_coarse,
        "endpoint_q_half_quarter": q_fine,
        "endpoint_x_normalized_coarse_half": x_coarse,
        "endpoint_x_normalized_half_quarter": x_fine,
        "q_successive_error_ratio": (None if q_fine <= floor else q_coarse / q_fine),
        "x_successive_error_ratio": (None if x_fine <= floor else x_coarse / x_fine),
        "terminal_time_coarse_half": abs(
            _finite_float(coarse["final_t"], "adaptive coarse time")
            - _finite_float(half["final_t"], "adaptive half time")
        ),
        "terminal_time_half_quarter": abs(
            _finite_float(half["final_t"], "adaptive half time")
            - _finite_float(quarter["final_t"], "adaptive quarter time")
        ),
        "path_differences_coarse_half": [
            abs(values[0] - values[1]) for values in path_values.values()
        ],
        "path_differences_half_quarter": [
            abs(values[1] - values[2]) for values in path_values.values()
        ],
        "potential_increase_counts": potential_counts,
        "max_realization_residuals": residuals,
        "successive_q_discrepancy_decreased": q_decreased,
        "successive_x_discrepancy_decreased": x_decreased,
        "finest_q_within_tolerance": q_within,
        "finest_x_within_tolerance": x_within,
        "expected_first_order": False,
        "first_order_pass": True,
        "retained_convergence_pass": (None if event_sensitive else retained_pass),
        "classification": classification,
    }


def _adaptive_refinement_records(
    plans: Sequence[tuple[Mapping[str, Any], Sequence[FlowRunSpec]]],
    *,
    primary_summaries: Sequence[Mapping[str, Any]],
    adaptive_summaries: Sequence[Mapping[str, Any]],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
    inventory_by_path: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    primary_by_id = {str(item["run_id"]): item for item in primary_summaries}
    adaptive_by_id = {str(item["run_id"]): item for item in adaptive_summaries}
    if len(primary_by_id) != len(primary_summaries) or len(adaptive_by_id) != len(
        adaptive_summaries
    ):
        raise V4_5PotentialFlowArtifactError(
            "adaptive refinement summary ID is duplicated"
        )
    assessments: list[dict[str, Any]] = []
    for selection, successors in plans:
        predecessor = str(selection["predecessor_run_id"])
        if len(successors) != 2:
            raise V4_5PotentialFlowArtifactError(
                "adaptive refinement successor count changed"
            )
        coarse = primary_by_id.get(predecessor)
        half = adaptive_by_id.get(successors[0].run_id)
        quarter = adaptive_by_id.get(successors[1].run_id)
        if coarse is None or half is None or quarter is None:
            raise V4_5PotentialFlowArtifactError(
                "adaptive refinement summary is missing"
            )
        assessment = _independent_adaptive_assessment(
            coarse,
            half,
            quarter,
            selection=selection,
            contract=contract,
        )
        assessments.append(
            {
                **assessment,
                "schema_version": POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA,
                "record_kind": "refinement_assessment",
                "case_id": selection["case_id"],
                "start_id": selection["start_id"],
                "goal_id": selection["goal_id"],
                "mechanism_id": selection["mechanism_id"],
                "potential_id": selection["potential_id"],
                "policy_id": selection["policy_id"],
                "predecessor_run_id": predecessor,
                "reason_codes": list(selection["reason_codes"]),
                "coordinate_pair_run_ids": list(selection["coordinate_pair_run_ids"]),
                "trigger_diagnostics": dict(
                    _mapping(
                        selection["trigger_diagnostics"],
                        "adaptive trigger diagnostics",
                    )
                ),
            }
        )
    adaptive_inventory: list[dict[str, str]] = []
    for shard_id in sorted(key for key in shards if key.startswith("adaptive::")):
        path = shards[shard_id]
        inventory = _mapping(
            inventory_by_path.get(path), "adaptive trajectory inventory row"
        )
        adaptive_inventory.append(
            {
                "shard_id": shard_id,
                "path": path,
                "sha256": str(inventory["sha256"]),
            }
        )
    selection_path = shards[_ADAPTIVE_SELECTION_SHARD_ID]
    selection_inventory = _mapping(
        inventory_by_path.get(selection_path), "adaptive selection inventory row"
    )
    classification_counts = Counter(str(item["classification"]) for item in assessments)
    terminal_counts = Counter(str(item["terminal_code"]) for item in adaptive_summaries)
    header = {
        "schema_version": POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA,
        "record_kind": "report_header",
        "scope": "study",
        "selection_shard": {
            "shard_id": _ADAPTIVE_SELECTION_SHARD_ID,
            "path": selection_path,
            "sha256": str(selection_inventory["sha256"]),
        },
        "adaptive_inventory": adaptive_inventory,
        "primary_attempt_count": len(primary_summaries),
        "selected_predecessor_count": len(plans),
        "expected_adaptive_attempts": 2 * len(plans),
        "observed_adaptive_attempts": len(adaptive_summaries),
        "classification_counts": dict(sorted(classification_counts.items())),
        "terminal_code_counts": dict(sorted(terminal_counts.items())),
        "denominator_statement": (
            "Outcome-selected adaptive refinements are numerical diagnostics and "
            "are not pooled into fixed primary mechanism-effect denominators."
        ),
    }
    return [header, *assessments]


def verify_potential_flow_adaptive_refinement(
    stored: Sequence[Mapping[str, Any]],
    *,
    plans: Sequence[tuple[Mapping[str, Any], Sequence[FlowRunSpec]]],
    primary_summaries: Sequence[Mapping[str, Any]],
    adaptive_summaries: Sequence[Mapping[str, Any]],
    contract: Mapping[str, Any],
    shards: Mapping[str, str],
    inventory_by_path: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Rebuild every selected three-timestep adaptive assessment."""
    expected = _adaptive_refinement_records(
        plans,
        primary_summaries=primary_summaries,
        adaptive_summaries=adaptive_summaries,
        contract=contract,
        shards=shards,
        inventory_by_path=inventory_by_path,
    )
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("adaptive refinement mismatch")
    return expected


def _primary_inventory(
    *,
    config: Mapping[str, Any],
    shards: Mapping[str, str],
    inventory_by_path: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, str]]:
    records: list[dict[str, str]] = []
    for case_id in flow_case_ids(config, "study"):
        for mechanism_id in tuple(str(item) for item in config["common"]["mechanisms"]):
            for partition in ("calibration", "primary"):
                shard_id = f"{partition}::{case_id}::{mechanism_id}"
                path = shards[shard_id]
                inventory = _mapping(
                    inventory_by_path.get(path), "adaptive primary inventory row"
                )
                digest = inventory.get("sha256")
                if not isinstance(digest, str) or len(digest) != 64:
                    raise V4_5PotentialFlowArtifactError(
                        "adaptive primary inventory digest changed"
                    )
                records.append({"shard_id": shard_id, "path": path, "sha256": digest})
    return records


def _adaptive_record_ceiling(specs: Sequence[FlowRunSpec]) -> int:
    total = 0
    for spec in specs:
        steps = spec.horizon / spec.dt
        if not math.isclose(steps, round(steps), rel_tol=0.0, abs_tol=1e-10):
            raise V4_5PotentialFlowArtifactError(
                "adaptive horizon is not an integral timestep count"
            )
        total += 2 * int(round(steps)) + 3
    return total


def _flattened_digest(records: Sequence[Mapping[str, Any]]) -> str:
    digest = hashlib.sha256()
    for record in records:
        digest.update(strict_json(record, indent=None).encode("utf-8"))
        digest.update(b"\n")
    return digest.hexdigest()


class _ViewBindingCollector:
    """Retain only audit bindings while canonical trajectory rows stream onward."""

    def __init__(self) -> None:
        self._current: dict[str, Any] | None = None
        self._bindings: dict[str, dict[str, Any]] = {}
        self._finished = False

    @staticmethod
    def _update_digest(state: Mapping[str, Any], record: Mapping[str, Any]) -> None:
        digest: Any = state["digest"]
        if not hasattr(digest, "update"):
            raise V4_5PotentialFlowArtifactError("view digest state is invalid")
        digest.update(strict_json(record, indent=None).encode("utf-8"))
        digest.update(b"\n")

    def _finish_current(self) -> None:
        current = self._current
        if current is None:
            return
        run_id = str(current["run_id"])
        if (
            current["observed_states"] != current["expected_states"]
            or current["observed_steps"] != current["expected_steps"]
            or current["observed_events"] != 1
            or current["terminal_event"] is None
            or run_id in self._bindings
        ):
            raise V4_5PotentialFlowArtifactError(
                f"trajectory view binding coverage changed for {run_id}"
            )
        digest = current["digest"]
        self._bindings[run_id] = {
            "canonical_summary_sha256": current["canonical_summary_sha256"],
            "canonical_flattened_records_sha256": digest.hexdigest(),
            "run_kind": current["run_kind"],
            "metrics": current["metrics"],
            "retained_state_records": current["expected_states"],
            "retained_step_records": current["expected_steps"],
            "terminal_event": current["terminal_event"],
        }
        self._current = None

    def _consume(self, record: Mapping[str, Any]) -> None:
        if record.get("schema_version") != POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA:
            raise V4_5PotentialFlowArtifactError("view trajectory schema changed")
        run_id = record.get("run_id")
        kind = record.get("record_kind")
        payload = record.get("payload")
        if not isinstance(run_id, str) or not isinstance(payload, Mapping):
            raise V4_5PotentialFlowArtifactError("view trajectory envelope is invalid")
        if kind == "attempt_summary":
            self._finish_current()
            spec = _mapping(payload.get("spec"), "trajectory view run spec")
            source = _mapping(spec.get("source_identity"), "trajectory view source")
            run_kind = str(source.get("run_kind"))
            if record.get("run_kind") != run_kind:
                raise V4_5PotentialFlowArtifactError("trajectory view run kind changed")
            expected_states = payload.get("retained_state_records")
            expected_steps = payload.get("retained_step_records")
            metrics = payload.get("metrics")
            if (
                type(expected_states) is not int
                or expected_states < 0
                or type(expected_steps) is not int
                or expected_steps < 0
                or not isinstance(metrics, Mapping)
            ):
                raise V4_5PotentialFlowArtifactError(
                    "view trajectory summary counts changed"
                )
            self._current = {
                "run_id": run_id,
                "canonical_summary_sha256": _sha256_json(payload),
                "run_kind": run_kind,
                "metrics": dict(metrics),
                "expected_states": expected_states,
                "expected_steps": expected_steps,
                "observed_states": 0,
                "observed_steps": 0,
                "observed_events": 0,
                "terminal_event": None,
                "digest": hashlib.sha256(),
            }
            self._update_digest(self._current, record)
            return
        current = self._current
        if current is None or current["run_id"] != run_id:
            raise V4_5PotentialFlowArtifactError(
                "view trajectory child is not adjacent to its summary"
            )
        self._update_digest(current, record)
        if kind == "state":
            current["observed_states"] += 1
        elif kind == "step":
            current["observed_steps"] += 1
        elif kind == "terminal_event":
            current["observed_events"] += 1
            current["terminal_event"] = dict(payload)
        else:
            raise V4_5PotentialFlowArtifactError(
                f"unknown view trajectory record kind {kind!r}"
            )

    def capture(
        self, records: Iterable[Mapping[str, Any]]
    ) -> Iterator[Mapping[str, Any]]:
        """Yield records once while independently hashing compact run bindings."""
        if self._finished:
            raise V4_5PotentialFlowArtifactError(
                "view binding collector cannot be reused"
            )
        for record in records:
            self._consume(record)
            yield record
        self._finish_current()
        self._finished = True

    def bindings(self) -> dict[str, Mapping[str, Any]]:
        if not self._finished or self._current is not None:
            raise V4_5PotentialFlowArtifactError(
                "view binding stream was not fully consumed"
            )
        return dict(self._bindings)


def _verify_view_trajectory_projection_bindings(
    trajectory_chunk: Mapping[str, Any],
    inspector_chunk: Mapping[str, Any],
    *,
    canonical_bindings_by_id: Mapping[str, Mapping[str, Any]],
) -> None:
    """Check stored compact views against independently streamed raw bindings."""
    table = _mapping(trajectory_chunk.get("records"), "trajectory view table")
    if table.get("identity_column") != "run_id":
        raise V4_5PotentialFlowArtifactError("trajectory view identity column changed")
    columns_raw = table.get("columns")
    rows = _mapping(table.get("rows"), "trajectory view rows")
    required = {
        "canonical_summary_sha256",
        "canonical_flattened_records_sha256",
        "run_kind",
        "metrics",
        "retained_state_records",
        "retained_step_records",
        "display_projection",
        "display_points",
        "command_samples",
        "terminal_event",
    }
    if (
        not isinstance(columns_raw, Sequence)
        or isinstance(columns_raw, (str, bytes))
        or any(not isinstance(item, str) for item in columns_raw)
        or len(set(columns_raw)) != len(columns_raw)
    ):
        raise V4_5PotentialFlowArtifactError("trajectory view columns changed")
    columns = tuple(str(item) for item in columns_raw)
    if not required.issubset(columns) or len(rows) > 600:
        raise V4_5PotentialFlowArtifactError(
            "trajectory view projection contract changed"
        )
    if set(str(key) for key in rows) != set(canonical_bindings_by_id):
        raise V4_5PotentialFlowArtifactError("trajectory view run coverage changed")
    for run_id, binding in canonical_bindings_by_id.items():
        values = rows.get(run_id)
        if (
            not isinstance(values, Sequence)
            or isinstance(values, (str, bytes))
            or len(values) != len(columns)
        ):
            raise V4_5PotentialFlowArtifactError("trajectory view row is malformed")
        row = dict(zip(columns, values, strict=True))
        for name in (
            "canonical_summary_sha256",
            "canonical_flattened_records_sha256",
            "run_kind",
            "retained_state_records",
            "retained_step_records",
        ):
            if row[name] != binding[name]:
                raise V4_5PotentialFlowArtifactError(
                    "trajectory view summary/digest binding changed"
                )
        for name in ("metrics", "terminal_event"):
            if strict_json(row[name]) != strict_json(binding[name]):
                raise V4_5PotentialFlowArtifactError(
                    "trajectory view summary/digest binding changed"
                )
        if binding["run_kind"] == "adaptive_refinement":
            if (
                row["display_projection"] != "summary_only"
                or row["display_points"] != []
                or row["command_samples"] != []
            ):
                raise V4_5PotentialFlowArtifactError(
                    "adaptive trajectory view exposed a sampled path"
                )
        elif binding["run_kind"] in {"primary", "retained_refinement"}:
            if row["display_projection"] != "sampled_path":
                raise V4_5PotentialFlowArtifactError(
                    "fixed trajectory view omitted its sampled path"
                )
        else:
            raise V4_5PotentialFlowArtifactError("trajectory view run kind changed")
    views = _mapping(trajectory_chunk.get("views"), "trajectory view groups")
    paths = _mapping(views.get("trajectories"), "trajectory path views")
    if any(
        _mapping(value, "trajectory path view").get("run_kind") == "adaptive_refinement"
        for value in paths.values()
    ):
        raise V4_5PotentialFlowArtifactError(
            "adaptive trajectory entered sampled-path views"
        )
    inspector = _mapping(inspector_chunk.get("inspector"), "trajectory inspector")
    selections = _mapping(
        inspector.get("selections"), "trajectory inspector selections"
    )
    used_run_ids: set[str] = set()
    for selection in selections.values():
        inspector_row = _mapping(selection, "trajectory inspector selection")
        by_mechanism = _mapping(
            inspector_row.get("trajectory_run_ids_by_mechanism"),
            "trajectory inspector run IDs",
        )
        for run_ids in by_mechanism.values():
            if not isinstance(run_ids, Sequence) or isinstance(run_ids, (str, bytes)):
                raise V4_5PotentialFlowArtifactError(
                    "trajectory inspector run IDs changed"
                )
            used_run_ids.update(str(item) for item in run_ids)
    if used_run_ids != set(canonical_bindings_by_id):
        raise V4_5PotentialFlowArtifactError(
            "trajectory inspector run coverage changed"
        )


def verify_potential_flow_view_payload(
    payload: Mapping[str, Any],
    *,
    canonical_fields_by_id: Mapping[str, Mapping[str, Any]],
    canonical_runs_by_id: Mapping[str, Sequence[Mapping[str, Any]]],
    canonical_refinements: Sequence[Mapping[str, Any]] = (),
) -> dict[str, int]:
    """Verify split chunk binding, full coverage, and deterministic stored views."""
    if payload.get("schema_version") != "v4.5.potential_flow.case_view.v1":
        raise V4_5PotentialFlowArtifactError("stored view schema changed")
    catalog = _mapping(payload.get("catalog"), "view catalog")
    chunks = _mapping(payload.get("chunks"), "view chunks")
    if set(chunks) != {"fields", "trajectories", "inspector"}:
        raise V4_5PotentialFlowArtifactError("stored view chunk set changed")
    if catalog.get("chunk_paths") != {
        "fields": "fields.json",
        "trajectories": "trajectories.json",
        "inspector": "inspector.json",
    }:
        raise V4_5PotentialFlowArtifactError("stored view chunk paths changed")
    expected_digests = {
        name: _sha256_json(_mapping(chunk, f"view {name} chunk"))
        for name, chunk in chunks.items()
    }
    if strict_json(catalog.get("chunk_sha256")) != strict_json(expected_digests):
        raise V4_5PotentialFlowArtifactError("stored view chunk digest changed")
    collector = _ViewBindingCollector()
    for _record in collector.capture(
        record for records in canonical_runs_by_id.values() for record in records
    ):
        pass
    bindings = collector.bindings()
    if set(bindings) != set(canonical_runs_by_id):
        raise V4_5PotentialFlowArtifactError("trajectory view run coverage changed")
    _verify_view_trajectory_projection_bindings(
        _mapping(chunks["trajectories"], "view trajectories chunk"),
        _mapping(chunks["inspector"], "view inspector chunk"),
        canonical_bindings_by_id=bindings,
    )
    try:
        from inequality_mechanisms.visualization.v4.potential_flow import (
            verify_potential_flow_view_payload as replay_view,
        )

        replayed = replay_view(
            payload,
            canonical_fields_by_id=canonical_fields_by_id,
            canonical_runs_by_id=canonical_runs_by_id,
            canonical_refinements=canonical_refinements,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(
            "stored view differs from canonical projection"
        ) from exc
    return dict(replayed)


def _expected_metadata(
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    scope: str,
    mission_id: str,
    registered_root: str,
    identity: Mapping[str, Any],
    aggregate: Mapping[str, Any],
    field_rows: Sequence[Mapping[str, Any]],
    summaries: Sequence[Mapping[str, Any]],
    adaptive_summaries: Sequence[Mapping[str, Any]],
) -> dict[str, Mapping[str, Any]]:
    cases = flow_case_ids(config, scope)
    production = {
        "mission_id": mission_id,
        "registered_root": registered_root,
        "production_identity": dict(identity),
    }
    selection = {
        "scope": scope,
        "selection_statement": config["selection_statement"],
        "case_ids": list(cases),
        "field_grid_indices": [list(item) for item in field_grid_indices(config)],
        "trajectory_start_indices": [
            list(item) for item in trajectory_start_indices(config)
        ],
        "target_grid_index": list(config["common"]["target_grid_index"]),
        "mechanisms": list(config["common"]["mechanisms"]),
        "potentials": list(potential_ids(config)),
        "policies": list(policy_ids(config)),
        "scope_selection": dict(config[scope]),
    }
    run_kinds = Counter(str(item["run_kind"]) for item in summaries)
    all_summaries = [*summaries, *adaptive_summaries]
    run_ids = {str(item["run_id"]) for item in all_summaries}
    field_ids = {str(item["field_id"]) for item in field_rows}
    expected_primary = expected_primary_trajectory_attempts(config, scope)
    expected_refinement = expected_retained_refinement_attempts(config, scope)
    validation = {
        "schema_version": POTENTIAL_FLOW_VALIDATION_SCHEMA,
        "scope": scope,
        "expected_field_rows": expected_field_rows(config, scope),
        "observed_field_rows": len(field_rows),
        "unique_field_ids": len(field_ids),
        "expected_primary_trajectory_attempts": expected_primary,
        "observed_primary_trajectory_attempts": run_kinds["primary"],
        "expected_retained_refinement_attempts": expected_refinement,
        "observed_retained_refinement_attempts": run_kinds["retained_refinement"],
        "expected_adaptive_refinement_attempts": len(adaptive_summaries),
        "observed_adaptive_refinement_attempts": len(adaptive_summaries),
        "unique_run_ids": len(run_ids),
        "all_terminal_outcomes_typed": len(all_summaries),
        "n_silent_drops": 0,
        "flattened_trajectory_transport": True,
        "expected_mechanism_pairs": len(summaries) // 3,
        "observed_mechanism_pairs": aggregate["paired_readout"]["n_mechanism_pairs"],
        "expected_coordinate_control_pairs": len(summaries) // 3,
        "observed_coordinate_control_pairs": aggregate["paired_readout"][
            "n_coordinate_control_pairs"
        ],
        **production,
    }
    return {
        "aggregate.json": dict(aggregate),
        "config.json": dict(config),
        "contract.json": dict(contract),
        "production_identity.json": production,
        "selection.json": selection,
        "source_lock.json": {
            "source": dict(config["source"]),
            "contract": dict(config["contract"]),
            **production,
        },
        "task_bank.json": _task_bank(config, contract, scope=scope),
        "validation.json": validation,
    }


def _verify_metadata_files(
    root: Path,
    expected: Mapping[str, Mapping[str, Any]],
) -> None:
    for relative, payload in expected.items():
        retained = _read_json(root / relative, label=f"potential-flow {relative}")
        if strict_json(retained) != strict_json(payload):
            raise V4_5PotentialFlowArtifactError(f"potential-flow {relative} mismatch")


def _expected_readme(*, scope: str, aggregate: Mapping[str, Any], revision: str) -> str:
    return (
        f"# V4.5 potential flow {scope}\n\n"
        "Planar-2R potential fields and continuous flow on the retained mounted "
        "U -> Q -> X geometry. Every attempted unavailable, failed, stalled, "
        "timed-out, or boundary-exiting trajectory remains represented. Normalized "
        "unit rates are scientific comparison coordinates, not motor ratings.\n\n"
        f"- field rows: {aggregate['n_field_rows']}\n"
        f"- primary trajectory attempts: "
        f"{aggregate['n_primary_trajectory_attempts']}\n"
        f"- retained refinements: "
        f"{aggregate['n_retained_refinement_attempts']}\n"
        f"- adaptive numerical refinements: "
        f"{aggregate['n_adaptive_refinement_attempts']}\n"
        f"- generation revision: `{revision}`\n"
    )


def _expected_index(*, scope: str, aggregate: Mapping[str, Any]) -> str:
    statuses = "".join(
        f"<li><code>{key}</code>: {value}</li>"
        for key, value in aggregate["terminal_code_counts"].items()
    )
    return (
        "<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>V4.5 potential flow {scope}</title></head><body>"
        f"<h1>V4.5 potential flow {scope}</h1>"
        f"<p>Field rows: {aggregate['n_field_rows']}; trajectory attempts: "
        f"{aggregate['n_trajectory_attempts']}.</p>"
        f"<h2>Terminal outcomes</h2><ul>{statuses}</ul>"
        "<p><a href='aggregate.json'>aggregate</a> · "
        "<a href='validation.json'>validation</a> · "
        "<a href='selection.json'>selection</a> · "
        "<a href='views/index.html'>canonical views</a></p></body></html>\n"
    )


def _expected_field_rows_by_case(
    banks: Sequence[PotentialFlowCaseBank],
    *,
    scope: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> dict[str, list[tuple[RetainedFlowArm, Mapping[str, Any]]]]:
    result: dict[str, list[tuple[RetainedFlowArm, Mapping[str, Any]]]] = {
        case_id: [] for case_id in flow_case_ids(config, scope)
    }
    for arm, spec in iter_potential_flow_field_specs(
        banks,
        scope=scope,
        config=config,
        contract=contract,
    ):
        result[spec.case_id].append((arm, spec.to_dict()))
    return result


def _expected_runs_by_shard(
    banks: Sequence[PotentialFlowCaseBank],
    *,
    scope: str,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
) -> dict[tuple[str, str, str], list[FlowRunSpec]]:
    cases = flow_case_ids(config, scope)
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    partitions = ("primary",) if scope == "smoke" else ("calibration", "primary")
    result: dict[tuple[str, str, str], list[FlowRunSpec]] = {
        (partition, case_id, mechanism_id): []
        for partition in partitions
        for case_id in cases
        for mechanism_id in mechanisms
    }
    for _retained, spec in iter_potential_flow_run_specs(
        banks,
        scope=scope,
        config=config,
        contract=contract,
        include_refinement=True,
    ):
        spec_dict = spec.to_dict()
        for partition in partitions:
            if _belongs_to_partition(
                spec_dict,
                scope=scope,
                partition=partition,
                config=config,
            ):
                result[(partition, spec.case_id, spec.mechanism_id)].append(spec)
    for (partition, _case_id, _mechanism_id), specs in result.items():
        expected = _partition_attempt_count(config, scope=scope, partition=partition)
        if len(specs) != expected:
            raise V4_5PotentialFlowArtifactError(
                "reconstructed trajectory shard denominator changed"
            )
    return result


def _iter_case_view_trajectory_records(
    root: Path,
    *,
    case_id: str,
    config: Mapping[str, Any],
    scope: str,
    shards: Mapping[str, str],
    adaptive_specs_by_shard: Mapping[str, Sequence[FlowRunSpec]],
) -> Iterator[Mapping[str, Any]]:
    """Re-read one case as a bounded stream for canonical view reconstruction."""
    partitions = ("primary",) if scope == "smoke" else ("calibration", "primary")
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    for partition in partitions:
        for mechanism_id in mechanisms:
            shard_id = f"{partition}::{case_id}::{mechanism_id}"
            yield from _iter_gzip(
                root / shards[shard_id],
                max_records=_trajectory_record_ceiling(
                    config,
                    scope=scope,
                    partition=partition,
                ),
            )
    if scope == "study":
        for shard_id in sorted(adaptive_specs_by_shard):
            parts = shard_id.split("::")
            if len(parts) != 5:
                raise V4_5PotentialFlowArtifactError(
                    "adaptive view shard identity changed"
                )
            if parts[1] != case_id:
                continue
            specs = adaptive_specs_by_shard[shard_id]
            yield from _iter_gzip(
                root / shards[shard_id],
                max_records=_adaptive_record_ceiling(specs),
            )


def _verify_views(
    root: Path,
    *,
    config: Mapping[str, Any],
    scope: str,
    shards: Mapping[str, str],
    field_counts: Mapping[str, int],
    adaptive_specs_by_shard: Mapping[str, Sequence[FlowRunSpec]],
    refinements: Sequence[Mapping[str, Any]],
) -> dict[str, dict[str, int]]:
    from inequality_mechanisms.visualization.v4.potential_flow import (
        assemble_case_view_payload,
        build_case_view_payload,
        build_potential_flow_view_shards,
    )

    payloads: dict[str, Mapping[str, Any]] = {}
    results: dict[str, dict[str, int]] = {}
    for case_id in flow_case_ids(config, scope):
        chunks = {
            name: _read_json(
                root / shards[f"view::case::{case_id}::{name}"],
                label=f"case {case_id} {name} view chunk",
            )
            for name in ("fields", "trajectories", "inspector")
        }
        try:
            payload = assemble_case_view_payload(
                case_id,
                field_payload=chunks["fields"],
                trajectory_payload=chunks["trajectories"],
                inspector_payload=chunks["inspector"],
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise V4_5PotentialFlowArtifactError(
                "stored view chunks do not form one case payload"
            ) from exc
        case_refinements = [
            item for item in refinements if item.get("case_id") == case_id
        ]
        collector = _ViewBindingCollector()
        try:
            expected_payload = build_case_view_payload(
                case_id,
                _iter_gzip(
                    root / shards[f"field::{case_id}"],
                    max_records=field_counts[case_id],
                ),
                collector.capture(
                    _iter_case_view_trajectory_records(
                        root,
                        case_id=case_id,
                        config=config,
                        scope=scope,
                        shards=shards,
                        adaptive_specs_by_shard=adaptive_specs_by_shard,
                    )
                ),
                refinement_records=case_refinements,
            )
            bindings = collector.bindings()
        except (KeyError, TypeError, ValueError) as exc:
            raise V4_5PotentialFlowArtifactError(
                "unable to rebuild bounded canonical case view"
            ) from exc
        if strict_json(payload, indent=None) != strict_json(
            expected_payload, indent=None
        ):
            raise V4_5PotentialFlowArtifactError(
                "stored view differs from canonical projection"
            )
        _verify_view_trajectory_projection_bindings(
            _mapping(payload["chunks"]["trajectories"], "view trajectories chunk"),
            _mapping(payload["chunks"]["inspector"], "view inspector chunk"),
            canonical_bindings_by_id=bindings,
        )
        results[case_id] = {
            "n_fields": field_counts[case_id],
            "n_runs": len(bindings),
            "n_inspector_selections": len(
                _mapping(
                    _mapping(
                        payload["chunks"]["inspector"], "view inspector chunk"
                    ).get("inspector"),
                    "view inspector",
                ).get("selections", {})
            ),
        }
        # The writer renders from the projection before JSON key sorting.
        payloads[case_id] = expected_payload
    try:
        expected = build_potential_flow_view_shards(
            config,
            scope=scope,
            case_payloads=payloads,
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(
            "unable to rebuild frozen view shards"
        ) from exc
    if set(expected) != set(_view_shards(config, scope=scope)):
        raise V4_5PotentialFlowArtifactError("view shard topology changed")
    for shard_id, (kind, expected_payload) in expected.items():
        path = root / shards[shard_id]
        if kind == "json":
            retained = _read_json(path, label=f"view shard {shard_id}")
            if strict_json(retained) != strict_json(expected_payload):
                raise V4_5PotentialFlowArtifactError(f"view shard {shard_id} mismatch")
        elif kind == "text":
            retained_text = _read_bounded(
                path,
                max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
                label=f"view shard {shard_id}",
            ).decode("utf-8")
            if retained_text != expected_payload:
                raise V4_5PotentialFlowArtifactError(f"view shard {shard_id} mismatch")
        else:
            raise V4_5PotentialFlowArtifactError("unknown view shard kind")
    return results


@dataclass(frozen=True, slots=True)
class _TrajectoryShardReplay:
    path: Path
    expected_specs: Sequence[FlowRunSpec]
    max_records: int
    label: str
    deep: bool
    deep_stride: int


# This cache lives only for the lifetime of each spawned replay worker.
_WORKER_ARMS: dict[str, Mapping[str, Any]] = {}


def _replay_trajectory_shard(
    task: _TrajectoryShardReplay,
    *,
    serial_arms: dict[str, Mapping[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    arms = _WORKER_ARMS if serial_arms is None else serial_arms
    groups = _group_attempts(_iter_gzip(task.path, max_records=task.max_records))
    summaries = []
    for records, spec in _zip_exact(groups, task.expected_specs, label=task.label):
        robot = None
        if task.deep:
            if spec.case_id not in arms:
                arms.update(resolve_potential_flow_arms((spec.case_id,)))
            robot = arms[spec.case_id][spec.mechanism_id].robot
        summaries.append(
            verify_potential_flow_trajectory_records(
                records,
                expected_spec=spec,
                live_robot=robot,
                deep_stride=task.deep_stride,
            )
        )
    return summaries


def _replay_trajectory_shards(
    tasks: Iterable[_TrajectoryShardReplay],
    pool: ProcessPoolExecutor | None,
    serial_arms: dict[str, Mapping[str, Any]],
) -> Iterator[dict[str, Any]]:
    results = (
        (_replay_trajectory_shard(task, serial_arms=serial_arms) for task in tasks)
        if pool is None
        else pool.map(_replay_trajectory_shard, tasks)
    )
    # map returns shard results in inventory order regardless of finish order.
    for summaries in results:
        yield from summaries


def verify_v4_5_potential_flow_artifact(
    root: Path | str,
    *,
    deep: bool = True,
    deep_stride: int = 1,
    workers: int = 1,
) -> dict[str, Any]:
    """Verify one finalized V4.5 package from immutable raw records."""
    if deep_stride < 1:
        raise ValueError("deep_stride must be positive")
    if (
        type(workers) is not int
        or not 1 <= workers <= MAX_POTENTIAL_FLOW_REPLAY_WORKERS
    ):
        raise ValueError(
            f"workers must be between 1 and {MAX_POTENTIAL_FLOW_REPLAY_WORKERS}"
        )
    if workers == 1:
        return _verify_artifact(root, deep=deep, deep_stride=deep_stride, pool=None)
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn")
    ) as pool:
        return _verify_artifact(root, deep=deep, deep_stride=deep_stride, pool=pool)


def _verify_artifact(
    root: Path | str,
    *,
    deep: bool,
    deep_stride: int,
    pool: ProcessPoolExecutor | None,
) -> dict[str, Any]:
    package = Path(root).expanduser().resolve(strict=True)
    if not package.is_dir() or package.is_symlink():
        raise V4_5PotentialFlowArtifactError(
            "potential-flow package root must be a regular directory"
        )
    manifest = _read_json(package / "manifest.json", label="potential-flow manifest")
    _exact_fields(manifest, _MANIFEST_FIELDS, "potential-flow manifest")
    if manifest.get("schema_version") != POTENTIAL_FLOW_MANIFEST_SCHEMA:
        raise V4_5PotentialFlowArtifactError("manifest schema changed")
    if manifest.get("package_schema_version") != POTENTIAL_FLOW_PACKAGE_SCHEMA:
        raise V4_5PotentialFlowArtifactError("package schema changed")
    scope = manifest.get("scope")
    if scope not in {"smoke", "study"}:
        raise V4_5PotentialFlowArtifactError("manifest scope is invalid")
    assert isinstance(scope, str)
    registered_root = _registered_root(scope)
    if manifest.get("registered_root") != registered_root:
        raise V4_5PotentialFlowArtifactError("registered root disagrees with scope")
    if manifest.get("package") != f"v4_5_potential_flow_{scope}":
        raise V4_5PotentialFlowArtifactError("package identity changed")
    registry = load_mission_registry(_REPO_ROOT)
    if manifest.get("mission_id") != registry.mission_id:
        raise V4_5PotentialFlowArtifactError("mission identity changed")
    if registered_root not in registry.result_roots:
        raise V4_5PotentialFlowArtifactError(
            "registered root is absent from mission registry"
        )
    if manifest.get("source_git_dirty") is not False:
        raise V4_5PotentialFlowArtifactError(
            "package was not generated from a clean source"
        )
    revision = manifest.get("source_git_revision")
    if (
        not isinstance(revision, str)
        or len(revision) not in {40, 64}
        or any(character not in "0123456789abcdef" for character in revision)
    ):
        raise V4_5PotentialFlowArtifactError("source revision is invalid")

    canonical_config = load_potential_flow_experiment()
    canonical_contract = load_potential_flow_contract()
    retained_config = _read_json(package / "config.json", label="retained config")
    retained_contract = _read_json(package / "contract.json", label="retained contract")
    if strict_json(retained_config) != strict_json(canonical_config):
        raise V4_5PotentialFlowArtifactError("retained config is not canonical")
    if strict_json(retained_contract) != strict_json(canonical_contract):
        raise V4_5PotentialFlowArtifactError("retained contract is not canonical")
    _verify_source_revision(
        revision,
        retained_config=retained_config,
        retained_contract=retained_contract,
    )
    config = canonical_config
    contract = canonical_contract
    config_digest = potential_flow_experiment_digest(config)
    task_bank = _task_bank(config, contract, scope=scope)
    task_digest = _sha256_json(task_bank)
    source_digest = str(config["source"]["files_digest"])
    expected_identity = {
        "source_revision": revision,
        "config_digest": config_digest,
        "bank_digest": source_digest,
        "task_digest": task_digest,
        "campaign_id": f"v4_5_potential_flow_{scope}_v1",
    }
    identity = _mapping(
        manifest.get("production_identity"), "manifest production identity"
    )
    if strict_json(identity) != strict_json(expected_identity):
        raise V4_5PotentialFlowArtifactError("production identity changed")
    for key, expected in (
        ("config_digest", config_digest),
        ("source_bank_digest", source_digest),
        ("task_bank_digest", task_digest),
    ):
        if manifest.get(key) != expected:
            raise V4_5PotentialFlowArtifactError(f"manifest {key} mismatch")

    shards = _expected_shards(config, scope=scope)
    inventory = _inventory(package, manifest, shards)
    _verify_resume(package, manifest=manifest, shards=shards)
    inventory_by_path = {str(item["path"]): item for item in inventory}
    banks = load_configured_potential_flow_case_banks(scope, config=config)
    cases = flow_case_ids(config, scope)
    field_specs = _expected_field_rows_by_case(
        banks,
        scope=scope,
        config=config,
        contract=contract,
    )
    field_rows: list[dict[str, Any]] = []
    field_ids: set[str] = set()
    for case_id in cases:
        expected_rows = field_specs[case_id]
        observed = 0
        field_pairs = _zip_exact(
            _iter_gzip(
                package / shards[f"field::{case_id}"],
                max_records=len(expected_rows),
            ),
            expected_rows,
            label="field shard row",
        )
        for record, (arm, field_spec) in field_pairs:
            snapshot = (
                arm.snapshot_or_none if arm.source.source_failure_code is None else None
            )
            summary = verify_potential_flow_field_record(
                record,
                expected_spec=field_spec,
                expected_snapshot=snapshot,
            )
            field_id = str(summary["field_id"])
            if field_id in field_ids:
                raise V4_5PotentialFlowArtifactError("duplicate field ID")
            field_ids.add(field_id)
            field_rows.append(summary)
            observed += 1
        if observed != len(expected_rows):
            raise V4_5PotentialFlowArtifactError("field shard row count changed")
    expected_runs = _expected_runs_by_shard(
        banks,
        scope=scope,
        config=config,
        contract=contract,
    )
    serial_arms = resolve_potential_flow_arms(cases) if deep and pool is None else {}
    summaries: list[dict[str, Any]] = []
    fixed_run_ids: set[str] = set()
    partitions = ("primary",) if scope == "smoke" else ("calibration", "primary")
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    fixed_replays = (
        _TrajectoryShardReplay(
            path=package / shards[f"{partition}::{case_id}::{mechanism_id}"],
            expected_specs=expected_runs[(partition, case_id, mechanism_id)],
            max_records=_trajectory_record_ceiling(
                config, scope=scope, partition=partition
            ),
            label="trajectory shard attempt",
            deep=deep,
            deep_stride=deep_stride,
        )
        for partition in partitions
        for case_id in cases
        for mechanism_id in mechanisms
    )
    for summary in _replay_trajectory_shards(fixed_replays, pool, serial_arms):
        run_id = str(summary["run_id"])
        if run_id in fixed_run_ids:
            raise V4_5PotentialFlowArtifactError("duplicate run ID")
        fixed_run_ids.add(run_id)
        summaries.append(summary)
    expected_primary, expected_refinement = _verify_matrix_counts(
        config=config,
        scope=scope,
        field_rows=field_rows,
        summaries=summaries,
    )
    expected_paired_rows = 2 * (len(summaries) // 3)
    paired_rows = list(
        _iter_gzip(
            package / shards["metadata::paired"],
            max_records=expected_paired_rows,
        )
    )
    if len(paired_rows) != expected_paired_rows:
        raise V4_5PotentialFlowArtifactError("paired readout row count changed")
    verify_potential_flow_paired_readout(paired_rows, summaries=summaries)

    refinement: dict[str, Any] | None = None
    refinement_records: Sequence[Mapping[str, Any]] = ()
    adaptive_plans: list[tuple[dict[str, Any], tuple[FlowRunSpec, ...]]] = []
    adaptive_summaries: list[dict[str, Any]] = []
    adaptive_refinement_records: Sequence[Mapping[str, Any]] = ()
    adaptive_specs_by_shard: dict[str, list[FlowRunSpec]] = {}
    if scope == "study":
        calibration_inventory = []
        for case_id in cases:
            for mechanism_id in mechanisms:
                shard_id = f"calibration::{case_id}::{mechanism_id}"
                relative = shards[shard_id]
                calibration_inventory.append(
                    {
                        "shard_id": shard_id,
                        "path": relative,
                        "sha256": str(inventory_by_path[relative]["sha256"]),
                    }
                )
        calibration_record_limit = _trajectory_record_ceiling(
            config, scope=scope, partition="calibration"
        )

        def calibration_records(
            case_id: str, mechanism_id: str
        ) -> Iterator[Mapping[str, Any]]:
            return _iter_gzip(
                package / shards[f"calibration::{case_id}::{mechanism_id}"],
                max_records=calibration_record_limit,
            )

        refinement = verify_potential_flow_refinement(
            _read_json(package / "refinement.json", label="potential-flow refinement"),
            config=config,
            contract=contract,
            summaries=summaries,
            calibration_inventory=calibration_inventory,
            calibration_records=calibration_records,
        )
        refinement_records = tuple(
            _mapping(item, "refinement row") for item in refinement["records"]
        )
        counts = _mapping(
            refinement.get("classification_counts"),
            "refinement classification counts",
        )
        if int(counts.get("refinement_diverged", 0)) != 0:
            raise V4_5PotentialFlowArtifactError(
                "final study package contains divergent retained refinement"
            )

        primary_summaries = [
            summary for summary in summaries if summary["run_kind"] == "primary"
        ]
        primary_specs_by_run_id: dict[str, FlowRunSpec] = {}
        for frozen_specs in expected_runs.values():
            for primary_spec in frozen_specs:
                if primary_spec.source_identity.get("run_kind") != "primary":
                    continue
                if primary_spec.run_id in primary_specs_by_run_id:
                    raise V4_5PotentialFlowArtifactError(
                        "frozen primary task bank has a duplicate run ID"
                    )
                primary_specs_by_run_id[primary_spec.run_id] = primary_spec
        primary_inventory = _primary_inventory(
            config=config,
            shards=shards,
            inventory_by_path=inventory_by_path,
        )
        adaptive_plans = verify_potential_flow_adaptive_selection(
            _read_json(
                package / shards[_ADAPTIVE_SELECTION_SHARD_ID],
                label="potential-flow adaptive selection",
            ),
            primary_summaries=primary_summaries,
            primary_specs_by_run_id=primary_specs_by_run_id,
            config=config,
            contract=contract,
            shards=shards,
            primary_inventory=primary_inventory,
            production_identity=expected_identity,
            mission_id=str(manifest["mission_id"]),
        )
        adaptive_specs_by_shard = {
            shard_id: [] for shard_id in shards if shard_id.startswith("adaptive::")
        }
        for _selection, successors in adaptive_plans:
            for successor_spec in successors:
                adaptive_specs_by_shard[_adaptive_shard_id(successor_spec)].append(
                    successor_spec
                )
        adaptive_ids: set[str] = set()
        adaptive_replays = (
            _TrajectoryShardReplay(
                path=package / shards[shard_id],
                expected_specs=expected_specs,
                max_records=_adaptive_record_ceiling(expected_specs),
                label="adaptive shard attempt",
                deep=deep,
                deep_stride=deep_stride,
            )
            for shard_id, expected_specs in sorted(adaptive_specs_by_shard.items())
        )
        for summary in _replay_trajectory_shards(adaptive_replays, pool, serial_arms):
            run_id = str(summary["run_id"])
            if run_id in adaptive_ids or run_id in fixed_run_ids:
                raise V4_5PotentialFlowArtifactError("adaptive run ID is duplicated")
            adaptive_ids.add(run_id)
            adaptive_summaries.append(summary)
        retained_adaptive_report = list(
            _iter_gzip(
                package / shards[_ADAPTIVE_REFINEMENT_SHARD_ID],
                max_records=1 + expected_primary_trajectory_attempts(config, "study"),
            )
        )
        verified_adaptive_report = verify_potential_flow_adaptive_refinement(
            retained_adaptive_report,
            plans=adaptive_plans,
            primary_summaries=primary_summaries,
            adaptive_summaries=adaptive_summaries,
            contract=contract,
            shards=shards,
            inventory_by_path=inventory_by_path,
        )
        adaptive_refinement_records = tuple(verified_adaptive_report[1:])

    aggregate = verify_potential_flow_aggregate(
        _read_json(package / "aggregate.json", label="potential-flow aggregate"),
        scope=scope,
        field_rows=field_rows,
        summaries=summaries,
        adaptive_summaries=adaptive_summaries,
    )
    expected_metadata = _expected_metadata(
        config=config,
        contract=contract,
        scope=scope,
        mission_id=str(manifest["mission_id"]),
        registered_root=registered_root,
        identity=expected_identity,
        aggregate=aggregate,
        field_rows=field_rows,
        summaries=summaries,
        adaptive_summaries=adaptive_summaries,
    )
    _verify_metadata_files(package, expected_metadata)
    retained_readme = _read_bounded(
        package / "README.md",
        max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
        label="potential-flow README",
    ).decode("utf-8")
    if retained_readme != _expected_readme(
        scope=scope, aggregate=aggregate, revision=revision
    ):
        raise V4_5PotentialFlowArtifactError("potential-flow README mismatch")
    retained_index = _read_bounded(
        package / "index.html",
        max_bytes=MAX_POTENTIAL_FLOW_METADATA_BYTES,
        label="potential-flow index",
    ).decode("utf-8")
    if retained_index != _expected_index(scope=scope, aggregate=aggregate):
        raise V4_5PotentialFlowArtifactError("potential-flow index mismatch")
    view_results = _verify_views(
        package,
        config=config,
        scope=scope,
        shards=shards,
        field_counts={case_id: len(specs) for case_id, specs in field_specs.items()},
        adaptive_specs_by_shard=adaptive_specs_by_shard,
        refinements=(*refinement_records, *adaptive_refinement_records),
    )
    for key, manifest_expected in (
        ("n_field_rows", len(field_rows)),
        ("n_primary_trajectory_attempts", expected_primary),
        ("n_retained_refinement_attempts", expected_refinement),
        ("n_adaptive_refinement_attempts", len(adaptive_summaries)),
    ):
        if manifest.get(key) != manifest_expected:
            raise V4_5PotentialFlowArtifactError(f"manifest {key} mismatch")
    if manifest.get("resume_ledger_status") != "superseded_by_atomic_manifest":
        raise V4_5PotentialFlowArtifactError("resume ledger disposition changed")
    return {
        "package": manifest["package"],
        "scope": scope,
        "source_git_revision": revision,
        "files_digest": manifest["files_digest"],
        "n_field_rows": len(field_rows),
        "n_primary_trajectory_attempts": expected_primary,
        "n_retained_refinement_attempts": expected_refinement,
        "n_adaptive_refinement_attempts": len(adaptive_summaries),
        "n_non_success_terminal_outcomes": aggregate["n_non_success_terminal_outcomes"],
        "retained_state_records": aggregate["retained_state_records"],
        "retained_step_records": aggregate["retained_step_records"],
        "deep_live_geometry": deep,
        "deep_stride": deep_stride if deep else None,
        "view_payloads_verified": len(view_results),
        "refinement_groups": (
            None if refinement is None else refinement["observed_groups"]
        ),
    }


__all__ = [
    "POTENTIAL_FLOW_ADAPTIVE_REFINEMENT_SCHEMA",
    "POTENTIAL_FLOW_ADAPTIVE_SELECTION_ARTIFACT_SCHEMA",
    "POTENTIAL_FLOW_ADAPTIVE_SELECTION_SCHEMA",
    "POTENTIAL_FLOW_AGGREGATE_SCHEMA",
    "POTENTIAL_FLOW_MANIFEST_SCHEMA",
    "POTENTIAL_FLOW_PAIRED_READOUT_SCHEMA",
    "POTENTIAL_FLOW_PACKAGE_SCHEMA",
    "POTENTIAL_FLOW_REFINEMENT_SCHEMA",
    "POTENTIAL_FLOW_TASK_BANK_SCHEMA",
    "POTENTIAL_FLOW_VALIDATION_SCHEMA",
    "V4_5PotentialFlowArtifactError",
    "verify_potential_flow_adaptive_refinement",
    "verify_potential_flow_adaptive_selection",
    "verify_potential_flow_aggregate",
    "verify_potential_flow_field_record",
    "verify_potential_flow_paired_readout",
    "verify_potential_flow_refinement",
    "verify_potential_flow_trajectory_records",
    "verify_potential_flow_view_payload",
    "verify_v4_5_potential_flow_artifact",
]
