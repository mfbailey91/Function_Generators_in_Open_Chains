"""Independent exact-horizon certification on the represented P05A graph."""

from __future__ import annotations

import math
import resource
import sys
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.experiments.planar_paths.acceptance import AttemptKey
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph
from inequality_mechanisms.experiments.planar_paths.protocol import HISTORICAL_DOMAIN_ID
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossEvaluation,
    LossModel,
    LossStatus,
    prepare_loss_constraints,
)
from inequality_mechanisms.search.timed_paths_streaming import (
    HopBounds,
    directed_hop_bounds,
    timing_progress,
)

_Index = NDArray[np.int64]
_Float = NDArray[np.float64]
_Costs = tuple[_Float, _Float]
_MoveCosts = Callable[[_Index, _Index], _Costs]


@dataclass(frozen=True, slots=True)
class TimingVerificationLimits:
    """Local verifier bounds. These are not process-tree or admission bounds."""

    max_transition_cells: int = 4_000_000
    max_relaxations: int = 40_000_000
    max_working_bytes: int = 768 * 1024**2
    block_cells: int = 2048
    cache_bytes: int = 4 * 1024**2

    def __post_init__(self) -> None:
        values = (
            (self.max_transition_cells, 0),
            (self.max_relaxations, 0),
            (self.max_working_bytes, 1),
            (self.block_cells, 1),
            (self.cache_bytes, 0),
        )
        if any(type(value) is not int or value < minimum for value, minimum in values):
            raise ValueError(
                "P05A timing proof limits require bounded integer operands"
            )


@dataclass(frozen=True, slots=True)
class TimingTopology:
    minimum_hops: int | None
    eligible_edges: int
    structural_reason: str | None


@dataclass(frozen=True, slots=True)
class TimingCounters:
    attempted_cells: int = 0
    evaluated_cells: int = 0
    attempted_relaxations: int = 0
    cache_peak_bytes: int = 0
    label_bytes: int = 0
    cpu_seconds: float = 0.0
    worker_peak_rss_bytes: int = 0
    cache_hit_cells: int = 0
    cache_evictions: int = 0
    repeated_cells: int = 0
    padded_cells: int = 0
    scanned_cells: int = 0
    inactive_blocks: int = 0
    eligible_proposals: int = 0
    denied_cells: int = 0
    denied_relaxations: int = 0
    denied_blocks: int = 0
    performed_relaxations: int = 0
    certified_relaxations: int = 0
    optimistic_relaxations: int = 0
    hold_evaluations: int = 0
    hold_relaxations: int = 0
    passes_started: int = 0
    passes_completed: int = 0
    topology_nodes: int = 0
    topology_edges: int = 0
    prepared_move_edges: int = 0
    setup_cpu_seconds: float = 0.0
    tile_tracking_bytes: int = 0


@dataclass(frozen=True, slots=True)
class TimingProof(TimingTopology):
    certified: float | None
    optimistic: float | None
    complete: bool
    reason: str | None
    counters: TimingCounters
    reused: bool = False


class TimingVerificationIncomplete(ValueError):
    """A resource stop keeps the verified witness apart from any optimum."""

    def __init__(
        self, proof: TimingProof, key: AttemptKey, phase: str, incumbent: float | None
    ) -> None:
        super().__init__(
            f"P05A independent timing verification incomplete ({proof.reason})"
        )
        self.proof = proof
        self.key = key
        self.phase = phase
        self.incumbent = incumbent


