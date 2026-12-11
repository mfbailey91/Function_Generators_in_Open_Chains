"""Unscaled V4.5 potential-flow policies in their declared coordinates."""

from __future__ import annotations

import math
from typing import cast

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.flows.records import (
    POLICY_IDS,
    POLICY_Q_EUCLIDEAN,
    POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE,
    POLICY_STATUS_AVAILABLE,
    POLICY_STATUS_COVARIANCE_UNAVAILABLE,
    POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE,
    POLICY_U_EUCLIDEAN,
    FlowPolicyEvaluation,
    IntegrationCoordinate,
    PolicyId,
    PotentialEvaluation,
)
from inequality_mechanisms.transmission_geometry import (
    KinematicGeometrySnapshot,
    pullback_covector,
    pushforward_vector,
    validate_positive_definite,
)


def _positive_gain(value: float) -> float:
    gain = float(value)
    if not math.isfinite(gain) or gain <= 0.0:
        raise ValueError("gain must be positive and finite")
    return gain


def _resolved_weight(
    snapshot: KinematicGeometrySnapshot,
    actuator_weight: ArrayLike | None,
    input_dim: int,
) -> np.ndarray:
    weight = np.asarray(
        snapshot.actuator_weight if actuator_weight is None else actuator_weight,
        dtype=np.float64,
    )
    if weight.shape != (input_dim, input_dim):
        raise ValueError(
            "actuator_weight must be square on U, got "
            f"{weight.shape} for U dimension {input_dim}"
        )
    validate_positive_definite(weight)
    return weight


def _resolved_limits(rate_limits: ArrayLike | None, input_dim: int) -> np.ndarray:
    limits = (
        np.ones(input_dim, dtype=np.float64)
        if rate_limits is None
        else np.asarray(rate_limits, dtype=np.float64)
    )
    if limits.shape != (input_dim,) or not np.all(np.isfinite(limits)):
        raise ValueError("rate_limits must be a finite U vector")
    if np.any(limits <= 0.0):
        raise ValueError("rate_limits must be strictly positive")
    return limits


def _unavailable(
    snapshot: KinematicGeometrySnapshot,
    *,
    policy_id: PolicyId,
    status: str,
) -> FlowPolicyEvaluation:
    return FlowPolicyEvaluation(
        policy_id=policy_id,
        integration_coordinate="u",
        status=status,
        actuator_rate_status=POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE,
        raw_coordinate_rate=None,
        commanded_coordinate_rate=None,
        raw_u_dot=None,
        commanded_u_dot=None,
        q_dot=None,
        x_dot=None,
        applied_scale=1.0,
        peak_rate_utilization=None,
        potential_derivative=None,
        predicted_potential_derivative=None,
        descent_identity_residual=None,
        rank_u_to_q=snapshot.rank_u_to_q,
    )


