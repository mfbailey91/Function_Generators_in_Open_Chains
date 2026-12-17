"""Dimensionless signed slow-transfer losses on certified mounted 2R branches.

P03's outward branch and trigonometric intervals govern feasibility. The
energy and signed-work integrals use independent positive-weight quadrature.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, fields, replace
from enum import IntEnum
from functools import lru_cache

import numpy as np
from numpy.typing import ArrayLike, NDArray

from inequality_mechanisms.experiments.planar_paths.mounted_batch import lift_mounted_q
from inequality_mechanisms.experiments.planar_paths.travel_metrics import _q_geometry
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.mechanisms.fourbar import IndependentFourBars
from inequality_mechanisms.mechanisms.gearbox import (
    EquivalentGearbox,
    FixedRatioGearbox,
)
from inequality_mechanisms.mechanisms.output_mounting import MountedOutputMechanism
from inequality_mechanisms.metrics.edge_force_bounds import (
    Codes,
    EdgeBoundStatus,
    FloatArray,
    _chart_winding_proved,
    _down,
    _edge_intervals,
    _Gain,
    _gain_bounds,
    _Interval,
    _physical_endpoints,
    _point,
    _projection,
    _up,
)

Indices = NDArray[np.int64]
AxisPair = tuple[float, float]
WORK_BALANCE_ATOL = 2e-9
WORK_BALANCE_RTOL = 1e-9


class LossStatus(IntEnum):
    CERTIFIED_FEASIBLE = 0
    CERTIFIED_INFEASIBLE_RATE = 1
    CERTIFIED_INFEASIBLE_EFFORT = 2
    UNRESOLVED_LIMIT = 3
    UNRESOLVED_BRANCH = 4
    INVALID_DURATION = 5
    POWER_BALANCE_UNRESOLVED = 6


@dataclass(frozen=True, slots=True)
class LossModel:
    """Independent normalized rate and motor-effort constraints."""

    force_magnitude: float = 0.25
    winding: AxisPair = (1.0, 1.0)
    drag: AxisPair = (0.05, 0.05)
    effort_limits: AxisPair = (1.0, 1.0)
    rate_limits: AxisPair = (1.0, 1.0)

    def __post_init__(self) -> None:
        if not np.isfinite(self.force_magnitude) or self.force_magnitude < 0:
            raise ValueError("force magnitude must be finite and nonnegative")
        for values, positive in (
            (self.winding, False),
            (self.drag, False),
            (self.effort_limits, True),
            (self.rate_limits, True),
        ):
            arr = np.asarray(values, dtype=np.float64)
            if arr.shape != (2,) or np.any(~np.isfinite(arr) | (arr < 0)):
                raise ValueError(
                    "model parameters require finite nonnegative axis pairs"
                )
            if positive and np.any(arr == 0):
                raise ValueError("rate and effort limits must be positive")


@dataclass(frozen=True, slots=True)
class LossEvaluation:
    status: Codes
    branch_status: Codes
    duration: FloatArray
    copper: FloatArray
    drag: FloatArray
    total: FloatArray
    shaft_work: FloatArray
    external_work: FloatArray
    power_residual: FloatArray
    effort_upper: FloatArray
    rate_upper: FloatArray


def _scale(interval: _Interval, value: ArrayLike) -> _Interval:
    factor = np.asarray(value, dtype=np.float64)
    scaled = interval * _point(factor)
    return _Interval(
        np.where(factor == 0, 0.0, scaled.lo),
        np.where(factor == 0, 0.0, scaled.hi),
    )


def _rate_bounds(slope: _Interval, limits: AxisPair, *, inner: bool) -> FloatArray:
    operand = slope.absolute_limits()[1 if inner else 0].max(axis=1)
    positive = operand > 0.0
    with np.errstate(divide="ignore", invalid="ignore"):
        ratio = np.asarray(limits) / operand
    limit = (_down if inner else _up)(ratio)
    return np.asarray(np.min(np.where(positive, limit, np.inf), axis=1))


def _signed_halfplanes(
    constant: FloatArray,
    linear: FloatArray,
    limits: AxisPair,
    *,
    inner: bool,
) -> tuple[FloatArray, FloatArray]:
    """Intersect c + k r <= L in reciprocal duration r for each edge."""
    delta = _point(limits) - _point(constant)
    varying = linear != 0.0
    safe = np.where(varying, linear, 1.0)
    with np.errstate(over="ignore", invalid="ignore"):
        r0 = delta.divide_nonzero(_point(safe))
    max_speed = np.min(
        np.where(linear > 0, r0.lo if inner else r0.hi, np.inf), axis=(1, 2)
    )
    min_speed = np.max(
        np.where(linear < 0, r0.hi if inner else r0.lo, 0.0), axis=(1, 2)
    )
    steady_invalid = np.any(~varying & (constant > limits), axis=(1, 2))
    return min_speed, np.where(steady_invalid, -np.inf, max_speed)


def _effort_bounds(
    effort: _Interval, slope: _Interval, model: LossModel, *, inner: bool
) -> tuple[FloatArray, FloatArray]:
    load = _scale(effort, model.force_magnitude)
    drag = _scale(slope, model.drag)
    if inner:
        c = np.concatenate((load.hi, -load.lo), axis=1)
        v = np.concatenate((drag.hi, -drag.lo), axis=1)
    else:
        c = np.concatenate((load.lo, -load.hi), axis=1)
        v = np.concatenate((drag.lo, -drag.hi), axis=1)
    return _signed_halfplanes(c, v, model.effort_limits, inner=inner)


@dataclass(frozen=True, slots=True)
class LossMoments:
    """Compact Gauss moments and mounted branch statuses."""

    joint_length: FloatArray
    unit_force_norm: FloatArray
    slope_norm_squared: FloatArray
    parallel_slope: FloatArray
    perpendicular_slope: FloatArray
    unit_shaft_work: FloatArray
    unit_external_work: FloatArray
    branch_status: Codes


@dataclass(frozen=True, slots=True)
class LossEdges(LossMoments):
    """Reusable quadrature and interval cell data across scenarios."""

    effort: _Interval
    slope: _Interval
    point_count: int

    def qualify(self, model: LossModel) -> LossConstraints:
        """Prepare a reusable model-specific effort and rate envelope."""
        n = self.point_count
        safe = self.branch_status == EdgeBoundStatus.CERTIFIED
        selected = safe[:, None, None]
        effort = self.effort.where(selected, _point(0.0))
        slope = self.slope.where(selected, _point(0.0))
        inner_rate = _rate_bounds(slope, model.rate_limits, inner=True)
        outer_rate = _rate_bounds(slope[:, :n], model.rate_limits, inner=False)
        inner_effort = _effort_bounds(effort, slope, model, inner=True)
        outer_effort = _effort_bounds(effort[:, :n], slope[:, :n], model, inner=False)
        abs_slope = slope.absolute_limits()[1].max(axis=1)
        return LossConstraints(
            self,
            model,
            inner_rate,
            outer_rate,
            *inner_effort,
            *outer_effort,
            abs_slope,
            np.min(effort.lo, axis=1),
            np.max(effort.hi, axis=1),
        )

    def evaluate(
        self,
        durations: ArrayLike,
        model: LossModel,
        *,
        indices: ArrayLike | None = None,
    ) -> LossEvaluation:
        return self.qualify(model).evaluate(durations, indices=indices)

    def duration_window(self, model: LossModel) -> tuple[FloatArray, FloatArray]:
        return self.qualify(model).duration_window()


@dataclass(frozen=True, slots=True)
class LossConstraints:
    """Certified sufficient and necessary reciprocal timing inequalities."""

    edges: LossMoments
    model: LossModel
    inner_rate_high: FloatArray
    outer_rate_high: FloatArray
    inner_effort_low: FloatArray
    inner_effort_high: FloatArray
    outer_effort_low: FloatArray
    outer_effort_high: FloatArray
    abs_slope: FloatArray
    effort_min: FloatArray
    effort_max: FloatArray

    def duration_window(self) -> tuple[FloatArray, FloatArray]:
        """Conservative closed positive-duration interval for each edge."""
        rate_high = np.minimum(self.inner_rate_high, self.inner_effort_high)
        rate_low = self.inner_effort_low
        valid = (self.edges.branch_status == EdgeBoundStatus.CERTIFIED) & (
            (rate_high > 0) & (rate_high >= rate_low)
        )
        with np.errstate(divide="ignore", invalid="ignore"):
            lo = np.where(np.isposinf(rate_high), 0.0, _up(1.0 / rate_high))
            hi = np.where(rate_low <= 0.0, np.inf, _down(1.0 / rate_low))
        return np.where(valid, lo, np.inf), np.where(valid, hi, -np.inf)

    def evaluate(
        self, durations: ArrayLike, *, indices: ArrayLike | None = None
    ) -> LossEvaluation:
        """Evaluate a vector of indexed edges without revisiting their quadrature."""
        edge = self.edges
        idx = _selection(indices, len(edge.joint_length))
        dt = np.broadcast_to(
            np.asarray(durations, dtype=np.float64), (len(idx),)
        ).copy()
        zero_motion = edge.joint_length[idx] == 0.0
        valid_dt = np.isfinite(dt) & ((dt > 0.0) | ((dt == 0.0) & zero_motion))
        known_branch = edge.branch_status[idx] == EdgeBoundStatus.CERTIFIED
        reciprocal = np.zeros_like(dt)
        with np.errstate(over="ignore"):
            np.divide(1.0, dt, out=reciprocal, where=valid_dt & (dt > 0.0))
        r_lo = np.maximum(_down(reciprocal), 0.0)
        r_hi = np.where(reciprocal > 0.0, _up(reciprocal), 0.0)
        r_lo[zero_motion] = r_hi[zero_motion] = 0.0

        status = np.full(len(idx), LossStatus.UNRESOLVED_LIMIT, dtype=np.uint8)
        rate_fail = r_lo > self.outer_rate_high[idx]
        effort_fail = (r_hi < self.outer_effort_low[idx]) | (
            r_lo > self.outer_effort_high[idx]
        )
        feasible = (
            (r_hi <= self.inner_rate_high[idx])
            & (r_lo >= self.inner_effort_low[idx])
            & (r_hi <= self.inner_effort_high[idx])
        )
        status[feasible] = LossStatus.CERTIFIED_FEASIBLE
        status[effort_fail] = LossStatus.CERTIFIED_INFEASIBLE_EFFORT
        status[rate_fail] = LossStatus.CERTIFIED_INFEASIBLE_RATE
        status[~known_branch] = LossStatus.UNRESOLVED_BRANCH
        status[~valid_dt] = LossStatus.INVALID_DURATION

        alpha = np.asarray(self.model.winding)
        drag = np.asarray(self.model.drag)
        force = self.model.force_magnitude
        safe_dt = np.where(valid_dt, dt, 0.0)
        with np.errstate(over="ignore", invalid="ignore"):
            # Weighted orthogonal components make this sum of squares stable
            # when signed drag partially cancels the applied load.
            dt_root = np.sqrt(safe_dt)[:, None]
            safe_root = np.where(dt_root > 0.0, dt_root, 1.0)
            parallel = (
                force * edge.unit_force_norm[idx] * dt_root
                + drag * edge.parallel_slope[idx] / safe_root
            )
            transverse = drag * edge.perpendicular_slope[idx] / safe_root
            copper = ((parallel**2 + transverse**2) * alpha).sum(axis=1)
            drag_loss = (drag * edge.slope_norm_squared[idx] * reciprocal[:, None]).sum(
                axis=1
            )
            external_work = force * edge.unit_external_work[idx]
            shaft_work = force * edge.unit_shaft_work[idx] + drag_loss
            total = copper + drag_loss
            residual = shaft_work - (external_work + drag_loss)
            balanced = np.isclose(
                shaft_work,
                external_work + drag_loss,
                atol=WORK_BALANCE_ATOL,
                rtol=WORK_BALANCE_RTOL,
            )
            finite = np.isfinite(total) & np.isfinite(residual)
            status[(status == LossStatus.CERTIFIED_FEASIBLE) & ~(balanced & finite)] = (
                LossStatus.POWER_BALANCE_UNRESOLVED
            )

        # Report valid per-axis upper bounds. If the per-cell inequalities
        # certify a stricter limit than the single global interval, use it.
        effort = _scale(_Interval(self.effort_min[idx], self.effort_max[idx]), force)
        speed = _up(self.abs_slope[idx] * r_hi[:, None])
        motor = effort + _point(_up(drag * speed))
        low_motor = effort - _point(_up(drag * speed))
        effort_upper = np.maximum(np.abs(low_motor.lo), np.abs(motor.hi))
        certified = status == LossStatus.CERTIFIED_FEASIBLE
        speed[certified] = np.minimum(speed[certified], self.model.rate_limits)
        effort_upper[certified] = np.minimum(
            effort_upper[certified], self.model.effort_limits
        )
        speed[~known_branch | ~valid_dt] = np.inf
        effort_upper[~known_branch | ~valid_dt] = np.inf
        for array in (copper, drag_loss, total, shaft_work, external_work, residual):
            array[~valid_dt] = np.nan

        return LossEvaluation(
            status,
            edge.branch_status[idx],
            dt,
            copper,
            drag_loss,
            total,
            shaft_work,
            external_work,
            residual,
            effort_upper,
            speed,
        )


def _selection(indices: ArrayLike | None, size: int) -> Indices:
    if indices is None:
        return np.arange(size, dtype=np.int64)
    arr = np.asarray(indices)
    if (
        arr.dtype.kind not in "iu"
        or arr.ndim != 1
        or np.any(arr < 0)
        or np.any(arr >= size)
    ):
        raise ValueError("loss evaluation indices must be an in-range integer vector")
    return np.asarray(arr, dtype=np.int64)


@lru_cache(maxsize=8)
def _quadrature(order: int) -> tuple[FloatArray, FloatArray]:
    points, weights = np.polynomial.legendre.leggauss(order)
    return (1 + points) / 2, np.sqrt(weights / 2)


def _integral_terms(
    arm: AtlasArm,
    robot: Planar2R,
    a: FloatArray,
    b: FloatArray,
    direction: FloatArray,
    samples: int,
) -> tuple[
    FloatArray,
    FloatArray,
    FloatArray,
    FloatArray,
    FloatArray,
    FloatArray,
    NDArray[np.bool_],
]:
    times, roots = _quadrature(samples)
    delta = b - a
    q = a[:, None, :] + delta[:, None, :] * times[None, :, None]
    flat = q.reshape(-1, 2)
    lift = lift_mounted_q(arm.branch, flat)
    _, j = _q_geometry(robot, flat)
    gain = lift.diagonal_g.reshape(q.shape)
    unit_effort = (direction @ j).reshape(q.shape) * gain
    with np.errstate(divide="ignore", invalid="ignore"):
        slope = delta[:, None, :] / gain
        weighted_effort = unit_effort * roots[None, :, None]
        weighted_slope = slope * roots[None, :, None]
        f_norm = np.linalg.norm(weighted_effort, axis=1)
        direction_effort = np.divide(
            weighted_effort,
            f_norm[:, None, :],
            out=np.zeros_like(weighted_effort),
            where=f_norm[:, None, :] > 0.0,
        )
        parallel = np.sum(direction_effort * weighted_slope, axis=1)
        orthogonal = weighted_slope - parallel[:, None, :] * direction_effort
        v_norm_squared = np.sum(weighted_slope**2, axis=1)
        v_perpendicular = np.linalg.norm(orthogonal, axis=1)
        work = np.sum(weighted_effort * weighted_slope, axis=(1, 2))
    xa, _ = _q_geometry(robot, a)
    xb, _ = _q_geometry(robot, b)
    valid = np.all(lift.valid.reshape(len(a), samples), axis=1)
    return (
        f_norm,
        v_norm_squared,
        parallel,
        v_perpendicular,
        work,
        (xb - xa) @ direction,
        valid,
    )


def _interval_terms(
    arm: AtlasArm,
    robot: Planar2R,
    start: FloatArray,
    end: FloatArray,
    direction_2d: FloatArray,
    times: FloatArray,
) -> tuple[_Interval, _Interval, Codes]:
    q, q_sum, dq = _edge_intervals(start, end, times)
    gains = _gain_bounds(arm, q)
    first, _ = _projection(q[:, :, 0], _point(direction_2d), robot.L1)
    second, _ = _projection(q_sum, _point(direction_2d), robot.L2)
    return _compose_intervals(arm, gains, first + second, second, dq, len(times))


def _compose_intervals(
    arm: AtlasArm,
    gains: tuple[_Gain, _Gain],
    first: _Interval,
    second: _Interval,
    dq: _Interval,
    n: int,
) -> tuple[_Interval, _Interval, Codes]:
    """Keep signed motor coefficients before taking either actuator limit."""
    effort_lo, effort_hi, slope_lo, slope_hi = [], [], [], []
    for axis, (gain, projection) in enumerate(zip(gains, (first, second), strict=True)):
        value = gain.value
        product = (value[:, :, None] if value.lo.ndim else value) * projection
        delta = dq[:, axis, None]
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            movement = delta.divide_nonzero(value)
        stationary = (delta.lo == -np.nextafter(0.0, 1.0)) & (
            delta.hi == np.nextafter(0.0, 1.0)
        )
        shape = product.lo.shape[:2]
        slope_lo.append(np.broadcast_to(np.where(stationary, 0.0, movement.lo), shape))
        slope_hi.append(np.broadcast_to(np.where(stationary, 0.0, movement.hi), shape))
        effort_lo.append(product.lo[:, :, 0])
        effort_hi.append(product.hi[:, :, 0])
    status = np.maximum(*(np.max(gain.status, axis=1) for gain in gains))
    winding = _chart_winding_proved(arm, gains, dq, n)
    status[~winding & (status == EdgeBoundStatus.CERTIFIED)] = (
        EdgeBoundStatus.CHART_WINDING_UNRESOLVED
    )
    return (
        _Interval(np.stack(effort_lo, axis=2), np.stack(effort_hi, axis=2)),
        _Interval(np.stack(slope_lo, axis=2), np.stack(slope_hi, axis=2)),
        status,
    )


def prepare_loss_edges(
    arm: AtlasArm,
    q_from: ArrayLike,
    q_to: ArrayLike,
    direction: ArrayLike,
    *,
    edge_n_samples: int,
    chunk_size: int = 256,
) -> LossEdges:
    """Prepare admitted directed output-linear edges for any declared timing."""
    a, b = np.asarray(q_from, dtype=np.float64), np.asarray(q_to, dtype=np.float64)
    d = np.asarray(direction, dtype=np.float64)
    if a.ndim != 2 or a.shape[1] != 2 or a.shape != b.shape:
        raise ValueError("edge endpoints require matching [edge, 2] arrays")
    if (
        d.shape != (2,)
        or not np.all(np.isfinite(d))
        or abs(np.linalg.norm(d) - 1) > 1e-12
    ):
        raise ValueError("force direction must be a finite planar unit vector")
    if edge_n_samples < 2 or chunk_size < 1:
        raise ValueError(
            "at least two quadrature nodes and one chunk element are required"
        )
    count, n = len(a), edge_n_samples
    has_finite_q = np.all(np.isfinite(a) & np.isfinite(b), axis=1)
    cert = arm.branch.certificate
    in_q = np.all(
        (np.minimum(a, b) >= cert.output_lower)
        & (np.maximum(a, b) <= cert.output_upper),
        axis=1,
    )
    status = np.full(count, EdgeBoundStatus.NONFINITE_Q, dtype=np.uint8)
    status[has_finite_q & ~in_q] = EdgeBoundStatus.OUTSIDE_CERTIFIED_Q
    effort = _Interval(np.zeros((count, 2 * n - 1, 2)), np.zeros((count, 2 * n - 1, 2)))
    slope = _Interval(np.zeros_like(effort.lo), np.zeros_like(effort.hi))
    terms = [np.full((count, 2), np.nan) for _ in range(4)]
    shaft, external = np.full(count, np.nan), np.full(count, np.nan)
    result = LossEdges(
        joint_length=np.hypot(*(b - a).T),
        unit_force_norm=terms[0],
        slope_norm_squared=terms[1],
        parallel_slope=terms[2],
        perpendicular_slope=terms[3],
        unit_shaft_work=shaft,
        unit_external_work=external,
        branch_status=status,
        effort=effort,
        slope=slope,
        point_count=n,
    )
    mech = arm.branch.mechanism
    robot = arm.robot.kinematic_model
    supported = isinstance(mech, (EquivalentGearbox, FixedRatioGearbox)) or (
        isinstance(mech, MountedOutputMechanism)
        and isinstance(mech.native, IndependentFourBars)
    )
    if not supported or not isinstance(robot, Planar2R):
        status[has_finite_q] = EdgeBoundStatus.UNSUPPORTED_ARM
        return result
    admitted = np.flatnonzero(has_finite_q & in_q)
    if not len(admitted):
        return result
    endpoints, mapping = np.unique(
        np.concatenate((a[admitted], b[admitted])), axis=0, return_inverse=True
    )
    proven, known = _physical_endpoints(arm, endpoints)
    i0, i1 = mapping.reshape(2, -1)
    endpoint_proved = proven[i0] & proven[i1]
    endpoint_known = known[i0] & known[i1]
    times = np.linspace(0.0, 1.0, n)
    for begin in range(0, len(admitted), chunk_size):
        part = slice(begin, begin + chunk_size)
        ix = admitted[part]
        f, v, fp, vt, work, ext, nominal = _integral_terms(
            arm, robot, a[ix], b[ix], d, n
        )
        for storage, rows in zip(terms, (f, v, fp, vt), strict=True):
            storage[ix] = rows
        shaft[ix], external[ix] = work, ext
        e, s, codes = _interval_terms(arm, robot, a[ix], b[ix], d[None, :], times)
        codes[~endpoint_proved[part] & (codes == EdgeBoundStatus.CERTIFIED)] = (
            EdgeBoundStatus.ENDPOINT_U_BRACKET_UNRESOLVED
        )
        codes[~(endpoint_known[part] & nominal)] = (
            EdgeBoundStatus.ENDPOINT_LIFT_UNAVAILABLE
        )
        finite = np.all(
            np.isfinite(e.lo)
            & np.isfinite(e.hi)
            & np.isfinite(s.lo)
            & np.isfinite(s.hi),
            axis=(1, 2),
        )
        codes[~finite & (codes == EdgeBoundStatus.CERTIFIED)] = (
            EdgeBoundStatus.ENCLOSURE_ARITHMETIC_UNRESOLVED
        )
        status[ix] = codes
        effort.lo[ix], effort.hi[ix] = e.lo, e.hi
        slope.lo[ix], slope.hi[ix] = s.lo, s.hi
    return result


def prepare_loss_constraints(
    arm: AtlasArm,
    q_from: ArrayLike,
    q_to: ArrayLike,
    direction: ArrayLike,
    model: LossModel,
    *,
    edge_n_samples: int,
    batch_size: int = 2048,
    chunk_size: int = 256,
) -> LossConstraints:
    """Prepare one model with memory bounded by the declared edge batch."""
    return prepare_loss_constraints_many(
        arm,
        q_from,
        q_to,
        direction,
        [model],
        edge_n_samples=edge_n_samples,
        batch_size=batch_size,
        chunk_size=chunk_size,
    )[model]


def prepare_loss_constraints_many(
    arm: AtlasArm,
    q_from: ArrayLike,
    q_to: ArrayLike,
    direction: ArrayLike,
    models: Sequence[LossModel],
    *,
    edge_n_samples: int,
    batch_size: int = 1024,
    chunk_size: int = 256,
) -> dict[LossModel, LossConstraints]:
    """Share one Gauss and branch interval preparation across models.

    Each batch reduces the interval cells to reciprocal-duration envelopes
    before the next batch. Moment and inequality vectors stay in edge order.
    """
    if not models or batch_size < 1:
        raise ValueError("at least one model and a positive edge batch are required")
    a, b = np.asarray(q_from, dtype=np.float64), np.asarray(q_to, dtype=np.float64)
    if a.ndim != 2 or a.shape[1] != 2 or a.shape != b.shape:
        raise ValueError("edge endpoints require matching [edge, 2] arrays")
    moment_parts = []
    parts: dict[LossModel, list[LossConstraints]] = {model: [] for model in models}
    moment_names = tuple(field.name for field in fields(LossMoments))
    constraint_names = tuple(
        field.name
        for field in fields(LossConstraints)
        if field.name not in ("edges", "model")
    )
    for begin in range(0, max(len(a), 1), batch_size):
        selection = slice(begin, begin + batch_size)
        chunk = prepare_loss_edges(
            arm,
            a[selection],
            b[selection],
            direction,
            edge_n_samples=edge_n_samples,
            chunk_size=chunk_size,
        )
        moments = LossMoments(**{name: getattr(chunk, name) for name in moment_names})
        moment_parts.append(moments)
        for model, qualified in parts.items():
            qualified.append(replace(chunk.qualify(model), edges=moments))
        del chunk
    merged = LossMoments(
        **{
            name: np.concatenate([getattr(part, name) for part in moment_parts])
            for name in moment_names
        }
    )
    return {
        model: LossConstraints(
            merged,
            model,
            **{
                name: np.concatenate([getattr(part, name) for part in qualified])
                for name in constraint_names
            },
        )
        for model, qualified in parts.items()
    }
