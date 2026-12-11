"""Trajectory, event, rank-loss, and boundary controls for V4.5 flow."""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest
from numpy.typing import ArrayLike
from tests.flows._fixtures import (
    IDENTITY_PLANT,
    LinearFlowPlant,
    linear_snapshot,
    make_spec,
)

from inequality_mechanisms.flows import (
    FlowRunSpec,
    run_potential_flow,
)
from inequality_mechanisms.transmission_geometry import KinematicGeometrySnapshot


@pytest.mark.parametrize(
    "policy_id",
    ("q_euclidean", "u_euclidean", "u_covariant_q_control"),
)
def test_successful_initial_state_has_no_invented_command(
    policy_id: str,
) -> None:
    spec = make_spec(
        IDENTITY_PLANT,
        policy_id=policy_id,
        start_u=(0.0, 0.0),
        q_goal=(0.0, 0.0),
    )
    result = run_potential_flow(IDENTITY_PLANT, spec)
    assert result.terminal_code == "success"
    assert result.final_t == 0.0
    assert result.completed_steps == 0
    assert result.attempted_steps == 0
    assert len(result.states) == 1
    assert result.metrics.path_length_u == 0.0
    assert result.metrics.path_length_q == 0.0
    assert result.metrics.path_length_x == 0.0
    assert result.metrics.initial_coordinate_command_jump is None


@pytest.mark.parametrize(
    "policy_id",
    ("q_euclidean", "u_euclidean", "u_covariant_q_control"),
)
def test_identity_phi_q_matches_explicit_euler_solution(policy_id: str) -> None:
    dt = 0.05
    horizon = 1.0
    start = np.asarray((1.0, -0.5))
    spec = make_spec(
        IDENTITY_PLANT,
        policy_id=policy_id,
        start_u=tuple(start),
        q_goal=(0.0, 0.0),
        dt=dt,
        horizon=horizon,
        success_tolerance=1e-30,
    )
    result = run_potential_flow(IDENTITY_PLANT, spec)
    expected = (1.0 - dt) ** int(horizon / dt) * start
    assert result.terminal_code == "timeout"
    np.testing.assert_allclose(result.final_q, expected, atol=2e-15)
    assert result.completed_steps == 20
    assert result.metrics.potential_increase_count == 0
    assert result.metrics.max_coordinate_realization_residual < 1e-15


def test_constant_anisotropic_u_euclidean_matches_matrix_recurrence() -> None:
    a = np.asarray(((1.6, -0.2), (0.3, 0.7)))
    plant = LinearFlowPlant(
        a=tuple(tuple(float(v) for v in row) for row in a),
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    dt = 0.02
    horizon = 0.4
    spec = make_spec(
        plant,
        policy_id="u_euclidean",
        start_u=(0.5, -0.4),
        q_goal=(0.0, 0.0),
        dt=dt,
        horizon=horizon,
        success_tolerance=1e-30,
    )
    result = run_potential_flow(plant, spec)
    q0 = np.asarray(spec.start_q)
    transition = np.eye(2) - dt * a @ a.T
    expected = np.linalg.matrix_power(transition, result.completed_steps) @ q0
    np.testing.assert_allclose(result.final_q, expected, atol=2e-14)


def test_q_baseline_and_covariant_control_share_discrete_q_path() -> None:
    plant = LinearFlowPlant(
        a=((-1.4, 0.3), (0.1, 0.6)),
        c=((0.8, -0.2), (0.4, 1.3)),
    )
    q_result = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="q_euclidean",
            start_u=(0.4, -0.7),
            q_goal=(0.2, 0.1),
            dt=0.025,
            horizon=0.5,
            success_tolerance=1e-30,
        ),
    )
    covariant = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="u_covariant_q_control",
            start_u=(0.4, -0.7),
            q_goal=(0.2, 0.1),
            dt=0.025,
            horizon=0.5,
            success_tolerance=1e-30,
        ),
    )
    assert len(q_result.states) == len(covariant.states)
    np.testing.assert_allclose(
        [state.q for state in q_result.states],
        [state.q for state in covariant.states],
        atol=3e-15,
    )
    np.testing.assert_allclose(q_result.final_x, covariant.final_x, atol=3e-15)