@dataclass(slots=True)
class _Work:
    limits: TimingVerificationLimits
    attempted_cells: int = 0
    evaluated_cells: int = 0
    attempted_relaxations: int = 0
    cache_peak_bytes: int = 0
    label_bytes: int = 0

    cache_hit_cells: int = 0
    cache_evictions: int = 0
    repeated_cells: int = 0
    padded_cells: int = 0
    scanned_cells: int = 0
    inactive_blocks: int = 0
    eligible_proposals: int = 0
    denied_cells: int = 0
    denied_relaxations: int = 0
    denied_blocks: int = 0
    performed_relaxations: int = 0
    certified_relaxations: int = 0
    optimistic_relaxations: int = 0
    hold_evaluations: int = 0
    hold_relaxations: int = 0
    passes_started: int = 0
    passes_completed: int = 0
    topology_nodes: int = 0
    topology_edges: int = 0
    prepared_move_edges: int = 0
    setup_cpu_seconds: float = 0.0
    tile_tracking_bytes: int = 0

    def compute(self, size: int) -> None:
        self.attempted_cells += size
        if self.evaluated_cells + size > self.limits.max_transition_cells:
            self.denied_cells += size
            self.denied_blocks += 1
            raise _ProofExhausted("transition_cell_limit")

    def relax(self, size: int, *, hold: bool = False) -> None:
        self.attempted_relaxations += size
        if self.attempted_relaxations > self.limits.max_relaxations:
            self.denied_relaxations += size
            self.denied_blocks += 1
            raise _ProofExhausted("relaxation_limit")
        self.performed_relaxations += size
        if hold:
            self.hold_relaxations += size
        if self.passes_started == 1:
            self.certified_relaxations += size
        else:
            self.optimistic_relaxations += size

    def counters(self, started: float) -> TimingCounters:
        data = asdict(self)
        del data["limits"]
        return TimingCounters(
            **data,
            cpu_seconds=time.process_time() - started,
            worker_peak_rss_bytes=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            * (1 if sys.platform == "darwin" else 1024),
        )


def timing_proof_event(
    graph: ExpectedGraph, key: AttemptKey, horizon: int, proof: TimingProof
) -> dict[str, object]:
    """Report actual verification work outside the numerical acceptance record."""
    return {
        "event": "p05a_timing_proof",
        "graph_sha256": graph.identity["sha256"],
        "key": asdict(key),
        "horizon": horizon,
        "complete": proof.complete,
        "reason": proof.reason,
        "reused": proof.reused,
        **asdict(proof.counters),
    }


class _ProofExhausted(Exception):
    """A local budget stopped verification before proving a disposition."""


def _label_costs(evaluated: LossEvaluation) -> _Costs:
    """Translate the frozen physical outcomes into two proof cost tables."""
    status = evaluated.status
    total = evaluated.total
    finite = np.isfinite(total)
    certified = np.where(
        (status == LossStatus.CERTIFIED_FEASIBLE) & finite, total, np.inf
    )
    optimistic = np.where(
        status == LossStatus.UNRESOLVED_LIMIT,
        np.where(finite, total, 0.0),
        certified,
    )
    optimistic = np.where(
        (status == LossStatus.UNRESOLVED_BRANCH)
        | (status == LossStatus.POWER_BALANCE_UNRESOLVED),
        0.0,
        optimistic,
    )
    return certified, optimistic


def _graph_topology(
    graph: ExpectedGraph, key: AttemptKey, horizon: int
) -> tuple[TimingTopology, _Index, _Index, HopBounds]:
    if type(horizon) is not int or horizon < 1:
        raise ValueError("P05A moving timing proof requires a positive horizon")
    graph.arm_index(key.arm_id)
    arrays = graph.arrays
    edges = arrays["directed_edges"]
    start, goal = map(int, arrays["endpoints"])
    if start == goal:
        raise ValueError("P05A stationary timing uses a separate proof")
    historical = key.domain_id == HISTORICAL_DOMAIN_ID
    # Match the domain's graph; every moving edge also needs admissible endpoints.
    graph.node_eligible(start, key.domain_id)
    nodes = (
        arrays["node_valid"] & arrays["b_nodes"] if historical else arrays["node_valid"]
    )
    valid = nodes[edges[:, 0]] & nodes[edges[:, 1]]
    if historical:
        valid &= arrays["b_edges"]
    selected = edges[valid]
    n = len(nodes)
    bounds = directed_hop_bounds(n, selected, start, goal)
    s, t = selected.T
    shortest = int(bounds.from_start[goal])
    # Even at the fastest clock, a move requires one tick. An edge which
    # cannot be joined to both endpoints within H can never appear in a proof.
    eligible = (
        (bounds.from_start[s] < n)
        & (bounds.to_goal[t] < n)
        & (bounds.from_start[s] + bounds.to_goal[t] < horizon)
    )
    hold_nodes = np.flatnonzero(
        nodes
        & (bounds.from_start < n)
        & (bounds.to_goal < n)
        & (bounds.from_start + bounds.to_goal < horizon)
    )
    structural_reason = (
        "structurally_disconnected"
        if shortest == n
        else "structural_tick_shortage"
        if shortest > horizon
        else None
    )
    topology = TimingTopology(
        shortest if shortest < n else None,
        int(np.count_nonzero(eligible)),
        structural_reason,
    )
    return topology, selected[eligible], hold_nodes, bounds


