"""Descriptive motion diagnostics on verified routes from the finite timed roster."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

Record = dict[str, Any]


def outside_fraction(
    a: Sequence[float],
    b: Sequence[float],
    lower: Sequence[float],
    upper: Sequence[float],
) -> float:
    """Fraction of a constant-velocity segment outside the closed historical box."""
    begin, end = 0.0, 1.0
    for x, y, lo, hi in zip(a, b, lower, upper, strict=True):
        if x == y:
            if not lo <= x <= hi:
                return 1.0
            continue
        t0, t1 = (lo - x) / (y - x), (hi - x) / (y - x)
        begin, end = max(begin, min(t0, t1)), min(end, max(t0, t1))
    return 1.0 - max(0.0, end - begin)


def motion(
    row: Mapping[str, Any], lower: Sequence[float], upper: Sequence[float]
) -> Record | None:
    """Compute the moving-time inverse CDF without treating slow edges as holds."""
    if row["loss"] is None:
        return None
    q, steps = row["q_vertices"], row["steps"]
    dt, horizon = row["tick_duration"], row["ticks"]
    travel: list[float] = []
    outside: list[float] = []
    speeds: list[tuple[float, int]] = []
    wait_ticks, elapsed = 0, 0
    for a, b, step in zip(q[:-1], q[1:], steps, strict=True):
        ticks = step["arrival_tick"] - step["depart_tick"]
        if step["depart_tick"] != elapsed or type(ticks) is not int or ticks <= 0:
            raise ValueError("discontinuous timing witness")
        elapsed += ticks
        outside.append(ticks * outside_fraction(a, b, lower, upper))
        if step["edge_index"] is None:
            if a != b or ticks != 1 or row["policy"] != "with_waits":
                raise ValueError("invalid charged wait")
            wait_ticks += 1
        else:
            distance = math.dist(a, b)
            if not distance:
                raise ValueError("stationary motion on a moving edge")
            travel.append(distance)
            speeds.append((distance / (dt * ticks), ticks))
    if (
        not speeds
        or elapsed != horizon
        or wait_ticks != row["wait_ticks"]
        or row["move_ticks"] + wait_ticks != horizon
    ):
        raise ValueError("invalid timed route horizon")

    def quantile(denominator: int) -> float:
        weight = 0
        for speed, ticks in sorted(speeds):
            weight += ticks
            if weight * denominator >= horizon - wait_ticks:
                return speed
        raise ValueError("missing moving quantile")

    longest = max(t for _, t in speeds)
    return {
        "q_length": math.fsum(travel),
        "q_min": [min(axis) for axis in zip(*q, strict=True)],
        "q_max": [max(axis) for axis in zip(*q, strict=True)],
        "time_outside_b": math.fsum(outside) * dt,
        "wait_ticks": wait_ticks,
        "wait_fraction": wait_ticks / horizon,
        "longest_move_ticks": longest,
        "longest_move_time": longest * dt,
        "longest_move_fraction": longest / horizon,
        "moving_q_speed_min": min(speeds)[0],
        "moving_q_speed_p10": quantile(10),
        "moving_q_speed_median": quantile(2),
    }


def _trace(
    row: Mapping[str, Any], *, elapsed: bool
) -> tuple[list[list[float]], NDArray[np.float64]]:
    points = row["q_vertices"]
    steps = row["steps"]
    vertices = [points[0]]
    axis = [0.0]
    for point, step in zip(points[1:], steps, strict=True):
        if elapsed:
            axis.append(float(step["arrival_tick"]))
        elif step["edge_index"] is None:
            continue
        else:
            axis.append(axis[-1] + math.dist(vertices[-1], point))
        vertices.append(point)
    if axis[-1] <= 0:
        raise ValueError("moving witness has zero duration or length")
    fractions = np.linspace(0, axis[-1], 513)
    sampled = np.column_stack(
        [np.interp(fractions, axis, values) for values in zip(*vertices, strict=True)]
    )
    return vertices, sampled


def compare_motion(coarse: Record, fine: Record) -> Record | None:
    """Compare the same physical task at 513 fractions of two independent axes."""
    if coarse["loss"] is None or fine["loss"] is None:
        return None
    record: Record = {"fraction_count": 513}
    for elapsed, name in ((True, "elapsed_time"), (False, "q_arc_length")):
        a, x = _trace(coarse, elapsed=elapsed)
        b, y = _trace(fine, elapsed=elapsed)
        if not elapsed:
            record["same_q_vertices_without_waits"] = a == b
        squared = np.sum((x - y) ** 2, axis=1)
        record[name] = {
            "rms_q": math.sqrt(float(squared.mean())),
            "max_q": math.sqrt(float(squared.max())),
        }
    return record


def doubled_schedule(coarse: Record, fine: Record) -> Record:
    """Construct the exact inclusion witness using an already certified schedule.

    Every move retains its certified physical duration, direction, rate and
    effort bounds. A single stationary wait maps to two charged half-waits.
    The caller checks the same model, policy and full graph identity first.
    """
    if (
        fine["ticks"] != 2 * coarse["ticks"]
        or fine["duration"] != coarse["duration"]
        or fine["tick_duration"] * 2 != coarse["tick_duration"]
        or any(fine[k] != coarse[k] for k in ("arm_id", "domain", "policy"))
    ):
        raise ValueError("incompatible doubled clocks")
    if coarse["loss"] is None:
        return {"status": "no_coarse_witness"}
    tick, cost, waits = 0, [], 0
    for step in coarse["steps"]:
        start, end = 2 * step["depart_tick"], 2 * step["arrival_tick"]
        if (
            tick != start
            or end <= start
            or any(
                not 0 <= bound <= 1
                for k in ("rate_upper", "effort_upper")
                for bound in step[k]
            )
        ):
            raise ValueError("invalid doubled move witness")
        if step["edge_index"] is None:
            if (
                end != start + 2
                or step["source"] != step["target"]
                or coarse["policy"] != "with_waits"
            ):
                raise ValueError("invalid doubled hold")
            waits += 2
            cost.extend([step["loss"] / 2] * 2)
        else:
            span = (end - start) * fine["tick_duration"]
            if (
                span
                != (step["arrival_tick"] - step["depart_tick"])
                * coarse["tick_duration"]
            ):
                raise ValueError("changed physical duration on doubled move")
            cost.append(step["loss"])
        tick = end
    if tick != fine["ticks"] or waits != 2 * coarse["wait_ticks"]:
        raise ValueError("doubled schedule missed the horizon")
    if fine["status"] == "infeasible":
        raise ValueError("coarse witness contradicts claimed fine infeasibility")
    return {
        "status": "certified_by_identical_physical_edges",
        "arrival_tick": tick,
        "wait_ticks": waits,
        "loss_fsum": math.fsum(cost),
        "coarse_witness_loss": coarse["loss"],
        "fine_optimum_minus_coarse_witness": (
            fine["loss"] - coarse["loss"] if fine["status"] == "success" else None
        ),
    }
