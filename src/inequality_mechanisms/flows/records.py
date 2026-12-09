"""Immutable records for the V4.5 potential-flow kernel.

The records in this module contain only finite numerical values.  Missing
diagnostics are represented by ``None`` rather than NaN so that every result
has a strict-JSON representation.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias, cast

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.transmission_geometry import RankReport

FLOW_RESULT_SCHEMA = "v4.5.potential_flow.result.v1"
FLOW_STATE_SCHEMA = "v4.5.potential_flow.state.v1"
FLOW_STEP_SCHEMA = "v4.5.potential_flow.step.v1"

POTENTIAL_PHI_Q = "phi_q"
POTENTIAL_PHI_X = "phi_x"
POTENTIAL_IDS = (POTENTIAL_PHI_Q, POTENTIAL_PHI_X)

POLICY_Q_EUCLIDEAN = "q_euclidean"
POLICY_U_EUCLIDEAN = "u_euclidean"
POLICY_U_COVARIANT_Q_CONTROL = "u_covariant_q_control"
POLICY_IDS = (
    POLICY_Q_EUCLIDEAN,
    POLICY_U_EUCLIDEAN,
    POLICY_U_COVARIANT_Q_CONTROL,
)

POLICY_STATUS_AVAILABLE = "available"
POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE = "actuator_rate_unavailable"
POLICY_STATUS_COVARIANCE_UNAVAILABLE = "covariance_unavailable"
POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE = "unsupported_covariance_shape"
POLICY_STATUS_SNAPSHOT_INVALID = "snapshot_invalid"
POLICY_STATUSES = (
    POLICY_STATUS_AVAILABLE,
    POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE,
    POLICY_STATUS_COVARIANCE_UNAVAILABLE,
    POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE,
    POLICY_STATUS_SNAPSHOT_INVALID,
)

TERMINAL_SUCCESS = "success"
TERMINAL_STATIONARY_NON_GOAL = "stationary_non_goal"
TERMINAL_STALLED = "stalled"
TERMINAL_TIMEOUT = "timeout"
TERMINAL_START_UNAVAILABLE = "start_unavailable"
TERMINAL_SNAPSHOT_INVALID = "snapshot_invalid"
TERMINAL_INVERSE_UNAVAILABLE = "inverse_unavailable"
TERMINAL_INTEGRATION_NONFINITE = "integration_nonfinite"
TERMINAL_DOMAIN_BOUNDARY_EXIT = "domain_boundary_exit"
TERMINAL_CODES = (
    TERMINAL_SUCCESS,
    TERMINAL_STATIONARY_NON_GOAL,
    TERMINAL_STALLED,
    TERMINAL_TIMEOUT,
    TERMINAL_START_UNAVAILABLE,
    TERMINAL_SNAPSHOT_INVALID,
    TERMINAL_INVERSE_UNAVAILABLE,
    TERMINAL_INTEGRATION_NONFINITE,
    TERMINAL_DOMAIN_BOUNDARY_EXIT,
)

PotentialId: TypeAlias = Literal["phi_q", "phi_x"]
PolicyId: TypeAlias = Literal[
    "q_euclidean", "u_euclidean", "u_covariant_q_control"
]
IntegrationCoordinate: TypeAlias = Literal["q", "u"]
Vector: TypeAlias = tuple[float, ...]
Matrix: TypeAlias = tuple[tuple[float, ...], ...]


def finite_vector(values: ArrayLike, *, name: str) -> Vector:
    """Return a nonempty finite vector as an immutable tuple."""
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 1 or array.size == 0:
        raise ValueError(f"{name} must be a nonempty vector, got {array.shape}")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must contain only finite values")
    return tuple(float(value) for value in array)


def finite_matrix(values: ArrayLike, *, name: str) -> Matrix:
    """Return a nonempty finite matrix as immutable row tuples."""
    array = np.asarray(values, dtype=np.float64)
    if array.ndim != 2 or 0 in array.shape:
        raise ValueError(f"{name} must be a nonempty matrix, got {array.shape}")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must contain only finite values")
    return tuple(tuple(float(value) for value in row) for row in array)


def finite_scalar(value: float, *, name: str) -> float:
    """Return ``value`` as a finite float."""
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _optional_vector(values: Vector | None) -> list[float] | None:
    return None if values is None else list(values)


def _optional_float(value: float | None) -> float | None:
    return None if value is None else finite_scalar(value, name="record value")


@dataclass(frozen=True, slots=True)
class PotentialEvaluation:
    """A potential, its Q-covector, and its declared goal diagnostic."""

    potential_id: PotentialId
    value: float
    gradient_q: Vector
    error_vector: Vector
    error_norm: float
    normalized_error: float
    normalization_scale: float
    goal_reached: bool

    def __post_init__(self) -> None:
        if self.potential_id not in POTENTIAL_IDS:
            raise ValueError(f"unknown potential_id {self.potential_id!r}")
        object.__setattr__(self, "value", finite_scalar(self.value, name="value"))
        object.__setattr__(
            self, "gradient_q", finite_vector(self.gradient_q, name="gradient_q")
        )
        object.__setattr__(
            self, "error_vector", finite_vector(self.error_vector, name="error_vector")
        )
        object.__setattr__(
            self, "error_norm", finite_scalar(self.error_norm, name="error_norm")
        )
        object.__setattr__(
            self,
            "normalized_error",
            finite_scalar(self.normalized_error, name="normalized_error"),
        )
        scale = finite_scalar(self.normalization_scale, name="normalization_scale")
        if scale <= 0.0:
            raise ValueError("normalization_scale must be positive")
        object.__setattr__(self, "normalization_scale", scale)

    def to_dict(self) -> dict[str, Any]:
        return {
            "potential_id": self.potential_id,
            "value": self.value,
            "gradient_q": list(self.gradient_q),
            "error_vector": list(self.error_vector),
            "error_norm": self.error_norm,
            "normalized_error": self.normalized_error,
            "normalization_scale": self.normalization_scale,
            "goal_reached": self.goal_reached,
        }


@dataclass(frozen=True, slots=True)
class FlowPolicyEvaluation:
    """One unscaled flow-field evaluation at a physical snapshot."""

    policy_id: PolicyId
    integration_coordinate: IntegrationCoordinate
    status: str
    actuator_rate_status: str
    raw_coordinate_rate: Vector | None
    commanded_coordinate_rate: Vector | None
    raw_u_dot: Vector | None
    commanded_u_dot: Vector | None
    q_dot: Vector | None
    x_dot: Vector | None
    applied_scale: float
    peak_rate_utilization: float | None
    potential_derivative: float | None
    predicted_potential_derivative: float | None
    descent_identity_residual: float | None
    rank_u_to_q: RankReport

    def __post_init__(self) -> None:
        if self.policy_id not in POLICY_IDS:
            raise ValueError(f"unknown policy_id {self.policy_id!r}")
        if self.integration_coordinate not in ("q", "u"):
            raise ValueError("integration_coordinate must be 'q' or 'u'")
        if self.status not in POLICY_STATUSES:
            raise ValueError(f"unknown policy status {self.status!r}")
        if self.actuator_rate_status not in (
            POLICY_STATUS_AVAILABLE,
            POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE,
        ):
            raise ValueError(
                f"unknown actuator_rate_status {self.actuator_rate_status!r}"
            )
        for name in (
            "raw_coordinate_rate",
            "commanded_coordinate_rate",
            "raw_u_dot",
            "commanded_u_dot",
            "q_dot",
            "x_dot",
        ):
            value = cast(Vector | None, getattr(self, name))
            if value is not None:
                object.__setattr__(self, name, finite_vector(value, name=name))
        scale = finite_scalar(self.applied_scale, name="applied_scale")
        if scale != 1.0:
            raise ValueError("primary potential-flow policies must remain unscaled")
        object.__setattr__(self, "applied_scale", scale)
        for name in (
            "peak_rate_utilization",
            "potential_derivative",
            "predicted_potential_derivative",
            "descent_identity_residual",
        ):
            scalar_value = cast(float | None, getattr(self, name))
            if scalar_value is not None:
                object.__setattr__(
                    self, name, finite_scalar(scalar_value, name=name)
                )

    @property
    def available(self) -> bool:
        """Whether the declared policy produced an integration command."""
        return self.status in (
            POLICY_STATUS_AVAILABLE,
            POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE,
        ) and self.raw_coordinate_rate is not None

    def to_dict(self) -> dict[str, Any]:
        return {
            "policy_id": self.policy_id,
            "integration_coordinate": self.integration_coordinate,
            "status": self.status,
            "available": self.available,
            "actuator_rate_status": self.actuator_rate_status,
            "raw_coordinate_rate": _optional_vector(self.raw_coordinate_rate),
            "commanded_coordinate_rate": _optional_vector(
                self.commanded_coordinate_rate
            ),
            "raw_u_dot": _optional_vector(self.raw_u_dot),
            "commanded_u_dot": _optional_vector(self.commanded_u_dot),
            "q_dot": _optional_vector(self.q_dot),
            "x_dot": _optional_vector(self.x_dot),
            "applied_scale": self.applied_scale,
            "peak_rate_utilization": _optional_float(
                self.peak_rate_utilization
            ),
            "potential_derivative": _optional_float(self.potential_derivative),
            "predicted_potential_derivative": _optional_float(
                self.predicted_potential_derivative
            ),
            "descent_identity_residual": _optional_float(
                self.descent_identity_residual
            ),
            "rank_u_to_q": self.rank_u_to_q.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class FlowRunSpec:
    """Resolved scientific identity and numerical contract for one trajectory."""

    run_id: str
    mechanism_id: str
    arm_id: str
    case_id: str
    start_id: str
    goal_id: str
    potential_id: PotentialId
    policy_id: PolicyId
    start_u: Vector
    start_q: Vector
    start_x: Vector
    q_goal: Vector
    x_goal: Vector
    length_scale: float
    dt: float
    horizon: float = 20.0
    gain: float = 1.0
    actuator_weight: Matrix = ()
    rate_limits: Vector = ()
    success_tolerance: float = 1e-3
    stationary_gradient_tolerance: float = 1e-10
    stall_window: float = 1.0
    stall_relative_tolerance: float = 1e-8
    state_match_tolerance: float = 1e-9
    source_identity: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for name in (
            "run_id",
            "mechanism_id",
            "arm_id",
            "case_id",
            "start_id",
            "goal_id",
        ):
            if not str(getattr(self, name)):
                raise ValueError(f"{name} must be nonempty")
        if self.potential_id not in POTENTIAL_IDS:
            raise ValueError(f"unknown potential_id {self.potential_id!r}")
        if self.policy_id not in POLICY_IDS:
            raise ValueError(f"unknown policy_id {self.policy_id!r}")
        for name in ("start_u", "start_q", "start_x", "q_goal", "x_goal"):
            object.__setattr__(
                self,
                name,
                finite_vector(cast(ArrayLike, getattr(self, name)), name=name),
            )
        if len(self.start_q) != len(self.q_goal):
            raise ValueError("start_q and q_goal dimensions must match")
        if len(self.start_x) != len(self.x_goal):
            raise ValueError("start_x and x_goal dimensions must match")

        length_scale = finite_scalar(self.length_scale, name="length_scale")
        dt = finite_scalar(self.dt, name="dt")
        horizon = finite_scalar(self.horizon, name="horizon")
        gain = finite_scalar(self.gain, name="gain")
        if length_scale <= 0.0 or dt <= 0.0 or horizon <= 0.0 or gain <= 0.0:
            raise ValueError("length_scale, dt, horizon, and gain must be positive")
        steps = horizon / dt
        if not math.isclose(steps, round(steps), rel_tol=0.0, abs_tol=1e-10):
            raise ValueError("horizon must contain an integral number of timesteps")
        object.__setattr__(self, "length_scale", length_scale)
        object.__setattr__(self, "dt", dt)
        object.__setattr__(self, "horizon", horizon)
        object.__setattr__(self, "gain", gain)

        if self.actuator_weight:
            weight = finite_matrix(self.actuator_weight, name="actuator_weight")
        else:
            weight = tuple(
                tuple(float(i == j) for j in range(len(self.start_u)))
                for i in range(len(self.start_u))
            )
        if len(weight) != len(self.start_u) or any(
            len(row) != len(self.start_u) for row in weight
        ):
            raise ValueError("actuator_weight must be square on U")
        object.__setattr__(self, "actuator_weight", weight)

        limits = (
            finite_vector(self.rate_limits, name="rate_limits")
            if self.rate_limits
            else tuple(1.0 for _ in self.start_u)
        )
        if len(limits) != len(self.start_u) or any(value <= 0.0 for value in limits):
            raise ValueError("rate_limits must be positive and match U")
        object.__setattr__(self, "rate_limits", limits)

        for name in (
            "success_tolerance",
            "stationary_gradient_tolerance",
            "stall_window",
            "stall_relative_tolerance",
            "state_match_tolerance",
        ):
            value = finite_scalar(cast(float, getattr(self, name)), name=name)
            if name in ("stationary_gradient_tolerance", "state_match_tolerance"):
                valid = value >= 0.0
            else:
                valid = value > 0.0
            if not valid:
                raise ValueError(f"{name} has an invalid sign")
            object.__setattr__(self, name, value)
        object.__setattr__(self, "source_identity", dict(self.source_identity))

    @property
    def integration_coordinate(self) -> IntegrationCoordinate:
        return "q" if self.policy_id == POLICY_Q_EUCLIDEAN else "u"

    def to_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "mechanism_id": self.mechanism_id,
            "arm_id": self.arm_id,
            "case_id": self.case_id,
            "start_id": self.start_id,
            "goal_id": self.goal_id,
            "potential_id": self.potential_id,
            "policy_id": self.policy_id,
            "integration_coordinate": self.integration_coordinate,
            "start_u": list(self.start_u),
            "start_q": list(self.start_q),
            "start_x": list(self.start_x),
            "q_goal": list(self.q_goal),
            "x_goal": list(self.x_goal),
            "length_scale": self.length_scale,
            "dt": self.dt,
            "horizon": self.horizon,
            "gain": self.gain,
            "actuator_weight": [list(row) for row in self.actuator_weight],
            "rate_limits": list(self.rate_limits),
            "success_tolerance": self.success_tolerance,
            "stationary_gradient_tolerance": self.stationary_gradient_tolerance,
            "stall_window": self.stall_window,
            "stall_relative_tolerance": self.stall_relative_tolerance,
            "state_match_tolerance": self.state_match_tolerance,
            "source_identity": dict(self.source_identity),
        }


@dataclass(frozen=True, slots=True)
class FlowState:
    """One accepted physical state on a trajectory."""

    index: int
    t: float
    u: Vector
    q: Vector
    x: Vector
    potential: PotentialEvaluation
    coordinate_realization_residual: float

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError("state index must be nonnegative")
        object.__setattr__(self, "t", finite_scalar(self.t, name="state time"))
        for name in ("u", "q", "x"):
            object.__setattr__(
                self,
                name,
                finite_vector(cast(ArrayLike, getattr(self, name)), name=name),
            )
        residual = finite_scalar(
            self.coordinate_realization_residual,
            name="coordinate_realization_residual",
        )
        if residual < 0.0:
            raise ValueError("coordinate_realization_residual must be nonnegative")
        object.__setattr__(self, "coordinate_realization_residual", residual)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FLOW_STATE_SCHEMA,
            "index": self.index,
            "t": self.t,
            "u": list(self.u),
            "q": list(self.q),
            "x": list(self.x),
            "potential": self.potential.to_dict(),
            "coordinate_realization_residual": (
                self.coordinate_realization_residual
            ),
        }


@dataclass(frozen=True, slots=True)
class FlowStep:
    """One current-state policy evaluation before an Euler attempt."""

    index: int
    t: float
    u: Vector
    q: Vector
    x: Vector
    potential: PotentialEvaluation
    policy: FlowPolicyEvaluation
    j_u_to_q: Matrix
    j_q_to_x: Matrix
    j_u_to_x: Matrix
    rank_u_to_q: RankReport
    rank_q_to_x: RankReport
    rank_u_to_x: RankReport
    coordinate_command_delta_norm: float | None
    actuator_command_delta_norm: float | None

    def __post_init__(self) -> None:
        if self.index < 0:
            raise ValueError("step index must be nonnegative")
        object.__setattr__(self, "t", finite_scalar(self.t, name="step time"))
        for name in ("u", "q", "x"):
            object.__setattr__(
                self,
                name,
                finite_vector(cast(ArrayLike, getattr(self, name)), name=name),
            )
        for name in ("j_u_to_q", "j_q_to_x", "j_u_to_x"):
            object.__setattr__(
                self,
                name,
                finite_matrix(cast(ArrayLike, getattr(self, name)), name=name),
            )
        for name in (
            "coordinate_command_delta_norm",
            "actuator_command_delta_norm",
        ):
            value = cast(float | None, getattr(self, name))
            if value is not None:
                finite = finite_scalar(value, name=name)
                if finite < 0.0:
                    raise ValueError(f"{name} must be nonnegative")
                object.__setattr__(self, name, finite)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": FLOW_STEP_SCHEMA,
            "index": self.index,
            "t": self.t,
            "u": list(self.u),
            "q": list(self.q),
            "x": list(self.x),
            "potential": self.potential.to_dict(),
            "policy": self.policy.to_dict(),
            "j_u_to_q": [list(row) for row in self.j_u_to_q],
            "j_q_to_x": [list(row) for row in self.j_q_to_x],
            "j_u_to_x": [list(row) for row in self.j_u_to_x],
            "rank_reports": {
                "u_to_q": self.rank_u_to_q.to_dict(),
                "q_to_x": self.rank_q_to_x.to_dict(),
                "u_to_x": self.rank_u_to_x.to_dict(),
            },
            "coordinate_command_delta_norm": _optional_float(
                self.coordinate_command_delta_norm
            ),
            "actuator_command_delta_norm": _optional_float(
                self.actuator_command_delta_norm
            ),
        }


@dataclass(frozen=True, slots=True)
class FlowTerminalEvent:
    """Typed terminal outcome, including a rejected-step bracket when present."""

    code: str
    time: float
    message: str | None
    time_bracket: tuple[float, float] | None = None
    accepted_u: Vector | None = None
    accepted_q: Vector | None = None
    attempted_u: Vector | None = None
    attempted_q: Vector | None = None
    policy_status: str | None = None
    detail: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.code not in TERMINAL_CODES:
            raise ValueError(f"unknown terminal code {self.code!r}")
        object.__setattr__(self, "time", finite_scalar(self.time, name="event time"))
        if self.time_bracket is not None:
            bracket = (
                finite_scalar(self.time_bracket[0], name="time_bracket"),
                finite_scalar(self.time_bracket[1], name="time_bracket"),
            )
            if bracket[1] < bracket[0]:
                raise ValueError("time_bracket must be an ordered pair")
            object.__setattr__(self, "time_bracket", bracket)
        for name in ("accepted_u", "accepted_q", "attempted_u", "attempted_q"):
            value = cast(Vector | None, getattr(self, name))
            if value is not None:
                object.__setattr__(self, name, finite_vector(value, name=name))
        if self.policy_status is not None and self.policy_status not in POLICY_STATUSES:
            raise ValueError(f"unknown event policy status {self.policy_status!r}")
        object.__setattr__(self, "detail", dict(self.detail))

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "time": self.time,
            "message": self.message,
            "time_bracket": (
                None if self.time_bracket is None else list(self.time_bracket)
            ),
            "accepted_u": _optional_vector(self.accepted_u),
            "accepted_q": _optional_vector(self.accepted_q),
            "attempted_u": _optional_vector(self.attempted_u),
            "attempted_q": _optional_vector(self.attempted_q),
            "policy_status": self.policy_status,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True, slots=True)
class FlowMetrics:
    """Declared physical, convergence, rate, and numerical diagnostics."""

    elapsed_policy_time: float
    terminal_error: float
    normalized_terminal_error: float
    initial_potential: float
    final_potential: float
    potential_decrease: float
    path_length_u: float
    path_length_q: float
    path_length_x: float
    peak_rate_utilization: float | None
    initial_coordinate_command_jump: float | None
    max_coordinate_command_delta: float | None
    initial_actuator_command_jump: float | None
    max_actuator_command_delta: float | None
    potential_increase_count: int
    max_potential_increase: float
    max_coordinate_realization_residual: float

    def __post_init__(self) -> None:
        nonnegative = (
            "elapsed_policy_time",
            "terminal_error",
            "normalized_terminal_error",
            "path_length_u",
            "path_length_q",
            "path_length_x",
            "max_potential_increase",
            "max_coordinate_realization_residual",
        )
        for name in (
            "elapsed_policy_time",
            "terminal_error",
            "normalized_terminal_error",
            "initial_potential",
            "final_potential",
            "potential_decrease",
            "path_length_u",
            "path_length_q",
            "path_length_x",
            "max_potential_increase",
            "max_coordinate_realization_residual",
        ):
            value = finite_scalar(cast(float, getattr(self, name)), name=name)
            if name in nonnegative and value < 0.0:
                raise ValueError(f"{name} must be nonnegative")
            object.__setattr__(self, name, value)
        for name in (
            "peak_rate_utilization",
            "initial_coordinate_command_jump",
            "max_coordinate_command_delta",
            "initial_actuator_command_jump",
            "max_actuator_command_delta",
        ):
            optional_value = cast(float | None, getattr(self, name))
            if optional_value is not None:
                finite = finite_scalar(optional_value, name=name)
                if finite < 0.0:
                    raise ValueError(f"{name} must be nonnegative")
                object.__setattr__(self, name, finite)
        if self.potential_increase_count < 0:
            raise ValueError("potential_increase_count must be nonnegative")

    def to_dict(self) -> dict[str, Any]:
        return {
            "elapsed_policy_time": self.elapsed_policy_time,
            "terminal_error": self.terminal_error,
            "normalized_terminal_error": self.normalized_terminal_error,
            "initial_potential": self.initial_potential,
            "final_potential": self.final_potential,
            "potential_decrease": self.potential_decrease,
            "path_length_u": self.path_length_u,
            "path_length_q": self.path_length_q,
            "path_length_x": self.path_length_x,
            "peak_rate_utilization": _optional_float(
                self.peak_rate_utilization
            ),
            "initial_coordinate_command_jump": _optional_float(
                self.initial_coordinate_command_jump
            ),
            "max_coordinate_command_delta": _optional_float(
                self.max_coordinate_command_delta
            ),
            "initial_actuator_command_jump": _optional_float(
                self.initial_actuator_command_jump
            ),
            "max_actuator_command_delta": _optional_float(
                self.max_actuator_command_delta
            ),
            "potential_increase_count": self.potential_increase_count,
            "max_potential_increase": self.max_potential_increase,
            "max_coordinate_realization_residual": (
                self.max_coordinate_realization_residual
            ),
        }


@dataclass(frozen=True, slots=True)
class FlowResult:
    """A complete attempted trajectory, including all accepted states."""

    spec: FlowRunSpec
    terminal_code: str
    terminal_message: str | None
    terminal_event: FlowTerminalEvent
    states: tuple[FlowState, ...]
    steps: tuple[FlowStep, ...]
    metrics: FlowMetrics

    def __post_init__(self) -> None:
        if self.terminal_code not in TERMINAL_CODES:
            raise ValueError(f"unknown terminal code {self.terminal_code!r}")
        if self.terminal_event.code != self.terminal_code:
            raise ValueError("terminal_event code must match terminal_code")
        if not self.states and self.terminal_code not in (
            TERMINAL_START_UNAVAILABLE,
            TERMINAL_SNAPSHOT_INVALID,
        ):
            raise ValueError(
                "only an unavailable or invalid start may have no accepted states"
            )

    @property
    def final_state(self) -> FlowState | None:
        return None if not self.states else self.states[-1]

    @property
    def final_t(self) -> float:
        return 0.0 if not self.states else self.states[-1].t

    @property
    def final_u(self) -> Vector:
        return self.spec.start_u if not self.states else self.states[-1].u

    @property
    def final_q(self) -> Vector:
        return self.spec.start_q if not self.states else self.states[-1].q

    @property
    def final_x(self) -> Vector:
        return self.spec.start_x if not self.states else self.states[-1].x

    @property
    def completed_steps(self) -> int:
        return max(0, len(self.states) - 1)

    @property
    def attempted_steps(self) -> int:
        return len(self.steps)

    def to_dict(
        self,
        *,
        include_states: bool = True,
        include_steps: bool = True,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "schema_version": FLOW_RESULT_SCHEMA,
            "spec": self.spec.to_dict(),
            "run_id": self.spec.run_id,
            "mechanism_id": self.spec.mechanism_id,
            "arm_id": self.spec.arm_id,
            "case_id": self.spec.case_id,
            "start_id": self.spec.start_id,
            "goal_id": self.spec.goal_id,
            "potential_id": self.spec.potential_id,
            "policy_id": self.spec.policy_id,
            "integration_coordinate": self.spec.integration_coordinate,
            "terminal_code": self.terminal_code,
            "terminal_message": self.terminal_message,
            "terminal_event": self.terminal_event.to_dict(),
            "final_t": self.final_t,
            "final_u": list(self.final_u),
            "final_q": list(self.final_q),
            "final_x": list(self.final_x),
            "completed_steps": self.completed_steps,
            "attempted_steps": self.attempted_steps,
            "metrics": self.metrics.to_dict(),
        }
        if include_states:
            record["states"] = [state.to_dict() for state in self.states]
        if include_steps:
            record["steps"] = [step.to_dict() for step in self.steps]
        return record


__all__ = [
    "FLOW_RESULT_SCHEMA",
    "FLOW_STATE_SCHEMA",
    "FLOW_STEP_SCHEMA",
    "FlowMetrics",
    "FlowPolicyEvaluation",
    "FlowResult",
    "FlowRunSpec",
    "FlowState",
    "FlowStep",
    "FlowTerminalEvent",
    "IntegrationCoordinate",
    "Matrix",
    "POLICY_IDS",
    "POLICY_Q_EUCLIDEAN",
    "POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE",
    "POLICY_STATUS_AVAILABLE",
    "POLICY_STATUS_COVARIANCE_UNAVAILABLE",
    "POLICY_STATUS_SNAPSHOT_INVALID",
    "POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE",
    "POLICY_U_COVARIANT_Q_CONTROL",
    "POLICY_U_EUCLIDEAN",
    "POTENTIAL_IDS",
    "POTENTIAL_PHI_Q",
    "POTENTIAL_PHI_X",
    "PolicyId",
    "PotentialEvaluation",
    "PotentialId",
    "TERMINAL_CODES",
    "TERMINAL_DOMAIN_BOUNDARY_EXIT",
    "TERMINAL_INTEGRATION_NONFINITE",
    "TERMINAL_INVERSE_UNAVAILABLE",
    "TERMINAL_SNAPSHOT_INVALID",
    "TERMINAL_STALLED",
    "TERMINAL_START_UNAVAILABLE",
    "TERMINAL_STATIONARY_NON_GOAL",
    "TERMINAL_SUCCESS",
    "TERMINAL_TIMEOUT",
    "Vector",
    "finite_matrix",
    "finite_scalar",
    "finite_vector",
]
