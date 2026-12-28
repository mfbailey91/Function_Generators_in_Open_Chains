"""Metered single-task P05A software qualification, distinct from calibration.

No run registration, output creation, deployment trust or funding is supplied
by this module. The caller owns an external meter and guarded shard writer.
"""

from __future__ import annotations

import json
import math
import os
import resource
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Any

from inequality_mechanisms.audits.p05a_memory import (
    VerifiedGraphDimensions,
    verified_historical_dimensions,
    verify_runtime_dimensions,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    budget,
    is_monitored,
    mode_for,
)
from inequality_mechanisms.audits.p05a_qualification import DIAGNOSTIC_SHAPES
from inequality_mechanisms.audits.planar_paths import (
    PlanarRunAdmission,
    RunAdmissionError,
)
from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    nominal_loss_model,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    V6_ID,
    monitored_timing_caps,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    P05A_OBSERVATION_SCHEMA,
    canonical_bytes,
    digest_operands,
    frozen_task_operands,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_SHA256,
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import MeterReceipt
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerificationIncomplete,
    TimingVerificationLimits,
    timing_proof_event,
)
from inequality_mechanisms.experiments.planar_paths.p05a_work import TimingWorkContract
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.planar_paths.study_run import Emit
from inequality_mechanisms.search.timed_paths import timed_work_cardinality
from inequality_mechanisms.search.timed_paths_streaming import attainable_cache_bytes

_SCHEMA = "planar.paths.p05a.single_task.v1"
_REHEARSAL = "p05a_rehearsal_v1"
_TASK = ("span_j1_175_j2_175", "application", "application_000")
_SMALL = (5, 4, 16)
_PHASES = ("generation", "independent_replay")
_FAMILIES = {"primary": ("travel", "load", "loss"), "timed": ("with_waits", "no_waits")}


class DiagnosticIncomplete(ValueError):
    """An execution limit leaves the observation unqualified."""


def _children_us() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return 1e6 * (usage.ru_utime + usage.ru_stime)


class LifecycleMeter:
    """Independent enclosing CPU cross-check for a dedicated supervisor process.

    Includes observed children through final verification. No claims about CPU
    outside this interval or unobserved descendants. Attempt receipts are
    rounded individually, so only positive residual time is added.
    """

    def __init__(self) -> None:
        self._start = time.process_time_ns()
        self._children = _children_us()
        self._wall = time.monotonic_ns()

    def summary(self, attempts: Sequence[MeterReceipt]) -> dict[str, int]:
        if len({a.binding_sha256 for a in attempts}) != len(attempts):
            raise ValueError("P05A duplicate attempt charge")
        child = math.ceil(_children_us() - self._children)
        own = (time.process_time_ns() - self._start + 999) // 1000
        accounted = sum(a.cpu_microseconds for a in attempts)
        return {
            "elapsed_microseconds": (time.monotonic_ns() - self._wall + 999) // 1000,
            "child_cpu_microseconds": child,
            "parent_cpu_microseconds": own,
            "attempt_cpu_microseconds": accounted,
            "outer_cpu_microseconds": max(0, child + own - accounted),
            "total_cpu_microseconds": max(accounted, child + own),
        }


def _execution(protocol: PlanarProtocol) -> str:
    return digest_operands(
        {
            "mode": "isolated_rehearsal",
            "protocol": protocol.digest,
            "config": protocol.config,
            "bank": protocol.task_bank["sha256"],
        }
    )


def _reduced_protocol(repo: Path) -> PlanarProtocol:
    approved = load_p05a_protocol(repo)
    approved.config["numerics"].update(
        grid_ladder=[5, 9, 17],
        edge_samples_ladder=[2, 4, 8],
        timed_ticks_ladder=[8, 16, 32],
        calibration_reference={"grid_n": 5, "edge_samples": 4, "timed_ticks": 16},
    )
    return approved


def _approved_rehearsal(repo: Path, supplied: PlanarProtocol) -> PlanarProtocol:
    approved = _reduced_protocol(repo)
    if canonical_bytes(asdict(supplied)) != canonical_bytes(asdict(approved)):
        raise ValueError(
            "P05A rehearsal inputs differ from the frozen physical protocol"
        )
    return approved


