"""Diagnostic readback binds trusted inputs and complete typed producer work."""

from __future__ import annotations

import json
from copy import deepcopy

import pytest
from p05a4_rehearsal_fixture import REPO, reduced_protocol

from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    _check_producer_slot,
    rehearsal_contract,
    run_diagnostic,
    verify_diagnostic,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import canonical_bytes


@pytest.fixture(scope="module")
def rehearsal():
    protocol = reduced_protocol()
    work = rehearsal_contract(REPO, protocol, "generation")
    events = []
    shards = run_diagnostic(REPO, protocol, work, emit=events.append)
    digest = verify_diagnostic(
        REPO, protocol, work, shards, events=events, emit=lambda _: None
    )
    assert digest == "e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03"
    return protocol, work, shards, events


@pytest.mark.parametrize("field", ["direction", "magnitude"])
def test_regenerating_work_cannot_rebind_freeze(rehearsal, field):
    base, work, shards, events = rehearsal
    protocol = deepcopy(base)
    if field == "direction":
        task = next(
            row
            for bank in protocol.task_bank["banks"]
            if bank["bank_id"] == "application"
            for row in bank["tasks"]
            if row["task_id"] == "application_000"
        )
        task["direction"] = [1.0, 0.0]
    else:
        protocol.config["p04_losses"]["force_magnitude"] = 0.21
    error = "frozen physical protocol"
    with pytest.raises(ValueError, match=error):
        rehearsal_contract(REPO, protocol, "generation")
    with pytest.raises(ValueError, match=error):
        run_diagnostic(REPO, protocol, work, emit=lambda _: None)
    with pytest.raises(ValueError, match=error):
        verify_diagnostic(
            REPO, protocol, work, shards, events=events, emit=lambda _: None
        )


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ("pass_order", "producer pass"),
        ("hold_type", "invalid measured work"),
        ("negative_cells", "invalid measured work"),
        ("witness_counts", "witness replay work"),
    ],
)
def test_ordered_typed_work_receipts(rehearsal, change, error):
    protocol, work, shards, original = rehearsal
    events = deepcopy(original)
    if change == "pass_order":
        first, second = (
            next(i for i, e in enumerate(events) if e.get("phase") == name)
            for name in ("timing_label_allocation", "timing_pass_completed")
        )
        events[first], events[second] = events[second], events[first]
    elif change == "witness_counts":
        event = next(e for e in events if e.get("phase") == "timing_witness_replay")
        event["move_cells_evaluated"] += 1
    else:
        event = next(e for e in events if e.get("phase") == "timing_terminal")
        field = {
            "hold_type": "hold_relaxations_cumulative",
            "negative_cells": "traceback_moves_compared_cumulative",
        }[change]
        event["details"][field] = True if change == "hold_type" else -1
    with pytest.raises(ValueError, match=error):
        verify_diagnostic(
            REPO, protocol, work, shards, events=events, emit=lambda _: None
        )


@pytest.mark.parametrize("objective", ["travel", "load"])
@pytest.mark.parametrize("label", [None, "actuator_input_linear"])
def test_sampled_interpolation_is_bound(rehearsal, objective, label):
    protocol, work, saved, events = rehearsal
    shards = dict(saved)
    primary = json.loads(saved["generation/primary"])
    path = next(
        row["route_witness"]
        for row in primary["rows"]
        if (row["arm_id"], row["domain"], row["objective"])
        == ("fourbar", "historical_b", objective)
    )
    assert path["interpolation"] == "mounted_q_output_linear"
    if label is None:
        del path["interpolation"]
    else:
        path["interpolation"] = label
    shards["generation/primary"] = canonical_bytes(primary)
    with pytest.raises(ValueError, match="physical interpolation"):
        verify_diagnostic(
            REPO, protocol, work, shards, events=events, emit=lambda _: None
        )


@pytest.mark.parametrize(
    "mutation",
    [
        "relaxations",
        "optimistic_increment",
        "edge_scans",
        "cache_evaluations",
        "cache_one_cold",
        "peak",
        "traceback",
    ],
)
def test_impossible_work_remains_rejected_when_pass_and_row_totals_agree(
    rehearsal, mutation
):
    _, work, shards, events = rehearsal
    rows = json.loads(shards["generation/timed"])["rows"]
    row = next(
        deepcopy(row)
        for row in rows
        if row["optimistic_loss"] is not None
        and row["policy"] == "with_waits"
        and (row["status"] == "success") == (mutation == "traceback")
        and (
            mutation not in {"optimistic_increment", "cache_one_cold"}
            or (row["arm_id"], row["domain"]) == ("fourbar", "historical_b")
        )
    )
    stream = [
        deepcopy(event)
        for event in events
        if all(
            event.get(field) == row[field] for field in ("arm_id", "domain", "policy")
        )
    ]
    topology = stream[0]["details"]
    shape = {
        "nodes": topology["node_count"],
        "edges": topology["directed_edges"],
        "cache_bytes": work.producer.cache_bytes,
    }
    _check_producer_slot(row, stream, **shape)
    for event in stream:
        record = event.get("details", {})
        if "attempted_relaxations_cumulative" not in record:
            continue
        if mutation == "relaxations":
            row["attempted_relaxations"] = 0
            record["attempted_relaxations_cumulative"] = 0
            record["hold_relaxations_cumulative"] = 0
        elif mutation == "optimistic_increment":
            certified = stream[2]["details"]
            if (
                event.get("phase") == "timing_terminal"
                or record.get("phase") == "optimistic"
            ):
                increment = topology["minimum_hops"]
                assert stream[-3]["details"]["reachable_states"] > increment + 1
                row["attempted_relaxations"] = (
                    certified["attempted_relaxations_cumulative"] + increment
                )
                record["attempted_relaxations_cumulative"] = row[
                    "attempted_relaxations"
                ]
                record["hold_relaxations_cumulative"] = certified[
                    "hold_relaxations_cumulative"
                ]
        elif mutation == "edge_scans":
            record["edge_scans_cumulative"] = 0
        elif mutation in {"cache_evaluations", "cache_one_cold"}:
            evaluated = int(mutation == "cache_one_cold")
            record["duration_cells_evaluated_cumulative"] = evaluated
            record["duration_cache_hits_cumulative"] = (
                record["duration_cells_requested_cumulative"] - evaluated
            )
        elif mutation == "peak":
            record["cache_peak_bytes"] = work.producer.cache_bytes + 1
        else:
            record["traceback_moves_compared_cumulative"] = 0
            record["traceback_waits_compared_cumulative"] = 0
    with pytest.raises(ValueError, match="impossible producer"):
        _check_producer_slot(row, stream, **shape)