@pytest.mark.parametrize(
    "a",
    (
        ((1.0, 0.0), (0.0, 0.0)),
        ((0.0, 0.0), (0.0, 0.0)),
    ),
)
def test_rank_loss_forward_flow_stalls_without_fabricated_inverse(
    a: tuple[tuple[float, float], tuple[float, float]],
) -> None:
    plant = LinearFlowPlant(
        a=a,
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    spec = make_spec(
        plant,
        policy_id="u_euclidean",
        start_u=(0.0, 0.0),
        q_goal=(0.0, 1.0),
        dt=0.1,
        horizon=1.0,
        success_tolerance=1e-30,
    )
    result = run_potential_flow(plant, spec)
    assert result.terminal_code == "stalled"
    assert result.completed_steps == 10
    assert result.metrics.path_length_q == 0.0
    assert result.metrics.potential_decrease == 0.0
    assert all(step.policy.raw_u_dot == (0.0, 0.0) for step in result.steps)


def test_nonsquare_covariance_maps_to_typed_inverse_outcome() -> None:
    plant = LinearFlowPlant(
        a=((1.0, 0.0, 0.2), (0.0, 1.0, -0.1)),
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    result = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="u_covariant_q_control",
            start_u=(0.2, -0.1, 0.4),
            q_goal=(0.0, 0.0),
        ),
    )
    assert result.terminal_code == "inverse_unavailable"
    assert result.steps[0].policy.status == "unsupported_covariance_shape"
    assert result.terminal_event.policy_status == "unsupported_covariance_shape"


def test_rank_loss_covariance_terminates_with_detailed_policy_status() -> None:
    plant = LinearFlowPlant(
        a=((1.0, 0.0), (0.0, 0.0)),
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    result = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="u_covariant_q_control",
            start_u=(0.0, 0.0),
            q_goal=(1.0, 1.0),
        ),
    )
    assert result.terminal_code == "inverse_unavailable"
    assert result.completed_steps == 0
    assert result.attempted_steps == 1
    assert result.steps[0].policy.status == "covariance_unavailable"
    assert result.terminal_event.policy_status == "covariance_unavailable"


def test_q_policy_records_inverse_failure_without_advancing() -> None:
    plant = LinearFlowPlant(
        a=((1.0, 0.0), (0.0, 0.0)),
        c=((1.0, 0.0), (0.0, 1.0)),
    )
    result = run_potential_flow(
        plant,
        make_spec(
            plant,
            policy_id="q_euclidean",
            start_u=(0.0, 0.0),
            q_goal=(1.0, 1.0),
        ),
    )
    assert result.terminal_code == "inverse_unavailable"
    assert result.final_q == (0.0, 0.0)
    assert result.completed_steps == 0
    assert result.terminal_event.time_bracket == (0.0, 0.1)
    assert result.terminal_event.attempted_q == pytest.approx((0.1, 0.1))


def test_cartesian_non_goal_zero_gradient_is_stationary() -> None:
    plant = LinearFlowPlant(
        a=((1.0, 0.0), (0.0, 1.0)),
        c=((1.0, 0.0), (0.0, 0.0)),
    )
    base = make_spec(
        plant,
        policy_id="u_euclidean",
        potential_id="phi_x",
        start_u=(0.0, 0.0),
        q_goal=(0.0, 0.0),
    )
    spec = replace(base, x_goal=(0.0, 1.0))
    result = run_potential_flow(plant, spec)
    assert result.terminal_code == "stationary_non_goal"
    assert result.completed_steps == 0
    assert result.attempted_steps == 0
    assert result.metrics.normalized_terminal_error == pytest.approx(0.5)


def test_boundary_crossing_is_rejected_without_clipping() -> None:
    plant = LinearFlowPlant(
        a=((1.0, 0.0), (0.0, 1.0)),
        c=((1.0, 0.0), (0.0, 1.0)),
        q_bound=1.0,
    )
    spec = make_spec(
        plant,
        policy_id="q_euclidean",
        start_u=(0.9, 0.0),
        q_goal=(2.0, 0.0),
        dt=0.2,
        horizon=1.0,
        success_tolerance=1e-30,
    )
    result = run_potential_flow(plant, spec)
    assert result.terminal_code == "domain_boundary_exit"
    assert result.final_q == pytest.approx((0.9, 0.0))
    assert result.completed_steps == 0
    assert result.metrics.path_length_q == 0.0
    assert result.terminal_event.time_bracket == (0.0, 0.2)
    assert result.terminal_event.attempted_q == pytest.approx((1.12, 0.0))


