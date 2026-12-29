"""Measure one authentic planar workload before opening a larger run."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.p05a_memory import (
    VerifiedGraphDimensions,
    verify_runtime_dimensions,
)
from inequality_mechanisms.experiments.planar_paths.finite_roster import check_dispatch
from inequality_mechanisms.experiments.planar_paths.load_lattice import (
    NestedLattice,
    attach_task,
    build_nested_lattice,
)
from inequality_mechanisms.experiments.planar_paths.load_study import (
    Arrays,
    FloatArray,
    _bound_block,
    _require_same_optimum,
    _route_enclosure,
    build_task_force_arrays,
    graph_from_arrays,
    task_geometry_arrays,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    evaluate_loss_task,
    nominal_loss_model,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    P05A_SAMPLED_INTERPOLATION,
    GraphGeometry,
    realize_graph_geometry,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    measured_graph as _measured_graph,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    P05A_OBSERVATION_SCHEMA,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import P05A_STUDY_ID
from inequality_mechanisms.experiments.planar_paths.p05a_work import TimingWorkContract
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    PlanarProtocol,
)
from inequality_mechanisms.experiments.planar_paths.study_run import Emit
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.metrics.edge_force_bounds import (
    EdgeBoundStatus,
    EdgeEffortBounds,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.search.widest import (
    RouteResult,
    solve_load_travel,
    threshold_oracle,
    threshold_route,
)

PROBE_SCHEMA = "planar.paths.p05.qualification_probe.v1"
CALIBRATION_SCHEMA = "planar.paths.p05.study_cell.v1"
_DOMAINS = (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
_ASSURANCE = {
    "geometry": "cold nested paired lattice and exact mounted task attachments",
    "travel_load": "sampled represented graph with independent load threshold oracle",
    "loss": "nominal fixed-feed loss and matched-feasible models",
    "timing": "exact horizon with charged waits and without waits",
}


def finite_coverage(study: str) -> dict[str, str]:
    keys = (
        ("geometry", "timing") if study == "B" else ("geometry", "travel_load", "loss")
    )
    return {key: _ASSURANCE[key] for key in keys}


def _probe_task(
    protocol: PlanarProtocol,
    case: str,
    bank: str,
    task_id: str,
    *,
    grid_n: int,
    edge_n: int,
    ticks: int,
) -> IntegratedMotionTask:
    roster = protocol.config["matrix"]["scopes"]["calibration"]
    if case not in roster["case_ids"] or task_id not in roster["task_ids_by_bank"].get(
        bank, ()
    ):
        raise ValueError(
            "qualification probe requires a frozen calibration case and task"
        )
    _frozen_setting(protocol, grid_n, edge_n, ticks, single_axis=True)
    return IntegratedMotionTask.from_bank_row(
        next(
            task
            for task_bank in protocol.task_bank["banks"]
            if task_bank["bank_id"] == bank
            for task in task_bank["tasks"]
            if task["task_id"] == task_id
        )
    )


def _frozen_setting(
    protocol: PlanarProtocol, grid_n: int, edge_n: int, ticks: int, *, single_axis: bool
) -> None:
    numerics = protocol.config["numerics"]
    anchor = numerics["calibration_reference"]
    ladder = (
        (grid_n, numerics["grid_ladder"], anchor["grid_n"]),
        (edge_n, numerics["edge_samples_ladder"], anchor["edge_samples"]),
        (ticks, numerics["timed_ticks_ladder"], anchor["timed_ticks"]),
    )
    if any(
        type(setting) is not int or setting not in values
        for setting, values, _ in ladder
    ) or (
        single_axis
        and sum(setting != reference for setting, _, reference in ladder) > 1
    ):
        raise ValueError(
            "settings must use frozen levels and one frozen refinement axis"
        )


@contextmanager
def _meter_phase(
    name: str,
    prefix: str,
    phases: list[dict[str, Any]],
    emit: Emit,
) -> Iterator[dict[str, Any]]:
    """Keep the stage open if execution stops before producing its measurements."""
    stage = f"{prefix}/{name}"
    cpu_start, wall_start = time.process_time(), time.monotonic()
    emit(
        {
            "event": "stage_started",
            "stage_id": stage,
            "worker_cpu_seconds": cpu_start,
        }
    )
    observations: dict[str, Any] = {}
    yield observations
    ended = time.process_time()
    stats = {
        "phase": name,
        "elapsed_cpu_seconds": ended - cpu_start,
        "elapsed_wall_seconds": time.monotonic() - wall_start,
        **observations,
    }
    phases.append(stats)
    emit(
        {
            "event": "stage_completed",
            "stage_id": stage,
            "worker_cpu_seconds": ended,
            **stats,
        }
    )


def _loss_observations(
    rows: Sequence[Mapping[str, Any]],
    arms: tuple[str, ...],
    *,
    timed_expected: bool = True,
    primary_expected: bool = True,
    q: FloatArray | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Retain exactly the loss/timing rows actually returned by the evaluator."""
    expected = {(arm, domain) for arm in arms for domain in _DOMAINS}
    crossed = {(row["arm_id"], row["domain"]) for row in rows}
    if len(rows) != len(expected) or crossed != expected:
        raise ValueError("partially evaluated physical loss probe")
    fixed = []
    timed = []
    for row in rows:
        if row["scenario"] != "nominal":
            raise ValueError(
                "qualification probe received an unexpected model scenario"
            )
        if primary_expected:
            path = row["loss_route"]
            fixed.append(
                {
                    "arm_id": row["arm_id"],
                    "domain": row["domain"],
                    "objective": "loss",
                    "status": row["status"],
                    "value": path["loss"] if path is not None else None,
                    "optimistic_loss": row["optimistic_loss"],
                    "duration": path["duration"] if path is not None else None,
                    "edge_status_counts": row["edge_status_counts"],
                }
            )
            if q is not None:
                fixed[-1].update(
                    {
                        "route_witness": path,
                        "direct_output_linear": row["direct_output_linear"],
                        "matched_feasible_controls": row.get(
                            "matched_feasible_controls", {}
                        ),
                    }
                )
            if "evaluated_edge_samples" in row:
                fixed[-1]["evaluated_edge_samples"] = row["evaluated_edge_samples"]
                if "stationary_point" in row:
                    fixed[-1]["stationary_point"] = row["stationary_point"]
                    fixed[-1]["reason"] = row["reason"]
        windows = row.get("timed", {})
        expected_modes = {"with_waits", "no_waits"} if timed_expected else set()
        if set(windows) != expected_modes:
            raise ValueError("qualification probe has an incomplete timing pair")
        for mode, outcome in windows.items():
            timed.append(
                {
                    "arm_id": row["arm_id"],
                    "domain": row["domain"],
                    "policy": mode,
                    "status": outcome["status"],
                    "loss": outcome["loss"],
                    "optimistic_loss": outcome["optimistic_loss"],
                    "ticks": outcome["horizon_ticks"],
                    "move_ticks": outcome["move_ticks"],
                    "wait_ticks": outcome["wait_ticks"],
                    "attempted_relaxations": outcome["attempted_relaxations"],
                    "declared_one_pass_work": outcome.get("declared_one_pass_work"),
                }
            )
            if q is not None:
                if "p05a_reachability" in outcome:
                    timed[-1]["reachability"] = outcome["p05a_reachability"]
                steps = outcome.get("steps", [])
                timed[-1].update(
                    {
                        key: outcome.get(key)
                        for key in (
                            "move_time",
                            "wait_time",
                            "duration",
                            "tick_duration",
                            "copper",
                            "drag",
                            "external_work",
                            "shaft_work",
                            "power_residual",
                            "actuator_travel",
                        )
                    }
                )
                timed[-1]["steps"] = steps
                if "q_vertices" in outcome:
                    timed[-1]["q_vertices"] = outcome["q_vertices"]
                elif steps:
                    timed[-1]["q_vertices"] = q[
                        [steps[0]["source"], *(step["target"] for step in steps)]
                    ].tolist()
                else:
                    timed[-1]["q_vertices"] = []
                if "evaluated_edge_samples" in outcome:
                    timed[-1]["evaluated_edge_samples"] = outcome[
                        "evaluated_edge_samples"
                    ]
                    if "stationary_point" in outcome:
                        timed[-1]["stationary_point"] = outcome["stationary_point"]
    return fixed, timed


