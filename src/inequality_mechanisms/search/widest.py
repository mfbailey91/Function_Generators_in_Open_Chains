"""Minimize peak unit-force effort first and actuator travel second."""

from __future__ import annotations

import heapq
import math
from collections import deque
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

import numpy as np
from scipy.sparse import csr_matrix  # type: ignore[import-untyped]
from scipy.sparse.csgraph import dijkstra  # type: ignore[import-untyped]

from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.search.core import best_first_search

DemandMode = Literal["sampled", "lower", "upper"]
EdgeStatus = Literal["sampled", "certified", "unresolved", "invalid", "censored"]
RouteStatus = Literal[
    "success", "unreachable", "invalid_endpoint", "unresolved", "censored"
]
CapacityStatus = Literal[
    "finite",
    "unbounded_ideal_direction",
    "unresolved_capacity_precision",
    "unavailable",
]
FrontierKind = Literal[
    "unconstrained", "requested_load", "travel_limiting", "force_limiting", "breakpoint"
]


@dataclass(frozen=True, slots=True)
class DemandEdge:
    """One directed edge and its sampled and certified demand information."""

    source: int
    target: int
    travel: float | None
    sampled_demand: float | None
    lower_demand: float | None = None
    upper_demand: float | None = None
    status: EdgeStatus = "sampled"


def _nonnegative(value: float | None, label: str) -> None:
    if value is not None and (
        isinstance(value, bool) or not math.isfinite(value) or value < 0
    ):
        raise ValueError(f"{label} must be finite and nonnegative")


class DemandGraph:
    """Frozen directed travel graph with independent demand projections.

    A missing nominal node denotes an invalid geometric vertex. Lower bounds
    may have unknown entries, whose optimistic nonnegative value is zero.
    Unknown upper bounds are excluded from the certified-feasible view.
    Omitting a whole bounds sequence declares the nominal node values exact.
    The optional directional threshold changes sampled projections only.
    """

    def __init__(
        self,
        node_demands: Sequence[float | None],
        edges: Iterable[DemandEdge],
        *,
        node_lower: Sequence[float | None] | None = None,
        node_upper: Sequence[float | None] | None = None,
        sampled_direction_policy: bool = False,
    ) -> None:
        if type(sampled_direction_policy) is not bool:
            raise ValueError("sampled direction policy must be boolean")
        self._sampled_direction_policy = sampled_direction_policy
        self.node_demands = tuple(node_demands)
        self.node_lower = tuple(node_demands if node_lower is None else node_lower)
        self.node_upper = tuple(node_demands if node_upper is None else node_upper)
        for sampled, lower, upper in zip(
            self.node_demands, self.node_lower, self.node_upper, strict=True
        ):
            for value in (sampled, lower, upper):
                _nonnegative(value, "node demand")
            if lower is not None and upper is not None and lower > upper:
                raise ValueError("node demand enclosure is reversed")
            if sampled is not None and (
                (lower is not None and lower > sampled)
                or (upper is not None and sampled > upper)
            ):
                raise ValueError("node demand enclosure excludes its nominal value")
        by_source: list[list[DemandEdge]] = [[] for _ in self.node_demands]
        seen: set[tuple[int, int]] = set()
        for edge in edges:
            a, b = edge.source, edge.target
            valid_statuses = (
                "sampled",
                "certified",
                "unresolved",
                "invalid",
                "censored",
            )
            if (
                type(a) is not int
                or type(b) is not int
                or not (0 <= a < len(by_source) and 0 <= b < len(by_source))
                or (a, b) in seen
                or edge.status not in valid_statuses
            ):
                raise ValueError("invalid or duplicate directed edge identity")
            if edge.status != "invalid" and (
                self.node_demands[a] is None
                or self.node_demands[b] is None
                or edge.travel is None
            ):
                raise ValueError(
                    "potentially usable edge needs valid nodes and known travel"
                )
            for value in (
                edge.travel,
                edge.sampled_demand,
                edge.lower_demand,
                edge.upper_demand,
            ):
                _nonnegative(value, "edge travel or demand")
            if edge.status == "sampled" and edge.sampled_demand is None:
                raise ValueError("sampled edge has no sampled demand")
            if edge.status == "certified" and edge.upper_demand is None:
                raise ValueError("certified edge has no upper demand bound")
            if (
                edge.lower_demand is not None
                and edge.upper_demand is not None
                and edge.lower_demand > edge.upper_demand
            ):
                raise ValueError("edge demand enclosure is reversed")
            if (
                edge.sampled_demand is not None
                and edge.upper_demand is not None
                and edge.sampled_demand > edge.upper_demand
            ):
                raise ValueError("edge upper demand excludes an observed sample")
            seen.add((a, b))
            by_source[a].append(edge)
        self.edges_by_source = tuple(
            tuple(sorted(row, key=lambda e: e.target)) for row in by_source
        )

    @property
    def node_count(self) -> int:
        return len(self.node_demands)

    def _sampled_projection(self, demand: float | None) -> float | None:
        if (
            self._sampled_direction_policy
            and demand is not None
            and demand <= DIRECTION_EPS
        ):
            return 0.0
        return demand

    def node_projection(self, mode: DemandMode) -> tuple[float | None, ...]:
        if mode == "sampled":
            if not self._sampled_direction_policy:
                return self.node_demands
            return tuple(self._sampled_projection(value) for value in self.node_demands)
        if mode == "upper":
            return tuple(
                upper if valid is not None else None
                for valid, upper in zip(self.node_demands, self.node_upper, strict=True)
            )
        if mode == "lower":
            return tuple(
                (0.0 if lower is None else lower) if valid is not None else None
                for valid, lower in zip(self.node_demands, self.node_lower, strict=True)
            )
        raise ValueError(f"unknown demand mode {mode}")


