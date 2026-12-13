"""Frozen-task, whole-mechanism inference for the V4.7 paired study."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np

_PRODUCTION_PER_STRATUM = 32
_HELDOUT_PER_STRATUM = 8
_N_STRATA = 4
_COVERAGE_PAIRS = 24
_COVERAGE_WEIGHT = 0.75
_BOOTSTRAP_SEED = 480704
_BOOTSTRAP_REPLICATES = 10_000
_DEFINED_REPLICATES_MIN = 9_900
_HALF_WIDTH_TARGET = {
    "planning_actuator_travel": 0.10,
    "tracking_rms_error": 0.005,
    "directional_force_log_ratio": 0.10,
    "flow_convergence_time": 0.10,
    "task_success": 0.05,
}


class PairedPopulationInferenceError(ValueError):
    """The paired input matrix or its prospective estimand is incomplete."""


@dataclass(frozen=True, slots=True)
class PairTaskContrasts:
    """One mechanism pair's attempted task contrasts for one estimand."""

    pair_id: str
    stratum: int
    contrasts: Mapping[str, float | None]


@dataclass(frozen=True, slots=True)
class PairContrast:
    """One available-weight-normalized contrast at the independent unit."""

    pair_id: str
    stratum: int
    available_task_weight: float
    n_defined_tasks: int
    n_attempted_tasks: int
    mean: float | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "pair_id": self.pair_id,
            "stratum": self.stratum,
            "available_task_weight": self.available_task_weight,
            "n_defined_tasks": self.n_defined_tasks,
            "n_attempted_tasks": self.n_attempted_tasks,
            "mean": self.mean,
        }


