"""Bounded-memory exact-deadline solver for the prospective planar study."""

from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable, Sized
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from numpy.typing import ArrayLike

from inequality_mechanisms.search.timed_paths import (
    FloatArray,
    IndexArray,
    Mask,
    TimedPathResult,
    TimedStatus,
    TimedStep,
    _Budget,
    _directed_edges,
    _integer,
    _losses,
    _uncertain,
)

MoveCosts = Callable[[IndexArray, int], tuple[FloatArray, Mask]]
Notify = Callable[[dict[str, Any]], None]

# Optional, process-local observations. Never part of a proof or result frame.
timing_progress: ContextVar[Notify | None] = ContextVar("timing_progress", default=None)


@dataclass(frozen=True, slots=True)
class HopBounds:
    """Shortest directed move counts, using node count for unreachable nodes."""

    from_start: IndexArray
    to_goal: IndexArray


@dataclass(frozen=True, slots=True)
class StreamingMemory:
    """Conservative solver working arrays and cache, exclusive of its caller."""

    topology_and_labels_bytes: int
    block_scratch_bytes: int
    cache_bytes: int

    @property
    def total_bytes(self) -> int:
        return (
            self.topology_and_labels_bytes + self.block_scratch_bytes + self.cache_bytes
        )


def streaming_memory(
    node_count: int,
    edge_count: int,
    horizon: int,
    *,
    edge_block_size: int,
    cache_bytes: int,
) -> StreamingMemory:
    """Estimate peak solver memory before committing to the label allocation.

    Count one binary64 label table, compact CSR, index/sort temporaries, a
    conservative Python BFS queue and traceback allowance, and in-flight block
    vectors. The supplied cost evaluator's own scratch, preparation, process
    baseline and watchdog margin are separate charges.
    """
    n = _integer(node_count, "node count", minimum=1)
    e = _integer(edge_count, "edge count")
    h = _integer(horizon, "horizon")
    block = min(e, _integer(edge_block_size, "edge block size", minimum=1))
    return StreamingMemory(
        8 * n * (h + 1) + 258 * n + 190 * e + 512 * (h + 1),
        320 * block,
        _integer(cache_bytes, "cost cache bytes"),
    )


def _csr(vertices: IndexArray, n: int) -> tuple[IndexArray, IndexArray]:
    order = np.asarray(np.argsort(vertices, kind="stable"), dtype=np.int64)
    offsets = np.empty(n + 1, dtype=np.int64)
    offsets[0] = 0
    np.cumsum(np.bincount(vertices, minlength=n), out=offsets[1:])
    return offsets, order


def _hop_search(
    offsets: IndexArray, edge_order: IndexArray, targets: IndexArray, start: int
) -> IndexArray:
    n = len(offsets) - 1
    hops = np.full(n, n, dtype=np.int64)
    hops[start] = 0
    queue = deque([start])
    while queue:
        u = queue.popleft()
        for i in range(int(offsets[u]), int(offsets[u + 1])):
            v = int(targets[edge_order[i]])
            if hops[v] == n:
                hops[v] = hops[u] + 1
                queue.append(v)
    return hops


def _operands(
    node_count: int, edges: ArrayLike, start: int, goal: int
) -> tuple[int, IndexArray, int, int]:
    n = _integer(node_count, "node count", minimum=1)
    start, goal = _integer(start, "start"), _integer(goal, "goal")
    if start >= n or goal >= n:
        raise ValueError("start and goal must be vertices in the graph")
    return n, _directed_edges(edges, n), start, goal


def directed_hop_bounds(
    node_count: int, edges: ArrayLike, start: int, goal: int
) -> HopBounds:
    """Compute forward and reverse minimum hops on an actual directed overlay."""
    n, pairs, start, goal = _operands(node_count, edges, start, goal)
    source, target = pairs.T
    return HopBounds(
        _hop_search(*_csr(source, n), target, start),
        _hop_search(*_csr(target, n), source, goal),
    )


class _DurationWorkExhausted(Exception):
    """Candidate duration evaluation budget exhausted."""


