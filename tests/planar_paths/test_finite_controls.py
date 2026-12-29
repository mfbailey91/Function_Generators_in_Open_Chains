"""Independent Study R control checks on an isolated 5/4 numerical fixture."""

from __future__ import annotations

import json
import math
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.finite_control_frontier import (
    LOADS,
    check_monotone,
)
from inequality_mechanisms.experiments.planar_paths.finite_control_motion import (
    FEED,
    MODEL,
    force_map,
)
from inequality_mechanisms.experiments.planar_paths.finite_controls import (
    capture_controls,
    verify_controls,
)
from inequality_mechanisms.experiments.planar_paths.finite_roster import ARMS, B_TASK
from inequality_mechanisms.experiments.planar_paths.finite_solver import iter_batches
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraph,
    ExpectedGraphCache,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import digest_operands
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)

ROOT = Path(__file__).resolve().parents[2]
Record = dict[str, Any]
Fixture = tuple[ExpectedGraph, list[Record], Record]


@pytest.fixture(scope="module")
def sample() -> Fixture:
    protocol = load_p05a_protocol(ROOT)
    assert MODEL == nominal_loss_model(protocol.config)
    assert FEED == protocol.config["p04_losses"]["q_feed"]
    (batch,) = iter_batches(ROOT, "R", "generation", lambda _: None, fixture=True)
    (control,) = batch["controls"]
    (obs,) = batch["observations"]
    graph = ExpectedGraphCache(ROOT, protocol)(
        AttemptKey(*B_TASK, "fourbar", "full_paired", "load"),
        RefinementSetting(5, 4),
    )
    return graph, obs["route_results"], json.loads(json.dumps(control, allow_nan=False))


def test_maps_reuse_but_preserve_all_attached_vertices(sample: Fixture) -> None:
    graph, rows, control = sample
    ((sha, field),) = control["maps"].items()
    assert digest_operands(field) == sha
    assert len(control["bundles"]) == 6
    assert {s["map_sha256"] for s in control["bundles"]} == {sha}
    assert field["direction"] == [0.0, 1.0]
    assert np.array_equal(field["q"], graph.arrays["q"])
    assert len(field["q"]) > sum(field["b_nodes"]) > 5**2
    for side, index in enumerate(field["endpoints"]):
        assert field["q"][index] == graph.identity[("q_start", "q_goal")[side]]
        for i, name in enumerate(ARMS):
            arm = field["arms"][name]
            assert arm["capacity"][index] == pytest.approx(
                1.0 / graph.arrays["node_nominal"][i, index], rel=1e-12, abs=1e-12
            )
    verify_controls(control, graph, rows, direction=field["direction"])


def test_near_axis_direction_is_preserved_and_invalid_nodes_are_masked(
    sample: Fixture,
) -> None:
    graph, rows, _ = sample
    task = AttemptKey(
        B_TASK[0], "neutral", "neutral_002", "fourbar", "full_paired", "load"
    )
    target = ExpectedGraphCache(ROOT, load_p05a_protocol(ROOT))(
        task, RefinementSetting(5, 4)
    )
    d = target.identity["direction"]
    assert 0.0 < d[0] < 1e-15 and d[1] == 1.0
    valid = target.arrays["node_valid"].copy()
    valid[0] = False
    changed = replace(target, arrays={**target.arrays, "node_valid": valid})
    field = force_map(changed)
    assert field["direction"] == d
    for arm in field["arms"].values():
        assert arm["capacity"][0] is None
        assert field["ray_codes"][arm["ray_status"][0]] == "invalid_vertex"
    with pytest.raises(ValueError, match="exact task"):
        capture_controls(graph, rows, direction=d)


