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
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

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
    sha256_file,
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
from inequality_mechanisms.transmission_geometry import (
    KinematicGeometrySnapshot,
    geometry_snapshot,
)

POTENTIAL_FLOW_PACKAGE_SCHEMA = "v4.5.potential_flow.package.v1"
POTENTIAL_FLOW_MANIFEST_SCHEMA = "v4.5.potential_flow.manifest.v1"
POTENTIAL_FLOW_TASK_BANK_SCHEMA = "v4.5.potential_flow.task_bank.v1"
POTENTIAL_FLOW_TRAJECTORY_RECORD_SCHEMA = (
    "v4.5.potential_flow.trajectory_record.v1"
)
POTENTIAL_FLOW_AGGREGATE_SCHEMA = "v4.5.potential_flow.aggregate.v1"
POTENTIAL_FLOW_REFINEMENT_SCHEMA = "v4.5.potential_flow.refinement.v1"
POTENTIAL_FLOW_VALIDATION_SCHEMA = "v4.5.potential_flow.validation.v1"
POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA = "v4.5.potential_flow.run_envelope.v1"
POTENTIAL_FLOW_FIELD_SPEC_SCHEMA = "v4.5.potential_flow.field_spec.v1"
FLOW_RESULT_SCHEMA = "v4.5.potential_flow.result.v1"
FLOW_STATE_SCHEMA = "v4.5.potential_flow.state.v1"
FLOW_STEP_SCHEMA = "v4.5.potential_flow.step.v1"

MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES = 1_000_000
MAX_POTENTIAL_FLOW_METADATA_BYTES = MAX_PRODUCTION_METADATA_BYTES
MAX_POTENTIAL_FLOW_SHARD_BYTES = MAX_PRODUCTION_SHARD_BYTES
MAX_POTENTIAL_FLOW_PACKAGE_ENTRIES = MAX_PRODUCTION_PACKAGE_ENTRIES

