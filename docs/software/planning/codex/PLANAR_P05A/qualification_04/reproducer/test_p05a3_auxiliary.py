"""Check native controls and work records at the serialized P05A boundary."""

import json
from copy import deepcopy

import pytest
from test_p05a2_graph import REPO
from test_p05a2_graph import graphs as graphs

from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    _read_attempt,
    bound_raw_attempt,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes,
    digest_operands,
)


@pytest.fixture(scope="module")
def observations(graphs):
    return graphs.bind(graphs.reference)


@pytest.mark.parametrize(
    "mutation",
    ["control_loss", "control_time", "direct", "matched", "work", "relaxations"],
)
def test_auxiliary_fields_on_native_fixture(graphs, observations, mutation):
    timed = mutation in {"control_time", "work", "relaxations"}
    observation = graphs.reference
    row = next(
        r
        for r in observation["timed_results" if timed else "route_results"]
        if (r.get("objective") == "loss" or r.get("policy") == "with_waits")
        and r["arm_id"] == "fourbar"
        and r["domain"] == "historical_b"
    )
    stated = next(
        a
        for a in observations
        if a.key.objective == ("timed_loss" if timed else "loss")
        and a.key.arm_id == "fourbar"
        and a.key.domain_id == "historical_b"
    )
    base = execution_for_row(observation, row, stated.key)
    if mutation == "control_loss":
        print(
            "Original fixed, direct and matched load losses",
            row["value"],
            row["direct_output_linear"]["loss"],
            row["matched_feasible_controls"]["load"]["loss"],
        )
    accepted = []
    for phase in ("generation", "independent_replay"):
        execution = deepcopy(base)
        r = execution["witness"]
        if mutation == "direct":
            assert r["direct_output_linear"]["loss"] < r["value"]
            r["direct_output_linear"]["loss"] = 10.0
        elif mutation == "matched":
            assert r["matched_feasible_controls"]["load"]["loss"] > 0
            r["matched_feasible_controls"]["load"]["loss"] = 0.0
        elif mutation == "work":
            r["declared_one_pass_work"]["move_arcs"] = -1
        elif mutation == "relaxations":
            assert r["attempted_relaxations"] > 0
            r["attempted_relaxations"] = -1
        execution["witness_sha256"] = digest_operands(r)
        raw = bound_raw_attempt(
            stated, execution=execution, binding_sha256="a" * 64, phase=phase
        )

        def receive():
            return _read_attempt(
                json.loads(canonical_bytes(raw)),
                protocol=graphs.protocol,
                bound_sha256="a" * 64,
                phase=phase,
                resolve_graph=ExpectedGraphCache(REPO, graphs.protocol),
            )

        if mutation.startswith("control"):
            assert receive() == stated
        else:
            try:
                receive()
            except ValueError:
                continue
            accepted.append(phase)
    assert not accepted, (mutation, accepted)
