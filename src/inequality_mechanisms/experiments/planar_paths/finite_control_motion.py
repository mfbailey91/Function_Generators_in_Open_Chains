"""Study R control witnesses on the admitted, mounted, output-linear graph."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.experiments.planar_paths.finite_analysis_motion import (
    outside_fraction,
)
from inequality_mechanisms.experiments.planar_paths.mounted_batch import (
    BatchStatus,
    lift_mounted_q,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph
from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
    sampled_route_fields,
)
from inequality_mechanisms.experiments.planar_paths.travel_metrics import _q_geometry
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.metrics.path_force import _set_statuses
from inequality_mechanisms.metrics.quasistatic_losses import (
    WORK_BALANCE_ATOL,
    WORK_BALANCE_RTOL,
    LossModel,
    LossStatus,
    prepare_loss_constraints,
)
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS

Record = dict[str, Any]
Points = NDArray[np.float64]
# Frozen P04 nominal scenario. These replay controls have no timed objective.
MODEL = LossModel(force_magnitude=0.25, winding=(1.0, 1.0), drag=(0.05, 0.05))
FEED = 0.10
_SET_CODES = ("regular", "near_singular", "unbounded_ideal_direction", "unavailable")
_RAY_CODES = ("finite", "unbounded_ideal_direction", "invalid_vertex", "lift_failure")


def _point_fields(
    arm: AtlasArm, q: Points, direction: Points
) -> tuple[Points, Points, Points, Points, NDArray[np.uint8]]:
    """Reuse P02's mounted lift and kinematics with the exact bank direction."""
    x, jac = _q_geometry(arm.robot.kinematic_model, q)
    lift = lift_mounted_q(arm.branch, q)
    composite = jac * lift.diagonal_g[:, None, :]
    signed = np.einsum("nki,dk->ndi", composite, direction[None, :])[:, 0]
    return x, lift.u, composite, signed, lift.status


def force_map(graph: ExpectedGraph) -> Record:
    """One node-aligned map shared by all six bundles of an attached task.

    node_nominal stores endpoint labels only. Re-evaluate every true vertex
    and keep failed lifts, excluded nodes, singular sets and ideal rays distinct.
    """
    arrays = graph.arrays
    q = arrays["q"]
    direction = np.asarray(graph.identity["direction"])
    valid = arrays["node_valid"]
    arms = {}
    for name, arm in graph.arms.items():
        _, _, j, signed, status = _point_fields(arm, q, direction)
        usable = valid & (status == BatchStatus.VALID)
        states = np.full(len(q), 3, dtype=np.uint8)
        states[usable] = [_SET_CODES.index(x) for x in _set_statuses(j[usable])]
        raw = np.max(np.abs(signed), axis=1)
        finite = usable & (raw > DIRECTION_EPS)
        ray = np.where(~valid, 2, np.where(~usable, 3, np.where(finite, 0, 1)))
        capacity = np.empty(len(q), dtype=object)
        capacity[finite] = 1.0 / raw[finite]
        cert = arm.branch.certificate
        arms[name] = {
            "capacity": capacity.tolist(),
            "ray_status": ray.tolist(),
            "whole_set_status": states.tolist(),
            "lift_status": status.tolist(),
            "input_box": [list(cert.input_lower), list(cert.input_upper)],
            "output_box": [list(cert.output_lower), list(cert.output_upper)],
        }
    robot = graph.arms["fourbar"].robot.kinematic_model
    historical = q[arrays["b_nodes"]]
    return {
        "graph_sha256": graph.identity["sha256"],
        "direction": direction.tolist(),
        "links": [robot.L1, robot.L2],
        "endpoints": arrays["endpoints"].tolist(),
        "q": q.tolist(),
        "node_valid": valid.tolist(),
        "b_nodes": arrays["b_nodes"].tolist(),
        "historical_box": [
            historical.min(axis=0).tolist(),
            historical.max(axis=0).tolist(),
        ],
        "paired_box": [q.min(axis=0).tolist(), q.max(axis=0).tolist()],
        "ray_codes": list(_RAY_CODES),
        "whole_set_codes": list(_SET_CODES),
        "lift_codes": [x.name.lower() for x in BatchStatus],
        "arms": arms,
    }