def _sum_costs(prefix: _Float, transition: _Float) -> _Float:
    with np.errstate(over="ignore"):
        result = prefix + transition
    if np.any(np.isfinite(prefix) & np.isfinite(transition) & ~np.isfinite(result)):
        raise ValueError("P05A exact-horizon proof overflowed a finite loss")
    return result


def _tile_layout(edges: int, horizon: int, block_cells: int) -> tuple[int, int, int]:
    """One bit per potential tile, including space for the final short block."""
    width = min(64, block_cells)
    depth = block_cells // width
    columns = (horizon + depth - 1) // depth
    rows = (edges + width - 1) // width
    return width, columns, (rows * columns + 7) // 8


class _Tiles:
    """Retain only byte-bounded exact transition blocks between arrivals/passes."""

    def __init__(
        self, evaluate: _MoveCosts, work: _Work, edges: int, horizon: int
    ) -> None:
        self._width, self._columns, size = _tile_layout(
            edges, horizon, work.limits.block_cells
        )
        self._seen = bytearray(size)
        work.tile_tracking_bytes = size
        self.evaluate = evaluate
        self.work = work
        self._cache: OrderedDict[tuple[int, int], tuple[_Costs, int]] = OrderedDict()
        self._bytes = 0

    def costs(self, edges: _Index, durations: _Index) -> _Costs:
        count = len(edges) * len(durations)
        key = int(edges[0]), int(durations[0])
        found = self._cache.get(key)
        if found is not None:
            self.work.attempted_cells += count
            self.work.cache_hit_cells += count
            self._cache.move_to_end(key)
            return found[0]
        self.work.compute(count)
        values = self.evaluate(
            np.tile(edges, len(durations)), np.repeat(durations, len(edges))
        )
        self.work.evaluated_cells += count
        # Duration stride varies only for the last, possibly short, edge block.
        row = key[0] // self._width
        column = (key[1] - 1) // (self.work.limits.block_cells // len(edges))
        byte, bit = divmod(row * self._columns + column, 8)
        if self._seen[byte] & (1 << bit):
            self.work.repeated_cells += count
        self._seen[byte] |= 1 << bit
        known = values[0].reshape((len(durations), len(edges)))
        low = values[1].reshape(known.shape)
        # Charge both arrays and bounded Python bookkeeping for each cached tile.
        resident = known.nbytes + low.nbytes + 512
        capacity = self.work.limits.cache_bytes
        if resident <= capacity:
            while self._bytes + resident > capacity:
                _, (_, evicted) = self._cache.popitem(last=False)
                self._bytes -= evicted
                self.work.cache_evictions += 1
            self._cache[key] = (known, low), resident
            self._bytes += resident
            self.work.cache_peak_bytes = max(self.work.cache_peak_bytes, self._bytes)
        return known, low


