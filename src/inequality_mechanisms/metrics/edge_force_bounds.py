"""Outward directional effort enclosures for mounted planar output-linear edges."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import IntEnum
from fractions import Fraction
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

from inequality_mechanisms.experiments.planar_paths.mounted_batch import lift_mounted_q
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.mechanisms.fourbar import (
    _ASSEMBLY_TOL,
    _SINGULAR_TOL,
    IndependentFourBars,
)
from inequality_mechanisms.mechanisms.gearbox import (
    EquivalentGearbox,
    FixedRatioGearbox,
)
from inequality_mechanisms.mechanisms.output_mounting import MountedOutputMechanism
from inequality_mechanisms.metrics.static_wrench import NEAR_SINGULAR_CONDITION
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.transmission_geometry import DEFAULT_RANK_TOLERANCE_FACTOR

FloatArray = NDArray[np.float64]
Mask = NDArray[np.bool_]
Codes = NDArray[np.uint8]

_PI_LOW = float.fromhex("0x1.921fb54442d18p+1")
_PI_HIGH = math.nextafter(_PI_LOW, math.inf)


class EdgeBoundStatus(IntEnum):
    """Continuous edge certification outcomes, independent of robot Jacobian rank."""

    CERTIFIED = 0
    NONFINITE_Q = 1
    OUTSIDE_CERTIFIED_Q = 2
    UNSUPPORTED_ARM = 3
    ENDPOINT_LIFT_UNAVAILABLE = 4
    ENDPOINT_U_BRACKET_UNRESOLVED = 5
    INVERSE_DISCRIMINANT_UNRESOLVED = 6
    FORWARD_DENOMINATOR_UNRESOLVED = 7
    BRANCH_SIGN_MISMATCH = 8
    FORWARD_ASSEMBLY_UNRESOLVED = 9
    ENCLOSURE_ARITHMETIC_UNRESOLVED = 10
    CHART_WINDING_UNRESOLVED = 11


@dataclass(frozen=True, slots=True)
class EdgeEffortBounds:
    """Bounds on each directional maximum, indexed [edge, direction].

    An unresolved edge has optimistic lower bound zero, conservative upper
    bound infinity, and a typed geometry reason. The sampled fields retain
    a separate view of the represented effort wherever that mesh succeeds.
    """

    lower: FloatArray
    upper: FloatArray
    status: Codes
    sampled_max: FloatArray
    sampled_rank_deficient: Mask
    sampled_near_singular: Mask
    sampled_ideal: Mask
    sampled_complete: Mask

    @property
    def certified(self) -> Mask:
        mask: Mask = self.status == EdgeBoundStatus.CERTIFIED
        return mask


def _down(x: FloatArray) -> FloatArray:
    rounded: FloatArray = np.nextafter(x, -np.inf)
    return rounded


def _up(x: FloatArray) -> FloatArray:
    rounded: FloatArray = np.nextafter(x, np.inf)
    return rounded


@dataclass(frozen=True, slots=True)
class _Interval:
    lo: FloatArray
    hi: FloatArray

    def __add__(self, other: _Interval) -> _Interval:
        return _Interval(_down(self.lo + other.lo), _up(self.hi + other.hi))

    def __neg__(self) -> _Interval:
        return _Interval(-self.hi, -self.lo)

    def __sub__(self, other: _Interval) -> _Interval:
        return self + (-other)

    def __mul__(self, other: _Interval) -> _Interval:
        a, b = self.lo * other.lo, self.lo * other.hi
        c, d = self.hi * other.lo, self.hi * other.hi
        return _Interval(
            _down(np.minimum(np.minimum(a, b), np.minimum(c, d))),
            _up(np.maximum(np.maximum(a, b), np.maximum(c, d))),
        )

    def divide_nonzero(self, other: _Interval) -> _Interval:
        return self * _Interval(_down(1.0 / other.hi), _up(1.0 / other.lo))

    def square(self) -> _Interval:
        low, high = self.absolute_limits()
        return _Interval(np.maximum(_down(low * low), 0.0), _up(high * high))

    def absolute_limits(self) -> tuple[FloatArray, FloatArray]:
        a, b = np.abs(self.lo), np.abs(self.hi)
        return (
            np.where((self.lo <= 0.0) & (self.hi >= 0.0), 0.0, np.minimum(a, b)),
            np.maximum(a, b),
        )

    def where(self, predicate: Mask, fallback: _Interval) -> _Interval:
        return _Interval(
            np.where(predicate, self.lo, fallback.lo),
            np.where(predicate, self.hi, fallback.hi),
        )

    def __getitem__(self, key: Any) -> _Interval:
        return _Interval(self.lo[key], self.hi[key])


def _point(value: ArrayLike) -> _Interval:
    point = np.asarray(value, dtype=np.float64)
    return _Interval(point, point)


def _hull(left: _Interval, right: _Interval) -> _Interval:
    return _Interval(np.minimum(left.lo, right.lo), np.maximum(left.hi, right.hi))


def _enclose_fraction(value: Fraction) -> _Interval:
    rounded = float(value)
    exact_float = Fraction.from_float(rounded)
    lo = math.nextafter(rounded, -math.inf) if exact_float > value else rounded
    hi = math.nextafter(rounded, math.inf) if exact_float < value else rounded
    return _Interval(np.asarray(lo), np.asarray(hi))


_SIN_COEFFICIENTS = tuple(
    _enclose_fraction(Fraction((-1) ** power, math.factorial(2 * power + 1)))
    for power in range(10)
)
_COS_COEFFICIENTS = tuple(
    _enclose_fraction(Fraction((-1) ** power, math.factorial(2 * power)))
    for power in range(10)
)
_SIN_TAIL = float(_enclose_fraction(Fraction(1, math.factorial(21))).hi)
_COS_TAIL = float(_enclose_fraction(Fraction(1, math.factorial(20))).hi)


def _poly(coefficients: tuple[_Interval, ...], squared: _Interval) -> _Interval:
    value = coefficients[-1]
    for coefficient in reversed(coefficients[:-1]):
        value = coefficient + squared * value
    return value


def _trig(angle: _Interval) -> tuple[_Interval, _Interval]:
    """Bound sin and cos with quadrant reduction and outward Taylor arithmetic.

    Reduction uses a binary64 bracket of pi. The verification of |r|<=1
    makes the proposal of a quadrant nonauthoritative. The remainder bound
    follows Taylor's theorem including the first identically zero term.
    """
    quadrants = np.rint((0.5 * angle.lo + 0.5 * angle.hi) / (_PI_LOW / 2.0))
    # Keep extreme unsupported input away from any integer conversion or
    # overflow. The [-1, 1] image remains valid for those inputs.
    use = np.isfinite(quadrants) & (np.abs(quadrants) <= 2.0**26)
    k = np.where(use, quadrants, 0.0)
    half_pi = _Interval(np.asarray(_PI_LOW / 2), np.asarray(_PI_HIGH / 2))
    r = angle - _point(k) * half_pi
    use &= (r.lo >= -1.0) & (r.hi <= 1.0)
    r = r.where(use, _point(0.0))
    square = r.square()
    sin = r * _poly(_SIN_COEFFICIENTS, square)
    cos = _poly(_COS_COEFFICIENTS, square)
    sin = sin + _Interval(np.asarray(-_SIN_TAIL), np.asarray(_SIN_TAIL))
    cos = cos + _Interval(np.asarray(-_COS_TAIL), np.asarray(_COS_TAIL))
    quadrant = np.remainder(k, 4.0)
    sin_out = cos.where((quadrant == 1) | (quadrant == 3), sin)
    cos_out = (-sin).where((quadrant == 1) | (quadrant == 3), cos)
    range_all = _Interval(np.asarray(-1.0), np.asarray(1.0))
    return (
        (-sin_out).where(quadrant >= 2, sin_out).where(use, range_all),
        (-cos_out).where(quadrant >= 2, cos_out).where(use, range_all),
    )


@dataclass(frozen=True, slots=True)
class _Gain:
    value: _Interval
    derivative: _Interval
    status: Codes


def _fourbar_gain(
    q_native: _Interval,
    constants: tuple[float, float, float],
    forward_sign: int,
    monotonic_sign: int,
) -> _Gain:
    k1, k2, k3 = map(_point, constants)
    one, two = _point(1.0), _point(2.0)
    sine, cosine = _trig(q_native)
    r = one + k2.square() + two * k2 * cosine
    c = k1 * cosine + k3
    delta = r - c.square()
    root_known = (r.lo > 0.0) & (delta.lo > 0.0)
    r = r.where(root_known, one)
    delta = delta.where(root_known, one)
    n = _Interval(_down(np.sqrt(delta.lo)), _up(np.sqrt(delta.hi)))
    if forward_sign * monotonic_sign < 0:
        n = -n
    k_r = k1 * r - k2 * c
    k_c = one + k2 * cosine
    d = (k_r * sine + n * k_c).divide_nonzero(r)
    abs_d = d if forward_sign > 0 else -d
    pole = (abs_d.lo <= _SINGULAR_TOL) & (abs_d.hi >= -_SINGULAR_TOL)
    wrong_sign = abs_d.hi < -_SINGULAR_TOL
    weak_assembly = abs_d.square().lo <= _ASSEMBLY_TOL
    good = root_known & ~pole & ~wrong_sign & ~weak_assembly
    status = np.select(
        [~root_known, pole, wrong_sign, weak_assembly],
        [
            EdgeBoundStatus.INVERSE_DISCRIMINANT_UNRESOLVED,
            EdgeBoundStatus.FORWARD_DENOMINATOR_UNRESOLVED,
            EdgeBoundStatus.BRANCH_SIGN_MISMATCH,
            EdgeBoundStatus.FORWARD_ASSEMBLY_UNRESOLVED,
        ],
        default=EdgeBoundStatus.CERTIFIED,
    ).astype(np.uint8)
    d = d.where(good, one)
    g = n.divide_nonzero(d)
    # Differentiate on the same selected algebraic sheet with respect to q.
    r_prime = -(two * k2 * sine)
    c_prime = -(k1 * sine)
    n_prime = (r_prime - two * c * c_prime).divide_nonzero(two * n)
    e_prime = (
        (k1 * r_prime - k2 * c_prime) * sine
        + k_r * cosine
        + n_prime * k_c
        - n * k2 * sine
    )
    d_prime = (e_prime - d * r_prime).divide_nonzero(r)
    g_prime = (n_prime - g * d_prime).divide_nonzero(d)
    return _Gain(g, g_prime, status)


def _fourbar_endpoint_proof(
    q_native: _Interval,
    u: FloatArray,
    input_lo: float,
    input_hi: float,
    constants: tuple[float, float, float],
    forward_sign: int,
    monotonic_sign: int,
) -> Mask:
    """Prove the proposed crank root is in the accepted input chart."""
    k1, k2, k3 = map(_point, constants)
    sine_q, cosine_q = _trig(q_native)
    c = k1 * cosine_q + k3
    b = k2 + cosine_q
    # The nominal inverse is a bracket proposal only. Opposite residual
    # signs and the numerator sign establish a root on the selected sheet.
    proposal_width = 1e-6
    lower = np.maximum(u - proposal_width, input_lo)
    upper = np.minimum(u + proposal_width, input_hi)
    sl, cl = _trig(_point(lower))
    sr, cr = _trig(_point(upper))
    left, right = c - (sine_q * sl + b * cl), c - (sine_q * sr + b * cr)
    sine_u, cos_u = _trig(_Interval(lower, upper))
    numerator = b * sine_u - sine_q * cos_u
    if forward_sign * monotonic_sign < 0:
        left, right, numerator = -left, -right, -numerator
    proved: Mask = (
        (lower < upper) & (left.hi <= 0.0) & (right.lo >= 0.0) & (numerator.lo > 0.0)
    )
    return proved


def _affine_endpoint_proof(
    q: FloatArray,
    ratios: FloatArray,
    u_ref: FloatArray,
    q_ref: FloatArray,
    input_lo: FloatArray,
    input_hi: FloatArray,
) -> Mask:
    image = _point(u_ref) + (_point(q) - _point(q_ref)).divide_nonzero(_point(ratios))
    enclosure_valid = (image.lo >= input_lo) & (image.hi <= input_hi)
    ambiguous = ~enclosure_valid & (image.lo <= input_hi) & (image.hi >= input_lo)
    for row, axis in zip(*np.nonzero(ambiguous), strict=True):
        qv, ratio, ur, qr, lo, hi = (
            Fraction.from_float(float(value))
            for value in (
                q[row, axis],
                ratios[axis],
                u_ref[axis],
                q_ref[axis],
                input_lo[axis],
                input_hi[axis],
            )
        )
        enclosure_valid[row, axis] = lo <= ur + (qv - qr) / ratio <= hi
    valid: Mask = np.all(enclosure_valid, axis=-1)
    return valid


def _physical_endpoints(arm: AtlasArm, q: FloatArray) -> tuple[Mask, Mask]:
    branch = arm.branch
    mech = branch.mechanism
    cert = branch.certificate
    if isinstance(mech, (EquivalentGearbox, FixedRatioGearbox)):
        refs = (
            (mech.u_ref, mech.q_ref)
            if isinstance(mech, EquivalentGearbox)
            else (np.zeros(2), np.zeros(2))
        )
        proved = _affine_endpoint_proof(
            q,
            np.asarray(mech.ratios),
            np.asarray(refs[0]),
            np.asarray(refs[1]),
            np.asarray(cert.input_lower),
            np.asarray(cert.input_upper),
        )
        return proved, np.ones(len(q), dtype=np.bool_)
    assert isinstance(mech, MountedOutputMechanism)
    assert isinstance(mech.native, IndependentFourBars)
    lift = lift_mounted_q(branch, q)
    known = lift.valid
    proved = known.copy()
    for axis, bar in enumerate(mech.native.bars):
        native = _point(q[known, axis]) + _point(mech.q_offset_rad[axis])
        proved[known] &= _fourbar_endpoint_proof(
            native,
            lift.u[known, axis],
            cert.input_lower[axis],
            cert.input_upper[axis],
            bar.freudenstein_K,
            bar.branch,
            cert.monotonic_sign[axis],
        )
    return proved, known


def _gain_bounds(arm: AtlasArm, q: _Interval) -> tuple[_Gain, _Gain]:
    mech = arm.branch.mechanism
    if isinstance(mech, (EquivalentGearbox, FixedRatioGearbox)):
        status = np.zeros(q.lo.shape[:2], dtype=np.uint8)
        a, b = mech.ratios
        return _Gain(_point(float(a)), _point(0.0), status), _Gain(
            _point(float(b)), _point(0.0), status
        )
    assert isinstance(mech, MountedOutputMechanism)
    assert isinstance(mech.native, IndependentFourBars)
    cert = arm.branch.certificate
    results = tuple(
        _fourbar_gain(
            q[:, :, i] + _point(mech.q_offset_rad[i]),
            bar.freudenstein_K,
            bar.branch,
            cert.monotonic_sign[i],
        )
        for i, bar in enumerate(mech.native.bars)
    )
    return results[0], results[1]


def _edge_intervals(
    a: FloatArray, b: FloatArray, times: FloatArray
) -> tuple[_Interval, _Interval, _Interval]:
    """Bound point and cell operands, preserving q1+q2 parameter correlation."""
    dq = _point(b) - _point(a)
    at_nodes = _point(a[:, None]) + dq[:, None] * _point(times[None, :, None])
    left_lo, right_hi = at_nodes.lo.copy(), at_nodes.hi.copy()
    for column, value in ((0, a), (-1, b)):
        left_lo[:, column] = value
        right_hi[:, column] = value
    nodes = _Interval(left_lo, right_hi)
    q_sum = nodes[:, :, 0] + nodes[:, :, 1]

    def merge_cells(points: _Interval) -> _Interval:
        cells = _hull(points[:, :-1], points[:, 1:])
        return _Interval(
            np.concatenate((points.lo, cells.lo), axis=1),
            np.concatenate((points.hi, cells.hi), axis=1),
        )

    return merge_cells(nodes), merge_cells(q_sum), dq


def _projection(
    angle: _Interval,
    direction: _Interval,
    length: float,
) -> tuple[_Interval, _Interval]:
    sine, cosine = _trig(angle)
    sine, cosine = sine[:, :, None], cosine[:, :, None]
    x, y = direction[:, 0], direction[:, 1]
    scaled = _point(length)
    return (y * cosine - x * sine) * scaled, -(x * cosine + y * sine) * scaled


def _scalar_axis_bounds(
    gain: _Gain,
    axis_projection: _Interval,
    projection_prime_in_s: _Interval,
    dq_axis: _Interval,
    times: FloatArray,
) -> tuple[FloatArray, FloatArray]:
    n = len(times)
    # Affine-arm constants are scalar intervals. Nonlinear arrays store the
    # point witnesses first and then the edge subcell enclosures.
    value = gain.value
    g = value[:, :, None] if value.lo.ndim else value
    derivative = gain.derivative
    gp = derivative[:, n:, None] if derivative.lo.ndim else derivative
    effort = g * axis_projection
    point_lower, point_upper = effort[:, :n].absolute_limits()
    _, cell_upper = effort[:, n:].absolute_limits()
    rate = (
        gp * dq_axis[:, None, None] * axis_projection[:, n:]
        + (g[:, n:] if g.lo.ndim else g) * projection_prime_in_s
    )
    _, lip = rate.absolute_limits()
    monotone = (rate.lo >= 0.0) | (rate.hi <= 0.0)
    endpoint_peak = np.maximum(point_upper[:, :-1], point_upper[:, 1:])
    lefts, rights = _point(point_upper[:, :-1]), _point(point_upper[:, 1:])
    span = _point(times[1:]) - _point(times[:-1])
    cap = (_point(0.5) * (lefts + rights + _point(lip) * span[None, :, None])).hi
    # A monotone signed effort reaches its largest absolute value at an
    # endpoint. Otherwise use the smaller of two independent upper bounds.
    upper = np.minimum(cell_upper, np.where(monotone, endpoint_peak, cap))
    return np.max(point_lower, axis=1), np.max(upper, axis=1)


def _chart_winding_proved(
    arm: AtlasArm, g: tuple[_Gain, _Gain], dq: _Interval, n: int
) -> Mask:
    """Exclude a different 2*pi translate of the end root.

    Each proved endpoint crank is in the chart. A continuous inverse lift
    with smaller variation than the inter-chart gap must meet that same
    end witness, because every other candidate is at least one turn away.
    The proved monotonic sign then keeps the whole lift between endpoints.
    """
    cert = arm.branch.certificate
    result = np.ones(dq.lo.shape[0], dtype=np.bool_)
    if not isinstance(arm.branch.mechanism, MountedOutputMechanism):
        return result
    span = _point(cert.input_upper) - _point(cert.input_lower)
    interchart = _down(2.0 * _PI_LOW - span.hi)
    _, q_travel = dq.absolute_limits()
    for axis, gain in enumerate(g):
        min_gain, _ = gain.value[:, n:].absolute_limits()
        min_gain = np.min(min_gain, axis=1)
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            max_u_travel = _up(q_travel[:, axis] * _up(1.0 / min_gain))
        result &= max_u_travel < interchart[axis]
    return result


def _continuous(
    arm: AtlasArm,
    model: Planar2R,
    a: FloatArray,
    b: FloatArray,
    direction: FloatArray,
    times: FloatArray,
) -> tuple[FloatArray, FloatArray, Codes]:
    q, q_sum, dq = _edge_intervals(a, b, times)
    g1, g2 = _gain_bounds(arm, q)
    p1, p1_prime = _projection(q[:, :, 0], _point(direction), model.L1)
    p2, p2_prime = _projection(q_sum, _point(direction), model.L2)
    n = len(times)
    p1_prime = p1_prime[:, n:] * dq[:, None, 0, None]
    p2_prime = p2_prime[:, n:] * (dq[:, 0] + dq[:, 1])[:, None, None]
    l1, u1 = _scalar_axis_bounds(g1, p1 + p2, p1_prime + p2_prime, dq[:, 0], times)
    l2, u2 = _scalar_axis_bounds(g2, p2, p2_prime, dq[:, 1], times)
    status = np.maximum(np.max(g1.status, axis=1), np.max(g2.status, axis=1))
    continuity = _chart_winding_proved(arm, (g1, g2), dq, n)
    status[~continuity & (status == EdgeBoundStatus.CERTIFIED)] = (
        EdgeBoundStatus.CHART_WINDING_UNRESOLVED
    )
    lower, upper = np.maximum(l1, l2), np.maximum(u1, u2)
    arithmetic = np.any(
        ~np.isfinite(lower) | ~np.isfinite(upper) | (lower > upper), axis=1
    )
    status[arithmetic & (status == EdgeBoundStatus.CERTIFIED)] = (
        EdgeBoundStatus.ENCLOSURE_ARITHMETIC_UNRESOLVED
    )
    return lower, upper, status


def _nominal(
    arm: AtlasArm,
    model: Planar2R,
    a: FloatArray,
    b: FloatArray,
    directions: FloatArray,
    edge_n_samples: int,
) -> tuple[FloatArray, Mask, Mask, Mask, Mask]:
    count = edge_n_samples - 2
    interior = (np.arange(count, dtype=np.float64) + 0.5) / max(count, 1)
    times = np.r_[0.0, interior, 1.0]
    q = (1.0 - times[None, :, None]) * a[:, None] + times[None, :, None] * b[:, None]
    flat = q.reshape(-1, 2)
    lift = lift_mounted_q(arm.branch, flat)
    valid = lift.valid
    gains = np.where(valid[:, None], lift.diagonal_g, 0.0)
    q1, q2 = flat.T
    q12 = q1 + q2
    link2_x = model.L2 * np.cos(q12)
    link2_y = model.L2 * np.sin(q12)
    j_f = np.empty((len(flat), 2, 2), dtype=np.float64)
    j_f[:, 0, 0], j_f[:, 0, 1] = -model.L1 * np.sin(q1) - link2_y, -link2_y
    j_f[:, 1, 0], j_f[:, 1, 1] = model.L1 * np.cos(q1) + link2_x, link2_x
    j_xu = j_f * gains[:, None, :]
    sv1, sv2 = np.linalg.svd(j_xu, compute_uv=False).T
    factor = 2 * np.finfo(np.float64).eps * DEFAULT_RANK_TOLERANCE_FACTOR
    rank = sv2 <= factor * sv1
    with np.errstate(divide="ignore", invalid="ignore"):
        near = ~rank & (sv1 / sv2 >= NEAR_SINGULAR_CONDITION)
    rank_edge = (rank & valid).reshape(len(a), edge_n_samples).any(axis=1)
    near_edge = (near & valid).reshape(len(a), edge_n_samples).any(axis=1)
    raw = np.max(np.abs(np.einsum("nki,dk->ndi", j_xu, directions)), axis=2)
    complete = np.asarray(valid.reshape(len(a), edge_n_samples).all(axis=1))
    ideal = (
        ((raw <= DIRECTION_EPS) & valid[:, None])
        .reshape(len(a), edge_n_samples, len(directions))
        .any(axis=1)
    )
    sampled_max = raw.reshape(len(a), edge_n_samples, len(directions)).max(axis=1)
    sampled_max[~complete] = np.nan
    return sampled_max, rank_edge, near_edge, ideal, complete


def bound_output_linear_effort(
    arm: AtlasArm,
    q_from: ArrayLike,
    q_to: ArrayLike,
    directions: ArrayLike,
    *,
    edge_n_samples: int,
    chunk_size: int = 256,
) -> EdgeEffortBounds:
    """Enclose the largest actuator demand on each straight mounted Q segment.

    Outward bounds cover unit actuator effort with binary64 source parameters
    under the accepted bounded chart. The direction rows are the represented
    world-frame operands and must be unit to the inherited bank tolerance.
    Nominal replay uses staggered samples distinct from the point lower bounds.
    """
    a, b = np.asarray(q_from, dtype=np.float64), np.asarray(q_to, dtype=np.float64)
    d = np.atleast_2d(np.asarray(directions, dtype=np.float64))
    if a.ndim != 2 or a.shape != b.shape or a.shape[1] != 2:
        raise ValueError("edge endpoints require identical [edge, 2] arrays")
    if (
        d.ndim != 2
        or len(d) == 0
        or d.shape[1] != 2
        or not np.all(np.isfinite(d))
        or np.any(np.abs(np.linalg.norm(d, axis=1) - 1.0) > 1e-12)
    ):
        raise ValueError("directions require nonempty planar unit rows")
    if edge_n_samples < 2 or chunk_size < 1:
        raise ValueError("at least two samples and a positive chunk are required")
    count = len(a)
    shape = (count, len(d))
    result = EdgeEffortBounds(
        lower=np.zeros(shape),
        upper=np.full(shape, np.inf),
        status=np.full(count, EdgeBoundStatus.NONFINITE_Q, dtype=np.uint8),
        sampled_max=np.full(shape, np.nan),
        sampled_rank_deficient=np.zeros(count, dtype=np.bool_),
        sampled_near_singular=np.zeros(count, dtype=np.bool_),
        sampled_ideal=np.zeros(shape, dtype=np.bool_),
        sampled_complete=np.zeros(count, dtype=np.bool_),
    )
    finite = np.all(np.isfinite(a) & np.isfinite(b), axis=1)
    branch = arm.branch
    mech = branch.mechanism
    model = getattr(arm.robot, "kinematic_model", None)
    supported = isinstance(mech, (EquivalentGearbox, FixedRatioGearbox)) or (
        isinstance(mech, MountedOutputMechanism)
        and isinstance(mech.native, IndependentFourBars)
    )
    if not isinstance(model, Planar2R) or not supported:
        result.status[finite] = EdgeBoundStatus.UNSUPPORTED_ARM
        return result
    cert = branch.certificate
    lower, upper = np.asarray(cert.output_lower), np.asarray(cert.output_upper)
    in_q = np.all((np.minimum(a, b) >= lower) & (np.maximum(a, b) <= upper), axis=1)
    result.status[finite & ~in_q] = EdgeBoundStatus.OUTSIDE_CERTIFIED_Q
    admitted = np.flatnonzero(finite & in_q)
    if len(admitted) == 0:
        return result
    endpoints, endpoint_indices = np.unique(
        np.concatenate((a[admitted], b[admitted])), axis=0, return_inverse=True
    )
    endpoint_proved, endpoint_known = _physical_endpoints(arm, endpoints)
    pairs = endpoint_indices.reshape(2, -1)
    proven = np.all(endpoint_proved[pairs], axis=0)
    known = np.all(endpoint_known[pairs], axis=0)
    times = np.linspace(0.0, 1.0, edge_n_samples)
    for start in range(0, len(admitted), chunk_size):
        end = min(start + chunk_size, len(admitted))
        target = admitted[start:end]
        av, bv = a[target], b[target]
        chunk_lower, chunk_upper, status = _continuous(arm, model, av, bv, d, times)
        status[~proven[start:end] & (status == EdgeBoundStatus.CERTIFIED)] = (
            EdgeBoundStatus.ENDPOINT_U_BRACKET_UNRESOLVED
        )
        status[
            ~known[start:end]
            & (status == EdgeBoundStatus.ENDPOINT_U_BRACKET_UNRESOLVED)
        ] = EdgeBoundStatus.ENDPOINT_LIFT_UNAVAILABLE
        result.status[target] = status
        certifiable = status == EdgeBoundStatus.CERTIFIED
        result.lower[target[certifiable]] = chunk_lower[certifiable]
        result.upper[target[certifiable]] = chunk_upper[certifiable]
        (
            result.sampled_max[target],
            result.sampled_rank_deficient[target],
            result.sampled_near_singular[target],
            result.sampled_ideal[target],
            result.sampled_complete[target],
        ) = _nominal(arm, model, av, bv, d, edge_n_samples)
    return result
