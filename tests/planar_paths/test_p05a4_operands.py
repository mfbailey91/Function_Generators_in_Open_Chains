"""F3. Independently verify auxiliary routes and native timing work."""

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


@pytest.fixture(scope="module", params=["generation", "independent_replay"])
def reader(graphs, request):
    phase = request.param
    cache = ExpectedGraphCache(REPO, graphs.protocol)

    def read(stated, witness):
        execution = execution_for_row(graphs.reference, witness, stated.key)
        execution["witness_sha256"] = digest_operands(execution["witness"])
        raw = bound_raw_attempt(
            stated, execution=execution, binding_sha256="a" * 64, phase=phase
        )
        return _read_attempt(
            json.loads(canonical_bytes(raw)),
            protocol=graphs.protocol,
            bound_sha256="a" * 64,
            phase=phase,
            resolve_graph=cache,
        )

    return read


def _sample(graphs, observations, timed):
    row = next(
        r
        for r in graphs.reference["timed_results" if timed else "route_results"]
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
    return stated, deepcopy(row)


def test_independent_comparisons(graphs, observations, reader):
    stated, row = _sample(graphs, observations, timed=False)
    assert row["direct_output_linear"]["loss"] < row["value"]
    assert row["matched_feasible_controls"]["load"]["loss"] > 0
    assert reader(stated, row) == stated
    for path, changed in (
        (("direct_output_linear", "loss"), 10.0),
        (("direct_output_linear", "duration"), 0.0),
        (("direct_output_linear", "status"), "unresolved_limit"),
        (("matched_feasible_controls", "load", "loss"), 0.0),
        (("matched_feasible_controls", "travel", "edge_indices"), []),
        (("matched_feasible_controls", "load", "minimum_capacity"), 0.0),
        (("matched_feasible_controls",), {}),
        (("direct_output_linear",), None),
    ):
        bad = deepcopy(row)
        field = bad
        for name in path[:-1]:
            field = field[name]
        field[path[-1]] = changed
        with pytest.raises(ValueError, match="direct|matched"):
            reader(stated, bad)
    for key in ("direct_output_linear", "matched_feasible_controls"):
        bad = deepcopy(row)
        del bad[key]
        with pytest.raises(ValueError, match="direct|matched"):
            reader(stated, bad)


def test_two_phase_work_fields(graphs, observations, reader):
    stated, row = _sample(graphs, observations, timed=True)
    assert row["attempted_relaxations"] > 0
    assert reader(stated, row) == stated
    for name in ("move_arcs", "wait_arcs", "layer_states", "attempted_relaxations"):
        original = (
            row if name == "attempted_relaxations" else row["declared_one_pass_work"]
        )
        for value in (-1, True, 0.5, None, 0, float(original[name]), 2**60):
            bad = deepcopy(row)
            target = (
                bad
                if name == "attempted_relaxations"
                else bad["declared_one_pass_work"]
            )
            target[name] = value
            with pytest.raises(ValueError, match="work|relaxation"):
                reader(stated, bad)
    for name in ("declared_one_pass_work", "attempted_relaxations"):
        bad = deepcopy(row)
        del bad[name]
        with pytest.raises(ValueError, match="work|relaxation"):
            reader(stated, bad)
    row["declared_one_pass_work"]["unexpected"] = 0
    with pytest.raises(ValueError, match="work"):
        reader(stated, row)


@pytest.mark.parametrize(
    ("field", "value"),
    [("control", None), ("attempted_relaxations", -1), ("declared_one_pass_work", {})],
)
def test_native_work_fields_are_consistent(graphs, field, value):
    observation = deepcopy(graphs.reference)
    row = observation["timed_results"][0]
    assert row["attempted_relaxations"] == 6530
    assert row["declared_one_pass_work"] == {
        "layer_states": 867,
        "move_arcs": 13056,
        "wait_arcs": 816,
    }
    if field == "control":
        assert len(graphs.bind(observation)) == 30
        return
    row[field] = value
    with pytest.raises(ValueError, match="work|relaxation"):
        graphs.bind(observation)
