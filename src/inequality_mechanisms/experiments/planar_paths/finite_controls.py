"""Capture and independently rebuild Study R's six auxiliary bundles per task."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from .acceptance import AttemptKey
from .finite_control_frontier import capture_frontier
from .finite_control_motion import force_map, route_control
from .finite_roster import ARMS, CASES, DOMAINS, R_TASKS
from .p05a_graph import ExpectedGraph
from .p05a_operands import canonical_bytes, digest_operands

Record = dict[str, Any]
_OBJECTIVES = ("travel", "load", "loss")


def capture_controls(
    graph: ExpectedGraph,
    primary_rows: Sequence[Mapping[str, Any]],
    *,
    direction: Sequence[float],
) -> Record:
    """Do not count controls or same-Q replays as independent observations."""
    identity = graph.identity
    if (
        tuple(graph.arms) != ARMS
        or identity["case_id"] not in CASES
        or (identity["bank_id"], identity["task_id"]) not in R_TASKS
        or canonical_bytes(direction) != canonical_bytes(identity["direction"])
        or (identity["grid_n"], identity["edge_samples"]) not in {(65, 32), (5, 4)}
    ):
        raise ValueError("Study R controls require the exact task and graph setting")
    expected = {
        (name, domain, objective)
        for name in ARMS
        for domain in DOMAINS
        for objective in _OBJECTIVES
    }
    labels = ("case_id", "bank_id", "task_id")
    rows: dict[tuple[str, str, str], Record] = {}
    for row in primary_rows:
        key = row.get("arm_id"), row.get("domain"), row.get("objective")
        if key not in expected or key in rows:
            raise ValueError("Study R controls require unique primary keys")
        arm_id, domain_id, objective = key
        attempt = AttemptKey(
            identity["case_id"],
            identity["bank_id"],
            identity["task_id"],
            arm_id,
            domain_id,
            objective,
        )
        graph.check_witness(attempt, row)
        rows[key] = dict(row)
    if set(rows) != expected:
        raise ValueError("Study R controls require 18 primary outcomes")
    field = force_map(graph)
    shared = digest_operands(field)
    bundles = []
    for name in ARMS:
        for domain in DOMAINS:
            winners = {k: rows[name, domain, k] for k in _OBJECTIVES}
            routes = {
                objective: route_control(graph, row, field)
                for objective, row in winners.items()
            }
            loss = winners["loss"]
            record = {
                "schema": "planar.paths.finite_2r.control.v1",
                **{key: identity[key] for key in labels},
                "arm_id": name,
                "domain": domain,
                "grid_n": identity["grid_n"],
                "edge_samples": identity["edge_samples"],
                "direction": list(direction),
                "graph_sha256": identity["sha256"],
                "map_sha256": shared,
                "endpoint_limit": winners["load"]["endpoint_limit"],
                "routes": routes,
                "frontier": capture_frontier(graph, name, domain, winners),
                "direct_output_linear": loss["direct_output_linear"],
                "matched_feasible_controls": loss["matched_feasible_controls"],
            }
            bundles.append({**record, "sha256": digest_operands(record)})
    return {"bundles": bundles, "maps": {shared: field}}


def verify_controls(
    controls: Mapping[str, Any],
    graph: ExpectedGraph,
    primary_rows: Sequence[Mapping[str, Any]],
    *,
    direction: Sequence[float],
) -> None:
    """Require complete witness agreement, not just trusted scalar objectives."""
    if (
        not isinstance(controls, dict)
        or set(controls) != {"maps", "bundles"}
        or type(controls["bundles"]) is not list
        or len(controls["bundles"]) != 6
        or type(controls["maps"]) is not dict
        or len(controls["maps"]) != 1
    ):
        raise ValueError("Study R control inventory differs")
    expected = capture_controls(graph, primary_rows, direction=direction)
    if canonical_bytes(controls) != canonical_bytes(expected):
        raise ValueError("Study R control replay or digest differs")
