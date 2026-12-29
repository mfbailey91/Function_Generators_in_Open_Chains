"""Dispatch and witness checks on isolated small graphs, never study slots."""

import json
from copy import deepcopy
from pathlib import Path

import pytest

from inequality_mechanisms.experiments.planar_paths import (
    calibration_probe,
    finite_solver,
)
from inequality_mechanisms.experiments.planar_paths.finite_roster import (
    B_TASK,
    CASES,
    R_TASKS,
    batch_plan,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    canonical_bytes,
    digest_operands,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)

REPO = Path(__file__).resolve().parents[2]
PHASES = "generation", "independent_replay"


@pytest.fixture(scope="module")
def protocol():
    return load_p05a_protocol(REPO)


def test_exact_batch_plans_and_distinct_timing_contracts():
    assert batch_plan("B") == ((65, 32, 256, B_TASK[0]), (65, 32, 128, B_TASK[0]))
    assert batch_plan("R") == tuple(
        (grid, edge, None, case)
        for grid, edge in ((33, 16), (65, 16), (65, 32))
        for case in CASES
    )
    assert len(batch_plan("R")) * len(R_TASKS) * 18 == 1296
    with pytest.raises(ValueError, match="unknown"):
        batch_plan("v6")
    with pytest.raises(ValueError, match="source and deployment"):
        finite_solver.timing_contracts(REPO)
    with pytest.raises(ValueError, match="source and deployment"):
        next(finite_solver.iter_batches(REPO, "R", PHASES[0], print))

    pins = dict(source_revision="a" * 40, execution_sha256="b" * 64)
    scopes = finite_solver.timing_contracts(REPO, **pins)
    assert tuple(scopes) == PHASES
    digests = set()
    for phase, items in scopes.items():
        assert list(items) == ["256", "128"]
        for horizon, c in items.items():
            digests.add(digest_operands(c))
            assert c["phase"] == phase and c["shape"] == (65, 32, int(horizon))
            assert c["graph_sha256"] == finite_solver._V6.source_sha256
            assert c["max_attempts"] == 1 and c["task"] == B_TASK
            assert c["max_total_cells"] == 12 * (
                c["producer"]["max_duration_cells"]
                + c["verifier"]["max_transition_cells"]
            )
    assert len(digests) == 4


@pytest.mark.parametrize(
    "study,grid,edge,ticks,primary,timed",
    [
        ("B", 65, 32, 512, False, True),
        ("B", 129, 32, 256, False, True),
        ("B", 65, 32, 256, True, True),
        ("B", 65, 32, 256, True, False),
        ("B", 65, 32, 256, False, True),  # missing contract
        ("R", 65, 32, 256, True, False),
        ("R", 65, 32, None, True, True),
        ("R", 33, 32, None, True, False),
        (None, 33, 16, 256, True, False),  # legacy single-axis rule remains strict
    ],
)
def test_dispatch_rejects_before_cold_lattice(
    protocol, monkeypatch, study, grid, edge, ticks, primary, timed
):
    def fail(*args, **kwargs):
        pytest.fail("unexpected lattice construction")

    monkeypatch.setattr(calibration_probe, "_cold_lattice", fail)
    with pytest.raises(ValueError):
        next(
            calibration_probe.iter_calibration_case(
                REPO,
                protocol,
                B_TASK[0],
                grid_n=grid,
                edge_n=edge,
                ticks=ticks,
                include_primary=primary,
                include_timed=timed,
                finite_family=study,
                emit=fail,
            )
        )


def test_reject_expanded_arm_set_before_lattice(protocol, monkeypatch):
    spec = batch_plan("B")[0]
    grid, edge, ticks, case = spec
    work = finite_solver._work(PHASES[0], spec, False, ("a" * 40, "b" * 64))
    foreign = deepcopy(protocol)
    foreign.config["matrix"]["arm_ids"].append("extra")

    def fail(*args, **kwargs):
        pytest.fail("unexpected lattice construction")

    monkeypatch.setattr(calibration_probe, "_cold_lattice", fail)
    with pytest.raises(ValueError, match="registered roster"):
        next(
            calibration_probe.iter_calibration_case(
                REPO,
                foreign,
                case,
                grid_n=grid,
                edge_n=edge,
                ticks=ticks,
                include_primary=False,
                include_timed=True,
                finite_family="B",
                work_contracts={B_TASK: work},
                emit=fail,
            )
        )


def test_frozen_dispatch_before_lattice_and_solver(protocol, monkeypatch):
    actual = []

    class SelectionObserved(Exception):
        pass

    def stop(*args, **kwargs):
        raise SelectionObserved

    original = calibration_probe.IntegratedMotionTask.from_bank_row

    def capture(row):
        actual.append(row["task_id"])
        return original(row)

    monkeypatch.setattr(
        calibration_probe.IntegratedMotionTask, "from_bank_row", staticmethod(capture)
    )
    monkeypatch.setattr(calibration_probe, "_cold_lattice", stop)
    for study in ("B", "R"):
        for spec in batch_plan(study):
            actual.clear()
            grid, edge, ticks, case = spec
            work = (
                None
                if study == "R"
                else {
                    B_TASK: finite_solver._work(
                        PHASES[0], spec, False, ("a" * 40, "b" * 64)
                    )
                }
            )
            with pytest.raises(SelectionObserved):
                next(
                    calibration_probe.iter_calibration_case(
                        REPO,
                        protocol,
                        case,
                        grid_n=grid,
                        edge_n=edge,
                        ticks=ticks,
                        include_primary=study == "R",
                        include_timed=study == "B",
                        finite_family=study,
                        work_contracts=work,
                        emit=print,
                    )
                )
            expected = [B_TASK[2]] if study == "B" else [task for _, task in R_TASKS]
            assert sorted(actual) == sorted(expected)


