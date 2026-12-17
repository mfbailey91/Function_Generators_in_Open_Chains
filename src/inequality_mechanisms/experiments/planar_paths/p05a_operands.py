"""Candidate solver operands and validation before numerical scoring."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import asdict, replace
from typing import Any

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    _stationary_disposition,
    nominal_loss_model,
    stationary_point_evidence,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph
from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
    verify_primary_score,
    verify_timed_steps,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    HISTORICAL_DOMAIN_ID,
    PlanarProtocol,
)
from inequality_mechanisms.metrics.quasistatic_losses import LossStatus
from inequality_mechanisms.search.timed_paths_streaming import directed_hop_bounds

P05A_OBSERVATION_SCHEMA = "planar.paths.p05a.solver_observation.v3"
_TASK_FIELDS = ("q_start", "q_goal", "direction")
_POLICIES = {"timed_loss": "with_waits", "timed_loss_no_wait": "no_waits"}


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def digest_operands(value: Any) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def frozen_task_operands(protocol: PlanarProtocol, key: AttemptKey) -> dict[str, Any]:
    tasks = (
        row
        for bank in protocol.task_bank["banks"]
        if bank["bank_id"] == key.bank_id
        for row in bank["tasks"]
        if row["task_id"] == key.task_id
    )
    row = next(tasks, None)
    if row is None or next(tasks, None) is not None:
        raise ValueError("P05A task is absent or ambiguous in the frozen bank")
    return {name: list(row[name]) for name in _TASK_FIELDS}


def execution_operand(
    key: AttemptKey,
    *,
    row: Mapping[str, Any],
    graph: Mapping[str, Any],
    task: Mapping[str, Any],
) -> dict[str, Any]:
    """Seal solver-returned measurements without replacing them with batch settings."""
    task_fields = {name: list(task[name]) for name in _TASK_FIELDS}
    witness = dict(row)
    return {
        "key": asdict(key),
        "task": task_fields,
        "task_sha256": digest_operands((asdict(key), task_fields)),
        "graph": dict(graph),
        "witness": witness,
        "witness_sha256": digest_operands(witness),
    }


def _finite(value: Any, label: str, *, nonnegative: bool = True) -> float:
    if (
        type(value) not in {int, float}
        or not math.isfinite(value)
        or (nonnegative and value < 0)
    ):
        raise ValueError(f"P05A invalid {label}")
    return float(value)


def _count(value: Any, label: str, *, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        raise ValueError(f"P05A invalid {label}")
    return value


def _near(
    actual: Any,
    expected: float,
    label: str,
    *,
    nonnegative: bool = True,
) -> None:
    if not math.isclose(
        _finite(actual, label, nonnegative=nonnegative),
        expected,
        rel_tol=1e-12,
        abs_tol=1e-12,
    ):
        raise ValueError(f"P05A inconsistent {label}")


def _point(raw: Any) -> tuple[float, float]:
    if not isinstance(raw, (tuple, list)) or len(raw) != 2:
        raise ValueError("P05A malformed witness vertex")
    return (
        _finite(raw[0], "witness coordinate", nonnegative=False),
        _finite(raw[1], "witness coordinate", nonnegative=False),
    )


def _vertices(
    raw: Any,
    *,
    task: Mapping[str, Any],
    protocol: PlanarProtocol,
    key: AttemptKey,
) -> tuple[tuple[float, float], ...]:
    if not isinstance(raw, (list, tuple)) or not raw:
        raise ValueError("P05A route witness is missing its ordered vertices")
    points = tuple(_point(q) for q in raw)
    if points[0] != _point(task["q_start"]) or points[-1] != _point(task["q_goal"]):
        raise ValueError("P05A route witness endpoints differ from the frozen task")
    domain = protocol.domain(key.case_id, key.domain_id)
    if not all(domain.contains(q) for q in points):
        raise ValueError("P05A route witness leaves its represented domain")
    return points


def _stationary(
    row: Mapping[str, Any],
    graph: Mapping[str, Any],
    task: Mapping[str, Any],
    protocol: PlanarProtocol,
    key: AttemptKey,
    expected_graph: ExpectedGraph,
) -> str:
    if graph["start"] != graph["goal"] or task["q_start"] != task["q_goal"]:
        raise ValueError(
            "P05A stationary certificate requires coincident frozen endpoints"
        )
    vertex = graph["start"]
    proof = stationary_point_evidence(
        expected_graph.arms[key.arm_id],
        _point(task["q_start"]),
        vertex,
        _point(task["direction"]),
        nominal_loss_model(protocol.config),
        in_domain=expected_graph.node_eligible(vertex, key.domain_id),
        edge_n=graph["edge_samples"],
    )
    if canonical_bytes(row.get("stationary_point")) != canonical_bytes(proof):
        raise ValueError(
            "P05A stationary mounted-point certificate is missing or stale"
        )
    fixed, timed, reason = _stationary_disposition(
        LossStatus[proof["status"].upper()], in_domain=proof["in_domain"]
    )
    if row.get("status") != (timed if key.timed else fixed):
        raise ValueError(
            "P05A stationary outcome disagrees with its static effort certificate"
        )
    returned_reason = row.get("reason") or (row.get("reachability") or {}).get("reason")
    if returned_reason != reason:
        raise ValueError("P05A stationary reason contradicts the physical certificate")
    return reason


def check_measured_clock(
    row: Mapping[str, Any], ticks: int, *, stationary: bool = False
) -> None:
    """Require the exact horizon dictated by the frozen mounted endpoints."""
    reported = _count(row.get("ticks"), "measured horizon")
    expected = 0 if stationary else _count(ticks, "requested horizon", minimum=1)
    if reported != expected:
        raise ValueError(
            f"P05A measured horizon {reported} differs from expected {expected}"
        )


def _timed_path(
    row: Mapping[str, Any],
    graph: Mapping[str, Any],
    task: Mapping[str, Any],
    protocol: PlanarProtocol,
    key: AttemptKey,
    ticks: int,
) -> None:
    steps = row.get("steps")
    points = _vertices(row.get("q_vertices"), task=task, protocol=protocol, key=key)
    if not isinstance(steps, (list, tuple)) or len(points) != len(steps) + 1:
        raise ValueError("P05A timed witness does not match its vertices")
    moves = _count(row.get("move_ticks"), "move ticks")
    waits = _count(row.get("wait_ticks"), "wait ticks")
    if key.objective == "timed_loss_no_wait" and waits:
        raise ValueError("P05A no-wait witness has wait ticks")
    if moves + waits != ticks:
        raise ValueError("P05A move and wait ticks do not sum to the measured horizon")
    vertex, elapsed, observed_waits = graph["start"], 0, 0
    q_by_vertex: dict[int, tuple[float, float]] = {vertex: points[0]}
    losses = []
    terms: list[tuple[float, float, float, float]] = []
    for step, q0, q1 in zip(steps, points[:-1], points[1:], strict=True):
        source = _count(step["source"], "step source")
        target = _count(step["target"], "step target")
        begin = _count(step["depart_tick"], "step departure")
        end = _count(step["arrival_tick"], "step arrival")
        if source != vertex or begin != elapsed or not begin < end <= ticks:
            raise ValueError("P05A timed witness order is discontinuous")
        if max(source, target) >= graph["node_count"]:
            raise ValueError("P05A timed witness vertex is outside the measured graph")
        if (
            q_by_vertex.setdefault(source, q0) != q0
            or q_by_vertex.setdefault(target, q1) != q1
        ):
            raise ValueError(
                "P05A timed witness gives one vertex inconsistent coordinates"
            )
        if step["edge_index"] is None:
            if (
                source != target
                or q0 != q1
                or end != begin + 1
                or key.objective == "timed_loss_no_wait"
            ):
                raise ValueError("P05A invalid wait in timed witness")
            observed_waits += end - begin
        elif (
            _count(step["edge_index"], "step edge") >= graph["edge_count"]
            or source == target
            or q0 == q1
        ):
            raise ValueError("P05A invalid moving edge in timed witness")
        loss = _finite(step["loss"], "step loss")
        components = step.get("power_terms")
        if not isinstance(components, (list, tuple)) or len(components) != 4:
            raise ValueError("P05A malformed timed power terms")
        copper, drag = (_finite(v, "nonnegative loss term") for v in components[:2])
        shaft, external = (
            _finite(v, "signed work term", nonnegative=False) for v in components[2:]
        )
        _near(loss, copper + drag, "timed step loss")
        _near(shaft - external, drag, "signed step work balance", nonnegative=False)
        terms.append((copper, drag, shaft, external))
        for field, limits in (
            ("rate_upper", protocol.config["robot"]["loss_model_rate_box_each_axis"]),
            ("effort_upper", protocol.config["robot"]["effort_box_each_axis"]),
        ):
            if any(
                v < 0 or v > cap
                for v, cap in zip(_point(step[field]), limits, strict=True)
            ):
                raise ValueError(f"P05A certified witness exceeds {field} limit")
        losses.append(loss)
        vertex, elapsed = target, end
    if vertex != graph["goal"] or elapsed != ticks or observed_waits != waits:
        raise ValueError("P05A timed witness has inconsistent terminal counts")
    _near(row["loss"], math.fsum(losses), "timed witness loss")
    tick_duration = _finite(row.get("tick_duration"), "physical tick duration")
    _near(row.get("move_time"), moves * tick_duration, "elapsed move time")
    _near(row.get("wait_time"), waits * tick_duration, "elapsed wait time")
    if ticks:
        for column, field in enumerate(
            ("copper", "drag", "shaft_work", "external_work")
        ):
            _near(
                row.get(field),
                math.fsum(term[column] for term in terms),
                f"aggregate {field}",
                nonnegative=column < 2,
            )
        _near(
            row.get("power_residual"), 0.0, "aggregate power balance", nonnegative=False
        )


def _timed_outcome(
    protocol: PlanarProtocol,
    attempt: Attempt,
    graph: Mapping[str, Any],
    task: Mapping[str, Any],
    row: Mapping[str, Any],
    expected_graph: ExpectedGraph,
) -> Attempt:
    setting = attempt.setting
    assert setting.timed_ticks is not None and attempt.key.timed
    stationary = task["q_start"] == task["q_goal"]
    check_measured_clock(row, setting.timed_ticks, stationary=stationary)
    if not stationary and row.get("stationary_point") is not None:
        raise ValueError("P05A moving timing result asserts a stationary certificate")
    expected_graph.check_witness(attempt.key, row)
    if row.get("policy") != _POLICIES[attempt.key.objective]:
        raise ValueError("P05A timing policy differs from its frozen attempt")
    status, value, bound = (
        row.get("status"),
        row.get("loss"),
        row.get("optimistic_loss"),
    )
    reach = row.get("reachability")
    if not isinstance(reach, Mapping):
        raise ValueError("P05A timed solver reachability reason is missing")
    reason = reach.get("reason")
    value = None if value is None else _finite(value, "timed loss")
    bound = None if bound is None else _finite(bound, "optimistic bound")
    if bound is not None and value is not None and bound > value:
        raise ValueError("P05A optimistic bound exceeds the certified timing loss")
    if stationary:
        certified_reason = _stationary(
            row, graph, task, protocol, attempt.key, expected_graph
        )
        fields = (
            "move_ticks",
            "wait_ticks",
            "move_time",
            "wait_time",
            "copper",
            "drag",
            "shaft_work",
            "external_work",
            "power_residual",
            "actuator_travel",
        )
        if (
            _finite(row.get("duration"), "stationary duration") != 0.0
            or _finite(row.get("tick_duration"), "stationary tick duration") != 0.0
            or row["steps"]
            or any(
                (_finite(row.get(name), f"stationary {name}", nonnegative=False) != 0)
                if status == "zero_motion"
                else row.get(name) is not None
                for name in fields
            )
            or (status != "zero_motion" and row["q_vertices"])
        ):
            raise ValueError(
                "P05A stationary timing record has movement or nonzero work"
            )
        if reach.get("certified_exact_horizon") is not (
            status == "zero_motion"
        ) or reach.get("optimistic_exact_horizon") is not (status != "infeasible"):
            raise ValueError(
                "P05A stationary reachability contradicts the physical certificate"
            )
        if status == "zero_motion":
            if reason != "certified_stationary" or value != 0 or bound != 0:
                raise ValueError("P05A inconsistent stationary status, reason or loss")
            _timed_path(row, graph, task, protocol, attempt.key, 0)
            return replace(
                attempt, status="zero_motion", feasible=True, value=0.0, reason=reason
            )
        if value is not None or bound is not None or reason != certified_reason:
            raise ValueError(
                "P05A stationary failure supplied a contradictory reason or loss"
            )
        return replace(
            attempt,
            status="infeasible" if status == "infeasible" else "unresolved",
            feasible=False if status == "infeasible" else None,
            value=None,
            reason=reason,
        )

    model = protocol.config["p04_losses"]
    dt = (
        model["timed_sensitivity"]["duration_factor"]
        * math.dist(task["q_goal"], task["q_start"])
        / (model["q_feed"] * setting.timed_ticks)
    )
    duration = dt * setting.timed_ticks
    for name, expected, label in (
        ("duration", duration, "physical deadline"),
        ("tick_duration", dt, "physical tick duration"),
    ):
        actual = _finite(row.get(name), label)
        if actual <= 0.0 or not math.isclose(actual, expected, rel_tol=1e-12):
            raise ValueError(f"P05A inconsistent {label}")
    if value is not None:
        _timed_path(row, graph, task, protocol, attempt.key, setting.timed_ticks)
        verify_timed_steps(protocol, expected_graph, attempt.key, row, dt)
    elif (
        row.get("steps")
        or row.get("q_vertices")
        or any(row.get(name) is not None for name in ("move_ticks", "wait_ticks"))
    ):
        raise ValueError("P05A timed solver returned a route without a certified loss")

    certified = value is not None
    if status == "success":
        if value is None or bound != value or reason != "certified_optimum":
            raise ValueError(
                "P05A timing status, reason and certified optimum disagree"
            )
        reduced, feasible, score = "success", True, value
    elif status == "infeasible" and value is None and bound is None:
        if reason in {"structural_tick_shortage", "structurally_disconnected"}:
            arrays = expected_graph.arrays
            edges = arrays["directed_edges"]
            if attempt.key.domain_id == HISTORICAL_DOMAIN_ID:
                edges = edges[arrays["b_edges"]]
            node_count = len(arrays["q"])
            goal = graph["goal"]
            hops = int(
                directed_hop_bounds(node_count, edges, graph["start"], goal).from_start[
                    goal
                ]
            )
            reported_hops = reach.get("optimistic_minimum_hops")
            expected_reason = (
                "structurally_disconnected"
                if hops == node_count
                else "structural_tick_shortage"
                if hops > setting.timed_ticks
                else None
            )
            if (
                reason != expected_reason
                or "optimistic_minimum_hops" not in reach
                or (reported_hops is not None and type(reported_hops) is not int)
                or reported_hops != (None if hops == node_count else hops)
                or _count(reach.get("structurally_eligible_edges"), "eligible edges")
                != 0
            ):
                raise ValueError(
                    "P05A structural timing failure contradicts the expected graph"
                )
            reduced, feasible, score = "structural_resolution_failure", None, None
        elif reason == "proven_constraint_failure":
            reduced, feasible, score = "infeasible", False, None
        else:
            raise ValueError("P05A infeasible timing reason is inconsistent")
    elif status == "unresolved" and bound is not None:
        expected = "certified_incumbent" if certified else "unresolved_feasibility"
        if reason != expected or value is not None and bound >= value:
            raise ValueError("P05A unresolved timing reason or bound is inconsistent")
        reduced, feasible, score = expected, True if certified else None, None
    elif status == "budget_exhausted" and bound is None:
        expected = "work_censored_with_incumbent" if certified else "work_censored"
        if reason != expected:
            raise ValueError("P05A timing censor reason is inconsistent")
        reduced = "budget_exhausted_with_incumbent" if certified else "budget_exhausted"
        feasible, score = True if certified else None, None
    else:
        raise ValueError("P05A timed solver status or bound is inconsistent")
    reach_certified = (
        None if status == "budget_exhausted" and not certified else certified
    )
    reach_optimistic = (
        None
        if status == "budget_exhausted" and not certified
        else (certified or bound is not None)
    )
    if (
        reach.get("certified_exact_horizon") is not reach_certified
        or reach.get("optimistic_exact_horizon") is not reach_optimistic
    ):
        raise ValueError(
            "P05A timing reachability flags contradict the witnessed outcome"
        )
    return replace(
        attempt, status=reduced, feasible=feasible, value=score, reason=reason
    )


def _primary_outcome(
    protocol: PlanarProtocol,
    attempt: Attempt,
    graph: Mapping[str, Any],
    task: Mapping[str, Any],
    row: Mapping[str, Any],
    expected_graph: ExpectedGraph,
) -> Attempt:
    objective = attempt.key.objective
    if row.get("objective") != objective:
        raise ValueError("P05A primary objective differs from its frozen attempt")
    status, value = row.get("status"), row.get("value")
    value = None if value is None else _finite(value, "primary objective value")
    route = row.get("route_witness")
    stationary_loss = objective == "loss" and task["q_start"] == task["q_goal"]
    expected_graph.check_witness(attempt.key, row)
    if stationary_loss:
        _stationary(row, graph, task, protocol, attempt.key, expected_graph)
        if status == "zero_motion":
            if value != 0.0 or row.get("duration") != 0.0 or route is None:
                raise ValueError("P05A invalid stationary fixed-feed loss or duration")
            for field in (
                "loss",
                "duration",
                "actuator_travel",
                "copper",
                "drag",
                "shaft_work",
                "external_work",
                "power_residual",
            ):
                if route.get(field) != 0.0:
                    raise ValueError(f"P05A invalid stationary fixed-feed {field}")
            if (
                route.get("rate_upper") != [math.nextafter(0.0, math.inf)] * 2
                or route.get("effort_upper") != row["stationary_point"]["effort_upper"]
            ):
                raise ValueError(
                    "P05A invalid stationary fixed-feed rate or effort bounds"
                )
        elif any(
            item is not None
            for item in (value, route, row.get("duration"), row.get("optimistic_loss"))
        ):
            raise ValueError("P05A failed stationary fixed-feed result has a score")
    else:
        if row.get("stationary_point") is not None or status == "zero_motion":
            raise ValueError(
                "P05A moving fixed-feed result asserts a stationary certificate"
            )
        verify_primary_score(protocol, expected_graph, attempt.key, row)
    if route is None and (value is not None or status in {"success", "zero_motion"}):
        raise ValueError("P05A feasible primary route has no witness")
    reason = row.get("reason")
    if status in {"success", "zero_motion"}:
        feasible = True
        if objective == "loss":
            if value is None:
                raise ValueError("P05A fixed-feed success lacks a certified objective")
            _near(row.get("optimistic_loss"), value, "fixed-feed certified optimum")
        if reason in {
            "certified_incumbent",
            "unresolved_optimum",
            "work_censored_with_incumbent",
        }:
            raise ValueError("P05A primary status and reason contradict each other")
    elif status in {"infeasible", "unreachable"}:
        feasible = False
    elif status == "unresolved_optimum" and value is not None and objective == "loss":
        status, feasible, value, reason = (
            "certified_incumbent",
            True,
            None,
            "unresolved_optimum",
        )
    elif status in {
        "unresolved",
        "unresolved_optimum",
        "unresolved_feasibility",
        "invalid_endpoint",
        "censored",
    }:
        feasible = None
    else:
        raise ValueError("P05A primary solver status is invalid")
    ideal = (
        objective == "load"
        and row.get("capacity_status") == "unbounded_ideal_direction"
    )
    if ideal and (not feasible or value is not None):
        raise ValueError(
            "P05A ideal directional load status contradicts its measured value"
        )
    endpoint = (row.get("endpoint_limit") or {}).get("sampled_endpoint_limited")
    return replace(
        attempt,
        status=status,
        feasible=feasible,
        value=value,
        reason=reason,
        value_kind="ideal_unbounded" if ideal else None,
        endpoint_limited=endpoint if objective == "load" and feasible else None,
    )


def validate_execution_operand(
    protocol: PlanarProtocol,
    attempt: Attempt,
    operand: Mapping[str, Any],
    *,
    expected_graph: ExpectedGraph,
) -> Attempt:
    """Derive the reduced outcome from measured, task-bound solver operands."""
    key, setting = attempt.key, attempt.setting
    if set(operand) != {
        "key",
        "task",
        "task_sha256",
        "graph",
        "witness",
        "witness_sha256",
    }:
        raise ValueError("P05A execution measurements are absent or malformed")
    if operand["key"] != asdict(key):
        raise ValueError("P05A execution case, task, arm, domain or objective differs")
    task = frozen_task_operands(protocol, key)
    if operand["task"] != task or operand["task_sha256"] != digest_operands(
        (asdict(key), task)
    ):
        raise ValueError("P05A execution task digest or physical endpoints differ")
    graph, row = operand["graph"], operand["witness"]
    if not isinstance(graph, Mapping) or not isinstance(row, Mapping):
        raise ValueError("P05A measured graph or row identity is malformed")
    if _count(graph["grid_n"], "measured grid") != setting.grid_n:
        raise ValueError("P05A measured grid differs from the frozen setting")
    if (
        _count(graph["edge_samples"], "graph quadrature order") != setting.edge_samples
        or _count(row.get("evaluated_edge_samples"), "evaluated quadrature order")
        != setting.edge_samples
    ):
        raise ValueError(
            "P05A measured quadrature order differs from the frozen setting"
        )
    expected_graph.check_identity(graph)
    if (
        graph["case_id"] != key.case_id
        or graph["bank_id"] != key.bank_id
        or graph["task_id"] != key.task_id
        or any(graph[name] != task[name] for name in _TASK_FIELDS)
    ):
        raise ValueError(
            "P05A measured graph does not represent the frozen case and task"
        )
    if row.get("arm_id") != key.arm_id or row.get("domain") != key.domain_id:
        raise ValueError("P05A solver operand has a foreign arm or domain")
    result = (
        _timed_outcome(protocol, attempt, graph, task, row, expected_graph)
        if key.timed
        else _primary_outcome(protocol, attempt, graph, task, row, expected_graph)
    )
    if operand["witness_sha256"] != digest_operands(row):
        raise ValueError("P05A solver witness digest differs")
    return result
