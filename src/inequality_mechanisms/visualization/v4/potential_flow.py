"""Stored-record-only V4.5 potential-flow views and offline inspector.

Browser code selects precomputed packets. Scientific fields, comparisons,
scales, and display-coordinate transforms are constructed in Python from
canonical artifact records.
"""

from __future__ import annotations

import hashlib
import html
import math
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import (
    POLICY_IDS,
    POTENTIAL_IDS,
    flow_case_ids,
)

CASE_VIEW_SCHEMA = "v4.5.potential_flow.case_view.v1"
CASE_FIELD_PAYLOAD_SCHEMA = "v4.5.potential_flow.case_field_payload.v1"
CASE_TRAJECTORY_PAYLOAD_SCHEMA = "v4.5.potential_flow.case_trajectory_payload.v1"
CASE_INSPECTOR_PAYLOAD_SCHEMA = "v4.5.potential_flow.case_inspector_payload.v1"
FIELD_VIEW_SCHEMA = "v4.5.potential_flow.field_view.v1"
STATUS_VIEW_SCHEMA = "v4.5.potential_flow.status_view.v1"
TRAJECTORY_VIEW_SCHEMA = "v4.5.potential_flow.trajectory_view.v1"
COORDINATE_VIEW_SCHEMA = "v4.5.potential_flow.coordinate_control_view.v1"
REFINEMENT_VIEW_SCHEMA = "v4.5.potential_flow.refinement_view.v1"
INSPECTOR_SCHEMA = "v4.5.potential_flow.inspector.v1"
PROJECTION_PROFILE = "stored_records_bounded_projection_v1"

MAX_CASE_PAYLOAD_BYTES = 4_250_000
MAX_FIELD_ROWS_PER_CASE = 2_000
MAX_TRAJECTORY_RUNS_PER_CASE = 600
MAX_TRAJECTORY_POINTS = 49
ARROW_FRACTION = 0.08

_FIELD_RECORD_COLUMNS = (
    "canonical_record_sha256",
    "case_id",
    "sample_id",
    "goal_id",
    "grid_index",
    "target_grid_index",
    "mechanism_id",
    "potential_id",
    "policy_id",
    "status",
    "failure_code",
    "failure_message",
    "u",
    "q",
    "x",
    "q_goal",
    "x_goal",
    "source_identity_sha256",
    "source_revision",
    "potential",
    "policy",
    "geometry",
)
_FIELD_CELL_COLUMNS = (
    "field_id",
    "mechanism_id",
    "position",
    "true_scale_display_delta",
    "direction_only_display_delta",
    "direction_status",
)
_DISPLAY_STATE_COLUMNS = ("index", "t", "u", "q", "x")
_COMMAND_SAMPLE_COLUMNS = ("index", "policy", "rank_reports")
_TRAJECTORY_RECORD_COLUMNS = (
    "canonical_summary_sha256",
    "canonical_flattened_records_sha256",
    "case_id",
    "mechanism_id",
    "potential_id",
    "policy_id",
    "run_kind",
    "dt",
    "start_id",
    "goal_id",
    "start_grid_index",
    "start_u",
    "start_q",
    "start_x",
    "q_goal",
    "x_goal",
    "length_scale",
    "source_identity_sha256",
    "source_revision",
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
    "display_projection",
    "display_state_stride",
    "display_points",
    "command_samples",
    "terminal_event",
)

_TRAJECTORY_RECORD_SCHEMA = "v4.5.potential_flow.trajectory_record.v1"
_MECHANISM_COLORS = {
    "fourbar": "#1f77b4",
    "span_matched_gearbox": "#d62728",
    "identity_on_shared_q": "#2ca02c",
}
_STATUS_COLORS = {
    "available": "#2e8b57",
    "actuator_rate_unavailable": "#d98e04",
    "covariance_unavailable": "#b22222",
    "unsupported_covariance_shape": "#7b3294",
    "snapshot_invalid": "#333333",
    "missing": "#d9d9d9",
}


class PotentialFlowVisualizationError(ValueError):
    """Canonical records or a stored view projection are invalid."""


def _digest(payload: Any) -> str:
    return hashlib.sha256(strict_json(payload, indent=None).encode("utf-8")).hexdigest()


def _compact_policy(policy: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: policy.get(key)
        for key in (
            "policy_id",
            "integration_coordinate",
            "status",
            "available",
            "actuator_rate_status",
            "raw_coordinate_rate",
            "raw_u_dot",
            "q_dot",
            "x_dot",
            "applied_scale",
            "peak_rate_utilization",
            "potential_derivative",
            "predicted_potential_derivative",
            "descent_identity_residual",
        )
    }


def _encode_record_table(
    records: Mapping[str, Mapping[str, Any]],
    *,
    columns: Sequence[str],
    identity_name: str,
) -> dict[str, Any]:
    expected = set(columns) | {identity_name}
    rows: dict[str, list[Any]] = {}
    for identity, record in records.items():
        if set(record) != expected or record.get(identity_name) != identity:
            raise PotentialFlowVisualizationError(
                f"{identity_name} record columns changed"
            )
        rows[identity] = [record[column] for column in columns]
    return {
        "identity_column": identity_name,
        "columns": list(columns),
        "rows": rows,
    }


def _decode_record_table_row(table: Mapping[str, Any], identity: str) -> dict[str, Any]:
    identity_column = table.get("identity_column")
    columns = table.get("columns")
    rows = table.get("rows")
    if (
        not isinstance(identity_column, str)
        or not isinstance(columns, Sequence)
        or isinstance(columns, (str, bytes))
        or not isinstance(rows, Mapping)
    ):
        raise PotentialFlowVisualizationError("stored record table is invalid")
    values = rows.get(identity)
    if (
        not isinstance(values, Sequence)
        or isinstance(values, (str, bytes))
        or len(values) != len(columns)
        or any(not isinstance(column, str) for column in columns)
    ):
        raise PotentialFlowVisualizationError(
            f"stored {identity_column} {identity!r} is missing or invalid"
        )
    return {
        identity_column: identity,
        **dict(zip(columns, values, strict=True)),
    }


def _identity_coverage(
    records: Mapping[str, Mapping[str, Any]], *, digest_key: str
) -> dict[str, Any]:
    identities = [
        [identity, record[digest_key]] for identity, record in records.items()
    ]
    return {
        "count": len(identities),
        "identity_digest_pairs_sha256": _digest(identities),
    }


def _ensure_bounded_chunk(chunk: Mapping[str, Any], *, label: str) -> None:
    size = len(strict_json(chunk, indent=None).encode("utf-8"))
    if size > MAX_CASE_PAYLOAD_BYTES:
        raise PotentialFlowVisualizationError(
            f"{label} exceeds the frozen 4.25 MB chunk ceiling ({size} bytes)"
        )


def _finite_vector(value: Any, *, label: str) -> tuple[float, ...]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise PotentialFlowVisualizationError(f"{label} must be a vector")
    result = tuple(float(item) for item in value)
    if not result or any(not math.isfinite(item) for item in result):
        raise PotentialFlowVisualizationError(f"{label} must be finite/nonempty")
    return result


def _grid(value: Any, *, label: str) -> tuple[int, int]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
    ):
        raise PotentialFlowVisualizationError(f"{label} must be one grid pair")
    return int(value[0]), int(value[1])


def _vector_norm(value: Sequence[float]) -> float:
    return math.sqrt(sum(float(item) ** 2 for item in value))


def _required_float(mapping: Mapping[str, Any], key: str, *, label: str) -> float:
    value = mapping.get(key)
    if value is None:
        raise PotentialFlowVisualizationError(f"{label} is missing")
    result = float(value)
    if not math.isfinite(result):
        raise PotentialFlowVisualizationError(f"{label} must be finite")
    return result


def _required_int(mapping: Mapping[str, Any], key: str, *, label: str) -> int:
    value = mapping.get(key)
    if value is None:
        raise PotentialFlowVisualizationError(f"{label} is missing")
    return int(value)


