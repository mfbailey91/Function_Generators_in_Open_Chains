from __future__ import annotations

from collections.abc import Iterator
from itertools import pairwise

import pytest

from inequality_mechanisms.search.widest import (
    DemandEdge,
    DemandGraph,
    load_travel_frontier,
    resolve_load_threshold,
    solve_load_travel,
    threshold_oracle,
    threshold_route,
)


def _edge(a: int, b: int, travel: float, demand: float) -> DemandEdge:
    return DemandEdge(a, b, travel, demand, demand, demand, "certified")


def test_two_pass_recovers_shorter_prefix_at_eventual_tie() -> None:
    graph = DemandGraph(
        [0.1] * 4,
        [
            _edge(0, 1, 1, 0.6),
            _edge(0, 2, 10, 0.3),
            _edge(2, 1, 10, 0.3),
            _edge(1, 3, 1, 0.9),
        ],
    )
    result = solve_load_travel(graph, 0, 3)
    assert result == threshold_oracle(graph, 0, 3)
    assert (result.path, result.demand, result.travel) == ((0, 1, 3), 0.9, 2)


def test_endpoint_ceiling_and_empty_edge_paths() -> None:
    graph = DemandGraph([0.9, 0.3], [_edge(0, 1, 1, 0.1)])
    result = solve_load_travel(graph, 0, 1)
    assert result.demand == 0.9
    assert result.capacity == pytest.approx(1 / 0.9)
    assert threshold_route(graph, 0, 1, max_demand=0.89).status == "unreachable"
    assert threshold_route(graph, 0, 1, max_demand=0.9).status == "success"
    one = DemandGraph([0.0], [])
    only = solve_load_travel(one, 0, 0)
    assert only == threshold_oracle(one, 0, 0)
    assert (only.path, only.demand, only.travel) == ((0,), 0.0, 0.0)
    assert only.capacity is None
    assert only.capacity_status == "unbounded_ideal_direction"
    assert solve_load_travel(DemandGraph([], []), 0, 0).status == "invalid_endpoint"
    assert solve_load_travel(DemandGraph([None], []), 0, 0).status == "invalid_endpoint"


def test_interior_bottleneck_and_disconnected_strong_island() -> None:
    graph = DemandGraph(
        [0.1] * 5,
        [
            _edge(0, 1, 1, 0.2),
            _edge(1, 2, 1, 1.7),
            _edge(3, 4, 1, 0.05),
            _edge(4, 2, 1, 0.02),
        ],
    )
    assert solve_load_travel(graph, 0, 2).demand == 1.7
    assert threshold_route(graph, 0, 2, max_demand=1).status == "unreachable"
    assert solve_load_travel(graph, 2, 0).status == "unreachable"


def test_zero_travel_edges_and_stable_exact_ties() -> None:
    edges = [
        _edge(0, 2, 0.0, 0.0),
        _edge(2, 3, 1.0, 0.0),
        _edge(0, 1, 0.0, 0.0),
        _edge(1, 3, 1.0, 0.0),
        _edge(1, 0, 0.0, 0.0),
    ]
    graph = DemandGraph([0.0] * 4, edges)
    result = solve_load_travel(graph, 0, 3)
    oracle = threshold_oracle(graph, 0, 3)
    assert result.path == (0, 1, 3)
    assert (
        (result.demand, result.travel) == (oracle.demand, oracle.travel) == (0.0, 1.0)
    )
    assert result == solve_load_travel(DemandGraph([0.0] * 4, reversed(edges)), 0, 3)


def test_intervals_and_censorship_have_distinct_claims() -> None:
    graph = DemandGraph(
        [0.5, 0.5, 0.5],
        [
            DemandEdge(0, 1, 1.0, 0.8, 0.7, 1.2, "certified"),
            DemandEdge(1, 2, 1.0, 0.7, 0.6, None, "censored"),
            DemandEdge(0, 2, None, None, None, None, "invalid"),
        ],
        node_lower=[None, 0.4, 0.4],
        node_upper=[0.6, 0.6, 0.6],
    )
    assert solve_load_travel(graph, 0, 2).status == "censored"
    assert solve_load_travel(graph, 0, 2, demand_mode="upper").status == "censored"
    assert solve_load_travel(graph, 0, 2, demand_mode="lower").demand == 0.7
    assert resolve_load_threshold(graph, 0, 2, load=1).status == "unresolved"
    assert resolve_load_threshold(graph, 0, 2, load=2).status == "certified_infeasible"
    certified = DemandGraph(
        [0.5, 0.5, 0.5],
        [
            DemandEdge(0, 1, 1.0, 0.8, 0.7, 1.2, "certified"),
            DemandEdge(1, 2, 1.0, 0.7, 0.6, 0.9, "certified"),
        ],
        node_lower=[0.4] * 3,
        node_upper=[0.6] * 3,
    )
    assert (
        resolve_load_threshold(certified, 0, 2, load=0.5).status == "certified_feasible"
    )


