"""Analytical and finite-difference controls for V4.5 potentials."""

from __future__ import annotations

import numpy as np
import pytest
from tests.flows._fixtures import linear_snapshot

from inequality_mechanisms.flows import (
    evaluate_phi_q,
    evaluate_phi_x,
    evaluate_potential,
)


def test_phi_q_value_gradient_and_success_are_exact() -> None:
    result = evaluate_phi_q((1.0, -2.0), (0.5, 1.0))
    np.testing.assert_allclose(result.gradient_q, (0.5, -3.0))
    assert result.value == pytest.approx(4.625)
    assert result.error_norm == pytest.approx(np.sqrt(9.25))
    assert result.normalized_error == result.error_norm
    assert result.goal_reached is False

    at_goal = evaluate_phi_q((0.5, 1.0), (0.5, 1.0))
    assert at_goal.value == 0.0
    assert at_goal.goal_reached is True


def test_phi_x_matches_constant_linear_gradient() -> None:
    c = np.asarray(((2.0, -1.0), (0.5, 3.0)))
    q = np.asarray((0.4, -0.3))
    offset = np.asarray((0.2, -0.1))
    x = c @ q + offset
    goal = np.asarray((-0.3, 0.7))
    length = 2.5
    result = evaluate_phi_x(x, c, goal, length_scale=length)
    expected = c.T @ (x - goal) / length**2
    np.testing.assert_allclose(result.gradient_q, expected, rtol=0.0, atol=1e-15)
    assert result.value == pytest.approx(
        np.dot(x - goal, x - goal) / (2.0 * length**2)
    )
    assert result.normalized_error == pytest.approx(
        np.linalg.norm(x - goal) / length
    )


@pytest.mark.parametrize("potential_id", ["phi_q", "phi_x"])
def test_potential_gradients_pass_centered_finite_differences(
    potential_id: str,
) -> None:
    a = np.eye(2)
    c = np.asarray(((1.7, -0.4), (0.3, 1.2)))
    q = np.asarray((0.35, -0.2))
    q_goal = np.asarray((-0.1, 0.25))
    x_goal = c @ q_goal
    snapshot = linear_snapshot(q, a, c)
    evaluated = evaluate_potential(
        snapshot,
        potential_id,
        q_goal,
        x_goal,
        2.0,
    )
    step = 1e-6
    numerical = np.zeros(2)
    for index in range(2):
        direction = np.zeros(2)
        direction[index] = step
        plus = linear_snapshot(q + direction, a, c)
        minus = linear_snapshot(q - direction, a, c)
        plus_value = evaluate_potential(
            plus, potential_id, q_goal, x_goal, 2.0
        ).value
        minus_value = evaluate_potential(
            minus, potential_id, q_goal, x_goal, 2.0
        ).value
        numerical[index] = (plus_value - minus_value) / (2.0 * step)
    np.testing.assert_allclose(
        evaluated.gradient_q,
        numerical,
        rtol=2e-9,
        atol=2e-10,
    )


@pytest.mark.parametrize(
    ("call", "match"),
    [
        (lambda: evaluate_phi_q((1.0, 2.0), (0.0,)), "shape"),
        (
            lambda: evaluate_phi_x(
                (1.0, 2.0),
                ((1.0, 0.0),),
                (0.0, 0.0),
                length_scale=1.0,
            ),
            "rows",
        ),
        (
            lambda: evaluate_phi_x(
                (1.0, 2.0),
                np.eye(2),
                (0.0, 0.0),
                length_scale=0.0,
            ),
            "length_scale",
        ),
    ],
)
def test_invalid_potential_inputs_fail_closed(call: object, match: str) -> None:
    with pytest.raises(ValueError, match=match):
        call()  # type: ignore[operator]


def test_dispatch_rejects_unknown_potential() -> None:
    snapshot = linear_snapshot((0.0, 0.0), np.eye(2), np.eye(2))
    with pytest.raises(ValueError, match="unknown potential_id"):
        evaluate_potential(snapshot, "renormalized", (0.0, 0.0), (0.0, 0.0), 1.0)
