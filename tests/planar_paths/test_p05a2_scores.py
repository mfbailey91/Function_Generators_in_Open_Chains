"""Check each objective against the native route and safe binary64 load rule."""

from __future__ import annotations

import math
from copy import deepcopy
from fractions import Fraction

import pytest
from test_p05a2_graph import REPO
from test_p05a2_graph import graphs as graphs

from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    digest_operands,
    validate_execution_operand,
)
from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
    sampled_route_fields,
)
from inequality_mechanisms.search.widest import safe_request_load


@pytest.fixture(scope="module")
def native_primary(graphs):
    case = graphs.reference
    bound = graphs.bind(case)
    expected = ExpectedGraphCache(REPO, graphs.protocol)
    operands = {}
    for item in bound:
        if item.key.timed or item.key.arm_id != "identity_on_shared_q":
            continue
        if item.key.domain_id != "historical_b":
            continue
        row = next(
            row
            for row in case["route_results"]
            if row["arm_id"] == item.key.arm_id
            and row["domain"] == item.key.domain_id
            and row["objective"] == item.key.objective
        )
        operand = execution_for_row(case, row, item.key)
        graph = expected(item.key, item.setting)
        assert (
            validate_execution_operand(
                graphs.protocol, item, operand, expected_graph=graph
            )
            == item
        )
        operands[item.key.objective] = item, operand, graph
    return graphs.protocol, operands


@pytest.mark.parametrize(
    ("objective", "field", "bad_value", "error"),
    [
        ("travel", "value", 1234.5, "travel score"),
        ("load", "value", 1234.5, "load score"),
        ("loss", "effort_upper", [999, 999], "fixed-feed effort_upper"),
        ("loss", "rate_upper", [0.5, 0.5], "fixed-feed rate_upper"),
        ("loss", "duration", 123.0, "fixed-feed duration"),
        ("loss", "copper", 0.0, "fixed-feed copper"),
        ("loss", "drag", 0.0, "fixed-feed drag"),
        ("loss", "shaft_work", -999.0, "fixed-feed shaft_work"),
        ("loss", "external_work", 999.0, "fixed-feed external_work"),
        ("loss", "power_residual", 999.0, "fixed-feed power_residual"),
    ],
)
def test_native_route_objective_rejects_conflicting_measurement(
    native_primary, objective, field, bad_value, error
):
    protocol, operands = native_primary
    item, operand, expected = operands[objective]
    mutated = deepcopy(operand)
    row = mutated["witness"]
    destination = row["route_witness"] if objective == "loss" else row
    assert destination[field] != bad_value
    destination[field] = bad_value
    mutated["witness_sha256"] = digest_operands(row)
    with pytest.raises(ValueError, match=error):
        validate_execution_operand(protocol, item, mutated, expected_graph=expected)


@pytest.mark.parametrize(("demand", "rounds_up"), [(3.0, False), (10.0, True)])
def test_sampled_safe_request_is_greatest_exact_product(demand, rounds_up):
    ordinary = 1 / demand
    request = safe_request_load(demand)
    assert request is not None
    assert request == (math.nextafter(ordinary, 0) if rounds_up else ordinary)
    assert (Fraction(demand) * Fraction(ordinary) > 1) is rounds_up
    assert Fraction(demand) * Fraction(request) <= 1
    assert Fraction(demand) * Fraction(math.nextafter(request, math.inf)) > 1


def test_safe_request_rejects_one_ulp_forgery(native_primary):
    protocol, operands = native_primary
    item, operand, expected = operands["load"]
    mutated = deepcopy(operand)
    row = mutated["witness"]
    route = row["route_witness"]
    fields = sampled_route_fields(
        expected, item.key.arm_id, route["nodes"], route["edge_indices"]
    )
    assert fields["safe_request_load"] == row["safe_request_load"]
    row["safe_request_load"] = math.nextafter(row["safe_request_load"], math.inf)
    mutated["witness_sha256"] = digest_operands(row)
    with pytest.raises(ValueError, match="sampled safe_request_load"):
        validate_execution_operand(protocol, item, mutated, expected_graph=expected)
