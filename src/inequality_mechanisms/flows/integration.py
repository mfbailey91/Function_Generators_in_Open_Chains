"""Coordinate-aware explicit-Euler integration for V4.5 potential flow."""

from __future__ import annotations

from typing import Any, Protocol

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.flows.policies import evaluate_flow_policy
from inequality_mechanisms.flows.potentials import evaluate_potential
from inequality_mechanisms.flows.records import (
    POLICY_STATUS_COVARIANCE_UNAVAILABLE,
    POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE,
    POTENTIAL_PHI_Q,
    TERMINAL_DOMAIN_BOUNDARY_EXIT,
    TERMINAL_INTEGRATION_NONFINITE,
    TERMINAL_INVERSE_UNAVAILABLE,
    TERMINAL_SNAPSHOT_INVALID,
    TERMINAL_STALLED,
    TERMINAL_START_UNAVAILABLE,
    TERMINAL_STATIONARY_NON_GOAL,
    TERMINAL_SUCCESS,
    TERMINAL_TIMEOUT,
    FlowMetrics,
    FlowResult,
    FlowRunSpec,
    FlowState,
    FlowStep,
    FlowTerminalEvent,
    PotentialEvaluation,
    finite_vector,
)
from inequality_mechanisms.transmission_geometry import KinematicGeometrySnapshot


class FlowPlant(Protocol):
    """Certified realization in both declared integration coordinates."""

    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        """Return a fresh certified snapshot at U."""

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        """Return the unique fresh certified snapshot at Q."""


class FlowBoundaryExit(ValueError):
    """A proposed state lies outside the certified mounted branch."""

    failure_code = TERMINAL_DOMAIN_BOUNDARY_EXIT

    def __init__(
        self,
        message: str,
        *,
        attempted_u: ArrayLike | None = None,
        attempted_q: ArrayLike | None = None,
    ) -> None:
        super().__init__(message)
        self.attempted_u = (
            None
            if attempted_u is None
            else finite_vector(attempted_u, name="attempted_u")
        )
        self.attempted_q = (
            None
            if attempted_q is None
            else finite_vector(attempted_q, name="attempted_q")
        )


class FlowInverseUnavailable(ValueError):
    """A proposed Q state has no unique certified U realization."""

    failure_code = TERMINAL_INVERSE_UNAVAILABLE

    def __init__(
        self,
        message: str,
        *,
        attempted_q: ArrayLike,
        attempted_u: ArrayLike | None = None,
    ) -> None:
        super().__init__(message)
        self.attempted_q = finite_vector(attempted_q, name="attempted_q")
        self.attempted_u = (
            None
            if attempted_u is None
            else finite_vector(attempted_u, name="attempted_u")
        )


class FlowStartUnavailable(ValueError):
    """A retained start cannot be certified or uniquely realized."""

    failure_code = TERMINAL_START_UNAVAILABLE


def _start_values(spec: FlowRunSpec) -> tuple[float, float, float]:
    if spec.potential_id == POTENTIAL_PHI_Q:
        error = float(
            np.linalg.norm(np.asarray(spec.start_q) - np.asarray(spec.q_goal))
        )
        return 0.5 * error * error, error, error
    error = float(
        np.linalg.norm(np.asarray(spec.start_x) - np.asarray(spec.x_goal))
    )
    normalized = error / spec.length_scale
    return 0.5 * normalized * normalized, error, normalized


def _empty_start_result(
    spec: FlowRunSpec,
    *,
    code: str,
    message: str,
    detail: dict[str, Any] | None = None,
) -> FlowResult:
    potential, error, normalized = _start_values(spec)
    event = FlowTerminalEvent(
        code=code,
        time=0.0,
        message=message,
        attempted_u=spec.start_u,
        attempted_q=spec.start_q,
        detail={} if detail is None else detail,
    )
    metrics = FlowMetrics(
        elapsed_policy_time=0.0,
        terminal_error=error,
        normalized_terminal_error=normalized,
        initial_potential=potential,
        final_potential=potential,
        potential_decrease=0.0,
        path_length_u=0.0,
        path_length_q=0.0,
        path_length_x=0.0,
        peak_rate_utilization=None,
        initial_coordinate_command_jump=None,
        max_coordinate_command_delta=None,
        initial_actuator_command_jump=None,
        max_actuator_command_delta=None,
        potential_increase_count=0,
        max_potential_increase=0.0,
        max_coordinate_realization_residual=0.0,
    )
    return FlowResult(
        spec=spec,
        terminal_code=code,
        terminal_message=message,
        terminal_event=event,
        states=(),
        steps=(),
        metrics=metrics,
    )


