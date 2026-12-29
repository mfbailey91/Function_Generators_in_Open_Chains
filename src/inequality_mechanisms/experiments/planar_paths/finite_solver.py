"""Family- and setting-bound solver adapters for finite planar closeout.

The caller owns launch authority, process supervision and sealed publication.
Here each writer and each read of a writer reconstructs a new graph cache.
Only derived physical records cross the writer/reader boundary. Meter events
and per-phase contracts remain outside that byte-identical scientific content.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory import VerifiedGraphDimensions

from .acceptance import Attempt, AttemptKey, RefinementSetting, frozen_input_digests
from .calibration_batches import execution_for_row
from .calibration_probe import finite_coverage, iter_calibration_case
from .finite_roster import (
    ARMS,
    B_TASK,
    DESIGN_SHA256,
    DOMAINS,
    BatchSpec,
    batch_plan,
    scoped_tasks,
)
from .loss_study import StreamedTiming, nominal_loss_model
from .p05a_diagnostic import _check_events
from .p05a_graph import ExpectedGraph, ExpectedGraphCache
from .p05a_operands import (
    P05A_OBSERVATION_SCHEMA,
    canonical_bytes,
    check_timing_pairs,
    digest_operands,
    frozen_task_operands,
    validate_execution_operand,
)
from .p05a_protocol import load_p05a_protocol
from .p05a_timing_proof import (
    TimingProof,
    TimingVerificationLimits,
    timing_proof_event,
)
from .p05a_work import TimingWorkContract
from .protocol import PlanarProtocol
from .study_run import Emit

__all__ = ["batch_plan", "iter_batches", "timing_contracts", "verify_batch"]

Json = dict[str, Any]
_PHASES = ("generation", "independent_replay")
_POLICIES = {"with_waits": "timed_loss", "no_waits": "timed_loss_no_wait"}
_PRIMARY = ("travel", "load", "loss")
_MODEL = "4de56f36776ad7b5d1ec5fee778986bfc2f05454e4995d0a04bcf7d5aad221b3"
_DEADLINE = 9.293210426824375
_V6 = VerifiedGraphDimensions(
    "30ff646d0c932f4652d18704bcc7a1e9b3f5b473ccc46de60096c7ca724f7d4c",
    22_203,
    159_456,
)
_SMALL = VerifiedGraphDimensions(
    "9bf123fb7a7a4e954aa1d78c05729f69b25aca80c565ce601c10af33c407c8a1",
    123,
    792,
)


def _binding(
    repo: Path, fixture: bool, revision: str | None, execution: str | None
) -> tuple[str, str]:
    if fixture:
        if revision is None:
            revision = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], text=True, cwd=repo
            ).strip()
        if execution is None:
            execution = digest_operands({"fixture": True, "revision": revision})
    if (
        not isinstance(revision, str)
        or not re.fullmatch("[0-9a-f]{40}", revision)
        or not isinstance(execution, str)
        or not re.fullmatch("[0-9a-f]{64}", execution)
    ):
        raise ValueError("finite execution requires source and deployment pins")
    return revision, execution


def _work(
    phase: str, spec: BatchSpec, fixture: bool, identity: tuple[str, str]
) -> TimingWorkContract:
    grid, edges, ticks, _ = spec
    if ticks is None or spec not in batch_plan("B", fixture=fixture):
        raise ValueError("timing contract requires one selected B setting")
    dimensions = _SMALL if fixture else _V6
    n, e = dimensions.nodes, dimensions.directed_edges
    triangle = ticks * (ticks + 1) // 2
    # Use the whole graph for both domains. Search allows two passes and
    # traceback. Proof includes the padded final tile, two passes and holds.
    production = (2 * e + min(e, n - 1)) * triangle
    relaxation = 2 * (e * triangle + n * ticks)
    tail = e % 64
    padded = 0
    for count, width in ((e - tail, 64), (tail, tail)):
        if count:
            stride = 2048 // width
            padded += count * sum(
                min(ticks, stride * ((a + stride - 1) // stride))
                for a in range(1, ticks + 1)
            )
    proof = 2 * padded + n
    return TimingWorkContract(
        run_id="fixture_b_01" if fixture else "p05b_timed_01",
        phase=phase,
        source_revision=identity[0],
        graph_sha256=dimensions.source_sha256,
        task=B_TASK,
        shape=(grid, edges, ticks),
        model_sha256=_MODEL,
        execution_sha256=identity[1],
        producer=StreamedTiming(
            max_duration_cells=production, max_relaxations=relaxation
        ),
        verifier=TimingVerificationLimits(
            max_transition_cells=proof, max_relaxations=relaxation
        ),
        max_attempts=1,
        max_attempt_cells=12 * (production + proof),
        max_attempt_relaxations=24 * relaxation,
        max_total_cells=12 * (production + proof),
        max_total_relaxations=24 * relaxation,
    )


def timing_contracts(
    repo: Path,
    *,
    fixture: bool = False,
    source_revision: str | None = None,
    execution_sha256: str | None = None,
) -> Json:
    """Plan the four non-interchangeable B envelopes without building a graph."""
    identity = _binding(repo, fixture, source_revision, execution_sha256)
    return {
        phase: {
            str(spec[2]): asdict(_work(phase, spec, fixture, identity))
            for spec in batch_plan("B", fixture=fixture)
        }
        for phase in _PHASES
    }


def _header(study: str, spec: BatchSpec) -> Json:
    grid, edge, ticks, case = spec
    return dict(
        study=study, grid_n=grid, edge_samples=edge, timed_ticks=ticks, case_id=case
    )


def _frozen_task(protocol: PlanarProtocol, key: AttemptKey) -> Json:
    # The core operand contract covers Q and direction. X endpoints also
    # belong to the science packet, so authenticate them against the bank.
    task = frozen_task_operands(protocol, key)
    row = next(
        r
        for bank in protocol.task_bank["banks"]
        if bank["bank_id"] == key.bank_id
        for r in bank["tasks"]
        if r["task_id"] == key.task_id
    )
    return {**task, "x_start": row["x_start"], "x_goal": row["x_goal"]}


def _record(
    raw: Mapping[str, Any],
    study: str,
    spec: BatchSpec,
) -> Json:
    grid, edge, ticks, case = spec
    meta = {
        "schema_version": P05A_OBSERVATION_SCHEMA,
        "case_id": case,
        "status": "completed",
        "scope": f"finite_{study}",
        "primary_applicable": study == "R",
        "timing_applicable": study == "B",
        "resolution": dict(grid_n=grid, edge_n_samples=edge, timed_ticks=ticks),
        "arms": list(ARMS),
        "domains": list(DOMAINS),
        "coverage": finite_coverage(study),
    }
    if canonical_bytes({k: raw.get(k) for k in meta}) != canonical_bytes(meta):
        raise ValueError("finite solver produced a foreign observation")
    return {
        name: raw[name]
        for name in (
            *meta,
            "bank_id",
            "task_id",
            "task",
            "measured_graph",
            "route_results",
            "timed_results",
        )
    }


def _rows(obs: Json, study: str, spec: BatchSpec) -> list[tuple[AttemptKey, Json]]:
    grid, edge, ticks, case = spec
    timed = study == "B"
    bank, task = obs["bank_id"], obs["task_id"]
    rows = obs["timed_results" if timed else "route_results"]
    if (
        obs["case_id"] != case
        or not isinstance(rows, list)
        or obs["route_results" if timed else "timed_results"] != []
    ):
        raise ValueError("unexpected work family or case in finite observation")
    expected = {
        AttemptKey(case, bank, task, arm, domain, objective)
        for arm in ARMS
        for domain in DOMAINS
        for objective in (_POLICIES.values() if timed else _PRIMARY)
    }
    keyed = []
    for row in rows:
        if timed:
            if (
                ticks is None
                or row.get("ticks") != ticks
                or row.get("tick_duration") != _DEADLINE / ticks
                or row.get("duration") != _DEADLINE
                or "objective" in row
                or row.get("policy") not in _POLICIES
            ):
                raise ValueError("finite timing clock, policy or deadline differs")
            objective = _POLICIES[row["policy"]]
        else:
            if "policy" in row or "ticks" in row:
                raise ValueError("timing in primary-only batch")
            objective = row["objective"]
        key = AttemptKey(case, bank, task, row["arm_id"], row["domain"], objective)
        if key not in expected:
            raise ValueError("duplicate or unplanned finite objective")
        expected.remove(key)
        keyed.append((key, row))
    if expected:
        raise ValueError("missing finite objective")
    if timed and not check_timing_pairs(
        (
            (
                case,
                bank,
                task,
                grid,
                edge,
                ticks,
                obs["measured_graph"]["sha256"],
                k.arm_id,
                k.domain_id,
            ),
            r,
        )
        for k, r in keyed
    ):
        raise ValueError("missing wait policy")
    return keyed


def _check_task(
    protocol: PlanarProtocol,
    resolve: ExpectedGraphCache,
    inputs: dict[AttemptKey, str],
    obs: Json,
    study: str,
    spec: BatchSpec,
    work: TimingWorkContract | None,
    emit: Emit,
) -> tuple[list[Json], ExpectedGraph]:
    pairs = _rows(obs, study, spec)
    first = pairs[0][0]
    if canonical_bytes(obs["task"]) != canonical_bytes(_frozen_task(protocol, first)):
        raise ValueError("finite task endpoints or direction differ from bank")
    setting = RefinementSetting(*spec[:3])
    graph = resolve(first, setting)
    graph.check_identity(obs["measured_graph"])
    proofs: set[AttemptKey] = set()

    def proved(g: ExpectedGraph, key: AttemptKey, h: int, proof: TimingProof) -> None:
        emit(timing_proof_event(g, key, h, proof))
        if (
            work is None
            or g is not graph
            or h != spec[2]
            or key in proofs
            or proof.reused
            or not proof.complete
            or proof.counters.passes_completed != 2
            or proof.counters.evaluated_cells > work.verifier.max_transition_cells
            or proof.counters.attempted_relaxations > work.verifier.max_relaxations
        ):
            raise ValueError("missing, reused or incomplete finite timing proof")
        proofs.add(key)

    timing = work.new_verifier(on_proof=proved) if work else None
    attempts = []
    for key, row in pairs:
        operand = execution_for_row(obs, row, key)
        measured = validate_execution_operand(
            protocol,
            Attempt(key, setting, inputs[key], "unresolved", None, None),
            operand,
            expected_graph=graph,
            timing=timing,
        )
        if measured.status.startswith("budget_exhausted"):
            raise ValueError("finite search work censored")
        attempts.append(asdict(measured))
    if work and proofs != {
        key
        for key, row in pairs
        if row["reachability"]["reason"]
        not in {"structural_tick_shortage", "structurally_disconnected"}
    }:
        raise ValueError("finite timing proof coverage differs")
    return attempts, graph


def _batch(
    repo: Path,
    protocol: PlanarProtocol,
    study: str,
    phase: str,
    spec: BatchSpec,
    identity: tuple[str, str],
    emit: Emit,
    fixture: bool,
    sealed: Json | None = None,
) -> Json:
    if phase not in _PHASES:
        raise ValueError("unknown finite writer phase")
    head = _header(study, spec)
    grid, edge, ticks, case = spec
    work = _work(phase, spec, fixture, identity) if study == "B" else None
    contract = work.digest if work else digest_operands((head, identity, phase))
    events: list[Json] = []
    context = dict(
        head,
        diagnostic_phase=phase,
        sealed_readback=sealed is not None,
        contract_sha256=contract,
    )
    if work:
        work.check_model(nominal_loss_model(protocol.config))
        context.update(bank_id=B_TASK[1], task_id=B_TASK[2])

    def report(event: Json) -> None:
        tagged = event | context
        emit(tagged)
        if work and sealed is None:
            events.append(tagged)

    capture = study == "R" and (fixture or (grid, edge) == (65, 32))
    pending = set(scoped_tasks(study, fixture))
    inputs = frozen_input_digests(
        protocol, include_timed=study == "B", contract_sha256=DESIGN_SHA256
    )
    resolve = ExpectedGraphCache(repo, protocol)
    observations: list[Json] = []
    controls: list[Json] = []
    stream: Iterator[Json]
    if sealed is None:
        stream = iter_calibration_case(
            repo,
            protocol,
            case,
            grid_n=grid,
            edge_n=edge,
            ticks=ticks,
            emit=report,
            include_timed=study == "B",
            include_primary=study == "R",
            finite_family=study,
            finite_fixture=fixture,
            work_contracts={B_TASK: work} if work else None,
        )
    else:
        stream = iter(sealed["observations"])
        if len(sealed["controls"]) != (len(pending) if capture else 0):
            raise ValueError("finite control inventory differs")
    for index, raw in enumerate(stream):
        obs = _record(raw, study, spec)
        task = obs["bank_id"], obs["task_id"]
        if task not in pending:
            raise ValueError("unexpected or duplicate finite task")
        pending.remove(task)
        report(dict(event="finite_validation", bank_id=task[0], task_id=task[1]))
        validated, graph = _check_task(
            protocol, resolve, inputs, obs, study, spec, work, report
        )
        obs["attempts"] = validated
        if sealed is not None and (
            set(raw) != set(obs)
            or canonical_bytes(raw["attempts"]) != canonical_bytes(validated)
        ):
            raise ValueError(
                "finite normalized attempts differ from fresh verification"
            )
        if capture:
            from .finite_controls import capture_controls, verify_controls

            direction = obs["task"]["direction"]
            if sealed is None:
                controls.append(
                    capture_controls(graph, obs["route_results"], direction=direction)
                )
            else:
                verify_controls(
                    sealed["controls"][index],
                    graph,
                    obs["route_results"],
                    direction=direction,
                )
        if work is not None and sealed is None:
            _check_events(
                work,
                obs["timed_results"],
                events,
                dimensions=_SMALL if fixture else _V6,
                historical_edges=int(graph.arrays["b_edges"].sum()),
            )
        observations.append(obs)
        del graph
    if pending:
        raise ValueError("finite observation omitted a task")
    return {**head, "observations": observations, "controls": controls}


def iter_batches(
    repo: Path,
    study: str,
    phase: str,
    emit: Emit,
    *,
    fixture: bool = False,
    source_revision: str | None = None,
    execution_sha256: str | None = None,
) -> Iterator[Json]:
    """Produce one full setting and case at a time with no cross-phase reuse."""
    identity = _binding(repo, fixture, source_revision, execution_sha256)
    protocol = load_p05a_protocol(repo)
    for spec in batch_plan(study, fixture=fixture):
        yield _batch(repo, protocol, study, phase, spec, identity, emit, fixture)


def verify_batch(
    repo: Path,
    study: str,
    phase: str,
    batch: Json,
    emit: Emit,
    *,
    fixture: bool = False,
    source_revision: str | None = None,
    execution_sha256: str | None = None,
) -> int:
    """Reconstruct independent numerical certificates, never resubmit a search."""
    identity = _binding(repo, fixture, source_revision, execution_sha256)
    (spec,) = [
        s
        for s in batch_plan(study, fixture=fixture)
        if canonical_bytes({k: batch.get(k) for k in _header(study, s)})
        == canonical_bytes(_header(study, s))
    ]
    if (
        set(batch) != {*_header(study, spec), "observations", "controls"}
        or type(batch["observations"]) is not list
        or type(batch["controls"]) is not list
    ):
        raise ValueError("unexpected finite batch schema")
    protocol = load_p05a_protocol(repo)
    _batch(repo, protocol, study, phase, spec, identity, emit, fixture, sealed=batch)
    return sum(len(obs["attempts"]) for obs in batch["observations"])
