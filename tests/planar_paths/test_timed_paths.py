"""Check exact deadlines and kinetic-agnostic time-layer planning."""

from __future__ import annotations

import itertools
import math

import numpy as np
import pytest

from inequality_mechanisms.search.timed_paths import (
    solve_timed_path,
    timed_work_cardinality,
)


def _exhaustive_loss(
    pairs: list[tuple[int, int]],
    moves: list[list[float]],
    waits: list[float] | None,
    start: int,
    goal: int,
    horizon: int,
) -> float:
    """Enumerate the tiny fixture's entire walk tree without label pruning."""
    outcomes = []

    def walk(vertex: int, tick: int, total: float) -> None:
        if tick == horizon:
            if vertex == goal:
                outcomes.append(total)
            return
        for (source, target), by_duration in zip(pairs, moves, strict=True):
            if source == vertex:
                for duration, loss in enumerate(by_duration[: horizon - tick], 1):
                    if math.isfinite(loss):
                        walk(target, tick + duration, total + loss)
        if waits is not None and math.isfinite(waits[vertex]):
            walk(vertex, tick + 1, total + waits[vertex])

    walk(start, 0, 0.0)
    return min(outcomes, default=math.inf)


@pytest.mark.parametrize("wait", [False, True])
def test_forward_layers_match_exhaustive_directed_walks(wait: bool) -> None:
    rng = np.random.default_rng(491601)
    pairs = [(u, v) for u, v in itertools.product(range(3), repeat=2) if u != v]
    horizon = 4
    for _ in range(18):
        costs = rng.integers(0, 8, size=(len(pairs), horizon)).astype(float)
        costs[rng.random(costs.shape) < 0.35] = np.inf
        stop = rng.random(3).tolist() if wait else None
        want = _exhaustive_loss(pairs, costs.tolist(), stop, 0, 2, horizon)
        result = solve_timed_path(3, pairs, costs, 0, 2, wait_loss=stop)
        if not math.isfinite(want):
            assert result.status == "infeasible"
            assert result.loss is None
            continue
        assert result.status == "success" and result.loss == want
        assert result.optimistic_loss == want
        assert result.move_ticks is not None and result.wait_ticks is not None
        assert result.move_ticks + result.wait_ticks == horizon
        assert result.steps[0].source == 0 and result.steps[0].depart_tick == 0
        assert result.steps[-1].target == 2 and result.steps[-1].arrival_tick == horizon
        for before, after in itertools.pairwise(result.steps):
            assert before.target == after.source
            assert before.arrival_tick == after.depart_tick
        cardinality = timed_work_cardinality(3, len(pairs), horizon, allow_wait=wait)
        assert result.attempted_relaxations <= cardinality.total_arcs


def test_all_move_durations_and_charged_waits_at_exact_deadline() -> None:
    waits = [0.25, 4.0]
    with_wait = solve_timed_path(
        2,
        [(0, 1)],
        [[1.0, 8.0, 9.0]],
        0,
        1,
        wait_loss=waits,
    )
    assert with_wait.loss == 1.5
    assert (with_wait.move_ticks, with_wait.wait_ticks) == (1, 2)
    assert tuple(step.edge_index for step in with_wait.steps) == (None, None, 0)

    without_wait = solve_timed_path(2, [(0, 1)], [[1.0, 8.0, 9.0]], 0, 1)
    assert without_wait.loss == 9.0
    assert (without_wait.move_ticks, without_wait.wait_ticks) == (3, 0)
    assert without_wait.steps[0].arrival_tick == 3
    assert solve_timed_path(2, [(0, 1)], [[1.0, 8.0, 9.0]], 1, 0).status == (
        "infeasible"
    )


