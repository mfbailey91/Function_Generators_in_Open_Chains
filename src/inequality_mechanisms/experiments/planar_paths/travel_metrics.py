"""Mounted evaluation and direct controls for the P02 physical route replay."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, cast

import numpy as np
from numpy.typing import ArrayLike, NDArray

from inequality_mechanisms.experiments.planar_paths.mounted_batch import (
    BatchStatus,
    forward_mounted_u,
    lift_mounted_q,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import (
    CommonQDomain,
    IntegratedMotionTask,
)
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.metrics.path_force import FloatArray, summarize_path_force

_POSE_ATOL = 1e-9


@dataclass(frozen=True, slots=True)
class OutputCurve:
    """Common physical samples and their interpolation identity.

    The input chord is a certified exact travel control on the source arm.
    Foreign arms evaluate the mounted Q images of those same source samples.
    """

    q: ArrayLike
    kind: str = "archived_output_linear"
    origin_arm_id: str | None = None
    reference_u_chord: float | None = None


def _q_geometry(model: Planar2R, q: FloatArray) -> tuple[FloatArray, FloatArray]:
    q1 = q[:, 0]
    q12 = q1 + q[:, 1]
    x2 = model.L2 * np.cos(q12)
    y2 = model.L2 * np.sin(q12)
    x = np.column_stack((model.L1 * np.cos(q1) + x2, model.L1 * np.sin(q1) + y2))
    j_f = np.empty((len(q), 2, 2), dtype=np.float64)
    j_f[:, 0, 0], j_f[:, 0, 1] = -x[:, 1], -y2
    j_f[:, 1, 0], j_f[:, 1, 1] = x[:, 0], x2
    return x, j_f


def _in_domain(q: FloatArray, domain: CommonQDomain) -> bool:
    return bool(
        np.all(q >= np.asarray(domain.lower) - _POSE_ATOL)
        and np.all(q <= np.asarray(domain.upper) + _POSE_ATOL)
    )


def _refine_q_arc(q: FloatArray) -> tuple[FloatArray, NDArray[np.intp]]:
    """Merge raw samples with a same-size uniform arc grid on their Q polyline."""
    arc = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(q, axis=0), axis=1))]
    total = float(arc[-1])
    if total == 0.0:
        return q, np.arange(len(q), dtype=np.intp)
    targets = np.linspace(0.0, total, len(q))
    right = np.searchsorted(arc, targets)
    left = np.maximum(right - 1, 0)
    separation = np.minimum(arc[right] - targets, targets - arc[left])
    # Merge machine-equivalent arc targets without changing any original sample.
    new_arc = targets[separation > 16 * np.finfo(np.float64).eps * total]
    if len(new_arc) == 0:
        return q, np.arange(len(q), dtype=np.intp)
    new_q = np.column_stack([np.interp(new_arc, arc, q[:, axis]) for axis in range(2)])
    order = np.argsort(np.concatenate((arc, new_arc)), kind="stable")
    return np.concatenate((q, new_q))[order], np.flatnonzero(order < len(q))


def _rates(
    q: FloatArray, gains: FloatArray, q_feed: float, *, arc_length: float
) -> dict[str, Any]:
    deltas = np.diff(q, axis=0)
    distance = np.linalg.norm(deltas, axis=1)
    moving = distance > 0.0
    peak = np.zeros(2)
    if np.any(moving):
        q_dot = q_feed * deltas[moving] / distance[moving, None]
        for gain in (gains[:-1][moving], gains[1:][moving]):
            peak = np.maximum(peak, np.max(np.abs(q_dot / gain), axis=0))
    return {
        "q_feed": q_feed,
        "duration": arc_length / q_feed if q_feed > 0.0 else 0.0,
        "actuator_rate_peak_each_axis": peak.tolist(),
        "normalized_unit_rate_feasible_on_samples": bool(np.all(peak <= 1.0)),
        "scope": "both endpoints of each moving sampled Q interval",
    }


def _failed(curve: OutputCurve, n: int, status: str, **details: Any) -> dict[str, Any]:
    return {"status": status, "curve_kind": curve.kind, "sample_count": n, **details}


def direct_curve(
    arm: AtlasArm, task: IntegratedMotionTask, kind: str, *, n_samples: int
) -> OutputCurve | None:
    """Realize output-linear or input-linear reference samples with fixed endpoints."""
    if kind not in {"output_linear", "input_linear"} or n_samples < 2:
        raise ValueError(
            "registered direct curve requires linear motion and >=2 samples"
        )
    endpoints = np.asarray([task.q_start, task.q_goal], dtype=np.float64)
    if not _in_domain(endpoints, task.domain):
        return None
    state = lift_mounted_q(arm.branch, endpoints, pose_atol=_POSE_ATOL)
    if not np.all(state.valid):
        return None

    if np.array_equal(endpoints[0], endpoints[1]):
        return OutputCurve(
            endpoints[:1],
            kind,
            arm.mechanism_id,
            0.0 if kind == "input_linear" else None,
        )

    t = np.linspace(0.0, 1.0, n_samples)[:, None]
    if kind == "output_linear":
        q = (1.0 - t) * endpoints[0] + t * endpoints[1]
        return OutputCurve(q, kind, arm.mechanism_id)

    # Separability and certified componentwise monotonicity map the actuator
    # endpoint rectangle into the physical Q endpoint rectangle throughout.
    chord_u = (1.0 - t) * state.u[0] + t * state.u[1]
    mapped = forward_mounted_u(arm.branch, chord_u, pose_atol=_POSE_ATOL)
    if (
        not np.all(mapped.valid)
        or not _in_domain(mapped.q_forward, task.domain)
        or not np.allclose(
            mapped.q_forward[[0, -1]], endpoints, rtol=0, atol=_POSE_ATOL
        )
    ):
        return None
    q = mapped.q_forward.copy()
    q[[0, -1]] = endpoints
    return OutputCurve(q, kind, arm.mechanism_id, math.dist(*state.u))


def replay_curve(
    arm: AtlasArm,
    task: IntegratedMotionTask,
    curve: OutputCurve,
    *,
    loads: Sequence[float],
    arc_quantile: float = 0.05,
    q_feed: float = 0.10,
    common_duration: float | None = None,
    keep_samples: bool = False,
    bounded_fractions: bool = False,
) -> dict[str, Any]:
    """Lift exactly the supplied common physical samples on the evaluating arm."""
    if (
        not math.isfinite(q_feed)
        or q_feed <= 0.0
        or (
            common_duration is not None
            and (not math.isfinite(common_duration) or common_duration < 0)
        )
    ):
        raise ValueError(
            "replay timing requires positive joint feed and finite duration"
        )
    q = np.asarray(curve.q, dtype=np.float64)
    if q.ndim != 2 or q.shape[1:] != (2,) or len(q) == 0 or not np.all(np.isfinite(q)):
        return _failed(curve, len(q) if q.ndim else 0, "invalid_q_curve")
    endpoints = np.asarray([task.q_start, task.q_goal], dtype=np.float64)
    if len(q) == 1 and not np.array_equal(endpoints[0], endpoints[1]):
        return _failed(curve, 1, "q_endpoint_mismatch")
    endpoint_error = float(np.max(np.linalg.norm(q[[0, -1]] - endpoints, axis=1)))
    if endpoint_error > _POSE_ATOL:
        return _failed(
            curve, len(q), "q_endpoint_mismatch", q_endpoint_residual=endpoint_error
        )
    if not _in_domain(np.concatenate((q, endpoints)), task.domain):
        invalid = np.any(
            (q < np.asarray(task.domain.lower) - _POSE_ATOL)
            | (q > np.asarray(task.domain.upper) + _POSE_ATOL),
            axis=1,
        )
        return _failed(
            curve,
            len(q),
            "outside_common_q",
            invalid_sample_indices=np.flatnonzero(invalid).tolist(),
        )

    refined_q, raw_indices = _refine_q_arc(q)
    augmented_q = np.concatenate((refined_q, endpoints))
    lift = lift_mounted_q(arm.branch, augmented_q, pose_atol=_POSE_ATOL)
    if not np.all(lift.valid):
        invalid_indices = np.flatnonzero(~lift.valid).tolist()
        return _failed(
            curve,
            len(q),
            "invalid_mounted_lift",
            lift_status_counts=dict(
                Counter(BatchStatus(int(value)).name.lower() for value in lift.status)
            ),
            invalid_raw_sample_indices=np.flatnonzero(
                ~lift.valid[raw_indices]
            ).tolist(),
            invalid_refined_indices=[i for i in invalid_indices if i < len(refined_q)],
            invalid_exact_endpoint_indices=[
                i - len(refined_q) for i in invalid_indices if i >= len(refined_q)
            ],
        )
    max_round_trip = float(np.max(np.abs(lift.q_forward - augmented_q)))
    if max_round_trip > _POSE_ATOL:
        return _failed(
            curve, len(q), "q_round_trip_mismatch", q_round_trip_max_rad=max_round_trip
        )

    model = cast(Planar2R, arm.robot.kinematic_model)
    x, j_f = _q_geometry(model, augmented_q)
    targets = np.asarray([task.x_start, task.x_goal], dtype=np.float64)
    x_error = float(np.max(np.abs(x[-2:] - targets)))
    if x_error > _POSE_ATOL:
        return _failed(
            curve, len(q), "x_endpoint_mismatch", x_endpoint_residual=x_error
        )
    composite = j_f * lift.diagonal_g[:, None, :]
    measured = summarize_path_force(
        lift.u[:-2],
        refined_q,
        x[:-2],
        composite[:-2],
        task.direction,
        loads=loads,
        arc_quantile=arc_quantile,
        exact_endpoint_maps=composite[-2:],
        keep_samples=keep_samples,
        bounded_fractions=bounded_fractions,
    )
    for endpoint, index in (("start", -2), ("goal", -1)):
        measured[endpoint].update(
            q=augmented_q[index].tolist(), u=lift.u[index].tolist(), x=x[index].tolist()
        )
    if (
        measured["first_weakest_point"]["index"] == len(refined_q) - 1
        and len(refined_q) > 1
    ):
        measured["first_weakest_point"] = measured["goal"]
    elif measured["first_weakest_point"]["index"] == 0:
        measured["first_weakest_point"] = measured["start"]

    refined_lengths = measured["lengths"]
    measured["lengths"] = {
        name: float(np.sum(np.linalg.norm(np.diff(points, axis=0), axis=1)))
        for name, points in (
            ("u", lift.u[raw_indices]),
            ("q", q),
            ("x", x[raw_indices]),
        )
    }
    length = measured["lengths"]["q"]
    timing = {
        "normalized_constant_joint_feed": _rates(
            refined_q, lift.diagonal_g[:-2], q_feed, arc_length=length
        )
    }
    if common_duration is not None:
        if common_duration == 0.0 and length > 0.0:
            return _failed(curve, len(q), "nonzero_motion_at_zero_duration")
        matched_feed = length / common_duration if common_duration else 0.0
        common = _rates(
            refined_q, lift.diagonal_g[:-2], matched_feed, arc_length=length
        )
        timing["common_duration"] = {**common, "duration": common_duration}
    endpoint_chord = math.dist(*lift.u[-2:])
    checks = {
        "physical_q_endpoint_residual_rad": endpoint_error,
        "physical_x_exact_endpoint_residual": x_error,
        "mounted_q_round_trip_max_rad": max_round_trip,
        "actuator_endpoint_chord": endpoint_chord,
        "actuator_polyline_excess_over_chord": measured["lengths"]["u"]
        - endpoint_chord,
    }
    if curve.kind == "input_linear" and curve.origin_arm_id == arm.mechanism_id:
        exact = curve.reference_u_chord
        if exact is None or not math.isclose(
            measured["lengths"]["u"], exact, rel_tol=1e-9, abs_tol=2e-9
        ):
            return _failed(curve, len(q), "input_chord_replay_mismatch")
        checks["certified_input_linear_actuator_length"] = exact
    return {
        "status": "success",
        "curve_kind": curve.kind,
        **measured,
        **checks,
        "refinement": {
            "kind": "uniform_q_arc_targets_merged_with_original",
            "physical_model": (
                "sampled_q_polyline_of_input_linear_curve"
                if curve.kind == "input_linear"
                else "output_linear_q_polyline"
            ),
            "original_sample_count": len(q),
            "uniform_arc_target_count": len(q),
            "additional_sample_count": len(refined_q) - len(q),
            "refined_lengths": refined_lengths,
        },
        "timing": timing,
    }


def virtual_power_controls(
    arm: AtlasArm, domain: CommonQDomain, *, seed: int, n: int = 12
) -> dict[str, Any]:
    """Check virtual power against two scalar U→Q→X secant estimates.

    Use interior mounted samples and signed independent force/rate vectors.
    Centered differences at two declared scales diagnose cancellation and
    truncation without sharing the composite Jacobian in the reference.
    """
    if n < 1:
        raise ValueError("virtual power fixture requires at least one state")
    rng = np.random.default_rng(seed)
    lo, hi = np.asarray(domain.lower), np.asarray(domain.upper)
    model = cast(Planar2R, arm.robot.kinematic_model)
    branch = arm.branch
    maximum_error = 0.0
    maximum_step_residual = 0.0
    passed = True
    h = 1e-5
    for _ in range(n):
        q = lo + rng.uniform(0.25, 0.75, size=2) * (hi - lo)
        u = branch.inverse(q)
        force = rng.normal(size=2)
        velocity = rng.normal(size=2)
        force /= np.linalg.norm(force)
        velocity /= np.linalg.norm(velocity)
        j_g = branch.jacobian(u)
        j_f = model.jacobian(q)
        power = float((j_g.T @ (j_f.T @ force)) @ velocity)
        values = []
        for dt in (h, h / 2.0):
            minus, plus = u - dt * velocity, u + dt * velocity
            if not branch.contains_input(minus) or not branch.contains_input(plus):
                raise ValueError("virtual power step leaves the certified branch")
            minus_x = model.forward(branch.forward(minus))
            plus_x = model.forward(branch.forward(plus))
            values.append(float(force @ ((plus_x - minus_x) / (2.0 * dt))))
        error = max(abs(power - value) for value in values)
        step_error = abs(values[0] - values[1])
        maximum_error = max(maximum_error, error)
        maximum_step_residual = max(maximum_step_residual, step_error)
        passed &= error <= 1e-8 and step_error <= 1e-8
    return {
        "passed": passed,
        "sample_count": n,
        "seed": seed,
        "finite_difference_steps": [h, h / 2.0],
        "absolute_power_tolerance": 1e-8,
        "power_max_abs_error": maximum_error,
        "secant_step_max_abs_change": maximum_step_residual,
    }
