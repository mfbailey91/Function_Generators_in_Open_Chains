"""Isolated P05A.2 controls for held loads and the streaming adapter."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import Any

import numpy as np
import pytest
from test_p05a1_stationary import _fixture

from inequality_mechanisms.experiments.planar_paths import loss_study
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    evaluate_loss_task,
)
from inequality_mechanisms.search.widest import (
    DemandEdge,
    DemandGraph,
    solve_load_travel,
)


@pytest.mark.parametrize("successor", [False, True])
def test_near_axis_matched_control_uses_its_studys_sampled_policy(successor):
    _, arm, task, arrays, config = _fixture(0.25)
    length = 1e-13
    goal = (length, 0.0)
    task = replace(
        task,
        q_goal=goal,
        x_goal=(2 * math.cos(length), 2 * math.sin(length)),
        direction=(1.0, 0.0),
    )
    arrays["q"][1] = goal
    arrays["endpoints"][1] = 1
    arrays["travel"][:] = length
    raw_peak = 2 * math.sin(length)
    arrays["nominal"][:] = raw_peak
    arrays["node_nominal"][0] = (0.0, raw_peak)
    if not successor:
        config.pop("study_id")
    primary = solve_load_travel(
        DemandGraph(
            [0.0, raw_peak],
            [DemandEdge(0, 1, length, raw_peak)],
            sampled_direction_policy=successor,
        ),
        0,
        1,
    )
    rows = evaluate_loss_task(
        arrays,
        {arm.mechanism_id: arm},
        task,
        config,
        edge_n=4,
        ticks=None,
        sensitivities=False,
        timelines=False,
    )
    for row in rows:
        matched = row["matched_feasible_controls"]["load"]
        assert row["status"] == "success"
        assert matched["path"] == [0, 1]
        assert matched["minimum_capacity"] == primary.capacity
        assert row["loss_route"]["effort_upper"][0] > 0.0
        if successor:
            assert matched["capacity_status"] == "unbounded_ideal_direction"
        else:
            assert matched["minimum_capacity"] == pytest.approx(5e12)
            assert "capacity_status" not in matched


def test_streamed_wait_mask_matches_dense_in_both_domains(monkeypatch):
    _, arm, task, arrays, config = _fixture(0.25)
    goal = (0.1, 0.0)
    task = replace(task, q_goal=goal, x_goal=(2 * math.cos(0.1), 2 * math.sin(0.1)))
    arrays["q"] = np.array([(0.0, 0.0), (0.05, 0.0), goal, (0.3, 0.0)])
    arrays["directed_edges"] = np.array(
        [(0, 2), (2, 0), (0, 1), (1, 0), (1, 2), (2, 1)], dtype=np.int64
    )
    arrays["endpoints"] = np.array([0, 2], dtype=np.int64)
    arrays["travel"] = np.array([[0.1, 0.1, 0.05, 0.05, 0.05, 0.05]])
    arrays["nominal"] = np.full((1, 6), 2.0)
    arrays["node_nominal"] = np.full((1, 4), 2.0)
    arrays["b_nodes"] = np.array([True, False, True, True])
    arrays["b_edges"] = np.array([True, True, False, False, False, False])
    arrays["node_valid"] = np.array([True, True, True, False])

    solve = loss_study.solve_timed_path_streaming
    masked_holds = []

    def trace(*args: Any, **kwargs: Any):
        waits, unresolved = kwargs["wait_loss"], kwargs["wait_unresolved"]
        if waits is not None:
            masked_holds.append((np.isfinite(waits).tolist(), unresolved.tolist()))
        return solve(*args, **kwargs)

    monkeypatch.setattr(loss_study, "solve_timed_path_streaming", trace)
    options = dict(edge_n=4, ticks=8, sensitivities=False, timelines=False)
    dense = evaluate_loss_task(arrays, {arm.mechanism_id: arm}, task, config, **options)
    streamed = evaluate_loss_task(
        arrays,
        {arm.mechanism_id: arm},
        task,
        config,
        timing_engine=StreamedTiming(edge_block_size=1),
        **options,
    )
    assert masked_holds == [
        ([True, False, True, False], [False] * 4),
        ([True, True, True, False], [False] * 4),
    ]
    terms = (
        "status",
        "loss",
        "optimistic_loss",
        "steps",
        "ticks",
        "move_ticks",
        "wait_ticks",
        "duration",
        "copper",
        "drag",
        "actuator_travel",
    )
    for a, b in zip(dense, streamed, strict=True):
        assert a["domain"] == b["domain"]
        for policy in ("with_waits", "no_waits"):
            left, right = a["timed"][policy], b["timed"][policy]
            assert left["loss"] is not None
            assert {k: left[k] for k in terms} == {k: right[k] for k in terms}
