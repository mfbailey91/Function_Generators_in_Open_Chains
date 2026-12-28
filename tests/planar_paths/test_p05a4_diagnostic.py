"""Single-task diagnostic readback and rejection controls. No campaign writes."""

import json
from copy import deepcopy
from dataclasses import replace

import pytest
from test_p05a2_graph import REPO
from test_p05a3_physics import small_protocol as small_protocol

from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    DiagnosticIncomplete,
    rehearsal_contract,
    run_diagnostic,
    verify_diagnostic,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import canonical_bytes


@pytest.fixture(scope="module")
def diagnostic(small_protocol):
    events = []
    work = rehearsal_contract(REPO, small_protocol, "generation")
    shards = run_diagnostic(REPO, small_protocol, work, emit=events.append)
    return work, shards, events


def test_reduced_observation_uses_independent_work_events(small_protocol, diagnostic):
    work, shards, events = diagnostic
    proofs = []
    digest = verify_diagnostic(
        REPO, small_protocol, work, shards, events=events, emit=proofs.append
    )
    assert len(digest) == 64
    assert [
        len(json.loads(shards[f"generation/{k}"])["rows"]) for k in ("primary", "timed")
    ] == [18, 12]
    assert all(b"elapsed_wall_seconds" not in data for data in shards.values())
    assert sum(e["event"] == "p05a_timing_proof" for e in proofs) == 12
    assert len([e for e in events if e.get("phase") == "timing_terminal"]) == 12


@pytest.mark.parametrize(
    "fault",
    [
        "omit",
        "duplicate",
        "counter",
        "work",
        "phase",
        "duplicate_event",
        "cross_run",
        "missing_proof",
        "understated_proof",
        "cost",
    ],
)
def test_reject_partial_or_forged_observations(small_protocol, diagnostic, fault):
    work, saved, collected = diagnostic
    shards, events = dict(saved), deepcopy(collected)
    primary = json.loads(shards["generation/primary"])
    timed = json.loads(shards["generation/timed"])
    terminals = [e for e in events if e.get("phase") == "timing_terminal"]
    if fault == "omit":
        primary["rows"].pop()
    if fault == "duplicate":
        primary["rows"][-1] = primary["rows"][0]
    if fault == "counter":
        terminals[0]["details"]["attempted_relaxations_cumulative"] += 1
    if fault == "work":
        timed["rows"][0]["attempted_relaxations"] += 1
    if fault == "phase":
        primary["phase"] = "independent_replay"
    if fault == "duplicate_event":
        events.append(terminals[0])
    if fault == "cross_run":
        terminals[0]["contract_sha256"] = "0" * 64
    if fault == "missing_proof":
        events.remove(next(e for e in events if e["event"] == "p05a_timing_proof"))
    if fault == "understated_proof":
        next(e for e in events if e["event"] == "p05a_timing_proof")[
            "evaluated_cells"
        ] = 0
    if fault == "cost":
        row = next(r for r in primary["rows"] if r["objective"] == "loss")
        row["direct_output_linear"]["loss"] = 999
    shards["generation/primary"] = canonical_bytes(primary)
    shards["generation/timed"] = canonical_bytes(timed)
    with pytest.raises(ValueError):
        verify_diagnostic(
            REPO, small_protocol, work, shards, events=events, emit=lambda _: None
        )


def test_reduced_only_scope(small_protocol, diagnostic):
    work, _, _ = diagnostic
    with pytest.raises(ValueError, match="shape"):
        run_diagnostic(
            REPO,
            small_protocol,
            replace(work, shape=(65, 32, 512)),
            emit=lambda _: None,
        )
    with pytest.raises(ValueError, match="source"):
        run_diagnostic(
            REPO,
            small_protocol,
            replace(work, source_revision="0" * 40),
            emit=lambda _: None,
        )
    with pytest.raises(ValueError, match="graph"):
        run_diagnostic(
            REPO,
            small_protocol,
            replace(work, graph_sha256="a" * 64),
            emit=lambda _: None,
        )


def test_producer_stop_is_incomplete(small_protocol, diagnostic):
    work, _, _ = diagnostic
    small = replace(work, producer=replace(work.producer, max_duration_cells=1))
    events = []
    with pytest.raises(DiagnosticIncomplete, match="producer"):
        run_diagnostic(REPO, small_protocol, small, emit=events.append)
    assert any(e.get("event") == "p05a_incomplete" for e in events)
