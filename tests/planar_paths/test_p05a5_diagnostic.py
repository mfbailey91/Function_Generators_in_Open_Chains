"""Diagnostic readback binds trusted inputs and complete typed producer work."""

from __future__ import annotations

from copy import deepcopy

import pytest
from p05a4_rehearsal_fixture import REPO, reduced_protocol

from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    rehearsal_contract,
    run_diagnostic,
    verify_diagnostic,
)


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
