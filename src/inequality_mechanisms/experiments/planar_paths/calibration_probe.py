"""Measure one authentic planar workload before opening a larger run."""

from __future__ import annotations

import math
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.experiments.planar_paths.load_lattice import (
    attach_task,
    build_nested_lattice,
)
from inequality_mechanisms.experiments.planar_paths.load_study import (
    _bound_block,
    _require_same_optimum,
    build_task_force_arrays,
    graph_from_arrays,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import evaluate_loss_task
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    PlanarProtocol,
)
from inequality_mechanisms.experiments.planar_paths.study_run import Emit
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.metrics.edge_force_bounds import EdgeBoundStatus
from inequality_mechanisms.search.widest import (
    solve_load_travel,
    threshold_oracle,
    threshold_route,
)

PROBE_SCHEMA = "planar.paths.p05.qualification_probe.v1"
_DOMAINS = (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
_ASSURANCE = {
    "geometry": "cold nested paired lattice and exact mounted task attachments",
    "travel_load": "sampled represented graph with independent load threshold oracle",
    "loss": "nominal fixed-feed loss and matched-feasible models",
    "timing": "exact horizon with charged waits and without waits",
}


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
    numerics = protocol.config["numerics"]
    anchor = numerics["calibration_reference"]
    ladder = (
        (grid_n, numerics["grid_ladder"], anchor["grid_n"]),
        (edge_n, numerics["edge_samples_ladder"], anchor["edge_samples"]),
        (ticks, numerics["timed_ticks_ladder"], anchor["timed_ticks"]),
    )
    if (
        any(
            type(setting) is not int or setting not in values
            for setting, values, _ in ladder
        )
        or sum(setting != reference for setting, _, reference in ladder) > 1
    ):
        raise ValueError("probe settings must be on one frozen refinement axis")
    return IntegratedMotionTask.from_bank_row(
        next(
            task
            for task_bank in protocol.task_bank["banks"]
            if task_bank["bank_id"] == bank
            for task in task_bank["tasks"]
            if task["task_id"] == task_id
        )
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
        if set(row["timed"]) != {"with_waits", "no_waits"}:
            raise ValueError("qualification probe has an incomplete timing pair")
        for mode, outcome in row["timed"].items():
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
    return fixed, timed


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
) -> dict[str, Any]:
    """Compute one real case/task/setting across the frozen arms and domains.

    The caller supplies the guarded resource envelope and publication. There
    is no filesystem writing here. An interrupted probe yields no completed
    result row, and the external event journal identifies unfinished work.
    """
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
    config = protocol.config
    arm_ids = tuple(config["matrix"]["arm_ids"])
    timings: list[dict[str, Any]] = []
    full = protocol.domain(case_id, FULL_DOMAIN_ID)

    with _meter_phase("cold_lattice", identifier, timings, emit) as measured:
        registry = load_frozen_v3_6d_registry(repo_root=repo)
        selected = next(
            case
            for case in realize_mounted_cases(registry)
            if case.case.case_id == case_id
        )
        l1, l2 = config["robot"]["links"]
        named = arms_for_realized(selected, L1=l1, L2=l2)
        arms = {name: named[name] for name in arm_ids}
        lattice = build_nested_lattice(
            arms,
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

    direction = np.asarray([task.direction], dtype=np.float64)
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

    with _meter_phase("exact_attachments", identifier, timings, emit) as measured:
        query = attach_task(lattice, arms, task)
        arrays = build_task_force_arrays(
            query,
            arms,
            bounds,
            0,
            direction,
            n_base_edges=base_edge_count,
            n_base_nodes=node_count,
            n=edge_n,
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
    del bounds, query, lattice

    start, goal = map(int, arrays["endpoints"])
    travel_load: list[dict[str, Any]] = []
    certificate_counts = []
    with _meter_phase("sampled_travel_load", identifier, timings, emit) as measured:
        for i, name in enumerate(arm_ids):
            for domain in _DOMAINS:
                graph = graph_from_arrays(arrays, i, domain)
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
        )
        fixed, timed = _loss_observations(physical_loss, arm_ids)
        measured["fixed_attempts"] = len(fixed)
        measured["timed_attempts"] = len(timed)
        measured["actual_timed_relaxations"] = sum(
            item["attempted_relaxations"] for item in timed
        )

    return {
        "schema_version": PROBE_SCHEMA,
        "scope": "physical_qualification_probe",
        "status": "completed",
        "case_id": case_id,
        "bank_id": bank_id,
        "task_id": task_id,
        "resolution": {
            "grid_n": grid_n,
            "edge_n_samples": edge_n,
            "timed_ticks": ticks,
        },
        "coverage": _ASSURANCE,
        "arms": list(arm_ids),
        "domains": list(_DOMAINS),
        "task": {
            "q_start": task.q_start,
            "q_goal": task.q_goal,
            "direction": task.direction,
        },
        "phase_measurements": timings,
        "route_results": travel_load + fixed,
        "timed_results": timed,
        "edge_certificate_counts": certificate_counts,
    }