def rehearsal_contract(
    repo: Path,
    protocol: PlanarProtocol,
    phase: str,
    *,
    source_revision: str | None = None,
) -> TimingWorkContract:
    """Only the reduced, non-registrable 175/175 control can use these caps."""
    protocol = _approved_rehearsal(repo, protocol)
    if source_revision is None:
        source_revision = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip()
    graph = ExpectedGraphCache(repo, protocol)(
        AttemptKey(*_TASK, "fourbar", "historical_b", "timed_loss"),
        RefinementSetting(*_SMALL),
    )
    # A local control only. No fine-grid or campaign budgets are derived here.
    return TimingWorkContract.for_task(
        run_id=_REHEARSAL,
        source_revision=source_revision,
        phase=phase,
        graph=graph,
        task=_TASK,
        shape=_SMALL,
        model=nominal_loss_model(protocol.config),
        execution_sha256=_execution(protocol),
        producer=StreamedTiming(max_relaxations=1_000_000, max_duration_cells=500_000),
        verifier=TimingVerificationLimits(
            max_transition_cells=500_000, max_relaxations=1_000_000
        ),
        max_attempts=3,
        max_attempt_cells=12_000_000,
        max_attempt_relaxations=24_000_000,
        max_total_cells=36_000_000,
        max_total_relaxations=72_000_000,
    )


def _scope(
    repo: Path, protocol: PlanarProtocol, w: TimingWorkContract
) -> tuple[PlanarProtocol, VerifiedGraphDimensions, int]:
    if protocol.digest != P05A_PROTOCOL_SHA256 or w.task != _TASK:
        raise ValueError("P05A diagnostic protocol or task mismatch")
    if w.run_id == _REHEARSAL:
        protocol = _approved_rehearsal(repo, protocol)
        w.check_model(nominal_loss_model(protocol.config))
        if w.shape != _SMALL or w.execution_sha256 != _execution(protocol):
            raise ValueError("P05A rehearsal shape or execution mismatch")
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip()
        if w.source_revision != head:
            raise ValueError("P05A rehearsal source revision mismatch")
        graph = ExpectedGraphCache(repo, protocol)(
            AttemptKey(*_TASK, "fourbar", "historical_b", "timed_loss"),
            RefinementSetting(*_SMALL),
        )
        digest = graph.identity["sha256"]
        if digest != w.graph_sha256:
            raise ValueError("P05A rehearsal graph differs from the frozen attachment")
        return (
            protocol,
            VerifiedGraphDimensions(
                digest, len(graph.arrays["q"]), len(graph.arrays["directed_edges"])
            ),
            int(graph.arrays["b_edges"].sum()),
        )
    if DIAGNOSTIC_SHAPES.get(w.run_id) != w.shape:
        raise ValueError("P05A unknown diagnostic shape")
    # Never let the reduced-fixture adapter become a launch entry point.
    # Resolve the historical operands for review. Registration alone cannot
    # substitute for a verified worker reservation and independent metering.
    verified_historical_dimensions(repo, w.run_id)
    raise ValueError("P05A scientific diagnostics require a metered admitted worker")


@dataclass(frozen=True, slots=True)
class AdmittedDiagnosticScope:
    """Exact repository admission and independently resolved numerical inputs."""

    repo: Path
    admission: PlanarRunAdmission
    protocol: PlanarProtocol
    contracts: Mapping[str, TimingWorkContract]
    dimensions: VerifiedGraphDimensions
    historical_edges: int
    read_only: bool
    monitor_path: Path | None = None
    reader_proof_limits: Mapping[str, int] | None = None

    def _contract(self, phase: str) -> TimingWorkContract:
        if phase not in self.contracts:
            raise ValueError("P05A diagnostic phase is not admitted")
        return self.contracts[phase]


def _worker_monitor(
    repo: Path,
    run_id: str,
    config: Mapping[str, Any],
    ticket: Mapping[str, Any] | None,
    read_only: bool,
) -> Path | None:
    """Require live supervision before constructing even the diagnostic graph."""
    if not is_monitored(config):
        if run_id == SPATIAL_ID:
            raise RunAdmissionError(
                "P05A spatial worker needs a live supervisor ticket"
            )
        if ticket and ("resource_mode" in ticket or "progress_path" in ticket):
            raise RunAdmissionError("P05A unexpected monitored worker ticket")
        return None
    caps = monitored_timing_caps(run_id)
    if (
        run_id not in (V6_ID, SPATIAL_ID)
        or config["resource_mode"] != mode_for(run_id)
        or ticket is None
        or ticket.get("resource_mode") != config["resource_mode"]
        or ticket.get("run_id") != run_id
        or ticket.get("role") != ("readback" if read_only else "phase")
        or ticket.get("parent_pid") != os.getppid()
        or ticket.get("source_revision") != ticket.get("verifier_revision")
        or not isinstance(ticket.get("progress_path"), str)
        or type(ticket.get("worker_cpu_seconds")) is not int
        or ticket.get("worker_cpu_seconds")
        != (caps.verify if read_only else caps.generation).worker_cpu_seconds
        or ticket.get("capture_bytes")
        != config["transport"]["max_captured_output_including_header_bytes"]
        or not sys.flags.isolated
        or not sys.dont_write_bytecode
    ):
        raise RunAdmissionError("P05A monitored worker needs a live supervisor ticket")
    path = Path(ticket["progress_path"])
    if (
        not path.is_absolute()
        or path.name != "worker_progress.json"
        or path.resolve().is_relative_to(repo)
    ):
        raise RunAdmissionError("P05A monitored worker requires external progress")
    from .p05a_bounded_timing import bind_progress, progress

    bind_progress(path, run_id)
    progress(stage="graph_setup", worker_pid=os.getpid())
    return path