def test_zero_horizon_and_zero_motion_waits_are_typed() -> None:
    zero = solve_timed_path(2, [(0, 1)], np.empty((1, 0)), 0, 0)
    assert zero.status == "success"
    assert zero.motion_status == "zero_motion"
    assert zero.loss == 0 and zero.steps == ()
    assert zero.move_ticks == zero.wait_ticks == zero.attempted_relaxations == 0
    assert solve_timed_path(2, [(0, 1)], np.empty((1, 0)), 0, 1).status == (
        "infeasible"
    )
    stationary = solve_timed_path(
        1,
        [],
        np.empty((0, 3)),
        0,
        0,
        wait_loss=[0.5],
    )
    assert stationary.status == "success" and stationary.motion_status == "zero_motion"
    assert stationary.loss == 1.5 and stationary.wait_ticks == 3
    assert all(step.edge_index is None for step in stationary.steps)
    assert solve_timed_path(1, [], np.empty((0, 3)), 0, 0).status == "infeasible"


def test_zero_loss_directed_tie_is_stable_across_edge_orders() -> None:
    pairs = [(0, 2), (2, 3), (0, 1), (1, 3)]
    moves = [[0.0, np.inf]] * len(pairs)
    for oriented in (pairs, pairs[::-1]):
        result = solve_timed_path(4, oriented, moves, 0, 3)
        assert result.loss == 0.0
        assert tuple(step.target for step in result.steps) == (1, 3)


def test_unresolved_candidate_can_change_feasibility_or_certified_optimum() -> None:
    possible = solve_timed_path(
        2,
        [(0, 1)],
        [[np.inf]],
        0,
        1,
        move_unresolved=[[True]],
    )
    assert possible.status == "unresolved"
    assert possible.loss is None and possible.optimistic_loss == 0.0

    goal_without_wait = [[1.0, 5.0]]
    decoded = solve_timed_path(
        2,
        [(0, 1)],
        goal_without_wait,
        0,
        1,
        wait_loss=[1.0, np.inf],
        wait_unresolved=[True, False],
    )
    assert decoded.status == "unresolved"
    assert decoded.loss == 5.0 and decoded.optimistic_loss == 2.0
    assert decoded.move_ticks == 2 and decoded.wait_ticks == 0

    irrelevant = solve_timed_path(
        2,
        [(0, 1)],
        goal_without_wait,
        0,
        1,
        wait_loss=[10.0, np.inf],
        wait_unresolved=[True, False],
    )
    assert irrelevant.status == "success"
    assert irrelevant.loss == irrelevant.optimistic_loss == 5.0


def test_relaxation_caps_have_distinct_status_and_keep_certified_incumbent() -> None:
    too_small = solve_timed_path(
        2,
        [(0, 1)],
        [[1.0]],
        0,
        1,
        max_relaxations=0,
    )
    assert too_small.status == "budget_exhausted"
    assert too_small.attempted_relaxations == 0
    assert too_small.loss is None

    censored = solve_timed_path(
        2,
        [(0, 1)],
        [[1.0, 5.0]],
        0,
        1,
        wait_loss=[1.0, np.inf],
        wait_unresolved=[True, False],
        max_relaxations=2,
    )
    assert censored.status == "budget_exhausted"
    assert censored.loss == 5.0 and censored.optimistic_loss is None
    assert censored.attempted_relaxations == 2
    assert censored.steps[-1].arrival_tick == 2


@pytest.mark.parametrize(
    ("edges", "loss", "options"),
    [
        ([(0, 1), (0, 1)], [[1.0], [1.0]], {}),
        ([(0, 0)], [[0.0]], {}),
        ([(0, 2)], [[1.0]], {}),
        ([(0.0, 1.0)], [[1.0]], {}),
        ([(0, 1)], [[-1.0]], {}),
        ([(0, 1)], [[np.nan]], {}),
        ([(0, 1)], [[1.0]], {"move_unresolved": [[0]]}),
        ([(0, 1)], [[1.0]], {"wait_unresolved": [True, False]}),
        ([(0, 1)], [[1.0]], {"max_relaxations": -1}),
    ],
)
def test_invalid_topology_cost_and_work_arguments_are_rejected(
    edges: list[tuple[int, int]], loss: list[list[float]], options: dict[str, object]
) -> None:
    with pytest.raises(ValueError):
        solve_timed_path(2, edges, loss, 0, 1, **options)  # type: ignore[arg-type]