def _weakest(
    graph: ExpectedGraph,
    name: str,
    nodes: list[int],
    direction: Points,
    raw_max: float,
) -> Record:
    """Recover the limiting actuator at P03's exact staggered sample.

    Nominal labels were evaluated in increasing vertex-ID orientation for
    both directions. Reverse the points, not the interpolation arithmetic.
    """
    n = graph.identity["edge_samples"]
    inner = (np.arange(n - 2, dtype=np.float64) + 0.5) / max(n - 2, 1)
    t = np.r_[0.0, inner, 1.0]
    indices = np.asarray(nodes, dtype=np.int64)
    start, goal = indices[:-1], indices[1:]
    q = graph.arrays["q"]
    a, b = q[np.minimum(start, goal)], q[np.maximum(start, goal)]
    points = (1 - t[None, :, None]) * a[:, None] + t[None, :, None] * b[:, None]
    points[start > goal] = points[start > goal, ::-1]
    flat = points.reshape((-1, 2)) if len(points) else q[indices]
    x, u, _, effort, status = _point_fields(graph.arms[name], flat, direction)
    if np.any(status != BatchStatus.VALID):
        raise ValueError("Study R nominal route failed its mounted sample lift")
    demand = np.max(np.abs(effort), axis=1)
    index = int(np.argmax(demand))
    peak = float(demand[index])
    if not math.isclose(peak, raw_max, abs_tol=1e-12, rel_tol=1e-12):
        raise ValueError("Study R bottleneck disagrees with graph label")
    return {
        "q": flat[index].tolist(),
        "x": x[index].tolist(),
        "u": u[index].tolist(),
        "edge_offset": index // n if len(points) else None,
        "sample_offset": index % n,
        "edge_fraction": float(t[index % n]),
        "at_endpoint": index in (0, len(flat) - 1),
        "signed_effort": effort[index].tolist(),
        "peak_effort": peak,
        "active_actuators": (
            np.flatnonzero(np.abs(effort[index]) == peak).tolist()
            if peak > DIRECTION_EPS
            else []
        ),
    }


def _history(arm: AtlasArm, q: Points, direction: Points, times: Points) -> Record:
    """Evaluate both sides of each corner at constant Q feed on each edge."""
    if len(times) == 1:
        return {"status": "zero_motion", "t": []}
    fractions = np.array([0.0, 0.5, 1.0])
    f = fractions[None, :, None]
    points = ((1 - f) * q[:-1, None] + f * q[1:, None]).reshape(-1, 2)
    lift = lift_mounted_q(arm.branch, points)
    if not np.all(lift.valid):
        return {
            "status": "unresolved_branch",
            "lift_status": lift.status.tolist(),
            "t": [],
        }
    x, jac = _q_geometry(arm.robot.kinematic_model, points)
    delta = np.diff(q, axis=0)
    dt = np.hypot(*delta.T) / FEED
    if np.any(dt <= 0):
        raise ValueError("Study R contains a stationary fixed-feed edge")
    qdot = np.repeat(delta / dt[:, None], len(fractions), axis=0)
    speed = np.einsum("nxq,nq->nx", jac, qdot)
    rate = qdot / lift.diagonal_g
    load = np.einsum("nxq,x->nq", jac, direction) * lift.diagonal_g
    effort = load * MODEL.force_magnitude + np.asarray(MODEL.drag) * rate
    instants = (1 - fractions) * times[:-1, None] + fractions * times[1:, None]
    return {
        "status": "sampled_fixed_feed_replay",
        "samples_per_edge": len(fractions),
        "t": instants.ravel().tolist(),
        "q": points.tolist(),
        "u": lift.u.tolist(),
        "x": x.tolist(),
        "shaft_velocity": rate.tolist(),
        "motor_effort": effort.tolist(),
        "tip_speed": np.linalg.norm(speed, axis=1).tolist(),
    }