def load_admitted_diagnostic_scope(
    repo: Path,
    run_id: str,
    *,
    read_only: bool = False,
    _worker_ticket: Mapping[str, Any] | None = None,
) -> AdmittedDiagnosticScope:
    """Resolve committed inputs for a worker or separately authorized reader."""
    from inequality_mechanisms.audits.planar_p05a import (
        P05A_SOFTWARE_QUALIFICATION_ID,
        _work_contract,
        load_p05a_diagnostic_admission,
    )

    repo = repo.resolve(strict=True)
    admission, config = load_p05a_diagnostic_admission(
        repo, run_id, read_only=read_only
    )
    if is_monitored(config) and run_id != SPATIAL_ID:
        raise RunAdmissionError("Historical P05A numerical scopes are closed")
    monitor_path = _worker_monitor(repo, run_id, config, _worker_ticket, read_only)
    reduced = run_id == P05A_SOFTWARE_QUALIFICATION_ID
    expected_shape = _SMALL if reduced else DIAGNOSTIC_SHAPES.get(run_id)
    if (
        admission.status != "admitted"
        or admission.run_id != run_id
        or expected_shape is None
        or canonical_bytes(config.get("settings")) != canonical_bytes(expected_shape)
        or tuple(config.get(k) for k in ("case_id", "bank_id", "task_id")) != _TASK
        or {key for key, _ in admission.expected_shards}
        != {f"{phase}/{family}" for phase in _PHASES for family in _FAMILIES}
    ):
        raise ValueError("P05A diagnostic admission differs from its exact task")
    protocol = _reduced_protocol(repo) if reduced else load_p05a_protocol(repo)
    settings = RefinementSetting(*expected_shape)
    model = nominal_loss_model(protocol.config)
    work_records = config["timing_work"]
    if not isinstance(work_records, Mapping) or set(work_records) != set(_PHASES):
        raise ValueError("P05A needs each admitted diagnostic work phase")
    contracts = {phase: _work_contract(work_records[phase]) for phase in _PHASES}
    generation = contracts["generation"]
    for phase, work in contracts.items():
        work.check_input(*_TASK, *expected_shape)
        work.check_model(model)
        if (
            work.phase != phase
            or work.run_id != run_id
            or work.graph_sha256 != generation.graph_sha256
            or work.source_revision != generation.source_revision
            or work.execution_sha256 != generation.execution_sha256
        ):
            raise ValueError("P05A diagnostic phase work identities differ")

    graph = ExpectedGraphCache(repo, protocol)(
        AttemptKey(*_TASK, "fourbar", "historical_b", "timed_loss"), settings
    )
    if graph.identity["sha256"] != generation.graph_sha256:
        raise ValueError("P05A admitted diagnostic graph identity changed")
    nodes, edges = len(graph.arrays["q"]), len(graph.arrays["directed_edges"])
    dimensions = (
        VerifiedGraphDimensions(generation.graph_sha256, nodes, edges)
        if reduced
        else verified_historical_dimensions(repo, run_id)
    )
    verify_runtime_dimensions(dimensions, nodes=nodes, directed_edges=edges)
    historical_edges = int(graph.arrays["b_edges"].sum())
    if monitor_path is not None and budget(repo, run_id)["expected_graph_counts"] != {
        "nodes": nodes,
        "directed_edges": edges,
        "historical_b_directed_edges": historical_edges,
    }:
        raise ValueError("P05A monitored graph counts changed")
    return AdmittedDiagnosticScope(
        repo,
        admission,
        protocol,
        MappingProxyType(contracts),
        dimensions,
        historical_edges,
        read_only,
        monitor_path,
        config.get("reader_proof_work_across_both_phases"),
    )