@dataclass(slots=True)
class _TimingWork:
    phase: str = "preflight"
    reason: str = "completed_search"
    requested: int = 0
    evaluated: int = 0
    inflight: int = 0
    cache_hits: int = 0
    cache_peak_bytes: int = 0
    duration_denied: int = 0
    relaxations: int = 0
    relaxations_denied: int = 0
    edge_scans: int = 0
    duration_scans: int = 0
    cache_evictions: int = 0
    hold_relaxations: int = 0
    traceback_moves_compared: int = 0
    traceback_waits_compared: int = 0

    def counters(self) -> dict[str, int]:
        return {
            "edge_scans_cumulative": self.edge_scans,
            "duration_scans_cumulative": self.duration_scans,
            "duration_cache_evictions_cumulative": self.cache_evictions,
            "hold_relaxations_cumulative": self.hold_relaxations,
            "duration_cells_visited_cumulative": self.requested,
            "duration_cells_requested_cumulative": self.requested,
            "duration_cells_evaluated_cumulative": self.evaluated,
            "duration_cells_inflight": self.inflight,
            "duration_cache_hits_cumulative": self.cache_hits,
            "duration_cells_denied_cumulative": self.duration_denied,
            "cache_peak_bytes": self.cache_peak_bytes,
            "attempted_relaxations_cumulative": self.relaxations,
            "relaxations_denied_cumulative": self.relaxations_denied,
            "traceback_moves_compared_cumulative": self.traceback_moves_compared,
            "traceback_waits_compared_cumulative": self.traceback_waits_compared,
        }


_CACHE_ENTRY_OVERHEAD = 768
_CACHE_CELL_BYTES = (
    np.dtype(np.int64).itemsize
    + np.dtype(np.float64).itemsize
    + np.dtype(np.bool_).itemsize
)


def attainable_cache_bytes(capacity: int, evaluated_cells: int) -> int:
    """Bound the charge from cold work, allowing a sparse one-cell block per cell."""
    return min(capacity, evaluated_cells * (_CACHE_CELL_BYTES + _CACHE_ENTRY_OVERHEAD))


class _CostBlocks:
    """Evaluate only requested cells, with an optional byte-capped exact cache."""

    def __init__(
        self,
        read: MoveCosts,
        capacity: int,
        cell_ceiling: int | None,
        work: _TimingWork,
    ) -> None:
        self.read = read
        self.capacity = capacity
        self.cell_ceiling = cell_ceiling
        self.work = work
        self.cache: OrderedDict[tuple[int, bytes], tuple[FloatArray, Mask, int]] = (
            OrderedDict()
        )
        self.bytes = 0

    def __call__(self, ids: IndexArray, duration: int) -> tuple[FloatArray, Mask]:
        count = len(ids)
        self.work.requested += count
        key = duration, ids.tobytes() if self.capacity else b""
        hit = self.cache.get(key)
        if hit is not None:
            self.cache.move_to_end(key)
            self.work.cache_hits += count
            return hit[0], hit[1]
        if (
            self.cell_ceiling is not None
            and self.work.evaluated + count > self.cell_ceiling
        ):
            self.work.reason = "duration_cell_limit"
            self.work.duration_denied += count
            raise _DurationWorkExhausted
        self.work.inflight += count
        loss, unclear = self.read(ids, duration)
        self.work.inflight -= count
        self.work.evaluated += count
        loss = _losses(loss, "streamed move losses")
        if loss.shape != ids.shape:
            raise ValueError("streamed move costs must match the requested edges")
        unclear = _uncertain(unclear, ids.shape, "streamed move unresolved")
        charge = len(key[1]) + loss.nbytes + unclear.nbytes + _CACHE_ENTRY_OVERHEAD
        if charge <= self.capacity:
            while self.bytes + charge > self.capacity:
                _, (_, _, remove) = self.cache.popitem(last=False)
                self.work.cache_evictions += 1
                self.bytes -= remove
            self.cache[key] = loss.copy(), unclear.copy(), charge
            self.bytes += charge
            self.work.cache_peak_bytes = max(self.work.cache_peak_bytes, self.bytes)
        return loss, unclear


