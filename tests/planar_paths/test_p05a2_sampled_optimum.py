"""A byte-consistent path with a directed detour must not certify an optimum."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace

import numpy as np
import pytest
from test_p05a2_graph import REPO, NativeGraphs
from test_p05a2_graph import graphs as graphs

from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    _read_attempt,
    bound_raw_attempt,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraphCache,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes,
)
from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
    sampled_route_fields,
)


@pytest.mark.parametrize("objective", ["travel", "load"])
def test_coherent_nonoptimal_directed_detour_is_rejected(
    graphs: NativeGraphs, objective: str
) -> None:
    observation = graphs.reference
    optimum = next(
        row
        for row in graphs.bind(observation)
        if row.key.objective == objective
        and row.key.arm_id == "fourbar"
        and row.key.domain_id == "historical_b"
    )
    assert optimum.status == "success"
    witness = next(
        row
        for row in observation["route_results"]
        if row["arm_id"] == optimum.key.arm_id
        and row["domain"] == optimum.key.domain_id
        and row["objective"] == objective
    )
    resolve_graph = ExpectedGraphCache(REPO, graphs.protocol)
    graph = resolve_graph(optimum.key, optimum.setting)

    def check(attempt, row):
        raw = bound_raw_attempt(
            attempt,
            execution=execution_for_row(observation, row, attempt.key),
            binding_sha256="0" * 64,
            phase="generation",
        )
        return _read_attempt(
            json.loads(canonical_bytes(raw)),
            protocol=graphs.protocol,
            bound_sha256="0" * 64,
            phase="generation",
            resolve_graph=resolve_graph,
        )

    assert check(optimum, witness) == optimum

    route = witness["route_witness"]
    nodes, edges = route["nodes"], route["edge_indices"]
    start, second = nodes[:2]
    arrays = graph.arrays
    reverse = np.flatnonzero(
        (arrays["directed_edges"] == (second, start)).all(axis=1) & arrays["b_edges"]
    )
    assert len(reverse) == 1
    detour_nodes = [start, second, *nodes]
    detour_edges = [edges[0], int(reverse[0]), *edges]
    measurements = sampled_route_fields(
        graph, optimum.key.arm_id, detour_nodes, detour_edges
    )
    assert measurements["travel"] > witness["travel"]
    changed = deepcopy(witness)
    changed.update(measurements)
    changed["route_witness"] = {
        "interpolation": route["interpolation"],
        "nodes": detour_nodes,
        "edge_indices": detour_edges,
        "q_vertices": arrays["q"][detour_nodes].tolist(),
    }
    score = "travel" if objective == "travel" else "capacity"
    changed["value"] = measurements[score]
    with pytest.raises(ValueError, match="optimum"):
        check(replace(optimum, value=changed["value"]), changed)
