"""Versioned, read-only P05A visualization operands from the P03/P04 smoke."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path
from statistics import median
from typing import Any

import numpy as np

from inequality_mechanisms.audits.planar_study_package import (
    require,
    verify_study_package,
)
from inequality_mechanisms.experiments.planar_paths.load_study import (
    LOAD_RUN_ID,
    load_shards,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    LOSS_RUN_ID,
    loss_shards,
)
from inequality_mechanisms.experiments.planar_paths.mounted_batch import lift_mounted_q
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.review_study import (
    _paired_smoke,
    _select_traces,
)
from inequality_mechanisms.experiments.planar_paths.travel_metrics import _q_geometry
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R


def _vertices(
    q: Any,
    times: Any,
    task: Mapping[str, Any],
    arm: AtlasArm,
) -> list[dict[str, Any]]:
    points = np.asarray(q, dtype=float)
    require(
        np.array_equal(points[[0, -1]], [task["q_start"], task["q_goal"]]),
        "P05A exact mounted Q endpoints differ",
    )
    robot = arm.robot.kinematic_model
    assert isinstance(robot, Planar2R)
    x, _ = _q_geometry(robot, points)
    require(
        np.allclose(x[[0, -1]], [task["x_start"], task["x_goal"]], rtol=0, atol=2e-9),
        "P05A Cartesian endpoint differs",
    )
    lift = lift_mounted_q(arm.branch, points)
    require(np.all(lift.valid), "P05A route cannot be lifted at vertices")
    return [
        {"t": float(t), "u": u.tolist(), "q": qv.tolist(), "x": xv.tolist()}
        for t, u, qv, xv in zip(times, lift.u, points, x, strict=True)
    ]


def _timed_vertices(
    outcome: Mapping[str, Any],
    graph: Any,
    task: Mapping[str, Any],
    arm: AtlasArm,
) -> list[dict[str, Any]]:
    steps = outcome["steps"]
    if not steps:
        return []
    require(steps[0]["depart_tick"] == 0, "P05A timed replay starts late")
    ids = [steps[0]["source"]]
    ticks = [0]
    for step in steps:
        wait = step["edge_index"] is None
        require(
            step["source"] == ids[-1]
            and step["depart_tick"] == ticks[-1] < step["arrival_tick"]
            and wait == (step["source"] == step["target"]),
            "P05A timed vertices lost route continuity or a wait",
        )
        ids.append(step["target"])
        ticks.append(step["arrival_tick"])
    require(ticks[-1] == outcome["horizon_ticks"], "P05A timed route misses deadline")
    return _vertices(
        graph[ids], np.asarray(ticks) * outcome["tick_duration"], task, arm
    )


def p05a_smoke_view_data(repo: Path) -> dict[str, Any]:
    """Authenticate predecessor archives and reconstruct exact plotted vertices."""
    protocol = load_planar_protocol(repo)
    p03, _, p03_check = verify_study_package(repo, LOAD_RUN_ID, load_shards(protocol))
    p04, _, p04_check = verify_study_package(repo, LOSS_RUN_ID, loss_shards(protocol))
    require(
        p03_check["package_status"] == p04_check["package_status"] == "completed",
        "P05A smoke viewer requires complete predecessors",
    )
    paired, blocks = _paired_smoke(protocol, p03, p04)
    examples = _select_traces(paired, blocks)
    l1, l2 = protocol.config["robot"]["links"]
    case_map = {
        case.case.case_id: arms_for_realized(case, L1=l1, L2=l2)
        for case in realize_mounted_cases(load_frozen_v3_6d_registry(repo_root=repo))
        if case.case.case_id in protocol.config["matrix"]["scopes"]["smoke"]["case_ids"]
    }
    tasks = {
        (bank["bank_id"], item["task_id"]): item
        for bank in protocol.task_bank["banks"]
        for item in bank["tasks"]
    }
    direct = []
    for (case, bank, task), body in sorted(blocks.items()):
        for row in body["rows"]:
            if row["domain"] == "historical_b" and row["scenario"] == "nominal":
                control = row["direct_output_linear"]
                route = row["loss_route"]
                direct.append(
                    {
                        "case": case,
                        "bank": bank,
                        "task": task,
                        "arm": row["arm_id"],
                        "direct": control,
                        "graph_status": row["status"],
                        "graph_loss": route["loss"] if route else None,
                        "graph_duration": route["duration"] if route else None,
                    }
                )
    certified = [
        (r["graph_loss"] - r["direct"]["loss"]) / r["graph_loss"]
        for r in direct
        if r["direct"]["status"] == "certified_feasible"
        and r["graph_loss"] is not None
        and r["graph_loss"] > 0
    ]
    for example in examples:
        if "traces" not in example:
            continue
        case, bank, task = [example[key] for key in ("case_id", "bank", "task_id")]
        path = p03 / load_shards(protocol)[f"{case}/{bank}/{task}/graph"]
        with np.load(path, allow_pickle=False) as data:
            q = data["q"]
        rows = {
            row["arm_id"]: row
            for row in blocks[case, bank, task]["rows"]
            if row["domain"] == "full_paired" and row["scenario"] == "nominal"
        }
        for trace in example["traces"]:
            arm = case_map[case][trace["arm"]]
            row = rows[trace["arm"]]
            route = row["loss_route"]
            trace["vertices"] = []
            if route:
                qv = route["q_vertices"]
                increments = np.linalg.norm(np.diff(qv, axis=0), axis=1) / row["q_feed"]
                clock = np.r_[0.0, np.cumsum(increments)]
                require(
                    math.isclose(clock[-1], route["duration"], abs_tol=1e-12),
                    "P05A plotted fixed-feed duration differs",
                )
                trace["vertices"] = _vertices(qv, clock, tasks[bank, task], arm)
            trace["timed"] = {
                name: {
                    "status": outcome["status"],
                    "wait_ticks": outcome["wait_ticks"],
                    "vertices": _timed_vertices(outcome, q, tasks[bank, task], arm),
                }
                for name, outcome in row["timed"].items()
            }
    return {
        "schema_version": "planar.paths.p05a.smoke_view.v1",
        "p03_manifest_sha256": p03_check["manifest_sha256"],
        "p04_manifest_sha256": p04_check["manifest_sha256"],
        "label": "P05A candidate readout of frozen P03/P04 smoke",
        "examples": examples,
        "direct_fixed_feed": direct,
        "direct_certified": len(certified),
        "direct_certified_lower": sum(x > 0 for x in certified),
        "direct_unresolved": sum(
            r["direct"]["status"].startswith("unresolved") for r in direct
        ),
        "direct_median_relative_reduction": median(certified) if certified else None,
    }
