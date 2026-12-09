"""Synthetic linear plants shared by V4.5 flow-kernel tests."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.flows import (
    FlowBoundaryExit,
    FlowInverseUnavailable,
    FlowRunSpec,
)
from inequality_mechanisms.transmission_geometry import (
    METRIC_STATUS_AVAILABLE,
    METRIC_STATUS_NONSQUARE,
    METRIC_STATUS_RANK_DEFICIENT,
    KinematicGeometrySnapshot,
    RankReport,
    actuator_metric_on_q,
    rank_report,
)


def linear_snapshot(
    u: ArrayLike,
    a: ArrayLike,
    c: ArrayLike,
    *,
    b: ArrayLike | None = None,
    rank_u_to_q: RankReport | None = None,
) -> KinematicGeometrySnapshot:
    """Build a self-consistent finite snapshot for q=A u, x=C q+b."""
    u_array = np.asarray(u, dtype=np.float64)
    a_array = np.asarray(a, dtype=np.float64)
    c_array = np.asarray(c, dtype=np.float64)
    offset = (
        np.zeros(c_array.shape[0], dtype=np.float64)
        if b is None
        else np.asarray(b, dtype=np.float64)
    )
    q = a_array @ u_array
    x = c_array @ q + offset
    j_xu = c_array @ a_array
    inherited = rank_report(a_array) if rank_u_to_q is None else rank_u_to_q
    weight = np.eye(a_array.shape[1], dtype=np.float64)
    mobility_q = a_array @ a_array.T
    mobility_x = j_xu @ j_xu.T
    if a_array.shape[0] != a_array.shape[1]:
        metric = None
        metric_status = METRIC_STATUS_NONSQUARE
    elif not inherited.full_rank:
        metric = None
        metric_status = METRIC_STATUS_RANK_DEFICIENT
    else:
        metric = actuator_metric_on_q(a_array, weight)
        metric_status = METRIC_STATUS_AVAILABLE
    return KinematicGeometrySnapshot(
        u=tuple(float(value) for value in u_array),
        q=tuple(float(value) for value in q),
        x=tuple(float(value) for value in x),
        j_u_to_q=tuple(tuple(float(value) for value in row) for row in a_array),
        j_q_to_x=tuple(tuple(float(value) for value in row) for row in c_array),
        j_u_to_x=tuple(tuple(float(value) for value in row) for row in j_xu),
        rank_u_to_q=inherited,
        rank_q_to_x=rank_report(c_array),
        rank_u_to_x=rank_report(j_xu),
        actuator_weight=tuple(
            tuple(float(value) for value in row) for row in weight
        ),
        actuator_metric_on_q=(
            None
            if metric is None
            else tuple(tuple(float(value) for value in row) for row in metric)
        ),
        mobility_on_q=tuple(
            tuple(float(value) for value in row) for row in mobility_q
        ),
        mobility_on_x=tuple(
            tuple(float(value) for value in row) for row in mobility_x
        ),
        metric_status=metric_status,
        provenance={"fixture": "linear_flow"},
    )


@dataclass(frozen=True, slots=True)
class LinearFlowPlant:
    """Certified synthetic plant with a unique inverse when A is regular."""

    a: tuple[tuple[float, ...], ...]
    c: tuple[tuple[float, ...], ...]
    b: tuple[float, ...] | None = None
    u_bound: float | None = None
    q_bound: float | None = None

    def _check_bounds(self, u: np.ndarray, q: np.ndarray) -> None:
        if self.u_bound is not None and np.any(np.abs(u) > self.u_bound):
            raise FlowBoundaryExit(
                "synthetic U boundary exit",
                attempted_u=u,
                attempted_q=q,
            )
        if self.q_bound is not None and np.any(np.abs(q) > self.q_bound):
            raise FlowBoundaryExit(
                "synthetic Q boundary exit",
                attempted_u=u,
                attempted_q=q,
            )

    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        u_array = np.asarray(u, dtype=np.float64)
        a_array = np.asarray(self.a, dtype=np.float64)
        q = a_array @ u_array
        self._check_bounds(u_array, q)
        return linear_snapshot(u_array, a_array, self.c, b=self.b)

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        q_array = np.asarray(q, dtype=np.float64)
        a_array = np.asarray(self.a, dtype=np.float64)
        report = rank_report(a_array)
        if a_array.shape[0] != a_array.shape[1] or not report.full_rank:
            raise FlowInverseUnavailable(
                "synthetic Q state has no unique U realization",
                attempted_q=q_array,
            )
        u = np.linalg.solve(a_array, q_array)
        self._check_bounds(u, q_array)
        return linear_snapshot(u, a_array, self.c, b=self.b)


def make_spec(
    plant: LinearFlowPlant,
    *,
    policy_id: str,
    potential_id: str = "phi_q",
    start_u: tuple[float, ...] = (1.0, -0.5),
    q_goal: tuple[float, ...] = (0.0, 0.0),
    dt: float = 0.1,
    horizon: float = 1.0,
    success_tolerance: float = 1e-12,
    run_id: str = "synthetic",
) -> FlowRunSpec:
    start = plant.snapshot_at_u(start_u)
    c_array = np.asarray(plant.c, dtype=np.float64)
    offset = (
        np.zeros(c_array.shape[0], dtype=np.float64)
        if plant.b is None
        else np.asarray(plant.b, dtype=np.float64)
    )
    x_goal = c_array @ np.asarray(q_goal, dtype=np.float64) + offset
    return FlowRunSpec(
        run_id=run_id,
        mechanism_id="synthetic_linear",
        arm_id="synthetic_arm",
        case_id="synthetic_case",
        start_id="synthetic_start",
        goal_id="synthetic_goal",
        potential_id=potential_id,  # type: ignore[arg-type]
        policy_id=policy_id,  # type: ignore[arg-type]
        start_u=tuple(float(value) for value in start.u),
        start_q=tuple(float(value) for value in start.q),
        start_x=tuple(float(value) for value in start.x),
        q_goal=tuple(float(value) for value in q_goal),
        x_goal=tuple(float(value) for value in x_goal),
        length_scale=2.0,
        dt=dt,
        horizon=horizon,
        gain=1.0,
        actuator_weight=tuple(
            tuple(float(i == j) for j in range(len(start_u)))
            for i in range(len(start_u))
        ),
        rate_limits=tuple(1.0 for _ in start_u),
        success_tolerance=success_tolerance,
    )


IDENTITY_PLANT = LinearFlowPlant(
    a=((1.0, 0.0), (0.0, 1.0)),
    c=((1.0, 0.0), (0.0, 1.0)),
)
