"""P05A.1 external behavior checks at 834b4169. Run in the planar worktree.

PYTHONPATH="$PWD/tests/planar_paths:$PWD/src:$PYTHONPATH" python -B -m pytest \
    -q -p no:cacheprovider --tb=short /path/to/test_p05a1_review.py

Regression assertions express the desired behavior. No production result is written.
The recovery fixture creates tiny, unrelated Git repositories under pytest's tmp_path.
"""

from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import pytest
import test_p05a_calibration as calibration
import test_p05a_recovery as transaction
from test_p05a1_stationary import _fixture as stationary_fixture
from test_p05a_calibration import inventory as inventory
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths.acceptance import (
    frozen_input_digests,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    _loss_observations,
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    evaluate_loss_task,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import (
    _stationary,
    digest_operands,
)


@pytest.fixture(scope="module")
def probes():
    repo = calibration.REPO
    protocol = calibration.load_p05a_protocol(repo)
    config = deepcopy(protocol.config)
    config["numerics"].update(
        grid_ladder=[5, 9, 17],
        edge_samples_ladder=[2, 4, 8],
        timed_ticks_ladder=[8, 16, 32],
        calibration_reference={"grid_n": 5, "edge_samples": 4, "timed_ticks": 16},
    )
    small = replace(protocol, config=config)
    inputs = frozen_input_digests(small)

    def solve(span):
        return run_calibration_probe(
            repo,
            small,
            f"span_j1_{span}_j2_{span}",
            "neutral",
            "neutral_000",
            grid_n=5,
            edge_n=4,
            ticks=16,
            emit=lambda _: None,
        )

    def bind(raw):
        batch = CalibrationBatch(raw["case_id"], 5, 4, 16, True, True)
        return tuple(bind_batch_attempts(batch, [raw], inputs, protocol=small))

    return solve("095"), solve("145"), bind


def test_real_controls_and_nonzero_wrong_clock(probes):
    a, b, bind = probes
    for control in (a, b):
        rows = bind(control)
        assert len(rows) == 30
        assert sum(r.key.timed and r.status == "success" for r in rows) == 12
    wrong = deepcopy(a)
    wrong["timed_results"][0]["ticks"] = 15
    with pytest.raises(ValueError, match="measured horizon"):
        bind(wrong)


def test_different_case_cannot_inherit_a_solved_graph(probes):
    a, b, bind = probes
    left, right = bind(a), bind(b)
    assert a["measured_graph"]["sha256"] != b["measured_graph"]["sha256"]
    result = next(r for r in left if r.key.timed and "fourbar" in r.key.arm_id)
    key = replace(result.key, case_id=b["case_id"])
    target = next(r for r in right if r.key == key)
    assert result.value != pytest.approx(target.value)
    changed = deepcopy(a)
    changed["case_id"] = b["case_id"]
    try:
        rows = bind(changed)
    except ValueError:
        return
    stale = next(r for r in rows if r.key == key)
    pytest.fail(
        f"Relabeled {len(rows)} results. {key} has {stale.value} "
        f"versus native {target.value}. Nodes {a['measured_graph']['node_count']} "
        f"versus {b['measured_graph']['node_count']}."
    )


def test_distinct_directed_edges_cannot_all_be_edge_zero(probes):
    a, _, bind = probes
    changed = deepcopy(a)
    steps = changed["timed_results"][0]["steps"]
    assert len({(s["source"], s["target"]) for s in steps}) > 1
    assert all(s["edge_index"] is not None for s in steps)
    for step in steps:
        step["edge_index"] = 0
    with pytest.raises(ValueError):
        bind(changed)


def test_moving_rows_cannot_claim_zero_measured_ticks(probes):
    a, _, bind = probes
    changed = deepcopy(a)
    assert changed["task"]["q_start"] != changed["task"]["q_goal"]
    for row in changed["timed_results"]:
        row.update(ticks=0, stationary_point=None)
    try:
        rows = bind(changed)
    except ValueError:
        return
    n = sum(r.key.timed and r.status == "success" for r in rows)
    pytest.fail(
        f"Zero horizon accepted for {n} moving results. "
        f"Reduced rows unchanged = {rows == bind(a)}"
    )


@pytest.mark.parametrize(
    ("objective", "measurement"), [("travel", "travel"), ("load", "capacity")]
)
def test_score_must_agree_with_primary_measurement(probes, objective, measurement):
    a, _, bind = probes
    changed = deepcopy(a)
    row = next(r for r in changed["route_results"] if r["objective"] == objective)
    assert row["value"] == row[measurement] and row["value"] != 1234.5
    row["value"] = 1234.5
    try:
        rows = bind(changed)
    except ValueError:
        return
    got = next(
        r
        for r in rows
        if r.key.objective == objective
        and r.key.arm_id == row["arm_id"]
        and r.key.domain_id == row["domain"]
    )
    assert got.value == pytest.approx(row[measurement])


def test_fixed_feed_success_requires_valid_effort_bounds(probes):
    a, _, bind = probes
    changed = deepcopy(a)
    row = next(r for r in changed["route_results"] if r["objective"] == "loss")
    assert row["status"] == "success" and max(row["route_witness"]["effort_upper"]) <= 1
    row["route_witness"]["effort_upper"] = [999.0, 999.0]
    with pytest.raises(ValueError):
        bind(changed)


@pytest.mark.parametrize("case", ["control", "contradictory_load", "zero_moving_clock"])
def test_two_phase_calibration(inventory, case):
    protocol, binding, attempts = inventory
    phases = [
        calibration._rows(protocol, attempts, binding, phase)
        for phase in ("generation", "independent_replay")
    ]
    for phase in phases:
        count = 0
        timed_count = 0
        for row in phase:
            if row["attempt"]["setting"]["timed_ticks"] is not None:
                timed_count += 1
                execution = row["execution"]
                assert execution["task"]["q_start"] != execution["task"]["q_goal"]
                if case == "zero_moving_clock":
                    w = execution["witness"]
                    w.update(ticks=0, stationary_point=None)
                    execution["witness_sha256"] = digest_operands(w)
            if row["attempt"]["key"]["objective"] != "load":
                continue
            count += 1
            w = row["execution"]["witness"]
            assert w["value"] == 1.0
            capacity = 0.5 if case == "contradictory_load" else 1.0
            w.update(
                demand=1 / capacity,
                capacity=capacity,
                capacity_status="finite",
                safe_request_load=capacity,
            )
            row["execution"]["witness_sha256"] = digest_operands(w)
        assert count == timed_count == 720
    try:
        report = calibration.reconcile_calibration(protocol, binding, *phases)
    except ValueError:
        if case != "control":
            return
        raise
    if case != "control":
        assert report["selected_setting"] is None and report["status"] != "pass", (
            report["status"],
            report["inventory"]["valid_unique_attempts"],
            report["selected_setting"],
        )
    else:
        assert report["inventory"]["valid_unique_attempts"] == 2880
        assert report["status"] == "pass"


@pytest.mark.parametrize("force", [0.25, 0.5, 0.501])
def test_stationary_writer_and_checker_agree(force):
    q, arm, task, arrays, cfg = stationary_fixture(force)
    records = evaluate_loss_task(
        arrays,
        {arm.mechanism_id: arm},
        task,
        cfg,
        edge_n=16,
        ticks=128,
        sensitivities=False,
        timelines=True,
        timing_engine=StreamedTiming(),
    )
    fixed, timed = _loss_observations(records, (arm.mechanism_id,), q=arrays["q"])
    assert len(fixed) == 2 and len(timed) == 4
    graph = {"start": 0, "goal": 0}
    observation = {
        "q_start": list(q),
        "q_goal": list(q),
        "direction": list(task.direction),
    }
    for row in [*timed, *fixed]:
        _stationary(row, graph, observation, SimpleNamespace(config=cfg))


def test_sealed_verification_survives_git_clone(isolated):
    repo, root, identity = isolated
    run = transaction._RUN

    def meter(req):
        return replace(transaction._meter(req), status="completed")

    with recovery.open_p05a_writer(repo, run, read_meter=meter) as w:
        w.begin_attempt(2000)
        w.publish("first", b"first")
        w.publish("second", b"second")
        w.settle_attempt()
        w.seal("completed", "complete")
    transaction._git(repo, "add", ".")
    transaction._git(repo, "commit", "-qm", "separately publish results")
    assert (
        recovery.verify_sealed_p05a(
            repo, run, expected_identity=identity, read_meter=meter
        ).status
        == "completed"
    )
    clone = repo.parent / "fresh"
    transaction._git(repo, "clone", "-q", "--no-local", str(repo), str(clone))
    a, b = (
        transaction._snapshot(root),
        transaction._snapshot(clone / root.relative_to(repo)),
    )
    assert {k: v[-1] for k, v in a.items()} == {k: v[-1] for k, v in b.items()}
    assert a["cells/first.json"][0] != b["cells/first.json"][0]
    assert (
        recovery.verify_sealed_p05a(
            clone, run, expected_identity=identity, read_meter=meter
        ).status
        == "completed"
    )


@pytest.mark.parametrize(
    "both", [False, True], ids=["ledger_only", "journal_and_ledger"]
)
def test_rollback_cannot_reissue_a_charged_attempt(isolated, both):
    repo, root, identity = isolated
    run = transaction._RUN
    calls = []

    def meter(req):
        calls.append(req)
        return transaction._meter(req)

    with recovery.open_p05a_writer(repo, run, read_meter=meter) as w:
        files = [root / "resume.json"]
        if both:
            files.append(root / "attempt_journal.jsonl")
        initial = {p: p.read_bytes() for p in files}
        first = w.begin_attempt(2000)
        assert w.settle_attempt().cpu_microseconds == 100
    for path, data in initial.items():
        path.write_bytes(data)
    calls.clear()
    before = transaction._snapshot(root)
    try:
        with recovery.open_p05a_writer(
            repo, run, read_meter=meter, expected_identity=identity
        ) as w:
            if w.spent_cpu_microseconds >= 100:
                return
            second = w.begin_attempt(2000)
            pytest.fail(
                f"Spent {w.spent_cpu_microseconds} us, meter lookups {len(calls)}, "
                f"issued {second.attempt_id}, identical request = {first == second}"
            )
    except recovery.ProductionResumeError:
        assert transaction._snapshot(root) == before