class _UnavailableStartPlant:
    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        from inequality_mechanisms.flows import FlowStartUnavailable

        raise FlowStartUnavailable("synthetic unavailable start")

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        raise AssertionError("unavailable start must not advance")


class _InvalidStartPlant:
    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        raise ValueError("synthetic corrupt start snapshot")

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        raise AssertionError("invalid start must not advance")


def test_unavailable_and_invalid_starts_are_distinct_typed_attempts() -> None:
    spec = make_spec(IDENTITY_PLANT, policy_id="q_euclidean")
    unavailable = run_potential_flow(_UnavailableStartPlant(), spec)
    invalid = run_potential_flow(_InvalidStartPlant(), spec)
    assert unavailable.terminal_code == "start_unavailable"
    assert invalid.terminal_code == "snapshot_invalid"
    assert unavailable.states == ()
    assert invalid.states == ()
    assert unavailable.final_u == spec.start_u
    assert invalid.final_q == spec.start_q


class _NumericalFailurePlant:
    def __init__(self) -> None:
        self.calls = 0

    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        self.calls += 1
        if self.calls > 1:
            raise np.linalg.LinAlgError("synthetic numerical failure")
        return linear_snapshot(u, np.eye(2), np.eye(2))

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        self.calls += 1
        raise np.linalg.LinAlgError("synthetic numerical failure")


def test_numerical_candidate_failure_is_not_mislabeled_snapshot_invalid() -> None:
    plant = _NumericalFailurePlant()
    result = run_potential_flow(
        plant,
        make_spec(IDENTITY_PLANT, policy_id="u_euclidean"),
    )
    assert result.terminal_code == "integration_nonfinite"
    assert result.completed_steps == 0
    assert result.attempted_steps == 1


class _NonlinearFreshPlant:
    """q=(u0+u0^2/2,u1), with a changing J_g."""

    def __init__(self) -> None:
        self.calls = 0

    def snapshot_at_u(self, u: ArrayLike) -> KinematicGeometrySnapshot:
        self.calls += 1
        u_array = np.asarray(u, dtype=np.float64)
        jacobian = np.asarray(((1.0 + u_array[0], 0.0), (0.0, 1.0)))
        base = linear_snapshot(u_array, jacobian, np.eye(2))
        q = (float(u_array[0] + 0.5 * u_array[0] ** 2), float(u_array[1]))
        return replace(base, q=q, x=q)

    def snapshot_at_q(self, q: ArrayLike) -> KinematicGeometrySnapshot:
        q_array = np.asarray(q, dtype=np.float64)
        u0 = -1.0 + np.sqrt(1.0 + 2.0 * q_array[0])
        return self.snapshot_at_u((u0, q_array[1]))


def test_every_advance_uses_fresh_current_geometry() -> None:
    plant = _NonlinearFreshPlant()
    start = plant.snapshot_at_u((0.5, -0.2))
    spec = FlowRunSpec(
        run_id="nonlinear_fresh",
        mechanism_id="synthetic_nonlinear",
        arm_id="synthetic_arm",
        case_id="synthetic_case",
        start_id="start",
        goal_id="goal",
        potential_id="phi_q",
        policy_id="u_euclidean",
        start_u=start.u,
        start_q=start.q,
        start_x=start.x,
        q_goal=(0.0, 0.0),
        x_goal=(0.0, 0.0),
        length_scale=2.0,
        dt=0.1,
        horizon=0.3,
        success_tolerance=1e-30,
    )
    before = plant.calls
    result = run_potential_flow(plant, spec)
    assert plant.calls - before == result.completed_steps + 1
    j00 = [step.j_u_to_q[0][0] for step in result.steps]
    assert len(set(j00)) == len(j00)


def test_result_transport_is_strict_json_without_nan() -> None:
    result = run_potential_flow(
        IDENTITY_PLANT,
        make_spec(IDENTITY_PLANT, policy_id="q_euclidean", horizon=0.2),
    )
    text = json.dumps(result.to_dict(), allow_nan=False, sort_keys=True)
    assert "NaN" not in text
    assert "Infinity" not in text
    decoded = json.loads(text)
    assert decoded["completed_steps"] == result.completed_steps