def _norm_difference(left: Sequence[Any], right: Sequence[Any]) -> float:
    if len(left) != len(right):
        raise PotentialFlowVisualizationError("view vectors changed dimension")
    return math.sqrt(
        sum((float(a) - float(b)) ** 2 for a, b in zip(left, right, strict=True))
    )


def _axis_bounds(points: Sequence[Sequence[float]]) -> dict[str, list[float]]:
    if not points:
        return {"xlim": [-1.0, 1.0], "ylim": [-1.0, 1.0]}
    if any(len(point) != 2 for point in points):
        raise PotentialFlowVisualizationError("planar view points must be 2D")
    xs = [float(point[0]) for point in points]
    ys = [float(point[1]) for point in points]

    def padded(values: Sequence[float]) -> list[float]:
        lo = min(values)
        hi = max(values)
        span = hi - lo
        pad = 0.05 * span if span > 0.0 else max(1e-9, 0.05 * max(1.0, abs(lo)))
        return [lo - pad, hi + pad]

    return {"xlim": padded(xs), "ylim": padded(ys)}


def _compact_field(row: Mapping[str, Any], *, case_id: str) -> dict[str, Any]:
    if row.get("record_kind") != "field" or row.get("case_id") != case_id:
        raise PotentialFlowVisualizationError("foreign or non-field canonical row")
    field_id = row.get("field_id")
    mechanism = row.get("mechanism_id")
    potential_id = row.get("potential_id")
    policy_id = row.get("policy_id")
    spec = row.get("spec")
    if (
        not isinstance(field_id, str)
        or not field_id
        or mechanism not in FROZEN_MECHANISM_IDS
        or potential_id not in POTENTIAL_IDS
        or policy_id not in POLICY_IDS
        or not isinstance(spec, Mapping)
    ):
        raise PotentialFlowVisualizationError("field identity is invalid")
    grid = _grid(spec.get("grid_index"), label="field grid")
    policy = row.get("policy")
    if policy is not None and not isinstance(policy, Mapping):
        raise PotentialFlowVisualizationError("field policy must be an object or null")
    geometry = row.get("geometry")
    if geometry is not None and not isinstance(geometry, Mapping):
        raise PotentialFlowVisualizationError("field geometry is invalid")
    potential = row.get("potential")
    if potential is not None and not isinstance(potential, Mapping):
        raise PotentialFlowVisualizationError("field potential is invalid")
    compact_policy = None if policy is None else _compact_policy(policy)
    compact_potential = None
    if potential is not None:
        compact_potential = {
            key: potential.get(key)
            for key in (
                "potential_id",
                "value",
                "gradient_q",
                "error_norm",
                "normalized_error",
                "normalization_scale",
                "goal_reached",
            )
        }
    source_identity = dict(spec.get("source_identity") or {})
    return {
        "field_id": field_id,
        "canonical_record_sha256": _digest(row),
        "case_id": case_id,
        "sample_id": str(row.get("sample_id")),
        "goal_id": str(spec.get("goal_id")),
        "grid_index": list(grid),
        "target_grid_index": list(
            _grid(spec.get("target_grid_index"), label="field target grid")
        ),
        "mechanism_id": str(mechanism),
        "potential_id": str(potential_id),
        "policy_id": str(policy_id),
        "status": str(row.get("status")),
        "failure_code": row.get("failure_code"),
        "failure_message": row.get("failure_message"),
        "u": list(_finite_vector(spec.get("u"), label="field U")),
        "q": list(_finite_vector(spec.get("q"), label="field Q")),
        "x": list(_finite_vector(spec.get("x"), label="field X")),
        "q_goal": list(_finite_vector(spec.get("q_goal"), label="field Q goal")),
        "x_goal": list(_finite_vector(spec.get("x_goal"), label="field X goal")),
        "source_identity_sha256": _digest(source_identity),
        "source_revision": source_identity.get("source_revision"),
        "potential": compact_potential,
        "policy": compact_policy,
        "geometry": (
            None
            if geometry is None
            else {
                "rank_reports": geometry.get("rank_reports"),
            }
        ),
    }


def _field_coordinate(
    row: Mapping[str, Any], coordinate: str
) -> tuple[tuple[float, float], tuple[float, float] | None]:
    position = _finite_vector(row.get(coordinate), label=f"field {coordinate}")
    if len(position) != 2:
        raise PotentialFlowVisualizationError("field coordinates must be planar")
    policy = row.get("policy")
    if not isinstance(policy, Mapping):
        return (position[0], position[1]), None
    rate_key = {"u": "raw_u_dot", "q": "q_dot", "x": "x_dot"}[coordinate]
    raw = policy.get(rate_key)
    if raw is None:
        return (position[0], position[1]), None
    vector = _finite_vector(raw, label=f"field {coordinate} rate")
    if len(vector) != 2:
        raise PotentialFlowVisualizationError("field rates must be planar")
    return (position[0], position[1]), (vector[0], vector[1])


