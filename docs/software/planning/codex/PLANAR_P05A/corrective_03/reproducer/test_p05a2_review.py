"""External checks of the P05A.2 candidate at 588d253a.

Use the project test environment from the root of the planar checkout.
PYTHONPATH="$PWD/tests/planar_paths:$PWD/src:$PYTHONPATH" python -B -m pytest -q \
    -p no:cacheprovider --tb=short /path/to/test_p05a2_review.py

Assertions express desired behavior. The calibration is synthetic, the small
solver probes are test fixtures, and all publication is in isolated Git repos.
"""

import json
from copy import deepcopy
from dataclasses import replace

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_graph import CASE_095, REPO
from test_p05a2_graph import graphs as graphs
from test_p05a2_portable_recovery import _completed
from test_p05a_calibration import _rows, reconcile_calibration
from test_p05a_calibration import inventory as inventory
from test_p05a_recovery import _RUN, _git, _snapshot
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    CalibrationBatch,
    bind_batch_attempts,
)
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_operands import digest_operands


def _report_failure(w):
    w.update(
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
    w["reachability"].update(
        reason="proven_constraint_failure",
        certified_exact_horizon=False,
        optimistic_exact_horizon=False,
    )


@pytest.mark.parametrize("mutation", ["control", "erase", "copy_no_wait"])
def test_native_policy_pair(graphs, mutation):
    obs = deepcopy(graphs.reference)

    def matching(row):
        return (
            row["arm_id"] == "identity_on_shared_q" and row["domain"] == "historical_b"
        )

    pair = {row["policy"]: row for row in obs["timed_results"] if matching(row)}
    allowed, excluded = pair["with_waits"], pair["no_waits"]
    assert allowed["status"] == excluded["status"] == "success"
    assert allowed["loss"] < excluded["loss"]
    known_cost = allowed["loss"]
    if mutation == "erase":
        _report_failure(allowed)
    if mutation == "copy_no_wait":
        allowed.update(deepcopy(excluded), policy="with_waits")
    try:
        rows = graphs.bind(obs)
    except ValueError:
        if mutation == "control":
            raise
        return
    assert len(rows) == 30
    result = next(
        a
        for a in rows
        if a.key.arm_id == allowed["arm_id"]
        and a.key.domain_id == allowed["domain"]
        and a.key.objective == "timed_loss"
    )
    if (
        mutation != "control"
        and result.status != "success"
        and result.feasible is not False
        and result.value is None
    ):
        return
    assert result.status == "success" and result.value == pytest.approx(
        known_cost, rel=1e-12
    ), (result, known_cost)


def test_physical_failure_cannot_override_graph_shortage(graphs):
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

    def bind():
        return tuple(
            bind_batch_attempts(
                CalibrationBatch(CASE_095, 5, 4, 1, True, True),
                [obs],
                graphs.input_digests,
                protocol=small,
                resolve_graph=ExpectedGraphCache(REPO, small),
            )
        )

    w = obs["timed_results"][0]

    def find(rows):
        return next(
            r
            for r in rows
            if r.key.arm_id == w["arm_id"]
            and r.key.domain_id == w["domain"]
            and r.key.objective == "timed_loss"
        )

    assert w["policy"] == "with_waits"
    assert w["reachability"]["optimistic_minimum_hops"] == 3
    assert w["reachability"]["reason"] == "structural_tick_shortage"
    assert find(bind()).status == "structural_resolution_failure"
    w["reachability"]["reason"] = "proven_constraint_failure"
    try:
        result = find(bind())
    except ValueError:
        return
    assert result.status == "structural_resolution_failure"


@pytest.mark.parametrize(
    "corrupt", [False, True], ids=["control", "350_contradictions"]
)
def test_two_phase_timing_selection(inventory, corrupt):
    protocol, binding, attempts = inventory
    phases = [
        _rows(protocol, attempts, binding, phase)
        for phase in ("generation", "independent_replay")
    ]
    for rows in phases:
        kept = {}
        changed = 0

        def slot(key, setting):
            fields = ("case_id", "bank_id", "task_id", "arm_id", "domain_id")
            return tuple(key[f] for f in fields), tuple(sorted(setting.items()))

        no_wait = {
            slot(r["attempt"]["key"], r["attempt"]["setting"])
            for r in rows
            if r["attempt"]["key"]["objective"] == "timed_loss_no_wait"
            and r["attempt"]["status"] == "success"
        }
        assert len(no_wait) == 360
        for row in rows:
            r = row["attempt"]
            k = r["key"]
            if not corrupt or k["objective"] != "timed_loss":
                continue
            if kept.setdefault(k["domain_id"], k) == k:
                continue
            assert slot(k, r["setting"]) in no_wait and r["status"] == "success"
            r.update(
                status="infeasible",
                feasible=False,
                value=None,
                reason="proven_constraint_failure",
            )
            e = row["execution"]
            _report_failure(e["witness"])
            e["witness"]["reachability"].update(
                optimistic_minimum_hops=1, structurally_eligible_edges=1
            )
            e["witness_sha256"] = digest_operands(e["witness"])
            changed += 1
        assert changed == (350 if corrupt else 0)
    try:
        report = reconcile_calibration(protocol, binding, *phases)
    except ValueError:
        if corrupt:
            return
        raise
    if corrupt:
        assert report["selected_setting"] is None and report["status"] != "pass", (
            report["status"],
            report["inventory"]["valid_statuses"],
            report["selected_setting"],
        )
    else:
        assert (
            report["status"] == "pass"
            and report["inventory"]["valid_unique_attempts"] == 2880
        )
        assert report["selected_setting"] == {
            "grid_n": 65,
            "edge_samples": 32,
            "timed_ticks": None,
        }


def test_conflicting_fixed_feed_path_aliases(graphs):
    obs = deepcopy(graphs.reference)
    path = next(r for r in obs["route_results"] if r["objective"] == "loss")[
        "route_witness"
    ]
    assert "nodes" not in path
    path["nodes"] = path["path"]
    path["path"] = [1234567, 7654321]
    with pytest.raises(ValueError):
        graphs.bind(obs)


@pytest.mark.parametrize("reencode", [False, True])
def test_supervisor_rejects_conflicting_seal_across_checkouts(isolated, reencode):
    repo, root, identity = isolated
    clone = repo.parent / "other_checkout"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    clone_root = clone / root.relative_to(repo)
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    kwargs = dict(read_meter=_completed, supervisor=supervisor)
    with recovery.open_p05a_writer(clone, _RUN, **kwargs):
        pass
    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as w:
        w.begin_attempt(2000)
        w.publish("first", b"one")
        w.publish("second", b"two")
        w.settle_attempt()
        w.seal("completed", "done")
    receipt = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **kwargs
    )
    if reencode:
        genesis = json.loads((clone_root / "resume.json").read_bytes())
        genesis["p05a"]["limits"]["max_attempts"] = float(
            genesis["p05a"]["limits"]["max_attempts"]
        )
        (clone_root / "resume.json").write_bytes(recovery._bytes(genesis))
        (clone_root / "attempt_journal.jsonl").write_bytes(
            recovery._bytes(recovery._journal_header(genesis))
        )
    before = _snapshot(clone_root)
    try:
        with recovery.open_p05a_writer(
            clone, _RUN, expected_identity=identity, **kwargs
        ) as w:
            assert w.spent_cpu_microseconds == 0
            w.begin_attempt(2000)
            w.publish("first", b"other result")
            w.publish("second", b"two")
            w.settle_attempt()
            w.seal("completed", "done")
    except recovery.ProductionResumeError:
        assert _snapshot(clone_root) == before
        return
    second = recovery.verify_sealed_p05a(
        clone, _RUN, expected_identity=identity, **kwargs
    )
    assert receipt == recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **kwargs
    )
    assert second.identity == receipt.identity == identity
    assert second.manifest_sha256 == receipt.manifest_sha256, (
        "Two verified manifests for one run",
        receipt.read_shard("first"),
        second.read_shard("first"),
    )


