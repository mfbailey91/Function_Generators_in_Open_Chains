"""Algebraic, rank, and no-pseudoinverse controls for V4.5 policies."""

from __future__ import annotations

import numpy as np
import pytest
from tests.flows._fixtures import linear_snapshot

from inequality_mechanisms.flows import (
    POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE,
    POLICY_STATUS_AVAILABLE,
    POLICY_STATUS_COVARIANCE_UNAVAILABLE,
    POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE,
    evaluate_flow_policy,
    evaluate_phi_q,
    evaluate_phi_x,
)
from inequality_mechanisms.transmission_geometry import rank_report


def _required_vector(value: tuple[float, ...] | None) -> np.ndarray:
    assert value is not None
    return np.asarray(value, dtype=np.float64)


def _required_scalar(value: float | None) -> float:
    assert value is not None
    return value


def test_identity_phi_q_has_declared_field_for_all_policies() -> None:
    snapshot = linear_snapshot((1.0, -2.0), np.eye(2), np.eye(2))
    potential = evaluate_phi_q(snapshot.q, (0.0, 0.0))
    for policy_id in (
        "q_euclidean",
        "u_euclidean",
        "u_covariant_q_control",
    ):
        field = evaluate_flow_policy(snapshot, potential, policy_id)
        assert field.available is True
        assert field.status == POLICY_STATUS_AVAILABLE
        np.testing.assert_allclose(_required_vector(field.q_dot), (-1.0, 2.0))
        np.testing.assert_allclose(_required_vector(field.x_dot), (-1.0, 2.0))
        np.testing.assert_allclose(
            _required_vector(field.raw_u_dot), (-1.0, 2.0)
        )
        assert field.applied_scale == 1.0
        assert field.potential_derivative == pytest.approx(-5.0)
        assert field.predicted_potential_derivative == pytest.approx(-5.0)
        assert field.descent_identity_residual == pytest.approx(0.0, abs=1e-15)


def test_signed_anisotropic_fields_match_closed_form() -> None:
    a = np.asarray(((-2.0, 0.4), (0.0, 0.5)))
    snapshot = linear_snapshot((0.3, -0.8), a, np.eye(2))
    goal = np.asarray((0.1, -0.2))
    potential = evaluate_phi_q(snapshot.q, goal)
    h = np.asarray(potential.gradient_q)

    u_field = evaluate_flow_policy(snapshot, potential, "u_euclidean")
    expected_u_dot = -a.T @ h
    expected_q_dot = -a @ a.T @ h
    np.testing.assert_allclose(_required_vector(u_field.raw_u_dot), expected_u_dot)
    np.testing.assert_allclose(_required_vector(u_field.q_dot), expected_q_dot)
    assert u_field.potential_derivative == pytest.approx(h @ expected_q_dot)
    assert _required_scalar(u_field.potential_derivative) <= 0.0

    q_field = evaluate_flow_policy(snapshot, potential, "q_euclidean")
    covariant = evaluate_flow_policy(
        snapshot, potential, "u_covariant_q_control"
    )
    np.testing.assert_allclose(_required_vector(q_field.q_dot), -h)
    np.testing.assert_allclose(
        _required_vector(covariant.raw_u_dot), np.linalg.solve(a, -h)
    )
    np.testing.assert_allclose(
        _required_vector(covariant.q_dot),
        _required_vector(q_field.q_dot),
        atol=1e-15,
    )


def test_cartesian_u_field_matches_composite_mobility_identity() -> None:
    a = np.asarray(((1.5, 0.2), (-0.3, 0.7)))
    c = np.asarray(((1.0, -0.6), (0.4, 1.8)))
    snapshot = linear_snapshot((0.2, -0.5), a, c)
    x_goal = np.asarray((-0.1, 0.3))
    length = 2.4
    potential = evaluate_phi_x(
        snapshot.x,
        snapshot.j_q_to_x,
        x_goal,
        length_scale=length,
    )
    field = evaluate_flow_policy(snapshot, potential, "u_euclidean")
    j_xu = c @ a
    expected_x_dot = -j_xu @ j_xu.T @ (
        np.asarray(snapshot.x) - x_goal
    ) / length**2
    np.testing.assert_allclose(
        _required_vector(field.x_dot), expected_x_dot, atol=2e-16
    )


