"""P05A.2 native graph authentication and serialized directed witness checks."""

from __future__ import annotations

import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from inequality_mechanisms.experiments.planar_paths import p05a_graph
from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
    execution_for_row,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    _read_attempt,
    bound_raw_attempt,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
    ExpectedGraphCache,
    graph_identity,
    realize_graph_geometry,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes,
    digest_operands,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.v4.integrated_motion import IntegratedMotionTask
from inequality_mechanisms.metrics.quasistatic_losses import prepare_loss_constraints

REPO = Path(__file__).resolve().parents[2]
CASE_095 = "span_j1_095_j2_095"
CASE_145 = "span_j1_145_j2_145"


@dataclass(frozen=True, slots=True)
class NativeGraphs:
    protocol: PlanarProtocol
    input_digests: Mapping[AttemptKey, str]
    reference: dict[str, Any]
    other_case: dict[str, Any]

    def bind(self, observation: Mapping[str, Any]) -> tuple[Attempt, ...]:
        batch = CalibrationBatch(observation["case_id"], 5, 4, 16, True, True)
        return tuple(
            bind_batch_attempts(
                batch,
                [observation],
                self.input_digests,
                protocol=self.protocol,
                resolve_graph=ExpectedGraphCache(REPO, self.protocol),
            )
        )


@pytest.fixture(scope="module")
def graphs() -> NativeGraphs:
    protocol = load_p05a_protocol(REPO)
    config = deepcopy(protocol.config)
    config["numerics"].update(
        grid_ladder=[5, 9, 17],
        edge_samples_ladder=[2, 4, 8],
        timed_ticks_ladder=[8, 16, 32],
        calibration_reference={"grid_n": 5, "edge_samples": 4, "timed_ticks": 16},
    )
    small = replace(protocol, config=config)

    def solve(case_id: str) -> dict[str, Any]:
        return run_calibration_probe(
            REPO,
            small,
            case_id,
            "neutral",
            "neutral_000",
            grid_n=5,
            edge_n=4,
            ticks=16,
            emit=lambda _: None,
        )

    return NativeGraphs(
        small, frozen_input_digests(small), solve(CASE_095), solve(CASE_145)
    )


def test_native_graph_identity_and_reference_scores(graphs: NativeGraphs) -> None:
    for control, node_count, loss in (
        (graphs.reference, 51, 0.033847488013617644),
        (graphs.other_case, 83, 0.04525356532599744),
    ):
        rows = graphs.bind(control)
        assert len(rows) == 30
        assert sum(row.key.timed and row.status == "success" for row in rows) == 12
        assert control["measured_graph"]["node_count"] == node_count
        timed = next(
            row
            for row in rows
            if row.key.arm_id == "fourbar"
            and row.key.domain_id == "historical_b"
            and row.key.objective == "timed_loss"
        )
        assert timed.value == pytest.approx(loss, rel=1e-12)


@pytest.mark.parametrize("corruption", ["case", "well_formed_digest", "arm_order"])
def test_foreign_graph_identity_rejected(graphs: NativeGraphs, corruption: str) -> None:
    changed = deepcopy(graphs.reference)
    if corruption == "case":
        assert changed["case_id"] != graphs.other_case["case_id"]
        changed["case_id"] = graphs.other_case["case_id"]
    elif corruption == "well_formed_digest":
        changed["measured_graph"]["sha256"] = "0" * 64
    else:
        changed["measured_graph"]["arm_ids"].reverse()
    with pytest.raises(ValueError, match="measured graph identity"):
        graphs.bind(changed)