def _cold_lattice(
    repo: Path,
    protocol: PlanarProtocol,
    case_id: str,
    *,
    grid_n: int,
    edge_n: int,
    identifier: str,
    timings: list[dict[str, Any]],
    emit: Emit,
) -> tuple[GraphGeometry, NestedLattice]:
    full = protocol.domain(case_id, FULL_DOMAIN_ID)
    with _meter_phase("cold_lattice", identifier, timings, emit) as measured:
        geometry = realize_graph_geometry(repo, protocol, case_id)
        lattice = build_nested_lattice(
            geometry.arms,
            protocol.historical_domain,
            full,
            n=grid_n,
            edge_n_samples=edge_n,
        )
        node_count, base_edge_count = len(lattice.q_nodes), len(lattice.edge_ids)
        measured.update(
            {
                "nodes": node_count,
                "directed_edges": base_edge_count,
                "b_directed_edges": int(np.count_nonzero(lattice.b_edges)),
            }
        )

    return geometry, lattice


def _direction_bounds(
    arms: Mapping[str, AtlasArm],
    lattice: NestedLattice,
    direction: FloatArray,
    *,
    edge_n: int,
    identifier: str,
    timings: list[dict[str, Any]],
    emit: Emit,
) -> dict[str, EdgeEffortBounds]:
    base_edge_count = len(lattice.edge_ids)
    with _meter_phase("direction_bounds", identifier, timings, emit) as measured:
        bounds = {
            name: _bound_block(
                arm, lattice.q_nodes, lattice.edge_ids, direction, edge_n
            )
            for name, arm in arms.items()
        }
        measured.update(
            {"arm_count": len(arms), "directed_edges_per_arm": base_edge_count}
        )

    return bounds