@dataclass(frozen=True, slots=True)
class RouteResult:
    status: RouteStatus
    demand_mode: DemandMode
    path: tuple[int, ...] = ()
    demand: float | None = None
    travel: float | None = None
    capacity: float | None = None
    capacity_status: CapacityStatus = "unavailable"

    @property
    def safe_request_load(self) -> float | None:
        """Return a directly requestable load for this represented route."""
        if self.status != "success" or self.demand is None:
            return None
        return safe_request_load(self.demand)


@dataclass(frozen=True, slots=True)
class FrontierPoint:
    kind: FrontierKind
    load: float | None
    max_demand: float | None
    route: RouteResult


@dataclass(frozen=True, slots=True)
class LoadThresholdResult:
    status: Literal["certified_feasible", "certified_infeasible", "unresolved"]
    load: float
    max_demand: float | None
    lower: RouteResult
    upper: RouteResult


ProjectedEdges = tuple[dict[int, tuple[float, float]], ...]


@dataclass(frozen=True, slots=True)
class _View:
    nodes: tuple[float | None, ...]
    edges: ProjectedEdges
    mode: DemandMode

    @property
    def node_count(self) -> int:
        return len(self.nodes)

    def node_is_valid(self, node_id: int) -> bool:
        return self.nodes[node_id] is not None


def _bound(edge: DemandEdge, mode: DemandMode) -> float | None:
    if mode == "sampled":
        return None if edge.status == "censored" else edge.sampled_demand
    if mode == "upper":
        return edge.upper_demand
    return 0.0 if edge.lower_demand is None else edge.lower_demand


def _view(graph: DemandGraph, mode: DemandMode) -> _View:
    nodes = graph.node_projection(mode)
    directional = mode == "sampled" and graph._sampled_direction_policy
    rows: list[dict[int, tuple[float, float]]] = [{} for _ in nodes]
    for a, outgoing in enumerate(graph.edges_by_source):
        source = nodes[a]
        if source is None:
            continue
        for edge in outgoing:
            if edge.status == "invalid":
                continue
            target = nodes[edge.target]
            demand = _bound(edge, mode)
            if directional:
                demand = graph._sampled_projection(demand)
            if target is not None and demand is not None:
                assert edge.travel is not None
                rows[a][edge.target] = (max(demand, source, target), edge.travel)
    return _View(nodes, tuple(rows), mode)


