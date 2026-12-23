"""Independent arithmetic, timed feasibility and fresh reproduction of P04."""

from __future__ import annotations

import json
import math
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    require,
    verify_study_package,
)
from inequality_mechanisms.experiments.planar_paths.load_study import (
    LOAD_RUN_ID,
    load_shards,
    load_tasks,
)
from inequality_mechanisms.experiments.planar_paths.loss_controls import loss_controls
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    DOMAINS,
    LOSS_RUN_ID,
    STUDY_SCENARIOS,
    loss_blocks,
    loss_shards,
    loss_summary,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_study import json_bytes


def _terms(route: dict[str, Any], external: float) -> None:
    require(
        route["drag"] >= 0
        and route["copper"] >= 0
        and math.isclose(route["external_work"], external, abs_tol=1e-9)
        and math.isclose(
            route["shaft_work"] - route["drag"],
            external,
            abs_tol=1e-8,
            rel_tol=1e-8,
        ),
        "P04 loss or independent signed work reconciliation failed",
    )


def _fixed(route: dict[str, Any], external: float, model: dict[str, Any]) -> None:
    _terms(route, external)
    require(
        route["loss"] == route["drag"] + route["copper"]
        and np.all(np.asarray(route["effort_upper"]) <= model["effort_limits"])
        and np.all(np.asarray(route["rate_upper"]) <= model["rate_limits"]),
        "P04 certified fixed-feed route exceeds a model limit or has inconsistent loss",
    )


def _timed(
    row: dict[str, Any],
    external: float,
    start: int,
    goal: int,
    expected_time: float,
    *,
    allow_wait: bool,
    edges: Any,
    edge_mask: Any,
    node_mask: Any,
    model: dict[str, Any],
) -> bool:
    if row["loss"] is None:
        require(
            not row["steps"] and row["status"] != "success", "P04 missing timed witness"
        )
        return False
    time_cursor, vertex = 0, start
    cost_values = []
    wait_ticks = 0
    for step in row["steps"]:
        require(
            step["source"] == vertex
            and step["depart_tick"] == time_cursor
            and step["arrival_tick"] > time_cursor,
            "P04 timed route contains a location or clock discontinuity",
        )
        if step["edge_index"] is None:
            require(
                allow_wait
                and step["source"] == step["target"]
                and node_mask[vertex]
                and step["arrival_tick"] == time_cursor + 1,
                "P04 wait is not admissible",
            )
            wait_ticks += 1
        else:
            index = step["edge_index"]
            require(
                0 <= index < len(edges)
                and edge_mask[index]
                and list(edges[index]) == [step["source"], step["target"]],
                "P04 timed witness used an unrelated directed arc",
            )
        require(
            np.all(np.asarray(step["rate_upper"]) <= model["rate_limits"])
            and np.all(np.asarray(step["effort_upper"]) <= model["effort_limits"]),
            "P04 timed route step exceeds a certified model limit",
        )
        time_cursor, vertex = step["arrival_tick"], step["target"]
        cost_values.append(step["loss"])
    require(
        vertex == goal
        and time_cursor == row["ticks"] == row["horizon_ticks"]
        and wait_ticks == row["wait_ticks"]
        and math.isclose(
            row["move_time"] + row["wait_time"], expected_time, abs_tol=1e-12
        )
        and math.isclose(row["loss"], math.fsum(cost_values), abs_tol=1e-12)
        and math.isclose(row["loss"], row["copper"] + row["drag"], abs_tol=1e-12)
        and (row["status"] != "success" or row["loss"] == row["optimistic_loss"]),
        "P04 independent deadline, wait duration, or cost differs",
    )
    _terms(row, external)
    return True