def _potential(
    spec: FlowRunSpec, snapshot: KinematicGeometrySnapshot
) -> PotentialEvaluation:
    return evaluate_potential(
        snapshot,
        spec.potential_id,
        spec.q_goal,
        spec.x_goal,
        spec.length_scale,
        success_tolerance=spec.success_tolerance,
    )


def _state(
    index: int,
    t: float,
    snapshot: KinematicGeometrySnapshot,
    potential: PotentialEvaluation,
    residual: float,
) -> FlowState:
    return FlowState(
        index=index,
        t=t,
        u=tuple(float(value) for value in snapshot.u),
        q=tuple(float(value) for value in snapshot.q),
        x=tuple(float(value) for value in snapshot.x),
        potential=potential,
        coordinate_realization_residual=residual,
    )


def _matches_start(
    spec: FlowRunSpec, snapshot: KinematicGeometrySnapshot
) -> tuple[bool, dict[str, Any]]:
    discrepancies: dict[str, Any] = {}
    matches = True
    for name, declared, live in zip(
        ("u", "q", "x"),
        (spec.start_u, spec.start_q, spec.start_x),
        (snapshot.u, snapshot.q, snapshot.x),
        strict=True,
    ):
        declared_array = np.asarray(declared, dtype=np.float64)
        live_array = np.asarray(live, dtype=np.float64)
        if declared_array.shape != live_array.shape:
            matches = False
            discrepancies[name] = {
                "declared_shape": list(declared_array.shape),
                "live_shape": list(live_array.shape),
            }
            continue
        residual = float(np.linalg.norm(declared_array - live_array))
        discrepancies[name] = {"residual": residual}
        if not np.allclose(
            declared_array,
            live_array,
            rtol=0.0,
            atol=spec.state_match_tolerance,
        ):
            matches = False
    return matches, discrepancies


def _stall_change(states: list[FlowState], window: float) -> float:
    final = states[-1]
    start_time = max(0.0, final.t - window)
    baseline = next(state for state in states if state.t >= start_time - 1e-15)
    return abs(final.potential.value - baseline.potential.value)


def _finalize(
    spec: FlowRunSpec,
    *,
    code: str,
    message: str | None,
    event: FlowTerminalEvent,
    states: list[FlowState],
    steps: list[FlowStep],
    paths: tuple[float, float, float],
    coordinate_deltas: list[float],
    actuator_deltas: list[float],
    rate_utilizations: list[float],
    potential_increases: list[float],
) -> FlowResult:
    initial = states[0]
    final = states[-1]
    metrics = FlowMetrics(
        elapsed_policy_time=final.t,
        terminal_error=final.potential.error_norm,
        normalized_terminal_error=final.potential.normalized_error,
        initial_potential=initial.potential.value,
        final_potential=final.potential.value,
        potential_decrease=initial.potential.value - final.potential.value,
        path_length_u=paths[0],
        path_length_q=paths[1],
        path_length_x=paths[2],
        peak_rate_utilization=(
            None if not rate_utilizations else max(rate_utilizations)
        ),
        initial_coordinate_command_jump=(
            None if not coordinate_deltas else coordinate_deltas[0]
        ),
        max_coordinate_command_delta=(
            None if not coordinate_deltas else max(coordinate_deltas)
        ),
        initial_actuator_command_jump=(
            None if not actuator_deltas else actuator_deltas[0]
        ),
        max_actuator_command_delta=(
            None if not actuator_deltas else max(actuator_deltas)
        ),
        potential_increase_count=len(potential_increases),
        max_potential_increase=max(potential_increases, default=0.0),
        max_coordinate_realization_residual=max(
            state.coordinate_realization_residual for state in states
        ),
    )
    return FlowResult(
        spec=spec,
        terminal_code=code,
        terminal_message=message,
        terminal_event=event,
        states=tuple(states),
        steps=tuple(steps),
        metrics=metrics,
    )


