"""Bound and meter both verification passes independently of scientific scores."""

from dataclasses import replace

import pytest
from p05a1_operands_fixture import SyntheticGraphs
from test_p05a2_graph import CASE_095, REPO
from test_p05a2_graph import graphs as graphs
from test_p05a_calibration import _rows
from test_p05a_calibration import inventory as inventory

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    nominal_loss_model,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    reconcile_calibration,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerificationIncomplete,
    TimingVerificationLimits,
    TimingVerifier,
)
from inequality_mechanisms.experiments.planar_paths.p05a_work import TimingWorkContract


@pytest.fixture(scope="module")
def setup(graphs):
    protocol = graphs.protocol
    key = AttemptKey(
        CASE_095,
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    graph = ExpectedGraphCache(REPO, protocol)(key, RefinementSetting(5, 4, 16))
    model = nominal_loss_model(protocol.config)
    contract = TimingWorkContract.for_task(
        run_id="isolated",
        phase="generation",
        source_revision="a" * 40,
        graph=graph,
        task=(key.case_id, key.bank_id, key.task_id),
        shape=(5, 4, 16),
        model=model,
        execution_sha256="b" * 64,
        producer=StreamedTiming(max_relaxations=50000, max_duration_cells=20000),
        verifier=TimingVerificationLimits(
            max_transition_cells=20000, max_relaxations=50000
        ),
        max_attempts=2,
        max_attempt_cells=480000,
        max_attempt_relaxations=1200000,
        max_total_cells=960000,
        max_total_relaxations=2400000,
    )
    dt = graphs.reference["timed_results"][0]["tick_duration"]
    return graph, key, model, dt, contract


def test_typed_contract_and_binding(setup):
    graph, key, model, dt, w = setup
    assert len(w.digest) == 64
    for updates in (
        {"phase": "independent_replay"},
        {"source_revision": "f" * 40},
        {"execution_sha256": "e" * 64},
        {"shape": (5, 4, 17)},
        {"producer": replace(w.producer, cache_bytes=0)},
    ):
        assert w.digest != replace(w, **updates).digest
    for updates in (
        {"phase": "other"},
        {"shape": (5, 4, 16.0)},
        {"task": list(w.task)},
        {"producer": StreamedTiming()},
        {"producer": replace(w.producer, cache_bytes=True)},
        {"max_total_cells": 959999},
        {"max_total_relaxations": 2399999},
        {"max_attempt_cells": 479999},
        {"max_attempt_relaxations": 1199999},
        {"max_attempts": True},
        {"source_revision": "f" * 39},
    ):
        with pytest.raises(ValueError):
            replace(w, **updates)
    for change in (
        {"graph_sha256": "e" * 64},
        {"model_sha256": "e" * 64},
        {"shape": (5, 4, 17)},
        {"task": (key.case_id, key.bank_id, "foreign")},
    ):
        with pytest.raises(ValueError):
            replace(w, **change).new_verifier().prove(
                graph, key, horizon=16, tick_duration=dt, model=model
            )


@pytest.mark.parametrize("objective", ["timed_loss", "timed_loss_no_wait"])
def test_pass_accounting_reuse_and_bounded_tiling(setup, objective):
    graph, key, model, dt, contract = setup
    key = replace(key, objective=objective)
    verifier = contract.new_verifier()
    args = dict(horizon=16, tick_duration=dt, model=model)
    proof = verifier.prove(graph, key, **args)
    c = proof.counters
    assert proof.complete and proof.certified == proof.optimistic
    assert c.passes_started == c.passes_completed == 2
    assert c.cache_hit_cells + c.evaluated_cells == c.attempted_cells
    assert c.repeated_cells == 0 and c.denied_cells == 0
    assert c.topology_edges == len(graph.arrays["directed_edges"])
    assert (
        c.hold_evaluations > 0 if objective == "timed_loss" else c.hold_evaluations == 0
    )
    assert c.scanned_cells >= c.eligible_proposals >= c.performed_relaxations > 0
    assert c.performed_relaxations == c.attempted_relaxations
    assert c.certified_relaxations + c.optimistic_relaxations == c.performed_relaxations
    reuse = verifier.prove(graph, key, **args)
    assert reuse.reused and reuse.counters.attempted_cells == 0
    for block in (128, 2048):
        small = TimingVerifier(
            TimingVerificationLimits(cache_bytes=4096, block_cells=block)
        )
        again = small.prove(graph, key, **args)
        assert again.complete and again.certified == proof.certified
        assert again.optimistic == proof.optimistic
        assert again.counters.cache_peak_bytes <= 4096
        assert again.counters.repeated_cells > 0


@pytest.mark.parametrize("reason", ["transition_cell_limit", "relaxation_limit"])
def test_incomplete_proof_preserves_witness_and_denied_block(graphs, setup, reason):
    contract = setup[-1]
    limit = replace(
        contract.verifier,
        **{
            "max_transition_cells"
            if reason == "transition_cell_limit"
            else "max_relaxations": 0
        },
    )
    timing = replace(
        contract, verifier=limit, phase="independent_replay"
    ).new_verifier()
    with pytest.raises(TimingVerificationIncomplete) as error:
        tuple(
            bind_batch_attempts(
                CalibrationBatch(CASE_095, 5, 4, 16, True, True),
                (graphs.reference,),
                graphs.input_digests,
                protocol=graphs.protocol,
                resolve_graph=ExpectedGraphCache(REPO, graphs.protocol),
                timing=timing,
            )
        )
    failure = error.value
    assert failure.phase == "independent_replay" and failure.key.timed
    assert failure.incumbent == graphs.reference["timed_results"][0]["loss"]
    assert failure.proof.reason == reason and not failure.proof.complete
    c = failure.proof.counters
    assert c.denied_blocks == 1
    assert c.evaluated_cells + c.cache_hit_cells + c.denied_cells == c.attempted_cells
    assert c.performed_relaxations + c.denied_relaxations == c.attempted_relaxations
    if reason == "transition_cell_limit":
        assert c.evaluated_cells == 0 and c.denied_cells > 0
    else:
        assert c.performed_relaxations == 0 and c.denied_relaxations > 0


def test_reconciliation_scopes_limits_to_each_phase(inventory, setup):
    protocol, binding, attempts = inventory
    first = next(row for row in attempts if row.key.timed)
    key, setting = first.key, first.setting
    rows = [
        row
        for row in attempts
        if row.key.timed
        and replace(row.key, objective=key.objective) == key
        and row.setting == setting
    ]
    assert len(rows) == 2
    raw = _rows(protocol, rows, binding, "generation")
    replay = _rows(protocol, rows, binding, "independent_replay")
    task = key.case_id, key.bank_id, key.task_id
    candidate = replace(
        setup[-1],
        run_id=binding["archive_id"].split("/")[-1],
        verifier=replace(setup[-1].verifier, max_relaxations=1_000_000),
        max_attempt_relaxations=12_600_000,
        max_total_relaxations=25_200_000,
        execution_sha256=binding["execution_sha256"],
        source_revision=binding["source_revision"],
        task=task,
        shape=(setting.grid_n, setting.edge_samples, setting.timed_ticks),
        graph_sha256=raw[0]["execution"]["graph"]["sha256"],
    )
    generation = ("generation", task, setting)
    independent = ("independent_replay", task, setting)

    def check(contracts):
        return reconcile_calibration(
            protocol,
            binding,
            raw,
            replay,
            generation_graph=SyntheticGraphs(protocol),
            replay_graph=SyntheticGraphs(protocol),
            work_contracts=contracts,
        )

    for contracts in (
        {},
        {generation: replace(candidate, source_revision="b" * 40)},
        {generation: candidate, independent: candidate},
    ):
        with pytest.raises(ValueError, match="work missing or misbound"):
            check(contracts)
    restricted = replace(
        candidate,
        phase="independent_replay",
        verifier=replace(candidate.verifier, max_transition_cells=0),
    )
    with pytest.raises(TimingVerificationIncomplete) as failure:
        check({generation: candidate, independent: restricted})
    assert failure.value.phase == "independent_replay"
    assert failure.value.proof.reason == "transition_cell_limit"


def test_bound_work_does_not_implicitly_retry_after_exhaustion(setup):
    graph, key, model, dt, contract = setup
    args = dict(horizon=16, tick_duration=dt, model=model)
    timing = replace(
        contract, verifier=replace(contract.verifier, max_working_bytes=1)
    ).new_verifier()
    result = timing.prove(graph, key, **args)
    assert not result.complete and result.reason == "working_memory_limit"
    assert result.counters.topology_edges == len(graph.arrays["directed_edges"])
    assert result.counters.passes_started == result.counters.label_bytes == 0
    with pytest.raises(ValueError, match="new metered attempt"):
        timing.prove(graph, key, **args)
    with pytest.raises(ValueError, match="clock"):
        timing.prove(graph, key, horizon=16, tick_duration=dt * 2, model=model)
