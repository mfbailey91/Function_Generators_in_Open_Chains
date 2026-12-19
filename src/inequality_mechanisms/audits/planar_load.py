"""Independent roster, route and fresh-readback gates for the P03 smoke."""

from __future__ import annotations

import json
import math
from collections import Counter, deque
from fractions import Fraction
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
    LOAD_SCHEMA,
    SCENARIOS,
    Arrays,
    iter_load_smoke,
    load_shards,
    load_summary,
    load_tasks,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_study import json_bytes


def _check_stored_graph(arrays: Arrays, result: dict[str, Any], arm_count: int) -> None:
    q, edges, times = arrays["q"], arrays["directed_edges"], arrays["travel"]
    b_nodes, b_edges = arrays["b_nodes"], arrays["b_edges"]
    start, goal = map(int, arrays["endpoints"])
    count = len(edges)
    n = result["grid_n"]
    base_edges = result["base_edges"]
    require(
        q.ndim == 2
        and q.shape[1] == 2
        and np.all(np.isfinite(q))
        and count > 0
        and edges.shape == (count, 2)
        and np.min(edges) >= 0
        and np.max(edges) < len(q)
        and np.unique(edges, axis=0).shape == edges.shape
        and times.shape == (arm_count, count)
        and np.all(np.isfinite(times))
        and np.all(times >= 0)
        and result["full_edge_count"] == count
        and result["b_edge_count"] == int(b_edges.sum())
        and len(b_nodes) == len(q)
        and len(b_edges) == count
        and b_nodes[start]
        and b_nodes[goal]
        and np.all(
            np.linalg.norm(arrays["historical_attachment_q"] - q[[start, goal]], axis=1)
            <= 1e-9
        ),
        "P03 directed graph, weights or exact query inventory invalid",
    )
    a, b = edges.T
    interior = (a < n * n) & (b < n * n)
    historical_neighbors = (abs(a // n - b // n) + abs(a % n - b % n)) == 1
    require(
        np.all(b_nodes[: n * n])
        and np.all(b_edges[interior])
        and np.all(historical_neighbors[interior])
        and np.count_nonzero(interior) == 4 * n * (n - 1)
        and np.all(arrays["axial_edges"][b_edges])
        and np.all(b_nodes[a[b_edges]])
        and np.all(b_nodes[b[b_edges]])
        and np.all(
            (a[base_edges:] == start)
            | (a[base_edges:] == goal)
            | (b[base_edges:] == start)
            | (b[base_edges:] == goal)
        ),
        "P03 changed the inherited B topology, directions or exact attachments",
    )
    for key in (
        "nominal",
        "lower",
        "upper",
        "edge_bound_status",
        "edge_rank_deficient",
        "edge_near_singular",
        "edge_ideal",
        "edge_sampled_complete",
    ):
        require(
            arrays[key].shape == (arm_count, count),
            "P03 edge certificate roster differs",
        )
    lo, hi = arrays["lower"], arrays["upper"]
    finite = np.isfinite(hi)
    require(
        np.all(hi[finite] >= lo[finite]) and np.all(lo[finite] >= 0),
        "P03 stored continuous edge interval is inverted or negative",
    )


def _check_stored_routes(arrays: Arrays, result: dict[str, Any]) -> int:
    index = {tuple(row): i for i, row in enumerate(arrays["directed_edges"])}
    q_start, q_goal = map(int, arrays["endpoints"])
    paths = 0
    for row in result["rows"]:
        arm_index = result["arm_order"].index(row["evaluating_arm"])
        for route in row["sampled"].values():
            path = route["path"]
            if not path:
                continue
            require(
                path[0] == q_start and path[-1] == q_goal,
                "P03 route fails exact start or goal",
            )
            edges = [index[a, b] for a, b in zip(path, path[1:])]
            domain = row["domain"]
            if domain == SCENARIOS[0]:
                require(np.all(arrays["b_edges"][edges]), "P03 B route left B")
            if domain == SCENARIOS[2]:
                require(
                    np.all(arrays["axial_edges"][edges]),
                    "P03 axial route used a diagonal",
                )
            travel = math.fsum(float(arrays["travel"][arm_index, i]) for i in edges)
            demands = [float(arrays["nominal"][arm_index, i]) for i in edges]
            demands.extend(
                float(arrays["node_nominal"][arm_index, i]) for i in (q_start, q_goal)
            )
            require(
                math.isclose(route["travel"], travel, rel_tol=1e-12, abs_tol=1e-12)
                and route["demand"] == max(demands),
                "P03 stored route travel or peak demand differs",
            )
            paths += 1
    return paths


def _check_thresholds(arrays: Arrays, result: dict[str, Any]) -> int:
    """Check certified path upper bounds and independently traverse lower graphs."""
    directed = arrays["directed_edges"]
    edge_index = {(int(a), int(b)): i for i, (a, b) in enumerate(directed)}
    begin, end = map(int, arrays["endpoints"])
    checks = 0
    for row in result["rows"]:
        arm = result["arm_order"].index(row["evaluating_arm"])
        mode = row["domain"]
        valid = (
            arrays["b_edges"]
            if mode == SCENARIOS[0]
            else arrays["axial_edges"]
            if mode == SCENARIOS[2]
            else np.ones(len(directed), dtype=np.bool_)
        )
        upper, lower, node_hi, node_lo = (
            arrays[key][arm] for key in ("upper", "lower", "node_upper", "node_lower")
        )
        for certificate in row["continuous"]["requested_loads"]:
            cutoff = 1 / Fraction(certificate["load"])
            if certificate["status"] == "certified_feasible":
                path = certificate["certified_route"]["path"]
                used = [edge_index[a, b] for a, b in zip(path, path[1:])]
                bounds = [*upper[used], *node_hi[path]]
                require(
                    path[0] == begin
                    and path[-1] == end
                    and np.all(valid[used])
                    and all(
                        math.isfinite(v) and Fraction(float(v)) <= cutoff
                        for v in bounds
                    ),
                    "P03 certified route lacks an eligible edge or endpoint bound",
                )
                checks += 1
            elif certificate["status"] == "certified_infeasible":
                threshold = float(cutoff)
                if Fraction(threshold) < cutoff:
                    threshold = math.nextafter(threshold, math.inf)
                eligible = valid & (
                    np.where(np.isfinite(lower), lower, 0.0) <= threshold
                )
                node_possible = (
                    np.where(np.isfinite(node_lo), node_lo, 0.0) <= threshold
                )
                neighbors: dict[int, list[int]] = {}
                for a, b in directed[eligible]:
                    if node_possible[a] and node_possible[b]:
                        neighbors.setdefault(int(a), []).append(int(b))
                seen = {begin} if node_possible[begin] else set()
                visit = deque(seen)
                while visit:
                    for target in neighbors.get(visit.popleft(), []):
                        if target not in seen:
                            seen.add(target)
                            visit.append(target)
                require(end not in seen, "P03 lower graph contradicts infeasible label")
                checks += 1
    return checks


def verify_planar_load(repo: Path) -> dict[str, Any]:
    """Verify every P03 shard and freshly reproduce the complete bounded smoke."""
    protocol = load_planar_protocol(repo)
    roster = load_shards(protocol)
    root, manifest, receipt = verify_study_package(repo, LOAD_RUN_ID, roster)
    if manifest["status"] != "completed":
        return receipt | {"status": "incomplete_execution"}
    cases = protocol.config["matrix"]["scopes"]["smoke"]["case_ids"]
    arms = protocol.config["matrix"]["arm_ids"]
    task_rows = load_tasks(protocol)
    expected = {
        f"{case}/{bank}/{task.task_id}": (case, bank, task)
        for case in cases
        for bank, tasks in task_rows.items()
        for task in tasks
    }
    attempts = []
    stored_paths = threshold_checks = 0
    bound_statuses: Counter[str] = Counter()
    for prefix, (case, bank, task) in expected.items():
        row = read_object(root / roster[f"{prefix}/results"])
        with np.load(root / roster[f"{prefix}/graph"], allow_pickle=False) as archive:
            arrays = {key: archive[key] for key in archive.files}
        require(
            row["schema_version"] == LOAD_SCHEMA
            and row["case_id"] == case
            and row["bank_id"] == bank
            and row["task_id"] == task.task_id
            and row["task_direction"] == list(task.direction)
            and row["arm_order"] == arms
            and np.array_equal(
                arrays["q"][arrays["endpoints"]],
                np.asarray([task.q_start, task.q_goal]),
            )
            and {(record["evaluating_arm"], record["domain"]) for record in row["rows"]}
            == {(arm, scenario) for arm in arms for scenario in SCENARIOS}
            and len(row["rows"]) == len(arms) * len(SCENARIOS),
            "P03 results contain a changed task, arm or comparison",
        )
        _check_stored_graph(arrays, row, len(arms))
        stored_paths += _check_stored_routes(arrays, row)
        threshold_checks += _check_thresholds(arrays, row)
        bound_statuses.update(str(value) for value in arrays["edge_bound_status"].flat)
        attempts.append(row)
    summary = read_object(root / "summary.json")
    require(
        summary == json.loads(json_bytes(load_summary(attempts)))
        and summary["status"] == "pass",
        "P03 result denominator or status changed",
    )

    replayed: set[str] = set()
    for prefix, arrays, result in iter_load_smoke(repo, protocol, emit=lambda _: None):
        with np.load(root / roster[f"{prefix}/graph"], allow_pickle=False) as stored:
            require(
                set(stored.files) == set(arrays)
                and all(
                    np.array_equal(stored[key], value, equal_nan=True)
                    if np.issubdtype(value.dtype, np.inexact)
                    else np.array_equal(stored[key], value)
                    for key, value in arrays.items()
                ),
                f"P03 independent fresh graph or edge bounds differ: {prefix}",
            )
        require(
            read_object(root / roster[f"{prefix}/results"])
            == json.loads(json_bytes(result)),
            f"P03 independent fresh route or oracle differs: {prefix}",
        )
        replayed.add(prefix)
    require(
        replayed == set(expected), "P03 fresh smoke readback did not cover every block"
    )
    return receipt | {
        "status": "pass",
        "task_blocks_replayed": len(replayed),
        "independently_summed_sampled_paths": stored_paths,
        "independently_checked_threshold_certificates": threshold_checks,
        "primary_cells": summary["primary_cells"],
        "primary_route_attempts": summary["primary_route_attempts"],
        "axial_sensitivity_cells": summary["axial_sensitivity_cells"],
        "edge_certificate_observations": dict(bound_statuses),
        "qualified_for_resource_projection": not receipt[
            "resource_projection_identity_issues"
        ],
    }
