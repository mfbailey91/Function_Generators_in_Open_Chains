"""Versioned force and normalized loss controls for the P05A candidate."""

from __future__ import annotations

import math
from fractions import Fraction
from typing import Any

import numpy as np

from inequality_mechanisms.adapters.planar_2r_robot import (
    planar_2r_operating_branch_robot,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.mechanisms.gearbox import FixedRatioGearbox
from inequality_mechanisms.mechanisms.operating_branch import affine_operating_branch
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossModel,
    LossStatus,
    prepare_loss_edges,
)


def equal_link_crossing_demand(
    start: tuple[float, float],
    goal: tuple[float, float],
    *,
    q2_bound: float,
    axis_gain: float,
    link_length: float,
) -> dict[str, Any]:
    """Lower-bound +Y axis-one effort where a continuous equal-link path crosses.

    At q1 + q2/2 = 0 the axis-one gravity-free force effort is
    2 L |g| cos(q2/2). The Taylor lower bound 1 - (q2/2)^2/2
    is evaluated exactly for the supplied binary64 geometry.
    """
    values = np.asarray([*start, *goal, q2_bound, axis_gain, link_length])
    if (
        not np.all(np.isfinite(values))
        or not 0 <= q2_bound < math.pi
        or max(abs(start[1]), abs(goal[1])) > q2_bound
        or axis_gain == 0.0
        or link_length <= 0.0
    ):
        return {"status": "invalid_control"}
    coordinates = [Fraction(q[0]) + Fraction(q[1]) / 2 for q in (start, goal)]
    if coordinates[0] * coordinates[1] > 0:
        return {"status": "crossing_not_proven"}
    lower = (
        2
        * Fraction(link_length)
        * abs(Fraction(axis_gain))
        * (1 - Fraction(q2_bound) ** 2 / 8)
    )
    rounded = float(lower)
    if Fraction(rounded) > lower:
        rounded = math.nextafter(rounded, -math.inf)
    return {
        "status": "certified_unit_load_infeasible" if lower > 1 else "unresolved",
        "crossing_coordinates": [float(x) for x in coordinates],
        "axis_one_demand_lower": rounded,
        "axis_one_demand_cos_bound_display": (
            2 * link_length * abs(axis_gain) * math.cos(q2_bound / 2)
        ),
    }


def matched_affine_loss_control(
    *,
    second_gains: tuple[float, float] = (0.75, -1.25),
) -> dict[str, Any]:
    """Compare two independent affine realizations at the same physical Q."""
    first_gains = (0.75, -1.25)

    def arm(gains: tuple[float, float], tag: str) -> AtlasArm:
        branch = affine_operating_branch(
            FixedRatioGearbox(gains, name=tag),
            input_lower=(-1, -1),
            input_upper=(1, 1),
        )
        return AtlasArm(tag, branch, planar_2r_operating_branch_robot(branch), {})

    a, b = [0.0, 0.0], [0.3, 0.2]
    starts, goals = [a, b, a], [b, a, a]
    model = LossModel()
    operands = [
        prepare_loss_edges(item, starts, goals, (0.0, 1.0), edge_n_samples=16)
        .qualify(model)
        .evaluate(3.0)
        for item in (arm(first_gains, "matched_a"), arm(second_gains, "matched_b"))
    ]
    h, k = operands
    fields = ("copper", "drag", "external_work", "shaft_work", "duration", "total")
    residuals = {
        key: float(np.max(np.abs(getattr(h, key) - getattr(k, key)))) for key in fields
    }
    checks = {
        "affine_terms_match": max(residuals.values()) <= 1e-12,
        "feasible": all(
            bool(np.all(x.status == LossStatus.CERTIFIED_FEASIBLE)) for x in operands
        ),
        "reversal_changes_signed_work": all(
            abs(x.external_work[0] + x.external_work[1]) <= 1e-12
            and x.external_work[0] > 0
            and x.external_work[2] == 0.0
            and abs(x.drag[0] - x.drag[1]) <= 1e-12
            for x in operands
        ),
        "power_balance": all(
            bool(
                np.allclose(x.shaft_work, x.external_work + x.drag, rtol=0, atol=1e-12)
            )
            for x in operands
        ),
    }
    return {
        "status": "pass" if all(checks.values()) else "failed",
        "checks": {name: bool(value) for name, value in checks.items()},
        "residuals": residuals,
    }
