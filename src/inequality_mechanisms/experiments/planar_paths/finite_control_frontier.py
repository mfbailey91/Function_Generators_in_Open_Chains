"""Study R load queries and independent, directed threshold checks."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix  # type: ignore[import-untyped]
from scipy.sparse.csgraph import dijkstra  # type: ignore[import-untyped]

from inequality_mechanisms.experiments.planar_paths.load_study import (
    _reciprocal_bounds,
    graph_from_arrays,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph
from inequality_mechanisms.experiments.planar_paths.protocol import HISTORICAL_DOMAIN_ID
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.search.widest import load_travel_frontier

LOADS = (0.25, 0.5, 0.75, 1.0)
Record = dict[str, Any]


def _threshold_distance(
    graph: ExpectedGraph,
    arm: int,
    domain: str,
    mode: str,
    limit: float | None,
) -> float | None:
    """Independently check paths with the actual endpoint and edge masks.

    Unknown lower labels are optimistic zero. Missing upper or sampled
    labels cannot prove reachability. Never apply DIRECTION_EPS to an
    outward enclosure. Explicit zero-weight connectors are retained.
    """
    arrays = graph.arrays
    start, goal = map(int, arrays["endpoints"])
    nodes = arrays["node_valid"] & np.isfinite(arrays["node_nominal"][arm])
    edges = arrays["directed_edges"]
    mask = np.ones(len(edges), dtype=bool)
    if domain == HISTORICAL_DOMAIN_ID:
        nodes &= arrays["b_nodes"]
        mask &= arrays["b_edges"]
    cutoff = math.inf if limit is None else limit

    def usable(values: Any) -> Any:
        if mode == "nominal":
            values = np.where(values <= DIRECTION_EPS, 0.0, values)
        elif mode == "lower":
            values = np.where(np.isfinite(values), values, 0.0)
        return np.isfinite(values) & (values <= cutoff)

    nodes &= usable(arrays["node_" + mode][arm])
    if not (nodes[start] and nodes[goal]):
        return None
    mask &= usable(arrays[mode][arm])
    mask &= nodes[edges[:, 0]] & nodes[edges[:, 1]]
    selected = edges[mask]
    matrix = csr_matrix(
        (arrays["travel"][arm, mask], (selected[:, 0], selected[:, 1])),
        shape=(len(nodes), len(nodes)),
    )
    distance = float(dijkstra(matrix, directed=True, indices=start)[goal])
    return distance if math.isfinite(distance) else None


def check_monotone(frontier: Sequence[Mapping[str, Any]]) -> None:
    """Tighter represented demand cutoffs cannot shorten the shortest route."""
    ordered = sorted(
        (row for row in frontier if row["kind"] != "unavailable_limit"),
        key=lambda row: math.inf if row["max_demand"] is None else row["max_demand"],
        reverse=True,
    )
    previous = 0.0
    unreachable = False
    for row in ordered:
        if row["status"] == "unreachable":
            unreachable = True
        if row["status"] != "success":
            continue
        travel = row["travel"]
        if unreachable or (
            travel < previous
            and not math.isclose(travel, previous, rel_tol=1e-12, abs_tol=1e-12)
        ):
            raise ValueError("Study R load frontier violates monotonicity")
        previous = travel


def capture_frontier(
    graph: ExpectedGraph, arm_id: str, domain: str, winners: Mapping[str, Record]
) -> list[Record]:
    """Evaluate the four declared loads and both represented route limits."""
    arm = graph.arm_index(arm_id)
    start, goal = map(int, graph.arrays["endpoints"])
    queries = load_travel_frontier(
        graph_from_arrays(graph.arrays, arm, domain, sampled_direction_policy=True),
        start,
        goal,
        loads=LOADS,
    )
    output: list[Record] = []
    for point in queries:
        route = point.route
        # For a physical load bracket its exact reciprocal outward, as in
        # P03. Limiting queries instead use the stored demand directly.
        low, high = (
            _reciprocal_bounds(point.load)
            if point.kind == "requested_load" and point.load is not None
            else (point.max_demand, point.max_demand)
        )
        distance = _threshold_distance(graph, arm, domain, "nominal", point.max_demand)
        lower = _threshold_distance(graph, arm, domain, "lower", high)
        upper = _threshold_distance(graph, arm, domain, "upper", low)
        if (distance is None) != (route.status != "success") or (
            distance is not None
            and (
                route.travel is None
                or not math.isclose(
                    distance, route.travel, rel_tol=1e-12, abs_tol=1e-12
                )
            )
        ):
            raise ValueError("Study R independent threshold route differs")
        if lower is None and upper is not None:
            raise ValueError("Study R continuous threshold enclosures contradict")
        if point.kind in {"unconstrained", "force_limiting"}:
            objective = "travel" if point.kind == "unconstrained" else "load"
            winner = winners[objective]
            if (
                route.status != winner["status"]
                or route.travel != winner.get("travel")
                or route.demand != winner.get("demand")
                or list(route.path)
                != (winner.get("route_witness") or {}).get("nodes", [])
            ):
                raise ValueError("Study R frontier differs from primary winner")
        output.append(
            {
                "kind": point.kind,
                "load": point.load,
                "max_demand": point.max_demand,
                "status": route.status,
                "travel": route.travel,
                "demand": route.demand,
                "capacity": route.capacity,
                "capacity_status": route.capacity_status,
                "safe_request_load": route.safe_request_load,
                "nodes": list(route.path),
                "oracle_travel": distance,
                "optimistic_cutoff": high,
                "certified_cutoff": low,
                "optimistic_travel": lower,
                "certified_travel": upper,
                "continuous_status": (
                    "invalid_endpoint"
                    if route.status == "invalid_endpoint"
                    else "certified_feasible"
                    if upper is not None
                    else "certified_infeasible"
                    if lower is None
                    else "unresolved"
                ),
            }
        )
    # load_travel_frontier omits limits that have no represented demand.
    for kind, objective in (("travel_limiting", "travel"), ("force_limiting", "load")):
        if not any(p["kind"] == kind for p in output):
            output.append(
                {
                    "kind": "unavailable_limit",
                    "limit": kind,
                    "status": winners[objective]["status"],
                    "load": None,
                    "max_demand": None,
                    "travel": None,
                    "continuous_status": "unresolved",
                }
            )
    check_monotone(output)
    return output