@pytest.mark.parametrize(
    "corruption", ["travel_columns", "foreign_domain_masks", "incompatible_dtype"]
)
def test_changed_canonical_arrays_rejected_with_refreshed_graph_hash(
    graphs: NativeGraphs, corruption: str
) -> None:
    protocol = graphs.protocol
    key = AttemptKey(
        CASE_095, "neutral", "neutral_000", "fourbar", "historical_b", "travel"
    )
    trusted = ExpectedGraphCache(REPO, protocol)(key, RefinementSetting(5, 4))
    arrays = dict(trusted.arrays)
    if corruption == "travel_columns":
        arrays["travel"] = arrays["travel"][::-1]
    elif corruption == "incompatible_dtype":
        arrays["travel"] = arrays["travel"].astype(np.float32)
    else:
        arrays["b_nodes"] = arrays["node_valid"].copy()
        arrays["b_edges"] = np.ones_like(arrays["b_edges"])
    task = IntegratedMotionTask.from_bank_row(
        next(
            row
            for bank in protocol.task_bank["banks"]
            if bank["bank_id"] == key.bank_id
            for row in bank["tasks"]
            if row["task_id"] == key.task_id
        )
    )
    geometry = realize_graph_geometry(REPO, protocol, CASE_095)
    if corruption == "incompatible_dtype":
        with pytest.raises(ValueError, match="travel has an incompatible dtype"):
            graph_identity(
                geometry,
                arrays,
                bank_id=key.bank_id,
                task=task,
                grid_n=5,
                edge_samples=4,
            )
        return
    changed = deepcopy(graphs.reference)
    changed["measured_graph"] = graph_identity(
        geometry,
        arrays,
        bank_id=key.bank_id,
        task=task,
        grid_n=5,
        edge_samples=4,
    )
    assert changed["measured_graph"]["sha256"] != trusted.identity["sha256"]
    with pytest.raises(ValueError, match="measured graph identity"):
        graphs.bind(changed)


@pytest.mark.parametrize("phase", ["generation", "independent_replay"])
@pytest.mark.parametrize("objective", ["travel", "timed_loss"])
def test_repeated_edge_zero_rejected_after_serialization(
    graphs: NativeGraphs, phase: str, objective: str
) -> None:
    observation = graphs.reference
    attempt = next(
        row
        for row in graphs.bind(observation)
        if row.key.objective == objective
        and row.key.arm_id == "fourbar"
        and row.key.domain_id == "historical_b"
        and row.status == "success"
    )
    candidates = observation["timed_results" if attempt.key.timed else "route_results"]
    witness = next(
        row
        for row in candidates
        if row["arm_id"] == attempt.key.arm_id
        and row["domain"] == attempt.key.domain_id
        and (
            row.get("policy") == "with_waits"
            if attempt.key.timed
            else row.get("objective") == objective
        )
    )
    resolve_graph = ExpectedGraphCache(REPO, graphs.protocol)
    operand = execution_for_row(observation, witness, attempt.key)
    raw = bound_raw_attempt(
        attempt,
        execution=operand,
        binding_sha256="0" * 64,
        phase=phase,
    )
    raw = json.loads(canonical_bytes(raw))
    assert (
        _read_attempt(
            raw,
            protocol=graphs.protocol,
            bound_sha256="0" * 64,
            phase=phase,
            resolve_graph=resolve_graph,
        )
        == attempt
    )
    changed = raw["execution"]["witness"]
    if attempt.key.timed:
        steps = [step for step in changed["steps"] if step["edge_index"] is not None]
        assert len({(step["source"], step["target"]) for step in steps}) > 1
        for step in steps:
            step["edge_index"] = 0
    else:
        edges = changed["route_witness"]["edge_indices"]
        assert len(set(edges)) > 1
        edges[:] = [0] * len(edges)
    raw["execution"]["witness_sha256"] = digest_operands(changed)
    raw = json.loads(canonical_bytes(raw))
    with pytest.raises(ValueError, match="foreign directed edge index"):
        _read_attempt(
            raw,
            protocol=graphs.protocol,
            bound_sha256="0" * 64,
            phase=phase,
            resolve_graph=resolve_graph,
        )