def _tagged(work: TimingWorkContract, emit: Emit) -> Emit:
    def report(event: dict[str, Any]) -> None:
        emit(event | {"diagnostic_phase": work.phase, "contract_sha256": work.digest})

    return report


def _validate(
    repo: Path,
    protocol: PlanarProtocol,
    w: TimingWorkContract,
    observation: Mapping[str, Any],
    report: Emit,
) -> None:
    if observation["measured_graph"]["sha256"] != w.graph_sha256:
        raise ValueError("P05A diagnostic graph identity mismatch")
    _check_roster(protocol, observation)
    timing = w.new_verifier(
        on_proof=lambda g, k, h, p: report(timing_proof_event(g, k, h, p))
    )
    validations = bind_batch_attempts(
        CalibrationBatch(w.task[0], *w.shape, True, True),
        (observation,),
        frozen_input_digests(protocol, contract_sha256=w.digest),
        protocol=protocol,
        resolve_graph=ExpectedGraphCache(repo, protocol),
        timing=timing,
    )
    seen = 0
    try:
        for item in validations:
            if item.status.startswith("budget_exhausted"):
                report(
                    {
                        "event": "p05a_incomplete",
                        "reason": "producer_budget",
                        "key": asdict(item.key),
                        "unverified_rows": 30 - seen,
                    }
                )
                raise DiagnosticIncomplete("P05A producer work limit")
            seen += 1
    except TimingVerificationIncomplete as exc:
        report(
            {
                "event": "p05a_incomplete",
                "reason": exc.proof.reason,
                "incumbent": exc.incumbent,
                "key": asdict(exc.key),
                "unverified_rows": 30 - seen,
            }
        )
        raise
    if seen != 30:
        raise ValueError("P05A diagnostic is incomplete")


def _check_roster(protocol: PlanarProtocol, observation: Mapping[str, Any]) -> None:
    matrix = protocol.config["matrix"]
    for family, options in _FAMILIES.items():
        primary = family == "primary"
        expected = {
            (a, d, o)
            for a in matrix["arm_ids"]
            for d in matrix["domain_ids"]
            for o in options
        }
        rows = observation["route_results" if primary else "timed_results"]
        actual = [
            (r["arm_id"], r["domain"], r["objective" if primary else "policy"])
            for r in rows
        ]
        if (
            len(actual) != (18 if primary else 12)
            or len(set(actual)) != len(actual)
            or set(actual) != expected
        ):
            raise ValueError(f"P05A {family} diagnostic roster differs")


def _header(work: TimingWorkContract, family: str) -> dict[str, Any]:
    return {
        "schema_version": _SCHEMA,
        "phase": work.phase,
        "family": family,
        "contract_sha256": work.digest,
        "run_id": work.run_id,
    }


def run_diagnostic(
    repo: Path, protocol: PlanarProtocol, contract: TimingWorkContract, *, emit: Emit
) -> dict[str, bytes]:
    """Build and verify two stable science shards under one task allowance."""
    protocol, dimensions, _ = _scope(repo, protocol, contract)
    return _run_task(repo, protocol, contract, dimensions, emit=emit)


def run_admitted_diagnostic(
    scope: AdmittedDiagnosticScope, phase: str, *, emit: Emit
) -> tuple[dict[str, bytes], str]:
    """Execute one phase and return produced shards plus verified science identity."""
    if scope.read_only:
        raise ValueError("P05A a read-only scope cannot start a diagnostic worker")
    contract = scope._contract(phase)
    events: list[dict[str, Any]] = []

    def collect(event: dict[str, Any]) -> None:
        events.append(json.loads(canonical_bytes(event)))
        emit(event)

    shards = _run_task(
        scope.repo, scope.protocol, contract, scope.dimensions, emit=collect
    )
    obs = _decode_science(scope.protocol, contract, shards)
    _verify_work(contract, obs, events, scope.dimensions, scope.historical_edges)
    return shards, digest_operands(obs)


def _run_task(
    repo: Path,
    protocol: PlanarProtocol,
    contract: TimingWorkContract,
    dimensions: VerifiedGraphDimensions,
    *,
    emit: Emit,
) -> dict[str, bytes]:
    """Run the shared numerical kernel after the caller has authorized its scope."""
    report = _tagged(contract, emit)
    grid, samples, ticks = contract.shape
    obs = run_calibration_probe(
        repo,
        protocol,
        *contract.task,
        grid_n=grid,
        edge_n=samples,
        ticks=ticks,
        emit=report,
        work=contract,
        dimensions=dimensions,
    )
    _validate(repo, protocol, contract, obs, report)
    return {
        f"{contract.phase}/{family}": canonical_bytes(
            _header(contract, family)
            | {
                "graph": obs["measured_graph"],
                "task": obs["task"],
                "rows": obs[
                    "route_results" if family == "primary" else "timed_results"
                ],
            }
        )
        for family in _FAMILIES
    }


