"""Prospective clock structural screen and small retained identity controls."""

from __future__ import annotations

import math
from itertools import product
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.protocol import (
    PlanarProtocol,
    load_planar_protocol,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.graphs.topology import TensorGridTopology
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossModel,
    LossStatus,
    prepare_loss_constraints,
)
from inequality_mechanisms.search.timed_paths import FloatArray, IndexArray
from inequality_mechanisms.search.timed_paths_streaming import directed_hop_bounds

EXPECTED_OLD_HOPS = {
    "application_000": (18, 35, 70),
    "application_001": (14, 29, 59),
    "neutral_000": (15, 30, 60),
    "neutral_001": (29, 59, 117),
}


def _topological_b_overlay(
    protocol: PlanarProtocol, task: IntegratedMotionTask, n: int
) -> tuple[FloatArray, IndexArray, tuple[int, int]]:
    """Independent four-neighbor candidate stencil with exact query vertices."""
    bounds = protocol.historical_domain
    axes = tuple(np.linspace(a, b, n) for a, b in zip(bounds.lower, bounds.upper))
    topology = TensorGridTopology((n, n))
    points = list(product(*axes))
    edges = [pair for u, v in topology.iter_edges() for pair in ((u, v), (v, u))]
    nodes = []
    for endpoint in (task.q_start, task.q_goal):
        matches = [
            i
            for i, point in enumerate(points)
            if all(abs(v - x) <= 1e-12 for v, x in zip(point, endpoint, strict=True))
        ]
        if matches:
            nodes.append(matches[0])
            continue
        point = len(points)
        points.append(endpoint)
        nodes.append(point)
        bracket = [
            min(n - 2, max(0, int(np.searchsorted(axis, coord, side="right")) - 1))
            for axis, coord in zip(axes, endpoint, strict=True)
        ]
        for corner in product(*[(i, i + 1) for i in bracket]):
            edge = topology.node_id(corner)
            edges.extend(((point, edge), (edge, point)))
    return np.asarray(points), np.asarray(edges, dtype=np.int64), (nodes[0], nodes[1])


def _path_nodes(
    edges: IndexArray, bound: IndexArray, start: int, goal: int
) -> IndexArray:
    vertices = [start]
    while vertices[-1] != goal:
        u = vertices[-1]
        choices = edges[edges[:, 0] == u, 1]
        next_vertex = choices[bound[choices] + 1 == bound[u]]
        if not len(next_vertex):
            raise ValueError("structural hop witness does not reach the goal")
        vertices.append(int(np.min(next_vertex)))
    return np.asarray(vertices, dtype=np.int64)


def _identity_schedule(
    arm: AtlasArm,
    task: IntegratedMotionTask,
    q: FloatArray,
    ns: IndexArray,
    *,
    model: LossModel,
    q_feed: float,
    deadline_factor: float,
    edge_samples: int,
) -> dict[str, Any]:
    """Certify one shortest-hop physical identity route under both policies."""
    start, goal = q[ns[0]], q[ns[-1]]
    if not np.array_equal(start, task.q_start) or not np.array_equal(goal, task.q_goal):
        raise ValueError("clock fixture must preserve the exact endpoints")
    moves = len(ns) - 1
    obsolete = 32
    horizon = 64
    if not obsolete < moves <= horizon:
        raise ValueError("fixture must exhibit the obsolete-clock contradiction")
    deadline = deadline_factor * math.dist(task.q_start, task.q_goal) / q_feed
    coefficients = prepare_loss_constraints(
        arm,
        q[ns[:-1]],
        q[ns[1:]],
        task.direction,
        model,
        edge_n_samples=edge_samples,
    )
    wait_coefficients = prepare_loss_constraints(
        arm,
        q[ns[:1]],
        q[ns[:1]],
        task.direction,
        model,
        edge_n_samples=edge_samples,
    )
    policies = {}
    for wait in (True, False):
        move_ticks = np.ones(moves, dtype=np.int64)
        wait_ticks = horizon - moves if wait else 0
        move_ticks[0] += horizon - moves - wait_ticks
        duration = move_ticks * (deadline / horizon)
        doubled_duration = 2 * move_ticks * (deadline / (horizon * 2))
        if not np.array_equal(duration, doubled_duration):
            raise ValueError("doubling the clock changes physical move durations")
        ev = coefficients.evaluate(duration)
        doubled = coefficients.evaluate(doubled_duration)
        dwell = wait_coefficients.evaluate(deadline / horizon)
        doubled_dwell = wait_coefficients.evaluate(2 * (deadline / (horizon * 2)))
        if (
            any(
                np.any(record.status != LossStatus.CERTIFIED_FEASIBLE)
                for record in (ev, doubled, dwell, doubled_dwell)
            )
            or not np.array_equal(ev.total, doubled.total)
            or not np.array_equal(dwell.total, doubled_dwell.total)
        ):
            raise ValueError("clock schedule failed rate, effort or time invariance")
        policies["with_waits" if wait else "no_waits"] = {
            "horizon_ticks": horizon,
            "move_ticks": move_ticks.tolist(),
            "wait_ticks": wait_ticks,
            "doubled_horizon_ticks": horizon * 2,
            "doubled_move_ticks": (2 * move_ticks).tolist(),
            "doubled_wait_ticks": 2 * wait_ticks,
            "certificate_status": "certified_feasible",
            "sampled_loss_with_charged_waits": math.fsum(ev.total)
            + wait_ticks * dwell.total[0],
        }
    return {
        "deadline_seconds": deadline,
        "ordered_q": q[ns].tolist(),
        "policies": policies,
    }