@pytest.mark.parametrize(
    "a",
    [
        np.asarray(((1.0, 0.0), (0.0, 0.0))),
        np.zeros((2, 2)),
    ],
)
def test_rank_loss_keeps_bounded_forward_field_but_rejects_covariance(
    a: np.ndarray,
) -> None:
    snapshot = linear_snapshot((0.4, -0.2), a, np.eye(2))
    potential = evaluate_phi_q(snapshot.q, (0.2, 0.7))
    forward = evaluate_flow_policy(snapshot, potential, "u_euclidean")
    assert forward.available is True
    assert np.all(np.isfinite(_required_vector(forward.raw_u_dot)))
    assert np.all(np.isfinite(_required_vector(forward.q_dot)))
    assert forward.potential_derivative is not None
    assert forward.potential_derivative <= 1e-15

    covariance = evaluate_flow_policy(
        snapshot, potential, "u_covariant_q_control"
    )
    assert covariance.available is False
    assert covariance.status == POLICY_STATUS_COVARIANCE_UNAVAILABLE
    assert covariance.raw_u_dot is None
    assert covariance.q_dot is None


def test_q_baseline_remains_available_when_actuator_rate_is_not_unique() -> None:
    a = np.asarray(((1.0, 0.0), (0.0, 0.0)))
    snapshot = linear_snapshot((0.4, -0.2), a, np.eye(2))
    potential = evaluate_phi_q(snapshot.q, (0.2, 0.7))
    field = evaluate_flow_policy(snapshot, potential, "q_euclidean")
    assert field.available is True
    assert field.status == POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE
    assert field.actuator_rate_status == POLICY_STATUS_ACTUATOR_RATE_UNAVAILABLE
    assert field.raw_u_dot is None
    np.testing.assert_allclose(
        _required_vector(field.q_dot), -np.asarray(potential.gradient_q)
    )


def test_nonsquare_covariance_is_typed_unsupported() -> None:
    a = np.asarray(((1.0, 0.0, 0.2), (0.0, 1.0, -0.1)))
    snapshot = linear_snapshot((0.2, -0.1, 0.4), a, np.eye(2))
    potential = evaluate_phi_q(snapshot.q, (0.0, 0.0))
    field = evaluate_flow_policy(
        snapshot, potential, "u_covariant_q_control"
    )
    assert field.available is False
    assert field.status == POLICY_STATUS_UNSUPPORTED_COVARIANCE_SHAPE
    assert field.raw_coordinate_rate is None


def test_covariance_uses_inherited_rank_decision_not_fresh_invertibility() -> None:
    identity = np.eye(2)
    inherited_deficient = rank_report(identity, tolerance=2.0)
    snapshot = linear_snapshot(
        (0.5, -0.25),
        identity,
        identity,
        rank_u_to_q=inherited_deficient,
    )
    potential = evaluate_phi_q(snapshot.q, (0.0, 0.0))
    field = evaluate_flow_policy(
        snapshot, potential, "u_covariant_q_control"
    )
    assert field.status == POLICY_STATUS_COVARIANCE_UNAVAILABLE
    assert field.raw_u_dot is None


def test_covariant_policy_never_calls_pseudoinverse(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    snapshot = linear_snapshot(
        (0.4, -0.3),
        ((2.0, 0.1), (0.0, -0.7)),
        np.eye(2),
    )
    potential = evaluate_phi_q(snapshot.q, (0.0, 0.0))

    def forbidden(*args: object, **kwargs: object) -> np.ndarray:
        pytest.fail("covariant control must not use a pseudoinverse")

    monkeypatch.setattr(np.linalg, "pinv", forbidden)
    field = evaluate_flow_policy(
        snapshot, potential, "u_covariant_q_control"
    )
    assert field.available is True


def test_weighted_u_policy_and_rate_utilization_are_unscaled() -> None:
    snapshot = linear_snapshot((1.0, -2.0), np.eye(2), np.eye(2))
    potential = evaluate_phi_q(snapshot.q, (0.0, 0.0))
    field = evaluate_flow_policy(
        snapshot,
        potential,
        "u_euclidean",
        actuator_weight=((2.0, 0.0), (0.0, 4.0)),
        rate_limits=(0.25, 0.5),
    )
    np.testing.assert_allclose(
        _required_vector(field.raw_u_dot), (-0.5, 0.5)
    )
    assert field.peak_rate_utilization == pytest.approx(2.0)
    assert field.commanded_u_dot == field.raw_u_dot
    assert field.applied_scale == 1.0