def _count(record: Mapping[str, Any], field: str) -> int:
    value = record.get(field)
    if type(value) is not int or value < 0:
        raise ValueError(f"P05A invalid measured work {field}")
    return int(value)


_STRUCTURAL = ("structurally_disconnected", "structural_tick_shortage")
_SLOT_PHASES = {
    "timing_topology",
    "timing_label_allocation",
    "timing_pass_completed",
    "timing_pass_censored",
    "timing_duration_work_exhausted",
    "timing_reconstruction",
    "timing_terminal",
    "timing_witness_replay",
}
_PRODUCER_COUNTERS = (
    "edge_scans_cumulative",
    "duration_scans_cumulative",
    "duration_cache_evictions_cumulative",
    "hold_relaxations_cumulative",
    "duration_cells_visited_cumulative",
    "duration_cells_requested_cumulative",
    "duration_cells_evaluated_cumulative",
    "duration_cells_inflight",
    "duration_cache_hits_cumulative",
    "duration_cells_denied_cumulative",
    "cache_peak_bytes",
    "attempted_relaxations_cumulative",
    "relaxations_denied_cumulative",
    "traceback_moves_compared_cumulative",
    "traceback_waits_compared_cumulative",
)


def _producer_counters(details: Mapping[str, Any], mode: str) -> dict[str, int]:
    work = {key: _count(details, key) for key in _PRODUCER_COUNTERS}
    relaxations = work["attempted_relaxations_cumulative"]
    holds = work["hold_relaxations_cumulative"]
    requested = work["duration_cells_requested_cumulative"]
    if (
        holds > relaxations
        or (mode == "no_waits" and holds)
        or requested != work["duration_cells_visited_cumulative"]
        or requested
        != work["duration_cells_evaluated_cumulative"]
        + work["duration_cache_hits_cumulative"]
        or requested < relaxations - holds + work["traceback_moves_compared_cumulative"]
        or work["duration_cells_inflight"]
        or work["duration_cells_denied_cumulative"]
        or work["relaxations_denied_cumulative"]
    ):
        raise ValueError("P05A diagnostic producer work has inconsistent counters")
    return work


def _check_completed_work(
    row: Mapping[str, Any],
    counters: Sequence[Mapping[str, int]],
    *,
    edges: int,
    hops: int,
    cache_bytes: int,
) -> None:
    """Check necessary work of each completed producer branch."""
    scans = "edge_scans_cumulative"
    durations = "duration_scans_cumulative"
    requested = "duration_cells_requested_cumulative"
    evaluated = "duration_cells_evaluated_cumulative"
    hits = "duration_cache_hits_cumulative"
    peak = "cache_peak_bytes"
    moves_compared = "traceback_moves_compared_cumulative"
    waits_compared = "traceback_waits_compared_cumulative"
    relaxations = "attempted_relaxations_cumulative"
    holds = "hold_relaxations_cumulative"
    certified, reconstruction = counters[:2]
    optimistic = counters[2] if len(counters) == 4 else None
    steps = row["steps"]
    moves = sum(step["edge_index"] is not None for step in steps)
    waits = len(steps) - moves
    state_scans = edges * row["ticks"]
    max_duration_scans = state_scans * (row["ticks"] + 1) // 2

    if (
        any(
            work[peak] > attainable_cache_bytes(cache_bytes, work[evaluated])
            or (work[hits] > 0 and not work[peak])
            for work in counters
        )
        or (certified[requested] and not certified[evaluated])
        or certified[scans] != state_scans
        or not certified[requested] <= certified[durations] <= max_duration_scans
        or certified[moves_compared]
        or certified[waits_compared]
        or certified[holds] < waits
        or certified[relaxations] - certified[holds] < moves
    ):
        raise ValueError("P05A impossible producer certified pass counters")

    if (
        reconstruction[scans] != certified[scans]
        or reconstruction[durations] != certified[durations]
        or reconstruction[requested] - certified[requested]
        != reconstruction[moves_compared]
        or reconstruction[moves_compared] < moves
        or reconstruction[waits_compared] != len(steps)
        or (not steps and reconstruction[moves_compared])
    ):
        raise ValueError("P05A impossible producer traceback counters")

    if optimistic is not None:
        if (
            optimistic[scans] - reconstruction[scans] != state_scans
            or not optimistic[requested] - reconstruction[requested]
            <= optimistic[durations] - reconstruction[durations]
            <= max_duration_scans
            or optimistic[moves_compared] != reconstruction[moves_compared]
            or optimistic[waits_compared] != reconstruction[waits_compared]
            or (
                row["optimistic_loss"] is not None
                and optimistic[relaxations]
                - reconstruction[relaxations]
                - (optimistic[holds] - reconstruction[holds])
                < hops
            )
        ):
            raise ValueError("P05A impossible producer optimistic pass counters")
    elif (
        row["optimistic_loss"] is not None
        and certified[relaxations] - certified[holds] < hops
    ):
        raise ValueError("P05A producer work cannot reach its finite optimum")