def _build_field_views(
    fields: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    grouped: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in fields.values():
        grouped[(str(row["potential_id"]), str(row["policy_id"]))].append(row)
    views: dict[str, dict[str, Any]] = {}
    for (potential_id, policy_id), rows in sorted(grouped.items()):
        for coordinate in ("u", "q", "x"):
            prepared = sorted(
                [(_field_coordinate(row, coordinate), row) for row in rows],
                key=lambda item: (
                    tuple(item[1]["grid_index"]),
                    FROZEN_MECHANISM_IDS.index(str(item[1]["mechanism_id"])),
                ),
            )
            positions = [item[0][0] for item in prepared]
            base_axes = _axis_bounds(positions)
            min_span = min(
                base_axes["xlim"][1] - base_axes["xlim"][0],
                base_axes["ylim"][1] - base_axes["ylim"][0],
            )
            max_rate = max(
                (
                    _vector_norm(item[0][1])
                    for item in prepared
                    if item[0][1] is not None
                ),
                default=0.0,
            )
            conversion = (
                0.0 if max_rate == 0.0 else ARROW_FRACTION * min_span / max_rate
            )
            direction_length = ARROW_FRACTION * min_span
            cells: list[list[Any]] = []
            endpoints: list[Sequence[float]] = list(positions)
            for (position, vector), row in prepared:
                magnitude = None if vector is None else _vector_norm(vector)
                true_delta = (
                    None
                    if vector is None
                    else [conversion * vector[0], conversion * vector[1]]
                )
                direction_delta = None
                direction_status = "unavailable"
                if vector is not None:
                    if magnitude == 0.0:
                        direction_delta = [0.0, 0.0]
                        direction_status = "zero_vector"
                    else:
                        assert magnitude is not None
                        direction_delta = [
                            direction_length * vector[0] / magnitude,
                            direction_length * vector[1] / magnitude,
                        ]
                        direction_status = "defined"
                if true_delta is not None:
                    endpoints.append(
                        [position[0] + true_delta[0], position[1] + true_delta[1]]
                    )
                cells.append(
                    [
                        row["field_id"],
                        row["mechanism_id"],
                        list(position),
                        true_delta,
                        direction_delta,
                        direction_status,
                    ]
                )
            view_id = f"{potential_id}|{policy_id}|{coordinate}"
            views[view_id] = {
                "schema_version": FIELD_VIEW_SCHEMA,
                "view_id": view_id,
                "potential_id": potential_id,
                "policy_id": policy_id,
                "coordinate": coordinate.upper(),
                "axes": _axis_bounds(endpoints),
                "true_scale": {
                    "label": "true-scale raw field; one shared arrow conversion",
                    "arrow_conversion_plot_units_per_rate_unit": conversion,
                    "shared_across_mechanisms": list(FROZEN_MECHANISM_IDS),
                    "max_raw_magnitude": max_rate,
                },
                "direction_only": {
                    "label": (
                        "direction-only; each nonzero vector normalized separately; "
                        "arrow length does not encode magnitude"
                    ),
                    "fixed_display_length": direction_length,
                },
                "cell_columns": list(_FIELD_CELL_COLUMNS),
                "cells": cells,
            }
    return views


def _build_status_views(
    fields: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    grouped: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for row in fields.values():
        grouped[(str(row["potential_id"]), str(row["policy_id"]))].append(row)
    views: dict[str, dict[str, Any]] = {}
    for (potential_id, policy_id), rows in sorted(grouped.items()):
        axis_i = sorted({int(row["grid_index"][0]) for row in rows})
        axis_j = sorted({int(row["grid_index"][1]) for row in rows})
        i_index = {value: index for index, value in enumerate(axis_i)}
        j_index = {value: index for index, value in enumerate(axis_j)}
        matrices: dict[str, list[list[str]]] = {}
        field_ids: dict[str, list[list[str | None]]] = {}
        for mechanism in FROZEN_MECHANISM_IDS:
            matrix = [["missing" for _i in axis_i] for _j in axis_j]
            ids: list[list[str | None]] = [[None for _i in axis_i] for _j in axis_j]
            for row in rows:
                if row["mechanism_id"] != mechanism:
                    continue
                i, j = (int(value) for value in row["grid_index"])
                row_j = j_index[j]
                column_i = i_index[i]
                if ids[row_j][column_i] is not None:
                    raise PotentialFlowVisualizationError(
                        "duplicate field status grid identity"
                    )
                matrix[row_j][column_i] = str(row["status"])
                ids[row_j][column_i] = str(row["field_id"])
            matrices[mechanism] = matrix
            field_ids[mechanism] = ids
        view_id = f"{potential_id}|{policy_id}"
        views[view_id] = {
            "schema_version": STATUS_VIEW_SCHEMA,
            "view_id": view_id,
            "potential_id": potential_id,
            "policy_id": policy_id,
            "axis_i_x": axis_i,
            "axis_j_y": axis_j,
            "orientation": (
                "grid_index [i,j] maps to x=i,y=j; matrix[row_j][column_i]"
            ),
            "status_matrix_by_mechanism": matrices,
            "field_id_matrix_by_mechanism": field_ids,
        }
    return views


@dataclass(slots=True)
class _TrajectoryAccumulator:
    run_id: str
    case_id: str
    mechanism_id: str
    potential_id: str
    policy_id: str
    run_kind: str
    dt: float
    summary: dict[str, Any]
    expected_states: int
    expected_steps: int
    stride: int
    retain_sampled_path: bool
    digest: Any = field(default_factory=hashlib.sha256)
    observed_states: int = 0
    observed_steps: int = 0
    observed_events: int = 0
    points: list[list[Any]] = field(default_factory=list)
    command_samples: list[list[Any]] = field(default_factory=list)
    terminal_event: dict[str, Any] | None = None

    def update_digest(self, record: Mapping[str, Any]) -> None:
        self.digest.update(strict_json(record, indent=None).encode("utf-8"))
        self.digest.update(b"\n")


def _summary_projection(
    envelope: Mapping[str, Any], payload: Mapping[str, Any]
) -> dict[str, Any]:
    spec = payload.get("spec")
    metrics = payload.get("metrics")
    if not isinstance(spec, Mapping) or not isinstance(metrics, Mapping):
        raise PotentialFlowVisualizationError("trajectory summary is incomplete")
    source = spec.get("source_identity")
    if not isinstance(source, Mapping):
        raise PotentialFlowVisualizationError("trajectory source identity is missing")
    return {
        "run_id": str(envelope["run_id"]),
        "canonical_summary_sha256": _digest(payload),
        "case_id": str(envelope["case_id"]),
        "mechanism_id": str(envelope["mechanism_id"]),
        "potential_id": str(envelope["potential_id"]),
        "policy_id": str(envelope["policy_id"]),
        "run_kind": str(envelope["run_kind"]),
        "dt": float(envelope["dt"]),
        "start_id": str(payload.get("start_id")),
        "goal_id": str(payload.get("goal_id")),
        "start_grid_index": list(
            _grid(source.get("sample_grid_index"), label="trajectory start grid")
        ),
        "start_u": list(_finite_vector(spec.get("start_u"), label="trajectory U")),
        "start_q": list(_finite_vector(spec.get("start_q"), label="trajectory Q")),
        "start_x": list(_finite_vector(spec.get("start_x"), label="trajectory X")),
        "q_goal": list(_finite_vector(spec.get("q_goal"), label="trajectory Q goal")),
        "x_goal": list(_finite_vector(spec.get("x_goal"), label="trajectory X goal")),
        "length_scale": _required_float(
            spec, "length_scale", label="trajectory length scale"
        ),
        "source_identity_sha256": _digest(source),
        "source_revision": source.get("source_revision"),
        "integration_coordinate": str(payload.get("integration_coordinate")),
        "terminal_code": str(payload.get("terminal_code")),
        "terminal_message": payload.get("terminal_message"),
        "final_t": _required_float(payload, "final_t", label="final time"),
        "final_u": list(_finite_vector(payload.get("final_u"), label="final U")),
        "final_q": list(_finite_vector(payload.get("final_q"), label="final Q")),
        "final_x": list(_finite_vector(payload.get("final_x"), label="final X")),
        "completed_steps": _required_int(
            payload, "completed_steps", label="completed steps"
        ),
        "attempted_steps": _required_int(
            payload, "attempted_steps", label="attempted steps"
        ),
        "metrics": dict(metrics),
    }


def _new_accumulator(record: Mapping[str, Any]) -> _TrajectoryAccumulator:
    payload = record.get("payload")
    if not isinstance(payload, Mapping):
        raise PotentialFlowVisualizationError("trajectory summary payload is invalid")
    expected_states = int(payload.get("retained_state_records", -1))
    expected_steps = int(payload.get("retained_step_records", -1))
    if expected_states < 0 or expected_steps < 0:
        raise PotentialFlowVisualizationError("trajectory record counts are invalid")
    stride = max(
        1,
        math.ceil(max(0, expected_states - 1) / max(1, MAX_TRAJECTORY_POINTS - 1)),
    )
    result = _TrajectoryAccumulator(
        run_id=str(record["run_id"]),
        case_id=str(record["case_id"]),
        mechanism_id=str(record["mechanism_id"]),
        potential_id=str(record["potential_id"]),
        policy_id=str(record["policy_id"]),
        run_kind=str(record["run_kind"]),
        dt=float(record["dt"]),
        summary=_summary_projection(record, payload),
        expected_states=expected_states,
        expected_steps=expected_steps,
        stride=stride,
        retain_sampled_path=str(record["run_kind"]) != "adaptive_refinement",
    )
    result.update_digest(record)
    return result


def _finish_accumulator(current: _TrajectoryAccumulator) -> dict[str, Any]:
    if (
        current.observed_states != current.expected_states
        or current.observed_steps != current.expected_steps
        or current.observed_events != 1
        or current.terminal_event is None
    ):
        raise PotentialFlowVisualizationError(
            f"trajectory {current.run_id} flattened record coverage changed"
        )
    return {
        **current.summary,
        "canonical_flattened_records_sha256": current.digest.hexdigest(),
        "retained_state_records": current.expected_states,
        "retained_step_records": current.expected_steps,
        "display_projection": (
            "sampled_path" if current.retain_sampled_path else "summary_only"
        ),
        "display_state_stride": current.stride,
        "display_points": current.points,
        "command_samples": current.command_samples,
        "terminal_event": current.terminal_event,
    }


def _project_trajectory_records(
    records: Iterable[Mapping[str, Any]], *, case_id: str
) -> dict[str, dict[str, Any]]:
    runs: dict[str, dict[str, Any]] = {}
    current: _TrajectoryAccumulator | None = None
    for record in records:
        if (
            record.get("schema_version") != _TRAJECTORY_RECORD_SCHEMA
            or record.get("case_id") != case_id
        ):
            raise PotentialFlowVisualizationError(
                "foreign or invalid trajectory envelope"
            )
        run_id = record.get("run_id")
        kind = record.get("record_kind")
        payload = record.get("payload")
        if not isinstance(run_id, str) or not isinstance(payload, Mapping):
            raise PotentialFlowVisualizationError("trajectory envelope is incomplete")
        if kind == "attempt_summary":
            if current is not None:
                if current.run_id in runs:
                    raise PotentialFlowVisualizationError("duplicate trajectory run")
                runs[current.run_id] = _finish_accumulator(current)
            if run_id in runs:
                raise PotentialFlowVisualizationError("duplicate trajectory run")
            current = _new_accumulator(record)
            continue
        if current is None or current.run_id != run_id:
            raise PotentialFlowVisualizationError(
                "trajectory child record is not adjacent to its summary"
            )
        current.update_digest(record)
        if kind == "state":
            index = int(payload.get("index", -1))
            current.observed_states += 1
            retain = (
                index == 0
                or index == current.expected_states - 1
                or index % current.stride == 0
            )
            if retain and current.retain_sampled_path:
                current.points.append(
                    [
                        index,
                        _required_float(payload, "t", label="state time"),
                        list(_finite_vector(payload.get("u"), label="state U")),
                        list(_finite_vector(payload.get("q"), label="state Q")),
                        list(_finite_vector(payload.get("x"), label="state X")),
                    ]
                )
        elif kind == "step":
            index = int(payload.get("index", -1))
            current.observed_steps += 1
            if current.retain_sampled_path and (
                index == 0 or index == current.expected_steps - 1
            ):
                policy = payload.get("policy")
                ranks = payload.get("rank_reports")
                if not isinstance(policy, Mapping) or not isinstance(ranks, Mapping):
                    raise PotentialFlowVisualizationError("trajectory step is invalid")
                current.command_samples.append(
                    [index, _compact_policy(policy), dict(ranks)]
                )
        elif kind == "terminal_event":
            current.observed_events += 1
            current.terminal_event = dict(payload)
        else:
            raise PotentialFlowVisualizationError(
                f"unknown trajectory record kind {kind!r}"
            )
    if current is not None:
        if current.run_id in runs:
            raise PotentialFlowVisualizationError("duplicate trajectory run")
        runs[current.run_id] = _finish_accumulator(current)
    if len(runs) > MAX_TRAJECTORY_RUNS_PER_CASE:
        raise PotentialFlowVisualizationError("case trajectory projection is unbounded")
    return runs


def _trajectory_group_key(run: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        run["start_id"],
        run["goal_id"],
        run["potential_id"],
        run["policy_id"],
        run["run_kind"],
        float(run["dt"]),
    )


def _build_trajectory_views(
    runs: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    grouped: dict[tuple[Any, ...], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    for run in runs.values():
        if run["display_projection"] != "sampled_path":
            continue
        mechanism = str(run["mechanism_id"])
        key = _trajectory_group_key(run)
        if mechanism in grouped[key]:
            raise PotentialFlowVisualizationError("duplicate trajectory arm in view")
        grouped[key][mechanism] = run
    views: dict[str, dict[str, Any]] = {}
    for key, arms in sorted(grouped.items(), key=lambda item: str(item[0])):
        if set(arms) != set(FROZEN_MECHANISM_IDS):
            raise PotentialFlowVisualizationError(
                f"incomplete three-arm trajectory view for {key}"
            )
        axes: dict[str, dict[str, list[float]]] = {}
        traces: dict[str, dict[str, Any]] = {}
        coordinate_index = {"u": 2, "q": 3, "x": 4}
        for coordinate in ("u", "q", "x"):
            points = [
                point[coordinate_index[coordinate]]
                for run in arms.values()
                for point in run["display_points"]
            ]
            axes[coordinate.upper()] = _axis_bounds(points)
        for mechanism in FROZEN_MECHANISM_IDS:
            run = arms[mechanism]
            traces[mechanism] = {
                "run_id": run["run_id"],
                "terminal_code": run["terminal_code"],
                "dt": run["dt"],
                "retained_state_records": run["retained_state_records"],
                "display_state_stride": run["display_state_stride"],
            }
        view_id = "|".join(str(item) for item in key)
        views[view_id] = {
            "schema_version": TRAJECTORY_VIEW_SCHEMA,
            "view_id": view_id,
            "start_id": key[0],
            "goal_id": key[1],
            "potential_id": key[2],
            "policy_id": key[3],
            "run_kind": key[4],
            "dt": key[5],
            "common_axes": axes,
            "axes_shared_across_mechanisms": list(FROZEN_MECHANISM_IDS),
            "traces": traces,
        }
    return views


def _coordinate_group_key(run: Mapping[str, Any]) -> tuple[Any, ...]:
    return (
        run["start_id"],
        run["goal_id"],
        run["mechanism_id"],
        run["potential_id"],
        run["run_kind"],
        float(run["dt"]),
    )


def _build_coordinate_views(
    runs: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    policies: dict[tuple[Any, ...], dict[str, Mapping[str, Any]]] = defaultdict(dict)
    for run in runs.values():
        policy = str(run["policy_id"])
        if policy not in ("q_euclidean", "u_covariant_q_control"):
            continue
        key = _coordinate_group_key(run)
        if policy in policies[key]:
            raise PotentialFlowVisualizationError(
                "duplicate coordinate-control view row"
            )
        policies[key][policy] = run
    rows: list[dict[str, Any]] = []
    for key, pair in sorted(policies.items(), key=lambda item: str(item[0])):
        if set(pair) != {"q_euclidean", "u_covariant_q_control"}:
            raise PotentialFlowVisualizationError(
                f"incomplete coordinate-control view for {key}"
            )
        baseline = pair["q_euclidean"]
        covariant = pair["u_covariant_q_control"]
        length_scale = float(baseline["length_scale"])
        rows.append(
            {
                "schema_version": COORDINATE_VIEW_SCHEMA,
                "start_id": key[0],
                "goal_id": key[1],
                "mechanism_id": key[2],
                "potential_id": key[3],
                "run_kind": key[4],
                "dt": key[5],
                "q_run_id": baseline["run_id"],
                "covariant_run_id": covariant["run_id"],
                "terminal_codes": [
                    baseline["terminal_code"],
                    covariant["terminal_code"],
                ],
                "endpoint_q_discrepancy": _norm_difference(
                    baseline["final_q"], covariant["final_q"]
                ),
                "endpoint_x_over_L_discrepancy": (
                    _norm_difference(baseline["final_x"], covariant["final_x"])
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
    return rows


def _build_refinement_view(
    records: Iterable[Mapping[str, Any]], *, case_id: str
) -> dict[str, Any]:
    selected: list[dict[str, Any]] = []
    seen: set[tuple[str, ...]] = set()
    for record in records:
        if record.get("case_id") != case_id:
            continue
        key = tuple(
            str(record.get(name))
            for name in (
                "case_id",
                "mechanism_id",
                "start_id",
                "potential_id",
                "policy_id",
                "schema_version",
            )
        )
        if key in seen:
            raise PotentialFlowVisualizationError("duplicate refinement view row")
        seen.add(key)
        selected.append(
            {
                **dict(record),
                "canonical_record_sha256": _digest(record),
            }
        )
    return {
        "schema_version": REFINEMENT_VIEW_SCHEMA,
        "case_id": case_id,
        "records": sorted(
            selected,
            key=lambda row: (
                str(row.get("mechanism_id")),
                str(row.get("start_id")),
                str(row.get("potential_id")),
                str(row.get("policy_id")),
                str(row.get("schema_version")),
            ),
        ),
    }


def _selection_id(grid: Sequence[int], potential_id: str, policy_id: str) -> str:
    return f"{int(grid[0])},{int(grid[1])}|{potential_id}|{policy_id}"


def _build_inspector(
    fields: Mapping[str, Mapping[str, Any]],
    runs: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    grouped_fields: dict[tuple[Any, ...], dict[str, str]] = defaultdict(dict)
    for field_id, row in fields.items():
        key = (
            tuple(row["grid_index"]),
            row["potential_id"],
            row["policy_id"],
        )
        mechanism = str(row["mechanism_id"])
        if mechanism in grouped_fields[key]:
            raise PotentialFlowVisualizationError("duplicate inspector field arm")
        grouped_fields[key][mechanism] = field_id
    grouped_runs: dict[tuple[Any, ...], dict[str, list[str]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for run_id, run in runs.items():
        key = (
            tuple(run["start_grid_index"]),
            run["potential_id"],
            run["policy_id"],
        )
        grouped_runs[key][str(run["mechanism_id"])].append(run_id)

    selections: dict[str, dict[str, Any]] = {}
    used_fields: set[str] = set()
    used_runs: set[str] = set()
    for key, arms in sorted(grouped_fields.items(), key=lambda item: str(item[0])):
        if set(arms) != set(FROZEN_MECHANISM_IDS):
            raise PotentialFlowVisualizationError(
                f"incomplete three-arm inspector field selection for {key}"
            )
        grid, potential_id, policy_id = key
        selection_id = _selection_id(grid, str(potential_id), str(policy_id))
        trajectory_ids = {
            mechanism: sorted(grouped_runs.get(key, {}).get(mechanism, []))
            for mechanism in FROZEN_MECHANISM_IDS
        }
        used_fields.update(arms.values())
        used_runs.update(
            run_id for values in trajectory_ids.values() for run_id in values
        )
        selections[selection_id] = {
            "selection_id": selection_id,
            "grid_index": list(grid),
            "potential_id": potential_id,
            "policy_id": policy_id,
            "field_ids_by_mechanism": {
                mechanism: arms[mechanism] for mechanism in FROZEN_MECHANISM_IDS
            },
            "trajectory_run_ids_by_mechanism": trajectory_ids,
        }
    if used_fields != set(fields):
        raise PotentialFlowVisualizationError("inspector field coverage changed")
    if used_runs != set(runs):
        raise PotentialFlowVisualizationError("inspector trajectory coverage changed")
    return {
        "schema_version": INSPECTOR_SCHEMA,
        "selection_profile": "stored_id_dereference_only",
        "mechanism_ids": list(FROZEN_MECHANISM_IDS),
        "selection_ids": list(selections),
        "default_selection_id": next(iter(selections), None),
        "selections": selections,
    }


def build_case_view_payload(
    case_id: str,
    field_rows: Iterable[Mapping[str, Any]],
    trajectory_records: Iterable[Mapping[str, Any]],
    *,
    refinement_records: Iterable[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build three independently bounded chunks from one-pass canonical streams."""
    fields: dict[str, dict[str, Any]] = {}
    for raw in field_rows:
        compact = _compact_field(raw, case_id=case_id)
        field_id = str(compact["field_id"])
        if field_id in fields:
            raise PotentialFlowVisualizationError("duplicate canonical field_id")
        fields[field_id] = compact
        if len(fields) > MAX_FIELD_ROWS_PER_CASE:
            raise PotentialFlowVisualizationError("case field projection is unbounded")
    if not fields:
        raise PotentialFlowVisualizationError("case view has no canonical fields")
    fields = dict(sorted(fields.items()))
    runs = dict(
        sorted(_project_trajectory_records(trajectory_records, case_id=case_id).items())
    )
    field_views = _build_field_views(fields)
    status_views = _build_status_views(fields)
    trajectory_views = _build_trajectory_views(runs)
    coordinate_views = _build_coordinate_views(runs)
    refinement_view = _build_refinement_view(refinement_records, case_id=case_id)
    inspector = _build_inspector(fields, runs)
    field_coverage = _identity_coverage(fields, digest_key="canonical_record_sha256")
    run_coverage = _identity_coverage(
        runs, digest_key="canonical_flattened_records_sha256"
    )
    field_payload: dict[str, Any] = {
        "schema_version": CASE_FIELD_PAYLOAD_SCHEMA,
        "projection_profile": PROJECTION_PROFILE,
        "case_id": case_id,
        "source_coverage": field_coverage,
        "records": _encode_record_table(
            fields,
            columns=_FIELD_RECORD_COLUMNS,
            identity_name="field_id",
        ),
        "views": {
            "vector_fields": field_views,
            "status_maps": status_views,
        },
    }
    refinement_hashes = [
        row["canonical_record_sha256"] for row in refinement_view["records"]
    ]
    trajectory_payload: dict[str, Any] = {
        "schema_version": CASE_TRAJECTORY_PAYLOAD_SCHEMA,
        "projection_profile": PROJECTION_PROFILE,
        "case_id": case_id,
        "source_coverage": {
            **run_coverage,
            "refinement_count": len(refinement_hashes),
            "refinement_records_sha256": _digest(refinement_hashes),
        },
        "records": {
            **_encode_record_table(
                runs,
                columns=_TRAJECTORY_RECORD_COLUMNS,
                identity_name="run_id",
            ),
            "display_state_columns": list(_DISPLAY_STATE_COLUMNS),
            "command_sample_columns": list(_COMMAND_SAMPLE_COLUMNS),
        },
        "views": {
            "trajectories": trajectory_views,
            "coordinate_controls": coordinate_views,
            "refinement": refinement_view,
        },
    }
    inspector_payload: dict[str, Any] = {
        "schema_version": CASE_INSPECTOR_PAYLOAD_SCHEMA,
        "projection_profile": PROJECTION_PROFILE,
        "case_id": case_id,
        "source_coverage": {
            "field_count": len(fields),
            "field_ids_sha256": _digest(list(fields)),
            "run_count": len(runs),
            "run_ids_sha256": _digest(list(runs)),
        },
        "inspector": inspector,
    }
    return assemble_case_view_payload(
        case_id,
        field_payload=field_payload,
        trajectory_payload=trajectory_payload,
        inspector_payload=inspector_payload,
    )


def assemble_case_view_payload(
    case_id: str,
    *,
    field_payload: Mapping[str, Any],
    trajectory_payload: Mapping[str, Any],
    inspector_payload: Mapping[str, Any],
) -> dict[str, Any]:
    """Bind independently stored chunks into one non-serialized verifier bundle."""
    chunks = {
        "fields": dict(field_payload),
        "trajectories": dict(trajectory_payload),
        "inspector": dict(inspector_payload),
    }
    expected_schemas = {
        "fields": CASE_FIELD_PAYLOAD_SCHEMA,
        "trajectories": CASE_TRAJECTORY_PAYLOAD_SCHEMA,
        "inspector": CASE_INSPECTOR_PAYLOAD_SCHEMA,
    }
    for name, chunk in chunks.items():
        if (
            chunk.get("schema_version") != expected_schemas[name]
            or chunk.get("case_id") != case_id
            or chunk.get("projection_profile") != PROJECTION_PROFILE
        ):
            raise PotentialFlowVisualizationError(f"{name} view chunk identity changed")
        _ensure_bounded_chunk(chunk, label=f"case {case_id} {name} chunk")
    field_source = chunks["fields"].get("source_coverage")
    run_source = chunks["trajectories"].get("source_coverage")
    inspector_source = chunks["inspector"].get("source_coverage")
    if (
        not isinstance(field_source, Mapping)
        or not isinstance(run_source, Mapping)
        or not isinstance(inspector_source, Mapping)
    ):
        raise PotentialFlowVisualizationError("view source coverage is missing")
    catalog = {
        "schema_version": CASE_VIEW_SCHEMA,
        "projection_profile": PROJECTION_PROFILE,
        "case_id": case_id,
        "display_contract": {
            "scientific_values_computed_in_browser": False,
            "browser_behavior": "select stored packets by stable IDs only",
            "grid_mapping": "grid_index [i,j] maps to x=i,y=j",
            "true_scale": "one arrow conversion per potential/policy/coordinate",
            "direction_only": "separate per-vector normalized view",
            "trajectory_axes": "shared across all three mechanisms per task",
            "max_trajectory_points_per_run": MAX_TRAJECTORY_POINTS,
            "adaptive_trajectory_projection": (
                "all summaries/failures/digests/inspector IDs retained; "
                "sampled paths omitted deterministically"
            ),
        },
        "chunk_paths": {
            "fields": "fields.json",
            "trajectories": "trajectories.json",
            "inspector": "inspector.json",
        },
        "chunk_sha256": {name: _digest(chunk) for name, chunk in chunks.items()},
        "source_coverage": {
            "fields": dict(field_source),
            "trajectories": dict(run_source),
            "inspector": dict(inspector_source),
        },
    }
    return {
        "schema_version": CASE_VIEW_SCHEMA,
        "case_id": case_id,
        "catalog": catalog,
        "chunks": chunks,
    }


def verify_potential_flow_view_payload(
    payload: Mapping[str, Any],
    *,
    canonical_fields_by_id: Mapping[str, Mapping[str, Any]],
    canonical_runs_by_id: Mapping[str, Sequence[Mapping[str, Any]]],
    canonical_refinements: Sequence[Mapping[str, Any]] = (),
) -> dict[str, int]:
    """Rebuild and strict-compare a view without trusting stored pass flags."""
    case_id = payload.get("case_id")
    if not isinstance(case_id, str) or not case_id:
        raise PotentialFlowVisualizationError("stored case view lacks case_id")
    for field_id, row in canonical_fields_by_id.items():
        if row.get("field_id") != field_id:
            raise PotentialFlowVisualizationError("canonical field map key changed")
    for run_id, records in canonical_runs_by_id.items():
        if not records or any(record.get("run_id") != run_id for record in records):
            raise PotentialFlowVisualizationError("canonical run map key changed")
    flattened = (
        record
        for run_id in sorted(canonical_runs_by_id)
        for record in canonical_runs_by_id[run_id]
    )
    expected = build_case_view_payload(
        case_id,
        (canonical_fields_by_id[key] for key in sorted(canonical_fields_by_id)),
        flattened,
        refinement_records=canonical_refinements,
    )
    if strict_json(payload, indent=None) != strict_json(expected, indent=None):
        raise PotentialFlowVisualizationError(
            "stored potential-flow view differs from canonical projection"
        )
    return {
        "n_fields": len(canonical_fields_by_id),
        "n_runs": len(canonical_runs_by_id),
        "n_inspector_selections": len(
            expected["chunks"]["inspector"]["inspector"]["selections"]
        ),
    }


def _svg_xy(
    point: Sequence[float], axes: Mapping[str, Sequence[float]]
) -> tuple[float, float]:
    xlim = axes["xlim"]
    ylim = axes["ylim"]
    x = 42.0 + 276.0 * (float(point[0]) - float(xlim[0])) / (
        float(xlim[1]) - float(xlim[0])
    )
    y = 318.0 - 276.0 * (float(point[1]) - float(ylim[0])) / (
        float(ylim[1]) - float(ylim[0])
    )
    return x, y


def vector_field_svg(
    view: Mapping[str, Any], *, direction_only: bool = False, show_caption: bool = True
) -> str:
    """Render stored display deltas; never recompute a scientific field."""
    axes = view.get("axes")
    cells = view.get("cells")
    columns = view.get("cell_columns")
    if (
        not isinstance(axes, Mapping)
        or not isinstance(cells, Sequence)
        or columns != list(_FIELD_CELL_COLUMNS)
    ):
        raise PotentialFlowVisualizationError("vector-field view is invalid")
    delta_index = 4 if direction_only else 3
    label = (
        view["direction_only"]["label"]
        if direction_only
        else view["true_scale"]["label"]
    )
    lines: list[str] = []
    for cell in cells:
        if (
            not isinstance(cell, Sequence)
            or isinstance(cell, (str, bytes))
            or len(cell) != len(_FIELD_CELL_COLUMNS)
        ):
            raise PotentialFlowVisualizationError("field view cell is invalid")
        delta = cell[delta_index]
        if delta is None:
            continue
        position = _finite_vector(cell[2], label="display position")
        display_delta = _finite_vector(delta, label="display delta")
        start = _svg_xy(position, axes)
        end = _svg_xy(
            [position[0] + display_delta[0], position[1] + display_delta[1]],
            axes,
        )
        color = _MECHANISM_COLORS[str(cell[1])]
        lines.append(
            f'<line x1="{start[0]:.4f}" y1="{start[1]:.4f}" '
            f'x2="{end[0]:.4f}" y2="{end[1]:.4f}" '
            f'stroke="{color}" stroke-width="1"/>'
        )
    caption = (
        f'<text x="180" y="350" text-anchor="middle">'
        f"{html.escape(str(view['coordinate']))} · {html.escape(str(label))}</text>"
        if show_caption
        else ""
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 360" '
        f'role="img" aria-label="{html.escape(str(label))}">'
        '<rect x="42" y="42" width="276" height="276" fill="white" '
        'stroke="#777"/>' + "".join(lines) + caption + "</svg>"
    )


def trajectory_svg(
    view: Mapping[str, Any],
    *,
    coordinate: str,
    trajectory_records: Mapping[str, Any] | None = None,
) -> str:
    """Render stored, deterministically sampled trajectory points on common axes."""
    name = coordinate.upper()
    common_axes = view.get("common_axes")
    traces = view.get("traces")
    if (
        name not in {"U", "Q", "X"}
        or not isinstance(common_axes, Mapping)
        or not isinstance(traces, Mapping)
        or not isinstance(common_axes.get(name), Mapping)
        or not isinstance(trajectory_records, Mapping)
        or trajectory_records.get("display_state_columns")
        != list(_DISPLAY_STATE_COLUMNS)
    ):
        raise PotentialFlowVisualizationError("trajectory view is invalid")
    axes = common_axes[name]
    point_index = {"u": 2, "q": 3, "x": 4}[coordinate.lower()]
    polylines: list[str] = []
    for mechanism in FROZEN_MECHANISM_IDS:
        trace = traces.get(mechanism)
        if not isinstance(trace, Mapping):
            raise PotentialFlowVisualizationError("trajectory arm is missing")
        run_id = trace.get("run_id")
        if not isinstance(run_id, str):
            raise PotentialFlowVisualizationError("trajectory run ID is missing")
        run = _decode_record_table_row(trajectory_records, run_id)
        display_points = run.get("display_points")
        if not isinstance(display_points, Sequence):
            raise PotentialFlowVisualizationError("trajectory points are invalid")
        projected: list[tuple[float, float]] = []
        for point in display_points:
            if (
                not isinstance(point, Sequence)
                or isinstance(point, (str, bytes))
                or len(point) != len(_DISPLAY_STATE_COLUMNS)
            ):
                raise PotentialFlowVisualizationError(
                    "trajectory display point is invalid"
                )
            projected.append(
                _svg_xy(
                    _finite_vector(point[point_index], label="trajectory point"),
                    axes,
                )
            )
        if not projected:
            continue
        text = " ".join(f"{x:.4f},{y:.4f}" for x, y in projected)
        polylines.append(
            f'<polyline points="{text}" fill="none" '
            f'stroke="{_MECHANISM_COLORS[mechanism]}" stroke-width="1.5"/>'
        )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 360 360" '
        f'role="img" aria-label="common-axis {name} trajectories">'
        '<rect x="42" y="42" width="276" height="276" fill="white" '
        'stroke="#777"/>'
        + "".join(polylines)
        + f'<text x="180" y="350" text-anchor="middle">{name} · common axes</text>'
        "</svg>"
    )


def status_view_svg(view: Mapping[str, Any]) -> str:
    """Render matrix[row_j][column_i] with x=i and y=j."""
    axis_i = view.get("axis_i_x")
    axis_j = view.get("axis_j_y")
    matrices = view.get("status_matrix_by_mechanism")
    if (
        not isinstance(axis_i, Sequence)
        or not isinstance(axis_j, Sequence)
        or not isinstance(matrices, Mapping)
        or not axis_i
        or not axis_j
    ):
        raise PotentialFlowVisualizationError("status view is invalid")
    panel_width = 300.0
    cell_width = 250.0 / len(axis_i)
    cell_height = 250.0 / len(axis_j)
    rectangles: list[str] = []
    for panel, mechanism in enumerate(FROZEN_MECHANISM_IDS):
        matrix = matrices.get(mechanism)
        if not isinstance(matrix, Sequence) or len(matrix) != len(axis_j):
            raise PotentialFlowVisualizationError("status matrix shape changed")
        x_offset = panel * panel_width + 35.0
        for row_j, row in enumerate(matrix):
            if not isinstance(row, Sequence) or len(row) != len(axis_i):
                raise PotentialFlowVisualizationError("status matrix shape changed")
            for column_i, status in enumerate(row):
                x = x_offset + column_i * cell_width
                y = 285.0 - (row_j + 1) * cell_height
                color = _STATUS_COLORS.get(str(status), "#000000")
                rectangles.append(
                    f'<rect x="{x:.4f}" y="{y:.4f}" width="{cell_width:.4f}" '
                    f'height="{cell_height:.4f}" fill="{color}" stroke="white"/>'
                )
        rectangles.append(
            f'<text x="{x_offset + 125:.4f}" y="310" text-anchor="middle">'
            f"{html.escape(mechanism)}</text>"
        )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 330" '
        'role="img" aria-label="status map; grid i is x and grid j is y">'
        + "".join(rectangles)
        + "</svg>"
    )


def _script_json(payload: Any) -> str:
    return (
        strict_json(payload, indent=None)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )


_VIEW_CSS = """
body{font-family:system-ui,sans-serif;margin:1rem;color:#202124;max-width:1200px}
.banner{background:#f7f1e8;border:1px solid #d9c7a3;padding:.7rem}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.8rem}
.grid svg{width:100%;border:1px solid #ddd}.field-grid{grid-template-columns:1fr 1fr}
pre{background:#f5f6f7;padding:.8rem;max-height:38rem;overflow:auto}
select{max-width:100%;padding:.35rem}table{border-collapse:collapse}
th,td{border:1px solid #bbb;padding:.35rem;text-align:left}
@media(max-width:850px){.grid,.field-grid{grid-template-columns:1fr}}
""".strip()

_VIEW_JS = r"""
(function(root){
  "use strict";
  function requireStored(table,id,label){
    const value=table && table[id];
    if(!value) throw new Error("missing stored "+label+" "+id);
    return value;
  }
  function storedRow(table,id,label){
    const values=requireStored(table && table.rows,id,label);
    if(!Array.isArray(table.columns) || !Array.isArray(values) ||
       values.length!==table.columns.length){
      throw new Error("invalid stored "+label+" "+id);
    }
    const record={}; record[table.identity_column]=id;
    for(let index=0;index<table.columns.length;index+=1){
      record[table.columns[index]]=values[index];
    }
    return record;
  }
  function selectStoredPacket(data,selectionId){
    const inspector=data.inspector && data.inspector.inspector;
    const selection=requireStored(
      inspector && inspector.selections,selectionId,"selection");
    const arms={};
    for(const mechanism of inspector.mechanism_ids){
      const fieldId=requireStored(
        selection.field_ids_by_mechanism,mechanism,"field id");
      const field=storedRow(data.fields.records,fieldId,"field");
      const runIds=selection.trajectory_run_ids_by_mechanism[mechanism] || [];
      const trajectories=runIds.map(runId=>
        storedRow(data.trajectories.records,runId,"trajectory"));
      arms[mechanism]={field_id:fieldId,field,run_ids:runIds,trajectories};
    }
    return {selection_id:selectionId,grid_index:selection.grid_index,
      potential_id:selection.potential_id,policy_id:selection.policy_id,arms};
  }
  async function loadStoredChunks(catalog){
    const names=["fields","trajectories","inspector"];
    const chunks=await Promise.all(names.map(async name=>{
      const response=await fetch(catalog.chunk_paths[name],{cache:"no-store"});
      if(!response.ok) throw new Error(
        "cannot load stored "+name+" chunk: HTTP "+response.status);
      return response.json();
    }));
    return {catalog,fields:chunks[0],trajectories:chunks[1],inspector:chunks[2]};
  }
  function render(){
    const source=document.getElementById("potential-flow-catalog");
    const select=document.getElementById("inspector-selection");
    const output=document.getElementById("inspector-output");
    if(!source || !select || !output) return;
    const catalog=JSON.parse(source.textContent);
    loadStoredChunks(catalog).then(data=>{
      const inspector=data.inspector.inspector;
      select.textContent="";
      for(const selectionId of inspector.selection_ids){
        const option=document.createElement("option");
        option.value=selectionId; option.textContent=selectionId;
        select.appendChild(option);
      }
      select.value=inspector.default_selection_id || "";
      select.disabled=false;
      function update(){
        try{ output.textContent=JSON.stringify(
          selectStoredPacket(data,select.value),null,2); }
        catch(error){ output.textContent=JSON.stringify({status:"selection_error",
          detail:String(error && error.message || error)},null,2); }
      }
      select.addEventListener("change",update); update();
    }).catch(error=>{
      output.textContent=JSON.stringify({status:"chunk_load_error",
        detail:String(error && error.message || error)},null,2);
    });
  }
  root.V45PotentialFlow={loadStoredChunks,selectStoredPacket};
  if(typeof document!=="undefined") render();
})(typeof globalThis!=="undefined"?globalThis:this);
""".strip()


def potential_flow_view_assets() -> dict[str, str]:
    """Return shared offline assets; JavaScript only dereferences stored IDs."""
    return {
        "views/assets/potential_flow.css": _VIEW_CSS + "\n",
        "views/assets/potential_flow.js": _VIEW_JS + "\n",
    }


def case_view_html(payload: Mapping[str, Any], *, scope: str = "smoke") -> str:
    """Render a bounded offline case page bound to three stored JSON chunks."""
    if payload.get("schema_version") != CASE_VIEW_SCHEMA:
        raise PotentialFlowVisualizationError("case view schema changed")
    raw_case_id = payload.get("case_id")
    catalog = payload.get("catalog")
    chunks = payload.get("chunks")
    if (
        not isinstance(raw_case_id, str)
        or not isinstance(catalog, Mapping)
        or not isinstance(chunks, Mapping)
        or not all(
            isinstance(chunks.get(name), Mapping)
            for name in (
                "fields",
                "trajectories",
                "inspector",
            )
        )
    ):
        raise PotentialFlowVisualizationError("case view is incomplete")
    rebound = assemble_case_view_payload(
        raw_case_id,
        field_payload=chunks["fields"],
        trajectory_payload=chunks["trajectories"],
        inspector_payload=chunks["inspector"],
    )
    if strict_json(payload, indent=None) != strict_json(rebound, indent=None):
        raise PotentialFlowVisualizationError("case view catalog binding changed")
    case_id = html.escape(raw_case_id)
    field_chunk = chunks["fields"]
    trajectory_chunk = chunks["trajectories"]
    inspector_chunk = chunks["inspector"]
    field_views = field_chunk.get("views", {}).get("vector_fields")
    status_views = field_chunk.get("views", {}).get("status_maps")
    trajectory_views = trajectory_chunk.get("views", {}).get("trajectories")
    trajectory_records = trajectory_chunk.get("records")
    inspector = inspector_chunk.get("inspector")
    if not isinstance(field_views, Mapping):
        raise PotentialFlowVisualizationError("case field views are invalid")
    if not isinstance(status_views, Mapping):
        raise PotentialFlowVisualizationError("case status views are invalid")
    if (
        not isinstance(trajectory_views, Mapping)
        or not isinstance(trajectory_records, Mapping)
        or not isinstance(inspector, Mapping)
    ):
        raise PotentialFlowVisualizationError("case view sections are invalid")
    field = next(iter(field_views.values()), None)
    status = next(iter(status_views.values()), None)
    trajectory = next(iter(trajectory_views.values()), None)
    if field is None or status is None:
        raise PotentialFlowVisualizationError("case view lacks field/status views")
    if scope not in {"smoke", "study"}:
        raise PotentialFlowVisualizationError("case view scope changed")
    study_layout = scope == "study"
    legend = ""
    field_coordinate = ""
    if study_layout:
        labels = {
            "fourbar": "Four-bar",
            "span_matched_gearbox": "Span-matched gearbox",
            "identity_on_shared_q": "Identity on shared Q",
        }
        legend = (
            '<p aria-label="Mechanism legend">'
            + " &nbsp; ".join(
                f'<span style="color:{_MECHANISM_COLORS[arm]}" '
                f'aria-hidden="true">●</span> {label}'
                for arm, label in labels.items()
            )
            + "</p>\n"
        )
        field_coordinate = f"{html.escape(str(field['coordinate']))} · "
    true_scale_panel = (
        f"<figure>{vector_field_svg(field, show_caption=not study_layout)}"
        f"<figcaption>{field_coordinate}True-scale raw field</figcaption></figure>"
    )
    direction_svg = vector_field_svg(
        field, direction_only=True, show_caption=not study_layout
    )
    direction_panel = (
        f"<figure>{direction_svg}\n"
        f"<figcaption>{field_coordinate}Direction-only normalized view</figcaption>"
        "</figure>"
    )
    trajectory_markup = (
        '<p class="banner">No stored trajectory records were supplied.</p>'
        if trajectory is None
        else '<div class="grid">'
        + "".join(
            trajectory_svg(
                trajectory,
                coordinate=coordinate,
                trajectory_records=trajectory_records,
            )
            for coordinate in ("u", "q", "x")
        )
        + "</div>"
    )
    encoded = _script_json(catalog)
    coordinate_text = html.escape(
        strict_json(trajectory_chunk["views"].get("coordinate_controls"), indent=2)
    )
    refinement_text = html.escape(
        strict_json(trajectory_chunk["views"].get("refinement"), indent=2)
    )
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<title>V4.5 flow · {case_id}</title>
<link rel="stylesheet" href="../../assets/potential_flow.css"/></head><body>
<p><a href="../../index.html">V4.5 flow views</a></p>
<h1>{case_id}</h1>
<p class="banner">Stored canonical records only. True-scale arrows share one
conversion across all three mechanisms. Direction-only arrows are separately
normalized and do not encode magnitude. Browser code only selects stored IDs.</p>
<h2>Common-axis U/Q/X trajectories</h2>{legend}{trajectory_markup}
<h2>Vector fields</h2><div class="grid field-grid">
{true_scale_panel}
{direction_panel}</div>
<h2>Status map</h2>{status_view_svg(status)}
<h2>Q baseline versus covariant control</h2>
<pre>{coordinate_text}</pre>
<h2>Timestep refinement</h2>
<pre>{refinement_text}</pre>
<h2>Bounded three-arm inspector</h2>
<label>Stored selection <select id="inspector-selection" disabled>
<option>Loading stored chunks…</option></select></label>
<pre id="inspector-output"></pre>
<script id="potential-flow-catalog" type="application/json">{encoded}</script>
<script src="../../assets/potential_flow.js"></script></body></html>"""
    if len(page.encode("utf-8")) > 5_000_000:
        raise PotentialFlowVisualizationError("case HTML exceeds 5 MB ceiling")
    return page


def potential_flow_view_shard_paths(
    config: Mapping[str, Any], *, scope: str
) -> dict[str, str]:
    """Return the frozen V4-507 view topology."""
    paths = {
        "view::asset::css": "views/assets/potential_flow.css",
        "view::asset::js": "views/assets/potential_flow.js",
        "view::index": "views/index.html",
    }
    for case_id in flow_case_ids(config, scope):
        paths[f"view::case::{case_id}::fields"] = f"views/cases/{case_id}/fields.json"
        paths[f"view::case::{case_id}::trajectories"] = (
            f"views/cases/{case_id}/trajectories.json"
        )
        paths[f"view::case::{case_id}::inspector"] = (
            f"views/cases/{case_id}/inspector.json"
        )
        paths[f"view::case::{case_id}::html"] = f"views/cases/{case_id}/index.html"
    return paths


def _view_index_html(case_ids: Sequence[str]) -> str:
    links = "".join(
        f'<li><a href="cases/{html.escape(case_id)}/index.html">'
        f"{html.escape(case_id)}</a></li>"
        for case_id in case_ids
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>'
        "<title>V4.5 potential-flow views</title>"
        '<link rel="stylesheet" href="assets/potential_flow.css"/></head><body>'
        "<h1>V4.5 potential-flow canonical views</h1>"
        "<p>Every page displays bounded projections of stored canonical records. "
        "Null, failed, unavailable, stalled, and timed-out outcomes remain visible."
        f"</p><ul>{links}</ul></body></html>"
    )


def build_potential_flow_view_shards(
    config: Mapping[str, Any],
    *,
    scope: str,
    case_payloads: Mapping[str, Mapping[str, Any]],
) -> dict[str, tuple[str, Any]]:
    """Return shard ID -> (json|text, payload) for the production writer."""
    cases = flow_case_ids(config, scope)
    if set(case_payloads) != set(cases):
        raise PotentialFlowVisualizationError("view case coverage changed")
    result: dict[str, tuple[str, Any]] = {
        "view::asset::css": ("text", _VIEW_CSS + "\n"),
        "view::asset::js": ("text", _VIEW_JS + "\n"),
        "view::index": ("text", _view_index_html(cases)),
    }
    for case_id in cases:
        payload = case_payloads[case_id]
        chunks = payload.get("chunks")
        if payload.get("case_id") != case_id or not isinstance(chunks, Mapping):
            raise PotentialFlowVisualizationError("view payload case identity changed")
        for name in ("fields", "trajectories", "inspector"):
            chunk = chunks.get(name)
            if not isinstance(chunk, Mapping):
                raise PotentialFlowVisualizationError(
                    f"view payload lacks {name} chunk"
                )
            result[f"view::case::{case_id}::{name}"] = (
                "json",
                dict(chunk),
            )
        result[f"view::case::{case_id}::html"] = (
            "text",
            case_view_html(payload, scope=scope),
        )
    if set(result) != set(potential_flow_view_shard_paths(config, scope=scope)):
        raise PotentialFlowVisualizationError("view shard topology changed")
    return result


__all__ = [
    "CASE_FIELD_PAYLOAD_SCHEMA",
    "CASE_INSPECTOR_PAYLOAD_SCHEMA",
    "CASE_TRAJECTORY_PAYLOAD_SCHEMA",
    "CASE_VIEW_SCHEMA",
    "COORDINATE_VIEW_SCHEMA",
    "FIELD_VIEW_SCHEMA",
    "INSPECTOR_SCHEMA",
    "MAX_CASE_PAYLOAD_BYTES",
    "MAX_TRAJECTORY_POINTS",
    "PROJECTION_PROFILE",
    "REFINEMENT_VIEW_SCHEMA",
    "STATUS_VIEW_SCHEMA",
    "TRAJECTORY_VIEW_SCHEMA",
    "PotentialFlowVisualizationError",
    "assemble_case_view_payload",
    "build_case_view_payload",
    "build_potential_flow_view_shards",
    "case_view_html",
    "potential_flow_view_assets",
    "potential_flow_view_shard_paths",
    "status_view_svg",
    "trajectory_svg",
    "vector_field_svg",
    "verify_potential_flow_view_payload",
]