def test_frontier_thresholds_weakest_points_and_replay(sample: Fixture) -> None:
    graph, _, ctrl = sample
    endpoints = graph.arrays["endpoints"].tolist()
    saw_unreachable = saw_endpoint = saw_interior = saw_unresolved = False
    for bundle in ctrl["bundles"]:
        points = bundle["frontier"]
        assert [p["kind"] for p in points] == [
            "unconstrained",
            *(["requested_load"] * 4),
            "travel_limiting",
            "force_limiting",
        ]
        assert tuple(p["load"] for p in points[1:5]) == LOADS
        for item in points:
            if item["status"] == "unreachable":
                saw_unreachable = True
                assert item["travel"] is None and item["oracle_travel"] is None
            if item["status"] == "success":
                assert item["travel"] == pytest.approx(item["oracle_travel"])
                assert [item["nodes"][0], item["nodes"][-1]] == endpoints
            assert item["continuous_status"] in {
                "certified_feasible",
                "certified_infeasible",
                "unresolved",
            }
        assert points[-1]["capacity"] == bundle["routes"]["load"]["value"]
        assert points[0]["travel"] == bundle["routes"]["travel"]["value"]
        arm = bundle["arm_id"]
        for objective, route in bundle["routes"].items():
            if "nodes" not in route:
                saw_unresolved = True
                assert route["value"] is None and route["status"].startswith(
                    "unresolved"
                )
                continue
            if bundle["domain"] == "historical_b":
                assert all(graph.arrays["b_edges"][route["edge_indices"]])
                assert route["outside_b_seconds"] == 0
            saw_endpoint |= route["weakest"]["at_endpoint"]
            saw_interior |= not route["weakest"]["at_endpoint"]
            assert route["weakest"]["active_actuators"]
            assert route["weakest"]["peak_effort"] == pytest.approx(route["demand"])
            assert len(route["q"]) == len(route["u"]) == len(route["x"])
            assert set(route["replay"]) == set(ARMS) - {arm}
            dt = sum(map(math.dist, route["q"][:-1], route["q"][1:])) / FEED
            for target in [route, *route["replay"].values()]:
                totals = target["fixed_feed"]
                assert totals["duration"] == pytest.approx(dt)
                if totals["status"] == "certified_feasible":
                    assert totals["loss"] == totals["copper"] + totals["drag"]
                    assert totals["shaft_work"] == pytest.approx(
                        totals["external_work"] + totals["drag"], abs=1e-9
                    )
                else:
                    assert totals["loss"] is None
            if objective == "loss":
                assert route["value"] == route["fixed_feed"]["loss"]
            history = route["history"]
            assert len(history["t"]) == 3 * len(route["edge_indices"])
            assert history["t"][0] == 0 and history["t"][-1] == pytest.approx(dt)
            assert history["q"][0] == route["q"][0]
            assert history["q"][-1] == route["q"][-1]
            if arm == "identity_on_shared_q":
                assert np.linalg.norm(
                    history["shaft_velocity"], axis=1
                ) == pytest.approx(np.full(len(history["t"]), FEED))
    assert saw_unreachable and saw_endpoint and saw_interior and saw_unresolved


def test_reject_shorter_route_at_tighter_cutoff(sample: Fixture) -> None:
    changed = deepcopy(sample[2]["bundles"][0]["frontier"])
    changed[1]["travel"] = 0
    with pytest.raises(ValueError, match="monotonicity"):
        check_monotone(changed)


@pytest.mark.parametrize(
    "change", ["rehashed_sensor", "map", "truncated", "duplicate", "edge"]
)
def test_rebuild_rejects_corruption(sample: Fixture, change: str) -> None:
    graph, originals, sealed = sample
    controls = deepcopy(sealed)
    rows = deepcopy(originals)
    first = controls["bundles"][0]
    if change == "rehashed_sensor":
        first["routes"]["travel"]["history"]["motor_effort"][0][0] += 0.05
        first.pop("sha256")
        first["sha256"] = digest_operands(first)
    elif change == "map":
        controls["maps"][first["map_sha256"]]["b_nodes"][0] = False
    elif change == "truncated":
        controls["bundles"].pop()
    elif change == "duplicate":
        rows[-1] = rows[0]
    else:
        rows[0]["route_witness"]["edge_indices"][0] = -1
    with pytest.raises(ValueError):
        verify_controls(controls, graph, rows, direction=graph.identity["direction"])


def test_full_domain_excursion_keeps_the_physical_route(sample: Fixture) -> None:
    """A forced detour exercises exterior replay even if all winners stay in B."""
    from inequality_mechanisms.experiments.planar_paths.finite_control_motion import (
        route_control,
    )
    from inequality_mechanisms.experiments.planar_paths.load_study import (
        graph_from_arrays,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
        P05A_SAMPLED_INTERPOLATION,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
        sampled_route_fields,
    )
    from inequality_mechanisms.search.widest import threshold_route

    graph, _, controls = sample
    (field,) = controls["maps"].values()
    a = graph.arrays
    start, goal = a["endpoints"].tolist()
    pivot = int(np.flatnonzero(a["node_valid"] & ~a["b_nodes"])[0])
    view = graph_from_arrays(a, 0, "full_paired", sampled_direction_policy=True)
    before = threshold_route(view, start, pivot)
    after = threshold_route(view, pivot, goal)
    assert before.path and after.path
    nodes = list(before.path[:-1] + after.path)
    lookup = {tuple(pair): i for i, pair in enumerate(a["directed_edges"])}
    edges = [lookup[pair] for pair in zip(nodes, nodes[1:])]
    labels = sampled_route_fields(graph, "fourbar", nodes, edges)
    row = {
        "domain": "full_paired",
        "arm_id": "fourbar",
        "objective": "travel",
        "status": "success",
        "value": labels["travel"],
        **labels,
        "route_witness": {
            "nodes": nodes,
            "edge_indices": edges,
            "q_vertices": a["q"][nodes].tolist(),
            "interpolation": P05A_SAMPLED_INTERPOLATION,
        },
    }
    graph.check_witness(AttemptKey(*B_TASK, "fourbar", "full_paired", "travel"), row)
    with pytest.raises(ValueError):
        graph.check_witness(
            AttemptKey(*B_TASK, "fourbar", "historical_b", "travel"), row
        )
    route = route_control(graph, row, field)
    assert route["outside_b_seconds"] > 0
    assert a["q"][pivot].tolist() in route["q"]
    assert a["q"][pivot].tolist() in route["history"]["q"]
    for target, replay in route["replay"].items():
        i = graph.arm_index(target)
        assert replay["travel"] == pytest.approx(float(a["travel"][i, edges].sum()))
        assert replay["fixed_feed"]["duration"] == route["fixed_feed"]["duration"]
