"""A2 controls against frozen sampled routes and exact binary boundaries."""

import json
import math
import sys
from collections import Counter
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.load_study import graph_from_arrays
from inequality_mechanisms.experiments.planar_paths.travel_study import (
    verify_terminal_p05a,
)
from inequality_mechanisms.metrics.path_force import (
    bounded_arc_fraction,
    summarize_path_force,
)
from inequality_mechanisms.search.widest import (
    RouteResult,
    _load_threshold,
    safe_request_load,
    threshold_route,
)


def test_exact_binary_reciprocal_boundaries():
    for raw in [1.9271090803334485, 0.25, 0.3, sys.float_info.max]:
        safe = safe_request_load(raw)
        assert Fraction(raw) * Fraction(safe) <= 1
        assert Fraction(raw) * Fraction(math.nextafter(safe, math.inf)) > 1
    assert safe_request_load(math.ulp(0.0)) == sys.float_info.max
    assert safe_request_load(0.0) is None
    for invalid in (-1, math.inf, math.nan):
        with pytest.raises(ValueError):
            safe_request_load(invalid)
    route = RouteResult("success", "sampled", demand=1.9271090803334485)
    assert route.safe_request_load == 0.5189119859406035
    assert "safe_request_load" not in asdict(route)
    assert RouteResult("unresolved", "upper").safe_request_load is None


def test_frozen_primary_sampled_limits_round_trip():
    root = Path.cwd() / "results/planar_paths/planar_2r_v1/p03_load_smoke_v1"
    upward = Counter()
    count = 0
    for file in sorted(root.glob("cells/*/*/*/results.json")):
        payload = json.loads(file.read_bytes())
        with np.load(file.with_name("graph.npz"), allow_pickle=False) as archive:
            arrays = dict(archive)
        start, goal = map(int, arrays["endpoints"])
        for row in payload["rows"]:
            if not row["primary"]:
                continue
            archived = row["sampled"]["load"]
            raw = archived["demand"]
            assert archived["status"] == "success" and raw > 0
            arm = row["evaluating_arm"]
            graph = graph_from_arrays(
                arrays, payload["arm_order"].index(arm), row["domain"]
            )
            safe = safe_request_load(raw)
            assert Fraction(raw) * Fraction(safe) <= 1
            if safe != archived["capacity"]:
                upward[arm] += 1
            for load in (safe, math.nextafter(safe, 0.0)):
                assert (
                    threshold_route(
                        graph, start, goal, max_demand=_load_threshold(load)
                    ).status
                    == "success"
                )
            assert Fraction(raw) * Fraction(math.nextafter(safe, math.inf)) > 1
            # P03's independent minimax threshold oracle established the optimum.
            next_cutoff = _load_threshold(math.nextafter(safe, math.inf))
            assert (
                threshold_route(graph, start, goal, max_demand=next_cutoff).status
                == "unreachable"
            )
            count += 1
    assert count == 72
    assert upward == {
        "fourbar": 14,
        "span_matched_gearbox": 6,
        "identity_on_shared_q": 18,
    }


@pytest.mark.parametrize(
    ("direction", "unbounded"),
    [
        ((1.0, 0.0), True),
        ((1.0, 1e-13), True),
        ((1.0, 1e-12), False),
    ],
)
def test_singular_direction_and_terminal_label(direction, unbounded):
    jacobian = np.asarray([[[0.0, 0.0], [2.0, 1.0]]])
    result = summarize_path_force(
        [(0.0, 0.0)],
        [(0.0, 0.0)],
        [(2.0, 0.0)],
        jacobian,
        direction,
        loads=[1.0],
        bounded_fractions=True,
    )
    goal = result["goal"]
    assert goal["whole_set_status"] == "unbounded_ideal_direction"
    assert (goal["capacity"]["status"] == "unbounded_ideal_direction") == unbounded
    assert goal["peak_effort"] == 2 * direction[1]
    assert goal["effective_demand"] == (0 if unbounded else 2 * direction[1])
    if unbounded:
        archived = {
            **{
                key: goal[key]
                for key in ("q", "u", "x", "direction", "whole_set_status")
            },
            "unit_force_actuator_effort": goal["signed_effort"],
            "unit_force_peak_effort_utilization": goal["peak_effort"],
            "directional_capacity": {
                "status": "unbounded",
                "reason": "unbounded_ideal_direction",
                "value": None,
            },
        }
        assert (
            verify_terminal_p05a({"status": "success", **result}, archived)["status"]
            == "matched"
        )
        archived["directional_capacity"]["reason"] = "unresolved"
        assert (
            verify_terminal_p05a({"status": "success", **result}, archived)["status"]
            == "terminal_mismatch"
        )