def _fixed_feed(arm: AtlasArm, q: Points, direction: Points, n: int) -> Record:
    if len(q) == 1:
        return {
            "status": "zero_motion",
            "duration": 0.0,
            "loss": 0.0,
            "copper": 0.0,
            "drag": 0.0,
            "external_work": 0.0,
            "shaft_work": 0.0,
            "power_residual": 0.0,
            "edge_status": [],
        }
    terms = prepare_loss_constraints(
        arm, q[:-1], q[1:], direction, MODEL, edge_n_samples=n
    )
    dt = terms.edges.joint_length / FEED
    values = terms.evaluate(dt)
    codes = [LossStatus(int(code)).name.lower() for code in values.status]
    bad = [code for code in codes if code != "certified_feasible"]
    status = next(
        (code for code in bad if code.startswith("certified_infeasible")), None
    )
    answer: Record = {
        "status": status or (bad[0] if bad else "certified_feasible"),
        "duration": math.fsum(dt),
        "edge_status": codes,
    }
    if bad:
        return {**answer, "loss": None}
    copper, drag, shaft, external = (
        math.fsum(getattr(values, k))
        for k in ("copper", "drag", "shaft_work", "external_work")
    )
    if not np.all(
        np.isclose(
            values.shaft_work,
            values.external_work + values.drag,
            atol=WORK_BALANCE_ATOL,
            rtol=WORK_BALANCE_RTOL,
        )
    ):
        raise ValueError("Study R signed work failed on a certified replay")
    return {
        **answer,
        "loss": copper + drag,
        "copper": copper,
        "drag": drag,
        "shaft_work": shaft,
        "external_work": external,
        "power_residual": shaft - external - drag,
    }


def _sampled(
    graph: ExpectedGraph,
    target: str,
    nodes: list[int],
    edges: list[int],
    direction: Points,
) -> Record:
    i = graph.arm_index(target)
    if not np.isfinite(graph.arrays["nominal"][i, edges]).all():
        return {"status": "unresolved_sampled_force"}
    fields = sampled_route_fields(graph, target, nodes, edges)
    return {
        "status": "sampled",
        **fields,
        "weakest": _weakest(
            graph,
            target,
            nodes,
            direction,
            fields["endpoint_limit"]["raw_sampled_route_demand"],
        ),
    }


def route_control(
    graph: ExpectedGraph, row: Mapping[str, Any], force: Record
) -> Record:
    """Retain the actual selected path and re-evaluate the same Q under all arms."""
    source = row["arm_id"]
    route: Record = {"status": row["status"], "value": row["value"]}
    witness = row.get("route_witness")
    if witness is None:
        if row["status"] in {"success", "zero_motion"} or row["value"] is not None:
            raise ValueError("Study R selected objective lacks a route")
        return route
    direction = np.asarray(graph.identity["direction"])
    nodes = witness["path" if row["objective"] == "loss" else "nodes"]
    edges = witness["edge_indices"]
    q = graph.arrays["q"][nodes]
    arm = graph.arms[source]
    x, u, _, _, status = _point_fields(arm, q, direction)
    if np.any(status != BatchStatus.VALID):
        raise ValueError("Study R selected path has an invalid mounted vertex")
    dt = np.hypot(*np.diff(q, axis=0).T) / FEED
    times = np.r_[0.0, np.cumsum(dt)]
    outside = math.fsum(
        float(t) * outside_fraction(a, b, *force["historical_box"])
        for t, a, b in zip(dt, q[:-1], q[1:], strict=True)
    )
    route.update(
        nodes=nodes,
        edge_indices=edges,
        q=q.tolist(),
        u=u.tolist(),
        x=x.tolist(),
        time=times.tolist(),
        q_feed=FEED,
        outside_b_seconds=outside,
        time_basis="fixed_feed" if row["objective"] == "loss" else "fixed_feed_replay",
        history=_history(arm, q, direction, times),
        replay={},
    )
    for target, other in graph.arms.items():
        fields = _sampled(graph, target, nodes, edges, direction)
        fixed = _fixed_feed(other, q, direction, graph.identity["edge_samples"])
        if target != source:
            route["replay"][target] = {**fields, "fixed_feed": fixed}
            continue
        if row["objective"] == "loss":
            if fixed["loss"] != row["value"] or fixed["duration"] != row["duration"]:
                raise ValueError("Study R fixed-feed replay differs from winner")
        else:
            if any(
                row[key] != fields.get(key)
                for key in (
                    "demand",
                    "travel",
                    "capacity",
                    "capacity_status",
                    "endpoint_limit",
                )
            ):
                raise ValueError("Study R sampled route differs from winner")
        route.update({k: v for k, v in fields.items() if k != "status"})
        route["sampled_status"] = fields["status"]
        route["fixed_feed"] = fixed
    return route
