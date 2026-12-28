"""Derive primary calibration objectives from trusted path operands."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.load_study import (
    _route_enclosure,
    graph_from_arrays,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    _available,
    _fixed_routes,
    _totals,
    nominal_loss_model,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.metrics.quasistatic_losses import (
    WORK_BALANCE_ATOL,
    WORK_BALANCE_RTOL,
    LossEvaluation,
    LossStatus,
    prepare_loss_constraints,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.search.widest import (
    _capacity,
    safe_request_load,
    threshold_oracle,
    threshold_route,
)

if TYPE_CHECKING:
    from inequality_mechanisms.experiments.planar_paths.acceptance import AttemptKey
    from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph


def sampled_route_fields(
    graph: ExpectedGraph, arm_id: str, nodes: Sequence[int], indices: Sequence[int]
) -> dict[str, Any]:
    """Derive sampled labels, raw enclosures, and the exact safe request."""
    arrays, arm = graph.arrays, graph.arm_index(arm_id)
    endpoints = [nodes[0], nodes[-1]]
    endpoint = float(np.max(arrays["node_nominal"][arm, endpoints]))
    edge_labels = arrays["nominal"][arm, list(indices)]
    if not np.isfinite(endpoint) or not np.all(np.isfinite(edge_labels)):
        raise ValueError("P05A sampled witness uses an unavailable directional label")
    raw_demand = max(endpoint, float(np.max(edge_labels, initial=0.0)))
    demand = 0.0 if raw_demand <= DIRECTION_EPS else raw_demand
    effective_endpoint = 0.0 if endpoint <= DIRECTION_EPS else endpoint
    capacity, capacity_status = _capacity(demand)
    travel = 0.0
    for index in indices:
        travel += float(arrays["travel"][arm, index])
    lower, upper = _route_enclosure(
        arrays,
        arm,
        nodes,
        dict(zip(zip(nodes, nodes[1:]), indices, strict=True)),
    )
    endpoint_lo = float(np.max(arrays["node_lower"][arm, endpoints]))
    endpoint_hi = float(np.max(arrays["node_upper"][arm, endpoints]))
    return {
        "travel": travel,
        "demand": demand,
        "capacity": capacity,
        "capacity_status": capacity_status,
        "safe_request_load": safe_request_load(demand),
        "endpoint_limit": {
            "sampled_endpoint_demand": endpoint,
            "effective_sampled_endpoint_demand": effective_endpoint,
            "raw_sampled_route_demand": raw_demand,
            "sampled_endpoint_limited": demand == effective_endpoint,
            "endpoint_demand_lower": endpoint_lo,
            "endpoint_demand_upper": endpoint_hi if np.isfinite(endpoint_hi) else None,
            "route_demand_lower": lower,
            "route_demand_upper": upper,
            "certified_exact_endpoint_limit_on_route": (
                upper is not None and upper <= endpoint_lo
            ),
        },
        "vertices": len(nodes),
    }


def fixed_feed_replay(
    protocol: PlanarProtocol, graph: ExpectedGraph, key: AttemptKey
) -> tuple[dict[str, Any], Any, Any]:
    """Evaluate the represented edges and independently check the bound/status."""
    arrays = graph.arrays
    edges, q = arrays["directed_edges"], arrays["q"]
    arm = graph.arm_index(key.arm_id)
    constraints = prepare_loss_constraints(
        graph.arms[key.arm_id],
        q[edges[:, 0]],
        q[edges[:, 1]],
        graph.identity["direction"],
        nominal_loss_model(protocol.config),
        edge_n_samples=graph.identity["edge_samples"],
        batch_size=1024,
    )
    duration = constraints.edges.joint_length / protocol.config["p04_losses"]["q_feed"]
    evaluation = constraints.evaluate(duration)
    start, goal = map(int, arrays["endpoints"])
    optimum = _fixed_routes(
        arrays,
        arm,
        key.domain_id,
        start,
        goal,
        evaluation,
        duration,
        include_matched=True,
        sampled_direction_policy=True,
    )
    # The direct physical segment can be cheaper than every lattice path.
    # It need not be an edge in the represented graph.
    direct = prepare_loss_constraints(
        graph.arms[key.arm_id],
        q[[start]],
        q[[goal]],
        graph.identity["direction"],
        nominal_loss_model(protocol.config),
        edge_n_samples=graph.identity["edge_samples"],
    )
    feed = protocol.config["p04_losses"]["q_feed"]
    segment = direct.evaluate(direct.edges.joint_length / feed)
    optimum["direct_output_linear"] = {
        "status": LossStatus(int(segment.status[0])).name.lower(),
        "loss": float(segment.total[0]) if np.isfinite(segment.total[0]) else None,
        "duration": float(segment.duration[0]),
    }
    return optimum, evaluation, duration


def _equal(actual: Any, expected: Any, field: str) -> None:
    if expected is None:
        matches = actual is None
    elif isinstance(expected, bool):
        matches = actual is expected
    elif isinstance(expected, int):
        matches = type(actual) is int and actual == expected
    elif isinstance(expected, float):
        matches = type(actual) in {int, float} and actual == expected
    elif isinstance(expected, dict):
        matches = isinstance(actual, Mapping) and set(actual) == set(expected)
        if matches:
            for name, value in expected.items():
                _equal(actual[name], value, f"{field}.{name}")
    elif isinstance(expected, (tuple, list)):
        matches = isinstance(actual, (tuple, list)) and len(actual) == len(expected)
        if matches:
            for index, value in enumerate(expected):
                _equal(actual[index], value, field)
    else:
        matches = actual == expected
    if not matches:
        raise ValueError(f"P05A inconsistent {field} against independent route replay")


def verify_primary_score(
    protocol: PlanarProtocol,
    graph: ExpectedGraph,
    key: AttemptKey,
    row: Mapping[str, Any],
) -> None:
    route = row.get("route_witness")
    if key.objective == "loss":
        optimum, evaluation, duration = fixed_feed_replay(protocol, graph, key)
        _equal(row.get("status"), optimum["status"], "fixed-feed status")
        _equal(
            row.get("optimistic_loss"),
            optimum["optimistic_loss"],
            "fixed-feed certified optimum or optimistic bound",
        )
        _equal(
            row.get("edge_status_counts"),
            optimum["edge_status_counts"],
            "edge statuses",
        )
        _equal(
            row.get("direct_output_linear"),
            optimum["direct_output_linear"],
            "direct comparison",
        )
        _equal(
            row.get("matched_feasible_controls"),
            optimum.get("matched_feasible_controls", {}),
            "matched feasible controls",
        )
        optimum_route = optimum["loss_route"]
        if (route is None) != (optimum_route is None):
            raise ValueError(
                "P05A fixed-feed witness contradicts the certified incumbent"
            )
        if route is not None:
            used = route["edge_indices"]
            if not np.all(_available(evaluation.status[used])):
                raise ValueError(
                    "P05A fixed-feed path has an uncertified physical edge"
                )
            fields = _totals(
                evaluation,
                used,
                duration,
                graph.arrays["travel"][graph.arm_index(key.arm_id)],
            )
            for name, expected in fields.items():
                _equal(route.get(name), expected, f"fixed-feed {name}")
            _equal(row.get("duration"), fields["duration"], "fixed-feed duration")
            _equal(row.get("value"), fields["loss"], "fixed-feed score")
            _equal(fields["loss"], optimum_route["loss"], "fixed-feed path optimum")
        else:
            _equal(row.get("duration"), None, "unscored fixed-feed duration")
        return

    demand_graph = graph_from_arrays(
        graph.arrays,
        graph.arm_index(key.arm_id),
        key.domain_id,
        sampled_direction_policy=True,
    )
    solver = threshold_oracle if key.objective == "load" else threshold_route
    sampled_optimum = solver(
        demand_graph, graph.identity["start"], graph.identity["goal"]
    )
    _equal(row.get("status"), sampled_optimum.status, "sampled route status")
    if route is None:
        if sampled_optimum.path:
            raise ValueError("P05A feasible sampled route has no witness")
        _equal(row.get("travel"), None, "unscored travel")
        _equal(row.get("demand"), None, "unscored demand")
        _equal(row.get("capacity"), None, "unscored capacity")
        _equal(row.get("safe_request_load"), None, "unscored safe load request")
        _equal(
            row.get("capacity_status"),
            sampled_optimum.capacity_status,
            "capacity status",
        )
        _equal(row.get("vertices"), 0, "sampled vertex count")
        _equal(row.get("endpoint_limit"), None, "unscored endpoint limit")
        return

    fields = sampled_route_fields(
        graph, key.arm_id, route["nodes"], route["edge_indices"]
    )
    for field, expected in fields.items():
        _equal(row.get(field), expected, f"sampled {field}")
    score = "capacity" if key.objective == "load" else "travel"
    _equal(row.get("value"), fields[score], f"{key.objective} score")
    if (
        sampled_optimum.travel is None
        or not math.isclose(
            fields["travel"], sampled_optimum.travel, rel_tol=1e-12, abs_tol=1e-12
        )
        or key.objective == "load"
        and fields["demand"] != sampled_optimum.demand
    ):
        raise ValueError(
            f"P05A sampled {key.objective} route misses the independent optimum"
        )


def timed_route_operands(
    protocol: PlanarProtocol,
    graph: ExpectedGraph,
    key: AttemptKey,
    steps: Sequence[Mapping[str, Any]],
    tick_duration: float,
) -> tuple[LossEvaluation, float]:
    """Replay only the selected directed moves and positive-duration holds."""
    q = graph.arrays["q"]
    source = [step["source"] for step in steps]
    target = [step["target"] for step in steps]
    duration = [
        (step["arrival_tick"] - step["depart_tick"]) * tick_duration for step in steps
    ]
    constraints = prepare_loss_constraints(
        graph.arms[key.arm_id],
        q[source],
        q[target],
        graph.identity["direction"],
        nominal_loss_model(protocol.config),
        edge_n_samples=graph.identity["edge_samples"],
    )
    evaluation = constraints.evaluate(duration)
    if not np.all(_available(evaluation.status)):
        raise ValueError("P05A timed witness has an uncertified move or hold")
    travel = 0.0
    arm = graph.arm_index(key.arm_id)
    for step in steps:
        edge_id = step["edge_index"]
        if edge_id is not None:
            travel += float(graph.arrays["travel"][arm, edge_id])
    return evaluation, travel


def _verify_signed_step_balance(drag: float, shaft: float, external: float) -> None:
    # The model conditions on the signed reference E_external + E_drag.
    # This physical test is separate from exact equality of recorded fields.
    if not np.isclose(
        shaft, external + drag, atol=WORK_BALANCE_ATOL, rtol=WORK_BALANCE_RTOL
    ):
        raise ValueError("P05A inconsistent signed step work balance")


def verify_timed_steps(
    protocol: PlanarProtocol,
    graph: ExpectedGraph,
    key: AttemptKey,
    row: Mapping[str, Any],
    tick_duration: float,
) -> None:
    """Replay the signed work and chronological binary64 route aggregates."""
    steps = row["steps"]
    evaluation, travel = timed_route_operands(
        protocol, graph, key, steps, tick_duration
    )
    _equal(row.get("actuator_travel"), travel, "timed actuator travel")
    fields = ("copper", "drag", "shaft_work", "external_work")
    sums = dict.fromkeys(fields, 0.0)
    loss = 0.0
    for index, step in enumerate(steps):
        components = [float(getattr(evaluation, field)[index]) for field in fields]
        _verify_signed_step_balance(*step["power_terms"][1:])
        _equal(step["power_terms"], components, "timed step power terms")
        _equal(
            step["rate_upper"],
            evaluation.rate_upper[index].tolist(),
            "timed step rate bound",
        )
        _equal(
            step["effort_upper"],
            evaluation.effort_upper[index].tolist(),
            "timed step effort bound",
        )
        step_loss = float(evaluation.total[index])
        _equal(step["loss"], step_loss, "timed step loss")
        loss += step_loss
        for field, value in zip(fields, components, strict=True):
            sums[field] += value

    # The forward search and the witness writer add each term in step order.
    # The serialized residual uses the writer's two subtractions.
    _equal(row.get("loss"), loss, "timed total loss")
    for field, value in sums.items():
        _equal(row.get(field), value, f"timed {field}")
    residual = sums["shaft_work"] - sums["external_work"] - sums["drag"]
    _equal(row.get("power_residual"), residual, "timed power_residual")