@dataclass(slots=True)
class _Search:
    source: IndexArray
    target: IndexArray
    bound: HopBounds
    costs: _CostBlocks
    horizon: int
    block_size: int
    budget: _Budget
    saw_uncertainty: bool = False
    states: int = 0

    def _fit(self, count: int) -> bool:
        work = self.costs.work
        if self.budget.fits(count):
            work.relaxations += count
            return True
        work.relaxations_denied += count
        work.reason = "relaxation_limit"
        return False

    def forward(
        self,
        start: int,
        waits: FloatArray,
        wait_unclear: Mask,
        *,
        optimistic: bool,
    ) -> FloatArray | None:
        h, n = self.horizon, len(waits)
        labels = np.full((h + 1, n), np.inf, dtype=np.float64)
        labels[0, start] = 0.0
        to_goal = self.bound.to_goal
        edge_remainder = to_goal[self.target]
        source_bound = self.bound.from_start[self.source]
        wait_cost = _effective(waits, wait_unclear, optimistic)
        finite_wait = np.isfinite(wait_cost)
        self.states = 0
        observe = timing_progress.get()
        for tick in range(h):
            if observe is not None:
                observe(
                    dict(
                        stage=self.costs.work.phase,
                        tick=tick,
                        **self.costs.work.counters(),
                    )
                )
            current = labels[tick]
            available = np.isfinite(current)
            self.states += int(np.count_nonzero(available))
            remaining = h - tick
            can_wait = available & (to_goal < remaining) & (to_goal < n)
            self.saw_uncertainty |= bool(np.any(can_wait & wait_unclear))
            stop = np.flatnonzero(can_wait & finite_wait)
            if not self._fit(len(stop)):
                return None
            self.costs.work.hold_relaxations += len(stop)
            candidate = _total(current[stop], wait_cost[stop])
            labels[tick + 1, stop] = np.minimum(labels[tick + 1, stop], candidate)
            self.costs.work.edge_scans += len(self.source)
            active = available[self.source] & (source_bound <= tick)
            candidate_edges = np.flatnonzero(
                active & (edge_remainder < remaining) & (edge_remainder < n)
            )
            if not len(candidate_edges):
                continue
            for duration in range(
                1, remaining - int(np.min(edge_remainder[candidate_edges])) + 1
            ):
                # Apply directed hop pruning before requesting a duration.
                self.costs.work.duration_scans += len(candidate_edges)
                ids = candidate_edges[
                    edge_remainder[candidate_edges] <= remaining - duration
                ]
                for offset in range(0, len(ids), self.block_size):
                    block = ids[offset : offset + self.block_size]
                    pair_loss, unclear = self.costs(block, duration)
                    self.saw_uncertainty |= bool(np.any(unclear))
                    cost = _effective(pair_loss, unclear, optimistic)
                    finite = np.isfinite(cost)
                    used = block[finite]
                    if not self._fit(len(used)):
                        return None
                    candidate = _total(current[self.source[used]], cost[finite])
                    np.minimum.at(labels[tick + duration], self.target[used], candidate)
        self.states += int(np.count_nonzero(np.isfinite(labels[h])))
        return labels

    def recover(
        self,
        labels: FloatArray,
        source: int,
        target: int,
        waits: FloatArray,
        incoming: tuple[IndexArray, IndexArray],
    ) -> tuple[TimedStep, ...]:
        tick, node = self.horizon, target
        offsets, by_target = incoming
        steps = []
        observe = timing_progress.get()
        while tick:
            if observe is not None:
                observe(
                    dict(
                        stage="reconstruction", tick=tick, **self.costs.work.counters()
                    )
                )
            objective = labels[tick, node]
            predecessor: tuple[int, int, int, float] | None = None
            self.costs.work.traceback_waits_compared += 1
            if labels[tick - 1, node] + waits[node] == objective:
                predecessor = (tick - 1, node, -1, float(waits[node]))
            incoming_ids = by_target[offsets[node] : offsets[node + 1]]
            for depart in range(tick):
                live = np.isfinite(labels[depart, self.source[incoming_ids]])
                ids = incoming_ids[live]
                for offset in range(0, len(ids), self.block_size):
                    block = ids[offset : offset + self.block_size]
                    cost, unclear = self.costs(block, tick - depart)
                    self.costs.work.traceback_moves_compared += len(block)
                    with np.errstate(over="ignore"):
                        total = labels[depart, self.source[block]] + cost
                    for part in np.flatnonzero((total == objective) & ~unclear):
                        edge = int(block[part])
                        choice = (
                            depart,
                            int(self.source[edge]),
                            edge,
                            float(cost[part]),
                        )
                        if predecessor is None or choice < predecessor:
                            predecessor = choice
                if predecessor is not None and predecessor[0] == depart:
                    break
            if predecessor is None:
                raise RuntimeError(
                    "streamed timing label has no reproducible predecessor"
                )
            depart, previous, edge, step_loss = predecessor
            steps.append(
                TimedStep(
                    previous, node, depart, tick, edge if edge >= 0 else None, step_loss
                )
            )
            tick, node = depart, previous
        if node != source:
            raise RuntimeError("streamed timing witness starts at the wrong vertex")
        return tuple(reversed(steps))