@dataclass(frozen=True, slots=True)
class _ThresholdGraph:
    view: _View
    threshold: float

    @property
    def node_count(self) -> int:
        return self.view.node_count

    def node_is_valid(self, node_id: int) -> bool:
        return self.view.node_is_valid(node_id)

    def neighbors(self, node_id: int) -> Iterable[int]:
        return (
            target
            for target, (demand, _) in self.view.edges[node_id].items()
            if demand <= self.threshold
        )


def _check_query(graph: DemandGraph, start: int, goal: int) -> bool:
    if graph.node_count == 0:
        return False
    if any(type(v) is not int or not 0 <= v < graph.node_count for v in (start, goal)):
        raise ValueError("search endpoint is outside the directed graph")
    return (
        graph.node_demands[start] is not None and graph.node_demands[goal] is not None
    )


def _reachable(view: _View, start: int, goal: int, threshold: float) -> bool:
    start_demand, goal_demand = view.nodes[start], view.nodes[goal]
    if (
        start_demand is None
        or goal_demand is None
        or max(start_demand, goal_demand) > threshold
    ):
        return False
    pending = deque([start])
    visited = {start}
    while pending:
        a = pending.popleft()
        if a == goal:
            return True
        for b, (peak, _) in view.edges[a].items():
            if b not in visited and peak <= threshold:
                visited.add(b)
                pending.append(b)
    return False


def _with_missing_edges(
    graph: DemandGraph, view: _View, *, include_censored: bool
) -> _View:
    lower = _view(graph, "lower")
    # Keep all represented numerical demands. Test only whether missing
    # information could change a failure under the requested threshold.
    nodes = tuple(
        bound if node is None else node
        for node, bound in zip(view.nodes, lower.nodes, strict=True)
    )
    rows = tuple(dict(outgoing) for outgoing in view.edges)
    for a, outgoing in enumerate(graph.edges_by_source):
        for edge in outgoing:
            b = edge.target
            if (
                b in lower.edges[a]
                and b not in rows[a]
                and (include_censored or edge.status != "censored")
            ):
                source, target = nodes[a], nodes[b]
                assert source is not None and target is not None
                peak, travel = lower.edges[a][b]
                rows[a][b] = (max(peak, source, target), travel)
    return _View(nodes, rows, view.mode)


def _failure(
    graph: DemandGraph, view: _View, start: int, goal: int, threshold: float
) -> RouteResult:
    if view.mode != "lower":
        unknown: tuple[tuple[RouteStatus, bool], ...] = (
            ("unresolved", False),
            ("censored", True),
        )
        for typed_status, include_censored in unknown:
            relaxed = _with_missing_edges(
                graph, view, include_censored=include_censored
            )
            if _reachable(relaxed, start, goal, threshold):
                return RouteResult(typed_status, view.mode)
    return RouteResult("unreachable", view.mode)


def _capacity(demand: float) -> tuple[float | None, CapacityStatus]:
    if demand == 0:
        return None, "unbounded_ideal_direction"
    capacity = 1.0 / demand
    if not math.isfinite(capacity):
        return None, "unresolved_capacity_precision"
    return capacity, "finite"


def _route(view: _View, path: tuple[int, ...], travel: float) -> RouteResult:
    start, goal = view.nodes[path[0]], view.nodes[path[-1]]
    assert start is not None and goal is not None
    demand = max(start, goal, *(view.edges[a][b][0] for a, b in pairwise(path)))
    capacity, capacity_status = _capacity(demand)
    return RouteResult(
        "success", view.mode, path, demand, travel, capacity, capacity_status
    )