def _check_producer_slot(
    row: Mapping[str, Any],
    stream: Sequence[Mapping[str, Any]],
    *,
    nodes: int,
    edges: int,
    cache_bytes: int,
) -> None:
    reach = row["reachability"]
    structural = reach["reason"] in _STRUCTURAL
    phases = [event.get("phase") for event in stream]
    expected = ["timing_topology"]
    if not structural:
        expected.extend(
            [
                "timing_label_allocation",
                "timing_pass_completed",
                "timing_reconstruction",
            ]
        )
        if phases[4:5] == ["timing_pass_completed"]:
            expected.append("timing_pass_completed")
    expected.extend(["timing_terminal", "timing_witness_replay"])
    if phases != expected:
        raise ValueError("P05A missing or unordered diagnostic producer pass receipts")
    topology = stream[0]["details"]
    if canonical_bytes(row["declared_one_pass_work"]) != canonical_bytes(
        asdict(
            timed_work_cardinality(
                nodes, edges, row["ticks"], allow_wait=row["policy"] == "with_waits"
            )
        )
    ):
        raise ValueError("P05A declared producer work differs from the verified graph")
    for field, measured in (
        ("node_count", nodes),
        ("directed_edges", edges),
        ("horizon_ticks", row["ticks"]),
        ("structurally_eligible_edges", reach["structurally_eligible_edges"]),
    ):
        if _count(topology, field) != measured:
            raise ValueError("P05A producer topology differs from verified science")
    hops = topology["minimum_hops"]
    if (
        (hops is not None and type(hops) is not int)
        or hops != reach["optimistic_minimum_hops"]
        or topology["structural_tick_shortage"]
        is not (reach["reason"] == "structural_tick_shortage")
    ):
        raise ValueError("P05A producer topology differs from verified science")

    terminal = stream[-2]["details"]
    if structural:
        if (
            any(_producer_counters(terminal, row["policy"]).values())
            or terminal["phase"] != "preflight"
            or terminal["reason"] != reach["reason"]
        ):
            raise ValueError("P05A structural stop reports search work")
    else:
        allocation = stream[1]["details"]
        if (
            canonical_bytes(allocation["label_shape"])
            != canonical_bytes([row["ticks"] + 1, topology["node_count"]])
            or _count(allocation, "passes_live") != 1
        ):
            raise ValueError("P05A producer label allocation differs")
        certified, reconstruction = stream[2]["details"], stream[3]["details"]
        last = stream[-3]["details"]
        if (
            certified["phase"] != "certified"
            or (len(stream) == 7 and last["phase"] != "optimistic")
            or ((row["status"] == "unresolved") and len(stream) != 7)
            or terminal["phase"]
            != ("optimistic" if len(stream) == 7 else "reconstruction")
            or terminal["reason"] != "completed_search"
        ):
            raise ValueError("P05A producer pass disposition differs")
        counters = [
            _producer_counters(event["details"], row["policy"])
            for event in stream[2:-1]
        ]
        if (
            counters[-1] != counters[-2]
            or counters[0]["attempted_relaxations_cumulative"]
            != counters[1]["attempted_relaxations_cumulative"]
            or counters[0]["hold_relaxations_cumulative"]
            != counters[1]["hold_relaxations_cumulative"]
            or any(
                a[key] > b[key]
                for a, b in zip(counters, counters[1:])
                for key in _PRODUCER_COUNTERS
            )
            or _count(reconstruction, "steps") != len(row["steps"])
        ):
            raise ValueError("P05A producer terminal counters differ from pass work")
        relaxations = "attempted_relaxations_cumulative"
        passes = [(certified, counters[0][relaxations])]
        if len(counters) == 4:
            passes.append((last, counters[2][relaxations] - counters[1][relaxations]))
        # Each pass begins with only the start label. A move or wait can
        # make at most one additional (vertex, tick) state reachable.
        state_capacity = nodes * (row["ticks"] + 1)
        if any(
            not 1
            <= _count(receipt, "reachable_states")
            <= min(state_capacity, 1 + work)
            for receipt, work in passes
        ):
            raise ValueError("P05A impossible producer reachable-state counters")
        if hops is None:
            raise ValueError("P05A completed search lacks a structural hop count")
        _check_completed_work(
            row, counters, edges=edges, hops=hops, cache_bytes=cache_bytes
        )
    replay = stream[-1]
    waits = sum(step["edge_index"] is None for step in row["steps"])
    moves = len(row["steps"]) - waits
    if replay["completed"] is not True or any(
        _count(replay, f"{kind}_cells_{field}") != count
        for kind, count in (("move", moves), ("wait", waits))
        for field in ("attempted", "evaluated")
    ):
        raise ValueError("P05A producer witness replay work differs")


