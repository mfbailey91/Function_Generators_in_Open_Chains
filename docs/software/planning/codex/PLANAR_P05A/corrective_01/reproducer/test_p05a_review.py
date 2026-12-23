"""P05A review regressions against a0b2c27c, designed for the planar worktree.

Run from the root of codex/planar-load-paths with the project test environment:

PYTHONPATH="$PWD/src:$PWD/tests/planar_paths:$PYTHONPATH" \
    python -B -m pytest -q -p no:cacheprovider /path/to/test_p05a_review.py

This file reads the existing smoke evidence and reuses the project's isolated
pytest fixtures. All writes target pytest scratch directories. There are no
production launches, scientific outputs or project-file changes. These tests
assert the desired behavior. A red assertion is intentional evidence of an
open issue on the reviewed revision. Internal imports may need updating if
the corresponding project interfaces change.
"""

import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
import test_p05a_calibration as calibration_tests
import test_p05a_recovery as recovery_tests
from inequality_mechanisms.audits import planar_p05a as registry
from inequality_mechanisms.audits.p05a_calibration import require_independent_phases
from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths.acceptance import _compare
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    _loss_observations,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    reconcile_calibration,
)
from inequality_mechanisms.search.timed_paths_streaming import (
    solve_timed_path_streaming,
)

# Reuse the exact full-inventory and temporary-repository fixtures of the candidate.
inventory = calibration_tests.inventory
isolated = recovery_tests.isolated
ROOT = Path.cwd()


def _reconcile(inventory, rows):
    protocol, binding, _ = inventory
    return reconcile_calibration(
        protocol,
        binding,
        calibration_tests._rows(rows, binding, "generation"),
        calibration_tests._rows(rows, binding, "independent_replay"),
    )


def test_positive_full_inventory(inventory):
    result = _reconcile(inventory, inventory[2])
    assert result["status"] == "pass"
    assert result["inventory"]["valid_unique_attempts"] == 2880
    assert len(result["comparisons"]) == 40


def test_real_p04_incumbents_are_retained_but_never_scored(inventory):
    """Send actual P04 outputs through the same converter, without a new search."""
    tree = ROOT / "results/planar_paths/planar_2r_v1/p04_loss_fixtures_v1/cells"
    archives = sorted(tree.glob("*/*/*/loss.json"))
    assert len(archives) == 12
    # Digests identify the keys for the binding test only. No calibration is executed.
    inputs = {a.key: a.input_sha256 for a in inventory[2]}
    counts = Counter()
    for path in archives:
        raw = json.loads(path.read_bytes())
        primary = [r for r in raw["rows"] if r["scenario"] == "nominal"]
        fixed, timed = _loss_observations(primary, tuple(raw["arm_ids"]))
        batch = CalibrationBatch(
            raw["case_id"], raw["grid_n"], raw["edge_n"], raw["timed_ticks"], True, True
        )
        observation = {
            "case_id": raw["case_id"],
            "bank_id": raw["bank_id"],
            "task_id": raw["task_id"],
            "status": "completed",
            "resolution": {
                "grid_n": batch.grid_n,
                "edge_n_samples": batch.edge_samples,
                "timed_ticks": batch.ticks,
            },
            "route_results": fixed,
            "timed_results": timed,
        }
        for row in bind_batch_attempts(batch, [observation], inputs):
            if row.status == "certified_incumbent":
                assert row.feasible and row.value is None
                assert _compare(row, row, 0.02, 1e-8)[0] == "unavailable_objective"
                counts[row.key.objective] += 1
            else:
                assert row.value is not None
                counts["finite"] += 1
    assert counts == {
        "finite": 207,
        "loss": 3,
        "timed_loss": 3,
        "timed_loss_no_wait": 3,
    }


def test_matching_contradictory_phase_records_must_not_select_a_setting(inventory):
    """Both copies are identical. Only the stated reason conflicts with the cost."""
    rows = [
        replace(a, reason="certified_incumbent") if a.key.timed else a
        for a in inventory[2]
    ]
    assert sum(a.key.timed for a in rows) == 720
    try:
        report = _reconcile(inventory, rows)
    except ValueError:
        return
    assert report["status"] != "pass" and report["selected_setting"] is None, (
        "A finite timed cost cannot certify an incumbent as optimal",
        report["selected_setting"],
    )


def test_recovery_preserves_spending_or_rejects_a_rolled_back_ledger(isolated):
    repo, root, identity = isolated
    run = recovery_tests._RUN
    calls = []

    def read_meter(request):
        calls.append(request.attempt_id)
        return recovery_tests._meter(request)

    with recovery.open_p05a_writer(repo, run, read_meter=read_meter) as writer:
        ledger = root / "resume.json"
        initial = ledger.read_bytes()
        first = writer.begin_attempt(2000)
        receipt = writer.settle_attempt()
        assert receipt.cpu_microseconds == writer.spent_cpu_microseconds == 100

    # This is only the private test directory created by the isolated fixture.
    ledger.write_bytes(initial)
    calls.clear()
    try:
        with recovery.open_p05a_writer(
            repo, run, read_meter=read_meter, expected_identity=identity
        ) as writer:
            charged = writer.spent_cpu_microseconds
            again = writer.begin_attempt(2000)
    except ProductionResumeError:
        return
    assert (
        charged >= receipt.cpu_microseconds and first.attempt_id != again.attempt_id
    ), ("Lost charge and/or reused attempt ID", charged, again.attempt_id, calls)


