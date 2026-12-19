"""Independent schedule construction for the two-node inventory fixture."""

from __future__ import annotations

import math
from dataclasses import asdict

import numpy as np

from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossStatus,
    prepare_loss_constraints,
)
from inequality_mechanisms.search.timed_paths import timed_work_cardinality


def schedule_one_edge(protocol, graph, key, ticks):
    """Sweep its single arrival using repeated, individually charged holds."""
    q = graph.arrays["q"]
    assert graph.arrays["directed_edges"].tolist() == [[0, 1]]
    assert graph.arrays["endpoints"].tolist() == [0, 1]
    assert all(graph.arrays["node_valid"]) and all(graph.arrays["b_edges"])
    spec = protocol.config["p04_losses"]
    dt = (
        spec["timed_sensitivity"]["duration_factor"]
        * math.dist(q[0], q[1])
        / (spec["q_feed"] * ticks)
    )
    direction, samples = graph.identity["direction"], graph.identity["edge_samples"]
    arm, model = graph.arms[key.arm_id], nominal_loss_model(protocol.config)
    durations = np.arange(1, ticks + 1, dtype=np.float64) * dt
    moving = prepare_loss_constraints(
        arm, q[:1], q[1:], direction, model, edge_n_samples=samples
    ).evaluate(durations, indices=np.zeros(ticks, dtype=np.int64))
    holding = prepare_loss_constraints(
        arm, q, q, direction, model, edge_n_samples=samples
    ).evaluate(dt)
    allow_wait = key.objective == "timed_loss"

    def labels(evaluation, optimistic):
        known = evaluation.status == LossStatus.CERTIFIED_FEASIBLE
        if not optimistic:
            return np.where(known, evaluation.total, np.inf)
        unresolved_limit = evaluation.status == LossStatus.UNRESOLVED_LIMIT
        missing = np.isin(
            evaluation.status,
            [LossStatus.UNRESOLVED_BRANCH, LossStatus.POWER_BALANCE_UNRESOLVED],
        ) | (unresolved_limit & ~np.isfinite(evaluation.total))
        return np.where(
            missing, 0, np.where(known | unresolved_limit, evaluation.total, np.inf)
        )

    attempts = 0

    def optimum(optimistic):
        nonlocal attempts
        move = labels(moving, optimistic)
        if not allow_wait:
            attempts += 1
            return float(move[-1]), (0, ticks)
        source, goal = labels(holding, optimistic)
        prefixes = np.zeros(ticks)
        for tick in range(1, ticks):
            attempts += 1
            prefixes[tick] = prefixes[tick - 1] + source
        best = math.inf
        span = (0, ticks)
        for tick in range(1, ticks + 1):
            attempts += tick + 1  # Move candidates and the goal hold.
            arrivals = prefixes[:tick] + move[tick - 1 :: -1]
            depart = int(np.argmin(arrivals))
            hold_cost = best + goal
            if arrivals[depart] < hold_cost:
                best, span = float(arrivals[depart]), (depart, tick)
            else:
                best = hold_cost
        return float(best), span

    value, (depart, arrival) = optimum(False)
    bound, _ = optimum(True)
    steps = []
    aggregates = np.zeros(4)
    if math.isfinite(value):

        def step(source, target, begin, end, edge, evaluation, index):
            parts = [
                float(getattr(evaluation, field)[index])
                for field in ("copper", "drag", "shaft_work", "external_work")
            ]
            aggregates[:] += parts
            steps.append(
                {
                    "source": source,
                    "target": target,
                    "depart_tick": begin,
                    "arrival_tick": end,
                    "edge_index": edge,
                    "loss": float(evaluation.total[index]),
                    "power_terms": parts,
                    "rate_upper": evaluation.rate_upper[index].tolist(),
                    "effort_upper": evaluation.effort_upper[index].tolist(),
                }
            )

        for tick in range(depart):
            step(0, 0, tick, tick + 1, None, holding, 0)
        step(0, 1, depart, arrival, 0, moving, arrival - depart - 1)
        for tick in range(arrival, ticks):
            step(1, 1, tick, tick + 1, None, holding, 1)
    copper, drag, shaft, external = map(float, aggregates)
    elapsed = arrival - depart
    feasible = math.isfinite(value)
    potential = math.isfinite(bound)
    if value == bound and feasible:
        status, reason = "success", "certified_optimum"
    elif feasible:
        status, reason = "unresolved", "certified_incumbent"
    elif potential:
        status, reason = "unresolved", "unresolved_feasibility"
    else:
        status, reason = "infeasible", "proven_constraint_failure"
    return {
        "policy": "with_waits" if allow_wait else "no_waits",
        "ticks": ticks,
        "attempted_relaxations": attempts,
        "declared_one_pass_work": asdict(
            timed_work_cardinality(2, 1, ticks, allow_wait=allow_wait)
        ),
        "duration": ticks * dt,
        "tick_duration": dt,
        "move_ticks": elapsed if feasible else None,
        "wait_ticks": ticks - elapsed if feasible else None,
        "loss": value if feasible else None,
        "optimistic_loss": bound if potential else None,
        "move_time": elapsed * dt if feasible else None,
        "wait_time": (ticks - elapsed) * dt if feasible else None,
        "copper": copper if feasible else None,
        "drag": drag if feasible else None,
        "shaft_work": shaft if feasible else None,
        "external_work": external if feasible else None,
        "power_residual": shaft - external - drag if feasible else None,
        "actuator_travel": float(graph.arrays["travel"][graph.arm_index(key.arm_id), 0])
        if feasible
        else None,
        "status": status,
        "reachability": {
            "reason": reason,
            "certified_exact_horizon": feasible,
            "optimistic_exact_horizon": potential,
            "optimistic_minimum_hops": 1,
            "structurally_eligible_edges": 1,
        },
        "q_vertices": q[[0, *(s["target"] for s in steps)]].tolist() if steps else [],
        "steps": steps,
    }
