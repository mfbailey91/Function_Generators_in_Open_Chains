"""Project verified V4.7 outcomes to the declared paired estimands."""

from __future__ import annotations

import itertools
import math
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from inequality_mechanisms.analysis.v4.paired_population import (
    PairTaskContrasts,
    analyze_paired_population,
)
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.paired_population_calibration import (
    PopulationCalibrationObservation,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationAllocation,
    PopulationCell,
    frozen_population_task_ids,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.velocity import NEAR_SINGULAR_CONDITION
from inequality_mechanisms.transmission_geometry import rank_report

_METRICS = {
    "planning": "planning_actuator_travel",
    "tracking": "tracking_rms_error",
    "force": "directional_force_log_ratio",
    "flow": "flow_convergence_time",
}
ProjectedKey = tuple[str, str, str]


class PopulationOutcomeError(ValueError):
    """The source outcomes do not form the expected physical comparison."""


@dataclass(frozen=True, slots=True)
class PopulationOutcome:
    """One typed outcome and its metric in original physical units."""

    status: str
    successful: bool
    measure: float | None
    physical_status: str | None


def _nonnegative(value: Any, name: str) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0.0:
        raise PopulationOutcomeError(f"{name} must be finite and nonnegative")
    return float(value)


def _project_outcome(
    column: str, status: str, result: Mapping[str, Any]
) -> PopulationOutcome:
    if column == "planning":
        success = status == "success"
        travel = (
            _nonnegative(result["objective_cost"], "actuator travel")
            if success
            else None
        )
        return PopulationOutcome(status, success, travel, None)
    if column == "tracking":
        success = status == "ok"
        rms = result["tracking"]["metrics"]["rms_cartesian_error"]
        return PopulationOutcome(
            status,
            success,
            _nonnegative(rms, "tracking RMS") if success else None,
            result["terminal_velocity"]["capability"]["status"],
        )
    if column == "force":
        effort = _nonnegative(
            result["unit_force_peak_effort_utilization"], "unit force effort"
        )
        value = result["directional_capacity"]["value"]
        return PopulationOutcome(
            status,
            status in ("finite", "unbounded") and effort <= 1.0,
            _nonnegative(value, "force capacity") if status == "finite" else None,
            result["whole_set_status"],
        )
    success = status == "success"
    elapsed = (
        _nonnegative(result["final_t"], "flow convergence time") if success else None
    )
    return PopulationOutcome(status, success, elapsed, result["boundary_scope"])


def _effect(
    fourbar: PopulationOutcome,
    gearbox: PopulationOutcome,
    *,
    column: str,
    task: IntegratedMotionTask,
    horizon: float,
) -> float | None:
    a, b = fourbar.measure, gearbox.measure
    if a is None or b is None:
        return None
    if column == "force":
        return math.log(a) - math.log(b) if min(a, b) > 0.0 else None
    if column == "planning":
        return (a - b) / math.dist(task.domain.lower, task.domain.upper)
    return (a - b) / (task.length_scale if column == "tracking" else horizon)


def analyze_population_outcomes(
    cells: Iterable[tuple[PopulationCell, Mapping[str, Any]]],
    *,
    task_bank: Mapping[str, Any],
    allocation: PopulationAllocation,
    cohort: Literal["production", "heldout"],
) -> dict[str, Any]:
    """Stream the exact physical and arm/policy joins before each pair-level mean."""
    if cohort not in ("production", "heldout"):
        raise PopulationOutcomeError(
            "only fixed production and heldout cohorts are analyzed"
        )
    ordered_tasks = frozen_population_task_ids(task_bank)
    task_to_bank: dict[str, str] = {}
    task_rows: dict[str, IntegratedMotionTask] = {}
    weights: dict[str, dict[str, float]] = {}
    for bank in task_bank["banks"]:
        bank_id = bank["bank_id"]
        weights[bank_id] = {
            row["task_id"]: float(row["weight"]) for row in bank["tasks"]
        }
        for row in bank["tasks"]:
            task_to_bank[row["task_id"]] = bank_id
            task_rows[row["task_id"]] = IntegratedMotionTask.from_bank_row(row)
    expected = set(itertools.product(FROZEN_MECHANISM_IDS, REQUIRED_POLICY_CELLS))
    contrasts: dict[ProjectedKey, list[PairTaskContrasts]] = defaultdict(list)
    status: dict[ProjectedKey, Counter[tuple[str, ...]]] = defaultdict(Counter)
    availability: dict[ProjectedKey, Counter[str]] = defaultdict(Counter)
    expected_pairs = allocation.pairs_by_cohort[cohort]
    pairs = itertools.groupby(cells, key=lambda item: item[0].pair_id)
    for expected_pair, (pair_id, pair_rows) in zip(expected_pairs, pairs, strict=True):
        if pair_id != expected_pair:
            raise PopulationOutcomeError("population pair order or identity changed")
        per_pair: dict[ProjectedKey, dict[str, float | None]] = defaultdict(dict)
        tasks = itertools.groupby(pair_rows, key=lambda item: item[0].task_id)
        for expected_task, (task_id, task_cells) in zip(
            ordered_tasks, tasks, strict=True
        ):
            if task_id != expected_task:
                raise PopulationOutcomeError(
                    "physical task is missing, reordered or swapped"
                )
            indexed: dict[tuple[str, tuple[str, str]], PopulationOutcome] = {}
            flow_horizons: set[float] = set()
            attempt_group: set[tuple[Any, ...]] = set()
            for cell, record in task_cells:
                key = cell.arm_id, (cell.column_id, cell.policy_id)
                if (
                    key not in expected
                    or key in indexed
                    or cell.cohort != cohort
                    or cell.stratum != allocation.stratum_of_pair[pair_id]
                    or record["cell_id"] != cell.cell_id
                    or record["cell"] != cell.to_dict()
                ):
                    raise PopulationOutcomeError(
                        "duplicate or mismatched paired outcome"
                    )
                attempt_group.add(
                    (cell.campaign_id, cell.resolution_id, cell.level, cell.seed)
                )
                result = record["result"]
                indexed[key] = _project_outcome(
                    cell.column_id, record["status"], result
                )
                if cell.column_id == "flow":
                    flow_horizons.add(float(result["spec"]["horizon"]))
            if (
                set(indexed) != expected
                or len(attempt_group) != 1
                or flow_horizons != {20.0}
            ):
                raise PopulationOutcomeError(
                    "incomplete or mixed three-arm policy inventory"
                )
            bank_id, task = task_to_bank[task_id], task_rows[task_id]
            for column, policy in REQUIRED_POLICY_CELLS:
                arms = tuple(
                    indexed[arm, (column, policy)] for arm in FROZEN_MECHANISM_IDS
                )
                fourbar, gearbox, _ = arms
                metric = _METRICS[column]
                estimand = bank_id, metric, policy
                effect = _effect(
                    fourbar, gearbox, column=column, task=task, horizon=20.0
                )
                per_pair[estimand][task_id] = effect
                per_pair[bank_id, "task_success", policy][task_id] = float(
                    int(fourbar.successful) - int(gearbox.successful)
                )
                status[estimand][tuple(arm.status for arm in arms)] += 1
                counts = availability[estimand]
                counts["attempted_tasks"] += 1
                counts["defined_continuous"] += int(effect is not None)
                counts["common_success"] += int(
                    fourbar.successful and gearbox.successful
                )
                counts["fourbar_only_success"] += int(
                    fourbar.successful and not gearbox.successful
                )
                counts["gearbox_only_success"] += int(
                    gearbox.successful and not fourbar.successful
                )
                counts["neither_success"] += int(
                    not fourbar.successful and not gearbox.successful
                )
                for name, observation in zip(FROZEN_MECHANISM_IDS, arms, strict=True):
                    if observation.physical_status is not None:
                        counts[f"{name}/{observation.physical_status}"] += 1
        for estimand, values in per_pair.items():
            contrasts[estimand].append(
                PairTaskContrasts(pair_id, allocation.stratum_of_pair[pair_id], values)
            )
    return {
        "schema_version": "v4.7.population_cohort_analysis.v1",
        "cohort": cohort,
        "task_bank_digest": task_bank["sha256"],
        "estimands": [
            analyze_paired_population(
                grouped,
                weights=weights[bank_id],
                bank_id=bank_id,
                metric_id=metric,
                policy_id=policy,
                cohort=cohort,
            )
            for (bank_id, metric, policy), grouped in sorted(contrasts.items())
        ],
        "policy_status": [
            {
                "bank_id": bank_id,
                "metric_id": metric,
                "policy_id": policy,
                "arm_order": list(FROZEN_MECHANISM_IDS),
                "denominators": dict(availability[bank_id, metric, policy]),
                "status_combinations": [
                    {"statuses": list(combination), "count": count}
                    for combination, count in sorted(combinations.items())
                ],
            }
            for (bank_id, metric, policy), combinations in sorted(status.items())
        ],
    }


def _regular_report(report: Mapping[str, Any]) -> bool:
    condition = report.get("condition_number")
    return (
        report["full_rank"] is True
        and condition is not None
        and condition < NEAR_SINGULAR_CONDITION
    )


def _regular_task_space(q: tuple[float, float]) -> bool:
    return _regular_report(rank_report(Planar2R().jacobian(q)).to_dict())


def population_calibration_observation(
    cell: PopulationCell,
    *,
    status: str,
    result: Mapping[str, Any],
    task: IntegratedMotionTask,
) -> PopulationCalibrationObservation:
    """Reduce verified full samples to one record for numeric refinement."""
    column = cell.column_id
    key = cell.pair_id, cell.task_id, cell.arm_id, column, cell.policy_id
    if task.task_id != cell.task_id:
        raise PopulationOutcomeError("calibration task identity changed")
    if column == "planning":
        # The raw actuator objective is defined on the certified planning chart,
        # including robot task-space singularities.
        return PopulationCalibrationObservation(
            key, status, True, actuator_cost=result["objective_cost"]
        )
    if column not in ("tracking", "flow"):
        raise PopulationOutcomeError("column has no integration refinement")
    tracking = column == "tracking"
    motion = result["tracking"] if tracking else result
    steps = motion["steps"]
    regular = _regular_task_space(task.q_goal if tracking else task.q_start) and all(
        _regular_report(report)
        for step in steps
        for report in step["rank_reports"].values()
    )
    rms = motion["metrics"]["rms_cartesian_error"] if tracking else None
    if not tracking and status == "success":
        states = motion["states"]
        errors = [math.dist(state["x"], task.x_goal) ** 2 for state in states]
        elapsed = motion["final_t"]
        if elapsed == 0.0:
            rms = math.sqrt(errors[0])
        else:
            interval_integrals = (
                0.5 * (left + right) * (later["t"] - earlier["t"])
                for left, right, earlier, later in zip(
                    errors[:-1], errors[1:], states[:-1], states[1:], strict=True
                )
            )
            rms = math.sqrt(math.fsum(interval_integrals) / elapsed)
    return PopulationCalibrationObservation(
        key,
        status,
        regular,
        final_x=tuple(motion["final_x"]),
        rms_error=rms,
        convergence_time=motion["final_t"]
        if not tracking and status == "success"
        else None,
    )
