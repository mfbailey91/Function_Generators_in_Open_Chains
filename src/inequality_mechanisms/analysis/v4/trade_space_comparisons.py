"""Exact, separate trade-space comparisons on common V4.6 physical tasks."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from inequality_mechanisms.analysis.v4.integrated_application import (
    join_integrated_task,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.metrics.velocity import _unit_direction

_PRIMARY_POLICIES = {
    "planning": "dijkstra",
    "tracking": "dls_0_05_uniform_scale",
    "force": "unit_task_direction",
    "flow": "u_euclidean",
}
TRADE_SPACE_AXES: dict[str, tuple[str, str]] = {
    "travel_and_force": ("actuator_travel", "directional_force_capacity"),
    "travel_and_tracking_demand": ("actuator_travel", "tracking_requested_peak"),
    "travel_and_tracking_error": ("actuator_travel", "tracking_cartesian_rms"),
    "tracking_error_and_flow_time": ("tracking_cartesian_rms", "flow_convergence_time"),
    "tracking_error_and_flow_travel": (
        "tracking_cartesian_rms",
        "flow_actuator_travel",
    ),
    "directional_velocity_and_force": (
        "directional_ray_speed",
        "directional_force_capacity",
    ),
}


class TradeSpaceComparisonError(ValueError):
    """A cross-column comparison lost a common physical witness or attempt."""


def _metric(
    values: Mapping[str, Any],
    *,
    name: str,
    measured: bool,
    unit: str,
    favorable: str,
    status: str,
    source_trial_id: str,
) -> dict[str, Any]:
    value = values[name] if measured else None
    if measured and (
        value is None
        or type(value) not in (int, float)
        or not math.isfinite(value)
        or value < 0.0
    ):
        raise TradeSpaceComparisonError(f"invalid retained finite metric: {name}")
    return {
        "value": value,
        "unit": unit,
        "favorable_direction": favorable,
        "status": status,
        "source_trial_id": source_trial_id,
    }


def _direction2(value: Any, *, label: str) -> tuple[float, float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
        or any(
            isinstance(component, bool)
            or type(component) not in (int, float)
            or not math.isfinite(component)
            for component in value
        )
    ):
        raise TradeSpaceComparisonError(f"{label} is not a finite planar direction")
    return float(value[0]), float(value[1])


def _witness(
    velocity: Mapping[str, Any],
    force: Mapping[str, Any],
    *,
    task_direction: Any,
) -> dict[str, Any]:
    for identity in ("u", "q", "x", "j_g", "j_f", "j_xu"):
        if velocity[identity] != force[identity]:
            raise TradeSpaceComparisonError(
                f"velocity and force witness {identity} changed"
            )
    declared = _direction2(task_direction, label="declared task direction")
    if force.get("direction") != list(declared):
        raise TradeSpaceComparisonError(
            "force direction differs from the declared task direction"
        )
    try:
        normalized = _unit_direction(declared, "task")
    except (TypeError, ValueError) as exc:
        raise TradeSpaceComparisonError(
            "declared task direction cannot be normalized"
        ) from exc
    if normalized is None:
        raise TradeSpaceComparisonError("declared task direction is zero")
    expected = float(normalized[0]), float(normalized[1])
    directions = velocity.get("directions")
    if not isinstance(directions, Mapping):
        raise TradeSpaceComparisonError("velocity task directions are missing")
    actual = _direction2(
        directions.get("task"),
        label="velocity task direction",
    )
    # The retained producer uses ``metrics.velocity._unit_direction``. Permit
    # only the inherited portable roundoff envelope from the V4.6 join.
    if math.dist(actual, expected) > 1e-12:
        raise TradeSpaceComparisonError(
            "velocity direction differs from normalized task direction"
        )
    return {
        "u": velocity["u"],
        "q": velocity["q"],
        "x": velocity["x"],
        "direction": force["direction"],
        "jacobian_xu": velocity["j_xu"],
        "rate_limits": velocity["rate_limits"],
        "effort_limits": force["actuator_effort_limits"],
        "raw_velocity_demand_semantics": "unit_task_direction",
    }


def build_integrated_trade_space_rows(
    trial_records: Sequence[Mapping[str, Any]],
    *,
    task_row: Mapping[str, Any],
    bank_digest: str,
    config_digest: str,
    case_id: str,
) -> tuple[dict[str, Any], ...]:
    """Join original records by physical task with all typed failures retained."""
    paired = join_integrated_task(
        trial_records,
        task_row=task_row,
        bank_digest=bank_digest,
        config_digest=config_digest,
        case_or_pair_id=case_id,
    )
    primaries = {
        (row["arm_id"], row["column_id"]): row
        for row in trial_records
        if _PRIMARY_POLICIES[row["column_id"]] == row["policy_id"]
    }
    rows = []
    for arm in FROZEN_MECHANISM_IDS:
        planning = primaries[arm, "planning"]
        track = primaries[arm, "tracking"]
        force = primaries[arm, "force"]
        flow = primaries[arm, "flow"]
        tracking = track["result"]["tracking"]
        velocity = track["result"]["terminal_velocity"]["capability"]
        force_result = force["result"]
        witness = _witness(
            velocity, force_result, task_direction=task_row.get("direction")
        )
        capacity = force_result["directional_capacity"]
        flow_result = flow["result"]
        track_code = str(track["status"])
        flow_code = str(flow["status"])
        track_measures = tracking["metrics"]
        metrics = {
            "actuator_travel": _metric(
                planning["result"],
                name="objective_cost",
                measured=planning["status"] == "success",
                unit="rad",
                favorable="lower",
                status=planning["status"],
                source_trial_id=planning["trial_id"],
            ),
            "tracking_requested_peak": _metric(
                track_measures,
                name="peak_rate_utilization_requested",
                measured=track_code == "ok",
                unit="fraction_of_unit_rate_box",
                favorable="lower",
                status=track_code,
                source_trial_id=track["trial_id"],
            ),
            "tracking_cartesian_rms": _metric(
                track_measures,
                name="rms_cartesian_error",
                measured=track_code == "ok",
                unit="link_length_unit",
                favorable="lower",
                status=track_code,
                source_trial_id=track["trial_id"],
            ),
            "directional_force_capacity": _metric(
                capacity,
                name="value",
                measured=capacity["status"] == "finite",
                unit="unit_actuator_effort_per_link_length",
                favorable="higher",
                status=capacity["status"],
                source_trial_id=force["trial_id"],
            ),
            "directional_ray_speed": _metric(
                velocity["directional_ray_speed"],
                name="task",
                measured=velocity["directional_ray_speed"]["task"] is not None,
                unit="link_length_unit_per_policy_second",
                favorable="higher",
                status=velocity["direction_status"]["task"],
                source_trial_id=track["trial_id"],
            ),
            "flow_convergence_time": _metric(
                flow_result,
                name="final_t",
                measured=flow_code == "success",
                unit="policy_second",
                favorable="lower",
                status=flow_code,
                source_trial_id=flow["trial_id"],
            ),
            "flow_actuator_travel": _metric(
                flow_result["metrics"],
                name="path_length_u",
                measured=flow_code == "success",
                unit="rad",
                favorable="lower",
                status=flow_code,
                source_trial_id=flow["trial_id"],
            ),
        }
        rows.append(
            {
                "schema_version": "v4.8.trade_space.arm_task.v1",
                "bank_id": paired["bank_id"],
                "task_id": paired["task_id"],
                "case_id": case_id,
                "arm_id": arm,
                "task_weight": paired["task_weight"],
                "task_bank_digest": bank_digest,
                "config_digest": config_digest,
                "policies": dict(_PRIMARY_POLICIES),
                "witness": witness,
                "physical_status": {
                    "velocity": velocity["status"],
                    "force": force_result["whole_set_status"],
                },
                "metrics": metrics,
                "partial_tracking_metrics": track_measures
                if track_code != "ok"
                else None,
                "partial_flow_metrics": flow_result["metrics"]
                if flow_code != "success"
                else None,
                "tracking_reference": {
                    "scale_anchor": tracking["scale_anchor_mechanism"],
                    "mode": tracking["scaling_mode"],
                    "speed": tracking["reference_speed"],
                    "path_id": tracking["path_id"],
                },
            }
        )
    return tuple(rows)


def trade_space_denominators(
    rows: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Count matched data availability separately for each bank, arm, and plot."""
    seen: set[tuple[str, str, str, str]] = set()
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        bank, case, task, arm = (
            str(row[name]) for name in ("bank_id", "case_id", "task_id", "arm_id")
        )
        key = bank, case, task, arm
        if key in seen or row["tracking_reference"]["mode"] != "common_physical":
            raise TradeSpaceComparisonError("duplicate or mixed cross-column task row")
        seen.add(key)
        for comparison_id, (left, right) in TRADE_SPACE_AXES.items():
            a, b = row["metrics"][left], row["metrics"][right]
            stratum = bank, arm, comparison_id
            counts = grouped.setdefault(
                stratum,
                {
                    "bank_id": bank,
                    "arm_id": arm,
                    "comparison_id": comparison_id,
                    "metric_ids": [left, right],
                    "n_attempted_tasks": 0,
                    "n_jointly_defined": 0,
                    "n_asymmetrically_defined": 0,
                    "n_neither_defined": 0,
                    "status_counts": {},
                },
            )
            counts["n_attempted_tasks"] += 1
            observed = sum(item["value"] is not None for item in (a, b))
            name = (
                "n_neither_defined",
                "n_asymmetrically_defined",
                "n_jointly_defined",
            )[observed]
            counts[name] += 1
            statuses = f"{a['status']}/{b['status']}"
            counts["status_counts"][statuses] = (
                counts["status_counts"].get(statuses, 0) + 1
            )
    return [grouped[key] for key in sorted(grouped)]


