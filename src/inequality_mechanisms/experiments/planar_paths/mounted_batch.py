"""Batch lifts on the frozen mounted separable 2R operating branches."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

import numpy as np
from numpy.typing import ArrayLike, NDArray

from inequality_mechanisms.experiments.planar_paths.static_spatial import _axis_lift
from inequality_mechanisms.mechanisms.fourbar import (
    _ASSEMBLY_TOL,
    _SINGULAR_TOL,
    IndependentFourBars,
)
from inequality_mechanisms.mechanisms.gearbox import (
    EquivalentGearbox,
    FixedRatioGearbox,
)
from inequality_mechanisms.mechanisms.operating_branch import (
    _BOUNDS_TOL,
    BranchInverseError,
    OperatingBranch,
)
from inequality_mechanisms.mechanisms.output_mounting import MountedOutputMechanism
from inequality_mechanisms.spaces.output_space import AxisTopology

FloatArray = NDArray[np.float64]
Flags = NDArray[np.bool_]
Codes = NDArray[np.uint8]


class BatchStatus(IntEnum):
    """Branch-lift status, independent of the rank of the robot Jacobian."""

    VALID = 0
    NONFINITE_COORDINATE = 1
    OUTSIDE_CERTIFIED_INPUT = 2
    OUTSIDE_CERTIFIED_OUTPUT = 3
    INVERSE_UNRESOLVED = 4
    FORWARD_UNAVAILABLE = 5
    DIFFERENTIAL_UNAVAILABLE = 6
    FORWARD_RESIDUAL = 7


@dataclass(frozen=True, slots=True)
class MountedBatch:
    """One actuator and mounted forward witness per supplied row."""

    u: FloatArray
    q_forward: FloatArray
    diagonal_g: FloatArray
    status: Codes

    @property
    def valid(self) -> Flags:
        valid: Flags = self.status == BatchStatus.VALID
        return valid


def _points(value: ArrayLike, *, pose_atol: float) -> FloatArray:
    result = np.asarray(value, dtype=np.float64)
    if result.ndim != 2 or result.shape[1] != 2:
        raise ValueError("2R samples must have shape (n, 2)")
    if not np.isfinite(pose_atol) or pose_atol <= 0:
        raise ValueError("mounted pose tolerance must be finite and positive")
    return result


def _in_box(
    value: FloatArray, lower: tuple[float, ...], upper: tuple[float, ...]
) -> Flags:
    inside: Flags = np.all(
        (value >= np.asarray(lower) - _BOUNDS_TOL)
        & (value <= np.asarray(upper) + _BOUNDS_TOL),
        axis=1,
    )
    return inside


def _canonical_q(branch: OperatingBranch, q: FloatArray) -> FloatArray:
    """Follow the scalar chart rule without clipping to the certified box."""
    result = q.copy()
    for axis, output_axis in enumerate(branch.output_space.axes):
        if output_axis.topology == AxisTopology.BOUNDED_REVOLUTE:
            center = output_axis.chart_center
            result[:, axis] = center + (
                (q[:, axis] - center + np.pi) % (2 * np.pi) - np.pi
            )
        elif output_axis.topology != AxisTopology.PRISMATIC:
            raise ValueError("mounted batch does not represent this output topology")
    return result


def _authority(
    branch: OperatingBranch,
) -> tuple[FloatArray, FloatArray, FloatArray] | MountedOutputMechanism:
    """Get affine references or the supported mounted four-bar mechanism."""
    mechanism = branch.mechanism
    if mechanism.input_dim != 2 or mechanism.output_dim != 2:
        raise ValueError("mounted batch requires a 2R branch")
    if isinstance(mechanism, EquivalentGearbox):
        return (
            np.asarray(mechanism.ratios),
            np.asarray(mechanism.u_ref),
            np.asarray(mechanism.q_ref),
        )
    if isinstance(mechanism, FixedRatioGearbox):
        return np.asarray(mechanism.ratios), np.zeros(2), np.zeros(2)
    if isinstance(mechanism, MountedOutputMechanism) and isinstance(
        mechanism.native, IndependentFourBars
    ):
        return mechanism
    raise ValueError("unregistered mounted batch transmission")


def _fast_forward(
    branch: OperatingBranch,
    authority: tuple[FloatArray, FloatArray, FloatArray] | MountedOutputMechanism,
    u: FloatArray,
) -> tuple[FloatArray, FloatArray, Flags]:
    if isinstance(authority, tuple):
        ratios, u_ref, q_ref = authority
        q = _canonical_q(branch, q_ref + ratios * (u - u_ref))
        return q, np.broadcast_to(ratios, u.shape), np.ones(len(u), dtype=np.bool_)
    native = authority.native
    assert isinstance(native, IndependentFourBars)
    q_native = np.empty_like(u)
    gains = np.empty_like(u)
    resolved = np.ones(len(u), dtype=np.bool_)
    for axis, bar in enumerate(native.bars):
        theta = u[:, axis]
        k1, k2, k3 = bar.freudenstein_K
        a = -np.sin(theta)
        b = k1 - np.cos(theta)
        c = k2 * np.cos(theta) - k3
        radius_squared = a * a + b * b
        radius = np.sqrt(radius_squared)
        with np.errstate(divide="ignore", invalid="ignore"):
            phi = np.arctan2(a, b) + bar.branch * np.arccos(np.clip(c / radius, -1, 1))
            denominator = k1 * np.sin(phi) + np.sin(theta - phi)
            gain = (k2 * np.sin(theta) + np.sin(theta - phi)) / denominator
        q_native[:, axis] = phi
        gains[:, axis] = gain
        resolved &= (
            (radius_squared > _ASSEMBLY_TOL)
            & (np.abs(c) <= radius)
            & (np.abs(denominator) > _SINGULAR_TOL)
            & (np.sign(gain) == branch.certificate.monotonic_sign[axis])
        )
    return _canonical_q(branch, q_native - authority.q_offset_rad), gains, resolved


def _legal_gain(gain: FloatArray, branch: OperatingBranch) -> Flags:
    valid: Flags = np.all(
        np.isfinite(gain) & (np.sign(gain) == branch.certificate.monotonic_sign), axis=1
    )
    return valid


def _empty_result(n: int) -> MountedBatch:
    return MountedBatch(
        np.full((n, 2), np.nan),
        np.full((n, 2), np.nan),
        np.full((n, 2), np.nan),
        np.full(n, BatchStatus.NONFINITE_COORDINATE, dtype=np.uint8),
    )


def _scalar_one(
    branch: OperatingBranch,
    *,
    q_target: FloatArray | None,
    u: FloatArray,
    pose_atol: float,
) -> tuple[FloatArray | None, FloatArray | None, FloatArray | None, BatchStatus]:
    """Resolve ambiguous fast results through the certified scalar branch API."""
    if q_target is not None:
        try:
            u = np.asarray(branch.inverse(q_target), dtype=np.float64)
        except BranchInverseError:
            return None, None, None, BatchStatus.INVERSE_UNRESOLVED
    if not branch.contains_input(u):
        return None, None, None, BatchStatus.OUTSIDE_CERTIFIED_INPUT
    try:
        q = np.asarray(branch.forward(u), dtype=np.float64)
    except ValueError:
        return None, None, None, BatchStatus.FORWARD_UNAVAILABLE
    if not np.all(np.isfinite(q)) or not branch.contains_output(q):
        return None, None, None, BatchStatus.OUTSIDE_CERTIFIED_OUTPUT
    if q_target is not None and np.max(np.abs(q - q_target)) > pose_atol:
        return None, None, None, BatchStatus.FORWARD_RESIDUAL
    try:
        gain = np.diag(np.asarray(branch.jacobian(u), dtype=np.float64))
    except ValueError:
        return None, None, None, BatchStatus.DIFFERENTIAL_UNAVAILABLE
    if not _legal_gain(gain[None, :], branch)[0]:
        return None, None, None, BatchStatus.DIFFERENTIAL_UNAVAILABLE
    return u, q, gain, BatchStatus.VALID


def _evaluate(
    branch: OperatingBranch,
    samples: FloatArray,
    *,
    target_is_q: bool,
    pose_atol: float,
) -> MountedBatch:
    authority = _authority(branch)
    result = _empty_result(len(samples))
    finite = np.all(np.isfinite(samples), axis=1)
    cert = branch.certificate
    if target_is_q:
        in_source_domain = _in_box(samples, cert.output_lower, cert.output_upper)
        outside_status = BatchStatus.OUTSIDE_CERTIFIED_OUTPUT
    else:
        in_source_domain = _in_box(samples, cert.input_lower, cert.input_upper)
        outside_status = BatchStatus.OUTSIDE_CERTIFIED_INPUT
    result.status[finite & ~in_source_domain] = outside_status
    source_rows = np.flatnonzero(finite & in_source_domain)
    source = samples[source_rows]
    requested_q = source if target_is_q else None
    u = source.copy()
    feasible = np.ones(len(source), dtype=np.bool_)
    residual_atol = min(pose_atol, branch.residual_tol)
    if target_is_q:
        canonical_q = _canonical_q(branch, source)
        if isinstance(authority, tuple):
            ratios, u_ref, q_ref = authority
            # The certified affine inverse is anchored at its lower U corner.
            u0 = np.asarray(cert.input_lower)
            q0 = q_ref + ratios * (u0 - u_ref)
            u = u0 + (canonical_q - q0) / ratios
        else:
            native = authority.native
            assert isinstance(native, IndependentFourBars)
            q_native = canonical_q + authority.q_offset_rad
            for axis, bar in enumerate(native.bars):
                u[:, axis], _, good = _axis_lift(
                    bar,
                    q_native[:, axis],
                    cert.input_lower[axis],
                    cert.input_upper[axis],
                    residual_atol,
                )
                feasible &= good
    fast_q, gain, ff_valid = _fast_forward(branch, authority, u)
    feasible &= (
        ff_valid
        & _in_box(u, cert.input_lower, cert.input_upper)
        & _in_box(fast_q, cert.output_lower, cert.output_upper)
        & _legal_gain(gain, branch)
    )
    if requested_q is not None:
        feasible &= np.max(np.abs(fast_q - requested_q), axis=1) <= residual_atol
    accepted = source_rows[feasible]
    result.u[accepted] = u[feasible]
    result.q_forward[accepted] = fast_q[feasible]
    result.diagonal_g[accepted] = gain[feasible]
    result.status[accepted] = BatchStatus.VALID
    for index in np.flatnonzero(~feasible):
        direct_u, direct_q, direct_g, status = _scalar_one(
            branch,
            q_target=None if requested_q is None else requested_q[index],
            u=u[index],
            pose_atol=residual_atol,
        )
        target = source_rows[index]
        result.status[target] = status
        if status == BatchStatus.VALID:
            assert (
                direct_u is not None and direct_q is not None and direct_g is not None
            )
            result.u[target] = direct_u
            result.q_forward[target] = direct_q
            result.diagonal_g[target] = direct_g
    return result


def lift_mounted_q(
    branch: OperatingBranch, q: ArrayLike, *, pose_atol: float = 1e-9
) -> MountedBatch:
    """Recover certified U and the signed diagonal G for mounted Q rows."""
    return _evaluate(
        branch, _points(q, pose_atol=pose_atol), target_is_q=True, pose_atol=pose_atol
    )


def forward_mounted_u(
    branch: OperatingBranch, u: ArrayLike, *, pose_atol: float = 1e-9
) -> MountedBatch:
    """Map certified U rows to mounted Q with the signed diagonal G."""
    return _evaluate(
        branch, _points(u, pose_atol=pose_atol), target_is_q=False, pose_atol=pose_atol
    )