def _check_events(
    w: TimingWorkContract,
    timed: list[dict[str, Any]],
    events: Sequence[Mapping[str, Any]],
    *,
    dimensions: VerifiedGraphDimensions,
    historical_edges: int,
) -> None:
    """Reconcile authenticated attempt events, including each independent proof."""
    remaining = {(r["arm_id"], r["domain"], r["policy"]): r for r in timed}
    required = {
        (a, d, "timed_loss" if mode == "with_waits" else "timed_loss_no_wait")
        for (a, d, mode), r in remaining.items()
        if r["reachability"]["reason"]
        not in ("structurally_disconnected", "structural_tick_shortage")
    }
    streams: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(list)
    digest = w.digest
    for e in events:
        if e.get("contract_sha256") != digest or e.get("diagnostic_phase") != w.phase:
            raise ValueError("P05A foreign metering event")
        if e.get("event") == "p05a_incomplete":
            raise DiagnosticIncomplete("P05A incomplete verification event")
        if e.get("event") == "p05a_timing_proof":
            key = AttemptKey(**e["key"])
            slot = key.arm_id, key.domain_id, key.objective
            if (
                slot not in required
                or (key.case_id, key.bank_id, key.task_id) != w.task
                or e.get("graph_sha256") != w.graph_sha256
                or e.get("complete") is not True
                or e.get("reused") is not False
                or _count(e, "horizon") != w.shape[2]
                or _count(e, "evaluated_cells") > w.verifier.max_transition_cells
                or _count(e, "attempted_relaxations") > w.verifier.max_relaxations
            ):
                raise ValueError("P05A incomplete or mismatched proof receipt")
            required.remove(slot)
        if e.get("event") == "streaming_loss_phase" and e.get("phase") in _SLOT_PHASES:
            key_slot = e["arm_id"], e["domain"], e["policy"]
            streams[key_slot].append(e)
        if (
            e.get("event") == "streaming_loss_phase"
            and e.get("phase") == "timing_terminal"
        ):
            matching = remaining.pop((e["arm_id"], e["domain"], e["policy"]), None)
            details = e["details"]
            performed = _count(details, "attempted_relaxations_cumulative")
            evaluated = _count(details, "duration_cells_evaluated_cumulative")
            if (
                matching is None
                or matching["status"] != details["status"]
                or matching["attempted_relaxations"] != performed
                or performed > (w.producer.max_relaxations or 0)
                or evaluated > (w.producer.max_duration_cells or 0)
                or _count(details, "duration_cells_requested_cumulative")
                != evaluated + _count(details, "duration_cache_hits_cumulative")
                or _count(details, "duration_cells_denied_cumulative") != 0
                or _count(details, "relaxations_denied_cumulative") != 0
            ):
                raise ValueError("P05A diagnostic differs from producer work receipt")
    for row in timed:
        _check_producer_slot(
            row,
            streams.pop((row["arm_id"], row["domain"], row["policy"]), ()),
            cache_bytes=w.producer.cache_bytes,
            nodes=dimensions.nodes,
            edges=(
                historical_edges
                if row["domain"] == "historical_b"
                else dimensions.directed_edges
            ),
        )
    if remaining or required or streams:
        raise ValueError("P05A missing producer or proof receipts")


