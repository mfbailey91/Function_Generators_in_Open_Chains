"""Reject native and two-phase contradictions at the actual timing boundary."""

from copy import deepcopy
from dataclasses import replace

import pytest
from p05a1_operands_fixture import SyntheticGraphs, synthetic_record
from test_p05a2_graph import CASE_095, REPO
from test_p05a2_graph import graphs as graphs
from test_p05a_calibration import _rows, reconcile_calibration
from test_p05a_calibration import inventory as inventory

from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    digest_operands,
    validate_execution_operand,
)


def _report_failure(row):
    row.update(
        status="infeasible",
        loss=None,
        optimistic_loss=None,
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
    row["reachability"].update(
        reason="proven_constraint_failure",
        certified_exact_horizon=False,
        optimistic_exact_horizon=False,
    )


@pytest.mark.parametrize(
    "mutation", ["control", "erase", "copy_no_wait", "both_fail", "missing"]
)
def test_native_policies_need_independent_proof(graphs, mutation):
    observation = deepcopy(graphs.reference)
    pair = {
        row["policy"]: row
        for row in observation["timed_results"]
        if row["arm_id"] == "identity_on_shared_q" and row["domain"] == "historical_b"
    }
    allowed, excluded = pair["with_waits"], pair["no_waits"]
    assert allowed["loss"] == pytest.approx(0.0577882505549129)
    assert excluded["loss"] == pytest.approx(0.0620007762)
    if mutation == "control":
        assert len(graphs.bind(observation)) == 30
        return
    if mutation == "erase":
        _report_failure(allowed)
        reason = "paired no-wait witness"
    elif mutation == "copy_no_wait":
        allowed.update(deepcopy(excluded), policy="with_waits")
        reason = "misses the independent optimum"
    elif mutation == "both_fail":
        _report_failure(allowed)
        _report_failure(excluded)
        reason = "misses the independent optimum"
    else:
        observation["timed_results"].remove(excluded)
        reason = "omitted a timing policy counterpart"
    with pytest.raises(ValueError, match=reason):
        graphs.bind(observation)


def test_shortage_cannot_be_reclassified_as_physical_failure(graphs):
    config = deepcopy(graphs.protocol.config)
    config["numerics"]["timed_ticks_ladder"] = [1, 16, 32]
    small = replace(graphs.protocol, config=config)
    obs = run_calibration_probe(
        REPO,
        small,
        CASE_095,
        "neutral",
        "neutral_000",
        grid_n=5,
        edge_n=4,
        ticks=1,
        emit=lambda _: None,
    )

    def read():
        return tuple(
            bind_batch_attempts(
                CalibrationBatch(CASE_095, 5, 4, 1, True, True),
                [obs],
                graphs.input_digests,
                protocol=small,
                resolve_graph=ExpectedGraphCache(REPO, small),
            )
        )

    row = obs["timed_results"][0]
    assert row["reachability"]["optimistic_minimum_hops"] == 3
    assert any(item.status == "structural_resolution_failure" for item in read())
    row["reachability"]["reason"] = "proven_constraint_failure"
    with pytest.raises(ValueError, match="structural timing claim"):
        read()


@pytest.fixture(scope="module")
def phases(inventory):
    protocol, binding, attempts = inventory
    return {
        name: _rows(protocol, attempts, binding, name)
        for name in ("generation", "independent_replay")
    }


@pytest.mark.parametrize("phase", ["generation", "independent_replay", "both"])
def test_350_contradictory_timing_claims_block_each_phase(inventory, phases, phase):
    protocol, binding, _ = inventory

    def corrupt(rows):
        keep = {}
        count = 0
        for record in rows:
            stated = record["attempt"]
            key = stated["key"]
            if key["objective"] != "timed_loss":
                yield record
                continue
            if keep.setdefault(key["domain_id"], key) == key:
                yield record
                continue
            changed = deepcopy(record)
            changed["attempt"].update(
                status="infeasible",
                feasible=False,
                value=None,
                reason="proven_constraint_failure",
            )
            execution = changed["execution"]
            _report_failure(execution["witness"])
            execution["witness_sha256"] = digest_operands(execution["witness"])
            count += 1
            yield changed
        assert count == 350

    names = ("generation", "independent_replay")
    rows = [
        list(corrupt(phases[name])) if phase in (name, "both") else phases[name]
        for name in names
    ]
    with pytest.raises(ValueError, match="paired no-wait witness"):
        reconcile_calibration(protocol, binding, *rows)


def test_genuine_physical_failure_is_distinct_from_shortage(inventory):
    protocol, _, attempts = inventory
    cfg = deepcopy(protocol.config)
    cfg["p04_losses"]["force_magnitude"] = 10.0
    control = replace(protocol, config=cfg)
    graphs = SyntheticGraphs(control)
    wanted = [
        item
        for item in attempts
        if item.key.case_id == CASE_095
        and item.key.task_id == "neutral_001"
        and item.key.arm_id == "identity_on_shared_q"
        and item.key.domain_id == "historical_b"
        and item.setting.timed_ticks == 128
    ]
    assert len(wanted) == 2
    for item in wanted:
        scored, evidence = synthetic_record(control, item, graphs)
        assert (
            scored.status == "infeasible"
            and scored.reason == "proven_constraint_failure"
        )
        assert (
            validate_execution_operand(
                control, scored, evidence, expected_graph=graphs(item.key, item.setting)
            )
            == scored
        )


def test_missing_both_matching_counterparts_cannot_promote(inventory, phases):
    protocol, binding, _ = inventory

    def omit_one(rows):
        dropped = False
        for row in rows:
            if (
                not dropped
                and row["attempt"]["key"]["objective"] == "timed_loss_no_wait"
            ):
                dropped = True
                continue
            yield row
        assert dropped

    report = reconcile_calibration(
        protocol,
        binding,
        omit_one(phases["generation"]),
        omit_one(phases["independent_replay"]),
    )
    assert report["selected_setting"] is None
    assert not report["timing_policy_pairs_complete"]
    assert report["inventory"]["valid_unique_attempts"] == 2879
