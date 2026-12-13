"""Declared V4.5 Q-space and Cartesian potential families."""

from __future__ import annotations

import math
from typing import cast

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.flows.records import (
    POTENTIAL_IDS,
    POTENTIAL_PHI_Q,
    POTENTIAL_PHI_X,
    PotentialEvaluation,
    PotentialId,
)
from inequality_mechanisms.transmission_geometry import KinematicGeometrySnapshot


def _positive_finite(value: float, *, name: str) -> float:
    result = float(value)
    if not math.isfinite(result) or result <= 0.0:
        raise ValueError(f"{name} must be positive and finite")
    return result


def _matching_vectors(
    state: ArrayLike,
    goal: ArrayLike,
    *,
    state_name: str,
    goal_name: str,
) -> tuple[np.ndarray, np.ndarray]:
    state_array = np.asarray(state, dtype=np.float64)
    goal_array = np.asarray(goal, dtype=np.float64)
    if state_array.ndim != 1 or state_array.size == 0:
        raise ValueError(f"{state_name} must be a nonempty vector")
    if state_array.shape != goal_array.shape:
        raise ValueError(
            f"{goal_name} must match {state_name} shape {state_array.shape}, "
            f"got {goal_array.shape}"
        )
    if not np.all(np.isfinite(state_array)) or not np.all(np.isfinite(goal_array)):
        raise ValueError(f"{state_name} and {goal_name} must be finite")
    return state_array, goal_array


def evaluate_phi_q(
    q: ArrayLike,
    q_goal: ArrayLike,
    *,
    success_tolerance: float = 1e-3,
) -> PotentialEvaluation:
    """Evaluate ``Phi_Q = ||q-q_goal||^2 / 2`` and its Q-covector."""
    tolerance = _positive_finite(success_tolerance, name="success_tolerance")
    q_array, goal_array = _matching_vectors(
        q,
        q_goal,
        state_name="q",
        goal_name="q_goal",
    )
    error = q_array - goal_array
    error_norm = float(np.linalg.norm(error))
    return PotentialEvaluation(
        potential_id=cast(PotentialId, POTENTIAL_PHI_Q),
        value=float(0.5 * np.dot(error, error)),
        gradient_q=tuple(float(value) for value in error),
        error_vector=tuple(float(value) for value in error),
        error_norm=error_norm,
        normalized_error=error_norm,
        normalization_scale=1.0,
        goal_reached=error_norm <= tolerance,
    )


def evaluate_phi_x(
    x: ArrayLike,
    j_q_to_x: ArrayLike,
    x_goal: ArrayLike,
    *,
    length_scale: float,
    success_tolerance: float = 1e-3,
) -> PotentialEvaluation:
    """Evaluate the length-normalized Cartesian potential and Q-covector."""
    length = _positive_finite(length_scale, name="length_scale")
    tolerance = _positive_finite(success_tolerance, name="success_tolerance")
    x_array, goal_array = _matching_vectors(
        x,
        x_goal,
        state_name="x",
        goal_name="x_goal",
    )
    jacobian = np.asarray(j_q_to_x, dtype=np.float64)
    if jacobian.ndim != 2 or jacobian.shape[0] != x_array.size:
        raise ValueError(
            "j_q_to_x rows must match X dimension, got "
            f"{jacobian.shape} and {x_array.shape}"
        )
    if jacobian.shape[1] == 0 or not np.all(np.isfinite(jacobian)):
        raise ValueError("j_q_to_x must be a finite nonempty matrix")
    error = x_array - goal_array
    length_squared = length * length
    gradient = jacobian.T @ error / length_squared
    error_norm = float(np.linalg.norm(error))
    return PotentialEvaluation(
        potential_id=cast(PotentialId, POTENTIAL_PHI_X),
        value=float(0.5 * np.dot(error, error) / length_squared),
        gradient_q=tuple(float(value) for value in gradient),
        error_vector=tuple(float(value) for value in error),
        error_norm=error_norm,
        normalized_error=float(error_norm / length),
        normalization_scale=length,
        goal_reached=float(error_norm / length) <= tolerance,
    )


def evaluate_potential(
    snapshot: KinematicGeometrySnapshot,
    potential_id: str,
    q_goal: ArrayLike,
    x_goal: ArrayLike,
    length_scale: float,
    *,
    success_tolerance: float = 1e-3,
) -> PotentialEvaluation:
    """Evaluate one declared potential at a fresh U->Q->X snapshot."""
    if potential_id not in POTENTIAL_IDS:
        raise ValueError(f"unknown potential_id {potential_id!r}")
    if potential_id == POTENTIAL_PHI_Q:
        return evaluate_phi_q(
            snapshot.q,
            q_goal,
            success_tolerance=success_tolerance,
        )
    return evaluate_phi_x(
        snapshot.x,
        snapshot.j_q_to_x,
        x_goal,
        length_scale=length_scale,
        success_tolerance=success_tolerance,
    )


__all__ = ["evaluate_phi_q", "evaluate_phi_x", "evaluate_potential"]
