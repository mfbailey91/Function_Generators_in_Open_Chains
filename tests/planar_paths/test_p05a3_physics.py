"""P05A.3 physical work and exact route-schema controls."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from dataclasses import replace

import pytest
from test_p05a2_graph import REPO
from test_p05a2_graph import graphs as graphs

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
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
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes,
    digest_operands,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)

_BINDING = "3" * 64


@pytest.fixture(scope="module")
def small_protocol():
    protocol = load_p05a_protocol(REPO)
    config = deepcopy(protocol.config)
    config["numerics"].update(
        grid_ladder=[5, 9, 17],
        edge_samples_ladder=[2, 4, 8],
        timed_ticks_ladder=[8, 16, 32],
        calibration_reference={"grid_n": 5, "edge_samples": 4, "timed_ticks": 16},
    )
    return replace(protocol, config=config)


def _native_key(observation, row):
    objective = row.get("objective")
    if objective is None:
        objective = (
            "timed_loss" if row["policy"] == "with_waits" else "timed_loss_no_wait"
        )
    return AttemptKey(
        observation["case_id"],
        observation["bank_id"],
        observation["task_id"],
        row["arm_id"],
        row["domain"],
        objective,
    )


def _round_trip(protocol, resolver, attempt, execution):
    row = bound_raw_attempt(
        attempt,
        execution=execution,
        binding_sha256=_BINDING,
        phase="independent_replay",
    )
    return _read_attempt(
        json.loads(canonical_bytes(row)),
        protocol=protocol,
        bound_sha256=_BINDING,
        phase="independent_replay",
        resolve_graph=resolver,
    )


@pytest.mark.parametrize("span", ["095", "145", "175"])
@pytest.mark.parametrize("task", ["application_000", "application_001"])
@pytest.mark.parametrize("samples", [4, 8])
def test_application_work_round_trips_on_native_small_graph(
    small_protocol, span, task, samples
):
    case = f"span_j1_{span}_j2_{span}"
    observation = run_calibration_probe(
        REPO,
        small_protocol,
        case,
        "application",
        task,
        grid_n=5,
        edge_n=samples,
        ticks=16,
        emit=lambda _: None,
    )
    recorded = {
        _native_key(observation, row): row
        for row in (*observation["route_results"], *observation["timed_results"])
    }
    assert len(recorded) == 30
    bound = tuple(
        bind_batch_attempts(
            CalibrationBatch(case, 5, samples, 16, True, True),
            [observation],
            frozen_input_digests(small_protocol),
            protocol=small_protocol,
            resolve_graph=ExpectedGraphCache(REPO, small_protocol),
        )
    )
    assert len(bound) == len(recorded)
    independent = ExpectedGraphCache(REPO, small_protocol)
    for attempt in bound:
        row = recorded[attempt.key]
        if (span, task, samples) == ("145", "application_000", 4) and (
            attempt.key.arm_id,
            attempt.key.domain_id,
            attempt.key.objective,
        ) == ("fourbar", "historical_b", "timed_loss"):
            assert attempt.status == "certified_incumbent" and attempt.value is None
            assert row["loss"] == pytest.approx(0.6580081502688258)
            assert row["optimistic_loss"] == pytest.approx(0.567768462428502)
        execution = execution_for_row(observation, row, attempt.key)
        assert _round_trip(small_protocol, independent, attempt, execution) == attempt
        if row["status"] == "success":
            assert attempt.status == "success"
        elif row["status"] in {"unresolved", "unresolved_optimum"}:
            assert attempt.value is None
            if row["loss" if attempt.key.timed else "value"] is not None:
                assert attempt.status == "certified_incumbent"
    witnessed_steps = [s for row in observation["timed_results"] for s in row["steps"]]
    assert witnessed_steps


@pytest.fixture(scope="module")
def native_reference(graphs):
    observation = graphs.reference
    bound = {attempt.key: attempt for attempt in graphs.bind(observation)}
    return graphs.protocol, observation, bound


@pytest.mark.parametrize("objective", ["loss", "travel", "load"])
@pytest.mark.parametrize("conflict", [False, True])
def test_route_witness_has_one_objective_specific_node_field(
    native_reference, objective, conflict
):
    protocol, observation, bound = native_reference
    row = next(
        item
        for item in observation["route_results"]
        if item["objective"] == objective and item["route_witness"] is not None
    )
    key = _native_key(observation, row)
    expected = "path" if objective == "loss" else "nodes"
    alias = "nodes" if expected == "path" else "path"
    assert expected in row["route_witness"] and alias not in row["route_witness"]
    resolver = ExpectedGraphCache(REPO, protocol)
    good = execution_for_row(observation, row, key)
    assert _round_trip(protocol, resolver, bound[key], good) == bound[key]

    bad = deepcopy(row)
    witness = bad["route_witness"]
    witness[alias] = witness[expected]
    if conflict:
        witness[expected] = [1234567, 7654321]
    execution = execution_for_row(observation, bad, key)
    with pytest.raises(ValueError, match="objective-specific route field"):
        _round_trip(protocol, resolver, bound[key], execution)


def test_work_residual_is_recomputed_even_with_a_valid_digest(native_reference):
    protocol, observation, bound = native_reference
    row = next(
        item
        for item in observation["timed_results"]
        if item["status"] == "success" and abs(item["power_residual"]) < 1e-13
    )
    key = _native_key(observation, row)
    resolver = ExpectedGraphCache(REPO, protocol)
    good = execution_for_row(observation, row, key)
    assert _round_trip(protocol, resolver, bound[key], good) == bound[key]

    bad = deepcopy(good)
    reported = bad["witness"]["power_residual"]
    changed = math.nextafter(reported, math.inf)
    assert reported != changed
    bad["witness"]["power_residual"] = changed
    bad["witness_sha256"] = digest_operands(bad["witness"])
    with pytest.raises(ValueError, match="timed power_residual"):
        _round_trip(protocol, resolver, bound[key], bad)


@pytest.mark.parametrize(
    ("drag", "external", "difference", "balanced"),
    [
        (0.0, 0.0, 2e-9, True),
        (0.0, 0.0, math.nextafter(2e-9, math.inf), False),
        (0.25, -1.25, 2.95e-9, True),
        (0.25, -1.25, 3.05e-9, False),
    ],
)
def test_signed_work_uses_frozen_absolute_plus_relative_criterion(
    drag, external, difference, balanced
):
    from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
        _verify_signed_step_balance,
    )

    shaft = (external + drag) + difference
    if balanced:
        _verify_signed_step_balance(drag, shaft, external)
    else:
        with pytest.raises(ValueError, match="signed step work balance"):
            _verify_signed_step_balance(drag, shaft, external)
