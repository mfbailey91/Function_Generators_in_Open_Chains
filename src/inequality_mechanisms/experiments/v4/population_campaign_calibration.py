"""Calibration and heldout refinement over authenticated population phases."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from inequality_mechanisms.analysis.v4.population_outcomes import (
    population_calibration_observation,
)
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.paired_population_calibration import (
    CellKey,
    PopulationCalibrationObservation,
    compare_population_calibration,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    PopulationPhase,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    PopulationCampaign,
    PopulationCampaignError,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    load_population_result,
)


def phase_calibration_observations(
    campaign: PopulationCampaign,
    phase: PopulationPhase,
    *,
    config_digest: str,
    columns: Sequence[str],
    stop_requested: Callable[[], bool],
) -> dict[str, list[PopulationCalibrationObservation]]:
    """Read full trajectories and use the declared absolute physical witnesses."""
    task_rows = {
        row["task_id"]: row
        for corpus in campaign.tasks["banks"]
        for row in corpus["tasks"]
    }
    tasks = {
        name: IntegratedMotionTask.from_bank_row(row) for name, row in task_rows.items()
    }
    collected: dict[str, list[PopulationCalibrationObservation]] = {
        name: [] for name in columns
    }
    for cell, outcome, blobs in campaign.iter_phase(phase, config_digest=config_digest):
        if stop_requested():
            raise InterruptedError("stopped while checking population calibration")
        if cell.column_id in collected:
            result = load_population_result(
                cell, outcome, blobs, task_row=task_rows[cell.task_id]
            )
            collected[cell.column_id].append(
                population_calibration_observation(
                    cell,
                    status=str(outcome["status"]),
                    result=result,
                    task=tasks[cell.task_id],
                )
            )
    phase_counts = phase.counts()
    if any(len(rows) != phase_counts[name] for name, rows in collected.items()):
        raise PopulationCampaignError("calibration phase matrix is incomplete")
    return collected


def compare_calibration_observations(
    coarse: Mapping[str, Sequence[PopulationCalibrationObservation]],
    fine: Mapping[str, Sequence[PopulationCalibrationObservation]],
    *,
    columns: Sequence[str],
    pair_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Compare exact adjacent candidate records or the frozen heldout subset."""
    pairs = None if pair_ids is None else set(pair_ids)
    reports: dict[str, Any] = {}
    for column in columns:
        coarse_rows = [
            row for row in coarse[column] if pairs is None or row.key[0] in pairs
        ]
        fine_rows = fine[column]
        expected: list[CellKey] = [row.key for row in coarse_rows]
        if pairs is not None and {key[0] for key in expected} != pairs:
            raise PopulationCampaignError(
                "the fixed heldout refinement subset is incomplete"
            )
        reports[column] = compare_population_calibration(
            coarse_rows, fine_rows, expected_keys=expected, column=column
        )
    return reports


_REFINEMENT_METRICS = {
    "planning": ("planning_actuator_travel", "success", "actuator_cost"),
    "tracking": ("tracking_rms_error", "ok", "rms_error"),
    "flow": ("flow_convergence_time", "success", "convergence_time"),
}
_CONTRAST_ARMS = ("fourbar", "span_matched_gearbox")


def heldout_claim_sensitivity(
    campaign: PopulationCampaign,
    coarse: Mapping[str, Sequence[PopulationCalibrationObservation]],
    fine: Mapping[str, Sequence[PopulationCalibrationObservation]],
    *,
    production_estimands: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Compare fixed-subset discretization changes with each primary effect."""
    tasks = {
        row["task_id"]: row for bank in campaign.tasks["banks"] for row in bank["tasks"]
    }
    compare = {
        pair: campaign.allocation.stratum_of_pair[pair]
        for pair in campaign.allocation.heldout_refinement_pairs
    }
    samples: dict[tuple[str, str, str, str], list[tuple[float, float]]] = defaultdict(
        list
    )
    for column, (metric, success_status, field) in _REFINEMENT_METRICS.items():
        left = {row.key: row for row in coarse[column] if row.key[0] in compare}
        right = {row.key: row for row in fine[column]}
        if set(left) != set(right):
            raise PopulationCampaignError("heldout resolution cells differ")
        for key, first in left.items():
            pair_id, task_id, arm_id, _, policy = key
            if arm_id != _CONTRAST_ARMS[0]:
                continue
            mate = pair_id, task_id, _CONTRAST_ARMS[1], column, policy
            both_levels = (first, left[mate], right[key], right[mate])
            bank = tasks[task_id]["bank_id"]
            weight = float(tasks[task_id]["weight"])
            status_difference = (
                int(both_levels[2].status == success_status)
                - int(both_levels[3].status == success_status)
                - int(both_levels[0].status == success_status)
                + int(both_levels[1].status == success_status)
            )
            samples[bank, "task_success", policy, pair_id].append(
                (weight, float(abs(status_difference)))
            )
            if all(row.status == success_status for row in both_levels):
                coarsest_fourbar, coarsest_gearbox, finer_fourbar, finer_gearbox = (
                    float(getattr(row, field)) for row in both_levels
                )
                task = IntegratedMotionTask.from_bank_row(tasks[task_id])
                scale = (
                    math.dist(task.domain.lower, task.domain.upper)
                    if column == "planning"
                    else task.length_scale
                    if column == "tracking"
                    else 20.0
                )
                change = (
                    (finer_fourbar - finer_gearbox)
                    - (coarsest_fourbar - coarsest_gearbox)
                ) / scale
                samples[bank, metric, policy, pair_id].append((weight, abs(change)))
    out = []
    for report in production_estimands:
        claim_key = (
            str(report["bank_id"]),
            str(report["metric_id"]),
            str(report["policy_id"]),
        )
        group: dict[int, list[float]] = defaultdict(list)
        supports = []
        for pair, stratum in compare.items():
            valid = samples.get((*claim_key, pair), [])
            weight = math.fsum(w for w, _ in valid)
            supports.append(
                {"pair_id": pair, "stratum": stratum, "available_task_weight": weight}
            )
            if weight:
                group[stratum].append(math.fsum(w * v for w, v in valid) / weight)
        average = (
            math.fsum(math.fsum(values) / len(values) for values in group.values())
            / 4.0
            if len(group) == 4
            else None
        )
        magnitude = (
            None if report["estimate"] is None else abs(float(report["estimate"]))
        )
        if report["policy_id"] == "unit_task_direction":
            disposition = "no_timestep_or_grid_refinement"
        elif magnitude is None or average is None:
            disposition = "coverage_limited"
        elif average > 0.0 and average >= magnitude:
            disposition = "resolution_sensitive"
        else:
            disposition = "refinement_change_smaller_than_production_effect"
        out.append(
            {
                "bank_id": claim_key[0],
                "metric_id": claim_key[1],
                "policy_id": claim_key[2],
                "mean_absolute_paired_refinement_change": average,
                "production_effect_magnitude": magnitude,
                "status": disposition,
                "pair_support": supports,
            }
        )
    return out