def _effective(loss: FloatArray, mask: Mask, optimistic: bool) -> FloatArray:
    if optimistic:
        return np.where(mask & ~np.isfinite(loss), 0.0, loss)
    return np.where(mask, np.inf, loss)


def _total(prefix: FloatArray, loss: FloatArray) -> FloatArray:
    with np.errstate(over="ignore"):
        total = prefix + loss
    if not np.all(np.isfinite(total)):
        raise ValueError("accumulated timed loss exceeds the finite numeric range")
    return total


def solve_timed_path_streaming(
    node_count: int,
    edges: ArrayLike,
    horizon: int,
    start: int,
    goal: int,
    move_costs: MoveCosts,
    *,
    wait_loss: ArrayLike | None = None,
    wait_unresolved: ArrayLike | None = None,
    edge_block_size: int = 1024,
    cache_bytes: int = 0,
    max_relaxations: int | None = None,
    max_duration_cells: int | None = None,
    max_working_bytes: int | None = None,
    emit: Notify | None = None,
) -> TimedPathResult:
    """Find an exact-deadline optimum from a stable indexed duration evaluator.

    Costs and unresolved flags have the dense solver's meaning. Directed
    forward and reverse hop bounds are optimistic, independent of duration
    feasibility. The certified pass ignores unresolved arcs. An optimistic
    pass is necessary only if a certified prefix can encounter an unresolved
    arc or wait. Use one label table at a time and replay certified predecessors
    with the same deterministic tie order as the dense solver.
    """
    work = _TimingWork()
    started = time.process_time()
    result = None
    error_type = None
    try:
        result = _solve_timed_path_streaming(
            node_count,
            edges,
            horizon,
            start,
            goal,
            move_costs,
            wait_loss=wait_loss,
            wait_unresolved=wait_unresolved,
            edge_block_size=edge_block_size,
            cache_bytes=cache_bytes,
            max_relaxations=max_relaxations,
            max_duration_cells=max_duration_cells,
            max_working_bytes=max_working_bytes,
            emit=emit,
            work=work,
        )
        return result
    except BaseException as exc:
        if work.reason == "completed_search":
            work.reason = "solver_error"
        error_type = type(exc).__name__
        raise
    finally:
        if emit is not None:
            emit(
                {
                    "event": "timing_terminal",
                    "phase": work.phase,
                    "reason": work.reason,
                    "status": "failed" if result is None else result.status,
                    "error_type": error_type,
                    "cpu_seconds": time.process_time() - started,
                    **work.counters(),
                }
            )


