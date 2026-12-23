"""P03 shared-graph sustained-load smoke and its reproducible run inventory."""

from __future__ import annotations

import json
import math
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, fields, replace
from fractions import Fraction
from io import BytesIO
from pathlib import Path
from typing import Any, cast

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.load_lattice import (
    TaskLattice,
    attach_task,
    build_nested_lattice,
)
from inequality_mechanisms.experiments.planar_paths.mounted_batch import lift_mounted_q
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    PlanarProtocol,
    load_planar_protocol,
)
from inequality_mechanisms.experiments.planar_paths.static_study import (
    PACKET,
    json_bytes,
)
from inequality_mechanisms.experiments.planar_paths.study_run import (
    Emit,
    run_admitted_study,
)
from inequality_mechanisms.experiments.planar_paths.travel_metrics import (
    OutputCurve,
    _q_geometry,
    replay_curve,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.edge_force_bounds import (
    EdgeBoundStatus,
    EdgeEffortBounds,
    bound_output_linear_effort,
)
from inequality_mechanisms.search.widest import (
    DemandEdge,
    DemandGraph,
    RouteResult,
    load_travel_frontier,
    solve_load_travel,
    threshold_oracle,
    threshold_route,
)

LOAD_RUN_ID = "p03_load_smoke_v1"
LOAD_SCHEMA = "planar.paths.p03.smoke.v1"
SCENARIOS = (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID, "full_paired_axial_sensitivity")
FloatArray = NDArray[np.float64]
Arrays = dict[str, NDArray[Any]]


def load_tasks(protocol: PlanarProtocol) -> dict[str, list[IntegratedMotionTask]]:
    """Freeze the original four task IDs, including their exact attachments."""
    scope = protocol.config["matrix"]["scopes"]["smoke"]
    return {
        bank["bank_id"]: [
            IntegratedMotionTask.from_bank_row(row)
            for row in bank["tasks"]
            if row["task_id"] in scope["task_ids_by_bank"][bank["bank_id"]]
        ]
        for bank in protocol.task_bank["banks"]
    }


def load_shards(protocol: PlanarProtocol) -> dict[str, str]:
    """One directed graph and one complete result record per smoke task."""
    cases = protocol.config["matrix"]["scopes"]["smoke"]["case_ids"]
    shards = {"summary": "summary.json"}
    for case in cases:
        for bank, tasks in load_tasks(protocol).items():
            for task in tasks:
                key = f"{case}/{bank}/{task.task_id}"
                shards[f"{key}/graph"] = f"cells/{key}/graph.npz"
                shards[f"{key}/results"] = f"cells/{key}/results.json"
    return shards


def _bound_block(
    arm: AtlasArm,
    q: FloatArray,
    edges: NDArray[np.int64],
    directions: FloatArray,
    n: int,
) -> EdgeEffortBounds:
    # A reversed output-linear edge has the same physical maximum.
    canonical, reverse = np.unique(np.sort(edges, axis=1), axis=0, return_inverse=True)
    values = bound_output_linear_effort(
        arm,
        q[canonical[:, 0]],
        q[canonical[:, 1]],
        directions,
        edge_n_samples=n,
    )
    return EdgeEffortBounds(
        **{
            field.name: getattr(values, field.name)[reverse]
            for field in fields(EdgeEffortBounds)
        }
    )


def _float(value: np.floating[Any]) -> float | None:
    return float(value) if math.isfinite(value) else None


def task_geometry_arrays(lattice: TaskLattice, *, n_base_nodes: int) -> Arrays:
    """Return exact geometry and endpoints without evaluating static force."""
    q = lattice.q_nodes.copy()
    endpoints = np.array([lattice.start, lattice.goal], dtype=np.int64)
    historical_endpoints = q[endpoints].copy()
    if np.any(
        np.linalg.norm(historical_endpoints - lattice.requested_q, axis=1) > 1e-9
    ):
        raise ValueError("P03 inherited attachments exceed the frozen tolerance")
    for endpoint, exact in zip(endpoints, lattice.requested_q, strict=True):
        if endpoint < n_base_nodes and not np.array_equal(q[endpoint], exact):
            raise ValueError("P03 task deduplicated to a distinct historical vertex")
        q[endpoint] = exact
    return {
        "q": q,
        "directed_edges": lattice.edge_ids,
        "travel": lattice.travel,
        "node_valid": lattice.node_valid,
        "b_nodes": lattice.b_nodes,
        "b_edges": lattice.b_edges,
        "axial_edges": lattice.axial_only,
        "endpoints": endpoints,
        "historical_attachment_q": historical_endpoints,
    }


def build_task_force_arrays(
    lattice: TaskLattice,
    arms: Mapping[str, AtlasArm],
    base_bounds: Mapping[str, EdgeEffortBounds],
    direction_index: int,
    direction: FloatArray,
    *,
    n_base_edges: int,
    n_base_nodes: int,
    n: int,
) -> Arrays:
    """Reuse each direction's branch/edge work and evaluate exact connectors once."""
    geometry = task_geometry_arrays(lattice, n_base_nodes=n_base_nodes)
    q, edges, endpoints = (
        geometry["q"],
        geometry["directed_edges"],
        geometry["endpoints"],
    )
    tail = edges[n_base_edges:]
    forcers: dict[str, list[NDArray[Any]]] = {
        "nominal": [],
        "lower": [],
        "upper": [],
        "edge_bound_status": [],
        "edge_rank_deficient": [],
        "edge_near_singular": [],
        "edge_ideal": [],
        "edge_sampled_complete": [],
        "node_nominal": [],
        "node_lower": [],
        "node_upper": [],
        "node_bound_status": [],
    }
    for arm_id in lattice.arm_ids:
        arm = arms[arm_id]
        base = base_bounds[arm_id]
        extension = _bound_block(arm, q, tail, direction, n) if len(tail) else None
        for key, attr in (
            ("nominal", "sampled_max"),
            ("lower", "lower"),
            ("upper", "upper"),
            ("edge_ideal", "sampled_ideal"),
        ):
            original = getattr(base, attr)[:, direction_index]
            connector = (
                getattr(extension, attr)[:, 0]
                if extension is not None
                else np.empty(0, dtype=original.dtype)
            )
            values = np.concatenate((original, connector))
            forcers[key].append(values)
        for key, attr in (
            ("edge_bound_status", "status"),
            ("edge_rank_deficient", "sampled_rank_deficient"),
            ("edge_near_singular", "sampled_near_singular"),
            ("edge_sampled_complete", "sampled_complete"),
        ):
            original = getattr(base, attr)
            connector = (
                getattr(extension, attr)
                if extension is not None
                else np.empty(0, dtype=original.dtype)
            )
            forcers[key].append(np.concatenate((original, connector)))
        point = bound_output_linear_effort(
            arm,
            q[endpoints],
            q[endpoints],
            direction,
            edge_n_samples=2,
        )
        forcers["node_bound_status"].append(point.status)
        for key, data in (
            ("node_nominal", point.sampled_max[:, 0]),
            ("node_lower", point.lower[:, 0]),
            ("node_upper", point.upper[:, 0]),
        ):
            # All other nodes are covered by each incident edge enclosure.
            values = np.zeros(len(q))
            values[endpoints] = data
            forcers[key].append(values)
    arrays = {key: np.asarray(values) for key, values in forcers.items()}
    edge_conflicts = np.isfinite(arrays["upper"]) & (
        arrays["nominal"] > arrays["upper"]
    )
    endpoint_conflicts = np.isfinite(arrays["node_nominal"]) & (
        (arrays["node_nominal"] < arrays["node_lower"])
        | (arrays["node_nominal"] > arrays["node_upper"])
    )
    if np.any(edge_conflicts):
        arrays["upper_diagnostic_before_conflict"] = arrays["upper"].copy()
        arrays["upper"][edge_conflicts] = np.inf
        arrays["edge_bound_status"][edge_conflicts] = (
            EdgeBoundStatus.ENCLOSURE_ARITHMETIC_UNRESOLVED
        )
    if np.any(endpoint_conflicts):
        arrays["node_upper_diagnostic_before_conflict"] = arrays["node_upper"].copy()
        arrays["node_lower_diagnostic_before_conflict"] = arrays["node_lower"].copy()
        arrays["node_upper"][endpoint_conflicts] = np.inf
        arrays["node_lower"][endpoint_conflicts] = 0.0
    return {
        **geometry,
        "edge_nominal_conflict": edge_conflicts,
        "node_nominal_conflict": endpoint_conflicts,
        **arrays,
    }


def graph_from_arrays(
    arrays: Arrays,
    arm_index: int,
    scenario: str,
    *,
    sampled_direction_policy: bool = False,
) -> DemandGraph:
    """Build the graph, applying the direction threshold only to sampled labels."""
    nodes = arrays["node_valid"]
    edges = np.ones(len(arrays["directed_edges"]), dtype=np.bool_)
    if scenario == HISTORICAL_DOMAIN_ID:
        nodes = nodes & arrays["b_nodes"]
        edges = arrays["b_edges"]
    elif scenario == "full_paired_axial_sensitivity":
        edges = arrays["axial_edges"]
    elif scenario != FULL_DOMAIN_ID:
        raise ValueError(f"unknown planar load domain: {scenario}")
    edge_rows = arrays["directed_edges"]
    travel = arrays["travel"][arm_index]
    nominal, lo, hi, status = (
        arrays[key][arm_index]
        for key in ("nominal", "lower", "upper", "edge_bound_status")
    )
    return DemandGraph(
        [
            _float(value) if valid else None
            for value, valid in zip(
                arrays["node_nominal"][arm_index], nodes, strict=True
            )
        ],
        (
            DemandEdge(
                int(edge_rows[i, 0]),
                int(edge_rows[i, 1]),
                float(travel[i]),
                _float(nominal[i]),
                _float(lo[i]),
                _float(hi[i]),
                "certified" if status[i] == EdgeBoundStatus.CERTIFIED else "unresolved",
            )
            for i in np.flatnonzero(edges)
        ),
        node_lower=[_float(value) for value in arrays["node_lower"][arm_index]],
        node_upper=[_float(value) for value in arrays["node_upper"][arm_index]],
        sampled_direction_policy=sampled_direction_policy,
    )


def _reciprocal_bounds(load: float) -> tuple[float, float]:
    exact = 1 / Fraction(load)
    near = float(exact)
    rounded = Fraction(near)
    return (
        math.nextafter(near, -math.inf) if rounded > exact else near,
        math.nextafter(near, math.inf) if rounded < exact else near,
    )


def _require_same_optimum(route: RouteResult, oracle: RouteResult) -> None:
    if (
        route.status != oracle.status
        or route.demand != oracle.demand
        or (
            route.travel is not None
            and (
                oracle.travel is None
                or not math.isclose(
                    route.travel, oracle.travel, rel_tol=1e-12, abs_tol=1e-12
                )
            )
        )
    ):
        raise ValueError("Independent threshold oracle disagrees with load and travel")


def _probe_parameters(effort: FloatArray, n: int) -> tuple[FloatArray, int, int]:
    """Add local stationary candidates and points on both sides of a switch."""
    gap = effort[:, 0] - effort[:, 1]
    left, right = gap[:-1], gap[1:]
    change = ((left <= 0) & (right > 0)) | ((left >= 0) & (right < 0))
    steps = np.flatnonzero(change)
    switches = steps + np.abs(left[steps]) / (
        np.abs(left[steps]) + np.abs(right[steps])
    )
    left_effort, middle, right_effort = effort[:-2], effort[1:-1], effort[2:]
    curvature = left_effort - 2 * middle + right_effort
    extrema, axes = np.nonzero(
        (middle >= left_effort) & (middle >= right_effort) & (curvature < 0)
    )
    stationary = (
        1
        + extrema
        + 0.5
        * (left_effort[extrema, axes] - right_effort[extrema, axes])
        / curvature[extrema, axes]
    )
    mesh = np.arange(n, dtype=np.float64)
    parameters = np.clip(
        np.concatenate(
            (mesh, stationary, switches - 0.125, switches, switches + 0.125)
        ),
        0,
        n - 1,
    ) / (n - 1)
    return np.unique(parameters), len(extrema), len(switches)


def _dense_q(
    vertices: FloatArray, n: int, arm: AtlasArm, direction: tuple[float, float]
) -> tuple[FloatArray, dict[str, int]]:
    if len(vertices) == 1:
        return vertices, {"stationary_candidates": 0, "actuator_switch_brackets": 0}
    t = np.linspace(0.0, 1.0, n)[None, :, None]
    edges = (1 - t) * vertices[:-1, None, :] + t * vertices[1:, None, :]
    flat = edges.reshape(-1, 2)
    lift = lift_mounted_q(arm.branch, flat)
    if not np.all(lift.valid):
        raise ValueError("P03 dense force witness has a failed mounted lift")
    _, jacobian = _q_geometry(cast(Planar2R, arm.robot.kinematic_model), flat)
    projections = np.einsum("nao,a->no", jacobian, direction) * lift.diagonal_g
    abs_effort = np.abs(projections.reshape(-1, n, 2))
    q = [vertices[:1]]
    stationary = switches = 0
    for index, effort in enumerate(abs_effort):
        params, extrema, crossings = _probe_parameters(effort, n)
        weights = params[1:, None]
        q.append((1 - weights) * vertices[index] + weights * vertices[index + 1])
        stationary += extrema
        switches += crossings
    return np.vstack(q), {
        "stationary_candidates": stationary,
        "actuator_switch_brackets": switches,
    }


def _route_enclosure(
    arrays: Arrays,
    arm_index: int,
    path: Sequence[int],
    edge_index: Mapping[tuple[int, int], int],
) -> tuple[float, float | None]:
    used = [edge_index[pair] for pair in zip(path, path[1:])]
    nodes = [path[0], path[-1]]
    lower = max(
        float(np.max(arrays["lower"][arm_index, used], initial=0.0)),
        float(np.max(arrays["node_lower"][arm_index, nodes])),
    )
    upper = max(
        float(np.max(arrays["upper"][arm_index, used], initial=0.0)),
        float(np.max(arrays["node_upper"][arm_index, nodes])),
    )
    return lower, upper if math.isfinite(upper) else None


def _refined_route(
    arrays: Arrays,
    arm: AtlasArm,
    task: IntegratedMotionTask,
    route: RouteResult,
    *,
    settings: Sequence[int],
    loads: Sequence[float],
    arm_index: int,
    edge_index: Mapping[tuple[int, int], int],
) -> dict[str, Any] | None:
    if not route.path:
        return None
    vertices = arrays["q"][list(route.path)]
    checked: dict[str, Any] = {}
    lower, upper = _route_enclosure(arrays, arm_index, route.path, edge_index)
    for n in settings:
        try:
            q, probes = _dense_q(vertices, n, arm, task.direction)
        except ValueError as exc:
            return {
                "status": "unresolved_dense_replay",
                "q_vertices": vertices.tolist(),
                "meshes": checked,
                "reason": str(exc),
                "edge_n_samples": n,
            }
        result = replay_curve(
            arm, task, OutputCurve(q, "p03_output_linear"), loads=loads
        )
        if result["status"] != "success":
            return {
                "status": "unresolved_dense_replay",
                "q_vertices": vertices.tolist(),
                "meshes": checked | {str(n): result},
            }
        weakest = result["first_weakest_point"]
        i = weakest["index"]
        result["bottleneck_location"] = (
            "start"
            if i == 0
            else "goal"
            if i == result["sample_count"] - 1
            else "interior"
        )
        result["force_probes"] = probes
        if upper is not None and result["worst_raw_unit_demand"] > upper:
            point_q = np.asarray([weakest["q"]])
            point = bound_output_linear_effort(
                arm,
                point_q,
                point_q,
                np.asarray([task.direction]),
                edge_n_samples=2,
            )
            point_lower, point_upper = (
                float(point.lower[0, 0]),
                _float(point.upper[0, 0]),
            )
            if point_lower > upper:
                return {
                    "status": "contradictory_point_enclosure",
                    "q_vertices": vertices.tolist(),
                    "meshes": checked | {str(n): result},
                    "point_lower": point_lower,
                    "recorded_route_upper": upper,
                }
            result["nominal_exceeds_outward_route_upper"] = {
                "point_lower": point_lower,
                "point_upper": point_upper,
                "route_upper": upper,
            }
        checked[str(n)] = result
    return {
        "status": "success",
        "q_vertices": vertices.tolist(),
        "meshes": checked,
        "demand_lower": lower,
        "demand_upper": upper,
        "enclosure": "certified" if upper is not None else "unresolved",
    }


def solve_task_force(
    arrays: Arrays,
    arms: Mapping[str, AtlasArm],
    task: IntegratedMotionTask,
    config: Mapping[str, Any],
    full_domain: CommonQDomain,
) -> list[dict[str, Any]]:
    """Check both algorithms, both domains and both continuous interval sides."""
    loads = config["p03_load"]["frontier_loads"]
    resolution = config["numerics"]["smoke_resolution"]["edge_samples"]
    finer = [n for n in config["numerics"]["edge_samples_ladder"] if n > resolution]
    start, goal = map(int, arrays["endpoints"])
    records = []
    edge_index = {
        (int(a), int(b)): i for i, (a, b) in enumerate(arrays["directed_edges"])
    }
    for index, (arm_id, arm) in enumerate(arms.items()):
        by_scenario: dict[str, tuple[RouteResult, RouteResult]] = {}
        for scenario in SCENARIOS:
            route_task = (
                task
                if scenario == HISTORICAL_DOMAIN_ID
                else replace(task, domain=full_domain)
            )
            if not np.all(np.isfinite(arrays["node_nominal"][index, [start, goal]])):
                missing = asdict(RouteResult("unresolved", "sampled"))
                records.append(
                    {
                        "evaluating_arm": arm_id,
                        "domain": scenario,
                        "primary": scenario != "full_paired_axial_sensitivity",
                        "sampled": {"travel": missing, "load": missing},
                        "oracle": missing,
                        "continuous": {
                            "status": "unresolved_endpoint_force",
                            "requested_loads": [
                                {"load": load, "status": "unresolved"} for load in loads
                            ],
                        },
                        "independent_dense_routes": {"travel": None, "load": None},
                    }
                )
                continue
            graph = graph_from_arrays(arrays, index, scenario)
            travel = threshold_route(graph, start, goal)
            force = solve_load_travel(graph, start, goal)
            oracle = threshold_oracle(graph, start, goal)
            _require_same_optimum(force, oracle)
            if force.path and travel.path:
                assert force.demand is not None and travel.demand is not None
                assert force.travel is not None and travel.travel is not None
                if force.demand > travel.demand or force.travel < travel.travel - 1e-12:
                    raise ValueError("P03 objectives violate same-graph dominance")
            by_scenario[scenario] = (travel, force)
            optimistic = solve_load_travel(graph, start, goal, demand_mode="lower")
            conservative = solve_load_travel(graph, start, goal, demand_mode="upper")
            if (
                optimistic.demand is not None
                and conservative.demand is not None
                and optimistic.demand > conservative.demand
            ):
                raise ValueError("P03 certified optimum interval is inverted")
            threshold_certificates = []
            for load in loads:
                lo, hi = _reciprocal_bounds(load)
                upper = threshold_route(
                    graph, start, goal, max_demand=lo, demand_mode="upper"
                )
                lower = threshold_route(
                    graph, start, goal, max_demand=hi, demand_mode="lower"
                )
                threshold_certificates.append(
                    {
                        "load": load,
                        "status": (
                            "certified_feasible"
                            if upper.path
                            else "certified_infeasible"
                            if lower.status == "unreachable"
                            else "unresolved"
                        ),
                        "certified_route": asdict(upper) if upper.path else None,
                        "possible_route": asdict(lower) if lower.path else None,
                    }
                )
            frontier = load_travel_frontier(graph, start, goal, loads=loads)
            requested = sorted(
                (point for point in frontier if point.kind == "requested_load"),
                key=lambda point: point.load if point.load is not None else 0.0,
            )
            prior_travel = -math.inf
            ended_feasible_run = False
            for point in requested:
                if point.route.travel is None:
                    ended_feasible_run = True
                else:
                    if ended_feasible_run or point.route.travel < prior_travel - 1e-12:
                        raise ValueError(
                            "P03 sampled load-travel frontier is not monotone"
                        )
                    prior_travel = point.route.travel
            h_endpoint = float(np.max(arrays["node_nominal"][index, [start, goal]]))
            if force.demand is not None and force.demand < h_endpoint:
                raise ValueError("P03 load route exceeds the endpoint capacity ceiling")
            use_primary = scenario != "full_paired_axial_sensitivity"
            path_travel = (
                _refined_route(
                    arrays,
                    arm,
                    route_task,
                    travel,
                    settings=finer,
                    loads=loads,
                    arm_index=index,
                    edge_index=edge_index,
                )
                if use_primary
                else None
            )
            path_force = (
                _refined_route(
                    arrays,
                    arm,
                    route_task,
                    force,
                    settings=finer,
                    loads=loads,
                    arm_index=index,
                    edge_index=edge_index,
                )
                if use_primary
                else None
            )
            records.append(
                {
                    "evaluating_arm": arm_id,
                    "domain": scenario,
                    "primary": use_primary,
                    "sampled": {"travel": asdict(travel), "load": asdict(force)},
                    "oracle": asdict(oracle),
                    "continuous": {
                        "scope": "represented_graph_with_continuous_edge_demands",
                        "lower_optimum_demand": optimistic.demand,
                        "upper_optimum_demand": conservative.demand,
                        "lower_graph_witness": asdict(optimistic),
                        "upper_graph_witness": asdict(conservative),
                        "status": (
                            "certified_exact_represented_demand"
                            if optimistic.demand is not None
                            and optimistic.demand == conservative.demand
                            else "bounded_or_unresolved"
                        ),
                        "requested_loads": threshold_certificates,
                    },
                    "policy_contrast": {
                        "load_minus_travel_actuator_length": (
                            force.travel - travel.travel
                            if force.travel is not None and travel.travel is not None
                            else None
                        ),
                        "load_minus_travel_capacity": (
                            force.capacity - travel.capacity
                            if force.capacity is not None
                            and travel.capacity is not None
                            else None
                        ),
                    },
                    "endpoints": {
                        "sampled_force_route_ties_endpoint_floor": force.demand
                        == h_endpoint,
                        "sampled_start_demand": _float(
                            arrays["node_nominal"][index, start]
                        ),
                        "sampled_goal_demand": _float(
                            arrays["node_nominal"][index, goal]
                        ),
                    },
                    "frontier": [asdict(point) for point in frontier],
                    "independent_dense_routes": {
                        "travel": path_travel,
                        "load": path_force,
                    },
                }
            )
        if len(by_scenario) != len(SCENARIOS):
            continue
        b_travel, b_force = by_scenario[HISTORICAL_DOMAIN_ID]
        for scenario in (FULL_DOMAIN_ID, "full_paired_axial_sensitivity"):
            expanded_travel, expanded_force = by_scenario[scenario]
            if b_travel.travel is not None and (
                expanded_travel.travel is None
                or expanded_travel.travel > b_travel.travel + 1e-12
            ):
                raise ValueError("nested P03 domain worsened shortest travel")
            if b_force.demand is not None and (
                expanded_force.demand is None or expanded_force.demand > b_force.demand
            ):
                raise ValueError("nested P03 domain worsened the sampled load optimum")
    return records


def _npz(arrays: Arrays) -> bytes:
    blob = BytesIO()
    packed: dict[str, Any] = dict(arrays)
    np.savez_compressed(blob, **packed)
    return blob.getvalue()


def _task_inputs(
    tasks: Mapping[str, Sequence[IntegratedMotionTask]],
) -> tuple[list[tuple[str, IntegratedMotionTask]], FloatArray]:
    entries = [
        (bank, task) for bank, bank_tasks in tasks.items() for task in bank_tasks
    ]
    directions = np.asarray(list(dict.fromkeys(task.direction for _, task in entries)))
    return entries, directions


def _sampled_comparisons(rows: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Retain finite paired ratios and both interpretations of expansion."""
    index = {(row["evaluating_arm"], row["domain"]): row["sampled"] for row in rows}
    pairs = []
    for scenario in SCENARIOS:
        for policy in ("travel", "load"):
            left = index["fourbar", scenario][policy]
            right = index["span_matched_gearbox", scenario][policy]
            pairs.append(
                _compare_results("fourbar_vs_gearbox", scenario, policy, left, right)
            )
    for arm in ("fourbar", "span_matched_gearbox", "identity_on_shared_q"):
        for scenario in SCENARIOS[1:]:
            pairs.append(
                _compare_results(
                    f"expansion/{arm}",
                    scenario,
                    "load",
                    index[arm, scenario]["load"],
                    index[arm, HISTORICAL_DOMAIN_ID]["load"],
                )
            )
    return pairs


def _compare_results(
    comparison: str,
    domain: str,
    policy: str,
    left: Mapping[str, Any],
    right: Mapping[str, Any],
) -> dict[str, Any]:
    c0, c1 = left["capacity"], right["capacity"]
    l0, l1 = left["travel"], right["travel"]
    return {
        "contrast": comparison,
        "domain": domain,
        "policy": policy,
        "left_status": left["status"],
        "right_status": right["status"],
        "left_capacity": c0,
        "right_capacity": c1,
        "left_travel": l0,
        "right_travel": l1,
        "capacity_ratio": c0 / c1
        if c0 is not None and c1 is not None and c1 > 0
        else None,
        "capacity_difference": c0 - c1 if c0 is not None and c1 is not None else None,
        "travel_difference": l0 - l1 if l0 is not None and l1 is not None else None,
    }


def iter_load_smoke(
    repo: Path,
    protocol: PlanarProtocol,
    *,
    emit: Emit,
    case_ids: Sequence[str] | None = None,
) -> Iterable[tuple[str, Arrays, dict[str, Any]]]:
    """Generate independently replayable case, task, graph and result records."""
    config = protocol.config
    smoke = config["matrix"]["scopes"]["smoke"]
    selected = smoke["case_ids"] if case_ids is None else case_ids
    if not selected or not set(selected) <= set(smoke["case_ids"]):
        raise ValueError("P03 work lies outside the frozen smoke roster")
    setup = config["numerics"]["smoke_resolution"]
    n, edge_n = setup["grid_n"], setup["edge_samples"]
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    mounted = {case.case.case_id: case for case in realize_mounted_cases(registry)}
    l1, l2 = config["robot"]["links"]
    tasks, directions = _task_inputs(load_tasks(protocol))
    direction_index = {tuple(row): index for index, row in enumerate(directions)}
    for case_id in selected:
        arms_raw = arms_for_realized(mounted[case_id], L1=l1, L2=l2)
        arms = {arm_id: arms_raw[arm_id] for arm_id in config["matrix"]["arm_ids"]}
        emit(
            {
                "event": "stage_started",
                "stage_id": f"{case_id}/cold_lattice",
                "worker_cpu_seconds": time.process_time(),
            }
        )
        full_domain = protocol.domain(case_id, FULL_DOMAIN_ID)
        base = build_nested_lattice(
            arms,
            protocol.historical_domain,
            full_domain,
            n=n,
            edge_n_samples=edge_n,
        )
        emit(
            {
                "event": "stage_completed",
                "stage_id": f"{case_id}/cold_lattice",
                "worker_cpu_seconds": time.process_time(),
            }
        )
        emit(
            {
                "event": "stage_started",
                "stage_id": f"{case_id}/direction_bounds",
                "worker_cpu_seconds": time.process_time(),
            }
        )
        base_bounds = {
            arm_id: _bound_block(arm, base.q_nodes, base.edge_ids, directions, edge_n)
            for arm_id, arm in arms.items()
        }
        emit(
            {
                "event": "stage_completed",
                "stage_id": f"{case_id}/direction_bounds",
                "worker_cpu_seconds": time.process_time(),
            }
        )
        for bank, task in tasks:
            key = f"{case_id}/{bank}/{task.task_id}"
            emit(
                {
                    "event": "stage_started",
                    "stage_id": key,
                    "worker_cpu_seconds": time.process_time(),
                }
            )
            lattice = attach_task(base, arms, task)
            arrays = build_task_force_arrays(
                lattice,
                arms,
                base_bounds,
                direction_index[task.direction],
                np.array([task.direction]),
                n_base_edges=len(base.edge_ids),
                n_base_nodes=len(base.q_nodes),
                n=edge_n,
            )
            rows = solve_task_force(arrays, arms, task, config, full_domain)
            result = {
                "schema_version": LOAD_SCHEMA,
                "case_id": case_id,
                "bank_id": bank,
                "task_id": task.task_id,
                "task_direction": task.direction,
                "arm_order": list(arms),
                "grid_n": n,
                "edge_n_samples": edge_n,
                "rejections": lattice.rejections,
                "base_edges": len(base.edge_ids),
                "b_edge_count": int(arrays["b_edges"].sum()),
                "full_edge_count": len(arrays["directed_edges"]),
                "rows": rows,
                "sampled_comparisons": _sampled_comparisons(rows),
            }
            yield key, arrays, result
            emit(
                {
                    "event": "stage_completed",
                    "stage_id": key,
                    "worker_cpu_seconds": time.process_time(),
                }
            )


def load_summary(results: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    counts: Counter[tuple[str, ...]] = Counter()
    thresholds: Counter[tuple[str, ...]] = Counter()
    paired: Counter[tuple[str, ...]] = Counter()
    total = primary = unresolved_software = 0
    for block in results:
        for pair in block["sampled_comparisons"]:
            delta = pair["capacity_difference"]
            sign = (
                "undefined"
                if delta is None
                else "tied"
                if abs(delta) <= 1e-12
                else "left_higher"
                if delta > 0
                else "left_lower"
            )
            paired[
                (
                    block["bank_id"],
                    pair["contrast"],
                    pair["domain"],
                    pair["policy"],
                    sign,
                )
            ] += 1
        for row in block["rows"]:
            total += 1
            primary += int(row["primary"])
            unresolved_software += int(
                row["continuous"]["status"] == "unresolved_endpoint_force"
                or any(
                    path is not None and path["status"] != "success"
                    for path in row["independent_dense_routes"].values()
                )
            )
            counts[
                (
                    block["bank_id"],
                    row["domain"],
                    row["sampled"]["travel"]["status"],
                    row["sampled"]["load"]["status"],
                    row["continuous"]["status"],
                )
            ] += 1
            thresholds.update(
                (block["bank_id"], row["domain"], str(item["load"]), item["status"])
                for item in row["continuous"]["requested_loads"]
            )
    return {
        "schema_version": LOAD_SCHEMA,
        "status": (
            "pass"
            if total == 108 and primary == 72 and not unresolved_software
            else "incomplete_execution"
        ),
        "unresolved_endpoint_or_dense_replay_cells": unresolved_software,
        "primary_cells": primary,
        "primary_route_attempts": 2 * primary,
        "axial_sensitivity_cells": total - primary,
        "scope": "frozen grid-33, edge-16 smoke on three cases and four tasks",
        "statuses": [
            {"group": group, "count": count} for group, count in sorted(counts.items())
        ],
        "paired_sampled_capacity_counts": [
            {"group": group, "count": count} for group, count in sorted(paired.items())
        ],
        "paired_comparison_abs_tie_tolerance": 1e-12,
        "thresholds": [
            {"group": group, "count": count}
            for group, count in sorted(thresholds.items())
        ],
    }


def _verify_p03_entry(repo: Path, config: Mapping[str, Any]) -> None:
    progress = json.loads((repo / PACKET / "progress.json").read_bytes())
    p02 = progress["stages"]["P02"]
    if progress["current_stage"] != "P03" or p02["state"] != "internally_complete":
        raise ValueError("P03 requires the completed P02 scientific and software gates")
    paths = {
        "p02_readback_sha256": PACKET / p02["verification"],
        "p02_regression_sha256": PACKET / p02["software_gate"],
        "p02_manifest_sha256": Path(p02["generated_evidence"][0]) / "manifest.json",
    }
    for field, path in paths.items():
        if sha256_file(repo / path) != config[field]:
            raise ValueError(f"P03 prerequisite identity changed: {path.name}")
    profile = config["development_profile"]
    if sha256_file(repo / profile["path"]) != profile["sha256"]:
        raise ValueError("P03 resource fixture receipt changed")


def run_load_study(repo: Path) -> Path:
    """Run the bounded smoke from the admitted source and publish all attempts."""
    protocol = load_planar_protocol(repo)

    def produce(emit: Emit) -> Iterable[tuple[str, bytes]]:
        results = []
        for prefix, arrays, result in iter_load_smoke(repo, protocol, emit=emit):
            yield f"{prefix}/graph", _npz(arrays)
            yield f"{prefix}/results", json_bytes(result)
            results.append(result)
        yield "summary", json_bytes(load_summary(results))

    return run_admitted_study(
        repo,
        LOAD_RUN_ID,
        expected=load_shards(protocol),
        validate=lambda config: _verify_p03_entry(repo, config),
        produce=produce,
    )
