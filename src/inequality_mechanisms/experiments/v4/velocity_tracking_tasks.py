"""V4-406 reference tasks: explicit scaling and start-continuous paths.

This is a pure task-reference helper, NOT a tracking runner or evidence writer.
V4-405's accepted JSON and equality-checking loader remain unchanged.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from numbers import Real
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    read_json_text,
    strict_json,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_contract import (
    CANONICAL_REPO_ROOT,
    CONTRACT_SCHEMA,
    PATH_IDS,
    TASK_DURATION,
    load_tracking_contract,
)

CONVENTIONS_SCHEMA = "v4.4.velocity.tracking.task_conventions.v1"
CONVENTIONS_REL = Path("configs/v4/velocity_tracking_task_conventions_v1.json")
PRIMARY_MODE = "common_physical"
SECONDARY_MODE = "capability_normalized"
SCALE_ANCHOR = "identity_on_shared_q"
MODES = (PRIMARY_MODE, SECONDARY_MODE)


def default_tracking_task_conventions() -> dict[str, Any]:
    """Exact V4-406 overlay; never rewrite the accepted V4-405 base."""
    return {
        "schema_version": CONVENTIONS_SCHEMA,
        "extends_schema_version": CONTRACT_SCHEMA,
        "applies_from": "V4-406",
        "primary_mode": PRIMARY_MODE,
        "secondary_mode": SECONDARY_MODE,
        "scaling": {
            PRIMARY_MODE: {
                "reference_isotropic_speed_from": SCALE_ANCHOR,
                "scope": "shared_per_physical_start",
                "factor": 1.0,
            },
            SECONDARY_MODE: {
                "reference_isotropic_speed_from": "evaluated_mechanism",
                "scope": "per_mechanism_per_physical_start",
                "factor": 1.0,
            },
        },
        "trajectory": {
            "segment_length": "reference_speed_times_duration",
            "circle_ccw": {
                "center_offset_in_radius_units": [0.0, 1.0],
                "initial_tangent": [1.0, 0.0],
                "start_on_circle": True,
                "radius": "reference_speed_times_duration_over_2pi",
                "revolutions": 1,
                "direction": "ccw",
            },
        },
        "invalid_or_nonpositive_scale_failure_code": "path_undefined",
        "missing_scale_source_failure_code": "start_unavailable",
        "retain_ineligible_starts": True,
        "paired_same_trajectory_comparison_mode": PRIMARY_MODE,
        "required_tracking_provenance": [
            "scaling_mode",
            "scale_anchor_mechanism",
            "reference_isotropic_speed",
            "reference_speed",
            "path_length",
            "circle_radius",
            "start_identity",
            "path_id",
        ],
    }


def load_tracking_task_conventions(path: Path | None = None) -> dict[str, Any]:
    """Load an exact, separately versioned addendum to frozen V4-405."""
    source = CANONICAL_REPO_ROOT / CONVENTIONS_REL if path is None else Path(path)
    payload = read_json_text(source.read_text(encoding="utf-8"))
    expected = default_tracking_task_conventions()
    if strict_json(payload) != strict_json(expected):
        raise V4_4ArtifactError("V4-406 task-convention addendum mismatch")
    return expected


def load_effective_tracking_contract(
    *, base_path: Path | None = None, conventions_path: Path | None = None
) -> dict[str, Any]:
    """Mandatory V4-406+ contract entrypoint: validate BOTH locked files."""
    return {
        "v4_405": load_tracking_contract(base_path),
        "v4_406": load_tracking_task_conventions(conventions_path),
    }


def _positive_finite(value: Any) -> bool:
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    number = float(value)
    return math.isfinite(number) and number > 0.0


def _finite_coordinate(value: Any) -> bool:
    if not isinstance(value, Real) or isinstance(value, bool):
        return False
    return math.isfinite(float(value))


def tracking_reference_at(
    effective_contract: Mapping[str, Any],
    *,
    mode: str,
    mechanism_id: str,
    path_id: str,
    start_x: Sequence[float] | None,
    isotropic_speeds: Mapping[str, float],
    start_identity: Mapping[str, Any],
    t: float,
) -> dict[str, Any]:
    """Return an analytic mounted-X reference and an explicit typed outcome.

    The common mode uses the identity arm's r_iso at the SAME physical start;
    the normalized mode uses the evaluated mechanism's r_iso. The start is
    retained even when the selected speed is zero, nonfinite, or missing.
    Initial error is zero for every defined path, including the CCW circle.
    """
    base = effective_contract.get("v4_405")
    overlay = effective_contract.get("v4_406")
    if not isinstance(base, Mapping) or base.get("schema_version") != CONTRACT_SCHEMA:
        raise V4_4ArtifactError("V4-406 requires the V4-405 base contract")
    # The loader performs the expensive full-payload equality check once.
    if not isinstance(overlay, Mapping) or overlay.get("schema_version") != (
        CONVENTIONS_SCHEMA
    ):
        raise V4_4ArtifactError("V4-406 requires the task-convention addendum")
    if mode not in MODES:
        raise V4_4ArtifactError("unsupported tracking scaling mode")
    if mechanism_id not in FROZEN_MECHANISM_IDS:
        raise V4_4ArtifactError("unknown mechanism id")
    if path_id not in PATH_IDS:
        raise V4_4ArtifactError("unknown tracking path id")
    if not isinstance(start_identity, Mapping) or not all(
        key in start_identity for key in ("case_id", "q_sample_id", "grid_index")
    ):
        raise V4_4ArtifactError("exact retained start identity required")
    duration = base["timing"]["duration"]
    if duration != TASK_DURATION or base["paths"]["duration"] != duration:
        raise V4_4ArtifactError("tracking duration changed")
    if not _finite_coordinate(t) or not 0.0 <= t <= duration:
        raise V4_4ArtifactError("tracking reference time outside [0, T]")

    anchor = SCALE_ANCHOR if mode == PRIMARY_MODE else mechanism_id
    record: dict[str, Any] = {
        "failure_code": "ok",
        "scaling_mode": mode,
        "scale_anchor_mechanism": anchor,
        "reference_isotropic_speed": None,
        "reference_speed": None,
        "path_length": None,
        "circle_radius": None,
        "circle_center": None,
        "start_identity": dict(start_identity),
        "path_id": path_id,
        "t": float(t),
        "x_ref": None,
        "v_ff": None,
    }
    if start_x is None:
        record["failure_code"] = "start_unavailable"
        return record
    if len(start_x) != 2 or not all(_finite_coordinate(v) for v in start_x):
        record["failure_code"] = "snapshot_invalid"
        return record
    if anchor not in isotropic_speeds:
        record["failure_code"] = "start_unavailable"
        return record
    iso = isotropic_speeds[anchor]
    if not _positive_finite(iso):
        record["failure_code"] = "path_undefined"
        return record
    speed = float(iso) * float(overlay["scaling"][mode]["factor"])
    length = speed * duration
    if not math.isfinite(length) or length <= 0.0:
        record["failure_code"] = "path_undefined"
        return record

    x0, y0 = (float(v) for v in start_x)
    record.update(
        reference_isotropic_speed=float(iso),
        reference_speed=speed,
        path_length=length,
    )
    if path_id == "circle_ccw":
        radius = length / (2.0 * math.pi)
        angle = 2.0 * math.pi * float(t) / duration
        record["circle_radius"] = radius
        record["circle_center"] = [x0, y0 + radius]
        record["x_ref"] = [
            x0 + radius * math.sin(angle),
            y0 + radius * (1.0 - math.cos(angle)),
        ]
        record["v_ff"] = [speed * math.cos(angle), speed * math.sin(angle)]
    else:
        direction = base["paths"]["definitions"][path_id]["direction"]
        dx, dy = (float(v) for v in direction)
        record["x_ref"] = [x0 + speed * float(t) * dx, y0 + speed * float(t) * dy]
        record["v_ff"] = [speed * dx, speed * dy]
    if not all(math.isfinite(v) for v in (*record["x_ref"], *record["v_ff"])):
        record["failure_code"] = "path_undefined"
        record["x_ref"] = None
        record["v_ff"] = None
    return record


__all__ = [
    "CONVENTIONS_REL",
    "CONVENTIONS_SCHEMA",
    "MODES",
    "PRIMARY_MODE",
    "SCALE_ANCHOR",
    "SECONDARY_MODE",
    "default_tracking_task_conventions",
    "load_effective_tracking_contract",
    "load_tracking_task_conventions",
    "tracking_reference_at",
]
