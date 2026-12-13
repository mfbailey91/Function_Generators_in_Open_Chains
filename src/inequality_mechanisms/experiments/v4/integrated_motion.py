"""Shared-witness velocity, force, and flow adapters for V4.6 and V4.7."""

from __future__ import annotations

import math
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_fields import (
    classify_directional_field,
    classify_scalar_field,
)
from inequality_mechanisms.experiments.v4.potential_flow import OperatingBranchFlowPlant
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    load_effective_tracking_contract,
)
from inequality_mechanisms.flows.integration import FlowBoundaryExit, run_potential_flow
from inequality_mechanisms.flows.records import FlowResult, FlowRunSpec, PolicyId
from inequality_mechanisms.metrics.static_wrench import static_wrench_from_snapshot
from inequality_mechanisms.metrics.velocity import (
    DifferentialIKPolicy,
    RatePolicy,
    differential_ik_from_snapshot,
    velocity_capability_from_snapshot,
)
from inequality_mechanisms.tracking.cartesian import (
    OperatingBranchTrackingPlant,
    TrackingBoundaryExit,
    TrackingPolicy,
    TrackingResult,
    TrackingRunSpec,
    run_cartesian_tracking,
)
from inequality_mechanisms.transmission_geometry import (
    DifferentialSingularityError,
    KinematicGeometrySnapshot,
    geometry_snapshot,
    pullback_covector,
)

IDENTITY_ARM = "identity_on_shared_q"
TRACKING_SPEED_FACTOR = 0.25
TRACKING_DURATION = 1.0
COMMON_BOUNDARY_MESSAGE = "proposed state left the shared Q domain B"
_POSE_ATOL = 1e-9
_UNIT_LIMITS = (1.0, 1.0)

Vector2 = tuple[float, float]


class IntegratedMotionError(ValueError):
    """A shared physical task could not be bound to its declared witness."""


def _vector2(value: ArrayLike, label: str) -> Vector2:
    vector = np.asarray(value, dtype=np.float64)
    if vector.shape != (2,) or not np.isfinite(vector).all():
        raise IntegratedMotionError(f"{label} must be a finite two-vector")
    return float(vector[0]), float(vector[1])


@dataclass(frozen=True, slots=True)
class CommonQDomain:
    """Closed mounted Q domain imposed on every admitted arm."""

    lower: Vector2
    upper: Vector2

    def __post_init__(self) -> None:
        lower = _vector2(self.lower, "domain lower")
        upper = _vector2(self.upper, "domain upper")
        if any(left >= right for left, right in zip(lower, upper, strict=True)):
            raise IntegratedMotionError("the common Q domain has an empty axis")
        object.__setattr__(self, "lower", lower)
        object.__setattr__(self, "upper", upper)

    def contains(self, q: ArrayLike) -> bool:
        point = _vector2(q, "mounted Q")
        return all(
            left <= value <= right
            for left, value, right in zip(self.lower, point, self.upper, strict=True)
        )


@dataclass(frozen=True, slots=True)
class IntegratedMotionTask:
    """Shared physical fields from one validated task-bank row."""

    task_id: str
    q_start: Vector2
    x_start: Vector2
    q_goal: Vector2
    x_goal: Vector2
    direction: Vector2
    path_id: str
    length_scale: float
    domain: CommonQDomain

    @classmethod
    def from_bank_row(cls, row: Mapping[str, Any]) -> IntegratedMotionTask:
        domain = CommonQDomain(
            _vector2(row["required_q_domain"]["lower"], "domain lower"),
            _vector2(row["required_q_domain"]["upper"], "domain upper"),
        )
        task = cls(
            task_id=row["task_id"],
            q_start=_vector2(row["q_start"], "q_start"),
            x_start=_vector2(row["x_start"], "x_start"),
            q_goal=_vector2(row["q_goal"], "q_goal"),
            x_goal=_vector2(row["x_goal"], "x_goal"),
            direction=_vector2(row["direction"], "direction"),
            path_id=row["path_id"],
            length_scale=float(row["length_scale"]),
            domain=domain,
        )
        if not domain.contains(task.q_start) or not domain.contains(task.q_goal):
            raise IntegratedMotionError("task endpoint lies outside B")
        if not math.isclose(
            math.hypot(*task.direction), 1.0, abs_tol=1e-12, rel_tol=0.0
        ):
            raise IntegratedMotionError("task direction must be unit length")
        if not math.isfinite(task.length_scale) or task.length_scale <= 0.0:
            raise IntegratedMotionError("task length scale must be finite and positive")
        return task