def _solve_timed_path_streaming(
    node_count: int,
    edges: ArrayLike,
    horizon: int,
    start: int,
    goal: int,
    move_costs: MoveCosts,
    *,
    wait_loss: ArrayLike | None = None,
    wait_unresolved: ArrayLike | None = None,
    edge_block_size: int = 1024,
    cache_bytes: int = 0,
    max_relaxations: int | None = None,
    max_duration_cells: int | None = None,
    max_working_bytes: int | None = None,
    emit: Notify | None,
    work: _TimingWork,
) -> TimedPathResult:
    h = _integer(horizon, "horizon")
    block = _integer(edge_block_size, "edge block size", minimum=1)
    cache_bytes = _integer(cache_bytes, "cache bytes")
    if not isinstance(edges, Sized):
        raise ValueError("directed edges must provide an outer row count")
    bound = streaming_memory(
        node_count, len(edges), h, edge_block_size=block, cache_bytes=cache_bytes
    )
    if max_working_bytes is not None and bound.total_bytes > _integer(
        max_working_bytes, "timing memory ceiling", minimum=1
    ):
        work.reason = "memory_limit"
        raise ValueError("streaming timing working-memory estimate exceeds the ceiling")
    n, pairs, start, goal = _operands(node_count, edges, start, goal)
    source, target = pairs.T
    waits = (
        np.full(n, np.inf) if wait_loss is None else _losses(wait_loss, "wait losses")
    )
    if waits.shape != (n,) or wait_loss is None and wait_unresolved is not None:
        raise ValueError("wait feasibility needs a per-vertex wait cost")
    unclear_wait = _uncertain(wait_unresolved, waits.shape, "wait unresolved")
    ceiling = (
        None if max_relaxations is None else _integer(max_relaxations, "relaxation cap")
    )
    duration_ceiling = (
        None
        if max_duration_cells is None
        else _integer(max_duration_cells, "duration cell cap")
    )
    incoming = _csr(target, n)
    hops = HopBounds(
        _hop_search(*_csr(source, n), target, start),
        _hop_search(*incoming, source, goal),
    )
    min_hops = int(hops.from_start[goal])
    keep = (
        (hops.from_start[source] < n)
        & (hops.to_goal[target] < n)
        & (hops.from_start[source] + hops.to_goal[target] < h)
    )
    if emit is not None:
        emit(
            {
                "event": "timing_topology",
                "node_count": n,
                "directed_edges": len(pairs),
                "horizon_ticks": h,
                "structurally_eligible_edges": int(np.count_nonzero(keep)),
                "minimum_hops": min_hops if min_hops < n else None,
                "structural_tick_shortage": min_hops < n and min_hops > h,
                "declared_working_bytes": bound.total_bytes,
                **asdict(bound),
            }
        )
    if min_hops == n:
        work.reason = "structurally_disconnected"
        return TimedPathResult("infeasible", h)
    if min_hops > h:
        work.reason = "structural_tick_shortage"
        return TimedPathResult("infeasible", h)
    if h == 0:
        work.reason = "zero_horizon"
        return TimedPathResult("success", h, 0.0, 0.0, move_ticks=0, wait_ticks=0)

    costs = _CostBlocks(move_costs, cache_bytes, duration_ceiling, work)
    budget = _Budget(ceiling)
    search = _Search(source, target, hops, costs, h, block, budget)
    elapsed = time.process_time()
    if emit is not None:
        emit(
            {
                "event": "timing_label_allocation",
                "label_shape": [h + 1, n],
                "passes_live": 1,
            }
        )
    work.phase = "certified"
    try:
        certified = search.forward(start, waits, unclear_wait, optimistic=False)
    except _DurationWorkExhausted:
        certified = None
        if emit is not None:
            emit({"event": "timing_duration_work_exhausted", "phase": "certified"})
    if emit is not None:
        _emit_pass(emit, search, elapsed, completed=certified is not None)
    if certified is None:
        return TimedPathResult(
            "budget_exhausted", h, attempted_relaxations=budget.attempted
        )
    known = float(certified[h, goal])
    incumbent = math.isfinite(known)
    start_replay = time.process_time()
    work.phase = "reconstruction"
    try:
        steps = (
            search.recover(
                certified, start, goal, _effective(waits, unclear_wait, False), incoming
            )
            if incumbent
            else ()
        )
    except _DurationWorkExhausted:
        if emit is not None:
            emit({"event": "timing_duration_work_exhausted", "phase": "reconstruction"})
        return TimedPathResult(
            "budget_exhausted",
            h,
            attempted_relaxations=budget.attempted,
        )
    del certified
    if emit is not None:
        emit(
            {
                "event": "timing_reconstruction",
                "steps": len(steps),
                "cpu_seconds": time.process_time() - start_replay,
                **work.counters(),
            }
        )
    optimistic = known
    status: TimedStatus = "success" if incumbent else "infeasible"
    if search.saw_uncertainty:
        work.phase = "optimistic"
        elapsed = time.process_time()
        try:
            potential = search.forward(start, waits, unclear_wait, optimistic=True)
        except _DurationWorkExhausted:
            potential = None
            if emit is not None:
                emit({"event": "timing_duration_work_exhausted", "phase": "optimistic"})
        if emit is not None:
            _emit_pass(emit, search, elapsed, completed=potential is not None)
        if potential is None:
            status, optimistic = "budget_exhausted", math.inf
        else:
            optimistic = float(potential[h, goal])
            if optimistic < known:
                status = "unresolved"
    move_ticks = sum(
        step.duration_ticks for step in steps if step.edge_index is not None
    )
    return TimedPathResult(
        status,
        h,
        known if incumbent else None,
        optimistic if math.isfinite(optimistic) else None,
        steps,
        move_ticks if incumbent else None,
        h - move_ticks if incumbent else None,
        budget.attempted,
    )


def _emit_pass(emit: Notify, search: _Search, start: float, *, completed: bool) -> None:
    work = search.costs.work
    emit(
        {
            "event": "timing_pass_completed" if completed else "timing_pass_censored",
            "phase": work.phase,
            "cpu_seconds": time.process_time() - start,
            "reachable_states": search.states,
            **work.counters(),
        }
    )
