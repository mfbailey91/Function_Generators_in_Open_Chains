"""External review controls for the reduced, unfunded P05A.4 adapter."""

import json
from copy import deepcopy

import pytest
from p05a4_rehearsal_fixture import REPO, reduced_protocol
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    rehearsal_contract,
    run_diagnostic,
    verify_diagnostic,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import canonical_bytes


def read(protocol, work, shards, events):
    return verify_diagnostic(
        REPO, protocol, work, shards, events=events, emit=lambda _: None
    )


def generate(protocol):
    events = []
    work = rehearsal_contract(REPO, protocol, "generation")
    shards = run_diagnostic(REPO, protocol, work, emit=events.append)
    return protocol, work, shards, events


@pytest.fixture(scope="module")
def control():
    return generate(reduced_protocol())


def test_review_control(control):
    p, work, shards, events = control
    assert len(json.loads(shards["generation/primary"])["rows"]) == 18
    assert len(json.loads(shards["generation/timed"])["rows"]) == 12
    assert (
        read(*control)
        == "e4714cc597f974f5c420ed40654c46686d2cdc768cc1aab5cfa6623fb01bfe03"
    )
    print("canonical", p.digest, work.graph_sha256, len(events))


@pytest.mark.parametrize("change", ["direction", "magnitude"])
def test_pinned_input_must_survive_regenerated_contract(control, change):
    p = deepcopy(control[0])
    task = next(
        t
        for b in p.task_bank["banks"]
        if b["bank_id"] == "application"
        for t in b["tasks"]
        if t["task_id"] == "application_000"
    )
    assert (
        task["direction"] == [0, 1]
        and p.config["p04_losses"]["force_magnitude"] == 0.25
    )
    if change == "direction":
        task["direction"] = [1.0, 0.0]
    else:
        p.config["p04_losses"]["force_magnitude"] = 0.21
    assert p.digest == control[0].digest
    assert p.task_bank["sha256"] == control[0].task_bank["sha256"]
    try:
        data = generate(p)
        result = read(*data)
    except ValueError as error:
        print("rejected changed input", change, error)
        return
    print(
        "accepted",
        change,
        "graph",
        data[1].graph_sha256,
        "rows",
        [len(json.loads(v)["rows"]) for v in data[2].values()],
        "digest",
        result,
    )
    with pytest.raises(ValueError):
        read(control[0], *data[1:])
    pytest.fail(
        "the writer and reader accepted a changed physical input under the frozen identity"
    )


@pytest.mark.parametrize(
    "change",
    [
        "omit_passes",
        "negative_hold",
        "zero_cells",
        "joint_relaxations",
        "terminal_only_control",
    ],
)
def test_producer_event_consistency(control, change):
    p, work, saved, source = control
    events = deepcopy(source)
    shards = dict(saved)
    terminal = next(e for e in events if e.get("phase") == "timing_terminal")
    d = terminal["details"]
    k = "attempted_relaxations_cumulative"
    previous = [
        (e.get("phase"), e.get("details", {}).get(k))
        for e in events[: events.index(terminal)]
        if all(
            e.get(field) == terminal[field] for field in ("arm_id", "domain", "policy")
        )
    ]
    print("terminal", d[k], "pass records", previous)
    if change == "omit_passes":
        events = [
            e
            for e in events
            if e.get("phase") == "timing_terminal"
            or e.get("event") == "p05a_timing_proof"
        ]
        print("retained", len(events), "of", len(source))
    if change == "negative_hold":
        d["hold_relaxations_cumulative"] = -1
    if change == "zero_cells":
        assert d["duration_cells_evaluated_cumulative"] > 0
        for name in [
            "duration_cells_evaluated_cumulative",
            "duration_cells_requested_cumulative",
            "duration_cache_hits_cumulative",
        ]:
            d[name] = 0
    if change in ("joint_relaxations", "terminal_only_control"):
        d[k] -= 1
        if change == "joint_relaxations":
            selection = json.loads(shards["generation/timed"])
            row = next(
                r
                for r in selection["rows"]
                if all(
                    r[field] == terminal[field]
                    for field in ("arm_id", "domain", "policy")
                )
            )
            assert row["attempted_relaxations"] == d[k] + 1
            row["attempted_relaxations"] = d[k]
            shards["generation/timed"] = canonical_bytes(selection)
    with pytest.raises(ValueError):
        result = read(p, work, shards, events)
        print("accepted", change, result)