def _arrival_optimum(
    nodes: int,
    start: int,
    goal: int,
    horizon: int,
    edges: _Index,
    bounds: HopBounds,
    holds: _Index,
    wait_cost: _Float,
    moves: _Tiles,
    *,
    optimistic: bool,
    work: _Work,
) -> float:
    """Evaluate in arrival order, with chronological additions on each path."""
    labels = np.full((horizon + 1, nodes), np.inf)
    work.label_bytes = labels.nbytes
    labels[0, start] = 0.0
    s, t = edges.T
    edge_block_size = min(64, work.limits.block_cells)
    max_remaining = horizon - bounds.to_goal
    observe = timing_progress.get()
    for arrival in range(1, horizon + 1):
        if observe is not None:
            observe(
                {
                    "stage": "proof_optimistic" if optimistic else "proof_certified",
                    "tick": arrival,
                    "evaluated_cells": work.evaluated_cells,
                    "attempted_relaxations": work.attempted_relaxations,
                }
            )
        live = labels[arrival]
        previous = labels[arrival - 1, holds]
        use_hold = (
            (max_remaining[holds] >= arrival)
            & np.isfinite(previous)
            & np.isfinite(wait_cost)
        )
        work.scanned_cells += len(holds)
        active_holds = int(np.count_nonzero(use_hold))
        work.eligible_proposals += active_holds
        work.relax(active_holds, hold=True)
        live[holds[use_hold]] = _sum_costs(previous[use_hold], wait_cost[use_hold])
        for offset in range(0, len(edges), edge_block_size):
            edge_ids = np.arange(offset, min(offset + edge_block_size, len(edges)))
            source, target = s[edge_ids], t[edge_ids]
            on_time = arrival <= max_remaining[target]
            if not np.any(on_time):
                work.inactive_blocks += 1
                continue
            duration_block_size = work.limits.block_cells // len(edge_ids)
            for first in range(1, arrival + 1, duration_block_size):
                all_ticks = np.arange(
                    first, min(horizon + 1, first + duration_block_size)
                )
                active_ticks = all_ticks[: arrival + 1 - first]
                prefix = labels[(arrival - active_ticks)[:, None], source]
                reachable = np.isfinite(prefix) & on_time
                work.scanned_cells += reachable.size
                eligible = int(np.count_nonzero(reachable))
                if not eligible:
                    work.inactive_blocks += 1
                    continue
                work.eligible_proposals += eligible
                work.padded_cells += (len(all_ticks) - len(active_ticks)) * len(
                    edge_ids
                )
                cost = moves.costs(edge_ids, all_ticks)[optimistic][: len(active_ticks)]
                use = reachable & np.isfinite(cost)
                work.relax(int(np.count_nonzero(use)))
                proposal = _sum_costs(
                    np.where(use, prefix, np.inf), np.where(use, cost, np.inf)
                )
                np.minimum.at(live, target, np.min(proposal, axis=0))
    return float(labels[horizon, goal])


def _verify_costs(
    nodes: int,
    start: int,
    goal: int,
    horizon: int,
    edges: _Index,
    bounds: HopBounds,
    holds: _Index,
    wait_costs: _Costs,
    move_costs: _MoveCosts,
    work: _Work,
) -> tuple[float, float]:
    moves = _Tiles(move_costs, work, len(edges), horizon)
    results = []
    for optimistic in (False, True):
        # This routine returns only a scalar, releasing its sole label table
        # before the second pass starts.
        work.passes_started += 1
        results.append(
            _arrival_optimum(
                nodes,
                start,
                goal,
                horizon,
                edges,
                bounds,
                holds,
                wait_costs[optimistic],
                moves,
                optimistic=optimistic,
                work=work,
            )
        )
        work.passes_completed += 1
    return results[0], results[1]


def _topology_components(nodes: int, edges: int) -> int:
    """Charge the two graph filters, CSR/BFS and the surviving hop vectors."""
    return 322 * nodes + 254 * edges + 512