def check_clock_design(repo: Path) -> dict[str, Any]:
    """Reproduce optimistic hop counts and certify two small 65/64 controls."""
    protocol = load_planar_protocol(repo)
    settings = protocol.config["numerics"]
    grids = settings["grid_ladder"]
    old_ticks = settings["timed_ticks_ladder"]
    scopes = protocol.config["matrix"]["scopes"]
    tasks = scopes["smoke"]["task_ids_by_bank"]
    rows = {
        row["task_id"]: IntegratedMotionTask.from_bank_row(row)
        for bank in protocol.task_bank["banks"]
        for row in bank["tasks"]
        if row["task_id"] in tasks[bank["bank_id"]]
    }
    model_config = protocol.config["p04_losses"]
    robot = protocol.config["robot"]
    model = LossModel(
        force_magnitude=model_config["force_magnitude"],
        winding=tuple(model_config["winding_coefficients"]),
        drag=tuple(model_config["viscous_coefficients"]),
        effort_limits=tuple(robot["effort_box_each_axis"]),
        rate_limits=tuple(robot["loss_model_rate_box_each_axis"]),
    )
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    fixture = next(
        c
        for c in realize_mounted_cases(registry)
        if c.case.case_id == "span_j1_145_j2_145"
    )
    identity = arms_for_realized(fixture, L1=robot["links"][0], L2=robot["links"][1])[
        "identity_on_shared_q"
    ]
    measured = {}
    witnesses = {}
    for task_id, task in rows.items():
        counts = []
        for n in grids:
            q, edges, (start, goal) = _topological_b_overlay(protocol, task, n)
            bounds = directed_hop_bounds(len(q), edges, start, goal)
            hops = int(bounds.from_start[goal])
            counts.append(hops)
            if n == 65 and hops > old_ticks[0]:
                witnesses[task_id] = _identity_schedule(
                    identity,
                    task,
                    q,
                    _path_nodes(edges, bounds.to_goal, start, goal),
                    model=model,
                    q_feed=model_config["q_feed"],
                    deadline_factor=model_config["timed_sensitivity"][
                        "duration_factor"
                    ],
                    edge_samples=settings["calibration_reference"]["edge_samples"],
                )
        measured[task_id] = tuple(counts)
    if measured != EXPECTED_OLD_HOPS or len(witnesses) != 2:
        raise ValueError("directed clock fixtures differ from frozen historical checks")
    minimum = 1 << (max(max(row) for row in measured.values()) - 1).bit_length()
    candidate = [minimum, 2 * minimum, 4 * minimum]

    def screen(ticks: list[int]) -> list[dict[str, Any]]:
        center = settings["calibration_reference"]["grid_n"]
        inventory = {(g, ticks[1]) for g in grids} | {(center, h) for h in ticks}
        return [
            {
                "grid_n": g,
                "ticks": h,
                "structural_shortages": sorted(
                    task
                    for task, counts in measured.items()
                    if counts[grids.index(g)] > h
                ),
            }
            for g, h in sorted(inventory)
        ]

    return {
        "status": "pass",
        "scope": "isolated_candidate_clock_software_check",
        "directed_optimistic_B_minimum_hops": measured,
        "old_clock": {"ticks": old_ticks, "screen": screen(old_ticks)},
        "proposed_clock": {"ticks": candidate, "screen": screen(candidate)},
        "identity_schedule_controls": witnesses,
        "prospective_choice_only": True,
    }
