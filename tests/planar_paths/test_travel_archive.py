from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.travel_archive import (
    EDGE_SAMPLES,
    TravelArchiveError,
    _fk,
    _member,
    _route,
    _samples,
    _selected,
)
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.integrated_transport import (
    RECORD_SCHEMA,
    IntegratedTaskShard,
)


def _trace() -> tuple[
    np.ndarray[tuple[int, ...], np.dtype[np.float64]],
    dict[str, Any],
    IntegratedMotionTask,
]:
    q = np.linspace((0.1, 0.2), (0.3, 0.4), EDGE_SAMPLES)
    x = _fk(q, (1.0, 1.0))
    remaining = np.stack((q, q, x), axis=1)
    objective = math.dist(q[0], q[-1])
    result = {
        "status": "success",
        "objective_cost": objective,
        "trajectory": {
            "path_length_u": objective,
            "path_length_q": objective,
            "path_length_x": np.linalg.norm(np.diff(x, axis=0), axis=1).sum(),
        },
    }
    task = IntegratedMotionTask(
        task_id="fixture",
        q_start=(0.1, 0.2),
        q_goal=(0.3, 0.4),
        x_start=(float(x[0, 0]), float(x[0, 1])),
        x_goal=(float(x[-1, 0]), float(x[-1, 1])),
        direction=(0.0, 1.0),
        length_scale=1.0,
        path_id="fixture",
        domain=CommonQDomain((-1.0, -1.0), (1.0, 1.0)),
    )
    return remaining, result, task


def test_direct_archive_validates_ordered_curve_and_lengths() -> None:
    samples, result, task = _trace()
    replay = _route(samples, result, task, (1.0, 1.0), "output_linear", None)
    assert replay.status == "success"
    assert replay.lengths is not None and set(replay.lengths) == {"u", "q", "x"}
    assert replay.vertices_q is not None
    np.testing.assert_array_equal(replay.vertices_q, samples[[0, -1], 1])
    # Endpoints remain exact; altered middle points must not be accepted.
    samples[8, 1, 0] += 0.001
    with pytest.raises(TravelArchiveError, match="interpolation"):
        _route(samples, result, task, (1.0, 1.0), "output_linear", None)


def test_claim_with_missing_curve_is_retained_but_has_no_geometry() -> None:
    samples, result, task = _trace()
    replay = _route(samples[:0], result, task, (1.0, 1.0), "output_linear", None)
    assert replay.status == "missing_provenance"
    assert replay.native_status == "success"
    assert replay.u is replay.q is replay.x is replay.vertices_q is None
    assert replay.lengths is replay.objective_cost is None


def test_native_query_edge_requires_exact_retained_attachment() -> None:
    samples, result, task = _trace()
    result.update(
        {
            "grid_n": 129,
            "edge_n_samples": EDGE_SAMPLES,
            "path_node_ids": [16641, 16642],
            "shared_attachments": [[16642, 16641]],
            "reached_q": task.q_goal,
            "q_goal_residual": 0.0,
        }
    )
    with pytest.raises(TravelArchiveError, match="lacks an archived attachment"):
        _route(samples, result, task, (1.0, 1.0), "dijkstra", "trial")
    result["shared_attachments"] = [[16641, 16642]]
    native = _route(samples, result, task, (1.0, 1.0), "dijkstra", "trial")
    assert native.attachments == ((16641, 16642),)


def test_sample_frame_rejects_foreign_trial_and_reordered_index() -> None:
    row = {
        "record_kind": "planning_sample",
        "stream_schema": RECORD_SCHEMA,
        "payload": {"index": 0, "u": [0, 1], "q": [0, 1], "x": [0, 1]},
        "trial_id": "a",
    }
    for alteration in ({"trial_id": "b"}, {"payload": {**row["payload"], "index": 1}}):
        encoded = json.dumps(row | alteration).encode()
        with pytest.raises(TravelArchiveError, match="reordered trace sample"):
            _samples(iter([encoded]), 1, "planning_sample", "trial_id", "a")


def test_absence_and_present_hash_violation_are_distinct(tmp_path: Path) -> None:
    path = tmp_path / "shard.gz"
    entry = {"byte_count": 4, "sha256": "0" * 64}
    assert not _member(path, entry)
    path.write_bytes(b"junk")
    with pytest.raises(TravelArchiveError, match="digest or size"):
        _member(path, entry)
    alias = tmp_path / "alias.gz"
    alias.symlink_to(path)
    with pytest.raises(TravelArchiveError, match="aliased"):
        _member(alias, entry)


def test_shard_selector_is_exact_and_canonical() -> None:
    shards = tuple(
        IntegratedTaskShard("case", "bank", index, ("task",)) for index in range(2)
    )
    first, second = shards
    assert _selected(shards, [second.shard_id, first.shard_id]) == shards
    with pytest.raises(TravelArchiveError, match="distinct canonical"):
        _selected(shards, [first.shard_id, first.shard_id])
    with pytest.raises(TravelArchiveError, match="distinct canonical"):
        _selected(shards, ["not_declared"])
