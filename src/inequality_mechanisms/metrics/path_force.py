"""Sampled force and arc-length measurements on a mounted planar 2R curve."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from typing import Any, cast

import numpy as np
from numpy.typing import ArrayLike, NDArray

from inequality_mechanisms.metrics.static_wrench import (
    NEAR_SINGULAR_CONDITION,
    WrenchStateStatus,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.transmission_geometry import DEFAULT_RANK_TOLERANCE_FACTOR

FloatArray = NDArray[np.float64]


def classify_ray(demand: float) -> dict[str, Any]:
    """Serialize a unit-force ray after applying the inherited direction policy."""
    if not math.isfinite(demand) or demand < 0.0:
        raise ValueError("effective unit force demand must be finite and nonnegative")
    return (
        {"status": "finite", "value": 1.0 / demand}
        if demand > 0.0
        else {"status": "unbounded_ideal_direction", "value": None}
    )


def _float_array(value: ArrayLike, name: str, ndim: int) -> FloatArray:
    result = np.asarray(value, dtype=np.float64)
    if result.ndim != ndim or len(result) == 0 or not np.all(np.isfinite(result)):
        raise ValueError(f"{name} must be a nonempty finite array of rank {ndim}")
    return result


class _DemandArc:
    """Physical Q length of a sampled, piecewise-linear demand profile."""

    def __init__(self, demand: FloatArray, segment_lengths: FloatArray) -> None:
        start, end = demand[:-1], demand[1:]
        lower, upper = np.minimum(start, end), np.maximum(start, end)
        self.total = float(np.sum(segment_lengths, dtype=np.float64))
        moving = segment_lengths > 0.0
        varying = moving & (upper > lower)
        constant = moving & (upper == lower)
        self._ramp_upper = upper[varying]
        self._ramp_width = (upper - lower)[varying]
        self._ramp_weight = segment_lengths[varying]
        self._constant_level = upper[constant]
        self._constant_weight = segment_lengths[constant]
        self._highest = float(np.max(upper[moving])) if np.any(moving) else 0.0

    def above(self, level: float, *, inclusive: bool = False) -> float:
        same_or_above = (
            self._constant_level >= level if inclusive else self._constant_level > level
        )
        with np.errstate(over="ignore"):
            proportion = np.clip(
                (self._ramp_upper - level) / self._ramp_width, 0.0, 1.0
            )
        return float(
            self._ramp_weight @ proportion
            + np.sum(self._constant_weight[same_or_above])
        )

    def capacity_quantile(self, quantile: float) -> dict[str, Any]:
        if self.total == 0.0:
            return {"status": "undefined_zero_q_arc", "value": None}
        target = quantile * self.total
        if self.above(0.0) < target:
            return classify_ray(0.0)
        if self.above(self._highest, inclusive=True) >= target:
            return classify_ray(self._highest)
        # P(C <= c) = P(h >= 1/c). Bisection in h does not manipulate
        # infinite capacities or assign positive Q mass to isolated points.
        lo, hi = 0.0, self._highest
        for _ in range(54):
            mid = lo + (hi - lo) / 2.0
            if mid == lo or mid == hi:
                break
            if self.above(mid, inclusive=True) >= target:
                lo = mid
            else:
                hi = mid
        return classify_ray(lo)


def _set_statuses(composite: FloatArray) -> list[str]:
    hi, lo = np.linalg.svd(composite, compute_uv=False).T
    tolerance = 2.0 * np.finfo(np.float64).eps * DEFAULT_RANK_TOLERANCE_FACTOR
    with np.errstate(divide="ignore", invalid="ignore"):
        status = np.where(
            lo <= tolerance * hi,
            WrenchStateStatus.UNBOUNDED_IDEAL_DIRECTION.value,
            np.where(
                hi / lo >= NEAR_SINGULAR_CONDITION,
                WrenchStateStatus.NEAR_SINGULAR.value,
                WrenchStateStatus.REGULAR.value,
            ),
        )
    return cast(list[str], status.tolist())


def bounded_arc_fraction(raw: float, segments: int) -> dict[str, float]:
    """Bound a ratio of nonnegative weighted segment sums with binary64 error.

    The rounded numerator terms cannot exceed their corresponding segment
    lengths since weights are in [0, 1]. Two nonnegative sums and the quotient
    have at most 2m+1 relevant rounding steps for m segments. Using machine
    epsilon in place of the smaller unit roundoff also covers the independently
    accumulated ramp/constant terms before their final addition.
    """
    if type(segments) is not int or segments < 1:
        raise ValueError("arc fraction requires a positive segment count")
    steps = (2 * segments + 2) * math.ulp(1.0)
    if steps >= 0.5 or not math.isfinite(raw) or raw < 0.0:
        raise ValueError("arc fraction lies outside the arithmetic bound")
    allowance = steps / (1.0 - steps)
    if raw - 1.0 > allowance:
        raise ValueError("arc fraction lies outside the arithmetic bound")
    return {"fraction": min(raw, 1.0), "raw_fraction": raw}


def summarize_path_force(
    u: ArrayLike,
    q: ArrayLike,
    x: ArrayLike,
    j_xu: ArrayLike,
    direction: ArrayLike,
    *,
    loads: Sequence[float],
    arc_quantile: float = 0.05,
    exact_endpoint_maps: ArrayLike | None = None,
    effort_box: ArrayLike = (1.0, 1.0),
    keep_samples: bool = False,
    bounded_fractions: bool = False,
) -> dict[str, Any]:
    """Measure path lengths, signed effort and ray load along common Q samples.

    The first/last force operands can come from the fixed task witnesses
    independently of the rounded coordinates held by an archive. Sampled
    extrema and Q arc statistics do not certify behavior between samples.
    """
    u_points = _float_array(u, "actuator path", 2)
    q_points = _float_array(q, "mounted path", 2)
    x_points = _float_array(x, "Cartesian path", 2)
    n = len(q_points)
    if any(points.shape != (n, 2) for points in (u_points, q_points, x_points)):
        raise ValueError("U, Q and X need the same number of planar samples")

    composite = _float_array(j_xu, "composite maps", 3)
    if composite.shape != (n, 2, 2):
        raise ValueError("expected one 2 by 2 composite map per sample")
    if exact_endpoint_maps is not None:
        endpoint_maps = _float_array(exact_endpoint_maps, "exact endpoint maps", 3)
        if endpoint_maps.shape != (2, 2, 2):
            raise ValueError("need exactly two exact endpoint maps")
        if n == 1 and not np.array_equal(endpoint_maps[0], endpoint_maps[1]):
            raise ValueError("a point route cannot have different endpoint maps")
        composite = composite.copy()
        composite[0], composite[-1] = endpoint_maps

    world = _float_array(direction, "world direction", 1)
    limits = _float_array(effort_box, "effort box", 1)
    if world.shape != (2,) or limits.shape != (2,) or np.any(limits <= 0.0):
        raise ValueError("expected a planar direction and two positive effort limits")
    norm = math.hypot(*world)
    if not math.isfinite(norm) or norm <= DIRECTION_EPS:
        raise ValueError("world force direction is undefined")
    if not (0.0 < arc_quantile <= 1.0) or any(
        not math.isfinite(load) or load <= 0.0 for load in loads
    ):
        raise ValueError("arc quantile must be in (0, 1] and loads positive and finite")

    signed = np.einsum("nki,k->ni", composite, world)
    raw_peak = np.max(np.abs(signed) / limits, axis=1)
    projections = np.abs(np.einsum("nki,k->ni", composite, world / norm))
    effective_axis = np.where(projections > DIRECTION_EPS, projections / limits, 0.0)
    demand = np.max(effective_axis, axis=1)
    weakest = int(np.argmax(demand))
    set_status = _set_statuses(composite)
    q_segments = np.linalg.norm(np.diff(q_points, axis=0), axis=1)
    arc = _DemandArc(demand, q_segments)
    lengths = {
        "u": float(np.sum(np.linalg.norm(np.diff(u_points, axis=0), axis=1))),
        "q": arc.total,
        "x": float(np.sum(np.linalg.norm(np.diff(x_points, axis=0), axis=1))),
    }

    def point(index: int) -> dict[str, Any]:
        effective = float(demand[index])
        capacity = classify_ray(effective)
        active: list[int] = (
            np.flatnonzero(effective_axis[index] == effective).tolist()
            if effective
            else []
        )
        return {
            "index": index % n,
            "q": q_points[index].tolist(),
            "u": u_points[index].tolist(),
            "x": x_points[index].tolist(),
            "direction": world.tolist(),
            "signed_effort": signed[index].tolist(),
            "peak_effort": float(raw_peak[index]),
            "unit_load_feasible": bool(raw_peak[index] <= 1.0),
            "effective_demand": effective,
            "capacity": capacity,
            "whole_set_status": set_status[index],
            "active_actuators": active,
        }

    fractions: list[dict[str, Any]] = []
    for load in loads:
        raw = arc.above(1.0 / load) / arc.total if arc.total > 0.0 else None
        measured: dict[str, Any] = {"load": float(load), "fraction": raw}
        if bounded_fractions:
            measured.update(
                bounded_arc_fraction(raw, len(q_segments))
                if raw is not None
                else {"raw_fraction": None}
            )
        fractions.append(measured)

    result = {
        "sample_count": n,
        "lengths": lengths,
        "start": point(0),
        "goal": point(-1),
        "first_weakest_point": point(weakest),
        "sampled_capacity_minimum": classify_ray(float(demand[weakest])),
        "worst_raw_unit_demand": float(np.max(raw_peak)),
        "unit_load_feasible_on_samples": bool(np.all(raw_peak <= 1.0)),
        "whole_set_status_counts": dict(Counter(set_status)),
        "ray_unbounded_sample_count": int(np.count_nonzero(demand == 0.0)),
        "arc_measure": "common Q polyline with linear effective demand per interval",
        "capacity_arc_quantile": {
            "probability": arc_quantile,
            **arc.capacity_quantile(arc_quantile),
        },
        "arc_fractions_below_load": fractions,
    }
    if keep_samples:
        result["samples"] = [
            {"q_arc": float(arclength), **point(index)}
            for index, arclength in enumerate(np.r_[0.0, np.cumsum(q_segments)])
        ]
    return result
