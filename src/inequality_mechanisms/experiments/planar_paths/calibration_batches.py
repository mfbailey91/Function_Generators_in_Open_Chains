"""Frozen P05 case batches and objective admission into the refinement ledger."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    iter_calibration_case,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    Scope,
    build_resource_workload,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraphCache,
    ResolveExpectedGraph,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    P05A_OBSERVATION_SCHEMA,
    check_measured_clock,
    check_timing_pairs,
    execution_operand,
    validate_execution_operand,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import P05A_STUDY_ID
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerifier,
    timing_proof_event,
)
from inequality_mechanisms.experiments.planar_paths.p05a_work import TimingWorkContract
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.planar_paths.study_run import Emit


@dataclass(frozen=True, slots=True)
class CalibrationBatch:
    """Compatible work for one case and one physical solver setting."""

    case_id: str
    grid_n: int
    edge_samples: int
    ticks: int
    primary: bool
    timed: bool


def calibration_batches(
    config: Mapping[str, Any],
    *,
    scope: Scope,
    deterministic_setting: RefinementSetting | None = None,
) -> tuple[CalibrationBatch, ...]:
    """Schedule the common primary/timed anchor once under its full horizon."""
    work = build_resource_workload(
        config, scope=scope, deterministic_setting=deterministic_setting
    )
    anchor_ticks = config["numerics"]["calibration_reference"]["timed_ticks"]
    families: dict[tuple[str, int, int, int], set[bool]] = {}
    for item in work:
        level = item.key.setting
        key = (
            item.key.case_id,
            level.grid_n,
            level.edge_samples,
            level.timed_ticks or anchor_ticks,
        )
        families.setdefault(key, set()).add(item.attempts[0].timed)
    return tuple(
        CalibrationBatch(*key, primary=False in represented, timed=True in represented)
        for key, represented in sorted(families.items())
    )


class _BatchOptions(TypedDict, total=False):
    work_contracts: Mapping[tuple[str, str, str], TimingWorkContract]


def evaluate_batch(
    repo: Path,
    protocol: PlanarProtocol,
    batch: CalibrationBatch,
    *,
    scope: Scope,
    input_digests: Mapping[AttemptKey, str],
    emit: Emit,
    work_contracts: Mapping[tuple[str, str, str], TimingWorkContract] | None = None,
) -> Iterable[tuple[Mapping[str, Any], tuple[Attempt, ...]]]:
    """Stream complete per-task operands with their bound acceptance rows."""
    resolve_graph = ExpectedGraphCache(repo, protocol)
    timing = TimingVerifier(
        on_proof=lambda graph, key, horizon, proof: emit(
            timing_proof_event(graph, key, horizon, proof)
            | {"phase": "batch_validation"}
        )
    )
    options: _BatchOptions = {}
    if work_contracts is not None:
        options["work_contracts"] = work_contracts
    for observation in iter_calibration_case(
        repo,
        protocol,
        batch.case_id,
        grid_n=batch.grid_n,
        edge_n=batch.edge_samples,
        ticks=batch.ticks,
        include_timed=batch.timed,
        include_primary=batch.primary,
        scope=scope,
        emit=emit,
        **options,
    ):
        if work_contracts is not None and observation["timed_results"]:
            work = work_contracts[
                batch.case_id, observation["bank_id"], observation["task_id"]
            ]
            timing = work.new_verifier(
                on_proof=lambda graph, key, horizon, proof: emit(
                    timing_proof_event(graph, key, horizon, proof)
                    | {"phase": "batch_validation"}
                )
            )
        yield (
            observation,
            tuple(
                bind_batch_attempts(
                    batch,
                    (observation,),
                    input_digests,
                    protocol=protocol,
                    resolve_graph=resolve_graph,
                    timing=timing,
                )
            ),
        )


def bind_batch_attempts(
    batch: CalibrationBatch,
    observations: Iterable[Mapping[str, Any]],
    input_digests: Mapping[AttemptKey, str],
    *,
    protocol: PlanarProtocol | None = None,
    resolve_graph: ResolveExpectedGraph | None = None,
    timing: TimingVerifier | None = None,
) -> Iterable[Attempt]:
    """Bind actual route witnesses and keep uncertainty out of finite optima."""
    timing = timing or TimingVerifier()
    primary_setting = RefinementSetting(batch.grid_n, batch.edge_samples)
    timed_setting = RefinementSetting(batch.grid_n, batch.edge_samples, batch.ticks)
    expected_resolution = {
        "grid_n": batch.grid_n,
        "edge_n_samples": batch.edge_samples,
        "timed_ticks": batch.ticks,
    }
    for observation in observations:
        if (
            observation["case_id"] != batch.case_id
            or observation["resolution"] != expected_resolution
            or observation["status"] != "completed"
        ):
            raise ValueError("P05 task observation does not match its frozen batch")
        task_key = (batch.case_id, observation["bank_id"], observation["task_id"])
        if (not batch.primary and observation["route_results"]) or (
            not batch.timed and observation["timed_results"]
        ):
            raise ValueError("unplanned work was emitted by a frozen batch")
        current = observation.get("schema_version") == P05A_OBSERVATION_SCHEMA
        if (
            protocol is not None
            and protocol.config.get("study_id") == P05A_STUDY_ID
            and not current
        ):
            raise ValueError("P05A solver observation uses a legacy measurement schema")
        if current and (protocol is None or resolve_graph is None):
            raise ValueError(
                "P05A measured observation requires an independent expected graph"
            )
        if current and batch.timed:
            assert protocol is not None
            scope = protocol.config["p04_losses"]["timed_sensitivity"]["scope"]
            timing_scope = protocol.config["matrix"]["scopes"][scope]
            timed = task_key[2] in timing_scope["task_ids_by_bank"].get(task_key[1], ())
            matrix = protocol.config["matrix"]
            expected_pairs = (
                {
                    (arm, domain)
                    for arm in matrix["arm_ids"]
                    for domain in matrix["domain_ids"]
                }
                if timed
                else set()
            )
            timed_rows = observation["timed_results"]
            claims = [((row["arm_id"], row["domain"]), row) for row in timed_rows]
            if set(
                slot for slot, _ in claims
            ) != expected_pairs or not check_timing_pairs(claims):
                raise ValueError(
                    "P05A complete observation omitted a timing policy counterpart"
                )
        if batch.primary:
            for row in observation["route_results"]:
                objective = row["objective"]
                key = AttemptKey(*task_key, row["arm_id"], row["domain"], objective)
                status = row["status"]
                value = row["value"]
                feasible = _feasibility(status)
                if status == "unresolved_optimum" and value is not None:
                    status, feasible, value = "certified_incumbent", True, None
                ideal = (
                    objective == "load"
                    and row.get("capacity_status") == "unbounded_ideal_direction"
                    and feasible is True
                )
                attempt = Attempt(
                    key,
                    primary_setting,
                    input_digests[key],
                    status,
                    feasible,
                    value,
                    reason=row.get("reason")
                    or (row["status"] if status != row["status"] else None),
                    endpoint_limited=(row.get("endpoint_limit") or {}).get(
                        "sampled_endpoint_limited"
                    )
                    if feasible and objective == "load"
                    else None,
                    value_kind="ideal_unbounded" if ideal else None,
                )
                yield _verified_attempt(
                    protocol, current, attempt, observation, row, resolve_graph, timing
                )
        if batch.timed:
            for row in observation["timed_results"]:
                if not current:
                    check_measured_clock(row, batch.ticks)
                key = AttemptKey(
                    *task_key,
                    row["arm_id"],
                    row["domain"],
                    _TIMED_OBJECTIVES[row["policy"]],
                )
                status = row["status"]
                value = row["loss"]
                feasible = _feasibility(status)
                if status == "unresolved" and value is not None:
                    status, feasible, value = "certified_incumbent", True, None
                elif status == "budget_exhausted" and value is not None:
                    status, feasible, value = (
                        "budget_exhausted_with_incumbent",
                        True,
                        None,
                    )
                attempt = Attempt(
                    key,
                    timed_setting,
                    input_digests[key],
                    status,
                    feasible,
                    value,
                    reason=row.get("reason")
                    or (row.get("reachability") or {}).get("reason")
                    or (row["status"] if status != row["status"] else None),
                )

                yield _verified_attempt(
                    protocol, current, attempt, observation, row, resolve_graph, timing
                )


def execution_for_row(
    observation: Mapping[str, Any],
    row: Mapping[str, Any],
    key: AttemptKey,
) -> dict[str, Any]:
    """Attach unmodified solver and graph operands for versioned publication."""
    if observation.get("schema_version") != P05A_OBSERVATION_SCHEMA:
        raise ValueError("P05A solver observation has no versioned measured operands")
    return execution_operand(
        key, row=row, graph=observation["measured_graph"], task=observation["task"]
    )


def _verified_attempt(
    protocol: PlanarProtocol | None,
    current: bool,
    attempt: Attempt,
    observation: Mapping[str, Any],
    row: Mapping[str, Any],
    resolve_graph: ResolveExpectedGraph | None,
    timing: TimingVerifier,
) -> Attempt:
    if not current:
        return attempt
    assert protocol is not None and resolve_graph is not None
    return validate_execution_operand(
        protocol,
        attempt,
        execution_for_row(observation, row, attempt.key),
        expected_graph=resolve_graph(attempt.key, attempt.setting),
        timing=timing,
    )


_TIMED_OBJECTIVES = {"with_waits": "timed_loss", "no_waits": "timed_loss_no_wait"}


def _feasibility(status: str) -> bool | None:
    if status in {"success", "zero_motion"}:
        return True
    if status in {"infeasible", "unreachable"}:
        return False
    return None