def snapshot_at_shared_q(
    robot: Any, *, q: Vector2, x: Vector2
) -> KinematicGeometrySnapshot:
    """Resolve a unique certified U realization of the exact bank witness."""
    candidates = tuple(robot.states_from_output(q))
    if len(candidates) != 1:
        raise IntegratedMotionError("shared Q has no unique certified realization")
    state = candidates[0].state
    snapshot = geometry_snapshot(robot, state)
    if not np.allclose(snapshot.q, q, atol=_POSE_ATOL, rtol=0.0) or not np.allclose(
        snapshot.x, x, atol=_POSE_ATOL, rtol=0.0
    ):
        raise IntegratedMotionError("certified realization differs from shared Q/X")
    return snapshot


def terminal_velocity(
    task: IntegratedMotionTask, goal: KinematicGeometrySnapshot
) -> dict[str, Any]:
    """Keep directional ray/support and raw inverse demand at the common goal."""
    capability = velocity_capability_from_snapshot(
        goal, rate_limits=_UNIT_LIMITS, directions={"task": task.direction}
    )
    demand: dict[str, Any]
    try:
        result = differential_ik_from_snapshot(
            goal,
            task.direction,
            policy=DifferentialIKPolicy.EXACT,
            rate_policy=RatePolicy.REPORT_ONLY,
            rate_limits=_UNIT_LIMITS,
        )
        demand = {"status": "available", "record": result.to_dict()}
    except DifferentialSingularityError as exc:
        demand = {
            "status": "exact_unavailable",
            "rank": exc.rank,
            "required_rank": exc.required_rank,
            "record": None,
        }
    return {"capability": capability.to_dict(), "raw_unit_velocity_demand": demand}


def terminal_force(
    task: IntegratedMotionTask, goal: KinematicGeometrySnapshot
) -> dict[str, Any]:
    """Report typed directional force capacity and unit-force actuator effort."""
    wrench = static_wrench_from_snapshot(
        goal, torque_limits=_UNIT_LIMITS, named_directions={"task": task.direction}
    )
    effort = pullback_covector(goal.j_u_to_x, task.direction)
    utilization = np.abs(effort) / np.asarray(_UNIT_LIMITS)
    return {
        "q": list(goal.q),
        "u": list(goal.u),
        "x": list(goal.x),
        "j_g": [list(row) for row in goal.j_u_to_q],
        "j_f": [list(row) for row in goal.j_q_to_x],
        "j_xu": [list(row) for row in goal.j_u_to_x],
        "rank_reports": {
            "u_to_q": goal.rank_u_to_q.to_dict(),
            "q_to_x": goal.rank_q_to_x.to_dict(),
            "u_to_x": goal.rank_u_to_x.to_dict(),
        },
        "rank": wrench.rank,
        "rank_attribution": dict(wrench.rank_attribution),
        "whole_set_status": wrench.status.value,
        "direction": list(task.direction),
        "directional_capacity": classify_directional_field(wrench, "task"),
        "isotropic_radius": classify_scalar_field(wrench),
        "unit_force_actuator_effort": effort.tolist(),
        "unit_force_effort_utilization": utilization.tolist(),
        "unit_force_peak_effort_utilization": float(np.max(utilization)),
        "actuator_effort_limits": list(_UNIT_LIMITS),
    }


