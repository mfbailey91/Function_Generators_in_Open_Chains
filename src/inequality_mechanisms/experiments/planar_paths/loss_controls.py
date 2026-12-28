"""Independent algebraic fixtures included in the P04 scientific package."""

from __future__ import annotations

import math
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossModel,
    LossStatus,
    prepare_loss_edges,
)
from inequality_mechanisms.search.timed_paths import solve_timed_path


def loss_controls(repo: Path, protocol: PlanarProtocol) -> dict[str, Any]:
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    mounted = realize_mounted_cases(registry)[0]
    arm = arms_for_realized(mounted, L1=1.0, L2=1.0)["identity_on_shared_q"]
    a, b = [0.0, 0.0], [0.3, 0.0]
    direction = [0, 1]
    duration = 3.0
    model = LossModel()
    prepared = prepare_loss_edges(
        arm, [a, b, a], [b, a, a], direction, edge_n_samples=16
    )
    measured = prepared.qualify(model).evaluate(np.full(3, duration))
    f = model.force_magnitude
    drag = model.drag[0]
    rate = b[0] / duration
    cosine = math.sin(b[0]) / b[0]
    cosine_sq = 0.5 + math.sin(2 * b[0]) / (4 * b[0])
    independent = [
        (
            5 * f * f * cosine_sq
            + sign * 4 * f * drag * rate * cosine
            + (drag * rate) ** 2
        )
        * duration
        for sign in (1, -1)
    ] + [5 * f * f * duration]
    work = np.array([2 * f * math.sin(b[0]), -2 * f * math.sin(b[0]), 0.0])
    shaft_drag = np.array([drag * rate**2 * duration, drag * rate**2 * duration, 0.0])
    errors = {
        "analytic_copper": float(np.max(abs(measured.copper - independent))),
        "analytic_drag": float(np.max(abs(measured.drag - shaft_drag))),
        "signed_external_work": float(np.max(abs(measured.external_work - work))),
        "power_balance": float(np.max(abs(measured.shaft_work - work - shaft_drag))),
    }
    zero = prepared.qualify(LossModel(force_magnitude=0.0, drag=(0.0, 0.0))).evaluate(
        duration
    )
    duplicate = (
        prepare_loss_edges(arm, [a], [b], direction, edge_n_samples=16)
        .qualify(model)
        .evaluate(duration)
    )
    # Every two-move schedule and every allocation of the remaining waits.
    horizon = 5
    edge_moves = np.array([[0, 1], [1, 2]])
    costs = np.array([[3, 1, 2, 4, 5], [4, 2, 1, 3, 5]], dtype=float)
    waits = np.array([1, 0.25, 2], dtype=float)
    exact_wait = math.inf
    exact_nowait = math.inf
    for d0, d1 in product(range(1, horizon + 1), repeat=2):
        left = horizon - d0 - d1
        for w0 in range(left + 1):
            for w1 in range(left - w0 + 1):
                w2 = left - w0 - w1
                value = costs[0, d0 - 1] + costs[1, d1 - 1]
                exact_wait = min(exact_wait, value + float(waits @ [w0, w1, w2]))
                if left == 0:
                    exact_nowait = min(exact_nowait, value)
    with_wait = solve_timed_path(3, edge_moves, costs, 0, 2, wait_loss=waits)
    no_wait = solve_timed_path(3, edge_moves, costs, 0, 2)
    rate_invalid = prepared.qualify(model).evaluate(0.01, indices=[0])
    checks = {
        "independent_integrals": max(errors.values()) <= 1e-12,
        "force_drag_zero": bool(np.array_equal(zero.total, [0.0, 0.0, 0.0])),
        "affine_duplicate": bool(np.array_equal(duplicate.total, measured.total[:1])),
        "reverse_signed_and_positive_wait": bool(
            measured.copper[0] > measured.copper[1] and measured.copper[2] > 0
        ),
        "typed_rate_constraint": rate_invalid.status[0]
        == LossStatus.CERTIFIED_INFEASIBLE_RATE,
        "each_fixture_edge_certified": bool(
            np.all(measured.status == LossStatus.CERTIFIED_FEASIBLE)
        ),
        "all_positive_timed_durations": (
            with_wait.status == no_wait.status == "success"
            and with_wait.loss == exact_wait
            and no_wait.loss == exact_nowait
            and with_wait.move_ticks is not None
            and with_wait.wait_ticks is not None
            and with_wait.move_ticks + with_wait.wait_ticks == horizon
        ),
        "frozen_model_present": protocol.config["p04_losses"]["q_feed"] == 0.1,
    }
    return {
        "status": "pass" if all(checks.values()) else "failed",
        "checks": {name: bool(passed) for name, passed in checks.items()},
        "analytic_residuals": errors,
        "timed_allocation_oracle": {"with_waits": exact_wait, "no_waits": exact_nowait},
    }