def _attached_arrays(
    lattice: NestedLattice,
    arms: Mapping[str, AtlasArm],
    bounds: Mapping[str, EdgeEffortBounds] | None,
    direction: FloatArray,
    task: IntegratedMotionTask,
    *,
    edge_n: int,
    identifier: str,
    timings: list[dict[str, Any]],
    emit: Emit,
) -> Arrays:
    base_edge_count, node_count = len(lattice.edge_ids), len(lattice.q_nodes)
    with _meter_phase("exact_attachments", identifier, timings, emit) as measured:
        query = attach_task(lattice, arms, task)
        arrays = (
            task_geometry_arrays(query, n_base_nodes=node_count)
            if bounds is None
            else build_task_force_arrays(
                query,
                arms,
                bounds,
                0,
                direction,
                n_base_edges=base_edge_count,
                n_base_nodes=node_count,
                n=edge_n,
            )
        )
        measured.update(
            {
                "nodes": len(query.q_nodes),
                "directed_edges": len(query.edge_ids),
                "added_directed_edges": len(query.edge_ids) - base_edge_count,
                "geometry_rejections": len(query.rejections),
                "start": query.start,
                "goal": query.goal,
            }
        )
    return arrays


def _sampled_path_operands(
    arrays: Arrays,
    arm: int,
    result: RouteResult,
    index_order: np.ndarray[Any, Any],
    sorted_keys: np.ndarray[Any, Any],
    *,
    sampled_direction_policy: bool = False,
) -> dict[str, Any]:
    if not result.path:
        return {"route_witness": None, "endpoint_limit": None}
    nodes = list(result.path)
    pairs = list(zip(nodes, nodes[1:]))
    n = len(arrays["q"])
    used = np.asarray([a * n + b for a, b in pairs], dtype=np.int64)
    offsets = np.searchsorted(sorted_keys, used)
    if np.any(offsets >= len(sorted_keys)) or np.any(sorted_keys[offsets] != used):
        raise ValueError("sampled route uses a directed edge outside the archive")
    edge_ids = index_order[offsets].tolist()
    lower, upper = _route_enclosure(
        arrays,
        arm,
        result.path,
        dict(zip(pairs, edge_ids, strict=True)),
    )
    endpoints = [nodes[0], nodes[-1]]
    related = {
        field: float(np.max(arrays[field][arm, endpoints]))
        for field in ("node_nominal", "node_lower", "node_upper")
    }
    endpoint_hi = related["node_upper"]
    raw_endpoint = related["node_nominal"]
    effective_endpoint = (
        0.0
        if sampled_direction_policy and raw_endpoint <= DIRECTION_EPS
        else raw_endpoint
    )
    return {
        "route_witness": {
            "nodes": nodes,
            "q_vertices": arrays["q"][nodes].tolist(),
            "edge_indices": edge_ids,
            "interpolation": P05A_SAMPLED_INTERPOLATION,
        },
        "endpoint_limit": {
            "sampled_endpoint_demand": raw_endpoint,
            **(
                {
                    "effective_sampled_endpoint_demand": effective_endpoint,
                    "raw_sampled_route_demand": max(
                        raw_endpoint,
                        float(np.max(arrays["nominal"][arm, edge_ids], initial=0.0)),
                    ),
                }
                if sampled_direction_policy
                else {}
            ),
            "sampled_endpoint_limited": result.demand == effective_endpoint,
            "endpoint_demand_lower": related["node_lower"],
            "endpoint_demand_upper": endpoint_hi
            if math.isfinite(endpoint_hi)
            else None,
            "route_demand_lower": lower,
            "route_demand_upper": upper,
            "certified_exact_endpoint_limit_on_route": (
                upper is not None and upper <= related["node_lower"]
            ),
        },
    }


