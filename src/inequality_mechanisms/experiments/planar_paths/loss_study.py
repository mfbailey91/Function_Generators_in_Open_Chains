"""P04 dimensionless loss and timing on the inherited paired travel graph."""

from __future__ import annotations

import math
import resource
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path
from typing import Any

import numpy as np
from scipy.sparse import csr_matrix  # type: ignore[import-untyped]
from scipy.sparse.csgraph import dijkstra  # type: ignore[import-untyped]

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    verify_study_package,
)
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.load_study import (
    LOAD_RUN_ID,
    Arrays,
    load_shards,
    load_tasks,
)
from inequality_mechanisms.experiments.planar_paths.mounted_batch import lift_mounted_q
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import P05A_STUDY_ID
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
from inequality_mechanisms.experiments.planar_paths.travel_metrics import _q_geometry
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    IntegratedMotionTask,
    snapshot_at_shared_q,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossConstraints,
    LossEvaluation,
    LossModel,
    LossStatus,
    prepare_loss_constraints_many,
    prepare_loss_edges,
)
from inequality_mechanisms.metrics.velocity import velocity_capability_from_snapshot
from inequality_mechanisms.search.timed_paths import (
    FloatArray,
    IndexArray,
    Mask,
    TimedPathResult,
    solve_timed_path,
    timed_work_cardinality,
)
from inequality_mechanisms.search.timed_paths_streaming import (
    solve_timed_path_streaming,
    streaming_memory,
)
from inequality_mechanisms.search.widest import (
    DemandEdge,
    DemandGraph,
    solve_load_travel,
)