def select_integrated_examples(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Select the least stable-ID identity row and one per typed failure family."""
    ordered = sorted(
        rows,
        key=lambda row: (row["bank_id"], row["case_id"], row["task_id"], row["arm_id"]),
    )
    identity = next(
        (
            row
            for row in ordered
            if row["bank_id"] == "neutral" and row["arm_id"] == "identity_on_shared_q"
        ),
        None,
    )
    if identity is None:
        raise TradeSpaceComparisonError("the frozen neutral identity example is absent")
    failures: dict[tuple[str, str], dict[str, Any]] = {}
    for row in ordered:
        for metric_id, measurement in row["metrics"].items():
            if measurement["value"] is None:
                key = metric_id, measurement["status"]
                failures.setdefault(
                    key,
                    {
                        "metric_id": metric_id,
                        "status": measurement["status"],
                        "source_trial_id": measurement["source_trial_id"],
                        "bank_id": row["bank_id"],
                        "case_id": row["case_id"],
                        "task_id": row["task_id"],
                        "arm_id": row["arm_id"],
                    },
                )
        velocity = row["physical_status"]["velocity"]
        if velocity in ("near_singular", "bounded_zero_rank", "bounded_rank_deficient"):
            failures.setdefault(
                ("velocity_physical_rank", velocity),
                {
                    "metric_id": "directional_ray_speed",
                    "status": velocity,
                    "source_trial_id": row["metrics"]["directional_ray_speed"][
                        "source_trial_id"
                    ],
                    "bank_id": row["bank_id"],
                    "case_id": row["case_id"],
                    "task_id": row["task_id"],
                    "arm_id": row["arm_id"],
                },
            )
    return {
        "identity_control": dict(identity),
        "failure_or_resolution_sensitive": [failures[key] for key in sorted(failures)],
    }


def select_population_examples(
    geometry_bank: Mapping[str, Any],
    production_reports: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Select geometry medians before outcomes, then labeled extremes per estimand."""
    medians = []
    production_pair_strata: dict[str, int] = {}
    for expected, stratum in enumerate(geometry_bank["strata"]):
        if stratum["stratum"] != expected:
            raise TradeSpaceComparisonError("geometry descriptor strata were reordered")
        frozen = set(stratum["allocation"]["production"])
        ordered = [
            pair for pair in stratum["sorted_descriptor_members"] if pair in frozen
        ]
        if len(ordered) != 32 or len(set(ordered)) != len(ordered):
            raise TradeSpaceComparisonError(
                "pre-outcome production members are incomplete"
            )
        if set(production_pair_strata).intersection(ordered):
            raise TradeSpaceComparisonError("production pair occurs in two strata")
        production_pair_strata.update((pair, expected) for pair in ordered)
        medians.append(
            {
                "stratum": expected,
                "pair_id": ordered[(len(ordered) - 1) // 2],
                "eligible_geometry_pairs": len(ordered),
                "rule": "lower_descriptor_median_in_frozen_production_allocation",
            }
        )
    if len(medians) != 4:
        raise TradeSpaceComparisonError("the four frozen geometry strata are required")
    extremes = []
    scope_ids: set[tuple[str, str, str]] = set()
    for report in production_reports:
        scope = (
            str(report["bank_id"]),
            str(report["metric_id"]),
            str(report["policy_id"]),
        )
        identities = {row["pair_id"]: row["stratum"] for row in report["pairs"]}
        if (
            report["cohort"] != "production"
            or scope in scope_ids
            or len(report["pairs"]) != len(identities)
            or identities != production_pair_strata
        ):
            raise TradeSpaceComparisonError(
                "extreme selection received mixed or incomplete pairs"
            )
        scope_ids.add(scope)
        eligible = [row for row in report["pairs"] if row["mean"] is not None]
        selected = min(
            eligible,
            key=lambda row: (-abs(float(row["mean"])), str(row["pair_id"])),
            default=None,
        )
        extremes.append(
            {
                "bank_id": scope[0],
                "metric_id": scope[1],
                "policy_id": scope[2],
                "n_defined_pairs": len(eligible),
                "extreme_pair": selected,
            }
        )
    return {
        "stratum_median": medians,
        "largest_absolute_paired_effect": sorted(
            extremes,
            key=lambda row: (row["bank_id"], row["metric_id"], row["policy_id"]),
        ),
    }
