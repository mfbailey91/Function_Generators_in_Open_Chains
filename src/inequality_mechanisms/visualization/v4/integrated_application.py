"""Canonical-record-only V4.6 integrated views and offline inspector.

The browser selects stored packets and stored display coordinates.  Physical
joins, trajectory sampling, common scales, and all display transforms are
performed here from hydrated canonical records.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from inequality_mechanisms.analysis.v4.integrated_application import (
    join_integrated_task,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
    ArmTaskEnvelope,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    IntegratedTaskShard,
    integrated_task_shards,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)

BLOCK_VIEW_SCHEMA = "v4.6.integrated_application.block_view.v1"
TRAJECTORY_VIEW_SCHEMA = "v4.6.integrated_application.trajectory_view.v1"
INSPECTOR_SCHEMA = "v4.6.integrated_application.inspector.v1"
PROJECTION_PROFILE = "stored_integrated_records_bounded_projection_v1"
MAX_VIEW_PAYLOAD_BYTES = 4_250_000
MAX_TRAJECTORY_POINTS = 49

_SOURCE_FIELDS = (
    "scope",
    "mission_id",
    "source_git_revision",
    "config_digest",
    "bank_digest",
    "task_digest",
    "campaign_id",
    "calibration_sha256",
    "raw_shard_sha256",
)
_DIGEST_FIELDS = (
    "config_digest",
    "bank_digest",
    "task_digest",
    "calibration_sha256",
    "raw_shard_sha256",
)
_COORDINATES = ("u", "q", "x")
_ARM_COLORS = {
    "fourbar": "#2563eb",
    "span_matched_gearbox": "#dc2626",
    "identity_on_shared_q": "#16803c",
}


class IntegratedApplicationVisualizationError(ValueError):
    """Canonical integrated records or a stored projection are invalid."""


def _digest(payload: Any) -> str:
    try:
        encoded = strict_json(payload, indent=None).encode("utf-8")
    except ValueError as exc:
        raise IntegratedApplicationVisualizationError(
            "integrated views require finite canonical JSON"
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


def _source_identity(value: Mapping[str, Any]) -> dict[str, str]:
    if set(value) != set(_SOURCE_FIELDS):
        raise IntegratedApplicationVisualizationError(
            "view source identity fields changed"
        )
    result: dict[str, str] = {}
    for field in _SOURCE_FIELDS:
        item = value[field]
        if not isinstance(item, str) or not item:
            raise IntegratedApplicationVisualizationError(
                f"view source identity {field} is missing"
            )
        result[field] = item
    if result["scope"] not in ("smoke", "study"):
        raise IntegratedApplicationVisualizationError("view scope is invalid")
    if (
        re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", result["source_git_revision"])
        is None
    ):
        raise IntegratedApplicationVisualizationError(
            "view source revision is not a full Git identity"
        )
    for field in _DIGEST_FIELDS:
        if re.fullmatch(r"[0-9a-f]{64}", result[field]) is None:
            raise IntegratedApplicationVisualizationError(
                f"view source identity {field} is not a SHA-256"
            )
    return result


def _finite_pair(value: Any, *, label: str) -> list[float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
    ):
        raise IntegratedApplicationVisualizationError(f"{label} must be a two-vector")
    pair = [float(value[0]), float(value[1])]
    if not all(math.isfinite(item) for item in pair):
        raise IntegratedApplicationVisualizationError(f"{label} must be finite")
    return pair


def _finite_scalar(value: Any, *, label: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(float(value)):
        raise IntegratedApplicationVisualizationError(f"{label} must be finite")
    return float(value)


def _task_rows(
    shard: IntegratedTaskShard, rows: Sequence[Mapping[str, Any]]
) -> dict[str, Mapping[str, Any]]:
    if len(rows) != len(shard.task_ids):
        raise IntegratedApplicationVisualizationError(
            "view task block has the wrong row count"
        )
    indexed: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        task = IntegratedMotionTask.from_bank_row(row)
        if task.task_id in indexed:
            raise IntegratedApplicationVisualizationError("duplicate view task row")
        if row.get("bank_id") != shard.bank_id:
            raise IntegratedApplicationVisualizationError(
                "view task belongs to another bank"
            )
        indexed[task.task_id] = row
    if tuple(indexed) != shard.task_ids:
        raise IntegratedApplicationVisualizationError(
            "view task rows differ from the declared block ordering"
        )
    return indexed


def _envelopes(
    shard: IntegratedTaskShard,
    rows: Mapping[str, Mapping[str, Any]],
    envelopes: Iterable[ArmTaskEnvelope],
) -> dict[tuple[str, str], ArmTaskEnvelope]:
    indexed: dict[tuple[str, str], ArmTaskEnvelope] = {}
    for envelope in envelopes:
        key = envelope.attempts[0].key
        identity = (key.task_id, key.arm_id)
        if identity in indexed:
            raise IntegratedApplicationVisualizationError(
                "duplicate task/arm envelope in view block"
            )
        if (
            key.case_or_pair_id != shard.case_id
            or key.task_id not in rows
            or key.arm_id not in FROZEN_MECHANISM_IDS
            or envelope.bank_id != shard.bank_id
            or not math.isclose(
                envelope.task_weight,
                float(rows[key.task_id]["weight"]),
                rel_tol=0.0,
                abs_tol=0.0,
            )
        ):
            raise IntegratedApplicationVisualizationError(
                "view envelope case, task, arm, bank, or weight changed"
            )
        indexed[identity] = envelope
    expected = {
        (task_id, arm_id)
        for task_id in shard.task_ids
        for arm_id in FROZEN_MECHANISM_IDS
    }
    if set(indexed) != expected:
        raise IntegratedApplicationVisualizationError(
            "view block lacks the exact three-arm envelope inventory"
        )
    return indexed


def _sample_indices(count: int) -> tuple[int, ...]:
    if count <= MAX_TRAJECTORY_POINTS:
        return tuple(range(count))
    last = count - 1
    indices = {
        round(index * last / (MAX_TRAJECTORY_POINTS - 1))
        for index in range(MAX_TRAJECTORY_POINTS)
    }
    if len(indices) != MAX_TRAJECTORY_POINTS:
        raise IntegratedApplicationVisualizationError(
            "deterministic trajectory sampling lost an index"
        )
    return tuple(sorted(indices))


def _point(u: Any, q: Any, x: Any, *, label: str) -> dict[str, list[float]]:
    return {
        "u": _finite_pair(u, label=f"{label} U"),
        "q": _finite_pair(q, label=f"{label} Q"),
        "x": _finite_pair(x, label=f"{label} X"),
    }


def _trajectory_points(
    column: str, result: Mapping[str, Any]
) -> list[dict[str, list[float]]]:
    if column in ("planning", "planning_reference"):
        trajectory = result.get("trajectory")
        if trajectory is None:
            return []
        if not isinstance(trajectory, Mapping):
            raise IntegratedApplicationVisualizationError(
                "planning trajectory must be an object or null"
            )
        arrays: list[Sequence[Any]] = []
        for name in _COORDINATES:
            array = trajectory.get(name)
            if not isinstance(array, Sequence) or isinstance(array, (str, bytes)):
                raise IntegratedApplicationVisualizationError(
                    "planning trajectory coordinates are missing"
                )
            arrays.append(array)
        if len({len(array) for array in arrays}) != 1:
            raise IntegratedApplicationVisualizationError(
                "planning trajectory coordinate counts differ"
            )
        return [
            _point(u, q, x, label=f"planning sample {index}")
            for index, (u, q, x) in enumerate(zip(*arrays, strict=True))
        ]
    if column == "tracking":
        tracking = result.get("tracking")
        if not isinstance(tracking, Mapping):
            raise IntegratedApplicationVisualizationError("tracking result is missing")
        steps = tracking.get("steps", ())
        if not isinstance(steps, Sequence) or isinstance(steps, (str, bytes)):
            raise IntegratedApplicationVisualizationError("tracking steps are invalid")
        points = [
            _point(step["u"], step["q"], step["x"], label=f"tracking step {index}")
            for index, step in enumerate(steps)
        ]
        final = _point(
            tracking["final_u"],
            tracking["final_q"],
            tracking["final_x"],
            label="tracking terminal",
        )
        if not points or points[-1] != final:
            points.append(final)
        return points
    if column == "flow":
        states = result.get("states", ())
        if not isinstance(states, Sequence) or isinstance(states, (str, bytes)):
            raise IntegratedApplicationVisualizationError("flow states are invalid")
        return [
            _point(state["u"], state["q"], state["x"], label=f"flow state {index}")
            for index, state in enumerate(states)
        ]
    return []


def _path_length(
    points: Sequence[Mapping[str, Sequence[float]]], coordinate: str
) -> float:
    return math.fsum(
        math.dist(left[coordinate], right[coordinate])
        for left, right in zip(points[:-1], points[1:], strict=True)
    )


def _square_axes(values: Sequence[Sequence[float]]) -> dict[str, list[float]] | None:
    if not values:
        return None
    x_lo = min(float(value[0]) for value in values)
    x_hi = max(float(value[0]) for value in values)
    y_lo = min(float(value[1]) for value in values)
    y_hi = max(float(value[1]) for value in values)
    width = max(x_hi - x_lo, y_hi - y_lo)
    if width == 0.0:
        width = max(1.0, abs(x_lo), abs(y_lo)) * 1e-9
    padding = width * 0.05
    half = width / 2.0 + padding
    x_mid = (x_lo + x_hi) / 2.0
    y_mid = (y_lo + y_hi) / 2.0
    return {"xlim": [x_mid - half, x_mid + half], "ylim": [y_mid - half, y_mid + half]}


def _recorded_bounds(
    values: Sequence[Sequence[float]],
) -> dict[str, list[float]] | None:
    if not values:
        return None
    return {
        "x": [
            min(float(value[0]) for value in values),
            max(float(value[0]) for value in values),
        ],
        "y": [
            min(float(value[1]) for value in values),
            max(float(value[1]) for value in values),
        ],
    }


def _display(
    point: Sequence[float], axes: Mapping[str, Sequence[float]]
) -> list[float]:
    xlim, ylim = axes["xlim"], axes["ylim"]
    return [
        42.0
        + 276.0
        * (float(point[0]) - float(xlim[0]))
        / (float(xlim[1]) - float(xlim[0])),
        318.0
        - 276.0
        * (float(point[1]) - float(ylim[0]))
        / (float(ylim[1]) - float(ylim[0])),
    ]


def _axis_labels(
    axes: Mapping[str, Sequence[float]] | None,
) -> dict[str, str] | None:
    if axes is None:
        return None
    return {
        "x_min": format(float(axes["xlim"][0]), ".8g"),
        "x_max": format(float(axes["xlim"][1]), ".8g"),
        "y_min": format(float(axes["ylim"][0]), ".8g"),
        "y_max": format(float(axes["ylim"][1]), ".8g"),
    }


def _comparison_view(
    *,
    view_id: str,
    task_id: str,
    column_id: str,
    policy_id: str,
    record_ids_by_arm: Mapping[str, str],
    records: Mapping[str, Mapping[str, Any]],
    full_points: Mapping[str, Sequence[Mapping[str, Sequence[float]]]],
) -> dict[str, Any]:
    if set(record_ids_by_arm) != set(FROZEN_MECHANISM_IDS):
        raise IntegratedApplicationVisualizationError(
            "comparison view lacks the exact three-arm set"
        )
    coordinate_scales: dict[str, Any] = {}
    trace_packets: dict[str, Any] = {}
    for coordinate in _COORDINATES:
        values = [
            point[coordinate]
            for arm_id in FROZEN_MECHANISM_IDS
            for point in full_points[arm_id]
        ]
        axes = _square_axes(values)
        lengths = {
            arm_id: _path_length(full_points[arm_id], coordinate)
            for arm_id in FROZEN_MECHANISM_IDS
        }
        divisor = max(lengths.values(), default=0.0)
        if divisor <= 0.0:
            divisor = 1.0
        normalized_values = [
            [
                (float(point[coordinate][axis]) - float(points[0][coordinate][axis]))
                / divisor
                for axis in range(2)
            ]
            for arm_id in FROZEN_MECHANISM_IDS
            if (points := full_points[arm_id])
            for point in points
        ]
        normalized_axes = _square_axes(normalized_values)
        coordinate_scales[coordinate.upper()] = {
            "eligible_arm_ids": list(FROZEN_MECHANISM_IDS),
            "contributing_arm_ids": [
                arm_id for arm_id in FROZEN_MECHANISM_IDS if full_points[arm_id]
            ],
            "full_point_counts": {
                arm_id: len(full_points[arm_id]) for arm_id in FROZEN_MECHANISM_IDS
            },
            "full_recorded_bounds_by_arm": {
                arm_id: _recorded_bounds(
                    [point[coordinate] for point in full_points[arm_id]]
                )
                for arm_id in FROZEN_MECHANISM_IDS
            },
            "true_scale_axes": axes,
            "true_scale_axis_labels": _axis_labels(axes),
            "shared_normalization_divisor": divisor,
            "full_path_lengths": lengths,
            "normalized_axes": normalized_axes,
            "normalized_axis_labels": _axis_labels(normalized_axes),
            "scale_source_record_ids": [
                record_ids_by_arm[arm_id] for arm_id in FROZEN_MECHANISM_IDS
            ],
        }
    for arm_id in FROZEN_MECHANISM_IDS:
        record_id = record_ids_by_arm[arm_id]
        record = records[record_id]
        points = full_points[arm_id]
        sampled = _sample_indices(len(points))
        coordinates: dict[str, Any] = {}
        for coordinate in _COORDINATES:
            scale = coordinate_scales[coordinate.upper()]
            axes = scale["true_scale_axes"]
            normalized_axes = scale["normalized_axes"]
            raw = [list(points[index][coordinate]) for index in sampled]
            if axes is None or normalized_axes is None or not points:
                display_true: list[list[float]] = []
                normalized: list[list[float]] = []
                display_normalized: list[list[float]] = []
            else:
                display_true = [_display(point, axes) for point in raw]
                origin = points[0][coordinate]
                divisor = float(scale["shared_normalization_divisor"])
                normalized = [
                    [
                        (float(point[axis]) - float(origin[axis])) / divisor
                        for axis in range(2)
                    ]
                    for point in raw
                ]
                display_normalized = [
                    _display(point, normalized_axes) for point in normalized
                ]
            coordinates[coordinate.upper()] = {
                "raw_points": raw,
                "true_scale_display_points": display_true,
                "normalized_points": normalized,
                "normalized_display_points": display_normalized,
            }
        trace_packets[arm_id] = {
            "record_id": record_id,
            "source_record_sha256": record["source_record_sha256"],
            "status": record["status"],
            "sample_indices": list(sampled),
            "coordinates": coordinates,
        }
    return {
        "schema_version": TRAJECTORY_VIEW_SCHEMA,
        "view_id": view_id,
        "task_id": task_id,
        "column_id": column_id,
        "policy_id": policy_id,
        "true_scale_label": (
            "recorded physical coordinates; one shared square scale across all "
            "eligible arms"
        ),
        "normalized_label": (
            "start-translated coordinates divided by the comparison-wide maximum "
            "recorded path length"
        ),
        "coordinate_scales": coordinate_scales,
        "traces": trace_packets,
    }


def _observed_terminal(column: str, result: Mapping[str, Any]) -> dict[str, Any]:
    if column == "planning":
        trajectory = result.get("trajectory")
        if not isinstance(trajectory, Mapping):
            return {"kind": "not_reached", "q": None, "x": None}
        return {
            "kind": "planner_reached_terminal",
            "q": trajectory["q"][-1],
            "x": trajectory["x"][-1],
        }
    if column == "tracking":
        tracking = result["tracking"]
        return {
            "kind": "tracking_observed_terminal",
            "q": tracking["final_q"],
            "x": tracking["final_x"],
        }
    if column == "force":
        return {
            "kind": "capability_witness_not_a_reached_terminal",
            "q": result["q"],
            "x": result["x"],
        }
    return {
        "kind": (
            "flow_observed_terminal"
            if result.get("states")
            else "flow_reported_final_without_retained_state"
        ),
        "q": result["final_q"],
        "x": result["final_x"],
    }


def _diagnostic(column: str, result: Mapping[str, Any]) -> dict[str, Any]:
    if column == "planning":
        trajectory = result.get("trajectory")
        return {
            "objective_cost": result.get("objective_cost"),
            "expanded": result.get("expanded"),
            "generated": result.get("generated"),
            "q_goal_residual": result.get("q_goal_residual"),
            "path_lengths": None
            if not isinstance(trajectory, Mapping)
            else {name: trajectory.get(f"path_length_{name}") for name in _COORDINATES},
        }
    if column == "tracking":
        tracking = result["tracking"]
        capability = result["terminal_velocity"]["capability"]
        return {
            "failure_code": tracking["failure_code"],
            "failure_message": tracking["failure_message"],
            "boundary_scope": result.get("boundary_scope"),
            "metrics": tracking["metrics"],
            "terminal_event": tracking["terminal_event"],
            "terminal_velocity": {
                "status": capability["status"],
                "rank": capability["rank"],
                "direction": capability["directions"]["task"],
                "direction_status": capability["direction_status"]["task"],
                "directional_support": capability["directional_support"]["task"],
                "directional_ray_speed": capability["directional_ray_speed"]["task"],
                "isotropic_speed": capability["isotropic_speed"],
                "rank_reports": capability["rank_reports"],
            },
            "raw_unit_velocity_demand": result["terminal_velocity"][
                "raw_unit_velocity_demand"
            ],
        }
    if column == "force":
        return {
            "rank": result["rank"],
            "rank_attribution": result["rank_attribution"],
            "rank_reports": result["rank_reports"],
            "whole_set_status": result["whole_set_status"],
            "directional_capacity": result["directional_capacity"],
            "unit_force_actuator_effort": result["unit_force_actuator_effort"],
            "unit_force_effort_utilization": result["unit_force_effort_utilization"],
            "unit_force_peak_effort_utilization": result[
                "unit_force_peak_effort_utilization"
            ],
        }
    return {
        "terminal_code": result["terminal_code"],
        "terminal_message": result["terminal_message"],
        "terminal_event": result["terminal_event"],
        "boundary_scope": result.get("boundary_scope"),
        "integration_coordinate": result["integration_coordinate"],
        "final_t": result["final_t"],
        "completed_steps": result["completed_steps"],
        "attempted_steps": result["attempted_steps"],
        "metrics": result["metrics"],
    }


def _matches(
    point: Mapping[str, Sequence[float]],
    *,
    q: Sequence[float],
    x: Sequence[float],
) -> bool:
    return math.dist(point["q"], q) <= 1e-9 and math.dist(point["x"], x) <= 1e-9


def _check_trial_trajectory(
    attempt: Any,
    points: Sequence[Mapping[str, Sequence[float]]],
    *,
    task_row: Mapping[str, Any],
) -> None:
    column = attempt.key.column_id
    result = attempt.result
    if column == "planning":
        if attempt.status == "success" and (
            not points
            or not _matches(points[0], q=task_row["q_start"], x=task_row["x_start"])
            or not _matches(points[-1], q=task_row["q_goal"], x=task_row["x_goal"])
        ):
            raise IntegratedApplicationVisualizationError(
                "planning trajectory differs from the frozen physical witness"
            )
        return
    if column == "tracking" and points:
        tracking = result["tracking"]
        if not _matches(
            points[0], q=task_row["q_goal"], x=task_row["x_goal"]
        ) or not _matches(points[-1], q=tracking["final_q"], x=tracking["final_x"]):
            raise IntegratedApplicationVisualizationError(
                "tracking trajectory witness or terminal changed"
            )
        return
    if column == "flow" and points:
        specification = result["spec"]
        if not _matches(
            points[0], q=specification["start_q"], x=specification["start_x"]
        ) or not _matches(points[-1], q=result["final_q"], x=result["final_x"]):
            raise IntegratedApplicationVisualizationError(
                "flow trajectory witness or terminal changed"
            )


def _trial_record(
    attempt: Any, *, task_row: Mapping[str, Any]
) -> tuple[dict[str, Any], list[dict[str, list[float]]]]:
    canonical = attempt.to_dict()
    key = attempt.key
    result = canonical["result"]
    points = _trajectory_points(key.column_id, result)
    _check_trial_trajectory(attempt, points, task_row=task_row)
    return (
        {
            "record_id": canonical["trial_id"],
            "record_kind": "trial",
            "source_record_sha256": _digest(canonical),
            "trial_id": canonical["trial_id"],
            "bank_digest": key.bank_digest,
            "config_digest": key.config_digest,
            "task_id": key.task_id,
            "case_or_pair_id": key.case_or_pair_id,
            "arm_id": key.arm_id,
            "column_id": key.column_id,
            "policy_id": key.policy_id,
            "status": canonical["status"],
            "physical_witness_kind": "common_bank_task",
            "observed_terminal": _observed_terminal(key.column_id, result),
            "diagnostic": _diagnostic(key.column_id, result),
            "retained_trajectory_points": len(points),
        },
        points,
    )


def _direct_record(
    *, envelope: ArmTaskEnvelope, task_id: str, arm_id: str
) -> tuple[str, dict[str, Any], list[dict[str, list[float]]]]:
    canonical = dict(envelope.direct_reference)
    identity = {
        "bank_digest": envelope.attempts[0].key.bank_digest,
        "config_digest": envelope.attempts[0].key.config_digest,
        "case_or_pair_id": envelope.attempts[0].key.case_or_pair_id,
        "task_id": task_id,
        "arm_id": arm_id,
        "column_id": "planning_reference",
        "policy_id": "direct_output_linear",
    }
    record_id = f"direct::{_digest(identity)}"
    points = _trajectory_points("planning_reference", canonical)
    trajectory = canonical.get("trajectory")
    record = {
        "record_id": record_id,
        "record_kind": "direct_planning_reference",
        "source_record_sha256": _digest(
            {"identity": identity, "direct_planning_reference": canonical}
        ),
        **identity,
        "status": canonical.get("status"),
        "physical_witness_kind": "common_bank_task",
        "observed_terminal": {
            "kind": "direct_reference_terminal" if points else "not_reached",
            "q": points[-1]["q"] if points else None,
            "x": points[-1]["x"] if points else None,
        },
        "diagnostic": {
            "objective_cost": canonical.get("objective_cost"),
            "path_lengths": None
            if not isinstance(trajectory, Mapping)
            else {name: trajectory.get(f"path_length_{name}") for name in _COORDINATES},
        },
        "retained_trajectory_points": len(points),
    }
    return record_id, record, points


def _check_direct_witness(
    points: Sequence[Mapping[str, Sequence[float]]],
    *,
    status: Any,
    task_row: Mapping[str, Any],
) -> None:
    if status != "success":
        if points:
            raise IntegratedApplicationVisualizationError(
                "failed direct reference retains an unlabeled trajectory"
            )
        return
    if not points:
        raise IntegratedApplicationVisualizationError(
            "successful direct reference lacks its retained trajectory"
        )
    expected = (
        (points[0], task_row["q_start"], task_row["x_start"]),
        (points[-1], task_row["q_goal"], task_row["x_goal"]),
    )
    if any(
        math.dist(point["q"], q) > 1e-9 or math.dist(point["x"], x) > 1e-9
        for point, q, x in expected
    ):
        raise IntegratedApplicationVisualizationError(
            "direct reference differs from the frozen physical witness"
        )


def _witness(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "task_id": row["task_id"],
        "bank_id": row["bank_id"],
        "task_row_sha256": _digest(row),
        "q_start": _finite_pair(row["q_start"], label="task q_start"),
        "x_start": _finite_pair(row["x_start"], label="task x_start"),
        "q_goal": _finite_pair(row["q_goal"], label="task q_goal"),
        "x_goal": _finite_pair(row["x_goal"], label="task x_goal"),
        "direction": _finite_pair(row["direction"], label="task direction"),
        "path_id": row["path_id"],
        "required_q_domain": row["required_q_domain"],
        "length_scale": _finite_scalar(row["length_scale"], label="task length scale"),
        "weight": _finite_scalar(row["weight"], label="task weight"),
        "distinction": (
            "prospectively frozen common physical witness; observed terminals are "
            "stored separately and never replace this witness"
        ),
    }


def build_integrated_application_block_view(
    shard: IntegratedTaskShard,
    *,
    task_rows: Sequence[Mapping[str, Any]],
    envelopes: Iterable[ArmTaskEnvelope],
    source_identity: Mapping[str, Any],
) -> dict[str, Any]:
    """Build a bounded block from hydrated records without rerunning science."""
    source = _source_identity(source_identity)
    if source["scope"] == "smoke" and len(shard.task_ids) > 2:
        raise IntegratedApplicationVisualizationError("smoke view block is too large")
    rows = _task_rows(shard, task_rows)
    indexed = _envelopes(shard, rows, envelopes)
    records: dict[str, dict[str, Any]] = {}
    points_by_record: dict[str, list[dict[str, list[float]]]] = {}
    views: dict[str, dict[str, Any]] = {}
    selections: dict[str, dict[str, Any]] = {}
    tasks: dict[str, Any] = {}
    trial_ids: list[str] = []

    for task_id in shard.task_ids:
        task_envelopes = {
            arm_id: indexed[task_id, arm_id] for arm_id in FROZEN_MECHANISM_IDS
        }
        attempts = [
            attempt.to_dict()
            for arm_id in FROZEN_MECHANISM_IDS
            for attempt in task_envelopes[arm_id].attempts
        ]
        joined = join_integrated_task(
            attempts,
            task_row=rows[task_id],
            bank_digest=source["bank_digest"],
            config_digest=source["config_digest"],
            case_or_pair_id=shard.case_id,
        )
        records_by_selector: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        for arm_id in FROZEN_MECHANISM_IDS:
            envelope = task_envelopes[arm_id]
            for attempt in envelope.attempts:
                record, points = _trial_record(attempt, task_row=rows[task_id])
                record_id = record["record_id"]
                if record_id in records:
                    raise IntegratedApplicationVisualizationError(
                        "duplicate canonical trial ID in view block"
                    )
                records[record_id] = record
                points_by_record[record_id] = points
                records_by_selector[(attempt.key.column_id, attempt.key.policy_id)][
                    arm_id
                ] = record_id
                trial_ids.append(record_id)
            direct_id, direct, direct_points = _direct_record(
                envelope=envelope, task_id=task_id, arm_id=arm_id
            )
            _check_direct_witness(
                direct_points,
                status=direct["status"],
                task_row=rows[task_id],
            )
            if direct_id in records:
                raise IntegratedApplicationVisualizationError(
                    "duplicate direct-reference ID in view block"
                )
            records[direct_id] = direct
            points_by_record[direct_id] = direct_points
            records_by_selector[("planning_reference", "direct_output_linear")][
                arm_id
            ] = direct_id

        selectors = (
            *REQUIRED_POLICY_CELLS,
            ("planning_reference", "direct_output_linear"),
        )
        task_view_ids: list[str] = []
        for column_id, policy_id in selectors:
            record_ids = records_by_selector[(column_id, policy_id)]
            view_id = f"{task_id}::{column_id}::{policy_id}"
            view = _comparison_view(
                view_id=view_id,
                task_id=task_id,
                column_id=column_id,
                policy_id=policy_id,
                record_ids_by_arm=record_ids,
                records=records,
                full_points={
                    arm_id: points_by_record[record_ids[arm_id]]
                    for arm_id in FROZEN_MECHANISM_IDS
                },
            )
            views[view_id] = view
            selection_id = view_id
            planning_ids = records_by_selector[("planning", "dijkstra")]
            planning_context = {
                arm_id: {
                    "dijkstra": records_by_selector[("planning", "dijkstra")][arm_id],
                    "astar": records_by_selector[("planning", "astar")][arm_id],
                    "direct_output_linear": records_by_selector[
                        ("planning_reference", "direct_output_linear")
                    ][arm_id],
                }
                for arm_id in FROZEN_MECHANISM_IDS
            }
            selections[selection_id] = {
                "selection_id": selection_id,
                "task_id": task_id,
                "column_id": column_id,
                "policy_id": policy_id,
                "view_id": view_id,
                "record_ids_by_arm": record_ids,
                "linked_planning_record_ids_by_arm": planning_ids,
                "linked_planning_record_ids_by_arm_and_policy": planning_context,
                "physical_witness_task_id": task_id,
            }
            task_view_ids.append(view_id)
        tasks[task_id] = {
            "physical_witness": _witness(rows[task_id]),
            "joined_record_sha256": _digest(joined),
            "joined_record": joined,
            "envelope_sha256_by_arm": {
                arm_id: _digest(task_envelopes[arm_id].to_dict())
                for arm_id in FROZEN_MECHANISM_IDS
            },
            "view_ids": task_view_ids,
        }

    record_digest_pairs = [
        [record_id, records[record_id]["source_record_sha256"]]
        for record_id in sorted(records)
    ]
    payload = {
        "schema_version": BLOCK_VIEW_SCHEMA,
        "projection_profile": PROJECTION_PROFILE,
        "shard": {
            "raw_shard_id": shard.shard_id,
            "case_id": shard.case_id,
            "bank_id": shard.bank_id,
            "block": shard.block,
            "task_ids": list(shard.task_ids),
        },
        "source_identity": source,
        "declared_inventory": {
            "arm_ids": list(FROZEN_MECHANISM_IDS),
            "required_policy_cells": [list(item) for item in REQUIRED_POLICY_CELLS],
            "direct_reference_policy": "direct_output_linear",
            "trial_ids": trial_ids,
            "n_trials": len(trial_ids),
            "n_direct_references": len(shard.task_ids) * len(FROZEN_MECHANISM_IDS),
            "n_failed_or_non_success_statuses": sum(
                record["status"] not in ("success", "ok", "finite", "unbounded")
                for record in records.values()
            ),
            "record_digest_pairs_sha256": _digest(record_digest_pairs),
        },
        "tasks": tasks,
        "records": records,
        "trajectory_views": views,
        "inspector": {
            "schema_version": INSPECTOR_SCHEMA,
            "case_id": shard.case_id,
            "bank_id": shard.bank_id,
            "task_ids": list(shard.task_ids),
            "arm_ids": list(FROZEN_MECHANISM_IDS),
            "selection_ids": list(selections),
            "default_selection_id": next(iter(selections), None),
            "selections": selections,
            "browser_contract": (
                "select exact stored record IDs and precomputed display coordinates; "
                "do not recompute science, joins, scales, or trajectory transforms"
            ),
        },
    }
    size = len(strict_json(payload, indent=None).encode("utf-8"))
    if size > MAX_VIEW_PAYLOAD_BYTES:
        raise IntegratedApplicationVisualizationError(
            f"integrated block view exceeds the 4.25 MB ceiling ({size} bytes)"
        )
    return payload


def verify_integrated_application_block_view(
    payload: Mapping[str, Any],
    *,
    shard: IntegratedTaskShard,
    task_rows: Sequence[Mapping[str, Any]],
    envelopes: Iterable[ArmTaskEnvelope],
    source_identity: Mapping[str, Any],
) -> dict[str, int]:
    """Rebuild a stored projection exactly from canonical hydrated records."""
    expected = build_integrated_application_block_view(
        shard,
        task_rows=task_rows,
        envelopes=envelopes,
        source_identity=source_identity,
    )
    if strict_json(payload, indent=None) != strict_json(expected, indent=None):
        raise IntegratedApplicationVisualizationError(
            "stored integrated view differs from the canonical projection"
        )
    return {
        "n_tasks": len(shard.task_ids),
        "n_trials": int(expected["declared_inventory"]["n_trials"]),
        "n_records": len(expected["records"]),
        "n_selections": len(expected["inspector"]["selection_ids"]),
    }


def _script_json(value: Any) -> str:
    return (
        strict_json(value, indent=None)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )


_VIEW_CSS = """
body{font-family:system-ui,sans-serif;margin:1rem;color:#202124;max-width:1280px}
.banner{background:#f6f1e8;border:1px solid #d4c3a3;padding:.75rem}
.controls{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.7rem}
.plots{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.7rem}
.plot{border:1px solid #bbb;background:white;width:100%;min-height:260px}
pre{background:#f5f6f7;padding:.8rem;max-height:38rem;overflow:auto}
select{width:100%;padding:.35rem}table{border-collapse:collapse;width:100%}
th,td{border:1px solid #bbb;padding:.35rem;text-align:left}
@media(max-width:850px){.controls,.plots{grid-template-columns:1fr}}
""".strip()

_VIEW_JS = r"""
(function(root){
  "use strict";
  function requireStored(table,id,label){
    const value=table && table[id];
    if(!value) throw new Error("missing stored "+label+" "+id);
    return value;
  }
  function selectStoredPacket(payload,selectionId,armId){
    const inspector=payload.inspector;
    const selection=requireStored(inspector.selections,selectionId,"selection");
    if(!inspector.arm_ids.includes(armId)) throw new Error("unknown stored arm "+armId);
    const recordId=requireStored(selection.record_ids_by_arm,armId,"record id");
    const planningId=requireStored(
      selection.linked_planning_record_ids_by_arm,armId,"planning record id");
    const threeArmRecords={}; const threeArmPlanning={};
    for(const candidateArm of inspector.arm_ids){
      threeArmRecords[candidateArm]=requireStored(payload.records,
        requireStored(selection.record_ids_by_arm,candidateArm,"record id"),
        "record");
      const planningIds=requireStored(
        selection.linked_planning_record_ids_by_arm_and_policy,candidateArm,
        "planning policy map");
      threeArmPlanning[candidateArm]={};
      for(const policy of Object.keys(planningIds)){
        threeArmPlanning[candidateArm][policy]=requireStored(
          payload.records,planningIds[policy],"planning record");
      }
    }
    return {selection_id:selectionId,arm_id:armId,
      physical_witness:requireStored(payload.tasks,selection.task_id,"task").physical_witness,
      selected_record:requireStored(payload.records,recordId,"record"),
      linked_planning_record:requireStored(
        payload.records,planningId,"planning record"),
      three_arm_records:threeArmRecords,
      three_arm_linked_planning_records:threeArmPlanning,
      trajectory_view:requireStored(payload.trajectory_views,selection.view_id,"view")};
  }
  function renderStoredPlots(packet,normalized){
    for(const coordinate of ["U","Q","X"]){
      const target=document.getElementById("plot-"+coordinate.toLowerCase());
      if(!target) continue;
      target.textContent="";
      const view=packet.trajectory_view;
      const border=document.createElementNS(
        "http://www.w3.org/2000/svg","rect");
      border.setAttribute("x","42"); border.setAttribute("y","42");
      border.setAttribute("width","276"); border.setAttribute("height","276");
      border.setAttribute("fill","white"); border.setAttribute("stroke","#777");
      target.appendChild(border);
      for(const arm of Object.keys(view.traces)){
        const points=view.traces[arm].coordinates[coordinate][normalized ?
          "normalized_display_points":"true_scale_display_points"];
        if(!points.length) continue;
        const line=document.createElementNS("http://www.w3.org/2000/svg","polyline");
        line.setAttribute("points",points.map(point=>point.join(",")).join(" "));
        line.setAttribute("fill","none"); line.setAttribute("stroke",ARM_COLORS[arm]);
        line.setAttribute("stroke-width","2"); target.appendChild(line);
      }
      const scale=view.coordinate_scales[coordinate];
      const labels=scale[normalized ?
        "normalized_axis_labels":"true_scale_axis_labels"];
      if(labels){
        appendStoredText(target,"42","340",labels.x_min,"start");
        appendStoredText(target,"318","340",labels.x_max,"end");
        appendStoredText(target,"37","318",labels.y_min,"end");
        appendStoredText(target,"37","46",labels.y_max,"end");
      }
      appendStoredText(target,"180","355",coordinate+(normalized ?
        " · normalized (shared divisor)":" · recorded true scale"),"middle");
    }
  }
  function appendStoredText(target,x,y,value,anchor){
    const label=document.createElementNS("http://www.w3.org/2000/svg","text");
    label.setAttribute("x",x); label.setAttribute("y",y);
    label.setAttribute("text-anchor",anchor); label.setAttribute("font-size","9");
    label.textContent=value; target.appendChild(label);
  }
  const ARM_COLORS={"fourbar":"#2563eb","span_matched_gearbox":"#dc2626",
    "identity_on_shared_q":"#16803c"};
  async function render(){
    const catalog=JSON.parse(document.getElementById("integrated-catalog").textContent);
    const response=await fetch(catalog.payload_path,{cache:"no-store"});
    if(!response.ok) throw new Error(
      "cannot load stored payload: HTTP "+response.status);
    const payload=await response.json();
    const selection=document.getElementById("selection");
    const arm=document.getElementById("arm");
    const normalized=document.getElementById("normalized");
    for(const id of payload.inspector.selection_ids){
      const option=document.createElement("option");
      option.value=id; option.textContent=id;
      selection.appendChild(option);
    }
    for(const id of payload.inspector.arm_ids){
      const option=document.createElement("option");
      option.value=id; option.textContent=id;
      arm.appendChild(option);
    }
    function update(){
      const packet=selectStoredPacket(payload,selection.value,arm.value);
      document.getElementById("packet").textContent=JSON.stringify(packet,null,2);
      renderStoredPlots(packet,normalized.checked);
    }
    selection.value=payload.inspector.default_selection_id;
    arm.value=payload.inspector.arm_ids[0];
    selection.addEventListener("change",update); arm.addEventListener("change",update);
    normalized.addEventListener("change",update); update();
  }
  root.V46Integrated={selectStoredPacket,renderStoredPlots};
  if(typeof document!=="undefined") render().catch(error=>{
    const packet=document.getElementById("packet");
    if(packet) packet.textContent=JSON.stringify(
      {status:"view_load_error",detail:String(error)},null,2);
  });
})(typeof globalThis!=="undefined"?globalThis:this);
""".strip()


def integrated_application_view_assets() -> dict[str, str]:
    return {
        "views/assets/integrated_application.css": _VIEW_CSS + "\n",
        "views/assets/integrated_application.js": _VIEW_JS + "\n",
    }


def integrated_application_block_html(payload: Mapping[str, Any]) -> str:
    if payload.get("schema_version") != BLOCK_VIEW_SCHEMA:
        raise IntegratedApplicationVisualizationError(
            "integrated block view schema changed"
        )
    shard = payload.get("shard")
    source = payload.get("source_identity")
    if not isinstance(shard, Mapping) or not isinstance(source, Mapping):
        raise IntegratedApplicationVisualizationError(
            "integrated block view is incomplete"
        )
    title = html.escape(
        f"{shard['case_id']} · {shard['bank_id']} · block {int(shard['block']):02d}"
    )
    catalog = {
        "schema_version": "v4.6.integrated_application.view_catalog.v1",
        "raw_shard_id": shard["raw_shard_id"],
        "payload_path": "payload.json",
        "payload_sha256": _digest(payload),
        "source_identity": source,
    }
    encoded = _script_json(catalog)
    is_study = source.get("scope") == "study"
    plot_view_box = "-48 0 456 360" if is_study else "0 0 360 360"
    plots = "".join(
        f'<svg id="plot-{coordinate}" class="plot" viewBox="{plot_view_box}" '
        f'role="img" aria-label="stored {coordinate.upper()} trajectory"></svg>'
        for coordinate in _COORDINATES
    )
    legend = ""
    if is_study:
        legend_entries = "".join(
            '<span style="white-space:nowrap"><span aria-hidden="true" '
            'style="display:inline-block;width:1.75rem;vertical-align:middle;'
            f'margin-right:.3rem;border-top:3px solid {color}"></span>'
            f"<code>{html.escape(arm_id)}</code></span>"
            for arm_id, color in _ARM_COLORS.items()
        )
        legend = (
            '\n<div class="plot-legend" aria-label="Trajectory arm legend" '
            'style="display:flex;align-items:center;flex-wrap:wrap;'
            'gap:.5rem 1rem;margin:.65rem 0 1rem">'
            f"<strong>Trajectory arms</strong>{legend_entries}</div>"
        )
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/><title>V4.6 · {title}</title>
<link rel="stylesheet" href="../../../../assets/integrated_application.css"/>
</head><body>
<p><a href="../../../../index.html">V4.6 integrated views</a></p><h1>{title}</h1>
<p class="banner">Stored canonical records only. Every selection retains all three arms,
failed cells, the prospectively frozen physical witness, and the separately labeled
observed terminal. True-scale and normalized plots use comparison-wide scales derived
in Python from
the complete declared three-arm set; browser code only dereferences stored packets.</p>
<div class="controls"><label>Task / column / policy
<select id="selection"></select></label>
<label>Arm<select id="arm"></select></label><label>
<input id="normalized" type="checkbox"/>
Separately normalized trajectory view</label></div>
<div class="plots">{plots}</div>{legend}
<h2>Linked planning, witness, and diagnostic packet</h2>
<pre id="packet">Loading stored payload…</pre>
<script id="integrated-catalog" type="application/json">{encoded}</script>
<script src="../../../../assets/integrated_application.js"></script></body></html>"""


def integrated_application_view_shard_paths(
    bank: Mapping[str, Any], *, scope: str
) -> dict[str, str]:
    """Return the frozen view topology aligned one-to-one with raw task blocks."""
    paths = {
        "view::asset::css": "views/assets/integrated_application.css",
        "view::asset::js": "views/assets/integrated_application.js",
        "view::index": "views/index.html",
    }
    for shard in integrated_task_shards(bank, scope=scope):
        prefix = f"view::{shard.shard_id}"
        root = f"views/cases/{shard.case_id}/{shard.bank_id}/{shard.block:02d}"
        paths[f"{prefix}::payload"] = f"{root}/payload.json"
        paths[f"{prefix}::html"] = f"{root}/index.html"
    return paths


def _view_index(shards: Sequence[IntegratedTaskShard]) -> str:
    links = "".join(
        '<li><a href="cases/'
        f"{html.escape(shard.case_id)}/{html.escape(shard.bank_id)}/"
        f'{shard.block:02d}/index.html">{html.escape(shard.case_id)} · '
        f"{html.escape(shard.bank_id)} · {shard.block:02d}</a></li>"
        for shard in shards
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/>'
        '<title>V4.6 integrated views</title><link rel="stylesheet" '
        'href="assets/integrated_application.css"/></head><body>'
        "<h1>V4.6 canonical integrated views</h1><p>Stored records only; failed and "
        f"non-success outcomes remain selectable.</p><ul>{links}</ul></body></html>"
    )


def integrated_application_view_index(bank: Mapping[str, Any], *, scope: str) -> str:
    """Render the global index without retaining any block payloads."""
    return _view_index(integrated_task_shards(bank, scope=scope))


def build_integrated_application_view_shards(
    bank: Mapping[str, Any],
    *,
    scope: str,
    block_payloads: Mapping[str, Mapping[str, Any]],
) -> dict[str, tuple[str, Any]]:
    """Assemble writer-ready assets from independently built canonical blocks."""
    declared = integrated_task_shards(bank, scope=scope)
    expected = {shard.shard_id for shard in declared}
    if set(block_payloads) != expected:
        raise IntegratedApplicationVisualizationError(
            "integrated view block coverage differs from raw shard coverage"
        )
    result: dict[str, tuple[str, Any]] = {
        "view::asset::css": ("text", _VIEW_CSS + "\n"),
        "view::asset::js": ("text", _VIEW_JS + "\n"),
        "view::index": ("text", integrated_application_view_index(bank, scope=scope)),
    }
    for shard in declared:
        payload = block_payloads[shard.shard_id]
        stored = payload.get("shard")
        if (
            payload.get("schema_version") != BLOCK_VIEW_SCHEMA
            or not isinstance(stored, Mapping)
            or stored.get("raw_shard_id") != shard.shard_id
            or stored.get("task_ids") != list(shard.task_ids)
        ):
            raise IntegratedApplicationVisualizationError(
                "integrated block payload identity changed"
            )
        prefix = f"view::{shard.shard_id}"
        result[f"{prefix}::payload"] = ("compact_json", dict(payload))
        result[f"{prefix}::html"] = (
            "text",
            integrated_application_block_html(payload),
        )
    if set(result) != set(integrated_application_view_shard_paths(bank, scope=scope)):
        raise IntegratedApplicationVisualizationError(
            "integrated view topology changed"
        )
    return result


__all__ = [
    "BLOCK_VIEW_SCHEMA",
    "INSPECTOR_SCHEMA",
    "MAX_TRAJECTORY_POINTS",
    "MAX_VIEW_PAYLOAD_BYTES",
    "PROJECTION_PROFILE",
    "TRAJECTORY_VIEW_SCHEMA",
    "IntegratedApplicationVisualizationError",
    "build_integrated_application_block_view",
    "build_integrated_application_view_shards",
    "integrated_application_block_html",
    "integrated_application_view_assets",
    "integrated_application_view_index",
    "integrated_application_view_shard_paths",
    "verify_integrated_application_block_view",
]