def pair_contrast(
    pair: PairTaskContrasts,
    weights: Mapping[str, float],
    *,
    require_complete_values: bool,
) -> PairContrast:
    """Renormalize the declared weights over defined paired task outcomes."""
    if not pair.pair_id or pair.stratum not in range(_N_STRATA):
        raise PairedPopulationInferenceError("invalid pair ID or stratum")
    if not weights or set(weights) != set(pair.contrasts):
        raise PairedPopulationInferenceError(
            "every frozen task requires an attempted paired cell"
        )
    if any(not math.isfinite(weight) or weight <= 0.0 for weight in weights.values()):
        raise PairedPopulationInferenceError(
            "task weights must be positive finite values"
        )
    if not math.isclose(math.fsum(weights.values()), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise PairedPopulationInferenceError(
            "the declared task corpus must have total weight one"
        )
    terms: list[float] = []
    retained_weights: list[float] = []
    for task_id in sorted(weights):
        value = pair.contrasts[task_id]
        if value is None:
            if require_complete_values:
                raise PairedPopulationInferenceError(
                    "success contrast must retain every attempted task"
                )
            continue
        if isinstance(value, bool) or not math.isfinite(value):
            raise PairedPopulationInferenceError(
                "undefined contrasts require a typed null"
            )
        if require_complete_values and value not in (-1.0, 0.0, 1.0):
            raise PairedPopulationInferenceError(
                "success contrast is the difference of two indicators"
            )
        weight = weights[task_id]
        retained_weights.append(weight)
        terms.append(weight * value)
    available = math.fsum(retained_weights)
    return PairContrast(
        pair.pair_id,
        pair.stratum,
        available,
        len(terms),
        len(weights),
        None if available == 0.0 else math.fsum(terms) / available,
    )


def _group_pairs(
    pairs: Sequence[PairTaskContrasts],
    *,
    weights: Mapping[str, float],
    expected_per_stratum: int,
    success: bool,
) -> tuple[list[PairContrast], ...]:
    if len({pair.pair_id for pair in pairs}) != len(pairs):
        raise PairedPopulationInferenceError("duplicate independent mechanism pair ID")
    grouped: tuple[list[PairContrast], ...] = tuple([] for _ in range(_N_STRATA))
    for pair in sorted(pairs, key=lambda p: p.pair_id):
        summary = pair_contrast(pair, weights, require_complete_values=success)
        grouped[summary.stratum].append(summary)
    if any(len(group) != expected_per_stratum for group in grouped):
        raise PairedPopulationInferenceError(
            "required mechanism allocation is incomplete"
        )
    return grouped


def _stratum_rows(grouped: Sequence[Sequence[PairContrast]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for index, group in enumerate(grouped):
        means = [pair.mean for pair in group if pair.mean is not None]
        records.append(
            {
                "stratum": index,
                "weight": 1.0 / _N_STRATA,
                "n_attempted_pairs": len(group),
                "n_defined_pairs": len(means),
                "n_pairs_meeting_task_weight": sum(
                    pair.available_task_weight >= _COVERAGE_WEIGHT for pair in group
                ),
                "mean_available_task_weight": math.fsum(
                    pair.available_task_weight for pair in group
                )
                / len(group),
                "mean": None if not means else math.fsum(means) / len(means),
            }
        )
    return records


def _overall(records: Sequence[Mapping[str, Any]]) -> float | None:
    means = [row["mean"] for row in records if row["mean"] is not None]
    return math.fsum(means) / _N_STRATA if len(means) == _N_STRATA else None


def _bootstrap(
    grouped: Sequence[Sequence[PairContrast]],
) -> tuple[list[int], int, tuple[float, float] | None]:
    """Resample complete pairs including undefined conditional pair means."""
    rng = np.random.Generator(np.random.PCG64(_BOOTSTRAP_SEED))
    stratum_replicates: list[np.ndarray] = []
    undefined_by_stratum: list[int] = []
    for group in grouped:
        means = np.array([np.nan if pair.mean is None else pair.mean for pair in group])
        draws = rng.integers(0, len(group), size=(_BOOTSTRAP_REPLICATES, len(group)))
        values = means[draws]
        available = np.isfinite(values)
        denominator = available.sum(axis=1)
        undefined_by_stratum.append(int(np.count_nonzero(denominator == 0)))
        stratum_replicates.append(
            np.divide(
                np.where(available, values, 0.0).sum(axis=1),
                denominator,
                out=np.full(_BOOTSTRAP_REPLICATES, np.nan),
                where=denominator > 0,
            )
        )
    matrix = np.stack(stratum_replicates, axis=1)
    valid = np.isfinite(matrix).all(axis=1)
    n_defined = int(np.count_nonzero(valid))
    if n_defined < _DEFINED_REPLICATES_MIN:
        return undefined_by_stratum, n_defined, None
    combined = matrix[valid].mean(axis=1)
    lower, upper = np.percentile(combined, (2.5, 97.5))
    return undefined_by_stratum, n_defined, (float(lower), float(upper))


def analyze_paired_population(
    pairs: Sequence[PairTaskContrasts],
    *,
    weights: Mapping[str, float],
    bank_id: str,
    metric_id: str,
    policy_id: str,
    cohort: Literal["production", "heldout"],
) -> dict[str, Any]:
    """Evaluate one fixed-corpus policy with production CIs kept separate."""
    if bank_id not in ("neutral", "application"):
        raise PairedPopulationInferenceError(
            "the neutral and application banks must stay separate"
        )
    if metric_id not in _HALF_WIDTH_TARGET or not policy_id:
        raise PairedPopulationInferenceError(
            "the estimand and policy must be prospectively named"
        )
    if cohort not in ("production", "heldout"):
        raise PairedPopulationInferenceError(
            "only completed production or heldout cohorts enter analysis"
        )
    production = cohort == "production"
    grouped = _group_pairs(
        pairs,
        weights=weights,
        expected_per_stratum=_PRODUCTION_PER_STRATUM
        if production
        else _HELDOUT_PER_STRATUM,
        success=metric_id == "task_success",
    )
    strata = _stratum_rows(grouped)
    result = {
        "schema_version": "v4.7.paired_population_estimand.v1",
        "cohort": cohort,
        "bank_id": bank_id,
        "metric_id": metric_id,
        "policy_id": policy_id,
        "contrast": "fourbar_minus_span_matched_gearbox",
        "independent_unit": "two_axis_mechanism_pair",
        "conditioning": "all_attempted_tasks"
        if metric_id == "task_success"
        else "defined_paired_task_rows",
        "n_pairs": len(pairs),
        "n_defined_pairs": sum(row["n_defined_pairs"] for row in strata),
        "strata": strata,
        "pairs": [pair.to_dict() for group in grouped for pair in group],
        "estimate": _overall(strata),
    }
    if not production:
        return {
            **result,
            "status": "heldout_descriptive",
            "primary_ci": None,
            "bootstrap": None,
        }

    undefined, n_defined, interval = _bootstrap(grouped)
    coverage_met = all(
        row["n_pairs_meeting_task_weight"] >= _COVERAGE_PAIRS for row in strata
    )
    retained_ci = interval if coverage_met else None
    half_width = (
        None if retained_ci is None else (retained_ci[1] - retained_ci[0]) / 2.0
    )
    target = _HALF_WIDTH_TARGET[metric_id]
    precision = (
        None
        if half_width is None
        else "precision_met"
        if half_width <= target
        else "precision_not_met"
    )
    return {
        **result,
        "status": "coverage_met" if retained_ci is not None else "coverage_limited",
        "min_pairs_per_stratum": _COVERAGE_PAIRS,
        "min_available_task_weight_per_pair": _COVERAGE_WEIGHT,
        "primary_ci": None if retained_ci is None else list(retained_ci),
        "half_width": half_width,
        "half_width_target": target,
        "precision_status": precision,
        "bootstrap": {
            "seed": _BOOTSTRAP_SEED,
            "replicates": _BOOTSTRAP_REPLICATES,
            "defined_replicates": n_defined,
            "undefined_replicates": _BOOTSTRAP_REPLICATES - n_defined,
            "undefined_by_stratum": undefined,
            "required_defined_replicates": _DEFINED_REPLICATES_MIN,
            "resampled_unit": "whole_mechanism_pair_within_stratum",
        },
    }