def _working_components(
    n: int,
    e: int,
    holds: int,
    horizon: int,
    samples: int,
    limits: TimingVerificationLimits,
) -> int:
    # Labels, copied topology/envelope vectors, plus conservative bounded
    # coefficient and duration block allowances. Process/library memory,
    # graph ownership and producer overlap require separate qualification.
    return (
        8 * (horizon + 1) * n
        + 128 * (n + e)
        + 512 * (e + holds)
        + min(256, max(e, holds)) * (samples * 256 + 2048)
        + limits.block_cells * 2048
        + limits.cache_bytes
        + _tile_layout(e, horizon, limits.block_cells)[2]
    )


class TimingVerifier:
    """A phase-local verifier retaining just one exact input group's outcomes."""

    def __init__(
        self,
        limits: TimingVerificationLimits = TimingVerificationLimits(),
        *,
        phase: str = "isolated",
        check_proof: Callable[[ExpectedGraph, AttemptKey, int, float, LossModel], None]
        | None = None,
        on_proof: Callable[[ExpectedGraph, AttemptKey, int, TimingProof], None]
        | None = None,
    ) -> None:
        self.phase = phase
        self._check_proof = check_proof
        self._attempted: set[AttemptKey] = set()
        self._limits = limits
        self._on_proof = on_proof
        self._geometry: tuple[str, str] | None = None
        self._arms: dict[str, AtlasArm] = {}
        self._proofs: OrderedDict[
            tuple[str, str, str, int, float, LossModel], TimingProof
        ] = OrderedDict()

    def _start_topology(
        self, graph: ExpectedGraph, started: float
    ) -> tuple[_Work, TimingProof | None]:
        work = _Work(self._limits)
        work.topology_nodes = len(graph.arrays["q"])
        work.topology_edges = len(graph.arrays["directed_edges"])
        if (
            _topology_components(work.topology_nodes, work.topology_edges)
            <= self._limits.max_working_bytes
        ):
            return work, None
        work.setup_cpu_seconds = time.process_time() - started
        return work, TimingProof(
            None,
            0,
            None,
            None,
            None,
            False,
            "working_memory_limit",
            work.counters(started),
        )

    @staticmethod
    def topology(graph: ExpectedGraph, key: AttemptKey, horizon: int) -> TimingTopology:
        """Read historical topology using the standard bounded verifier."""
        return TimingVerifier().checked_topology(graph, key, horizon)

    def checked_topology(
        self, graph: ExpectedGraph, key: AttemptKey, horizon: int
    ) -> TimingTopology:
        _, stopped = self._start_topology(graph, time.process_time())
        if stopped is not None:
            if self._on_proof is not None:
                self._on_proof(graph, key, horizon, stopped)
            raise TimingVerificationIncomplete(stopped, key, self.phase, None)
        return _graph_topology(graph, key, horizon)[0]

    def prove(
        self,
        graph: ExpectedGraph,
        key: AttemptKey,
        *,
        horizon: int,
        tick_duration: float,
        model: LossModel,
    ) -> TimingProof:
        if (
            not key.timed
            or type(horizon) is not int
            or horizon < 1
            or not math.isfinite(tick_duration)
            or tick_duration <= 0.0
        ):
            raise ValueError("P05A timing proof needs a moving clock and timing policy")
        if self._check_proof is not None:
            self._check_proof(graph, key, horizon, tick_duration, model)
        graph.arm_index(key.arm_id)
        arm = graph.arms[key.arm_id]
        geometry = (graph.identity["sha256"], graph.identity["realized_case_sha256"])
        if geometry != self._geometry or (
            key.arm_id in self._arms and self._arms[key.arm_id] is not arm
        ):
            self._proofs.clear()
            self._arms.clear()
            self._geometry = geometry
        self._arms[key.arm_id] = arm
        slot = key.arm_id, key.domain_id, key.objective, horizon, tick_duration, model
        previous = self._proofs.get(slot)
        if previous is not None:
            self._proofs.move_to_end(slot)
            checked = replace(previous, counters=TimingCounters(), reused=True)
        else:
            if self._check_proof is not None:
                if key in self._attempted:
                    raise ValueError("P05A repeat proof requires a new metered attempt")
                self._attempted.add(key)
            checked = self._compute(graph, key, horizon, tick_duration, model)
            if checked.complete:
                self._proofs[slot] = checked
                if len(self._proofs) > 32:
                    self._proofs.popitem(last=False)
        if self._on_proof is not None:
            self._on_proof(graph, key, horizon, checked)
        return checked

    def _compute(
        self,
        graph: ExpectedGraph,
        key: AttemptKey,
        horizon: int,
        tick_duration: float,
        model: LossModel,
    ) -> TimingProof:
        started = time.process_time()
        observe = timing_progress.get()
        if observe is not None:
            observe(
                {
                    "stage": "proof_setup",
                    "arm_id": key.arm_id,
                    "domain": key.domain_id,
                    "policy": "with_waits"
                    if key.objective == "timed_loss"
                    else "no_waits",
                }
            )
        work, stopped = self._start_topology(graph, started)
        if stopped is not None:
            return stopped
        topology, edges, holds, bounds = _graph_topology(graph, key, horizon)
        work.setup_cpu_seconds = time.process_time() - started
        shortest, eligible, structural = (
            topology.minimum_hops,
            topology.eligible_edges,
            topology.structural_reason,
        )
        if structural is not None:
            return TimingProof(
                shortest,
                eligible,
                structural,
                None,
                None,
                True,
                None,
                work.counters(started),
            )
        q = graph.arrays["q"]
        if key.objective != "timed_loss":
            holds = holds[:0]
        start, goal = map(int, graph.arrays["endpoints"])
        samples: int = graph.identity["edge_samples"]
        arm = graph.arms[key.arm_id]
        direction = graph.identity["direction"]
        try:
            if (
                _working_components(
                    len(q), len(edges), len(holds), horizon, samples, self._limits
                )
                > self._limits.max_working_bytes
            ):
                raise _ProofExhausted("working_memory_limit")
            # Bound the physical coefficient and duration calls independently.
            source, target = edges.T
            prepared = prepare_loss_constraints(
                arm,
                q[source],
                q[target],
                direction,
                model,
                edge_n_samples=samples,
                batch_size=256,
            )
            work.prepared_move_edges = len(edges)
            hold_costs = (np.empty(len(holds)), np.empty(len(holds)))
            for begin in range(0, len(holds), self._limits.block_cells):
                end = min(begin + self._limits.block_cells, len(holds))
                work.compute(end - begin)
                at = q[holds[begin:end]]
                wait = prepare_loss_constraints(
                    arm,
                    at,
                    at,
                    direction,
                    model,
                    edge_n_samples=samples,
                    batch_size=256,
                )
                hold = _label_costs(wait.evaluate(tick_duration))
                work.evaluated_cells += end - begin
                work.hold_evaluations += end - begin
                for target_cost, cost in zip(hold_costs, hold, strict=True):
                    target_cost[begin:end] = cost

            def edge_costs(ids: _Index, durations: _Index) -> _Costs:
                return _label_costs(
                    prepared.evaluate(tick_duration * durations, indices=ids)
                )

            work.setup_cpu_seconds = time.process_time() - started
            certified, optimistic = _verify_costs(
                len(q),
                start,
                goal,
                horizon,
                edges,
                bounds,
                holds,
                hold_costs,
                edge_costs,
                work,
            )
        except _ProofExhausted as exc:
            if not work.passes_started:
                work.setup_cpu_seconds = time.process_time() - started
            return TimingProof(
                shortest,
                eligible,
                None,
                None,
                None,
                False,
                str(exc),
                work.counters(started),
            )
        if optimistic > certified:
            raise ValueError(
                "P05A timing proof lower bound exceeds its certified optimum"
            )
        return TimingProof(
            shortest,
            eligible,
            None,
            certified if math.isfinite(certified) else None,
            optimistic if math.isfinite(optimistic) else None,
            True,
            None,
            work.counters(started),
        )
