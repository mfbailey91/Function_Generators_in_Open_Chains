"""Immutable P05A search envelopes for a single diagnostic task and phase.

This contract bounds search model evaluations and applied relaxations. The
process meter separately covers topology, setup, scans, witness replay and
terminal work. A contract carries no launch authorization.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import StreamedTiming
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingProof,
    TimingVerificationLimits,
    TimingVerifier,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
)
from inequality_mechanisms.metrics.quasistatic_losses import LossModel


def _digest(data: object) -> str:
    blob = json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(blob.encode()).hexdigest()


def _check_limit(number: int | None, minimum: int) -> int:
    if type(number) is not int or number < minimum:
        raise ValueError("P05A search work requires explicit bounded integers")
    return number


@dataclass(frozen=True, slots=True)
class TimingWorkContract:
    """One source-bound producer and proof allowance per timed slot.

    Partition conservatively before execution, with one solve and one proof
    per slot per attempt. A new retry requires another metered reservation.
    """

    run_id: str
    phase: str
    source_revision: str
    graph_sha256: str
    task: tuple[str, str, str]
    shape: tuple[int, int, int]
    model_sha256: str
    execution_sha256: str
    producer: StreamedTiming
    verifier: TimingVerificationLimits
    max_attempts: int
    max_attempt_cells: int
    max_attempt_relaxations: int
    max_total_cells: int
    max_total_relaxations: int
    policies: tuple[str, str] = field(
        default=("timed_loss", "timed_loss_no_wait"), init=False
    )

    def __post_init__(self) -> None:
        if (
            type(self.phase) is not str
            or self.phase not in ("generation", "independent_replay")
            or type(self.task) is not tuple
            or len(self.task) != 3
            or any(
                type(v) is not str or not v.strip() for v in (*self.task, self.run_id)
            )
            or type(self.shape) is not tuple
            or len(self.shape) != 3
            or type(self.source_revision) is not str
            or not re.fullmatch(r"[0-9a-f]{40}", self.source_revision)
            or any(
                type(v) is not str or not re.fullmatch(r"[0-9a-f]{64}", v)
                for v in (self.model_sha256, self.graph_sha256, self.execution_sha256)
            )
            or type(self.producer) is not StreamedTiming
            or type(self.verifier) is not TimingVerificationLimits
        ):
            raise ValueError("P05A work identity or limit types differ")
        RefinementSetting(*self.shape)
        _check_limit(self.shape[2], 1)
        _check_limit(self.max_attempts, 1)
        _check_limit(self.producer.cache_bytes, 0)
        _check_limit(self.producer.edge_block_size, 1)
        _check_limit(self.producer.solver_ceiling_bytes, 1)
        slots = 3 * 2 * len(self.policies)
        for production, proof, per_attempt, aggregate in (
            (
                self.producer.max_duration_cells,
                self.verifier.max_transition_cells,
                self.max_attempt_cells,
                self.max_total_cells,
            ),
            (
                self.producer.max_relaxations,
                self.verifier.max_relaxations,
                self.max_attempt_relaxations,
                self.max_total_relaxations,
            ),
        ):
            _check_limit(per_attempt, slots * (_check_limit(production, 0) + proof))
            _check_limit(aggregate, self.max_attempts * per_attempt)

    @classmethod
    def for_task(
        cls,
        *,
        run_id: str,
        phase: str,
        source_revision: str,
        graph: ExpectedGraph,
        task: tuple[str, str, str],
        shape: tuple[int, int, int],
        model: LossModel,
        execution_sha256: str,
        producer: StreamedTiming,
        verifier: TimingVerificationLimits,
        max_attempts: int,
        max_attempt_cells: int,
        max_attempt_relaxations: int,
        max_total_cells: int,
        max_total_relaxations: int,
    ) -> TimingWorkContract:
        result = cls(
            run_id,
            phase,
            source_revision,
            graph.identity["sha256"],
            task,
            shape,
            _digest(asdict(model)),
            execution_sha256,
            producer,
            verifier,
            max_attempts,
            max_attempt_cells,
            max_attempt_relaxations,
            max_total_cells,
            max_total_relaxations,
        )
        result._check_graph(graph)
        return result

    @property
    def digest(self) -> str:
        return _digest(asdict(self))

    def check_input(
        self,
        case_id: str,
        bank_id: str,
        task_id: str,
        grid_n: int,
        edge_samples: int,
        horizon: int,
    ) -> None:
        if (
            any(type(n) is not int for n in (grid_n, edge_samples, horizon))
            or (case_id, bank_id, task_id) != self.task
            or (grid_n, edge_samples, horizon) != self.shape
        ):
            raise ValueError("P05A work envelope differs from the task or shape")

    def _check_graph(self, graph: ExpectedGraph) -> None:
        identity = graph.identity
        self.check_input(
            identity["case_id"],
            identity["bank_id"],
            identity["task_id"],
            identity["grid_n"],
            identity["edge_samples"],
            self.shape[2],
        )
        if identity["sha256"] != self.graph_sha256 or set(graph.arms) != {
            "fourbar",
            "span_matched_gearbox",
            "identity_on_shared_q",
        }:
            raise ValueError("P05A work graph identity differs")

    def check_model(self, model: LossModel) -> None:
        if _digest(asdict(model)) != self.model_sha256:
            raise ValueError("P05A work model identity differs")

    def _check_proof(
        self,
        graph: ExpectedGraph,
        key: AttemptKey,
        horizon: int,
        tick_duration: float,
        model: LossModel,
    ) -> None:
        self._check_graph(graph)
        self.check_model(model)
        self.check_input(
            key.case_id, key.bank_id, key.task_id, *self.shape[:2], horizon
        )
        delta = math.dist(graph.identity["q_goal"], graph.identity["q_start"])
        if (
            tick_duration != 1.5 * delta / (0.10 * horizon)
            or key.domain_id not in (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
            or key.objective not in self.policies
            or key.arm_id not in graph.arms
        ):
            raise ValueError("P05A work timing clock or policy differs")

    def new_verifier(
        self,
        on_proof: Callable[[ExpectedGraph, AttemptKey, int, TimingProof], None]
        | None = None,
    ) -> TimingVerifier:
        return TimingVerifier(
            self.verifier,
            phase=self.phase,
            on_proof=on_proof,
            check_proof=self._check_proof,
        )
