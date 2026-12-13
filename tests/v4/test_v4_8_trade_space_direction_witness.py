"""Direction provenance for V4.6 velocity/force trade-space joins."""

from __future__ import annotations

import copy
import math
from typing import Any

import pytest

from inequality_mechanisms.analysis.v4 import trade_space_comparisons as comparisons


def _records(
    *,
    velocity_direction: list[float],
    force_direction: list[float],
) -> tuple[dict[str, Any], dict[str, Any]]:
    witness = {
        "u": [-0.1, 0.12],
        "q": [-0.2, 0.1],
        "x": [1.7, -0.2],
        "j_g": [[1.0, 0.0], [0.0, 1.0]],
        "j_f": [[0.1, -0.2], [1.0, 0.8]],
        "j_xu": [[0.1, -0.2], [1.0, 0.8]],
    }
    velocity = {
        **copy.deepcopy(witness),
        "directions": {"task": list(velocity_direction)},
        "rate_limits": [1.0, 1.0],
    }
    force = {
        **copy.deepcopy(witness),
        "direction": list(force_direction),
        "actuator_effort_limits": [1.0, 1.0],
    }
    return velocity, force


def test_non_axis_task_binds_raw_force_and_normalized_velocity() -> None:
    # Authentic neutral-bank compass direction at 5*tau/8. The velocity
    # producer's max-component rescale plus norm changes both values by one ULP.
    declared = [-0.7071067811865477, -0.7071067811865475]
    normalized = [-0.7071067811865476, -0.7071067811865474]
    velocity, force = _records(
        velocity_direction=normalized,
        force_direction=declared,
    )

    joined = comparisons._witness(
        velocity,
        force,
        task_direction=declared,
    )
    assert joined["direction"] == declared


def test_direction_join_accepts_only_portable_velocity_roundoff() -> None:
    declared = [-0.7071067811865477, -0.7071067811865475]
    normalized = [-0.7071067811865476, -0.7071067811865474]
    rounded = [math.nextafter(value, math.inf) for value in normalized]
    velocity, force = _records(
        velocity_direction=rounded,
        force_direction=declared,
    )
    comparisons._witness(velocity, force, task_direction=declared)

    force["direction"][0] = math.nextafter(declared[0], math.inf)
    with pytest.raises(
        comparisons.TradeSpaceComparisonError,
        match="force direction differs from the declared task direction",
    ):
        comparisons._witness(velocity, force, task_direction=declared)


def test_direction_join_rejects_swapped_axes_and_wrong_task() -> None:
    declared = [-0.7071067811865475, 0.7071067811865476]
    velocity, force = _records(
        velocity_direction=[0.7071067811865476, -0.7071067811865475],
        force_direction=declared,
    )
    with pytest.raises(
        comparisons.TradeSpaceComparisonError,
        match="velocity direction differs from normalized task direction",
    ):
        comparisons._witness(velocity, force, task_direction=declared)

    wrong = [1.0, 0.0]
    velocity, force = _records(
        velocity_direction=wrong,
        force_direction=wrong,
    )
    with pytest.raises(
        comparisons.TradeSpaceComparisonError,
        match="force direction differs from the declared task direction",
    ):
        comparisons._witness(velocity, force, task_direction=declared)
