"""Guard the identity and retention of a real fixed-feed incumbent."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace

import pytest
from test_p05a2_graph import CASE_095, REPO, NativeGraphs
from test_p05a2_graph import graphs as graphs

from inequality_mechanisms.experiments.planar_paths.acceptance import AttemptKey
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    _read_attempt,
    bound_raw_attempt,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_operands import canonical_bytes


def test_fixed_feed_optimality_unknown_still_requires_certified_incumbent(
    graphs: NativeGraphs,
) -> None:
    key = AttemptKey(
        CASE_095, "neutral", "neutral_001", "fourbar", "full_paired", "loss"
    )
    observation = run_calibration_probe(
        REPO,
        graphs.protocol,
        key.case_id,
        key.bank_id,
        key.task_id,
        grid_n=5,
        edge_n=4,
        ticks=16,
        emit=lambda _: None,
    )
    incumbent = next(
        attempt for attempt in graphs.bind(observation) if attempt.key == key
    )
    assert incumbent.status == "certified_incumbent"
    assert incumbent.feasible and incumbent.value is None
    correct = next(
        row
        for row in observation["route_results"]
        if (row["arm_id"], row["domain"], row["objective"])
        == (key.arm_id, key.domain_id, key.objective)
    )
    assert correct["optimistic_loss"] == pytest.approx(0.07970172270762615)
    assert correct["value"] == pytest.approx(0.26325828833789444)
    erased = deepcopy(correct)
    erased.update(route_witness=None, duration=None, value=None)
    contradicted = replace(
        incumbent, status="unresolved_optimum", feasible=None, reason=None
    )
    resolve_graph = ExpectedGraphCache(REPO, graphs.protocol)
    for phase in ("generation", "independent_replay"):
        for attempt, witness in ((incumbent, correct), (contradicted, erased)):
            raw = bound_raw_attempt(
                attempt,
                execution=execution_for_row(observation, witness, key),
                binding_sha256="1" * 64,
                phase=phase,
            )
            raw = json.loads(canonical_bytes(raw))
            if witness is correct:
                resolved = _read_attempt(
                    raw,
                    protocol=graphs.protocol,
                    bound_sha256="1" * 64,
                    phase=phase,
                    resolve_graph=resolve_graph,
                )
                assert resolved == incumbent
            else:
                with pytest.raises(ValueError, match="fixed-feed.*(incumbent|witness)"):
                    _read_attempt(
                        raw,
                        protocol=graphs.protocol,
                        bound_sha256="1" * 64,
                        phase=phase,
                        resolve_graph=resolve_graph,
                    )