def test_completed_recovery_can_pass_the_calibration_phase_check(request, monkeypatch):
    """Exercise the handoff from generic custody to phase-specific verification."""
    shards = {
        "generation/first": "cells/a.json",
        "generation/second": "cells/b.json",
        "independent_replay/first": "replay/a.json",
        "independent_replay/second": "replay/b.json",
    }
    monkeypatch.setattr(recovery_tests, "_SHARDS", shards)
    repo, root, identity = request.getfixturevalue("isolated")
    run = recovery_tests._RUN

    def meter(req):
        receipt = recovery_tests._meter(req)
        return (
            receipt
            if req.attempt_id == "attempt_0001"
            else replace(receipt, status="completed")
        )

    with recovery.open_p05a_writer(repo, run, read_meter=meter) as writer:
        writer.begin_attempt(2000)
        writer.publish("generation/first", b"first")
        # Simulate the publisher exiting before the independent charge is settled.
    retained = root / "cells/a.json"
    original = retained.stat().st_ino, retained.read_bytes()
    with recovery.open_p05a_writer(
        repo, run, read_meter=meter, expected_identity=identity
    ) as writer:
        assert writer.spent_cpu_microseconds == 100
        assert "generation/first" not in writer.missing_shards
        writer.begin_attempt(2000)
        writer.publish("generation/second", b"second")
        writer.settle_attempt()
        writer.begin_attempt(2000)
        writer.publish("independent_replay/first", b"first")
        writer.publish("independent_replay/second", b"second")
        writer.settle_attempt()
        writer.seal("completed", "all files published")
    sealed = recovery.verify_sealed_p05a(
        repo, run, expected_identity=identity, read_meter=meter
    )
    assert sealed.status == "completed" and sealed.spent_cpu_microseconds == 300
    assert original == (retained.stat().st_ino, retained.read_bytes())
    # Preserve this scientific check. Implement revalidation before sealing or
    # explicitly reject completion and define a separately admitted successor.
    require_independent_phases(sealed)


def test_old_clock_result_cannot_be_bound_as_five_different_settings(inventory):
    """Pass a real smoke result under newer batch metadata, emulating a stale read."""
    case = "span_j1_095_j2_095"
    path = (
        ROOT
        / "results/planar_paths/planar_2r_v1/p04_loss_fixtures_v1/cells"
        / case
        / "neutral/neutral_001/loss.json"
    )
    raw = json.loads(path.read_bytes())
    nominal = [r for r in raw["rows"] if r["scenario"] == "nominal"]
    _, timed = _loss_observations(nominal, tuple(raw["arm_ids"]))
    old = next(
        r
        for r in timed
        if r["domain"] == "historical_b"
        and r["policy"] == "no_waits"
        and r["arm_id"] == "identity_on_shared_q"
    )
    assert old["ticks"] == old["move_ticks"] == 32 and old["wait_ticks"] == 0
    assert old["status"] == "success"
    rows = list(inventory[2])
    digests = {a.key: a.input_sha256 for a in rows}
    targets = []
    for i, a in enumerate(rows):
        k = a.key
        if (k.case_id, k.task_id, k.arm_id, k.domain_id, k.objective) != (
            case,
            raw["task_id"],
            old["arm_id"],
            old["domain"],
            "timed_loss_no_wait",
        ):
            continue
        level = a.setting
        batch = CalibrationBatch(
            case, level.grid_n, level.edge_samples, level.timed_ticks, False, True
        )
        observation = {
            "case_id": case,
            "bank_id": raw["bank_id"],
            "task_id": raw["task_id"],
            "status": "completed",
            "resolution": {
                "grid_n": batch.grid_n,
                "edge_n_samples": batch.edge_samples,
                "timed_ticks": batch.ticks,
            },
            "route_results": [],
            "timed_results": [old],
        }
        try:
            (bound,) = bind_batch_attempts(batch, [observation], digests)
        except ValueError:
            return
        assert bound.key == k and bound.value == old["loss"]
        targets.append((level.grid_n, level.timed_ticks))
        rows[i] = bound
    assert len(targets) == 5 and all(h != old["ticks"] for _, h in targets)
    try:
        report = _reconcile(inventory, rows)
    except ValueError:
        return
    assert report["status"] != "pass" and report["selected_setting"] is None, (
        "32-tick result reused under new metadata",
        targets,
        report["selected_setting"],
    )