def verify_planar_loss(repo: Path) -> dict[str, Any]:
    protocol = load_planar_protocol(repo)
    roster = loss_shards(protocol)
    root, manifest, receipt = verify_study_package(repo, LOSS_RUN_ID, roster)
    if manifest["status"] != "completed":
        return receipt | {"status": "incomplete_execution"}
    p03_root, p03, _old = verify_study_package(repo, LOAD_RUN_ID, load_shards(protocol))
    require(p03["status"] == "completed", "Missing verified P03 graph source")
    expected_arms = protocol.config["matrix"]["arm_ids"]
    tasks = {
        task.task_id: task for bank in load_tasks(protocol).values() for task in bank
    }
    records = {}
    fixed_routes = timed_routes = 0
    for key, relative in roster.items():
        if not key.endswith("/results"):
            continue
        case, bank, task_id, _ = key.split("/")
        task = tasks[task_id]
        record = read_object(root / relative)
        starting, ending = np.asarray(task.q_start), np.asarray(task.q_goal)
        delta_x = np.asarray(task.x_goal) - task.x_start
        expected = set(product(expected_arms, DOMAINS, STUDY_SCENARIOS))
        require(
            record["case_id"] == case
            and record["bank_id"] == bank
            and record["task_id"] == task_id
            and record["direction"] == list(task.direction)
            and {(r["arm_id"], r["domain"], r["scenario"]) for r in record["rows"]}
            == expected
            and len(record["rows"]) == len(expected),
            "P04 exact case/arm/scenario crossed inventory changed",
        )
        with np.load(
            p03_root / load_shards(protocol)[key.replace("/results", "/graph")],
            allow_pickle=False,
        ) as graph:
            start_id, goal_id = map(int, graph["endpoints"])
            edges, b_edges, b_nodes, valid_nodes = (
                graph[name]
                for name in ("directed_edges", "b_edges", "b_nodes", "node_valid")
            )
        expected_time = 1.5 * math.dist(task.q_start, task.q_goal) / 0.1
        for row in record["rows"]:
            model = row["normalized_model"]
            sign = -1 if row["scenario"] == "reverse" else 1
            external = (
                sign * model["force_magnitude"] * float(np.dot(delta_x, task.direction))
            )
            route = row["loss_route"]
            if route is not None:
                _fixed(route, external, model)
                vertices = route["q_vertices"]
                opening, ending_q = (
                    (starting, ending) if sign > 0 else (ending, starting)
                )
                require(
                    np.array_equal(vertices[0], opening)
                    and np.array_equal(vertices[-1], ending_q)
                    and (
                        row["status"] != "success"
                        or math.isclose(
                            route["loss"], row["optimistic_loss"], abs_tol=1e-12
                        )
                    ),
                    "P04 loss endpoint or optimal label differs",
                )
                fixed_routes += 1
            for control in row.get("matched_feasible_controls", {}).values():
                _fixed(control, external, model)
                fixed_routes += 1
            windows = row.get("timed")
            if windows is not None and "with_waits" in windows:
                allowed, excluded = windows["with_waits"], windows["no_waits"]
                for waiting, value in ((True, allowed), (False, excluded)):
                    timed_routes += _timed(
                        value,
                        external,
                        start_id,
                        goal_id,
                        expected_time,
                        allow_wait=waiting,
                        edges=edges,
                        edge_mask=b_edges
                        if row["domain"] == DOMAINS[0]
                        else np.ones(len(edges), dtype=bool),
                        node_mask=valid_nodes & b_nodes
                        if row["domain"] == DOMAINS[0]
                        else valid_nodes,
                        model=model,
                    )
                if allowed["loss"] is not None and excluded["loss"] is not None:
                    require(
                        allowed["loss"] <= excluded["loss"] + 1e-12,
                        "P04 charged-wait graph excluded a permitted no-wait route",
                    )
        records[key] = record
    summary = read_object(root / roster["summary"])
    controls = read_object(root / roster["controls"])
    require(
        summary == loss_summary(records.values())
        and summary["fixed_feed_attempts"] == 432
        and summary["timed_attempts"] == 144
        and controls == loss_controls(repo, protocol)
        and controls["status"] == "pass",
        "P04 controls or complete attempt denominators differ",
    )
    replayed = 0
    for key, record in loss_blocks(repo, protocol, p03_root, emit=lambda _: None):
        require(
            json.loads(json_bytes(record)) == records.pop(key),
            f"P04 fresh exact block replay differs: {key}",
        )
        replayed += 1
    require(not records, "P04 fresh replay omitted archived blocks")
    return receipt | {
        "status": "pass",
        "replayed_blocks": replayed,
        "fixed_feed_attempts": summary["fixed_feed_attempts"],
        "timed_attempts": summary["timed_attempts"],
        "verified_fixed_route_witnesses": fixed_routes,
        "verified_timed_route_witnesses": timed_routes,
    }