_FINAL_SHARD_ID = "final::manifest"
_REFINEMENT_SHARD_ID = "metadata::refinement"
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
_POTENTIAL_FIELDS = {
    "potential_id", "value", "gradient_q", "error_vector", "error_norm",
    "normalized_error", "normalization_scale", "goal_reached",
}
_POLICY_FIELDS = {
    "policy_id", "integration_coordinate", "status", "available",
    "actuator_rate_status", "raw_coordinate_rate", "commanded_coordinate_rate",
    "raw_u_dot", "commanded_u_dot", "q_dot", "x_dot", "applied_scale",
    "peak_rate_utilization", "potential_derivative",
    "predicted_potential_derivative", "descent_identity_residual",
    "rank_u_to_q",
}
_RANK_FIELDS = {
    "shape", "rank", "required_full_rank", "singular_values", "tolerance",
    "full_rank", "condition_number",
}
_FIELD_SPEC_FIELDS = {
    "schema_version", "field_id", "case_id", "mechanism_id", "arm_id",
    "sample_id", "goal_id", "grid_index", "target_grid_index",
    "potential_id", "policy_id", "u", "q", "x", "q_goal", "x_goal",
    "length_scale", "gain", "actuator_weight", "rate_limits",
    "success_tolerance", "config_digest", "source_identity",
}
_FIELD_FIELDS = {
    "schema_version", "record_kind", "field_id", "case_id", "mechanism_id",
    "sample_id", "potential_id", "policy_id", "spec", "status",
    "failure_code", "failure_message", "potential", "policy", "geometry",
}
_GEOMETRY_FIELDS = {
    "j_u_to_q", "j_q_to_x", "j_u_to_x", "rank_reports", "provenance",
}
_SPEC_FIELDS = {
    "run_id", "mechanism_id", "arm_id", "case_id", "start_id", "goal_id",
    "potential_id", "policy_id", "integration_coordinate", "start_u",
    "start_q", "start_x", "q_goal", "x_goal", "length_scale", "dt",
    "horizon", "gain", "actuator_weight", "rate_limits", "success_tolerance",
    "stationary_gradient_tolerance", "stall_window",
    "stall_relative_tolerance", "state_match_tolerance", "source_identity",
}
_SUMMARY_FIELDS = {
    "schema_version", "spec", "run_id", "mechanism_id", "arm_id", "case_id",
    "start_id", "goal_id", "potential_id", "policy_id",
    "integration_coordinate", "terminal_code", "terminal_message", "final_t",
    "final_u", "final_q", "final_x", "completed_steps", "attempted_steps",
    "metrics", "retained_state_records", "retained_step_records",
}
_STATE_FIELDS = {
    "schema_version", "index", "t", "u", "q", "x", "potential",
    "coordinate_realization_residual",
}
_STEP_FIELDS = {
    "schema_version", "index", "t", "u", "q", "x", "potential", "policy",
    "j_u_to_q", "j_q_to_x", "j_u_to_x", "rank_reports",
    "coordinate_command_delta_norm", "actuator_command_delta_norm",
}
_EVENT_FIELDS = {
    "code", "time", "message", "time_bracket", "accepted_u", "accepted_q",
    "attempted_u", "attempted_q", "policy_status", "detail",
}
_METRIC_FIELDS = {
    "elapsed_policy_time", "terminal_error", "normalized_terminal_error",
    "initial_potential", "final_potential", "potential_decrease",
    "path_length_u", "path_length_q", "path_length_x",
    "peak_rate_utilization", "initial_coordinate_command_jump",
    "max_coordinate_command_delta", "initial_actuator_command_jump",
    "max_actuator_command_delta", "potential_increase_count",
    "max_potential_increase", "max_coordinate_realization_residual",
}
_ENVELOPE_FIELDS = {
    "schema_version", "record_kind", "run_id", "case_id", "mechanism_id",
    "potential_id", "policy_id", "run_kind", "dt", "payload",
}
_MANIFEST_FIELDS = {
    "schema_version", "package_schema_version", "package", "scope",
    "mission_id", "registered_root", "source_git_revision", "source_git_dirty",
    "production_identity", "config_digest", "source_bank_digest",
    "task_bank_digest", "n_field_rows", "n_primary_trajectory_attempts",
    "n_retained_refinement_attempts", "resume_ledger_status", "n_files",
    "files", "files_digest",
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
        raise V4_5PotentialFlowArtifactError(f"{label} must be a finite vector") from exc
    if (result.ndim != 1 or result.size == 0 or
            (size is not None and result.size != size) or
            not np.all(np.isfinite(result))):
        raise V4_5PotentialFlowArtifactError(f"{label} must be a finite vector")
    return result


def _optional_vector(value: Any, label: str, *, size: int | None = None) -> NDArray[np.float64] | None:
    return None if value is None else _vector(value, label, size=size)


def _matrix(value: Any, label: str, *, shape: tuple[int, int] | None = None) -> NDArray[np.float64]:
    try:
        result = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise V4_5PotentialFlowArtifactError(f"{label} must be a finite matrix") from exc
    if (result.ndim != 2 or 0 in result.shape or
            (shape is not None and result.shape != shape) or
            not np.all(np.isfinite(result))):
        raise V4_5PotentialFlowArtifactError(f"{label} must be a finite matrix")
    return result


def _close(left: Any, right: Any, label: str, *, atol: float = _ATOL) -> None:
    try:
        equal = np.allclose(np.asarray(left, dtype=np.float64),
                            np.asarray(right, dtype=np.float64),
                            rtol=_RTOL, atol=atol)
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


def _rank_report(value: Any, matrix: NDArray[np.float64], label: str) -> Mapping[str, Any]:
    report = _mapping(value, label)
    _exact_fields(report, _RANK_FIELDS, label)
    shape_raw = report.get("shape")
    if (not isinstance(shape_raw, Sequence) or isinstance(shape_raw, (str, bytes)) or
            list(shape_raw) != [int(matrix.shape[0]), int(matrix.shape[1])]):
        raise V4_5PotentialFlowArtifactError(f"{label} shape mismatch")
    tolerance = _finite_float(report.get("tolerance"), f"{label} tolerance")
    if tolerance < 0.0:
        raise V4_5PotentialFlowArtifactError(f"{label} tolerance is negative")
    singular = np.linalg.svd(matrix, compute_uv=False)
    _close(report.get("singular_values"), singular, f"{label} singular values")
    rank = int(np.count_nonzero(singular > tolerance))
    required = min(matrix.shape)
    if type(report.get("rank")) is not int or int(report["rank"]) != rank:
        raise V4_5PotentialFlowArtifactError(f"{label} rank mismatch")
    if type(report.get("required_full_rank")) is not int or int(report["required_full_rank"]) != required:
        raise V4_5PotentialFlowArtifactError(f"{label} required rank mismatch")
    if type(report.get("full_rank")) is not bool or bool(report["full_rank"]) != (rank == required):
        raise V4_5PotentialFlowArtifactError(f"{label} full-rank decision mismatch")
    condition = None if singular.size == 0 or float(singular[-1]) <= tolerance else float(singular[0] / singular[-1])
    _optional_close(report.get("condition_number"), condition, f"{label} condition")
    return report


def _potential_replay(value: Any, *, potential_id: str,
                      q: NDArray[np.float64], x: NDArray[np.float64],
                      q_goal: NDArray[np.float64], x_goal: NDArray[np.float64],
                      length_scale: float, success_tolerance: float,
                      j_q_to_x: NDArray[np.float64] | None) -> NDArray[np.float64]:
    record = _mapping(value, "potential record")
    _exact_fields(record, _POTENTIAL_FIELDS, "potential record")
    if record.get("potential_id") != potential_id:
        raise V4_5PotentialFlowArtifactError("potential identity mismatch")
    if potential_id == "phi_q":
        error, gradient, scale = q - q_goal, q - q_goal, 1.0
    elif potential_id == "phi_x":
        error, scale = x - x_goal, length_scale
        gradient = (_vector(record.get("gradient_q"), "stored X gradient", size=q.size)
                    if j_q_to_x is None else j_q_to_x.T @ error / length_scale**2)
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
    if type(record.get("goal_reached")) is not bool or record["goal_reached"] != reached:
        raise V4_5PotentialFlowArtifactError("potential goal decision mismatch")
    return gradient


def _policy_replay(value: Any, *, policy_id: str,
                   gradient_q: NDArray[np.float64],
                   j_u_to_q: NDArray[np.float64],
                   j_q_to_x: NDArray[np.float64],
                   rank_u_to_q: Mapping[str, Any], gain: float,
                   actuator_weight: NDArray[np.float64],
                   rate_limits: NDArray[np.float64]) -> dict[str, NDArray[np.float64] | float | None]:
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
            u_dot = np.linalg.solve(j_u_to_q, q_dot)
        else:
            u_dot, status, actuator_status = None, "actuator_rate_unavailable", "actuator_rate_unavailable"
    elif policy_id == "u_euclidean":
        pulled = j_u_to_q.T @ gradient_q
        u_dot = np.linalg.solve(actuator_weight, -gain * pulled)
        q_dot, coordinate_rate = j_u_to_q @ u_dot, u_dot
        predicted = float(-gain * np.dot(pulled, np.linalg.solve(actuator_weight, pulled)))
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
            u_dot = np.linalg.solve(j_u_to_q, -gain * gradient_q)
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
    for key, expected in (("raw_coordinate_rate", coordinate_rate),
                          ("commanded_coordinate_rate", coordinate_rate),
                          ("raw_u_dot", u_dot), ("commanded_u_dot", u_dot),
                          ("q_dot", q_dot), ("x_dot", expected_x)):
        if expected is None:
            if record.get(key) is not None:
                raise V4_5PotentialFlowArtifactError(f"policy {key} must be unavailable")
        else:
            _close(record.get(key), expected, f"policy {key}")
    utilization = None if u_dot is None else float(np.max(np.abs(u_dot) / rate_limits))
    derivative = None if q_dot is None else float(np.dot(gradient_q, q_dot))
    residual = None if derivative is None or predicted is None else derivative - predicted
    for key, expected in (("peak_rate_utilization", utilization),
                          ("potential_derivative", derivative),
                          ("predicted_potential_derivative", predicted),
                          ("descent_identity_residual", residual)):
        _optional_close(record.get(key), expected, f"policy {key}")
    return {"coordinate_rate": coordinate_rate, "u_dot": u_dot,
            "q_dot": q_dot, "x_dot": expected_x, "utilization": utilization}


def _geometry_replay(value: Any, *, expected_snapshot: KinematicGeometrySnapshot | None = None) -> tuple[NDArray[np.float64], NDArray[np.float64], NDArray[np.float64], Mapping[str, Any]]:
    geometry = _mapping(value, "field geometry")
    _exact_fields(geometry, _GEOMETRY_FIELDS, "field geometry")
    j_g, j_f, j_xu = (_matrix(geometry.get("j_u_to_q"), "J_g"),
                      _matrix(geometry.get("j_q_to_x"), "J_f"),
                      _matrix(geometry.get("j_u_to_x"), "J_xu"))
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
        for observed, expected, label in ((j_g, expected_snapshot.j_u_to_q, "retained J_g"),
                                          (j_f, expected_snapshot.j_q_to_x, "retained J_f"),
                                          (j_xu, expected_snapshot.j_u_to_x, "retained J_xu")):
            _close(observed, expected, label)
        expected_ranks = {"u_to_q": expected_snapshot.rank_u_to_q.to_dict(),
                          "q_to_x": expected_snapshot.rank_q_to_x.to_dict(),
                          "u_to_x": expected_snapshot.rank_u_to_x.to_dict()}
        if strict_json(reports) != strict_json(expected_ranks):
            raise V4_5PotentialFlowArtifactError("retained rank provenance mismatch")
        if strict_json(geometry.get("provenance")) != strict_json(expected_snapshot.provenance):
            raise V4_5PotentialFlowArtifactError("retained geometry provenance mismatch")
    return j_g, j_f, j_xu, rank_u_to_q


def verify_potential_flow_field_record(record: Mapping[str, Any], *,
                                       expected_spec: Mapping[str, Any] | None = None,
                                       expected_snapshot: KinematicGeometrySnapshot | None = None) -> dict[str, Any]:
    """Independently replay one retained field record."""
    _exact_fields(record, _FIELD_FIELDS, "field record")
    if record.get("schema_version") != POTENTIAL_FLOW_RUN_ENVELOPE_SCHEMA or record.get("record_kind") != "field":
        raise V4_5PotentialFlowArtifactError("field record schema changed")
    spec = _mapping(record.get("spec"), "field spec")
    _exact_fields(spec, _FIELD_SPEC_FIELDS, "field spec")
    if spec.get("schema_version") != POTENTIAL_FLOW_FIELD_SPEC_SCHEMA:
        raise V4_5PotentialFlowArtifactError("field spec schema changed")
    if expected_spec is not None and strict_json(spec) != strict_json(expected_spec):
        raise V4_5PotentialFlowArtifactError("field task identity mismatch")
    for key in ("field_id", "case_id", "mechanism_id", "sample_id", "potential_id", "policy_id"):
        if record.get(key) != spec.get(key):
            raise V4_5PotentialFlowArtifactError(f"field envelope {key} mismatch")
    if record.get("status") not in _POLICY_STATUSES:
        raise V4_5PotentialFlowArtifactError("field status is untyped")
    if record.get("geometry") is None:
        if (record.get("status") != "snapshot_invalid" or record.get("potential") is not None or
                record.get("policy") is not None or not isinstance(record.get("failure_code"), str)):
            raise V4_5PotentialFlowArtifactError("invalid field row is inconsistent")
        return {"field_id": spec["field_id"], "case_id": spec["case_id"], "status": "snapshot_invalid"}
    if record.get("failure_code") is not None or record.get("failure_message") is not None:
        raise V4_5PotentialFlowArtifactError("valid field row retains a failure")
    j_g, j_f, _j_xu, rank_u_to_q = _geometry_replay(record["geometry"], expected_snapshot=expected_snapshot)
    q, u, x = (_vector(spec.get("q"), "field Q", size=j_g.shape[0]),
               _vector(spec.get("u"), "field U", size=j_g.shape[1]),
               _vector(spec.get("x"), "field X", size=j_f.shape[0]))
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
    weight = _matrix(spec.get("actuator_weight"), "field actuator weight", shape=(u.size, u.size))
    limits = _vector(spec.get("rate_limits"), "field rate limits", size=u.size)
    if np.any(limits <= 0.0):
        raise V4_5PotentialFlowArtifactError("field rate limits must be positive")
    gradient = _potential_replay(record.get("potential"), potential_id=str(spec["potential_id"]),
                                 q=q, x=x, q_goal=q_goal, x_goal=x_goal,
                                 length_scale=length_scale, success_tolerance=tolerance,
                                 j_q_to_x=j_f)
    _policy_replay(record.get("policy"), policy_id=str(spec["policy_id"]),
                   gradient_q=gradient, j_u_to_q=j_g, j_q_to_x=j_f,
                   rank_u_to_q=rank_u_to_q, gain=gain,
                   actuator_weight=weight, rate_limits=limits)
    policy = _mapping(record["policy"], "field policy")
    if record.get("status") != policy.get("status"):
        raise V4_5PotentialFlowArtifactError("field and policy status mismatch")
    return {"field_id": spec["field_id"], "case_id": spec["case_id"], "status": record["status"]}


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
            raise V4_5PotentialFlowArtifactError(
                f"trajectory envelope {key} mismatch"
            )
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
        float(np.linalg.norm(right - left))
        for left, right in zip(values, values[1:])
    )


