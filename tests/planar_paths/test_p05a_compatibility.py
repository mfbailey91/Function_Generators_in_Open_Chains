"""Compatibility between sampled planning, replay and isolated display."""

from __future__ import annotations

import math

import pytest

from inequality_mechanisms.audits.planar_travel import _p05a_operands
from inequality_mechanisms.experiments.planar_paths.review_view_p05a import (
    render_p05a_smoke_view,
)
from inequality_mechanisms.metrics.path_force import summarize_path_force
from inequality_mechanisms.search.widest import (
    DemandEdge,
    DemandGraph,
    solve_load_travel,
)


@pytest.mark.parametrize(
    ("peak", "ideal"), [(2e-13, True), (1e-12, True), (2e-12, False)]
)
def test_sampled_graph_uses_same_near_axis_policy_without_clipping_physical_bounds(
    peak: float, ideal: bool
) -> None:
    direction = (1.0, peak / 2)
    route = [(0.0, 0.0), (0.1, 0.0)]
    composite = [[[0.0, 0.0], [2.0, 1.0]]] * 2
    replay = summarize_path_force(
        route,
        route,
        route,
        composite,
        direction,
        loads=[1.0],
    )
    edge = DemandEdge(0, 1, 0.1, peak, peak, peak, "certified")
    original = DemandGraph([peak, peak], [edge])
    corrective = DemandGraph([peak, peak], [edge], sampled_direction_policy=True)
    measured = solve_load_travel(corrective, 0, 1)
    expected_status = "unbounded_ideal_direction" if ideal else "finite"
    assert (
        measured.capacity_status
        == expected_status
        == replay["goal"]["capacity"]["status"]
    )
    assert measured.demand == replay["goal"]["effective_demand"]
    assert corrective.node_demands == original.node_demands == (peak, peak)
    assert corrective.edges_by_source == original.edges_by_source
    assert solve_load_travel(corrective, 0, 1, demand_mode="upper").demand == peak
    assert solve_load_travel(corrective, 0, 1, demand_mode="lower").demand == peak
    assert solve_load_travel(original, 0, 1).demand == peak


def test_p02_corrective_readback_checks_typed_terminal_and_raw_fraction() -> None:
    route = [(0, 0), (0.5, 0.0)]
    metrics = summarize_path_force(
        route,
        route,
        route,
        [[[0.0, 0.0], [2.0, 1.0]]] * 2,
        (1.0, 1e-13),
        loads=[1.0],
    ) | {"status": "success"}
    metrics["arc_fractions_below_load"][0]["fraction"] = math.nextafter(1.0, math.inf)
    out = _p05a_operands(metrics, [1.0])
    assert out == (2, 1, 1, math.nextafter(1.0, math.inf))
    metrics["arc_fractions_below_load"][0]["fraction"] = 1.01
    with pytest.raises(ValueError, match="outside the arithmetic bound"):
        _p05a_operands(metrics, [1.0])
    metrics["arc_fractions_below_load"][0]["fraction"] = 0.0
    metrics["goal"]["capacity"]["status"] = "unavailable"
    with pytest.raises(ValueError, match="directional operand"):
        _p05a_operands(metrics, [1.0])


def test_derived_control_table_names_case_bank_and_approximate_interpolation() -> None:
    html = render_p05a_smoke_view({"schema_version": "planar.paths.p05a.smoke_view.v1"})
    assert "<th>Case</th><th>Bank</th><th>Task</th>" in html
    assert "[row.case,row.bank,row.task,row.arm" in html
    assert "U and X between verified vertices" in html
    assert "approximations" in html