def verify_diagnostic(
    repo: Path,
    protocol: PlanarProtocol,
    contract: TimingWorkContract,
    shards: Mapping[str, bytes],
    *,
    events: Sequence[Mapping[str, Any]],
    emit: Emit,
) -> str:
    """Return the phase-neutral science digest after independent readback.

    Supply authenticated shards and the supervisor's events for their publishing
    attempt. Use a distinct verifier and cache for every replay or retry.
    """
    protocol, dimensions, historical_edges = _scope(repo, protocol, contract)
    return _verify_task(
        repo,
        protocol,
        contract,
        shards,
        dimensions,
        historical_edges,
        events=events,
        emit=emit,
    )


def verify_admitted_diagnostic(
    scope: AdmittedDiagnosticScope,
    phase: str,
    shards: Mapping[str, bytes],
    *,
    events: Sequence[Mapping[str, Any]],
    emit: Emit,
) -> str:
    """Independently verify sealed science with the trusted publishing phase."""
    if not scope.read_only:
        raise ValueError(
            "P05A sealed verification requires a read-only diagnostic scope"
        )
    return _verify_task(
        scope.repo,
        scope.protocol,
        scope._contract(phase),
        shards,
        scope.dimensions,
        scope.historical_edges,
        events=events,
        emit=emit,
    )


def _decode_science(
    protocol: PlanarProtocol,
    contract: TimingWorkContract,
    shards: Mapping[str, bytes],
) -> dict[str, Any]:
    if set(shards) != {f"{contract.phase}/{k}" for k in _FAMILIES}:
        raise ValueError("P05A diagnostic phase roster differs")
    grid, samples, ticks = contract.shape
    task = frozen_task_operands(
        protocol, AttemptKey(*contract.task, "fourbar", "historical_b", "loss")
    )
    obs: dict[str, Any] = {
        "case_id": contract.task[0],
        "bank_id": contract.task[1],
        "task_id": contract.task[2],
        "status": "completed",
        "schema_version": P05A_OBSERVATION_SCHEMA,
        "task": task,
        "resolution": {"grid_n": grid, "edge_n_samples": samples, "timed_ticks": ticks},
    }
    for family in _FAMILIES:
        raw = shards[f"{contract.phase}/{family}"]
        item = json.loads(raw)
        if (
            not isinstance(item, dict)
            or canonical_bytes(item) != raw
            or not isinstance(item.get("rows"), list)
            or canonical_bytes({k: v for k, v in item.items() if k != "rows"})
            != canonical_bytes(
                _header(contract, family) | {"task": task, "graph": item.get("graph")}
            )
            or not isinstance(item.get("graph"), dict)
            or item["graph"].get("sha256") != contract.graph_sha256
            or item["graph"] != obs.get("measured_graph", item["graph"])
        ):
            raise ValueError("P05A diagnostic shard header differs")
        obs["measured_graph"] = item["graph"]
        obs["route_results" if family == "primary" else "timed_results"] = item["rows"]
    return obs


def _verify_work(
    contract: TimingWorkContract,
    obs: Mapping[str, Any],
    events: Sequence[Mapping[str, Any]],
    dimensions: VerifiedGraphDimensions,
    historical_edges: int,
) -> None:
    try:
        _check_events(
            contract,
            obs["timed_results"],
            events,
            dimensions=dimensions,
            historical_edges=historical_edges,
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("P05A malformed diagnostic work receipt") from exc


def _verify_task(
    repo: Path,
    protocol: PlanarProtocol,
    contract: TimingWorkContract,
    shards: Mapping[str, bytes],
    dimensions: VerifiedGraphDimensions,
    historical_edges: int,
    *,
    events: Sequence[Mapping[str, Any]],
    emit: Emit,
) -> str:
    """Verify the shared science bytes after the caller resolves trusted scope."""
    obs = _decode_science(protocol, contract, shards)
    fresh: list[dict[str, Any]] = []

    def collect(event: dict[str, Any]) -> None:
        fresh.append(dict(event))
        emit(event)

    _validate(repo, protocol, contract, obs, _tagged(contract, collect))
    _verify_work(contract, obs, events, dimensions, historical_edges)

    def stable_proofs(records: Sequence[Mapping[str, Any]]) -> list[bytes]:
        # Independent executions may use different wall/CPU time and RSS.
        volatile = {"cpu_seconds", "setup_cpu_seconds", "worker_peak_rss_bytes"}
        return sorted(
            canonical_bytes({k: v for k, v in event.items() if k not in volatile})
            for event in records
            if event.get("event") == "p05a_timing_proof"
        )

    if stable_proofs(events) != stable_proofs(fresh):
        raise ValueError("P05A proof counters differ from fresh verification")
    return digest_operands(obs)
