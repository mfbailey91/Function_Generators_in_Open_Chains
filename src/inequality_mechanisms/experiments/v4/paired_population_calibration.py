"""V4.7 adjacent-resolution checks with exact attempted denominators."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

_MAX_COST_CHANGE = 0.02
_ZERO_COST_CHANGE = 1e-8
_MAX_NORMALIZED_ENDPOINT_CHANGE = 1e-3
_MAX_NORMALIZED_RMS_CHANGE = 1e-3
_MIN_PASSED_FRACTION = 0.95
_BOUNDARY_RANK_EVENTS = {
    "domain_boundary_exit",
    "transmission_rank_deficient",
    "inverse_unavailable",
    "path_undefined",
}

CellKey = tuple[str, str, str, str, str]


class PopulationCalibrationError(ValueError):
    """The retained calibration cells cannot establish a numerical comparison."""


@dataclass(frozen=True, slots=True)
class PopulationCalibrationObservation:
    """One attempted V4.7 calibration result with its frozen pairing key."""

    key: CellKey
    status: str
    regular: bool
    actuator_cost: float | None = None
    final_x: tuple[float, float] | None = None
    rms_error: float | None = None
    convergence_time: float | None = None


def _inventory(
    records: Sequence[PopulationCalibrationObservation],
    expected: Collection[CellKey],
) -> dict[CellKey, PopulationCalibrationObservation]:
    indexed = {record.key: record for record in records}
    if len(indexed) != len(records) or set(indexed) != set(expected):
        raise PopulationCalibrationError(
            "missing, duplicated, or unplanned calibration cell"
        )
    return indexed


def _finite_nonnegative(value: float | None, label: str) -> float:
    if (
        value is None
        or isinstance(value, bool)
        or not math.isfinite(value)
        or value < 0.0
    ):
        raise PopulationCalibrationError(
            f"an eligible {label} must be finite and nonnegative"
        )
    return value


def compare_population_calibration(
    coarse: Sequence[PopulationCalibrationObservation],
    fine: Sequence[PopulationCalibrationObservation],
    *,
    expected_keys: Collection[CellKey],
    column: str,
    length_scale: float = 2.0,
) -> dict[str, Any]:
    """Evaluate one adjacent-step comparison for a complete column matrix."""
    success = {"planning": "success", "tracking": "ok", "flow": "success"}
    if column not in success or not math.isfinite(length_scale) or length_scale <= 0.0:
        raise PopulationCalibrationError(
            "invalid numerical column or physical length scale"
        )
    if (
        not expected_keys
        or len(set(expected_keys)) != len(expected_keys)
        or any(key[3] != column for key in expected_keys)
    ):
        raise PopulationCalibrationError(
            "expected one nonempty frozen column inventory"
        )
    left = _inventory(coarse, expected_keys)
    right = _inventory(fine, expected_keys)
    by_disposition: Counter[str] = Counter()
    comparisons: list[dict[str, Any]] = []
    n_eligible = 0
    n_passed = 0
    for key in sorted(left):
        a, b = left[key], right[key]
        regular = a.regular and b.regular
        status_changed = a.status != b.status
        values: dict[str, float] = {}
        if status_changed:
            if column != "planning" and ({a.status, b.status} & _BOUNDARY_RANK_EVENTS):
                disposition = "boundary_or_rank_event"
            elif regular:
                disposition = "unexplained_regular_status_flip"
            else:
                disposition = "nonregular_status_flip"
        elif a.status != success[column]:
            disposition = "stable_failure"
        elif not regular:
            disposition = "nonregular_common_success"
        else:
            n_eligible += 1
            if column == "planning":
                a_cost = _finite_nonnegative(a.actuator_cost, "actuator cost")
                b_cost = _finite_nonnegative(b.actuator_cost, "actuator cost")
                difference = abs(b_cost - a_cost)
                relative = None if b_cost == 0.0 else difference / b_cost
                values["absolute_actuator_cost_change"] = difference
                if relative is not None:
                    values["relative_actuator_cost_change"] = relative
                passed = (
                    difference <= _ZERO_COST_CHANGE
                    if relative is None
                    else relative <= _MAX_COST_CHANGE
                )
            else:
                if (
                    a.final_x is None
                    or b.final_x is None
                    or not all(math.isfinite(item) for item in (*a.final_x, *b.final_x))
                ):
                    raise PopulationCalibrationError(
                        "an eligible endpoint position must be finite"
                    )
                x_delta = math.dist(a.final_x, b.final_x) / length_scale
                rms_change = (
                    abs(
                        _finite_nonnegative(a.rms_error, "RMS error")
                        - _finite_nonnegative(b.rms_error, "RMS error")
                    )
                    / length_scale
                )
                values.update(
                    normalized_endpoint_change=x_delta, normalized_rms_change=rms_change
                )
                passed = (
                    x_delta <= _MAX_NORMALIZED_ENDPOINT_CHANGE
                    and rms_change <= _MAX_NORMALIZED_RMS_CHANGE
                )
            n_passed += int(passed)
            disposition = (
                "within_tolerance" if passed else "numerical_resolution_changed"
            )
        by_disposition[disposition] += 1
        comparisons.append(
            {
                "key": list(key),
                "coarse_status": a.status,
                "fine_status": b.status,
                "regular_in_both": regular,
                "disposition": disposition,
                **values,
            }
        )
    fraction = n_passed / n_eligible if n_eligible else None
    passes = (
        fraction is not None
        and fraction >= _MIN_PASSED_FRACTION
        and by_disposition["unexplained_regular_status_flip"] == 0
    )
    maxima = {
        name: max(row[name] for row in comparisons if name in row)
        for name in (
            "absolute_actuator_cost_change",
            "relative_actuator_cost_change",
            "normalized_endpoint_change",
            "normalized_rms_change",
        )
        if any(name in row for row in comparisons)
    }
    return {
        "schema_version": "v4.7.population_calibration_comparison.v1",
        "column": column,
        "n_attempted": len(left),
        "n_regular_common_success": n_eligible,
        "n_within_tolerance": n_passed,
        "fraction_of_regular_common_success_within_tolerance": fraction,
        "passes": passes,
        "counts": dict(sorted(by_disposition.items())),
        "maxima": maxima,
        "records": comparisons,
    }