def test_arc_fraction_roundoff_is_bounded_and_raw_is_retained():
    raw = 1.0000000000000013
    value = bounded_arc_fraction(raw, 1024)
    assert value["fraction"] == 1 and value["raw_fraction"] == raw
    for invalid in (-0.01, 1.000001, math.nan):
        with pytest.raises(ValueError):
            bounded_arc_fraction(invalid, 1024)


def test_ideal_ray_and_interior_failure_are_distinct_geometry_claims():
    import gzip

    from inequality_mechanisms.experiments.planar_paths.p05a_force_controls import (
        equal_link_crossing_demand,
    )
    from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
        load_frozen_v3_6d_registry,
        realize_mounted_cases,
    )
    from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
        arms_for_realized,
    )
    from inequality_mechanisms.mechanisms.gearbox import EquivalentGearbox
    from inequality_mechanisms.metrics.edge_force_bounds import (
        bound_output_linear_effort,
    )

    root = Path.cwd()
    registry = load_frozen_v3_6d_registry(repo_root=root)
    case_id = "span_j1_145_j2_145"
    case = next(x for x in realize_mounted_cases(registry) if x.case.case_id == case_id)
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    identity = arms["identity_on_shared_q"]
    near = [(1.0, 0.0), (1.0, 1e-13), (1.0, 1e-12)]
    ideal = bound_output_linear_effort(
        identity,
        [(0, 0)],
        [(0, 0)],
        near,
        edge_n_samples=4,
    )
    assert ideal.sampled_rank_deficient.tolist() == [True]
    assert ideal.sampled_ideal.tolist() == [[True, True, False]]
    assert ideal.sampled_max[0, 1] == 2e-13
    matched = arms["span_matched_gearbox"]
    source = root / "results/planar_paths/planar_2r_v1/p02_travel_replay_v2/replay"
    with gzip.open(source / case_id / "application/00.jsonl.gz", "rt") as lines:
        row = next(
            x
            for x in map(json.loads, lines)
            if x["task_id"] == "application_003"
            and x["evaluating_arm"] == x["origin_arm"] == "span_matched_gearbox"
            and x["policy"] == "dijkstra"
        )
    task, metric = row["physical_task"], row["metrics"]
    assert (
        metric["start"]["unit_load_feasible"] and metric["goal"]["unit_load_feasible"]
    )
    assert metric["sampled_capacity_minimum"]["value"] == pytest.approx(0.947052057)
    mechanism = matched.branch.mechanism
    assert isinstance(mechanism, EquivalentGearbox)
    gain = float(mechanism.ratios[0])
    assert gain == pytest.approx(0.5302498205733821)
    proof = equal_link_crossing_demand(
        task["q_start"],
        task["q_goal"],
        axis_gain=gain,
        link_length=1.0,
        q2_bound=0.6619575835,
    )
    assert proof["status"] == "certified_unit_load_infeasible"
    assert proof["axis_one_demand_cos_bound_display"] == pytest.approx(
        1.00294, abs=5e-6
    )
    a, b = np.asarray(task["q_start"]), np.asarray(task["q_goal"])
    for levels in (2, 8, 32):
        # The intermediate-value certificate does not depend on sampled density.
        points = np.linspace(a, b, levels)
        assert proof["crossing_coordinates"][0] < 0 < proof["crossing_coordinates"][1]
        bound = bound_output_linear_effort(
            matched,
            points[:-1],
            points[1:],
            [(0.0, 1.0)],
            edge_n_samples=16,
        )
        assert np.max(bound.lower) >= proof["axis_one_demand_lower"]