@pytest.mark.parametrize("rollback", [False, True])
def test_settlement_requires_the_original_publication_snapshot(isolated, rollback):
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    args = dict(supervisor=supervisor, read_meter=_completed)
    with recovery.open_p05a_writer(repo, _RUN, **args) as writer:
        writer.begin_attempt(2_000)
        snapshot = _snapshot(root)
        writer.publish("first", b"first")
        writer.settle_attempt()

    if rollback:
        # Restore the genuine post-reservation checkpoint. No remote history changes.
        (root / "cells/first.json").unlink()
        (root / "cells").rmdir()
        for name, (_, data) in snapshot.items():
            (root / name).write_bytes(data)
        assert {k: v[1] for k, v in _snapshot(root).items()} == {
            k: v[1] for k, v in snapshot.items()
        }

    before = _snapshot(root)
    try:
        with recovery.open_p05a_writer(
            repo, _RUN, expected_identity=identity, **args
        ) as writer:
            assert writer.spent_cpu_microseconds == 100
            writer.begin_attempt(2_000, kind="retry")
            if "first" in writer.missing_shards:
                writer.publish("first", b"replaced")
            writer.publish("second", b"second")
            writer.settle_attempt()
            writer.seal("completed", "all done")
    except recovery.ProductionResumeError:
        assert rollback and _snapshot(root) == before
        return
    package = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **args
    )
    assert package.spent_cpu_microseconds == 200
    assert (package.read_shard("first"), dict(package.published_by)["first"]) == (
        b"first",
        "attempt_0001",
    )


