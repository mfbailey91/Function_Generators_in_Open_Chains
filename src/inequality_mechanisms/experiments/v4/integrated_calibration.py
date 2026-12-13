"""Prospective V4.6 numerical calibration and finite-denominator accounting."""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from itertools import chain
from multiprocessing import get_context
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.span_cases import RealizedSpanCase
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.experiments.v4.integrated_planning import (
    build_integrated_planning_lattice,
    solve_integrated_planning,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized

GRID_LADDER = (33, 65, 129)
EDGE_SAMPLE_LADDER = (32, 64)
MAX_CALIBRATION_WORKERS = 3
_COST_REL_TOL = 0.01
_ZERO_ABS_TOL = 1e-8
_SOLVERS = ("dijkstra", "astar")
_EXPECTED_ARMS = 72


class IntegratedCalibrationError(ValueError):
    """A level does not contain the exact declared calibration inventory."""


def select_calibration_tasks(bank: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """The first four neutral and first four application task IDs."""
    banks = {record["bank_id"]: record["tasks"] for record in bank["banks"]}
    if set(banks) != {"neutral", "application"}:
        raise IntegratedCalibrationError("expected neutral and application tasks")
    tasks = tuple(
        task
        for tag in ("neutral", "application")
        for task in sorted(banks[tag], key=lambda row: row["task_id"])[:4]
    )
    if {task["task_id"] for task in tasks} != {
        f"{bank_id}_{index:03}"
        for bank_id in ("neutral", "application")
        for index in range(4)
    }:
        raise IntegratedCalibrationError("the frozen calibration task IDs changed")
    return tasks


def calibration_case_ids(case_ids: Sequence[str]) -> tuple[str, str, str]:
    """The first, middle and last frozen canonical cases."""
    if len(case_ids) != 17 or len(set(case_ids)) != len(case_ids):
        raise IntegratedCalibrationError("expected the canonical 17 distinct case IDs")
    ordered = sorted(case_ids)
    return ordered[0], ordered[len(ordered) // 2], ordered[-1]


def _evaluate_calibration_case(
    case: RealizedSpanCase,
    *,
    bank_digest: str,
    selected: tuple[Mapping[str, Any], ...],
    grid_n: int,
    edge_n_samples: int,
) -> list[dict[str, Any]]:
    domain = IntegratedMotionTask.from_bank_row(selected[0]).domain
    arms = arms_for_realized(case, L1=1.0, L2=1.0)
    lattice = build_integrated_planning_lattice(
        arms, domain, n=grid_n, edge_n_samples=edge_n_samples
    )
    rows = []
    for row in selected:
        task = IntegratedMotionTask.from_bank_row(row)
        queried = solve_integrated_planning(arms, lattice, task)
        for arm_id in FROZEN_MECHANISM_IDS:
            rows.append(
                {
                    "bank_digest": bank_digest,
                    "case_id": case.case.case_id,
                    "task_id": task.task_id,
                    "arm_id": arm_id,
                    "grid_n": grid_n,
                    "edge_n_samples": edge_n_samples,
                    "shared_attachments": queried["shared_attachments"],
                    "rejected_query_attachments": queried["rejected_query_attachments"],
                    "base_admitted_topology_digest": queried[
                        "base_admitted_topology_digest"
                    ],
                    "base_candidate_topology_digest": queried[
                        "base_candidate_topology_digest"
                    ],
                    "policies": queried["arms"][arm_id],
                }
            )
    return rows


def iter_integrated_planning_calibration(
    bank: Mapping[str, Any],
    *,
    grid_n: int,
    edge_n_samples: int,
    repo_root: Path = CANONICAL_REPO_ROOT,
    workers: int = 1,
) -> Iterator[dict[str, Any]]:
    """Attempt the 72 ordered calibration envelopes at one allowed level."""
    if type(workers) is not int or not 1 <= workers <= MAX_CALIBRATION_WORKERS:
        raise IntegratedCalibrationError("calibration requires one to three workers")
    if grid_n not in GRID_LADDER or edge_n_samples not in EDGE_SAMPLE_LADDER:
        raise IntegratedCalibrationError(
            "calibration resolution is outside the prospective ladder"
        )
    selected = select_calibration_tasks(bank)
    case_ids = calibration_case_ids(bank["geometry"]["case_ids"])
    cases = {
        case.case.case_id: case
        for case in realize_mounted_cases(
            load_frozen_v3_6d_registry(repo_root=repo_root)
        )
    }
    if set(cases) != set(bank["geometry"]["case_ids"]):
        raise IntegratedCalibrationError(
            "calibration case inventory differs from frozen geometry"
        )
    planned_cases = (cases[case_id] for case_id in case_ids)
    evaluate = partial(
        _evaluate_calibration_case,
        bank_digest=bank["sha256"],
        selected=selected,
        grid_n=grid_n,
        edge_n_samples=edge_n_samples,
    )
    if workers == 1:
        yield from chain.from_iterable(map(evaluate, planned_cases))
        return

    # Only the caller writes. Ordered map preserves the serial case order.
    with ProcessPoolExecutor(
        max_workers=workers, mp_context=get_context("spawn")
    ) as executor:
        yield from chain.from_iterable(executor.map(evaluate, planned_cases))


def _key(row: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return row["bank_digest"], row["case_id"], row["task_id"], row["arm_id"]


def _inventory(
    records: Sequence[Mapping[str, Any]], *, bank: Mapping[str, Any]
) -> dict[tuple[str, str, str, str], Mapping[str, Any]]:
    expected = {
        (bank["sha256"], case_id, task["task_id"], arm_id)
        for case_id in calibration_case_ids(bank["geometry"]["case_ids"])
        for task in select_calibration_tasks(bank)
        for arm_id in FROZEN_MECHANISM_IDS
    }
    by_key = {_key(row): row for row in records}
    if (
        len(by_key) != len(records)
        or len(records) != _EXPECTED_ARMS
        or set(by_key) != expected
    ):
        raise IntegratedCalibrationError(
            "missing, duplicate, or wrong-bank calibration row"
        )
    return by_key


def _resolution(
    records: Sequence[Mapping[str, Any]],
) -> tuple[int, int]:
    values = {(row["grid_n"], row["edge_n_samples"]) for row in records}
    if len(values) != 1:
        raise IntegratedCalibrationError("calibration level mixes resolutions")
    return next(iter(values))


def _cost(record: Mapping[str, Any]) -> float | None:
    value = record["objective_cost"]
    if record["status"] == "success":
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0.0:
            raise IntegratedCalibrationError(
                "successful planning optimum must be finite and nonnegative"
            )
        return float(value)
    if value is not None:
        raise IntegratedCalibrationError(
            "an unsuccessful optimum must have a null cost"
        )
    return None


def compare_integrated_planning_levels(
    coarse: Sequence[Mapping[str, Any]],
    fine: Sequence[Mapping[str, Any]],
    *,
    bank: Mapping[str, Any],
    axis: str,
) -> dict[str, Any]:
    """Compare adjacent grids or edge quadrature with explicit paired denominators."""
    low = _inventory(coarse, bank=bank)
    high = _inventory(fine, bank=bank)
    a_grid, a_samples = _resolution(coarse)
    b_grid, b_samples = _resolution(fine)
    if axis == "grid":
        acceptable = a_samples == b_samples and (a_grid, b_grid) in tuple(
            zip(GRID_LADDER[:-1], GRID_LADDER[1:], strict=True)
        )
    elif axis == "edge_quadrature":
        acceptable = a_grid == b_grid and (a_samples, b_samples) == EDGE_SAMPLE_LADDER
    else:
        raise IntegratedCalibrationError("unknown calibration axis")
    if not acceptable:
        raise IntegratedCalibrationError(
            "calibration comparison must refine one adjacent axis"
        )

    rows: list[dict[str, Any]] = []
    n_common = 0
    n_resolution_limited = 0
    n_feasibility_changed = 0
    for key in sorted(low):
        low_p = low[key]["policies"]
        high_p = high[key]["policies"]
        low_costs = [_cost(low_p[solver]) for solver in _SOLVERS]
        high_costs = [_cost(high_p[solver]) for solver in _SOLVERS]
        for pair in (low_costs, high_costs):
            l_cost, r_cost = pair
            if (l_cost is None) != (r_cost is None) or (
                l_cost is not None
                and r_cost is not None
                and not math.isclose(l_cost, r_cost, rel_tol=0.0, abs_tol=_ZERO_ABS_TOL)
            ):
                raise IntegratedCalibrationError(
                    "A* and Dijkstra disagree on the represented optimum"
                )
        a_cost, b_cost = low_costs[0], high_costs[0]
        a_status, b_status = low_p["dijkstra"]["status"], high_p["dijkstra"]["status"]
        relative: float | None = None
        absolute: float | None = None
        if a_status != b_status:
            disposition = "resolution_feasibility_changed"
            n_feasibility_changed += 1
        elif a_cost is None or b_cost is None:
            disposition = "stable_failure"
        else:
            n_common += 1
            absolute = abs(b_cost - a_cost)
            if b_cost == 0.0:
                passed = absolute <= _ZERO_ABS_TOL
            else:
                relative = absolute / b_cost
                passed = relative <= _COST_REL_TOL
            disposition = "within_tolerance" if passed else "resolution_cost_changed"
            n_resolution_limited += int(not passed)
        rows.append(
            {
                "case_id": key[1],
                "task_id": key[2],
                "arm_id": key[3],
                "coarse_status": a_status,
                "fine_status": b_status,
                "coarse_actuator_cost": a_cost,
                "fine_actuator_cost": b_cost,
                "absolute_cost_change": absolute,
                "relative_cost_change_to_fine": relative,
                "disposition": disposition,
            }
        )
    return {
        "schema_version": "v4.6.integrated_planning_calibration_comparison.v1",
        "axis": axis,
        "coarse_level": [a_grid, a_samples],
        "fine_level": [b_grid, b_samples],
        "n_attempted_arm_tasks": len(rows),
        "n_common_success": n_common,
        "n_cost_resolution_limited": n_resolution_limited,
        "n_feasibility_changed": n_feasibility_changed,
        "passes": n_common > 0
        and n_resolution_limited == 0
        and n_feasibility_changed == 0,
        "records": rows,
    }


def resolve_integrated_planning_calibration(
    levels: Mapping[tuple[int, int], Sequence[Mapping[str, Any]]],
    *,
    bank: Mapping[str, Any],
) -> dict[str, Any]:
    """Select the coarsest passing grid and independently compare quadrature."""
    base_samples, fine_samples = EDGE_SAMPLE_LADDER
    g33, g65, g129 = GRID_LADDER
    needed = {(g33, base_samples), (g65, base_samples)}
    if not needed.issubset(levels):
        raise IntegratedCalibrationError(
            "both prospective grid levels must be executed"
        )
    first = compare_integrated_planning_levels(
        levels[g33, base_samples], levels[g65, base_samples], bank=bank, axis="grid"
    )
    comparisons = [first]
    grid_passed = first["passes"]
    if grid_passed:
        grid = g33
    else:
        needed.add((g129, base_samples))
        if (g129, base_samples) not in levels:
            raise IntegratedCalibrationError(
                "failed first comparison requires the 129-grid retry"
            )
        second = compare_integrated_planning_levels(
            levels[g65, base_samples],
            levels[g129, base_samples],
            bank=bank,
            axis="grid",
        )
        comparisons.append(second)
        grid_passed = second["passes"]
        grid = g65 if grid_passed else g129
    needed.add((grid, fine_samples))
    if set(levels) != needed:
        raise IntegratedCalibrationError(
            "calibration has missing or undeclared grid/quadrature levels"
        )
    for level, records in levels.items():
        if _resolution(records) != level:
            raise IntegratedCalibrationError(
                "calibration rows do not match their level key"
            )
    quadrature = compare_integrated_planning_levels(
        levels[grid, base_samples],
        levels[grid, fine_samples],
        bank=bank,
        axis="edge_quadrature",
    )
    return {
        "schema_version": "v4.6.integrated_planning_calibration_decision.v1",
        "task_bank_digest": bank["sha256"],
        "grid_n": grid,
        "edge_n_samples": base_samples if quadrature["passes"] else fine_samples,
        "planning_resolution_status": (
            "within_tolerance"
            if grid_passed and quadrature["passes"]
            else "resolution_limited"
        ),
        "grid_comparisons": comparisons,
        "edge_quadrature_comparison": quadrature,
    }