def _evaluate_arrays(
    arrays: Arrays,
    arms: Mapping[str, AtlasArm],
    task: IntegratedMotionTask,
    config: Mapping[str, Any],
    *,
    edge_n: int,
    ticks: int | None,
    identifier: str,
    timings: list[dict[str, Any]],
    emit: Emit,
    retain_paths: bool = False,
    primary: bool = True,
    timing_engine: StreamedTiming | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    arm_ids = tuple(arms)
    sampled_direction_policy = config.get("study_id") == P05A_STUDY_ID
    start, goal = map(int, arrays["endpoints"])
    travel_load: list[dict[str, Any]] = []
    certificate_counts = []
    if primary:
        with _meter_phase("sampled_travel_load", identifier, timings, emit) as measured:
            if retain_paths:
                src, dst = arrays["directed_edges"].T
                keys = src * len(arrays["q"]) + dst
                index_order = np.argsort(keys)
                sorted_keys = keys[index_order]
            for i, name in enumerate(arm_ids):
                for domain in _DOMAINS:
                    graph = graph_from_arrays(
                        arrays,
                        i,
                        domain,
                        sampled_direction_policy=sampled_direction_policy,
                    )
                    travel = threshold_route(graph, start, goal)
                    peak = solve_load_travel(graph, start, goal)
                    oracle = threshold_oracle(graph, start, goal)
                    _require_same_optimum(peak, oracle)
                    if (
                        travel.path
                        and peak.path
                        and (
                            peak.demand is None
                            or travel.demand is None
                            or peak.demand > travel.demand
                            or peak.travel is None
                            or travel.travel is None
                            or (
                                peak.travel < travel.travel
                                and not math.isclose(
                                    peak.travel,
                                    travel.travel,
                                    rel_tol=1e-12,
                                    abs_tol=1e-12,
                                )
                            )
                        )
                    ):
                        raise ValueError("sampled load/travel dominance check failed")
                    for objective, result in (("travel", travel), ("load", peak)):
                        travel_load.append(
                            {
                                "arm_id": name,
                                "domain": domain,
                                "objective": objective,
                                "status": result.status,
                                "value": result.travel
                                if objective == "travel"
                                else result.capacity,
                                "travel": result.travel,
                                "demand": result.demand,
                                "capacity": result.capacity,
                                "capacity_status": result.capacity_status,
                                "vertices": len(result.path),
                            }
                        )
                        if retain_paths and config.get("study_id") == P05A_STUDY_ID:
                            travel_load[-1]["evaluated_edge_samples"] = edge_n
                            travel_load[-1]["safe_request_load"] = (
                                result.safe_request_load
                            )
                        if retain_paths:
                            travel_load[-1].update(
                                _sampled_path_operands(
                                    arrays,
                                    i,
                                    result,
                                    index_order,
                                    sorted_keys,
                                    sampled_direction_policy=sampled_direction_policy,
                                )
                            )
                    codes = arrays["edge_bound_status"][i]
                    if domain == HISTORICAL_DOMAIN_ID:
                        codes = codes[arrays["b_edges"]]
                    certificate_counts.append(
                        {
                            "arm_id": name,
                            "domain": domain,
                            "counts": {
                                code.name.lower(): int(np.count_nonzero(codes == code))
                                for code in EdgeBoundStatus
                            },
                        }
                    )
                    del graph
            measured["route_attempts"] = len(travel_load)

    with _meter_phase("fixed_and_timed_loss", identifier, timings, emit) as measured:
        physical_loss = evaluate_loss_task(
            arrays,
            arms,
            task,
            config,
            edge_n=edge_n,
            ticks=ticks,
            sensitivities=False,
            timelines=False,
            emit=emit,
            timing_engine=(timing_engine or StreamedTiming())
            if ticks is not None and (sampled_direction_policy or not primary)
            else None,
            primary_loss=primary,
        )
        fixed, timed = _loss_observations(
            physical_loss,
            arm_ids,
            timed_expected=ticks is not None,
            primary_expected=primary,
            q=arrays["q"] if retain_paths else None,
        )
        measured["fixed_attempts"] = len(fixed)
        measured["timed_attempts"] = len(timed)
        measured["actual_timed_relaxations"] = sum(
            item["attempted_relaxations"] for item in timed
        )

    return travel_load + fixed, timed, certificate_counts


def _observation(
    case_id: str,
    bank_id: str,
    task: IntegratedMotionTask,
    arms: Sequence[str],
    timings: list[dict[str, Any]],
    *,
    grid_n: int,
    edge_n: int,
    ticks: int | None,
    routes: list[dict[str, Any]],
    timed: list[dict[str, Any]],
    certificate_counts: list[dict[str, Any]],
    schema: str = PROBE_SCHEMA,
    scope: str = "physical_qualification_probe",
) -> dict[str, Any]:
    return {
        "schema_version": schema,
        "scope": scope,
        "status": "completed",
        "case_id": case_id,
        "bank_id": bank_id,
        "task_id": task.task_id,
        "resolution": {
            "grid_n": grid_n,
            "edge_n_samples": edge_n,
            "timed_ticks": ticks,
        },
        "coverage": _ASSURANCE,
        "arms": list(arms),
        "domains": list(_DOMAINS),
        "task": {
            "q_start": task.q_start,
            "q_goal": task.q_goal,
            "direction": task.direction,
        },
        "phase_measurements": timings,
        "route_results": routes,
        "timed_results": timed,
        "edge_certificate_counts": certificate_counts,
    }


def run_calibration_probe(
    repo: Path,
    protocol: PlanarProtocol,
    case_id: str,
    bank_id: str,
    task_id: str,
    *,
    grid_n: int,
    edge_n: int,
    ticks: int,
    emit: Emit,
    work: TimingWorkContract | None = None,
    dimensions: VerifiedGraphDimensions | None = None,
) -> dict[str, Any]:
    """Compute one real case/task/setting across the frozen arms and domains.

    The caller supplies the guarded resource envelope and publication. There
    is no filesystem writing here. An interrupted probe yields no completed
    result row, and the external event journal identifies unfinished work.
    """
    if work is not None:
        work.check_input(case_id, bank_id, task_id, grid_n, edge_n, ticks)
        if protocol.config.get("study_id") != P05A_STUDY_ID:
            raise ValueError("P05A bounded work requires the candidate protocol")
        work.check_model(nominal_loss_model(protocol.config))
    task = _probe_task(
        protocol,
        case_id,
        bank_id,
        task_id,
        grid_n=grid_n,
        edge_n=edge_n,
        ticks=ticks,
    )
    identifier = f"{case_id}/{bank_id}/{task_id}/{grid_n}.{edge_n}.{ticks}"

    timings: list[dict[str, Any]] = []
    geometry, lattice = _cold_lattice(
        repo,
        protocol,
        case_id,
        grid_n=grid_n,
        edge_n=edge_n,
        identifier=identifier,
        timings=timings,
        emit=emit,
    )
    arms = geometry.arms
    direction = np.asarray([task.direction], dtype=np.float64)
    bounds = _direction_bounds(
        arms,
        lattice,
        direction,
        edge_n=edge_n,
        identifier=identifier,
        timings=timings,
        emit=emit,
    )
    arrays = _attached_arrays(
        lattice,
        arms,
        bounds,
        direction,
        task,
        edge_n=edge_n,
        identifier=identifier,
        timings=timings,
        emit=emit,
    )
    candidate = protocol.config.get("study_id") == P05A_STUDY_ID
    measured = (
        _measured_graph(geometry, lattice, arrays, bank_id=bank_id, task=task)
        if candidate
        else None
    )
    if dimensions is not None:
        verify_runtime_dimensions(
            dimensions,
            nodes=len(arrays["q"]),
            directed_edges=len(arrays["directed_edges"]),
        )
    if work is not None and (
        measured is None or measured["sha256"] != work.graph_sha256
    ):
        raise ValueError("P05A diagnostic graph changed before solving")
    del bounds, lattice
    routes, timed, certificates = _evaluate_arrays(
        arrays,
        arms,
        task,
        protocol.config,
        edge_n=edge_n,
        ticks=ticks,
        identifier=identifier,
        timings=timings,
        emit=emit,
        retain_paths=candidate,
        timing_engine=work.producer if work is not None else None,
    )
    observation = _observation(
        case_id,
        bank_id,
        task,
        tuple(arms),
        timings,
        grid_n=grid_n,
        edge_n=edge_n,
        ticks=ticks,
        routes=routes,
        timed=timed,
        certificate_counts=certificates,
    )
    if measured is not None:
        observation["schema_version"] = P05A_OBSERVATION_SCHEMA
        observation["measured_graph"] = measured
    return observation


def iter_calibration_case(
    repo: Path,
    protocol: PlanarProtocol,
    case_id: str,
    *,
    grid_n: int,
    edge_n: int,
    ticks: int | None,
    emit: Emit,
    scope: str = "calibration",
    include_timed: bool = True,
    include_primary: bool = True,
    work_contracts: Mapping[tuple[str, str, str], TimingWorkContract] | None = None,
    finite_family: str | None = None,
    finite_fixture: bool = False,
) -> Iterator[dict[str, Any]]:
    """Yield frozen task observations from one shared cold case and setting.

    Tasks sharing an exact world direction reuse a single direction's
    certificate table. The cold lattice and each directional setup are
    charged once. Timing applies to the fixed smoke tasks during calibration.
    Deterministic execution uses the setting admitted by its caller.
    """
    if scope not in {"calibration", "deterministic"}:
        raise ValueError("expected calibration or deterministic scope")
    if scope == "deterministic" and include_timed:
        raise ValueError("deterministic scope excludes timed diagnostics")
    if not include_primary and not include_timed:
        raise ValueError("batch requires at least one work family")
    config = protocol.config
    candidate = config.get("study_id") == P05A_STUDY_ID
    scopes = config["matrix"]["scopes"]
    roster = scopes[scope]
    if case_id not in roster["case_ids"]:
        raise ValueError(f"case lies outside the frozen {scope} inventory")
    if finite_family is not None:
        if scope != "calibration":
            raise ValueError("finite roster requires the frozen calibration inputs")
        selected = check_dispatch(
            protocol,
            finite_family,
            (grid_n, edge_n, ticks, case_id),
            fixture=finite_fixture,
            primary=include_primary,
            timed=include_timed,
            work=work_contracts,
        )
    else:
        if finite_fixture or ticks is None:
            raise ValueError("legacy calibration requires its original clock")
        selected = None
        _frozen_setting(
            protocol, grid_n, edge_n, ticks, single_axis=(scope == "calibration")
        )
    timing_scope = config["p04_losses"]["timed_sensitivity"]["scope"]
    timed_tasks = (
        {
            (bank, task_id)
            for bank, ids in scopes[timing_scope]["task_ids_by_bank"].items()
            for task_id in ids
        }
        if include_timed
        else set()
    )
    wanted = timed_tasks | (
        {
            (bank, task_id)
            for bank, ids in roster["task_ids_by_bank"].items()
            for task_id in ids
        }
        if include_primary
        else set()
    )
    if selected is not None:
        if not selected.issubset(wanted):
            raise ValueError("finite tasks lie outside the frozen matrix")
        wanted.intersection_update(selected)
        timed_tasks.intersection_update(selected)
    groups: dict[tuple[float, float], list[tuple[str, IntegratedMotionTask]]] = {}
    found = set()
    for bank in protocol.task_bank["banks"]:
        bank_id = bank["bank_id"]
        for row in bank["tasks"]:
            key = (bank_id, row["task_id"])
            if key in wanted:
                if key in found:
                    raise ValueError("duplicate task in frozen probe inventory")
                found.add(key)
                task = IntegratedMotionTask.from_bank_row(row)
                groups.setdefault(task.direction, []).append((bank_id, task))
    if not wanted or found != wanted:
        raise ValueError("incomplete frozen probe inventory")

    identifier = f"{scope}/{case_id}/{grid_n}.{edge_n}.{ticks}"
    cold_phases: list[dict[str, Any]] = []
    geometry, lattice = _cold_lattice(
        repo,
        protocol,
        case_id,
        grid_n=grid_n,
        edge_n=edge_n,
        identifier=identifier,
        timings=cold_phases,
        emit=emit,
    )
    arms = geometry.arms
    for direction_index, (world_direction, group) in enumerate(groups.items()):
        direction = np.asarray([world_direction], dtype=np.float64)
        phases = cold_phases
        cold_phases = []
        direction_prefix = f"{identifier}/direction_{direction_index:02d}"
        bounds = (
            _direction_bounds(
                arms,
                lattice,
                direction,
                edge_n=edge_n,
                identifier=direction_prefix,
                timings=phases,
                emit=emit,
            )
            if include_primary
            else None
        )
        for bank_id, task in group:
            task_prefix = f"{identifier}/{bank_id}/{task.task_id}"
            arrays = _attached_arrays(
                lattice,
                arms,
                bounds,
                direction,
                task,
                edge_n=edge_n,
                identifier=task_prefix,
                timings=phases,
                emit=emit,
            )
            timed_ticks = ticks if (bank_id, task.task_id) in timed_tasks else None
            contract = None
            if timed_ticks is not None and work_contracts is not None:
                contract = work_contracts[case_id, bank_id, task.task_id]
                contract.check_input(
                    case_id, bank_id, task.task_id, grid_n, edge_n, timed_ticks
                )
                contract.check_model(nominal_loss_model(config))
                identity = _measured_graph(
                    geometry, lattice, arrays, bank_id=bank_id, task=task
                )
                if contract.graph_sha256 != identity["sha256"]:
                    raise ValueError("P05A batch graph differs from work contract")
            routes, timed, certificates = _evaluate_arrays(
                arrays,
                arms,
                task,
                config,
                edge_n=edge_n,
                ticks=timed_ticks,
                identifier=task_prefix,
                timings=phases,
                emit=emit,
                retain_paths=True,
                primary=include_primary,
                timing_engine=contract.producer if contract is not None else None,
            )
            measured = (
                _measured_graph(geometry, lattice, arrays, bank_id=bank_id, task=task)
                if candidate
                else None
            )
            del arrays
            observation = _observation(
                case_id,
                bank_id,
                task,
                tuple(arms),
                phases,
                grid_n=grid_n,
                edge_n=edge_n,
                ticks=ticks,
                routes=routes,
                timed=timed,
                certificate_counts=certificates,
                schema=P05A_OBSERVATION_SCHEMA if candidate else CALIBRATION_SCHEMA,
                scope=scope,
            )
            if finite_family is not None:
                observation["scope"] = f"finite_{finite_family}"
                observation["coverage"] = finite_coverage(finite_family)
            if measured is not None:
                observation["measured_graph"] = measured
            observation["task"].update({"x_start": task.x_start, "x_goal": task.x_goal})
            observation["primary_applicable"] = include_primary
            observation["timing_applicable"] = timed_ticks is not None
            observation["shared_preparation"] = {
                "case_stage": f"{identifier}/cold_lattice",
                "direction_stage": f"{direction_prefix}/direction_bounds"
                if include_primary
                else None,
            }
            phases = []
            yield observation
        del bounds
