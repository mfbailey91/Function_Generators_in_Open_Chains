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


@pytest.mark.parametrize("cache_bytes", [0, 2**24])
@pytest.mark.parametrize("cap", [None, 4])
def test_terminal_accounting_includes_reconstruction(cache_bytes, cap) -> None:
    costs = np.array([[1.0, 10.0], [4.0, 10.0], [4.0, 10.0]])
    visits = []
    journal = []

    def evaluate(ids, duration):
        visits.extend((int(i), duration) for i in ids)
        return costs[ids, duration - 1], np.zeros(len(ids), dtype=bool)

    result = solve_timed_path_streaming(
        3,
        [(0, 1), (0, 2), (2, 1)],
        2,
        0,
        1,
        evaluate,
        wait_loss=[np.inf, 1.0, np.inf],
        cache_bytes=cache_bytes,
        max_duration_cells=cap,
        emit=journal.append,
    )
    if cap is None:
        assert (result.status, result.loss) == ("success", 2)
    else:
        assert result.status == "budget_exhausted"
    terminal = journal[-1]
    assert terminal["event"] == "timing_terminal"
    assert terminal["duration_cells_evaluated_cumulative"] == len(visits)
    peak = terminal["cache_peak_bytes"]
    if cache_bytes:
        # Each evaluated cell can charge at most an int64 index, float64
        # cost, bool flag and one block's accounting overhead.
        assert 0 < peak <= min(cache_bytes, 785 * len(visits))
    else:
        assert peak == terminal["duration_cache_hits_cumulative"] == 0
    assert terminal["duration_cells_requested_cumulative"] == (
        terminal["duration_cells_evaluated_cumulative"]
        + terminal["duration_cache_hits_cumulative"]
        + terminal["duration_cells_denied_cumulative"]
    )
    assert terminal["attempted_relaxations_cumulative"] == result.attempted_relaxations
    if cap is not None:
        assert terminal["phase"] == "reconstruction"
        assert terminal["duration_cells_denied_cumulative"] > 0


@pytest.mark.parametrize(
    ("edges", "horizon", "goal", "reason"),
    [
        ([(0, 1), (1, 2)], 1, 2, "structural_tick_shortage"),
        ([(0, 1)], 2, 2, "structurally_disconnected"),
        ([], 0, 0, "zero_horizon"),
    ],
)
def test_terminal_accounting_covers_topological_early_exits(
    edges, horizon, goal, reason
) -> None:
    journal = []

    def evaluate(ids, duration):
        pytest.fail("topological early exit evaluated a duration")

    solve_timed_path_streaming(
        3, edges, horizon, 0, goal, evaluate, emit=journal.append
    )
    terminal = journal[-1]
    assert terminal["event"] == "timing_terminal"
    assert terminal["reason"] == reason
    assert (
        terminal["duration_cells_evaluated_cumulative"]
        == terminal["cache_peak_bytes"]
        == 0
    )
    assert terminal["attempted_relaxations_cumulative"] == 0


def test_terminal_accounting_retains_inflight_callback_failure() -> None:
    journal = []

    def evaluate(ids, duration):
        raise RuntimeError("injected duration evaluator failure")

    with pytest.raises(RuntimeError, match="injected"):
        solve_timed_path_streaming(2, [(0, 1)], 2, 0, 1, evaluate, emit=journal.append)
    terminal = journal[-1]
    assert terminal["event"] == "timing_terminal"
    assert terminal["status"] == "failed"
    assert terminal["duration_cells_inflight"] == 1
    assert terminal["duration_cells_evaluated_cumulative"] == 0


def test_terminal_distinguishes_censored_optimistic_pass_and_keeps_witness() -> None:
    pairs = [(0, 1), (1, 3), (0, 2), (2, 3)]
    losses = np.array([[0.0, np.inf], [np.inf, np.inf], [1.0, np.inf], [1.0, np.inf]])
    unclear = np.array([[False, False], [True, False], [False, False], [False, False]])
    events = []

    def evaluate(ids, duration):
        return losses[ids, duration - 1], unclear[ids, duration - 1]

    result = solve_timed_path_streaming(
        4, pairs, 2, 0, 3, evaluate, max_relaxations=3, emit=events.append
    )
    assert result.status == "budget_exhausted" and result.loss == 2
    assert result.steps
    terminal = events[-1]
    assert terminal["event"] == "timing_terminal"
    assert terminal["phase"] == "optimistic"
    assert terminal["reason"] == "relaxation_limit"
    assert terminal["attempted_relaxations_cumulative"] == 3
    assert terminal["relaxations_denied_cumulative"] > 0
    assert any(e["event"] == "timing_pass_censored" for e in events)


def test_memory_ceiling_rejection_and_exact_boundary_report_terminal_work() -> None:
    working = streaming_memory(2, 1, 1, edge_block_size=1, cache_bytes=0)
    journal = []
    calls = 0

    def evaluate(ids, duration):
        nonlocal calls
        calls += len(ids)
        return np.ones(len(ids)), np.zeros(len(ids), dtype=bool)

    with pytest.raises(ValueError, match="working-memory estimate"):
        solve_timed_path_streaming(
            2,
            [(0, 1)],
            1,
            0,
            1,
            evaluate,
            edge_block_size=1,
            max_working_bytes=working.total_bytes - 1,
            emit=journal.append,
        )
    assert calls == 0
    terminal = journal[-1]
    assert terminal["event"] == "timing_terminal"
    assert terminal["reason"] == "memory_limit"
    assert terminal["duration_cells_requested_cumulative"] == 0

    result = solve_timed_path_streaming(
        2,
        [(0, 1)],
        1,
        0,
        1,
        evaluate,
        edge_block_size=1,
        max_working_bytes=working.total_bytes,
        emit=journal.append,
    )
    assert result.status == "success" and result.loss == 1
    assert calls == journal[-1]["duration_cells_evaluated_cumulative"] == 2