def evaluate_flow_policy(
    snapshot: KinematicGeometrySnapshot,
    potential: PotentialEvaluation,
    policy_id: str,
    *,
    gain: float = 1.0,
    actuator_weight: ArrayLike | None = None,
    rate_limits: ArrayLike | None = None,
) -> FlowPolicyEvaluation:
    """Evaluate one primary policy without scaling, damping, or pseudoinverse.

    Rank availability is taken from the inherited snapshot report.  A
    Q-Euclidean field remains available when its uniquely determined U-rate
    diagnostic is not; covariance does not.
    """
    if policy_id not in POLICY_IDS:
        raise ValueError(f"unknown policy_id {policy_id!r}")
    selected = cast(PolicyId, policy_id)
    k = _positive_gain(gain)
    j_g = np.asarray(snapshot.j_u_to_q, dtype=np.float64)
    j_f = np.asarray(snapshot.j_q_to_x, dtype=np.float64)
    j_xu = np.asarray(snapshot.j_u_to_x, dtype=np.float64)
    h = np.asarray(potential.gradient_q, dtype=np.float64)
    if j_g.ndim != 2 or j_f.ndim != 2 or j_xu.ndim != 2:
        raise ValueError("snapshot Jacobians must be matrices")
    n_q, n_u = j_g.shape
    if h.shape != (n_q,):
        raise ValueError(
            f"potential gradient shape {h.shape} does not match Q dimension {n_q}"
        )
    if j_f.shape[1] != n_q or j_xu.shape != (j_f.shape[0], n_u):
        raise ValueError("snapshot Jacobian dimensions are inconsistent")
    if not all(np.all(np.isfinite(item)) for item in (j_g, j_f, j_xu, h)):
        raise ValueError("snapshot policy inputs must be finite")
    if snapshot.rank_u_to_q.shape != (n_q, n_u):
        raise ValueError("inherited J_g rank-report shape is inconsistent")

    weight = _resolved_weight(snapshot, actuator_weight, n_u)
    limits = _resolved_limits(rate_limits, n_u)

    integration_coordinate: IntegrationCoordinate
    status = POLICY_STATUS_AVAILABLE
    actuator_rate_status = POLICY_STATUS_AVAILABLE
    u_dot: np.ndarray | None

    if selected == POLICY_Q_EUCLIDEAN:
        integration_coordinate = "q"
        q_dot = -k * h
        if n_q == n_u and snapshot.rank_u_to_q.full_rank:
            try:
                u_dot = np.linalg.solve(j_g, q_dot)
            except np.linalg.LinAlgError:
                u_dot = None
        else:
            u_dot = None
        if u_dot is None or not np.all(np.isfinite(u_dot)):
            u_dot = None
            status = POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE
            actuator_rate_status = POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE
        coordinate_rate = q_dot
        predicted = float(-k * np.dot(h, h))
    elif selected == POLICY_U_EUCLIDEAN:
        integration_coordinate = "u"
        pulled = pullback_covector(j_g, h)
        u_dot = np.linalg.solve(weight, -k * pulled)
        q_dot = pushforward_vector(j_g, u_dot)
        coordinate_rate = u_dot
        predicted = float(-k * np.dot(pulled, np.linalg.solve(weight, pulled)))
    else:
        integration_coordinate = "u"
        if n_q != n_u:
            return _unavailable(
                snapshot,
                policy_id=selected,
                status=POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE,
            )
        if not snapshot.rank_u_to_q.full_rank:
            return _unavailable(
                snapshot,
                policy_id=selected,
                status=POLICY_STATUS_COVARIANCE_UNAVAILABLE,
            )
        try:
            u_dot = np.asarray(np.linalg.solve(j_g, -k * h), dtype=np.float64)
        except np.linalg.LinAlgError:
            return _unavailable(
                snapshot,
                policy_id=selected,
                status=POLICY_STATUS_COVARIANCE_UNAVAILABLE,
            )
        q_dot = pushforward_vector(j_g, u_dot)
        coordinate_rate = u_dot
        predicted = float(-k * np.dot(h, h))

    x_dot = pushforward_vector(j_f, q_dot)
    derivative = float(np.dot(h, q_dot))
    utilization = (
        None if u_dot is None else float(np.max(np.abs(u_dot) / limits, initial=0.0))
    )
    u_tuple = None if u_dot is None else tuple(float(value) for value in u_dot)
    coordinate_tuple = tuple(float(value) for value in coordinate_rate)
    return FlowPolicyEvaluation(
        policy_id=selected,
        integration_coordinate=integration_coordinate,
        status=status,
        actuator_rate_status=actuator_rate_status,
        raw_coordinate_rate=coordinate_tuple,
        commanded_coordinate_rate=coordinate_tuple,
        raw_u_dot=u_tuple,
        commanded_u_dot=u_tuple,
        q_dot=tuple(float(value) for value in q_dot),
        x_dot=tuple(float(value) for value in x_dot),
        applied_scale=1.0,
        peak_rate_utilization=utilization,
        potential_derivative=derivative,
        predicted_potential_derivative=predicted,
        descent_identity_residual=float(derivative - predicted),
        rank_u_to_q=snapshot.rank_u_to_q,
    )


__all__ = ["evaluate_flow_policy"]