def _travel_at(
    graph: DemandGraph, view: _View, start: int, goal: int, threshold: float
) -> RouteResult:
    a, b = view.nodes[start], view.nodes[goal]
    if a is None or b is None or max(a, b) > threshold:
        return _failure(graph, view, start, goal, threshold)
    result = best_first_search(
        _ThresholdGraph(view, threshold),
        start,
        goal,
        edge_cost=lambda u, v: view.edges[u][v][1],
        heuristic=lambda _: 0.0,
    )
    if not result.found:
        return _failure(graph, view, start, goal, threshold)
    return _route(view, result.path, result.cost)


def _minimax(view: _View, start: int, goal: int) -> float | None:
    start_demand = view.nodes[start]
    if start_demand is None or view.nodes[goal] is None:
        return None
    best = [math.inf] * view.node_count
    best[start] = start_demand
    pending = [(start_demand, start)]
    while pending:
        value, a = heapq.heappop(pending)
        if value != best[a]:
            continue
        if a == goal:
            return value
        for b, (peak, _) in view.edges[a].items():
            candidate = max(value, peak)
            if candidate < best[b]:
                best[b] = candidate
                heapq.heappush(pending, (candidate, b))
    return None


def _solve(graph: DemandGraph, view: _View, start: int, goal: int) -> RouteResult:
    threshold = _minimax(view, start, goal)
    if threshold is None:
        return _failure(graph, view, start, goal, math.inf)
    return _travel_at(graph, view, start, goal, threshold)


def solve_load_travel(
    graph: DemandGraph, start: int, goal: int, *, demand_mode: DemandMode = "sampled"
) -> RouteResult:
    """Solve minimum bottleneck, then shortest travel at that exact threshold."""
    if not _check_query(graph, start, goal):
        return RouteResult("invalid_endpoint", demand_mode)
    return _solve(graph, _view(graph, demand_mode), start, goal)


def threshold_route(
    graph: DemandGraph,
    start: int,
    goal: int,
    *,
    max_demand: float | None = None,
    demand_mode: DemandMode = "sampled",
) -> RouteResult:
    """Find shortest travel at an inclusive demand threshold, or unconstrained."""
    _nonnegative(max_demand, "maximum demand")
    if not _check_query(graph, start, goal):
        return RouteResult("invalid_endpoint", demand_mode)
    threshold = math.inf if max_demand is None else max_demand
    return _travel_at(graph, _view(graph, demand_mode), start, goal, threshold)


def _breakpoints(view: _View, start: int, goal: int) -> list[float]:
    a, b = view.nodes[start], view.nodes[goal]
    if a is None or b is None:
        return []
    floor = max(a, b)
    return sorted(
        {
            floor,
            *(
                demand
                for row in view.edges
                for demand, _ in row.values()
                if demand >= floor
            ),
        }
    )


def _independent_travel(
    view: _View, start: int, goal: int, threshold: float
) -> RouteResult:
    if start == goal:
        return _route(view, (start,), 0.0)
    origins, targets, weights = [], [], []
    for a, outgoing in enumerate(view.edges):
        for b, (peak, travel) in outgoing.items():
            if peak <= threshold:
                origins.append(a)
                targets.append(b)
                weights.append(travel)
    # CSR retains explicit zero-weight edges. Adjacency is simple and directed.
    matrix = csr_matrix(
        (np.array(weights), (np.array(origins), np.array(targets))),
        shape=(view.node_count, view.node_count),
    )
    costs, predecessors = dijkstra(
        matrix, directed=True, indices=start, return_predecessors=True
    )
    path = [goal]
    while path[-1] != start:
        previous = int(predecessors[path[-1]])
        if previous < 0 or len(path) >= view.node_count:
            raise ValueError(
                "independent threshold reachability and shortest path disagree"
            )
        path.append(previous)
    return _route(view, tuple(reversed(path)), float(costs[goal]))


def threshold_oracle(
    graph: DemandGraph, start: int, goal: int, *, demand_mode: DemandMode = "sampled"
) -> RouteResult:
    """Use sorted-threshold reachability and independent sparse shortest path."""
    if not _check_query(graph, start, goal):
        return RouteResult("invalid_endpoint", demand_mode)
    view = _view(graph, demand_mode)
    values = _breakpoints(view, start, goal)
    first, end = 0, len(values)
    while first < end:
        middle = (first + end) // 2
        if _reachable(view, start, goal, values[middle]):
            end = middle
        else:
            first = middle + 1
    if first == len(values):
        return _failure(graph, view, start, goal, math.inf)
    return _independent_travel(view, start, goal, values[first])