LOSS_RUN_ID = "p04_loss_fixtures_v1"
LOSS_SCHEMA = "planar.paths.p04.quasistatic.v1"
DOMAINS = (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
STUDY_SCENARIOS = (
    "nominal",
    "load_zero",
    "load_high",
    "drag_zero",
    "feed_double",
    "reverse",
)


def loss_shards(protocol: PlanarProtocol) -> dict[str, str]:
    return {
        key: path.replace("/results.json", "/loss.json")
        for key, path in load_shards(protocol).items()
        if key.endswith("/results")
    } | {"summary": "summary.json", "controls": "controls.json"}


def _statuses(evaluated: LossEvaluation) -> dict[str, int]:
    return {
        item.name.lower(): int(np.count_nonzero(evaluated.status == item))
        for item in LossStatus
    }


def _available(status: Any) -> Any:
    return status == LossStatus.CERTIFIED_FEASIBLE


def _unknown(status: Any) -> Any:
    return np.isin(
        status,
        (
            LossStatus.UNRESOLVED_LIMIT,
            LossStatus.UNRESOLVED_BRANCH,
            LossStatus.POWER_BALANCE_UNRESOLVED,
        ),
    )


def _shortest(
    n: int,
    edges: Any,
    weights: Any,
    allowed: Any,
    start: int,
    goal: int,
) -> tuple[float, tuple[int, ...]] | None:
    if start == goal:
        return 0.0, (start,)
    taken = edges[allowed]
    matrix = csr_matrix(
        (weights[allowed], (taken[:, 0], taken[:, 1])),
        shape=(n, n),
    )
    costs, previous = dijkstra(
        matrix, directed=True, indices=start, return_predecessors=True
    )
    if not math.isfinite(costs[goal]):
        return None
    path = [goal]
    while path[-1] != start:
        node = int(previous[path[-1]])
        if node < 0 or len(path) >= n:
            raise ValueError("Invalid loss shortest-path predecessor")
        path.append(node)
    return float(costs[goal]), tuple(reversed(path))


def _totals(
    evaluated: LossEvaluation,
    selected: list[int],
    times: Any,
    travel: Any,
) -> dict[str, Any]:
    copper, drag, shaft, external = (
        math.fsum(float(v) for v in getattr(evaluated, field)[selected])
        for field in ("copper", "drag", "shaft_work", "external_work")
    )
    return {
        "loss": copper + drag,
        "copper": copper,
        "drag": drag,
        "shaft_work": shaft,
        "external_work": external,
        "power_residual": shaft - external - drag,
        "actuator_travel": math.fsum(float(v) for v in travel[selected]),
        "duration": math.fsum(float(v) for v in times[selected]),
        "effort_upper": np.max(
            evaluated.effort_upper[selected], axis=0, initial=0.0
        ).tolist(),
        "rate_upper": np.max(
            evaluated.rate_upper[selected], axis=0, initial=0.0
        ).tolist(),
    }


def _path_data(
    path: tuple[int, ...],
    edge_index: Mapping[tuple[int, int], int],
    evaluated: LossEvaluation,
    times: Any,
    travel: Any,
    q: Any,
) -> dict[str, Any]:
    indices = [edge_index[a, b] for a, b in zip(path, path[1:])]
    return {
        "path": list(path),
        "edge_indices": indices,
        "q_vertices": q[list(path)].tolist(),
        **_totals(evaluated, indices, times, travel),
    }


def _timeline(
    arm: AtlasArm,
    path: dict[str, Any],
    durations: Any,
    model: LossModel,
    direction: tuple[float, float],
) -> dict[str, Any]:
    vertices = np.asarray(path["q_vertices"], dtype=float)
    if len(vertices) == 1:
        return {"status": "zero_motion", "samples": [], "elapsed_thirds": []}
    elapsed = 0.0
    samples = []
    robot = arm.robot.kinematic_model
    assert isinstance(robot, Planar2R)
    d = np.asarray(direction)
    for a, b, dt in zip(
        vertices[:-1], vertices[1:], durations[path["edge_indices"]], strict=True
    ):
        dq = b - a
        points = a + np.arange(1, 8, 2)[:, None] * dq / 8
        x, jac = _q_geometry(robot, points)
        lift = lift_mounted_q(arm.branch, points)
        if not np.all(lift.valid) or dt <= 0:
            raise ValueError("P04 route timeline could not replay the mounted motion")
        rate = (dq / dt) / lift.diagonal_g
        force_effort = (
            np.einsum("nxu,x->nu", jac, d) * lift.diagonal_g * model.force_magnitude
        )
        effort = force_effort + np.asarray(model.drag) * rate
        velocities = np.einsum("nxq,q->nx", jac, dq / dt)
        for i, (point, position) in enumerate(zip(points, x, strict=True)):
            snap = snapshot_at_shared_q(
                arm.robot,
                q=(float(point[0]), float(point[1])),
                x=(float(position[0]), float(position[1])),
            )
            speed = velocity_capability_from_snapshot(
                snap,
                rate_limits=model.rate_limits,
                directions={"load": direction},
            )
            samples.append(
                {
                    "t": elapsed + dt * (2 * i + 1) / 8,
                    "t_left": elapsed + dt * i / 4,
                    "t_right": elapsed + dt * (i + 1) / 4,
                    "q": point.tolist(),
                    "u": lift.u[i].tolist(),
                    "x": position.tolist(),
                    "gain": lift.diagonal_g[i].tolist(),
                    "zero_rate_joint_torque_capacity": (
                        np.asarray(model.effort_limits) / abs(lift.diagonal_g[i])
                    ).tolist(),
                    "motor_effort": effort[i].tolist(),
                    "shaft_velocity": rate[i].tolist(),
                    "shaft_power": (effort[i] * rate[i]).tolist(),
                    "tip_speed": float(np.linalg.norm(velocities[i])),
                    "available_task_direction_speed": speed.directional_ray_speed[
                        "load"
                    ],
                    "speed_status": speed.direction_status["load"],
                }
            )
        elapsed += float(dt)
    thirds = []
    for a, b in ((0, elapsed / 3), (2 * elapsed / 3, elapsed)):
        weights = [
            max(0.0, min(b, row["t_right"]) - max(a, row["t_left"])) for row in samples
        ]
        stat = {}
        for key in (
            "motor_effort",
            "zero_rate_joint_torque_capacity",
            "shaft_velocity",
            "shaft_power",
            "tip_speed",
            "available_task_direction_speed",
            "gain",
        ):
            valid = [
                (row[key], weight)
                for row, weight in zip(samples, weights, strict=True)
                if row[key] is not None and weight > 0
            ]
            stat[key] = (
                np.average(
                    [item[0] for item in valid],
                    weights=[item[1] for item in valid],
                    axis=0,
                ).tolist()
                if valid
                else None
            )
        thirds.append({"time_interval": [a, b], "duration_weighted_sample_means": stat})
    return {
        "status": "exploratory_sampled",
        "available_speed_scope": "actuator_rate_box",
        "samples": samples,
        "elapsed_thirds": thirds,
    }


def _fixed_routes(
    arrays: Arrays,
    arm_index: int,
    domain: str,
    start: int,
    goal: int,
    evaluated: LossEvaluation,
    duration: Any,
    *,
    include_matched: bool,
    sampled_direction_policy: bool,
) -> dict[str, Any]:
    n, edges = len(arrays["q"]), arrays["directed_edges"]
    domain_mask = (
        arrays["b_edges"]
        if domain == HISTORICAL_DOMAIN_ID
        else np.ones(len(edges), dtype=bool)
    )
    valid = domain_mask & _available(evaluated.status)
    unknown = domain_mask & _unknown(evaluated.status)
    opt = _shortest(n, edges, evaluated.total, valid, start, goal)
    # An unresolved edge may improve the represented quadrature objective.
    reliable = valid | (evaluated.status == LossStatus.UNRESOLVED_LIMIT)
    optimistic_weights = np.where(
        reliable & np.isfinite(evaluated.total), evaluated.total, 0.0
    )
    potential = _shortest(n, edges, optimistic_weights, valid | unknown, start, goal)
    status = (
        "infeasible"
        if potential is None
        else "unresolved_feasibility"
        if opt is None
        else "unresolved_optimum"
        if potential[0] < opt[0]
        else "success"
    )
    index = {(int(a), int(b)): i for i, (a, b) in enumerate(edges)}
    travel = arrays["travel"][arm_index]
    result: dict[str, Any] = {
        "status": status,
        "loss_route": _path_data(
            opt[1], index, evaluated, duration, travel, arrays["q"]
        )
        if opt is not None
        else None,
        "optimistic_loss": potential[0] if potential is not None else None,
        "edge_status_counts": {
            item.name.lower(): int(
                np.count_nonzero(domain_mask & (evaluated.status == item))
            )
            for item in LossStatus
        },
    }
    if include_matched and opt is not None:
        travel_opt = _shortest(n, edges, travel, valid, start, goal)
        assert travel_opt is not None
        vertices = [0.0 if good else None for good in arrays["node_valid"]]
        for endpoint in (start, goal):
            vertices[endpoint] = float(arrays["node_nominal"][arm_index, endpoint])
        nominal = arrays["nominal"][arm_index]
        graph = DemandGraph(
            vertices,
            (
                DemandEdge(
                    int(edges[i, 0]),
                    int(edges[i, 1]),
                    float(travel[i]),
                    float(nominal[i]),
                )
                for i in np.flatnonzero(valid)
            ),
            sampled_direction_policy=sampled_direction_policy,
        )
        load_opt = solve_load_travel(graph, start, goal)
        if not load_opt.path:
            raise ValueError("Matched P04 feasible graph omitted a certified loss path")
        controls = {
            "travel": _path_data(
                travel_opt[1], index, evaluated, duration, travel, arrays["q"]
            ),
            "load": _path_data(
                load_opt.path, index, evaluated, duration, travel, arrays["q"]
            )
            | {"minimum_capacity": load_opt.capacity},
        }
        if sampled_direction_policy:
            controls["load"]["capacity_status"] = load_opt.capacity_status
        assert result["loss_route"] is not None
        if any(
            path["loss"] < result["loss_route"]["loss"] - 1e-12
            for path in controls.values()
        ):
            raise ValueError("Matched-feasible P04 route beats the loss optimum")
        result["matched_feasible_controls"] = controls
    return result


def _timed_inputs(
    constraints: LossConstraints, wait: LossConstraints, dt: float, ticks: int
) -> tuple[Any, Any, Any, Any]:
    costs = np.full((len(constraints.edges.joint_length), ticks), math.inf)
    unknown = np.zeros_like(costs, dtype=bool)
    for tick in range(1, ticks + 1):
        ev = constraints.evaluate(dt * tick)
        costs[:, tick - 1] = np.where(
            (_available(ev.status) | (ev.status == LossStatus.UNRESOLVED_LIMIT))
            & np.isfinite(ev.total),
            ev.total,
            math.inf,
        )
        unknown[:, tick - 1] = _unknown(ev.status)
    ev = wait.evaluate(dt)
    waits = np.where(
        (_available(ev.status) | (ev.status == LossStatus.UNRESOLVED_LIMIT))
        & np.isfinite(ev.total),
        ev.total,
        math.inf,
    )
    return costs, unknown, waits, _unknown(ev.status)


@dataclass(frozen=True, slots=True)
class StreamedTiming:
    """P05A development settings, exclusive of a run or funding decision."""

    edge_block_size: int = 1024
    cache_bytes: int = 16 * 1024**2
    solver_ceiling_bytes: int = 768 * 1024**2
    max_relaxations: int | None = None
    max_duration_cells: int | None = None


def _timing_event(emit: Emit | None, phase: str, **data: Any) -> None:
    if emit is not None:
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        emit(
            {
                "event": "streaming_loss_phase",
                "phase": phase,
                "worker_cpu_seconds": time.process_time(),
                "worker_peak_rss_bytes": rss
                * (1 if sys.platform == "darwin" else 1024),
                **data,
            }
        )


def _loss_storage(constraints: LossConstraints) -> int:
    """Count the actual binary arrays held by one streamed model envelope."""
    return sum(
        getattr(owner, item.name).nbytes
        for owner in (constraints, constraints.edges)
        for item in fields(owner)
        if isinstance(getattr(owner, item.name), np.ndarray)
    )


def _timeout_cost(
    constraints: LossConstraints, dt: float, indices: IndexArray | None = None
) -> tuple[FloatArray, Mask]:
    ev = constraints.evaluate(dt, indices=indices)
    losses = np.where(
        (_available(ev.status) | (ev.status == LossStatus.UNRESOLVED_LIMIT))
        & np.isfinite(ev.total),
        ev.total,
        math.inf,
    )
    return losses, _unknown(ev.status)


def _candidate_timing_status(
    solved: TimedPathResult, structural: Mapping[str, Any]
) -> dict[str, Any]:
    """Separate a structural miss, constraint failure and unresolved optimum."""
    hops = structural["minimum_hops"]
    certified = solved.loss is not None
    optimistic = solved.optimistic_loss is not None
    if hops is None:
        reason = "structurally_disconnected"
    elif structural["structural_tick_shortage"]:
        reason = "structural_tick_shortage"
    elif solved.status == "infeasible":
        reason = "proven_constraint_failure"
    elif solved.status == "budget_exhausted":
        reason = "work_censored_with_incumbent" if certified else "work_censored"
    elif solved.status == "unresolved":
        reason = "certified_incumbent" if certified else "unresolved_feasibility"
    else:
        reason = "certified_optimum"
    return {
        "reason": reason,
        "optimistic_minimum_hops": hops,
        "structurally_eligible_edges": structural["structurally_eligible_edges"],
        "certified_exact_horizon": (
            None if solved.status == "budget_exhausted" and not certified else certified
        ),
        "optimistic_exact_horizon": (
            None
            if solved.status == "budget_exhausted" and not certified
            else optimistic or certified
        ),
    }


def _timed_routes(
    arrays: Arrays,
    prepared: LossConstraints,
    wait: LossConstraints,
    *,
    domain: str,
    dt: float,
    ticks: int,
    timed: tuple[Any, Any, Any, Any] | None,
    arm_index: int,
    arm_id: str | None = None,
    streaming: StreamedTiming | None = None,
    evaluated_edge_samples: int | None = None,
    emit: Emit | None = None,
) -> dict[str, Any]:
    start, goal = map(int, arrays["endpoints"])
    edges = arrays["directed_edges"]
    edge_ids = (
        np.flatnonzero(arrays["b_edges"])
        if domain == HISTORICAL_DOMAIN_ID
        else np.arange(len(edges))
    )
    nodes = (
        arrays["node_valid"] & arrays["b_nodes"]
        if domain == HISTORICAL_DOMAIN_ID
        else arrays["node_valid"]
    )
    if streaming is None:
        assert timed is not None
        wait_values, wait_mask = timed[2:]
        waits, wait_unknown = np.where(nodes, wait_values, math.inf), wait_mask & nodes
    else:
        block_size = streaming.edge_block_size
        if block_size <= 0:
            raise ValueError("streamed wait preparation requires a positive block size")
        waits = np.full(len(nodes), math.inf)
        wait_unknown = np.zeros(len(nodes), dtype=np.bool_)
        attempted = computed = 0
        try:
            for start_index in range(0, len(nodes), block_size):
                stop_index = min(start_index + block_size, len(nodes))
                idx = np.arange(start_index, stop_index, dtype=np.int64)
                attempted += len(idx)
                costs, unresolved = _timeout_cost(wait, dt, idx)
                allowed = nodes[start_index:stop_index]
                # Mask this owned block before populating the persistent wait table.
                np.copyto(costs, math.inf, where=~allowed)
                np.logical_and(unresolved, allowed, out=unresolved)
                waits[start_index:stop_index] = costs
                wait_unknown[start_index:stop_index] = unresolved
                computed += len(idx)
        finally:
            _timing_event(
                emit,
                "wait_cost_preparation",
                arm_id=arm_id,
                domain=domain,
                wait_cells_attempted=attempted,
                wait_cells_evaluated=computed,
                completed=computed == len(nodes),
                block_size=block_size,
            )
    historical = domain == HISTORICAL_DOMAIN_ID
    results = {}
    for allow in (True, False):
        structural: dict[str, Any] = {}
        if streaming is None:
            assert timed is not None
            solved = solve_timed_path(
                len(nodes),
                edges[edge_ids],
                timed[0][edge_ids],
                start,
                goal,
                wait_loss=waits if allow else None,
                move_unresolved=timed[1][edge_ids],
                wait_unresolved=wait_unknown if allow else None,
            )
        else:

            def cost_block(
                indices: IndexArray, duration: int
            ) -> tuple[FloatArray, Mask]:
                physical_indices = edge_ids[indices] if historical else indices
                return _timeout_cost(prepared, dt * duration, physical_indices)

            pass_name = "with_waits" if allow else "no_waits"

            def relay(event: dict[str, Any]) -> None:
                if event["event"] == "timing_topology":
                    structural.update(event)
                _timing_event(
                    emit,
                    event["event"],
                    domain=domain,
                    arm_id=arm_id,
                    policy=pass_name,
                    details={k: v for k, v in event.items() if k != "event"},
                )

            candidate_edges = edges[edge_ids] if historical else edges
            solved = solve_timed_path_streaming(
                len(nodes),
                candidate_edges,
                ticks,
                start,
                goal,
                cost_block,
                wait_loss=waits if allow else None,
                wait_unresolved=wait_unknown if allow else None,
                edge_block_size=streaming.edge_block_size,
                cache_bytes=streaming.cache_bytes,
                max_relaxations=streaming.max_relaxations,
                max_duration_cells=streaming.max_duration_cells,
                max_working_bytes=streaming.solver_ceiling_bytes,
                emit=relay,
            )
        rec = asdict(solved)
        if streaming is not None:
            rec["p05a_reachability"] = _candidate_timing_status(solved, structural)
        if evaluated_edge_samples is not None:
            rec["evaluated_edge_samples"] = evaluated_edge_samples
        details = []
        sums = np.zeros(4)
        travel = 0.0
        attempted_wait = completed_wait = attempted_move = completed_move = 0
        replay_pass = False
        try:
            for step in solved.steps:
                duration = (step.arrival_tick - step.depart_tick) * dt
                if step.edge_index is None:
                    attempted_wait += 1
                    ev = wait.evaluate(duration, indices=np.array([step.source]))
                    completed_wait += 1
                    edge_id = None
                else:
                    attempted_move += 1
                    edge_id = int(edge_ids[step.edge_index])
                    ev = prepared.evaluate(duration, indices=np.array([edge_id]))
                    completed_move += 1
                    travel += float(arrays["travel"][arm_index, edge_id])
                if not _available(ev.status)[0] or not math.isclose(
                    float(ev.total[0]), step.loss, rel_tol=1e-12, abs_tol=1e-12
                ):
                    raise ValueError("Timed P04 witness failed directed-edge replay")
                parts = [
                    float(getattr(ev, key)[0])
                    for key in ("copper", "drag", "shaft_work", "external_work")
                ]
                sums += parts
                details.append(
                    {
                        **asdict(step),
                        "edge_index": edge_id,
                        "power_terms": parts,
                        "rate_upper": ev.rate_upper[0].tolist(),
                        "effort_upper": ev.effort_upper[0].tolist(),
                    }
                )
            replay_pass = True
        finally:
            if streaming is not None:
                _timing_event(
                    emit,
                    "timing_witness_replay",
                    domain=domain,
                    arm_id=arm_id,
                    policy=pass_name,
                    move_cells_attempted=attempted_move,
                    wait_cells_attempted=attempted_wait,
                    move_cells_evaluated=completed_move,
                    wait_cells_evaluated=completed_wait,
                    completed=replay_pass,
                )
        terms = {
            "copper": float(sums[0]),
            "drag": float(sums[1]),
            "shaft_work": float(sums[2]),
            "external_work": float(sums[3]),
            "power_residual": float(sums[2] - sums[3] - sums[1]),
        }
        rec.update(
            {
                "steps": details,
                **(terms if solved.loss is not None else dict.fromkeys(terms)),
                "actuator_travel": travel if solved.loss is not None else None,
                "move_time": solved.move_ticks * dt
                if solved.move_ticks is not None
                else None,
                "wait_time": solved.wait_ticks * dt
                if solved.wait_ticks is not None
                else None,
                "duration": dt * ticks,
                "tick_duration": dt,
                "ticks": ticks,
                "declared_one_pass_work": asdict(
                    timed_work_cardinality(
                        len(nodes),
                        len(edge_ids),
                        ticks,
                        allow_wait=allow,
                    )
                ),
            }
        )
        results["with_waits" if allow else "no_waits"] = rec
    return results


def nominal_loss_model(configuration: Mapping[str, Any]) -> LossModel:
    """Read the frozen nominal force, actuator limits and loss coefficients."""
    spec = configuration["p04_losses"]
    robot = configuration["robot"]
    return LossModel(
        force_magnitude=spec["force_magnitude"],
        winding=tuple(spec["winding_coefficients"]),
        drag=tuple(spec["viscous_coefficients"]),
        effort_limits=tuple(robot["effort_box_each_axis"]),
        rate_limits=tuple(robot["loss_model_rate_box_each_axis"]),
    )


def _stationary_point_record(
    evaluated: LossEvaluation,
    q: tuple[float, float],
    vertex: int,
    direction: tuple[float, float],
    model: LossModel,
    *,
    in_domain: bool,
) -> dict[str, Any]:
    return {
        "vertex": vertex,
        "q": list(q),
        "status": LossStatus(int(evaluated.status[0])).name.lower(),
        "in_domain": in_domain,
        "force_magnitude": model.force_magnitude,
        "world_direction": list(direction),
        "effort_limits": list(model.effort_limits),
        "effort_upper": [
            float(value) if math.isfinite(value) else None
            for value in evaluated.effort_upper[0]
        ],
    }


def stationary_point_evidence(
    arm: AtlasArm,
    q: tuple[float, float],
    vertex: int,
    direction: tuple[float, float],
    model: LossModel,
    *,
    in_domain: bool,
    edge_n: int,
) -> dict[str, Any]:
    """Recompute the zero-duration effort certificate at a trusted graph vertex."""
    point = prepare_loss_edges(arm, [q], [q], direction, edge_n_samples=edge_n)
    evaluated = point.qualify(model).evaluate(0.0)
    return _stationary_point_record(
        evaluated, q, vertex, direction, model, in_domain=in_domain
    )


def _stationary_disposition(
    point_status: LossStatus, *, in_domain: bool
) -> tuple[str, str, str]:
    """Fixed status, timing status and reason for one physical stationary point."""
    if not in_domain:
        return "infeasible", "infeasible", "stationary_endpoint_outside_domain"
    if point_status == LossStatus.CERTIFIED_FEASIBLE:
        return "zero_motion", "zero_motion", "certified_stationary"
    if point_status == LossStatus.CERTIFIED_INFEASIBLE_EFFORT:
        return "infeasible", "infeasible", "proven_stationary_effort_failure"
    return "unresolved_feasibility", "unresolved", "unresolved_stationary_effort"


def _stationary_loss(
    arrays: Arrays,
    arms: Mapping[str, AtlasArm],
    task: IntegratedMotionTask,
    scenarios: Mapping[str, tuple[LossModel, float, int, int]],
    *,
    edge_n: int,
    timed: bool,
    primary: bool,
    sensitivities: bool,
    timelines: bool,
    provenance: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Certify the actual mounted point before admitting an empty path."""
    q = arrays["q"]
    start, goal = map(int, arrays["endpoints"])
    if start != goal or not np.array_equal(q[start], task.q_start):
        raise ValueError("Stationary loss requires one exact mounted graph vertex")
    records = []
    for arm_id, arm in arms.items():
        point = prepare_loss_edges(
            arm, q[[start]], q[[start]], task.direction, edge_n_samples=edge_n
        )
        for scenario, (model, feed, vertex, _) in scenarios.items():
            if scenario != "nominal" and not sensitivities:
                continue
            evaluated = point.qualify(model).evaluate(0.0)
            point_status = LossStatus(int(evaluated.status[0]))
            exact_q = q[vertex].tolist()
            terms = _totals(evaluated, [0], evaluated.duration, np.zeros(1))
            for domain in DOMAINS:
                in_domain = all(arrays["node_valid"][[start, goal]]) and (
                    domain != HISTORICAL_DOMAIN_ID
                    or all(arrays["b_nodes"][[start, goal]])
                )
                fixed_status, timed_status, reason = _stationary_disposition(
                    point_status, in_domain=in_domain
                )
                certified = fixed_status == "zero_motion"
                evidence = _stationary_point_record(
                    evaluated,
                    task.q_start,
                    vertex,
                    task.direction,
                    model,
                    in_domain=in_domain,
                )
                row: dict[str, Any] = {
                    **provenance,
                    "arm_id": arm_id,
                    "domain": domain,
                    "scenario": scenario,
                    "stationary_point": evidence,
                }
                if primary:
                    path = (
                        {"path": [vertex], "edge_indices": [], "q_vertices": [exact_q]}
                        | terms
                        if certified
                        else None
                    )
                    row.update(
                        {
                            "status": fixed_status,
                            "reason": reason,
                            "loss_route": path,
                            "optimistic_loss": terms["loss"] if certified else None,
                            "edge_status_counts": {
                                item.name.lower(): 0 for item in LossStatus
                            },
                            "q_feed": feed,
                            "normalized_model": asdict(model),
                            "direct_output_linear": {
                                "status": point_status.name.lower(),
                                "loss": terms["loss"]
                                if point_status == LossStatus.CERTIFIED_FEASIBLE
                                else None,
                                "duration": 0.0,
                            },
                        }
                    )
                    if timelines and certified and scenario in {"nominal", "reverse"}:
                        row["torque_speed"] = {
                            "status": "zero_motion",
                            "samples": [],
                            "elapsed_thirds": [],
                        }
                if scenario == "nominal" and timed:
                    possible = timed_status != "infeasible"
                    result = {
                        **provenance,
                        "status": timed_status,
                        "reason": reason,
                        "loss": terms["loss"] if certified else None,
                        "optimistic_loss": terms["loss"] if certified else None,
                        "horizon_ticks": 0,
                        "ticks": 0,
                        "move_ticks": 0 if certified else None,
                        "wait_ticks": 0 if certified else None,
                        "attempted_relaxations": 0,
                        "steps": [],
                        "q_vertices": [exact_q] if certified else [],
                        "stationary_point": evidence,
                        "duration": 0.0,
                        "tick_duration": 0.0,
                        "move_time": 0.0 if certified else None,
                        "wait_time": 0.0 if certified else None,
                        "p05a_reachability": {
                            "reason": reason,
                            "optimistic_minimum_hops": 0,
                            "structurally_eligible_edges": 0,
                            "certified_exact_horizon": certified,
                            "optimistic_exact_horizon": possible,
                        },
                        **{
                            key: terms[key] if certified else None
                            for key in (
                                "copper",
                                "drag",
                                "shaft_work",
                                "external_work",
                                "power_residual",
                                "actuator_travel",
                            )
                        },
                    }
                    row["timed"] = {
                        mode: dict(result) for mode in ("with_waits", "no_waits")
                    }
                records.append(row)
    return records


def evaluate_loss_task(
    arrays: Arrays,
    arms: Mapping[str, AtlasArm],
    task: IntegratedMotionTask,
    configuration: Mapping[str, Any],
    *,
    edge_n: int,
    ticks: int | None,
    sensitivities: bool,
    timelines: bool,
    emit: Emit | None = None,
    unconstrained: Iterable[Mapping[str, Any]] = (),
    timing_engine: StreamedTiming | None = None,
    primary_loss: bool = True,
) -> list[dict[str, Any]]:
    if ticks is not None and (type(ticks) is not int or ticks <= 0):
        raise ValueError("Requested loss horizon must be a positive integer")
    if not primary_loss and (timing_engine is None or ticks is None or sensitivities):
        raise ValueError("timed-only loss requires the candidate engine and clock")
    spec = configuration["p04_losses"]
    model = nominal_loss_model(configuration)
    structure, q = arrays["directed_edges"], arrays["q"]
    start, goal = map(int, arrays["endpoints"])
    scenarios = {
        "nominal": (model, spec["q_feed"], start, goal),
        "load_zero": (replace(model, force_magnitude=0.0), spec["q_feed"], start, goal),
        "load_high": (replace(model, force_magnitude=0.5), spec["q_feed"], start, goal),
        "drag_zero": (replace(model, drag=(0.0, 0.0)), spec["q_feed"], start, goal),
        "feed_double": (model, 2 * spec["q_feed"], start, goal),
        "reverse": (model, spec["q_feed"], goal, start),
    }
    successor = configuration.get("study_id") == P05A_STUDY_ID
    provenance = {"evaluated_edge_samples": edge_n} if successor else {}
    evaluated_edge_samples = edge_n if successor else None
    if task.q_start == task.q_goal:
        return _stationary_loss(
            arrays,
            arms,
            task,
            scenarios,
            edge_n=edge_n,
            timed=ticks is not None,
            primary=primary_loss,
            sensitivities=sensitivities,
            timelines=timelines,
            provenance=provenance,
        )
    if start == goal:
        raise ValueError("Different physical loss endpoints share a graph vertex")
    output = []
    references = {
        (row["evaluating_arm"], row["domain"]): row["sampled"] for row in unconstrained
    }
    edge_index = (
        {tuple(map(int, edge)): j for j, edge in enumerate(structure)}
        if references
        else {}
    )
    if timing_engine is not None and ticks is not None:
        bound = streaming_memory(
            len(q),
            len(structure),
            ticks,
            edge_block_size=timing_engine.edge_block_size,
            cache_bytes=timing_engine.cache_bytes,
        )
        if bound.total_bytes > timing_engine.solver_ceiling_bytes:
            raise ValueError(
                "streaming timing working-memory estimate exceeds the ceiling"
            )
        _timing_event(
            emit,
            "adapter_preflight",
            graph_array_bytes=sum(v.nbytes for v in arrays.values()),
            declared_solver_bytes=bound.total_bytes,
            native_cost_block_scratch_allowance_bytes=2048
            * timing_engine.edge_block_size,
        )
    for i, (name, arm) in enumerate(arms.items()):
        models = (
            tuple(dict.fromkeys(item[0] for item in scenarios.values()))
            if sensitivities
            else (model,)
        )
        if timing_engine is not None:
            _timing_event(emit, "coefficient_setup_started", arm_id=name)
        prepared = prepare_loss_constraints_many(
            arm,
            q[structure[:, 0]],
            q[structure[:, 1]],
            task.direction,
            models,
            edge_n_samples=edge_n,
        )
        if emit is not None:
            emit(
                {
                    "event": "loss_coefficients_prepared",
                    "arm_id": name,
                    "edge_count": len(structure),
                    "worker_cpu_seconds": time.process_time(),
                }
            )
        timed = None
        nominal_constraints = prepared[model]
        if timing_engine is not None:
            _timing_event(
                emit,
                "coefficient_setup_completed",
                arm_id=name,
                model_envelope_bytes=_loss_storage(nominal_constraints),
            )
        wait_constraints: LossConstraints | None = None
        dt = 0.0
        if ticks is not None:
            dt = (
                spec["timed_sensitivity"]["duration_factor"]
                * math.dist(task.q_start, task.q_goal)
                / (spec["q_feed"] * ticks)
            )
            if dt <= 0.0:
                raise ValueError("Moving loss requires a positive tick duration")
            wait_constraints = prepare_loss_constraints_many(
                arm,
                q,
                q,
                task.direction,
                (model,),
                edge_n_samples=edge_n,
            )[model]
            if timing_engine is None:
                timed = _timed_inputs(nominal_constraints, wait_constraints, dt, ticks)
            else:
                _timing_event(
                    emit,
                    "wait_coefficients_prepared",
                    arm_id=name,
                    model_envelope_bytes=_loss_storage(wait_constraints),
                )
        if not primary_loss:
            assert ticks is not None and wait_constraints is not None
            for domain in DOMAINS:
                output.append(
                    {
                        **provenance,
                        "arm_id": name,
                        "domain": domain,
                        "scenario": "nominal",
                        "timed": (
                            _timed_routes(
                                arrays,
                                nominal_constraints,
                                wait_constraints,
                                domain=domain,
                                dt=dt,
                                ticks=ticks,
                                timed=None,
                                arm_index=i,
                                arm_id=name,
                                streaming=timing_engine,
                                evaluated_edge_samples=evaluated_edge_samples,
                                emit=emit,
                            )
                        ),
                    }
                )
            del prepared, nominal_constraints, wait_constraints
            continue
        for scenario, (current, feed, a, b) in scenarios.items():
            if scenario != "nominal" and not sensitivities:
                continue
            constraints = prepared[current]
            times = constraints.edges.joint_length / feed
            evaluated = constraints.evaluate(times)
            direct = prepare_loss_edges(
                arm,
                q[[a]],
                q[[b]],
                task.direction,
                edge_n_samples=edge_n,
            )
            direct_eval = direct.qualify(current).evaluate(direct.joint_length / feed)
            direct_record = {
                "status": LossStatus(int(direct_eval.status[0])).name.lower(),
                "loss": float(direct_eval.total[0])
                if np.isfinite(direct_eval.total[0])
                else None,
                "duration": float(direct_eval.duration[0]),
            }
            for domain in DOMAINS:
                record = _fixed_routes(
                    arrays,
                    i,
                    domain,
                    a,
                    b,
                    evaluated,
                    times,
                    include_matched=(scenario == "nominal"),
                    sampled_direction_policy=successor,
                )
                record.update(
                    {
                        **provenance,
                        "arm_id": name,
                        "domain": domain,
                        "scenario": scenario,
                        "q_feed": feed,
                        "normalized_model": asdict(current),
                        "direct_output_linear": direct_record,
                    }
                )
                if scenario == "nominal" and (name, domain) in references:
                    replay_checks = {}
                    reference = references[name, domain]
                    for objective, route in reference.items():
                        vertices = route["path"]
                        ids = [edge_index[u, v] for u, v in zip(vertices, vertices[1:])]
                        states = [
                            LossStatus(int(code)).name.lower()
                            for code in evaluated.status[ids]
                        ]
                        replay_checks[objective] = {
                            "p03_route": route,
                            "edge_statuses": states,
                            "certified_feasible": bool(vertices)
                            and all(_available(evaluated.status[ids])),
                        }
                    record["unconstrained_p03"] = replay_checks
                if scenario == "nominal" and ticks is not None:
                    assert wait_constraints is not None
                    record["timed"] = _timed_routes(
                        arrays,
                        nominal_constraints,
                        wait_constraints,
                        domain=domain,
                        dt=dt,
                        ticks=ticks,
                        timed=timed,
                        arm_index=i,
                        arm_id=name,
                        streaming=timing_engine,
                        evaluated_edge_samples=evaluated_edge_samples,
                        emit=emit,
                    )
                if (
                    timelines
                    and scenario in {"nominal", "reverse"}
                    and record["loss_route"] is not None
                ):
                    record["torque_speed"] = _timeline(
                        arm,
                        record["loss_route"],
                        times,
                        current,
                        task.direction,
                    )
                output.append(record)
        if timing_engine is not None:
            _timing_event(emit, "arm_loss_completed", arm_id=name)
        if timing_engine is not None or successor:
            del prepared, nominal_constraints, wait_constraints, constraints, evaluated
    return output


def loss_summary(blocks: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    fixed: Counter[tuple[str, ...]] = Counter()
    timed: Counter[tuple[str, ...]] = Counter()
    for block in blocks:
        for row in block["rows"]:
            fixed[
                (block["bank_id"], row["domain"], row["scenario"], row["status"])
            ] += 1
            for kind, result in row.get("timed", {}).items():
                timed[(block["bank_id"], row["domain"], kind, result["status"])] += 1
    return {
        "schema_version": LOSS_SCHEMA,
        "fixed_feed_attempts": sum(fixed.values()),
        "timed_attempts": sum(timed.values()),
        "fixed_feed": [
            {"group": list(k), "count": v} for k, v in sorted(fixed.items())
        ],
        "timed": [{"group": list(k), "count": v} for k, v in sorted(timed.items())],
    }


def loss_blocks(
    repo: Path,
    protocol: PlanarProtocol,
    p03_root: Path,
    *,
    emit: Emit,
    sample_task_keys: set[str] | None = None,
    timing_engine: StreamedTiming | None = None,
) -> Iterable[tuple[str, dict[str, Any]]]:
    config = protocol.config
    setup = config["numerics"]["smoke_resolution"]
    edge_n, ticks = setup["edge_samples"], setup["timed_ticks"]
    scope = config["matrix"]["scopes"]["smoke"]
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    mounted = {case.case.case_id: case for case in realize_mounted_cases(registry)}
    l1, l2 = config["robot"]["links"]
    p03_shards = load_shards(protocol)
    for case in scope["case_ids"]:
        arm_map = arms_for_realized(mounted[case], L1=l1, L2=l2)
        arms = {arm: arm_map[arm] for arm in config["matrix"]["arm_ids"]}
        for bank, tasks in load_tasks(protocol).items():
            for task in tasks:
                prefix = f"{case}/{bank}/{task.task_id}"
                if sample_task_keys is not None and prefix not in sample_task_keys:
                    continue
                emit(
                    {
                        "event": "stage_started",
                        "stage_id": prefix,
                        "worker_cpu_seconds": time.process_time(),
                    }
                )
                original = read_object(p03_root / p03_shards[f"{prefix}/results"])
                with np.load(
                    p03_root / p03_shards[f"{prefix}/graph"], allow_pickle=False
                ) as raw:
                    arrays = {name: raw[name] for name in raw.files}
                rows = evaluate_loss_task(
                    arrays,
                    arms,
                    task,
                    config,
                    edge_n=edge_n,
                    ticks=ticks,
                    sensitivities=True,
                    timelines=True,
                    emit=emit,
                    unconstrained=original["rows"],
                    timing_engine=timing_engine,
                )
                yield (
                    f"{prefix}/results",
                    {
                        "schema_version": LOSS_SCHEMA,
                        "case_id": case,
                        "bank_id": bank,
                        "task_id": task.task_id,
                        "arm_ids": list(arms),
                        "direction": task.direction,
                        "grid_n": setup["grid_n"],
                        "edge_n": edge_n,
                        "timed_ticks": ticks,
                        "rows": rows,
                    },
                )
                emit(
                    {
                        "event": "stage_completed",
                        "stage_id": prefix,
                        "worker_cpu_seconds": time.process_time(),
                    }
                )


def run_loss_study(
    repo: Path, *, controls: Callable[[Path, PlanarProtocol], dict[str, Any]]
) -> Path:
    protocol = load_planar_protocol(repo)
    p03_root, p03_manifest, receipt = verify_study_package(
        repo, LOAD_RUN_ID, load_shards(protocol)
    )

    def validate(config: Mapping[str, Any]) -> None:
        progress = read_object(repo / PACKET / "progress.json")
        stage = progress["stages"]["P03"]
        if (
            progress["current_stage"] != "P04"
            or stage["state"] != "internally_complete"
            or p03_manifest["status"] != "completed"
            or config["p03_manifest_sha256"] != receipt["manifest_sha256"]
            or any(
                sha256_file(repo / PACKET / stage[key]) != config[field]
                for key, field in (
                    ("verification", "p03_readback_sha256"),
                    ("software_gate", "p03_regression_sha256"),
                )
            )
        ):
            raise ValueError("P04 requires the exact verified P03 predecessor")
        profile = config["development_profile"]
        if sha256_file(repo / profile["path"]) != profile["sha256"]:
            raise ValueError("P04 development profile bytes changed")

    def generate(emit: Emit) -> Iterable[tuple[str, bytes]]:
        control = controls(repo, protocol)
        yield "controls", json_bytes(control)
        if control["status"] != "pass":
            raise ValueError("P04 independent mathematical fixtures failed")
        blocks = []
        for name, block in loss_blocks(repo, protocol, p03_root, emit=emit):
            yield name, json_bytes(block)
            blocks.append(block)
        yield "summary", json_bytes(loss_summary(blocks))

    return run_admitted_study(
        repo,
        LOSS_RUN_ID,
        expected=loss_shards(protocol),
        validate=validate,
        produce=generate,
    )