@pytest.fixture(scope="module")
def reduced_b():
    events = []
    batches = list(
        finite_solver.iter_batches(REPO, "B", PHASES[0], events.append, fixture=True)
    )
    return batches, events


def test_actual_timing_dispatch_and_independent_reader(reduced_b):
    batches, events = reduced_b
    assert [b["timed_ticks"] for b in batches] == [16, 8]
    assert (
        sum(
            e["event"] == "stage_completed" and e["phase"] == "cold_lattice"
            for e in events
        )
        == 2
    )
    assert not any(e.get("phase") == "sampled_travel_load" for e in events)
    for b in batches:
        (obs,) = b["observations"]
        assert obs["task_id"] == B_TASK[2] and obs["route_results"] == []
        assert len(obs["timed_results"]) == 12 and len(obs["attempts"]) == 12
    proofs = [e for e in events if e["event"] == "p05a_timing_proof"]
    assert len(proofs) == 24
    assert len({(e["horizon"], digest_operands(e["key"])) for e in proofs}) == 24
    contracts = finite_solver.timing_contracts(REPO, fixture=True)
    for e in proofs:
        assert e["complete"] and not e["reused"] and not e["sealed_readback"]
        assert e["contract_sha256"] == digest_operands(
            contracts[PHASES[0]][str(e["horizon"])]
        )
    fresh = []
    replay = list(
        finite_solver.iter_batches(REPO, "B", PHASES[1], fresh.append, fixture=True)
    )
    assert canonical_bytes(batches) == canonical_bytes(replay)
    read = []
    for phase, source in zip(PHASES, (batches, replay), strict=True):
        for batch in source:
            assert (
                finite_solver.verify_batch(
                    REPO,
                    "B",
                    phase,
                    json.loads(canonical_bytes(batch)),
                    read.append,
                    fixture=True,
                )
                == 12
            )
    assert all(e["sealed_readback"] for e in read)
    assert (
        len(
            {
                (e["diagnostic_phase"], e["horizon"], digest_operands(e["key"]))
                for e in read
                if e["event"] == "p05a_timing_proof"
            }
        )
        == 48
    )


def test_timing_witness_mutations(reduced_b, protocol, monkeypatch):
    batches, _ = reduced_b
    monkeypatch.setattr(finite_solver, "load_p05a_protocol", lambda _: protocol)
    for issue in (
        "foreign_clock",
        "foreign_family",
        "extra",
        "duplicate",
        "endpoint",
        "horizon",
        "missing_step",
        "altered_graph",
        "power",
        "missing_arm",
    ):
        batch = deepcopy(batches[0])
        obs = batch["observations"][0]
        rows = obs["timed_results"]
        row = next(r for r in rows if r["status"] == "success" and r["steps"])
        if issue == "foreign_clock":
            batch["timed_ticks"] = 512
        if issue == "foreign_family":
            obs["route_results"].append(row)
        if issue == "extra":
            rows.append(row)
        if issue == "duplicate":
            rows[1] = rows[0]
        if issue == "endpoint":
            obs["task"]["q_goal"] = (0.0, 0.0)
        if issue == "horizon":
            row["ticks"] = 8
        if issue == "missing_step":
            row["steps"].pop()
        if issue == "altered_graph":
            obs["measured_graph"]["sha256"] = "b" * 64
        if issue == "power":
            row["copper"] += 0.1
        if issue == "missing_arm":
            rows.pop()
        with pytest.raises(ValueError):
            finite_solver.verify_batch(
                REPO, "B", PHASES[0], batch, lambda _: None, fixture=True
            )


def test_actual_primary_only_dispatch_and_reader(monkeypatch):
    events = []

    def fail(*args, **kwargs):
        pytest.fail("R must not submit a timed solve")

    monkeypatch.setattr(finite_solver, "_work", fail)
    monkeypatch.setattr(calibration_probe, "StreamedTiming", fail)
    (batch,) = finite_solver.iter_batches(
        REPO, "R", PHASES[0], events.append, fixture=True
    )
    assert batch["timed_ticks"] is None
    (obs,) = batch["observations"]
    assert len(obs["route_results"]) == 18 and obs["timed_results"] == []
    assert len(batch["controls"][0]["bundles"]) == 6
    assert all(
        e["event"] != "p05a_timing_proof"
        and not e.get("phase", "").startswith("timing_")
        for e in events
    )
    assert (
        finite_solver.verify_batch(
            REPO,
            "R",
            PHASES[0],
            json.loads(canonical_bytes(batch)),
            events.append,
            fixture=True,
        )
        == 18
    )
    batch["controls"].clear()
    with pytest.raises(ValueError, match="control inventory"):
        finite_solver.verify_batch(
            REPO, "R", PHASES[0], batch, events.append, fixture=True
        )