def run_potential_flow(plant: FlowPlant, spec: FlowRunSpec) -> FlowResult:
    """Run one deterministic trajectory in the policy's declared coordinate."""
    try:
        snapshot = plant.snapshot_at_u(spec.start_u)
    except (FlowStartUnavailable, FlowBoundaryExit, FlowInverseUnavailable) as exc:
        return _empty_start_result(
            spec,
            code=TERMINAL_START_UNAVAILABLE,
            message=str(exc),
            detail={"exception_type": type(exc).__name__},
        )
    except (ValueError, ArithmeticError) as exc:
        return _empty_start_result(
            spec,
            code=TERMINAL_SNAPSHOT_INVALID,
            message=str(exc),
            detail={"exception_type": type(exc).__name__},
        )

    matches, discrepancies = _matches_start(spec, snapshot)
    if not matches:
        return _empty_start_result(
            spec,
            code=TERMINAL_SNAPSHOT_INVALID,
            message="live start does not match the retained physical start",
            detail={"start_discrepancies": discrepancies},
        )
    try:
        start_potential = _potential(spec, snapshot)
    except (ValueError, ArithmeticError) as exc:
        return _empty_start_result(
            spec,
            code=TERMINAL_SNAPSHOT_INVALID,
            message=str(exc),
            detail={"phase": "start_potential"},
        )

    states = [_state(0, 0.0, snapshot, start_potential, 0.0)]
    steps: list[FlowStep] = []
    path_u = 0.0
    path_q = 0.0
    path_x = 0.0
    coordinate_deltas: list[float] = []
    actuator_deltas: list[float] = []
    rate_utilizations: list[float] = []
    potential_increases: list[float] = []
    coordinate_dimension = (
        len(spec.start_q) if spec.integration_coordinate == "q" else len(spec.start_u)
    )
    previous_coordinate_command = np.zeros(coordinate_dimension, dtype=np.float64)
    previous_actuator_command = np.zeros(len(spec.start_u), dtype=np.float64)
    n_steps = int(round(spec.horizon / spec.dt))

    while True:
        current = states[-1]
        current_potential = current.potential
        if current_potential.goal_reached:
            code = TERMINAL_SUCCESS
            message = None
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
            )
            break

        gradient_norm = float(np.linalg.norm(current_potential.gradient_q))
        if gradient_norm <= spec.stationary_gradient_tolerance:
            code = TERMINAL_STATIONARY_NON_GOAL
            message = "potential gradient is below the declared stationary cutoff"
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
                detail={"gradient_norm": gradient_norm},
            )
            break

        if current.index >= n_steps:
            change = _stall_change(states, spec.stall_window)
            stall_limit = spec.stall_relative_tolerance * max(
                1.0, states[0].potential.value
            )
            if change <= stall_limit:
                code = TERMINAL_STALLED
                message = "terminal-window potential change is below cutoff"
            else:
                code = TERMINAL_TIMEOUT
                message = "declared integration horizon reached"
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
                detail={
                    "terminal_window_potential_change": change,
                    "stall_limit": stall_limit,
                },
            )
            break

        try:
            field = evaluate_flow_policy(
                snapshot,
                current_potential,
                spec.policy_id,
                gain=spec.gain,
                actuator_weight=spec.actuator_weight,
                rate_limits=spec.rate_limits,
            )
        except np.linalg.LinAlgError as exc:
            code = TERMINAL_INTEGRATION_NONFINITE
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
                detail={"phase": "policy_solve"},
            )
            break
        except (ValueError, ArithmeticError) as exc:
            code = TERMINAL_SNAPSHOT_INVALID
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
                detail={"phase": "policy_evaluation"},
            )
            break

        coordinate_command = (
            None
            if field.commanded_coordinate_rate is None
            else np.asarray(field.commanded_coordinate_rate, dtype=np.float64)
        )
        actuator_command = (
            None
            if field.commanded_u_dot is None
            else np.asarray(field.commanded_u_dot, dtype=np.float64)
        )
        coordinate_delta = (
            None
            if coordinate_command is None
            else float(np.linalg.norm(coordinate_command - previous_coordinate_command))
        )
        actuator_delta = (
            None
            if actuator_command is None
            else float(np.linalg.norm(actuator_command - previous_actuator_command))
        )
        steps.append(
            FlowStep(
                index=len(steps),
                t=current.t,
                u=current.u,
                q=current.q,
                x=current.x,
                potential=current_potential,
                policy=field,
                j_u_to_q=tuple(
                    tuple(float(v) for v in row) for row in snapshot.j_u_to_q
                ),
                j_q_to_x=tuple(
                    tuple(float(v) for v in row) for row in snapshot.j_q_to_x
                ),
                j_u_to_x=tuple(
                    tuple(float(v) for v in row) for row in snapshot.j_u_to_x
                ),
                rank_u_to_q=snapshot.rank_u_to_q,
                rank_q_to_x=snapshot.rank_q_to_x,
                rank_u_to_x=snapshot.rank_u_to_x,
                coordinate_command_delta_norm=coordinate_delta,
                actuator_command_delta_norm=actuator_delta,
            )
        )
        if not field.available or coordinate_command is None:
            code = TERMINAL_INVERSE_UNAVAILABLE
            message = "declared covariant policy is unavailable at this state"
            if field.status not in (
                POLICY_STATUS_COVARIANCE_UNAVAILABLE,
                POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE,
            ):
                message = "declared policy produced no integration command"
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
                policy_status=field.status,
            )
            break

        if coordinate_command.shape != (coordinate_dimension,):
            code = TERMINAL_INTEGRATION_NONFINITE
            message = "policy command dimension changed during integration"
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                accepted_u=current.u,
                accepted_q=current.q,
            )
            break
        assert coordinate_delta is not None
        coordinate_deltas.append(coordinate_delta)
        previous_coordinate_command = coordinate_command
        if actuator_command is not None:
            assert actuator_delta is not None
            actuator_deltas.append(actuator_delta)
            previous_actuator_command = actuator_command
        if field.peak_rate_utilization is not None:
            rate_utilizations.append(field.peak_rate_utilization)

        current_coordinate = np.asarray(
            current.q if spec.integration_coordinate == "q" else current.u,
            dtype=np.float64,
        )
        candidate_coordinate = current_coordinate + spec.dt * coordinate_command
        if not np.all(np.isfinite(candidate_coordinate)):
            code = TERMINAL_INTEGRATION_NONFINITE
            message = "Euler candidate is nonfinite"
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
            )
            break

        try:
            candidate_snapshot = (
                plant.snapshot_at_q(candidate_coordinate)
                if spec.integration_coordinate == "q"
                else plant.snapshot_at_u(candidate_coordinate)
            )
        except FlowBoundaryExit as exc:
            code = TERMINAL_DOMAIN_BOUNDARY_EXIT
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
                attempted_u=(
                    exc.attempted_u
                    if exc.attempted_u is not None
                    else (
                        tuple(float(v) for v in candidate_coordinate)
                        if spec.integration_coordinate == "u"
                        else None
                    )
                ),
                attempted_q=(
                    exc.attempted_q
                    if exc.attempted_q is not None
                    else (
                        tuple(float(v) for v in candidate_coordinate)
                        if spec.integration_coordinate == "q"
                        else None
                    )
                ),
            )
            break
        except FlowInverseUnavailable as exc:
            code = TERMINAL_INVERSE_UNAVAILABLE
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
                attempted_u=exc.attempted_u,
                attempted_q=exc.attempted_q,
            )
            break
        except np.linalg.LinAlgError as exc:
            code = TERMINAL_INTEGRATION_NONFINITE
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
                detail={"phase": "candidate_realization"},
            )
            break
        except (ValueError, ArithmeticError) as exc:
            code = TERMINAL_SNAPSHOT_INVALID
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
                detail={"phase": "candidate_snapshot"},
            )
            break

        realized_coordinate = np.asarray(
            candidate_snapshot.q
            if spec.integration_coordinate == "q"
            else candidate_snapshot.u,
            dtype=np.float64,
        )
        if realized_coordinate.shape != candidate_coordinate.shape:
            code = TERMINAL_SNAPSHOT_INVALID
            message = "realized coordinate dimension does not match Euler candidate"
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
            )
            break
        residual = float(np.linalg.norm(realized_coordinate - candidate_coordinate))
        try:
            candidate_potential = _potential(spec, candidate_snapshot)
        except (ValueError, ArithmeticError) as exc:
            code = TERMINAL_SNAPSHOT_INVALID
            message = str(exc)
            event = FlowTerminalEvent(
                code=code,
                time=current.t,
                message=message,
                time_bracket=(current.t, float(current.t + spec.dt)),
                accepted_u=current.u,
                accepted_q=current.q,
                detail={"phase": "candidate_potential"},
            )
            break

        path_u += float(
            np.linalg.norm(np.asarray(candidate_snapshot.u) - np.asarray(snapshot.u))
        )
        path_q += float(
            np.linalg.norm(np.asarray(candidate_snapshot.q) - np.asarray(snapshot.q))
        )
        path_x += float(
            np.linalg.norm(np.asarray(candidate_snapshot.x) - np.asarray(snapshot.x))
        )
        increase = candidate_potential.value - current_potential.value
        if increase > 0.0:
            potential_increases.append(increase)
        next_index = current.index + 1
        states.append(
            _state(
                next_index,
                float(next_index * spec.dt),
                candidate_snapshot,
                candidate_potential,
                residual,
            )
        )
        snapshot = candidate_snapshot

    return _finalize(
        spec,
        code=code,
        message=message,
        event=event,
        states=states,
        steps=steps,
        paths=(path_u, path_q, path_x),
        coordinate_deltas=coordinate_deltas,
        actuator_deltas=actuator_deltas,
        rate_utilizations=rate_utilizations,
        potential_increases=potential_increases,
    )


__all__ = [
    "FlowBoundaryExit",
    "FlowInverseUnavailable",
    "FlowPlant",
    "FlowStartUnavailable",
    "run_potential_flow",
]