def test_timing_only_and_hydrated_graph_share_one_attachment(
    graphs: NativeGraphs, monkeypatch: pytest.MonkeyPatch
) -> None:
    attachment_count = 0
    attach = p05a_graph.attach_task

    def count_attach(*args: Any, **kwargs: Any) -> Any:
        nonlocal attachment_count
        attachment_count += 1
        return attach(*args, **kwargs)

    monkeypatch.setattr(p05a_graph, "attach_task", count_attach)
    resolver = ExpectedGraphCache(REPO, graphs.protocol)
    timed = AttemptKey(
        CASE_095, "neutral", "neutral_000", "fourbar", "historical_b", "timed_loss"
    )
    topology = resolver(timed, RefinementSetting(5, 4, 16))
    assert "nominal" not in topology.arrays
    assert resolver(timed, RefinementSetting(5, 4, 8)) is topology
    full = resolver(replace(timed, objective="load"), RefinementSetting(5, 4))
    assert full.identity == topology.identity == graphs.reference["measured_graph"]
    assert "nominal" in full.arrays
    assert resolver(timed, RefinementSetting(5, 4, 16)) is full
    assert attachment_count == 1


@pytest.mark.parametrize("phase", ["generation", "independent_replay"])
def test_timed_route_from_a_different_arm_rejected_after_serialization(
    graphs: NativeGraphs, phase: str
) -> None:
    observation = graphs.reference
    attempted = graphs.bind(observation)

    def completed(arm_id: str) -> Attempt:
        return next(
            row
            for row in attempted
            if row.key.objective == "timed_loss"
            and row.key.arm_id == arm_id
            and row.key.domain_id == "historical_b"
            and row.status == "success"
        )

    native = completed("identity_on_shared_q")
    foreign = completed("fourbar")
    assert native.value == pytest.approx(0.0577882505549129)
    assert foreign.value == pytest.approx(0.033847488013617644)
    row = next(
        row
        for row in observation["timed_results"]
        if row["arm_id"] == foreign.key.arm_id
        and row["domain"] == foreign.key.domain_id
        and row["policy"] == "with_waits"
    )
    claimed = replace(native, value=foreign.value)
    copied = deepcopy(row)
    copied["arm_id"] = native.key.arm_id
    raw = bound_raw_attempt(
        claimed,
        execution=execution_for_row(observation, copied, claimed.key),
        binding_sha256="1" * 64,
        phase=phase,
    )
    raw = json.loads(canonical_bytes(raw))
    resolve = ExpectedGraphCache(REPO, graphs.protocol)
    trusted = resolve(claimed.key, claimed.setting)
    trusted.check_identity(raw["execution"]["graph"])
    trusted.check_witness(claimed.key, raw["execution"]["witness"])
    with pytest.raises(ValueError, match=r"timed.*(replay|measured arm)"):
        _read_attempt(
            raw,
            protocol=graphs.protocol,
            bound_sha256="1" * 64,
            phase=phase,
            resolve_graph=resolve,
        )