def test_independent_matched_affine_loss_and_perturbation():
    from inequality_mechanisms.experiments.planar_paths.p05a_force_controls import (
        matched_affine_loss_control,
    )

    matched = matched_affine_loss_control()
    assert matched["status"] == "pass"
    perturbed = matched_affine_loss_control(second_gains=(0.8, -1.25))
    assert perturbed["status"] == "failed"
    assert not perturbed["checks"]["affine_terms_match"]
    assert perturbed["checks"]["reversal_changes_signed_work"]
    assert perturbed["residuals"]["external_work"] == pytest.approx(0)


def test_static_independent_operands_and_elbow_sets():
    from copy import deepcopy

    from inequality_mechanisms.audits.planar_p05a_science import (
        audit_integral_operands,
        audit_p05a_static,
    )
    from inequality_mechanisms.experiments.planar_paths.protocol import (
        load_planar_protocol,
    )

    repo = Path.cwd()
    audit = audit_p05a_static(repo)
    finest = audit["world_plus_y"]["historical_b"][256]
    assert finest["different_selected_elbows"] == 6448
    assert finest["different_selections_with_gearbox_tie"] == 6448
    assert finest["disjoint_maxima"] == 0
    assert audit["integrals"]["accepted_residuals_recomputed"] == 408
    assert audit["integrals"]["maximum_accepted_residual"] == pytest.approx(
        8.755e-7, rel=1e-4
    )
    assert audit["integrals"]["relative_residuals_recomputed"] == 468
    p = repo / "results/planar_paths/planar_2r_v1/p01_static_controls_v1/integrals.json"
    d = json.loads(p.read_bytes())
    config = load_planar_protocol(repo).config
    ids = config["matrix"]["case_ids"]
    args = ids, d["orders"], d["relative_tolerance"]
    for key in ("passed", "estimates_by_order"):
        damaged = deepcopy(d)
        attempt = damaged["cases"][ids[0]]["historical_b"]["quadrature"]["attempts"][-1]
        if key == "passed":
            attempt[key] = False
        else:
            attempt[key][str(d["orders"][-1])]["identity_on_shared_q"] *= 1.001
        with pytest.raises(ValueError, match="flag differs|residual differs"):
            audit_integral_operands(damaged, *args)


def test_p05a_viewer_uses_exact_endpoints_and_charged_waits():
    from inequality_mechanisms.experiments.planar_paths.review_p05a import (
        p05a_smoke_view_data,
    )

    data = p05a_smoke_view_data(Path.cwd())
    assert data["direct_certified_lower"] == 30
    assert data["direct_certified"] == 31
    assert data["direct_unresolved"] == 5
    assert data["direct_median_relative_reduction"] == pytest.approx(0.085, abs=0.0001)
    item = next(
        r
        for r in data["examples"]
        if r.get("case_id") == "span_j1_095_j2_095"
        and r.get("task_id") == "neutral_000"
    )
    rows = item["traces"]
    assert len(rows) == 3
    for trace in rows:
        v = trace["vertices"]
        assert v[0]["q"][1] == pytest.approx(-0.4690311902959242)
        assert v[0]["q"] == rows[0]["vertices"][0]["q"]
        assert v[0]["x"] == rows[0]["vertices"][0]["x"]
        assert 0 < trace["samples"][0]["t"] < trace["samples"][-1]["t"] < v[-1]["t"]
        assert len(trace["samples"]) != len(v)
    schedules = [
        trace["timed"]["with_waits"]
        for example in data["examples"]
        for trace in example.get("traces", [])
    ]
    waited = next(r for r in schedules if r["wait_ticks"])
    assert any(
        a["q"] == b["q"] and a["t"] < b["t"]
        for a, b in zip(waited["vertices"], waited["vertices"][1:])
    )
