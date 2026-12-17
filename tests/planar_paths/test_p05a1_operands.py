"""The archived review's seven failure modes have isolated regression controls."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

import pytest
from p05a1_operands_fixture import SyntheticGraphs, synthetic_record

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    Attempt,
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    validate_execution_operand,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)

REPO = Path(__file__).resolve().parents[2]
CASE = "span_j1_095_j2_095"
KEY = AttemptKey(
    CASE,
    "neutral",
    "neutral_001",
    "identity_on_shared_q",
    "historical_b",
    "timed_loss_no_wait",
)
DIGEST = "1" * 64


@pytest.fixture(scope="module")
def protocol():
    return load_p05a_protocol(REPO)


@pytest.fixture(scope="module")
def stale_outcome():
    path = REPO / (
        "results/planar_paths/planar_2r_v1/p04_loss_fixtures_v1/cells/"
        f"{CASE}/neutral/neutral_001/loss.json"
    )
    data = json.loads(path.read_bytes())
    row = next(
        row
        for row in data["rows"]
        if row["arm_id"] == KEY.arm_id
        and row["domain"] == KEY.domain_id
        and row["scenario"] == "nominal"
    )
    measured = row["timed"]["no_waits"]
    assert measured["horizon_ticks"] == measured["move_ticks"] == 32
    assert measured["loss"] == pytest.approx(1.238282925387809)
    return measured


@pytest.mark.parametrize(
    ("grid", "ticks"), [(33, 256), (65, 128), (65, 256), (65, 512), (129, 256)]
)
def test_archived_32_tick_result_rejected_before_and_after_binding(
    protocol,
    stale_outcome,
    grid,
    ticks,
):
    required = RefinementSetting(grid, 32, ticks)
    attempt = Attempt(
        KEY, required, DIGEST, "success", True, 1.0, reason="certified_optimum"
    )
    graphs = SyntheticGraphs(protocol)
    attempt, control = synthetic_record(protocol, attempt, graphs)
    assert (
        validate_execution_operand(
            protocol,
            attempt,
            control,
            expected_graph=graphs(attempt.key, attempt.setting),
        )
        == attempt
    )
    stale = deepcopy(control)
    stale["witness"]["ticks"] = stale_outcome["horizon_ticks"]
    with pytest.raises(ValueError, match="measured horizon"):
        validate_execution_operand(
            protocol,
            attempt,
            stale,
            expected_graph=graphs(attempt.key, attempt.setting),
        )
    batch = CalibrationBatch(CASE, grid, 32, ticks, False, True)
    obs = {
        "case_id": CASE,
        "bank_id": KEY.bank_id,
        "task_id": KEY.task_id,
        "resolution": {"grid_n": grid, "edge_n_samples": 32, "timed_ticks": ticks},
        "status": "completed",
        "route_results": [],
    }
    (valid,) = bind_batch_attempts(
        batch, [obs | {"timed_results": [control["witness"]]}], {KEY: DIGEST}
    )
    assert valid.setting == required
    with pytest.raises(ValueError, match="measured horizon"):
        tuple(
            bind_batch_attempts(
                batch, [obs | {"timed_results": [stale["witness"]]}], {KEY: DIGEST}
            )
        )


@pytest.mark.parametrize(
    ("field", "replacement", "reason"),
    [
        ("grid_n", 33, "grid"),
        ("edge_samples", 16, "quadrature"),
        ("task_sha256", "3" * 64, "task"),
        ("wait_ticks", 1, "wait"),
        ("duration", 2.0, "deadline"),
        ("witness_sha256", "8" * 64, "digest"),
        ("reason", "certified_incumbent", "reason"),
    ],
)
def test_each_measured_operand_rejected_independently(
    protocol, field, replacement, reason
):
    attempt = Attempt(
        KEY,
        RefinementSetting(65, 32, 256),
        DIGEST,
        "success",
        True,
        1.0,
        reason="certified_optimum",
    )
    graphs = SyntheticGraphs(protocol)
    attempt, operand = synthetic_record(protocol, attempt, graphs)
    if field in {"grid_n", "edge_samples"}:
        operand["graph"][field] = replacement
    elif field in {"task_sha256", "witness_sha256"}:
        operand[field] = replacement
    elif field == "reason":
        operand["witness"]["reachability"][field] = replacement
    else:
        operand["witness"][field] = replacement
    with pytest.raises(ValueError, match=reason):
        validate_execution_operand(
            protocol,
            attempt,
            operand,
            expected_graph=graphs(attempt.key, attempt.setting),
        )


def test_tiny_native_probe_reports_its_graph_clock_and_ordered_witness(protocol):
    from inequality_mechanisms.experiments.planar_paths.acceptance import (
        frozen_input_digests,
    )
    from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
        run_calibration_probe,
    )

    config = deepcopy(protocol.config)
    config["numerics"].update(
        {
            "grid_ladder": [5, 9, 17],
            "edge_samples_ladder": [2, 4, 8],
            "timed_ticks_ladder": [8, 16, 32],
            "calibration_reference": {
                "grid_n": 5,
                "edge_samples": 4,
                "timed_ticks": 16,
            },
        }
    )
    small = replace(protocol, config=config)
    raw = run_calibration_probe(
        REPO,
        small,
        CASE,
        "neutral",
        "neutral_000",
        grid_n=5,
        edge_n=4,
        ticks=16,
        emit=lambda _: None,
    )
    assert raw["measured_graph"]["grid_n"] == 5
    assert raw["measured_graph"]["node_count"] > 25
    from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
        ExpectedGraphCache,
    )

    resolver = ExpectedGraphCache(REPO, small)
    inputs = frozen_input_digests(small)
    batch = CalibrationBatch(CASE, 5, 4, 16, True, True)
    rows = tuple(
        bind_batch_attempts(
            batch, [raw], inputs, protocol=small, resolve_graph=resolver
        )
    )
    assert len(rows) == 30
    assert sum(a.key.timed and a.status == "success" for a in rows) == 12
    raw["timed_results"][0]["ticks"] = 15
    with pytest.raises(ValueError, match="measured horizon"):
        tuple(
            bind_batch_attempts(
                batch, [raw], inputs, protocol=small, resolve_graph=resolver
            )
        )


def test_timed_witness_retains_each_signed_work_term(protocol):
    attempt = Attempt(
        KEY,
        RefinementSetting(65, 32, 256),
        DIGEST,
        "success",
        True,
        1.0,
        reason="certified_optimum",
    )
    graphs = SyntheticGraphs(protocol)
    attempt, raw = synthetic_record(protocol, attempt, graphs)
    assert (
        validate_execution_operand(
            protocol, attempt, raw, expected_graph=graphs(attempt.key, attempt.setting)
        )
        == attempt
    )
    raw["witness"]["steps"][0]["power_terms"][-1] += 0.1
    with pytest.raises(ValueError, match="signed step work balance"):
        validate_execution_operand(
            protocol, attempt, raw, expected_graph=graphs(attempt.key, attempt.setting)
        )


def test_matching_fixed_success_cannot_hide_a_better_optimistic_bound(protocol):
    key = replace(KEY, objective="loss")
    attempt = Attempt(key, RefinementSetting(65, 32), DIGEST, "success", True, 1.0)
    graphs = SyntheticGraphs(protocol)
    attempt, raw = synthetic_record(protocol, attempt, graphs)
    assert (
        validate_execution_operand(
            protocol, attempt, raw, expected_graph=graphs(attempt.key, attempt.setting)
        )
        == attempt
    )
    raw["witness"]["optimistic_loss"] = 0.25
    with pytest.raises(ValueError, match="fixed-feed certified optimum"):
        validate_execution_operand(
            protocol, attempt, raw, expected_graph=graphs(attempt.key, attempt.setting)
        )