def test_positive_duration_hold_cannot_cancel_its_copper_loss(
    graphs: NativeGraphs,
) -> None:
    changed = deepcopy(graphs.reference)
    row = next(
        row
        for row in changed["timed_results"]
        if row["arm_id"] == "identity_on_shared_q"
        and row["domain"] == "historical_b"
        and row["policy"] == "with_waits"
    )
    key = AttemptKey(
        CASE_095, "neutral", "neutral_000", row["arm_id"], row["domain"], "timed_loss"
    )
    trusted = ExpectedGraphCache(REPO, graphs.protocol)(
        key, RefinementSetting(5, 4, 16)
    )
    start = trusted.identity["start"]
    q = trusted.arrays["q"]
    load = prepare_loss_constraints(
        trusted.arms[key.arm_id],
        q[[start]],
        q[[start]],
        trusted.identity["direction"],
        nominal_loss_model(graphs.protocol.config),
        edge_n_samples=trusted.identity["edge_samples"],
    ).evaluate(row["tick_duration"])
    held_copper = float(load.copper[0])
    assert held_copper > 0.0

    # Move one ideal zero-cost wait to the loaded start, replacing no motion.
    index = next(i for i, step in enumerate(row["steps"]) if step["edge_index"] is None)
    old_wait = row["steps"].pop(index)
    assert old_wait["loss"] == 0.0
    assert old_wait["arrival_tick"] - old_wait["depart_tick"] == 1
    hold = {
        "source": start,
        "target": start,
        "depart_tick": 0,
        "arrival_tick": 1,
        "edge_index": None,
        "loss": held_copper,
        "power_terms": [held_copper, 0.0, 0.0, 0.0],
        "rate_upper": load.rate_upper[0].tolist(),
        "effort_upper": load.effort_upper[0].tolist(),
    }
    for step in row["steps"][:index]:
        step["depart_tick"] += 1
        step["arrival_tick"] += 1
    row["steps"].insert(0, hold)
    row["q_vertices"] = q[[start, *(step["target"] for step in row["steps"])]].tolist()
    from inequality_mechanisms.experiments.planar_paths.p05a_scores import (
        verify_timed_steps,
    )

    def remeasure():
        loss = 0.0
        work = [0.0, 0.0, 0.0, 0.0]
        for step in row["steps"]:
            loss += step["loss"]
            for i, part in enumerate(step["power_terms"]):
                work[i] += part
        row["loss"] = loss
        for field, value in zip(
            ("copper", "drag", "shaft_work", "external_work"), work, strict=True
        ):
            row[field] = value
        row["power_residual"] = (work[2] - work[3]) - work[1]

    remeasure()
    verify_timed_steps(graphs.protocol, trusted, key, row, row["tick_duration"])
    row["optimistic_loss"] = row["loss"]
    claimed = Attempt(
        key,
        RefinementSetting(5, 4, 16),
        graphs.input_digests[key],
        "success",
        True,
        row["loss"],
        reason="certified_optimum",
    )
    raw = bound_raw_attempt(
        claimed,
        execution=execution_for_row(changed, row, key),
        binding_sha256="e" * 64,
        phase="independent_replay",
    )
    with pytest.raises(ValueError, match="misses the independent optimum"):
        _read_attempt(
            json.loads(canonical_bytes(raw)),
            protocol=graphs.protocol,
            bound_sha256="e" * 64,
            phase="independent_replay",
            resolve_graph=ExpectedGraphCache(REPO, graphs.protocol),
        )

    hold["loss"] = hold["power_terms"][0] = 0.0
    remeasure()
    with pytest.raises(ValueError, match=r"timed step power terms"):
        verify_timed_steps(graphs.protocol, trusted, key, row, row["tick_duration"])


@pytest.mark.parametrize("certificate", ["absent", "null", "fabricated"])
def test_all_native_moving_outcomes_require_positive_clock(
    graphs: NativeGraphs, certificate
):
    reference = graphs.reference
    expected = ExpectedGraphCache(REPO, graphs.protocol)
    rows = {row.key: row for row in graphs.bind(reference) if row.key.timed}
    objective = {"with_waits": "timed_loss", "no_waits": "timed_loss_no_wait"}
    timed = reference["timed_results"]
    assert len(timed) == len(rows) == 12
    for actual in timed:
        key = AttemptKey(
            reference["case_id"],
            reference["bank_id"],
            reference["task_id"],
            actual["arm_id"],
            actual["domain"],
            objective[actual["policy"]],
        )
        attempt = rows[key]
        operand = execution_for_row(reference, actual, key)
        graph = expected(key, attempt.setting)
        assert attempt.value is not None and actual["ticks"] == 16
        for field in ("q_start", "q_goal"):
            assert operand["task"][field] == graph.identity[field]
        assert operand["task"]["q_start"] != operand["task"]["q_goal"]
        operand["witness"]["ticks"] = 0
        if certificate != "absent":
            operand["witness"]["stationary_point"] = (
                None
                if certificate == "null"
                else {"vertex": graph.identity["start"], "status": "certified_feasible"}
            )
        with pytest.raises(
            ValueError, match="measured horizon 0 differs from expected 16"
        ):
            _read_attempt(
                bound_raw_attempt(
                    attempt,
                    execution=operand
                    | {"witness_sha256": digest_operands(operand["witness"])},
                    binding_sha256="e" * 64,
                    phase="generation",
                ),
                protocol=graphs.protocol,
                bound_sha256="e" * 64,
                phase="generation",
                resolve_graph=expected,
            )