def _metric_close(
    metrics: Mapping[str, Any], key: str, expected: float | None
) -> None:
    _optional_close(metrics.get(key), expected, f"trajectory metric {key}")


def _empty_start_metrics(spec: Mapping[str, Any]) -> dict[str, float | int | None]:
    potential_id = str(spec["potential_id"])
    if potential_id == "phi_q":
        error = float(
            np.linalg.norm(
                _vector(spec["start_q"], "start Q")
                - _vector(spec["q_goal"], "Q goal")
            )
        )
        normalized = error
    else:
        error = float(
            np.linalg.norm(
                _vector(spec["start_x"], "start X")
                - _vector(spec["x_goal"], "X goal")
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
        raise V4_5PotentialFlowArtifactError("trajectory integration coordinate changed")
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
        min(dt, horizon, length_scale, gain, success_tolerance, stall_window, stall_relative)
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
    limits = _vector(spec.get("rate_limits"), "trajectory rate limits", size=start_u.size)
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
        if state.get("schema_version") != FLOW_STATE_SCHEMA or state.get("index") != index:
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
    previous_coordinate = np.zeros(start_q.size if expected_coordinate == "q" else start_u.size)
    previous_actuator = np.zeros(start_u.size)
    for index, step in enumerate(steps):
        _exact_fields(step, _STEP_FIELDS, f"trajectory step {index}")
        if step.get("schema_version") != FLOW_STEP_SCHEMA or step.get("index") != index:
            raise V4_5PotentialFlowArtifactError("trajectory step identity changed")
        if index >= len(states):
            raise V4_5PotentialFlowArtifactError("trajectory step lacks an accepted source state")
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
            realized = state_q[index + 1] if expected_coordinate == "q" else state_u[index + 1]
            candidate = current + dt * coordinate
            _close(realized, candidate, f"trajectory Euler transition {index}")
            _close(
                residuals[index + 1],
                float(np.linalg.norm(realized - candidate)),
                f"trajectory realization residual {index + 1}",
            )
    if len(steps) not in {completed, completed + 1}:
        raise V4_5PotentialFlowArtifactError("trajectory accepted/attempted step relation changed")

    # The terminal state has no stored step geometry.  A deep replay supplies it;
    # otherwise value/error checks remain independent while the gradient is retained.
    for index, potential in enumerate(state_potential):
        j_f: NDArray[np.float64] | None = None
        if index < len(steps):
            j_f = _matrix(steps[index]["j_q_to_x"], "state J_f")
        elif live_snapshots[index] is not None:
            j_f = np.asarray(live_snapshots[index].j_q_to_x, dtype=np.float64)
        _potential_replay(
            potential,
            potential_id=potential_id,
            q=state_q[index],
            x=state_x[index],
            q_goal=q_goal,
            x_goal=x_goal,
            length_scale=length_scale,
            success_tolerance=success_tolerance,
            j_q_to_x=j_f,
        )

    metrics = _mapping(summary.get("metrics"), "trajectory metrics")
    _exact_fields(metrics, _METRIC_FIELDS, "trajectory metrics")
    if not states:
        expected_metrics = _empty_start_metrics(spec)
    else:
        values = [float(item["value"]) for item in state_potential]
        increases = [right - left for left, right in zip(values, values[1:]) if right > left]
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
            "initial_coordinate_command_jump": coordinate_deltas[0] if coordinate_deltas else None,
            "max_coordinate_command_delta": max(coordinate_deltas, default=None),
            "initial_actuator_command_jump": actuator_deltas[0] if actuator_deltas else None,
            "max_actuator_command_delta": max(actuator_deltas, default=None),
            "potential_increase_count": len(increases),
            "max_potential_increase": max(increases, default=0.0),
            "max_coordinate_realization_residual": max(residuals),
        }
    for key, expected in expected_metrics.items():
        if key == "potential_increase_count":
            if type(metrics.get(key)) is not int or metrics[key] != expected:
                raise V4_5PotentialFlowArtifactError(f"trajectory metric {key} mismatch")
        else:
            _metric_close(metrics, key, expected if isinstance(expected, float) else None)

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
            raise V4_5PotentialFlowArtifactError("empty start has an accepted event state")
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
                raise V4_5PotentialFlowArtifactError("stall/timeout classification mismatch")
        if code == "inverse_unavailable" and steps:
            last_policy = _mapping(steps[-1]["policy"], "terminal policy")
            if event.get("time_bracket") is None and last_policy.get("available") is not False:
                raise V4_5PotentialFlowArtifactError("fake inverse-unavailable outcome")
            status = last_policy.get("status")
            if status in {"covariance_unavailable", "unsupported_covariance_shape"} and event.get(
                "policy_status"
            ) != status:
                raise V4_5PotentialFlowArtifactError("inverse failure status was hidden")
    if code in {"domain_boundary_exit", "inverse_unavailable"} and event.get(
        "time_bracket"
    ) is not None:
        _close(event["time_bracket"], [final_t, final_t + dt], "terminal time bracket")
        candidate = None
        if steps and _mapping(steps[-1]["policy"], "terminal policy").get(
            "commanded_coordinate_rate"
        ) is not None:
            command = _vector(
                steps[-1]["policy"]["commanded_coordinate_rate"],
                "terminal attempted command",
            )
            current = final_q if expected_coordinate == "q" else final_u
            candidate = current + dt * command
        if candidate is not None:
            attempted = event.get("attempted_q") if expected_coordinate == "q" else event.get("attempted_u")
            if attempted is not None:
                _close(attempted, candidate, "terminal attempted coordinate")
    return {
        "run_id": spec["run_id"],
        "case_id": spec["case_id"],
        "mechanism_id": spec["mechanism_id"],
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
        return POTENTIAL_FLOW_SMOKE_ROOT.as_posix()
    if scope == "study":
        return POTENTIAL_FLOW_STUDY_ROOT.as_posix()
    raise V4_5PotentialFlowArtifactError("potential-flow scope is invalid")


def _data_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    cases = flow_case_ids(config, scope)
    mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    result = {
        f"field::{case_id}": f"cases/{case_id}/fields.jsonl.gz"
        for case_id in cases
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
    return result


def _view_shards(config: Mapping[str, Any], *, scope: str) -> dict[str, str]:
    result = {
        "view::asset::css": "views/assets/potential_flow.css",
        "view::asset::js": "views/assets/potential_flow.js",
        "view::index": "views/index.html",
    }
    for case_id in flow_case_ids(config, scope):
        result[f"view::case::{case_id}::payload"] = (
            f"views/cases/{case_id}/payload.json"
        )
        result[f"view::case::{case_id}::html"] = (
            f"views/cases/{case_id}/index.html"
        )
    return result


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
            "metadata::readme": "README.md",
            "metadata::selection": "selection.json",
            "metadata::source": "source_lock.json",
            "metadata::task_bank": "task_bank.json",
            "metadata::validation": "validation.json",
        }
    )
    if scope == "study":
        shards[_REFINEMENT_SHARD_ID] = "refinement.json"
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
                if (
                    len(line) > MAX_POTENTIAL_FLOW_JSONL_RECORD_BYTES
                    or not line.endswith(b"\n")
                ):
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
    content = _read_bounded(
        path, max_bytes=ceiling, label=f"package member {relative}"
    )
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
        _file_record(root / relative, relative=relative)
        for relative in sorted(actual)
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
    if ledger.get("package_status") != "incomplete" or ledger.get(
        "pending_shard"
    ) is not None:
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
    for raw in completed:
        row = _mapping(raw, "completed shard")
        _exact_fields(row, {"shard_id", "path", "sha256"}, "completed shard")
        shard_id = row.get("shard_id")
        if not isinstance(shard_id, str) or shard_id not in expected_ids or shard_id in seen:
            raise V4_5PotentialFlowArtifactError("completed shard identity is invalid")
        relative = shards[shard_id]
        retained = _file_record(root / relative, relative=relative)
        if row.get("path") != relative or row.get("sha256") != retained["sha256"]:
            raise V4_5PotentialFlowArtifactError("completed shard digest mismatch")
        seen.add(shard_id)
    if seen != expected_ids:
        raise V4_5PotentialFlowArtifactError("resume journal is incomplete")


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
    if (
        not isinstance(raw, Sequence)
        or isinstance(raw, (str, bytes))
        or len(raw) != 2
    ):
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


def _aggregate(
    *,
    scope: str,
    field_rows: Sequence[Mapping[str, Any]],
    summaries: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    field_ids = [str(row["field_id"]) for row in field_rows]
    if len(set(field_ids)) != len(field_ids):
        raise V4_5PotentialFlowArtifactError("duplicate field IDs in package")
    run_ids = [str(row["run_id"]) for row in summaries]
    if len(set(run_ids)) != len(run_ids):
        raise V4_5PotentialFlowArtifactError("duplicate run IDs in package")
    field_statuses = Counter(str(row["status"]) for row in field_rows)
    terminal_codes = Counter(str(row["terminal_code"]) for row in summaries)
    run_kinds = Counter(str(row["run_kind"]) for row in summaries)
    return {
        "schema_version": POTENTIAL_FLOW_AGGREGATE_SCHEMA,
        "scope": scope,
        "n_field_rows": len(field_rows),
        "field_status_counts": dict(sorted(field_statuses.items())),
        "n_trajectory_attempts": len(summaries),
        "n_primary_trajectory_attempts": run_kinds["primary"],
        "n_retained_refinement_attempts": run_kinds["retained_refinement"],
        "terminal_code_counts": dict(sorted(terminal_codes.items())),
        "n_non_success_terminal_outcomes": (
            len(summaries) - terminal_codes.get("success", 0)
        ),
        "retained_state_records": sum(
            int(item["retained_state_records"]) for item in summaries
        ),
        "retained_step_records": sum(
            int(item["retained_step_records"]) for item in summaries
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
) -> dict[str, Any]:
    """Strictly rebuild an aggregate from raw verified rows."""
    expected = _aggregate(scope=scope, field_rows=field_rows, summaries=summaries)
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("potential-flow aggregate mismatch")
    return expected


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


def _refinement_report(
    *,
    config: Mapping[str, Any],
    contract: Mapping[str, Any],
    summaries: Sequence[Mapping[str, Any]],
    calibration_inventory: Sequence[Mapping[str, str]],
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
            raise V4_5PotentialFlowArtifactError("refinement timestep bank is incomplete")
        coarse, half, fine = (by_dt[dt] for dt in expected_dt)
        if not (
            _refinement_contract(coarse)
            == _refinement_contract(half)
            == _refinement_contract(fine)
        ):
            raise V4_5PotentialFlowArtifactError("refinement scientific contract changed")
        spec = _mapping(coarse["spec"], "coarse refinement spec")
        length_scale = _finite_float(spec["length_scale"], "refinement length scale")
        q_coarse = _norm_difference(coarse["final_q"], half["final_q"], "Q coarse-half")
        q_fine = _norm_difference(half["final_q"], fine["final_q"], "Q half-fine")
        x_coarse = _norm_difference(coarse["final_x"], half["final_x"], "X coarse-half") / length_scale
        x_fine = _norm_difference(half["final_x"], fine["final_x"], "X half-fine") / length_scale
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
                "q_successive_error_ratio": None if q_fine <= floor else q_coarse / q_fine,
                "x_successive_error_ratio": None if x_fine <= floor else x_coarse / x_fine,
                "terminal_time_coarse_half": abs(float(coarse["final_t"]) - float(half["final_t"])),
                "terminal_time_half_quarter": abs(float(half["final_t"]) - float(fine["final_t"])),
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
) -> dict[str, Any]:
    expected = _refinement_report(
        config=config,
        contract=contract,
        summaries=summaries,
        calibration_inventory=calibration_inventory,
    )
    if strict_json(stored) != strict_json(expected):
        raise V4_5PotentialFlowArtifactError("potential-flow refinement mismatch")
    return expected
