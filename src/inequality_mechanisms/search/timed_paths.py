"""Exact-deadline shortest loss on a directed, integer-time layered graph."""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass
from operator import index
from typing import Literal

import numpy as np
from numpy.typing import ArrayLike, NDArray

FloatArray = NDArray[np.float64]
IndexArray = NDArray[np.int64]
Mask = NDArray[np.bool_]
TimedStatus = Literal["success", "infeasible", "unresolved", "budget_exhausted"]

_EDGE_CHUNK = 1024


@dataclass(frozen=True, slots=True)
class TimedWork:
    """Upper cardinality of one forward pass before reachability pruning."""

    layer_states: int
    move_arcs: int
    wait_arcs: int

    @property
    def total_arcs(self) -> int:
        return self.move_arcs + self.wait_arcs


@dataclass(frozen=True, slots=True)
class TimedStep:
    """One positive-duration move or one charged wait tick."""

    source: int
    target: int
    depart_tick: int
    arrival_tick: int
    edge_index: int | None
    loss: float

    @property
    def duration_ticks(self) -> int:
        return self.arrival_tick - self.depart_tick


@dataclass(frozen=True, slots=True)
class TimedPathResult:
    """Loss brackets and a certified incumbent, when one is available."""

    status: TimedStatus
    horizon_ticks: int
    loss: float | None = None
    optimistic_loss: float | None = None
    steps: tuple[TimedStep, ...] = ()
    move_ticks: int | None = None
    wait_ticks: int | None = None
    attempted_relaxations: int = 0

    @property
    def motion_status(self) -> Literal["moving", "zero_motion", "unavailable"]:
        if self.move_ticks is None:
            return "unavailable"
        return "moving" if self.move_ticks else "zero_motion"