@pytest.mark.parametrize("span", ["095", "145", "175"])
@pytest.mark.parametrize("task", ["application_000", "application_001"])
def test_unmodified_native_application_roundtrip(graphs, span, task):
    case = f"span_j1_{span}_j2_{span}"
    obs = run_calibration_probe(
        REPO,
        graphs.protocol,
        case,
        "application",
        task,
        grid_n=5,
        edge_n=4,
        ticks=16,
        emit=lambda _: None,
    )
    observed = []
    for result in obs["timed_results"]:
        for step in result["steps"]:
            _, drag, shaft, external = step["power_terms"]
            residual = shaft - external - drag
            observed.append(abs(residual))
            if abs(residual) > 1e-12:
                print(
                    task,
                    span,
                    result["arm_id"],
                    result["domain"],
                    result["policy"],
                    result["status"],
                    step["edge_index"],
                    residual,
                )
    assert observed
    assert len(graphs.bind(obs)) == 30


@pytest.mark.parametrize("which", ["reference", "other_case"])
def test_reverse_time_reference_on_native_controls(graphs, which):
    """Cross-check the production forward solver using tiny backward value tables.

    These controls reuse the physical model. They do not call a production
    timing search to obtain their independent upper and lower costs.
    """
    import math

    import numpy as np

    from inequality_mechanisms.experiments.planar_paths.acceptance import (
        AttemptKey,
        RefinementSetting,
    )
    from inequality_mechanisms.experiments.planar_paths.loss_study import (
        nominal_loss_model,
    )
    from inequality_mechanisms.metrics.quasistatic_losses import (
        LossStatus as LS,
    )
    from inequality_mechanisms.metrics.quasistatic_losses import (
        prepare_loss_constraints,
    )

    def labels(e):
        certified = np.where(e.status == LS.CERTIFIED_FEASIBLE, e.total, np.inf)
        unresolved = np.isin(
            e.status,
            [LS.UNRESOLVED_LIMIT, LS.UNRESOLVED_BRANCH, LS.POWER_BALANCE_UNRESOLVED],
        )
        floor = np.where(
            (e.status == LS.UNRESOLVED_LIMIT) & np.isfinite(e.total), e.total, 0.0
        )
        return np.stack([certified, np.where(unresolved, floor, certified)])

    raw = getattr(graphs, which)
    H = 16
    key = AttemptKey(
        raw["case_id"],
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    g = ExpectedGraphCache(REPO, graphs.protocol)(key, RefinementSetting(5, 4, H))
    a = g.arrays
    start, goal = a["endpoints"]
    q = a["q"]
    spec = graphs.protocol.config["p04_losses"]
    dt = (
        spec["timed_sensitivity"]["duration_factor"]
        * math.dist(q[start], q[goal])
        / (spec["q_feed"] * H)
    )
    model = nominal_loss_model(graphs.protocol.config)
    checked = 0
    for arm_id, arm in g.arms.items():
        edges = a["directed_edges"]
        moves = prepare_loss_constraints(
            arm,
            q[edges[:, 0]],
            q[edges[:, 1]],
            g.identity["direction"],
            model,
            edge_n_samples=4,
        )
        move = [labels(moves.evaluate(k * dt)) for k in range(1, H + 1)]
        holds = prepare_loss_constraints(
            arm, q, q, g.identity["direction"], model, edge_n_samples=4
        )
        wait = labels(holds.evaluate(dt))
        for row in raw["timed_results"]:
            if row["arm_id"] != arm_id:
                continue
            historical = row["domain"] == "historical_b"
            ok = a["node_valid"] & (a["b_nodes"] if historical else True)
            active = ok[edges[:, 0]] & ok[edges[:, 1]]
            if historical:
                active &= a["b_edges"]
            u, v = edges[active].T
            # V(remaining, vertex), both certified and optimistic costs.
            V = np.full((H + 1, 2, len(q)), np.inf)
            V[0, :, goal] = 0
            for h in range(1, H + 1):
                if row["policy"] == "with_waits":
                    V[h] = np.where(ok, wait + V[h - 1], np.inf)
                for k in range(1, h + 1):
                    for mode in (0, 1):
                        proposal = move[k - 1][mode, active] + V[h - k, mode, v]
                        np.minimum.at(V[h, mode], u, proposal)
            assert row["status"] == "success"
            assert row["loss"] == pytest.approx(V[H, 0, start], rel=1e-12, abs=1e-12)
            assert row["optimistic_loss"] == pytest.approx(
                V[H, 1, start], rel=1e-12, abs=1e-12
            )
            assert V[H, 0, start] == pytest.approx(V[H, 1, start], rel=1e-12, abs=1e-12)
            checked += 1
    assert checked == 12