@dataclass(frozen=True, slots=True)
class _CommonQTrackingPlant:
    inherited: OperatingBranchTrackingPlant
    domain: CommonQDomain

    def snapshot_at(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        snapshot = self.inherited.snapshot_at(u)
        if not self.domain.contains(snapshot.q):
            raise TrackingBoundaryExit(
                COMMON_BOUNDARY_MESSAGE,
                attempted_u=_vector2(u, "U"),
                attempted_q=_vector2(snapshot.q, "Q"),
            )
        return snapshot


@dataclass(frozen=True, slots=True)
class _CommonQFlowPlant:
    inherited: OperatingBranchFlowPlant
    domain: CommonQDomain

    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        snapshot = self.inherited.snapshot_at_u(u)
        if not self.domain.contains(snapshot.q):
            raise FlowBoundaryExit(
                COMMON_BOUNDARY_MESSAGE, attempted_u=u, attempted_q=snapshot.q
            )
        return snapshot

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        if not self.domain.contains(q):
            raise FlowBoundaryExit(COMMON_BOUNDARY_MESSAGE, attempted_q=q)
        return self.inherited.snapshot_at_q(q)


def boundary_scope(code: str, message: str | None) -> str | None:
    """Distinguish a shared-domain event from a branch-certificate event."""
    if code != "domain_boundary_exit":
        return None
    return (
        "common_q_domain"
        if message == COMMON_BOUNDARY_MESSAGE
        else "branch_certificate"
    )


def load_integrated_tracking_reference() -> dict[str, Any]:
    """Derive the V4.6 reference from the authenticated V4.4 path contract."""
    contract = deepcopy(load_effective_tracking_contract())
    contract["v4_406"]["scaling"]["common_physical"]["factor"] = TRACKING_SPEED_FACTOR
    return contract


def run_integrated_tracking(
    robot: Any,
    task: IntegratedMotionTask,
    goal: KinematicGeometrySnapshot,
    *,
    arm_id: str,
    case_id: str,
    run_id: str,
    identity_isotropic_speed: float,
    reference: Mapping[str, Any],
    dt: float = 0.01,
) -> TrackingResult:
    """Track the same start-continuous physical motion on each arm from q_goal."""
    plant = _CommonQTrackingPlant(OperatingBranchTrackingPlant(robot), task.domain)
    spec = TrackingRunSpec(
        run_id=run_id,
        mechanism_id=arm_id,
        mode="common_physical",
        path_id=task.path_id,
        start_identity={
            "case_id": case_id,
            "q_sample_id": f"{task.task_id}/goal",
            "grid_index": None,
            "physical_task_id": task.task_id,
        },
        start_u=_vector2(goal.u, "goal U"),
        start_x=task.x_goal,
        isotropic_speeds={IDENTITY_ARM: identity_isotropic_speed},
        policy=TrackingPolicy(
            ik_policy=DifferentialIKPolicy.DAMPED_LEAST_SQUARES.value,
            rate_policy=RatePolicy.UNIFORM_SCALE.value,
            damping=0.05,
        ),
        dt=dt,
        duration=TRACKING_DURATION,
        kp=5.0,
    )
    return run_cartesian_tracking(plant, spec, reference)


def run_integrated_flow(
    robot: Any,
    task: IntegratedMotionTask,
    start: KinematicGeometrySnapshot,
    *,
    arm_id: str,
    case_id: str,
    run_id: str,
    policy_id: PolicyId,
    source_identity: Mapping[str, Any],
    dt: float,
) -> FlowResult:
    """Run the accepted Cartesian potential from the bank's physical q_start."""
    spec = FlowRunSpec(
        run_id=run_id,
        mechanism_id=arm_id,
        arm_id=arm_id,
        case_id=case_id,
        start_id=f"{task.task_id}/start",
        goal_id=f"{task.task_id}/goal",
        potential_id="phi_x",
        policy_id=policy_id,
        start_u=_vector2(start.u, "start U"),
        start_q=task.q_start,
        start_x=task.x_start,
        q_goal=task.q_goal,
        x_goal=task.x_goal,
        length_scale=task.length_scale,
        dt=dt,
        source_identity=source_identity,
    )
    return run_potential_flow(
        _CommonQFlowPlant(OperatingBranchFlowPlant(robot), task.domain), spec
    )