def _integer(value: int, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{label} must be an integer")
    try:
        parsed = index(value)
    except TypeError as exc:
        raise ValueError(f"{label} must be an integer") from exc
    if parsed < minimum:
        raise ValueError(f"{label} must be at least {minimum}")
    return parsed


def timed_work_cardinality(
    node_count: int, edge_count: int, ticks: int, *, allow_wait: bool
) -> TimedWork:
    """Count states and every positive-duration arc on the unpruned horizon."""
    nodes = _integer(node_count, "node count", minimum=1)
    edges = _integer(edge_count, "edge count")
    horizon = _integer(ticks, "horizon")
    return TimedWork(
        layer_states=nodes * (horizon + 1),
        move_arcs=edges * horizon * (horizon + 1) // 2,
        wait_arcs=nodes * horizon if allow_wait else 0,
    )


def _directed_edges(value: ArrayLike, n: int) -> IndexArray:
    raw = np.asarray(value)
    if raw.shape == (0,):
        return np.empty((0, 2), dtype=np.int64)
    if raw.ndim != 2 or raw.shape[1] != 2 or raw.dtype.kind not in "iu":
        raise ValueError("edges must be an integer array of source-target pairs")
    if np.any((raw < 0) | (raw >= n)):
        raise ValueError("directed edge vertex outside the graph")
    if np.any(raw[:, 0] == raw[:, 1]):
        raise ValueError("self edges use the explicit wait costs")
    if len(np.unique(raw, axis=0)) != len(raw):
        raise ValueError("duplicate directed edge")
    return np.asarray(raw, dtype=np.int64)


def _losses(value: ArrayLike, label: str) -> FloatArray:
    data = np.asarray(value, dtype=np.float64)
    if np.any(np.isnan(data) | (data < 0)):
        raise ValueError(f"{label} must be nonnegative or positive infinity")
    return data


def _uncertain(value: ArrayLike | None, shape: tuple[int, ...], label: str) -> Mask:
    if value is None:
        return np.zeros(shape, dtype=np.bool_)
    flag = np.asarray(value)
    if flag.dtype != np.dtype(np.bool_) or flag.shape != shape:
        raise ValueError(f"{label} must be a boolean array with shape {shape}")
    return flag


def _time_to_goal(
    incoming: tuple[list[int], ...],
    source: IndexArray,
    first_ticks: IndexArray,
    goal: int,
    horizon: int,
) -> IndexArray:
    """Necessary lower bound on remaining ticks from each vertex."""
    remaining = np.full(len(incoming), horizon + 1, dtype=np.int64)
    remaining[goal] = 0
    heap = [(0, goal)]
    while heap:
        ticks, node = heapq.heappop(heap)
        if ticks != remaining[node]:
            continue
        for edge in incoming[node]:
            candidate = ticks + int(first_ticks[edge])
            previous = int(source[edge])
            if candidate < remaining[previous]:
                remaining[previous] = candidate
                heapq.heappush(heap, (candidate, previous))
    return remaining


@dataclass(slots=True)
class _Budget:
    ceiling: int | None
    attempted: int = 0

    def fits(self, count: int) -> bool:
        if self.ceiling is not None and self.attempted + count > self.ceiling:
            return False
        self.attempted += count
        return True


def _forward(
    start: int,
    goal: int,
    source: IndexArray,
    target: IndexArray,
    loss: FloatArray,
    wait: FloatArray,
    incoming: tuple[list[int], ...],
    budget: _Budget,
) -> FloatArray | None:
    """Advance labels in time and return None if the work cap censors the pass."""
    horizon = loss.shape[1]
    n = len(wait)
    labels = np.full((horizon + 1, n), np.inf)
    labels[0, start] = 0
    if horizon == 0:
        return labels
    finite = np.isfinite(loss)
    first_ticks = np.where(
        np.any(finite, axis=1), np.argmax(finite, axis=1) + 1, horizon + 1
    )
    to_goal = _time_to_goal(incoming, source, first_ticks, goal, horizon)
    if to_goal[start] > horizon:
        return labels
    duration = np.arange(1, horizon + 1, dtype=np.int64)
    finite_wait = np.isfinite(wait)
    for tick in range(horizon):
        current = labels[tick]
        available = np.isfinite(current)
        remaining = horizon - tick

        stop_nodes = np.flatnonzero(available & finite_wait & (to_goal < remaining))
        if not budget.fits(len(stop_nodes)):
            return None
        with np.errstate(over="ignore"):
            candidates = current[stop_nodes] + wait[stop_nodes]
        if not np.all(np.isfinite(candidates)):
            raise ValueError("accumulated timed loss exceeds the finite numeric range")
        labels[tick + 1, stop_nodes] = np.minimum(
            labels[tick + 1, stop_nodes], candidates
        )

        max_ticks = remaining - to_goal[target]
        edges = np.flatnonzero(available[source] & (first_ticks <= max_ticks))
        for offset in range(0, len(edges), _EDGE_CHUNK):
            block = edges[offset : offset + _EDGE_CHUNK]
            local_edges, durations = np.nonzero(
                finite[block, :remaining]
                & (duration[:remaining] <= max_ticks[block, None])
            )
            if not budget.fits(len(local_edges)):
                return None
            used_edges = block[local_edges]
            arrivals = tick + durations + 1
            with np.errstate(over="ignore"):
                candidates = current[source[used_edges]] + loss[used_edges, durations]
            if not np.all(np.isfinite(candidates)):
                raise ValueError(
                    "accumulated timed loss exceeds the finite numeric range"
                )
            np.minimum.at(labels, (arrivals, target[used_edges]), candidates)
    return labels


def _recover(
    labels: FloatArray,
    start: int,
    goal: int,
    source: IndexArray,
    loss: FloatArray,
    wait: FloatArray,
    incoming: tuple[list[int], ...],
) -> tuple[TimedStep, ...]:
    """Reconstruct a minimum-label path with stable predecessor ties."""
    tick, node = labels.shape[0] - 1, goal
    steps = []
    while tick:
        objective = labels[tick, node]
        choices: list[tuple[int, int, int, float]] = []
        if labels[tick - 1, node] + wait[node] == objective:
            choices.append((tick - 1, node, -1, float(wait[node])))
        for edge in incoming[node]:
            previous = int(source[edge])
            with np.errstate(over="ignore"):
                sums = labels[:tick, previous] + loss[edge, tick - 1 :: -1]
            best = np.flatnonzero(sums == objective)
            if len(best):
                depart = int(best[0])
                choices.append(
                    (depart, previous, edge, float(loss[edge, tick - depart - 1]))
                )
        if not choices:
            raise RuntimeError("timed label has no reproducible predecessor")
        depart, previous, edge, step_loss = min(choices)
        steps.append(
            TimedStep(
                previous, node, depart, tick, None if edge < 0 else edge, step_loss
            )
        )
        tick, node = depart, previous
    if node != start:
        raise RuntimeError("timed path did not reconstruct to the start")
    return tuple(reversed(steps))


def solve_timed_path(
    node_count: int,
    edges: ArrayLike,
    move_loss: ArrayLike,
    start: int,
    goal: int,
    *,
    wait_loss: ArrayLike | None = None,
    move_unresolved: ArrayLike | None = None,
    wait_unresolved: ArrayLike | None = None,
    max_relaxations: int | None = None,
) -> TimedPathResult:
    """Find the represented loss optimum at the exact deadline.

    Column k-1 gives a move's loss for k ticks. The column count is the
    deadline horizon. Finite nonnegative losses identify certified transitions
    except where a corresponding boolean mask marks unresolved feasibility.
    Positive infinity excludes an unmasked transition. Masked values are
    optimistic lower bounds, with positive infinity denoting an unknown
    bound whose safe fallback is zero. A finite per-node wait cost permits
    a one-tick wait. Repetition realizes longer waits at that position.

    The work cap counts eligible label relaxation candidates across the
    certified and optimistic passes. Pruning by minimum ticks to the goal
    preserves every route that can satisfy the deadline.
    """
    n = _integer(node_count, "node count", minimum=1)
    start = _integer(start, "start")
    goal = _integer(goal, "goal")
    if start >= n or goal >= n:
        raise ValueError("start and goal must be vertices in the graph")
    ceiling = (
        None if max_relaxations is None else _integer(max_relaxations, "relaxation cap")
    )
    pairs = _directed_edges(edges, n)
    moves = _losses(move_loss, "move losses")
    if moves.ndim != 2 or moves.shape[0] != len(pairs):
        raise ValueError(
            "move losses must have one row per edge and one column per tick"
        )
    horizon = moves.shape[1]
    waits = (
        np.full(n, np.inf) if wait_loss is None else _losses(wait_loss, "wait losses")
    )
    if waits.shape != (n,):
        raise ValueError("wait losses must have one entry per vertex")
    if wait_loss is None and wait_unresolved is not None:
        raise ValueError("wait feasibility needs explicit wait losses")
    uncertain_moves = _uncertain(move_unresolved, moves.shape, "move unresolved")
    uncertain_waits = _uncertain(wait_unresolved, waits.shape, "wait unresolved")
    source, target = pairs.T
    incoming: tuple[list[int], ...] = tuple([] for _ in range(n))
    for edge, node in enumerate(target):
        incoming[node].append(edge)

    budget = _Budget(ceiling)
    certified_moves = np.where(uncertain_moves, np.inf, moves)
    certified_waits = np.where(uncertain_waits, np.inf, waits)
    labels = _forward(
        start, goal, source, target, certified_moves, certified_waits, incoming, budget
    )
    if labels is None:
        return TimedPathResult(
            "budget_exhausted", horizon, attempted_relaxations=budget.attempted
        )
    known = float(labels[horizon, goal])
    optimistic = known
    status: TimedStatus = "success" if math.isfinite(known) else "infeasible"
    if np.any(uncertain_moves) or np.any(uncertain_waits):
        potential_moves = np.where(uncertain_moves & ~np.isfinite(moves), 0.0, moves)
        potential_waits = np.where(uncertain_waits & ~np.isfinite(waits), 0.0, waits)
        potential = _forward(
            start,
            goal,
            source,
            target,
            potential_moves,
            potential_waits,
            incoming,
            budget,
        )
        if potential is None:
            status = "budget_exhausted"
            optimistic = math.inf
        else:
            optimistic = float(potential[horizon, goal])
            if optimistic < known:
                status = "unresolved"

    steps: tuple[TimedStep, ...] = ()
    move_ticks = wait_ticks = None
    if math.isfinite(known):
        steps = _recover(
            labels, start, goal, source, certified_moves, certified_waits, incoming
        )
        move_ticks = sum(
            step.duration_ticks for step in steps if step.edge_index is not None
        )
        wait_ticks = horizon - move_ticks
    return TimedPathResult(
        status=status,
        horizon_ticks=horizon,
        loss=known if math.isfinite(known) else None,
        optimistic_loss=optimistic if math.isfinite(optimistic) else None,
        steps=steps,
        move_ticks=move_ticks,
        wait_ticks=wait_ticks,
        attempted_relaxations=budget.attempted,
    )
