"""Independent oracles for the candidate exact-deadline solver."""

from __future__ import annotations

import itertools
import math
from dataclasses import replace

import numpy as np
import pytest

from inequality_mechanisms.search.timed_paths import (
    FloatArray,
    IndexArray,
    Mask,
    TimedStep,
    solve_timed_path,
)
from inequality_mechanisms.search.timed_paths_streaming import (
    directed_hop_bounds,
    solve_timed_path_streaming,
    streaming_memory,
)


def exhaustive(
    pairs: list[tuple[int, int]],
    costs: FloatArray,
    wait_cost: FloatArray,
    goal: int,
) -> tuple[float, tuple[TimedStep, ...]] | None:
    """Enumerate entire tiny walks with no dynamic programming or hop pruning."""
    horizon = costs.shape[1]

    def walk(
        u: int, t: int, prefix: float, steps: tuple[TimedStep, ...]
    ) -> list[tuple[float, tuple[TimedStep, ...]]]:
        if t == horizon:
            return [(prefix, steps)] if u == goal else []
        outcomes = []
        if math.isfinite(wait_cost[u]):
            loss = float(wait_cost[u])
            outcomes.extend(
                walk(
                    u,
                    t + 1,
                    prefix + loss,
                    steps + (TimedStep(u, u, t, t + 1, None, loss),),
                )
            )
        for edge, (source, target) in enumerate(pairs):
            if source != u:
                continue
            for d in range(1, horizon - t + 1):
                loss = float(costs[edge, d - 1])
                if math.isfinite(loss):
                    outcomes.extend(
                        walk(
                            target,
                            t + d,
                            prefix + loss,
                            steps + (TimedStep(u, target, t, t + d, edge, loss),),
                        )
                    )
        return outcomes

    def order(
        outcome: tuple[float, tuple[TimedStep, ...]],
    ) -> tuple[float, tuple[tuple[int, int, int], ...]]:
        loss, steps = outcome
        ties = tuple(
            (s.depart_tick, s.source, -1 if s.edge_index is None else s.edge_index)
            for s in reversed(steps)
        )
        return loss, ties

    return min(walk(0, 0, 0.0, ()), key=order, default=None)


@pytest.mark.parametrize("wait_policy", [False, True])
def test_streamed_solving_matches_dense_and_exhaustive_walks(wait_policy: bool) -> None:
    rng = np.random.default_rng(94765)
    pairs = [(u, v) for u, v in itertools.product(range(4), repeat=2) if u != v]
    for _ in range(24):
        horizon = int(rng.integers(1, 6))
        shape = len(pairs), horizon
        cost = rng.integers(0, 7, size=shape).astype(float)
        cost[rng.random(shape) < 0.35] = np.inf
        uncertain = rng.random(shape) < 0.2
        waits = rng.integers(0, 7, size=4).astype(float)
        waits[rng.random(4) < 0.35] = np.inf
        unclear_wait = rng.random(4) < 0.2
        goal = int(rng.integers(0, 4))
        options = (
            {"wait_loss": waits, "wait_unresolved": unclear_wait} if wait_policy else {}
        )
        dense = solve_timed_path(
            4, pairs, cost, 0, goal, move_unresolved=uncertain, **options
        )

        def request(ids: IndexArray, duration: int) -> tuple[FloatArray, Mask]:
            return cost[ids, duration - 1], uncertain[ids, duration - 1]

        reference = exhaustive(
            pairs,
            np.where(uncertain, np.inf, cost),
            np.where(unclear_wait, np.inf, waits)
            if wait_policy
            else np.full(4, np.inf),
            goal,
        )
        optimistic = exhaustive(
            pairs,
            np.where(uncertain & ~np.isfinite(cost), 0.0, cost),
            np.where(unclear_wait & ~np.isfinite(waits), 0.0, waits)
            if wait_policy
            else np.full(4, np.inf),
            goal,
        )
        assert (None if reference is None else reference[0]) == dense.loss
        assert (None if optimistic is None else optimistic[0]) == dense.optimistic_loss
        if reference is not None:
            assert reference[1] == dense.steps
        for block, cache in ((1, 0), (7, 40_000)):
            streamed = solve_timed_path_streaming(
                4,
                pairs,
                horizon,
                0,
                goal,
                request,
                edge_block_size=block,
                cache_bytes=cache,
                **options,
            )
            assert replace(streamed, attempted_relaxations=0) == replace(
                dense, attempted_relaxations=0
            )