def test_timed_structural_reason_must_match_directed_hops(
    graphs: NativeGraphs,
) -> None:
    key = AttemptKey(
        CASE_095,
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    protocol = graphs.protocol
    config = deepcopy(protocol.config)
    config["numerics"]["timed_ticks_ladder"] = [1, 16, 32]
    short_protocol = replace(protocol, config=config)
    short = run_calibration_probe(
        REPO,
        short_protocol,
        key.case_id,
        key.bank_id,
        key.task_id,
        grid_n=5,
        edge_n=4,
        ticks=1,
        emit=lambda _: None,
    )

    def witness(observation: Mapping[str, Any]) -> dict[str, Any]:
        return next(
            row
            for row in observation["timed_results"]
            if row["arm_id"] == key.arm_id
            and row["domain"] == key.domain_id
            and row["policy"] == "with_waits"
        )

    def read(
        observation: Mapping[str, Any],
        row: Mapping[str, Any],
        phase: str,
        *,
        resolve: ExpectedGraphCache,
        protocol: PlanarProtocol,
    ) -> Attempt:
        status = (
            "success" if row["status"] == "success" else "structural_resolution_failure"
        )
        attempt = Attempt(
            key,
            RefinementSetting(5, 4, row["ticks"]),
            graphs.input_digests[key],
            status,
            True if status == "success" else None,
            row["loss"],
            reason=row["reachability"]["reason"],
        )
        raw = bound_raw_attempt(
            attempt,
            execution=execution_for_row(observation, row, key),
            binding_sha256="1" * 64,
            phase=phase,
        )
        return _read_attempt(
            json.loads(canonical_bytes(raw)),
            protocol=protocol,
            bound_sha256="1" * 64,
            phase=phase,
            resolve_graph=resolve,
        )

    genuine = witness(graphs.reference)
    limited = witness(short)
    assert genuine["reachability"]["optimistic_minimum_hops"] == 3
    assert limited["reachability"]["optimistic_minimum_hops"] == 3
    assert genuine["ticks"] == 16 and limited["ticks"] == 1
    native_graph = ExpectedGraphCache(REPO, protocol)
    short_graph = ExpectedGraphCache(REPO, short_protocol)
    for phase in ("generation", "independent_replay"):
        neighbor = read(
            graphs.reference, genuine, phase, resolve=native_graph, protocol=protocol
        )
        assert neighbor.status == "success" and neighbor.value is not None
        actual_shortage = read(
            short, limited, phase, resolve=short_graph, protocol=short_protocol
        )
        assert actual_shortage.status == "structural_resolution_failure"
        for reason, reported_hops in (
            ("structural_tick_shortage", 3),
            ("structural_tick_shortage", 17),
            ("structurally_disconnected", None),
        ):
            forged = deepcopy(genuine)
            forged.update(
                status="infeasible",
                loss=None,
                optimistic_loss=None,
                attempted_relaxations=0,
                steps=[],
                q_vertices=[],
                **dict.fromkeys(
                    (
                        "move_ticks",
                        "wait_ticks",
                        "move_time",
                        "wait_time",
                        "copper",
                        "drag",
                        "shaft_work",
                        "external_work",
                        "power_residual",
                        "actuator_travel",
                    )
                ),
            )
            forged["reachability"].update(
                reason=reason,
                optimistic_minimum_hops=reported_hops,
                certified_exact_horizon=False,
                optimistic_exact_horizon=False,
            )
            with pytest.raises(ValueError, match=r"(structural|hop)"):
                read(
                    graphs.reference,
                    forged,
                    phase,
                    resolve=native_graph,
                    protocol=protocol,
                )