def test_memory_proof_rejects_six_bytes_for_the_entire_process(tmp_path):
    # Use a private Git fixture. Only exercise the memory-proof function.
    root = tmp_path.resolve()
    cfg = json.loads(
        (ROOT / "configs/planar_paths_p05a/p05a_probe_spatial_v1.json").read_bytes()
    )
    run = cfg["run_id"]
    proof_path = registry.P05A_MISSION_REL.parent / "admissions" / f"{run}_memory.json"
    proof = root / proof_path
    proof.parent.mkdir(parents=True)
    names = (
        "lattice_and_connectors",
        "static_and_fixed_route",
        "timing_solver_and_coefficients",
        "native_preparation_temporaries",
        "worker_and_library_baseline",
        "supervisor_and_publication",
    )
    proof.write_text(
        json.dumps(
            {
                "schema_version": "planar.paths.p05a.memory_preflight.v1",
                "run_id": run,
                "study_id": registry.P05A_STUDY_ID,
                "protocol_sha256": registry.P05A_PROTOCOL_SHA256,
                "settings": cfg["settings"],
                "component_upper_bytes": dict.fromkeys(names, 1),
            }
        )
    )
    for args in (
        ["init", "-q"],
        ["add", str(proof_path)],
        ["commit", "-qm", "Isolated memory control"],
    ):
        subprocess.run(
            [
                "git",
                "-C",
                str(root),
                "-c",
                "user.name=Review",
                "-c",
                "user.email=fixture@example.invalid",
                "-c",
                "commit.gpgsign=false",
                *args,
            ],
            check=True,
        )
    cfg["memory_preflight"] = {
        "path": str(proof_path),
        "sha256": hashlib.sha256(proof.read_bytes()).hexdigest(),
    }
    with pytest.raises(registry.RunAdmissionError):
        registry._verify_memory_budget(root, cfg, 2**31)


def test_search_journal_counts_reconstruction_work():
    costs = np.array([[1.0, 10.0], [4.0, 10.0], [4.0, 10.0]])
    visits = []
    journal = []

    def evaluate(ids, duration):
        visits.extend((int(i), duration) for i in ids)
        return costs[ids, duration - 1], np.zeros(len(ids), dtype=bool)

    result = solve_timed_path_streaming(
        3,
        [(0, 1), (0, 2), (2, 1)],
        2,
        0,
        1,
        evaluate,
        wait_loss=[np.inf, 1.0, np.inf],
        cache_bytes=2**24,
        emit=journal.append,
    )
    assert result.status == "success" and result.loss == 2
    key = "duration_cells_evaluated_cumulative"
    assert [item[key] for item in journal if key in item][-1] == len(visits)


def test_zero_motion_still_needs_a_static_effort_certificate(inventory):
    """Boundary control only. Change a private copy of the normalized force."""
    from copy import deepcopy

    from inequality_mechanisms.experiments.planar_paths.loss_study import (
        StreamedTiming,
        evaluate_loss_task,
    )
    from inequality_mechanisms.experiments.v4.integrated_motion import (
        IntegratedMotionTask,
    )
    from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
        load_frozen_v3_6d_registry,
        realize_mounted_cases,
    )
    from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
        arms_for_realized,
    )

    protocol = inventory[0]
    config = deepcopy(protocol.config)
    config["p04_losses"]["force_magnitude"] = 0.501
    example = protocol.task_bank["banks"][0]["tasks"][0]
    task = replace(
        IntegratedMotionTask.from_bank_row(example),
        q_start=(0.0, 0.0),
        q_goal=(0.0, 0.0),
        x_start=(2.0, 0.0),
        x_goal=(2.0, 0.0),
        direction=(0.0, 1.0),
    )
    case = next(
        c
        for c in realize_mounted_cases(load_frozen_v3_6d_registry(repo_root=ROOT))
        if c.case.case_id == "span_j1_145_j2_145"
    )
    key = "identity_on_shared_q"
    arm = arms_for_realized(case, L1=1.0, L2=1.0)[key]
    arrays = {
        "q": np.array([[0.0, 0.0], [0.1, 0.0]]),
        "directed_edges": np.array([[0, 1], [1, 0]]),
        "endpoints": np.array([0, 0]),
        "travel": np.array([[0.1, 0.1]]),
        "b_nodes": np.ones(2, bool),
        "b_edges": np.ones(2, bool),
        "node_valid": np.ones(2, bool),
        "nominal": np.array([[2.0, 2.0]]),
        "node_nominal": np.array([[2.0, 2.0 * np.cos(0.1)]]),
    }
    records = evaluate_loss_task(
        arrays,
        {key: arm},
        task,
        config,
        edge_n=16,
        ticks=128,
        sensitivities=False,
        timelines=False,
        timing_engine=StreamedTiming(),
    )
    assert len(records) == 2
    for row in records:
        assert row["direct_output_linear"]["status"] == "certified_infeasible_effort"
        statuses = [row["status"], *(item["status"] for item in row["timed"].values())]
        assert all(s != "success" for s in statuses), (
            "Static effort 1.002 exceeds 1",
            statuses,
        )
