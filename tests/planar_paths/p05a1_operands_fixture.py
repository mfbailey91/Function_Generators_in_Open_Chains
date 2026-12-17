"""Independent one-edge software graphs for calibration inventory tests."""

from __future__ import annotations

import math
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraph,
    graph_identity,
    realize_graph_geometry,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    execution_operand,
    frozen_task_operands,
)
from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
    fixed_feed_replay,
    sampled_route_fields,
    timed_route_operands,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.metrics.edge_force_bounds import EdgeBoundStatus

REPO = Path(__file__).resolve().parents[2]


class SyntheticGraphs:
    """Construct trusted inputs from the task bank, never from candidate records."""

    def __init__(self, protocol: PlanarProtocol) -> None:
        self._protocol = protocol
        self._tasks = {
            (bank["bank_id"], row["task_id"]): IntegratedMotionTask.from_bank_row(row)
            for bank in protocol.task_bank["banks"]
            for row in bank["tasks"]
        }
        self._geometry = lru_cache(maxsize=8)(self._case_geometry)
        self._overlay = lru_cache(maxsize=160)(self._build)

    def _case_geometry(self, case_id: str):
        # A common known transmission keeps the fixture about inventory, not ranking.
        base = realize_graph_geometry(REPO, self._protocol, case_id)
        control = base.arms["identity_on_shared_q"]
        return replace(base, arms={name: control for name in base.arms})

    def __call__(self, key: AttemptKey, setting: RefinementSetting) -> ExpectedGraph:
        return self._overlay(
            key.case_id, key.bank_id, key.task_id, setting.grid_n, setting.edge_samples
        )

    def _build(self, case_id, bank_id, task_id, grid, samples) -> ExpectedGraph:
        task = self._tasks[bank_id, task_id]
        case = self._geometry(case_id)
        arms = len(case.arms)
        q = np.asarray([task.q_start, task.q_goal], dtype=np.float64)
        labels = np.ones((arms, 1))
        endpoints = np.ones((arms, 2))
        arrays = {
            "q": q,
            "directed_edges": np.asarray([[0, 1]], dtype=np.int64),
            "node_valid": np.ones(2, dtype=np.bool_),
            "b_nodes": np.ones(2, dtype=np.bool_),
            "b_edges": np.ones(1, dtype=np.bool_),
            "axial_edges": np.zeros(1, dtype=np.bool_),
            "endpoints": np.asarray([0, 1], dtype=np.int64),
            "travel": np.full((arms, 1), math.dist(task.q_start, task.q_goal)),
            "nominal": labels.copy(),
            "lower": labels.copy(),
            "upper": labels.copy(),
            "node_nominal": endpoints.copy(),
            "node_lower": endpoints.copy(),
            "node_upper": endpoints.copy(),
            "edge_bound_status": np.full(
                (arms, 1), EdgeBoundStatus.CERTIFIED, dtype=np.uint8
            ),
        }
        identity = graph_identity(
            case, arrays, bank_id=bank_id, task=task, grid_n=grid, edge_samples=samples
        )
        return ExpectedGraph(identity, arrays, case.arms)


def synthetic_record(
    protocol: PlanarProtocol, attempt: Attempt, graphs: SyntheticGraphs
) -> tuple[Attempt, dict[str, Any]]:
    key, setting = attempt.key, attempt.setting
    task = frozen_task_operands(protocol, key)
    start, goal = task["q_start"], task["q_goal"]
    path = {"nodes": [0, 1], "q_vertices": [start, goal], "edge_indices": [0]}
    graph = graphs(key, setting)
    common = {
        "arm_id": key.arm_id,
        "domain": key.domain_id,
        "evaluated_edge_samples": setting.edge_samples,
    }
    endpoint_limited = None
    if key.timed:
        model = protocol.config["p04_losses"]
        ticks = setting.timed_ticks
        assert ticks is not None
        dt = (
            model["timed_sensitivity"]["duration_factor"]
            * math.dist(start, goal)
            / (model["q_feed"] * ticks)
        )
        step = {
            "source": 0,
            "target": 1,
            "depart_tick": 0,
            "arrival_tick": ticks,
            "edge_index": 0,
        }
        evaluation, travel = timed_route_operands(protocol, graph, key, [step], dt)
        components = [
            float(getattr(evaluation, field)[0])
            for field in ("copper", "drag", "shaft_work", "external_work")
        ]
        copper, drag, shaft, external = components
        value = float(evaluation.total[0])
        row = common | {
            "policy": "with_waits" if key.objective == "timed_loss" else "no_waits",
            "ticks": ticks,
            "duration": ticks * dt,
            "tick_duration": dt,
            "move_ticks": ticks,
            "wait_ticks": 0,
            "loss": value,
            "optimistic_loss": value,
            "move_time": ticks * dt,
            "wait_time": 0.0,
            "copper": copper,
            "drag": drag,
            "shaft_work": shaft,
            "external_work": external,
            "power_residual": shaft - external - drag,
            "actuator_travel": travel,
            "status": "success",
            "reachability": {
                "reason": "certified_optimum",
                "certified_exact_horizon": True,
                "optimistic_exact_horizon": True,
            },
            "q_vertices": [start, goal],
            "steps": [
                step
                | {
                    "loss": value,
                    "power_terms": components,
                    "rate_upper": evaluation.rate_upper[0].tolist(),
                    "effort_upper": evaluation.effort_upper[0].tolist(),
                }
            ],
        }
    elif key.objective == "loss":
        optimum, _, _ = fixed_feed_replay(protocol, graph, key)
        assert optimum["status"] == "success"
        value = optimum["loss_route"]["loss"]
        row = common | {
            "objective": "loss",
            "status": "success",
            "value": value,
            "route_witness": optimum["loss_route"],
            "duration": optimum["loss_route"]["duration"],
            "optimistic_loss": optimum["optimistic_loss"],
            "edge_status_counts": optimum["edge_status_counts"],
        }
    else:
        fields = sampled_route_fields(graph, key.arm_id, [0, 1], [0])
        value = fields["capacity" if key.objective == "load" else "travel"]
        if key.objective == "load":
            endpoint_limited = fields["endpoint_limit"]["sampled_endpoint_limited"]
        row = common | {
            "objective": key.objective,
            "status": "success",
            "value": value,
            "route_witness": path,
            **fields,
        }
    scored = replace(attempt, value=value, endpoint_limited=endpoint_limited)
    return scored, execution_operand(key, row=row, graph=graph.identity, task=task)