def test_directional_hop_shortage_exact_equality_and_disconnection() -> None:
    events: list[dict[str, object]] = []
    pairs = [(0, 1), (1, 2), (2, 3), (4, 1)]
    bounds = directed_hop_bounds(5, pairs, 0, 3)
    assert bounds.from_start.tolist() == [0, 1, 2, 3, 5]
    assert bounds.to_goal.tolist() == [3, 2, 1, 0, 3]

    def only_possible(edges: IndexArray, duration: int) -> tuple[FloatArray, Mask]:
        assert duration == 1
        assert not np.any(edges == 3)
        return np.ones(len(edges)), np.zeros(len(edges), dtype=bool)

    short = solve_timed_path_streaming(
        5, pairs, 2, 0, 3, only_possible, emit=events.append
    )
    assert (
        short.status == "infeasible" and events[0]["structural_tick_shortage"] is True
    )
    at_bound = solve_timed_path_streaming(5, pairs, 3, 0, 3, only_possible)
    assert at_bound.loss == 3 and at_bound.move_ticks == 3
    disconnected = solve_timed_path_streaming(5, pairs, 10, 3, 0, only_possible)
    assert disconnected.status == "infeasible"


def test_unknown_suffix_witness_and_budget_censor_keep_incumbent() -> None:
    pairs = [(0, 1), (1, 3), (0, 2), (2, 3)]
    cost = np.array([[0.0, np.inf], [np.inf, np.inf], [1.0, np.inf], [1.0, np.inf]])
    uncertain = np.array(
        [[False, False], [True, False], [False, False], [False, False]]
    )

    def request(edges: IndexArray, d: int) -> tuple[FloatArray, Mask]:
        return cost[edges, d - 1], uncertain[edges, d - 1]

    result = solve_timed_path_streaming(4, pairs, 2, 0, 3, request)
    assert (result.status, result.loss, result.optimistic_loss) == ("unresolved", 2, 0)
    bounded = solve_timed_path_streaming(4, pairs, 2, 0, 3, request, max_relaxations=3)
    assert (bounded.status, bounded.loss, bounded.optimistic_loss) == (
        "budget_exhausted",
        2,
        None,
    )
    assert bounded.steps == result.steps


def test_memory_preflight_refuses_before_callback_or_allocation() -> None:
    options = {"edge_block_size": 2, "cache_bytes": 10_000}
    budget = streaming_memory(2, 1, 3, **options)
    assert budget.total_bytes < 20_000

    def never_called(edges: IndexArray, d: int) -> tuple[FloatArray, Mask]:
        pytest.fail(f"preflight requested {edges} at duration {d}")

    with pytest.raises(ValueError, match="working-memory estimate"):
        solve_timed_path_streaming(
            2,
            [(0, 1)],
            3,
            0,
            1,
            never_called,
            max_working_bytes=budget.total_bytes - 1,
            **options,
        )


def test_duration_budget_charges_nonfinite_candidates_before_evaluation() -> None:
    rows = 0

    def request(ids: IndexArray, d: int) -> tuple[FloatArray, Mask]:
        nonlocal rows
        rows += len(ids)
        return np.full(len(ids), np.inf), np.zeros(len(ids), dtype=bool)

    out = solve_timed_path_streaming(
        2,
        [(0, 1)],
        5,
        0,
        1,
        request,
        max_duration_cells=2,
    )
    assert out.status == "budget_exhausted"
    assert rows == 2 == out.attempted_relaxations + 2


def test_candidate_reason_distinguishes_structural_and_constraint_failures() -> None:
    from inequality_mechanisms.experiments.planar_paths.loss_study import (
        _candidate_timing_status,
    )
    from inequality_mechanisms.search.timed_paths import TimedPathResult

    structural = {
        "minimum_hops": 3,
        "structural_tick_shortage": True,
        "structurally_eligible_edges": 0,
    }
    result = TimedPathResult("infeasible", 2)
    assert _candidate_timing_status(result, structural)["reason"] == (
        "structural_tick_shortage"
    )
    structural["minimum_hops"] = 1
    structural["structural_tick_shortage"] = False
    failure = _candidate_timing_status(result, structural)
    assert failure["reason"] == "proven_constraint_failure"
    assert failure["certified_exact_horizon"] is False
    assert failure["optimistic_exact_horizon"] is False
    unresolved = _candidate_timing_status(
        TimedPathResult("unresolved", 2, optimistic_loss=0.25), structural
    )
    assert unresolved["reason"] == "unresolved_feasibility"
    assert unresolved["certified_exact_horizon"] is False
    assert unresolved["optimistic_exact_horizon"] is True
