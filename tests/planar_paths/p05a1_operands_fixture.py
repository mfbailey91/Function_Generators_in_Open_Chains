"""Coherent software-only witnesses assembled from the frozen task roster."""

from __future__ import annotations

import math
from typing import Any

from inequality_mechanisms.experiments.planar_paths.acceptance import Attempt
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    execution_operand,
    frozen_task_operands,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol


def synthetic_execution(protocol: PlanarProtocol, attempt: Attempt) -> dict[str, Any]:
    key, setting = attempt.key, attempt.setting
    task = frozen_task_operands(protocol, key)
    start, goal = task["q_start"], task["q_goal"]
    path = {"nodes": [0, 1], "q_vertices": [start, goal], "edge_indices": [0]}
    graph = {
        "grid_n": setting.grid_n,
        "edge_samples": setting.edge_samples,
        "node_count": 2,
        "edge_count": 1,
        "start": 0,
        "goal": 1,
        "sha256": "1" * 64,
    }
    common = {
        "arm_id": key.arm_id,
        "domain": key.domain_id,
        "evaluated_edge_samples": setting.edge_samples,
    }
    if key.timed:
        model = protocol.config["p04_losses"]
        duration = (
            model["timed_sensitivity"]["duration_factor"]
            * math.dist(start, goal)
            / model["q_feed"]
        )
        ticks = setting.timed_ticks
        assert ticks is not None
        value = attempt.value
        assert value is not None
        row = common | {
            "policy": "with_waits" if key.objective == "timed_loss" else "no_waits",
            "ticks": ticks,
            "duration": duration,
            "tick_duration": duration / ticks,
            "move_ticks": ticks,
            "wait_ticks": 0,
            "loss": value,
            "optimistic_loss": value,
            "move_time": duration,
            "wait_time": 0.0,
            "copper": value,
            "drag": 0.0,
            "shaft_work": 0.0,
            "external_work": 0.0,
            "power_residual": 0.0,
            "status": "success",
            "reachability": {
                "reason": "certified_optimum",
                "certified_exact_horizon": True,
                "optimistic_exact_horizon": True,
            },
            "q_vertices": [start, goal],
            "steps": [
                {
                    "source": 0,
                    "target": 1,
                    "depart_tick": 0,
                    "arrival_tick": ticks,
                    "edge_index": 0,
                    "loss": value,
                    "power_terms": [value, 0.0, 0.0, 0.0],
                    "rate_upper": [0.0, 0.0],
                    "effort_upper": [0.0, 0.0],
                }
            ],
        }
    else:
        row = common | {
            "objective": key.objective,
            "status": attempt.status,
            "value": attempt.value,
            "route_witness": path,
        }
        if key.objective == "loss":
            row["route_witness"] = path | {
                "path": path["nodes"],
                "loss": attempt.value if attempt.value is not None else 1.0,
            }
            row["optimistic_loss"] = attempt.value if attempt.value is not None else 0.0
            if attempt.status == "certified_incumbent":
                row["status"] = "unresolved_optimum"
                row["value"] = 1.0
    return execution_operand(key, row=row, graph=graph, task=task)