def test_one_node_uses_separate_enclosure_and_no_samples_are_proofs() -> None:
    graph = DemandGraph([0.6], [], node_lower=[0.4], node_upper=[0.8])
    assert solve_load_travel(graph, 0, 0, demand_mode="lower").demand == 0.4
    assert solve_load_travel(graph, 0, 0, demand_mode="upper").demand == 0.8
    unknown = DemandGraph([0.6], [], node_lower=[None], node_upper=[None])
    assert solve_load_travel(unknown, 0, 0, demand_mode="lower").demand == 0
    assert solve_load_travel(unknown, 0, 0, demand_mode="upper").status == "unresolved"
    sampled = DemandGraph([0.1, 0.1], [DemandEdge(0, 1, 1, 5)])
    assert solve_load_travel(sampled, 0, 1).demand == 5
    assert resolve_load_threshold(sampled, 0, 1, load=1).status == "unresolved"


def _all_paths(
    edges: list[DemandEdge], start: int, goal: int, prefix: tuple[int, ...] = ()
) -> Iterator[tuple[int, ...]]:
    path = (*prefix, start)
    if start == goal:
        yield path
    for edge in edges:
        if edge.source == start and edge.target not in path:
            yield from _all_paths(edges, edge.target, goal, path)


def test_full_tiny_frontier_matches_every_simple_path() -> None:
    edges = [
        _edge(0, 3, 1.0, 2.0),
        _edge(0, 1, 1.0, 1.0),
        _edge(1, 3, 1.0, 1.0),
        _edge(0, 2, 3.0, 0.5),
        _edge(2, 3, 3.0, 0.5),
        _edge(1, 2, 0.5, 1.5),
        _edge(2, 1, 0.5, 1.5),
    ]
    graph = DemandGraph([0] * 4, edges)
    by_id = {(edge.source, edge.target): edge for edge in edges}
    choices = []
    for path in _all_paths(edges, 0, 3):
        used = [by_id[pair] for pair in pairwise(path)]
        choices.append(
            (
                max(edge.sampled_demand for edge in used),
                sum(edge.travel for edge in used),
            )
        )
    points = load_travel_frontier(
        graph, 0, 3, loads=[0.25, 0.5, 0.75, 1], complete=True
    )
    assert [point.kind for point in points[:7]] == [
        "unconstrained",
        "requested_load",
        "requested_load",
        "requested_load",
        "requested_load",
        "travel_limiting",
        "force_limiting",
    ]
    assert [p.max_demand for p in points if p.kind == "breakpoint"] == [
        2,
        1.5,
        1,
        0.5,
        0,
    ]
    requested_travel = [p.route.travel for p in points if p.kind == "requested_load"]
    assert requested_travel == [1, 1, 2, 2]
    for point in points:
        travel = [
            cost
            for peak, cost in choices
            if point.max_demand is None or peak <= point.max_demand
        ]
        assert point.route.travel == (min(travel) if travel else None)


def test_nested_expansion_has_no_optimum_regression() -> None:
    base_edges = [_edge(0, 1, 3.0, 0.6), _edge(1, 2, 3.0, 0.6)]
    base = DemandGraph([0.0] * 3, base_edges)
    full = DemandGraph(
        [0.0] * 4, [*base_edges, _edge(0, 3, 0.5, 0.4), _edge(3, 2, 0.5, 0.5)]
    )
    assert solve_load_travel(full, 0, 2).demand <= solve_load_travel(base, 0, 2).demand
    assert threshold_route(full, 0, 2).travel <= threshold_route(base, 0, 2).travel


def test_invalid_and_nonfinite_inputs_never_become_costs() -> None:
    with pytest.raises(ValueError, match="nonnegative"):
        DemandGraph([0, 0], [DemandEdge(0, 1, 0.0, float("nan"))])
    edge = _edge(0, 1, 0, 0)
    with pytest.raises(ValueError, match="duplicate"):
        DemandGraph([0, 0], [edge, edge])
    graph = DemandGraph([5e-324], [])
    assert (
        solve_load_travel(graph, 0, 0).capacity_status
        == "unresolved_capacity_precision"
    )
    assert solve_load_travel(graph, 0, 0).capacity is None
    with pytest.raises(ValueError, match="positive"):
        load_travel_frontier(graph, 0, 0, loads=[0])


def test_certification_cannot_round_reciprocal_above_exact_cutoff() -> None:
    # Binary64 0.1 is slightly greater than the exact reciprocal of 10.
    graph = DemandGraph([0.1], [])
    result = resolve_load_threshold(graph, 0, 0, load=10)
    assert result.max_demand is not None and result.max_demand < 0.1
    assert result.status == "certified_infeasible"
    with pytest.raises(ValueError, match="upper demand"):
        DemandGraph([0, 0], [DemandEdge(0, 1, 1, 2, 0, 1, "certified")])