def _round_reciprocal_down(value: float, reciprocal: float) -> float:
    numerator, denominator = value.as_integer_ratio()
    reciprocal_numerator, reciprocal_denominator = reciprocal.as_integer_ratio()
    if numerator * reciprocal_numerator > denominator * reciprocal_denominator:
        return math.nextafter(reciprocal, 0.0)
    return reciprocal


def safe_request_load(demand: float) -> float | None:
    """Greatest finite binary64 L for which the exact product d*L is at most one.

    Zero demand retains the ideal-unbounded status with no finite capacity
    field. The result inherits the scope of its demand operand.
    """
    _nonnegative(demand, "demand")
    if demand == 0:
        return None
    reciprocal = 1.0 / demand
    if not math.isfinite(reciprocal):
        return math.nextafter(math.inf, 0.0)
    return _round_reciprocal_down(demand, reciprocal)


def _load_threshold(load: float) -> float | None:
    _nonnegative(load, "load")
    if load <= 0:
        raise ValueError("requested load must be positive")
    threshold = 1.0 / load
    if not math.isfinite(threshold):
        return None
    # Use the greatest represented cutoff that satisfies the actual load.
    return _round_reciprocal_down(load, threshold)


def resolve_load_threshold(
    graph: DemandGraph, start: int, goal: int, *, load: float
) -> LoadThresholdResult:
    """Use the upper feasible and lower optimistic graphs to classify a load."""
    maximum = _load_threshold(load)
    lower = threshold_route(graph, start, goal, max_demand=maximum, demand_mode="lower")
    upper = threshold_route(graph, start, goal, max_demand=maximum, demand_mode="upper")
    if upper.status == "success":
        return LoadThresholdResult("certified_feasible", load, maximum, lower, upper)
    if lower.status == "unreachable":
        return LoadThresholdResult("certified_infeasible", load, maximum, lower, upper)
    return LoadThresholdResult("unresolved", load, maximum, lower, upper)


def load_travel_frontier(
    graph: DemandGraph,
    start: int,
    goal: int,
    *,
    loads: Sequence[float],
    demand_mode: DemandMode = "sampled",
    complete: bool = False,
) -> tuple[FrontierPoint, ...]:
    """Find travel at requested load, route limits, and tiny-graph breakpoints."""
    specifications: list[tuple[FrontierKind, float | None, float | None]] = [
        ("unconstrained", None, None),
        *(("requested_load", load, _load_threshold(load)) for load in loads),
    ]
    if not _check_query(graph, start, goal):
        failure = RouteResult("invalid_endpoint", demand_mode)
        return tuple(FrontierPoint(*spec, failure) for spec in specifications)
    view = _view(graph, demand_mode)
    best_force = _solve(graph, view, start, goal)
    best_travel = _travel_at(graph, view, start, goal, math.inf)
    limits: tuple[tuple[FrontierKind, RouteResult], ...] = (
        ("travel_limiting", best_travel),
        ("force_limiting", best_force),
    )
    for name, solution in limits:
        if solution.demand is not None:
            specifications.append((name, solution.capacity, solution.demand))
    if complete:
        specifications.extend(
            ("breakpoint", _capacity(h)[0], h)
            for h in reversed(_breakpoints(view, start, goal))
        )
    cache: dict[float | None, RouteResult] = {None: best_travel}
    if best_force.demand is not None:
        cache[best_force.demand] = best_force
    points = []
    for kind, load, threshold in specifications:
        if threshold not in cache:
            assert threshold is not None
            cache[threshold] = _travel_at(graph, view, start, goal, threshold)
        points.append(FrontierPoint(kind, load, threshold, cache[threshold]))
    return tuple(points)
