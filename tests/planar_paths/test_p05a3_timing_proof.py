"""Independent acceptance controls for exact-horizon timing proofs."""

from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest
from test_p05a2_graph import REPO
from test_p05a2_graph import graphs as graphs

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerificationLimits,
    TimingVerifier,
    _label_costs,
    _verify_costs,
    _Work,
)
from inequality_mechanisms.metrics.quasistatic_losses import (
    LossEvaluation,
    LossStatus,
    prepare_loss_constraints,
)
from inequality_mechanisms.search.timed_paths_streaming import directed_hop_bounds


def _reverse_costs(node_count, edges, horizon, goal, moves, waits):
    """A small independent reverse recurrence changes the summation order."""
    suffix = np.full((horizon + 1, 2, node_count), np.inf)
    suffix[0, :, goal] = 0
    source, target = edges.T
    for remaining in range(1, horizon + 1):
        suffix[remaining] = waits + suffix[remaining - 1]
        for duration in range(1, remaining + 1):
            for status in (0, 1):
                candidate = (
                    moves[duration - 1][status]
                    + suffix[remaining - duration, status, target]
                )
                np.minimum.at(suffix[remaining, status], source, candidate)
    return suffix[horizon]


def _physical_costs(evaluation):
    """Separate translation of the accepted transition status conventions."""
    certified = np.where(
        evaluation.status == LossStatus.CERTIFIED_FEASIBLE, evaluation.total, np.inf
    )
    optimistic = np.where(
        evaluation.status == LossStatus.UNRESOLVED_LIMIT,
        np.where(np.isfinite(evaluation.total), evaluation.total, 0.0),
        certified,
    )
    optimistic = np.where(
        np.isin(
            evaluation.status,
            [
                LossStatus.UNRESOLVED_BRANCH,
                LossStatus.POWER_BALANCE_UNRESOLVED,
            ],
        ),
        0.0,
        optimistic,
    )
    return np.stack([certified, optimistic])


@pytest.mark.parametrize("which", ["reference", "other_case"])
def test_independent_proof_matches_24_native_schedules_and_backward_reference(
    graphs, which
):
    native = getattr(graphs, which)
    protocol = graphs.protocol
    config = protocol.config["p04_losses"]
    ticks = 16
    setup = RefinementSetting(5, 4, ticks)
    expected = ExpectedGraphCache(REPO, protocol)
    telemetry = []

    def observe(graph, key, horizon, proof):
        telemetry.append((graph.identity["sha256"], key, horizon, proof))

    verifier = TimingVerifier(on_proof=observe)
    model = nominal_loss_model(protocol.config)
    checked = 0
    for arm_id in protocol.config["matrix"]["arm_ids"]:
        for domain in ("historical_b", "full_paired"):
            key = AttemptKey(
                native["case_id"],
                "neutral",
                "neutral_000",
                arm_id,
                domain,
                "timed_loss",
            )
            graph = expected(key, setup)
            a = graph.arrays
            q, edges = a["q"], a["directed_edges"]
            start, goal = map(int, a["endpoints"])
            node_mask = a["node_valid"].copy()
            if domain == "historical_b":
                node_mask &= a["b_nodes"]
            edge_mask = node_mask[edges[:, 0]] & node_mask[edges[:, 1]]
            if domain == "historical_b":
                edge_mask &= a["b_edges"]
            edges = edges[edge_mask]
            dt = (
                config["timed_sensitivity"]["duration_factor"]
                * math.dist(q[start], q[goal])
                / (config["q_feed"] * ticks)
            )
            arm = graph.arms[arm_id]
            direction = graph.identity["direction"]
            moves = prepare_loss_constraints(
                arm, q[edges[:, 0]], q[edges[:, 1]], direction, model, edge_n_samples=4
            )
            costs = [
                _physical_costs(moves.evaluate(k * dt)) for k in range(1, ticks + 1)
            ]
            holds = prepare_loss_constraints(
                arm, q, q, direction, model, edge_n_samples=4
            )
            wait = np.where(node_mask, _physical_costs(holds.evaluate(dt)), np.inf)
            for policy in ("with_waits", "no_waits"):
                use_waits = policy == "with_waits"
                if not use_waits:
                    key = replace(key, objective="timed_loss_no_wait")
                recorded = next(
                    item
                    for item in native["timed_results"]
                    if (item["arm_id"], item["domain"], item["policy"])
                    == (arm_id, domain, policy)
                )
                proof = verifier.prove(
                    graph,
                    key,
                    horizon=ticks,
                    tick_duration=dt,
                    model=model,
                )
                suffix = _reverse_costs(
                    len(q),
                    edges,
                    ticks,
                    goal,
                    costs,
                    wait if use_waits else np.full_like(wait, np.inf),
                )[:, start]
                assert proof.complete and proof.structural_reason is None
                assert proof.certified == recorded["loss"]
                assert proof.optimistic == recorded["optimistic_loss"]
                assert proof.certified == pytest.approx(suffix[0], rel=1e-12, abs=1e-12)
                assert proof.optimistic == pytest.approx(
                    suffix[1], rel=1e-12, abs=1e-12
                )
                assert (
                    proof.eligible_edges
                    == recorded["reachability"]["structurally_eligible_edges"]
                )
                assert (
                    proof.minimum_hops
                    == recorded["reachability"]["optimistic_minimum_hops"]
                )
                assert (
                    proof.counters.evaluated_cells > 0
                    and proof.counters.attempted_relaxations > 0
                )
                assert proof.counters.label_bytes == len(q) * (ticks + 1) * 8
                if (
                    which == "reference"
                    and arm_id == "identity_on_shared_q"
                    and domain == "historical_b"
                ):
                    assert proof.certified == pytest.approx(
                        0.0577882506 if use_waits else 0.0620007762, abs=1e-10
                    )
                reused = verifier.prove(
                    graph,
                    key,
                    horizon=ticks,
                    tick_duration=dt,
                    model=model,
                )
                assert reused.reused and reused.certified == proof.certified
                assert reused.counters.evaluated_cells == 0
                identity = graph.identity["sha256"], key, ticks
                assert telemetry[-2:] == [(*identity, proof), (*identity, reused)]
                checked += 1
    assert checked == 12 and len(telemetry) == 24


def _exhaustive(edges, horizon, goal, moves, waits):
    costs = []

    def walk(node, elapsed, value):
        if elapsed == horizon:
            if node == goal:
                costs.append(value)
            return
        hold = waits[node]
        if math.isfinite(hold):
            walk(node, elapsed + 1, value + hold)
        for e, (source, target) in enumerate(edges):
            if source != node:
                continue
            for duration in range(1, horizon + 1 - elapsed):
                cost = moves[e][duration - 1]
                if math.isfinite(cost):
                    walk(target, elapsed + duration, value + cost)

    walk(0, 0, 0.0)
    return costs


@pytest.mark.parametrize("waiting", [False, True])
@pytest.mark.parametrize("cache_bytes", [0, 8192])
def test_arrival_recurrence_matches_all_tiny_walks_with_ties_and_nonmonotone_edges(
    waiting, cache_bytes
):
    edges = np.array([[0, 1], [0, 2], [1, 0], [1, 2]], dtype=np.int64)
    h = 5
    certified = np.array(
        [
            [0.125, np.inf, 0.125, np.inf, np.inf],
            [np.inf, np.inf, np.inf, np.inf, 0.375],
            [0.125, 0.125, 0.125, np.inf, np.inf],
            [np.inf, 0.25, np.inf, 0.25, np.inf],
        ]
    )
    optimistic = certified.copy()
    optimistic[0, 3] = 0.125
    optimistic[3, 0] = 0.0
    assert np.isfinite(certified[0, [0, 2]]).all() and math.isinf(certified[0, 1])
    wait = np.array([0.0, 0.4, 0.6]) if waiting else np.full(3, np.inf)
    lower_wait = wait.copy()
    if waiting:
        lower_wait[1] = 0.0
    exact_walks = _exhaustive(edges, h, 2, certified, wait)
    lower_walks = _exhaustive(edges, h, 2, optimistic, lower_wait)
    assert len(exact_walks) > 1 and min(lower_walks) < min(exact_walks)
    if waiting:
        assert exact_walks.count(min(exact_walks)) >= 2
    work = _Work(TimingVerificationLimits(block_cells=8, cache_bytes=cache_bytes))

    def costs(ids, ticks):
        assert len(ids) <= 8
        return certified[ids, ticks - 1], optimistic[ids, ticks - 1]

    solved = _verify_costs(
        3,
        0,
        2,
        h,
        edges,
        directed_hop_bounds(3, edges, 0, 2),
        np.arange(3),
        (wait, lower_wait),
        costs,
        work,
    )
    assert solved == (min(exact_walks), min(lower_walks))
    assert work.attempted_cells >= work.evaluated_cells > 0
    assert work.cache_peak_bytes <= cache_bytes


@pytest.mark.parametrize(
    ("limit_name", "reason"),
    [
        ("max_working_bytes", "working_memory_limit"),
        ("max_transition_cells", "transition_cell_limit"),
        ("max_relaxations", "relaxation_limit"),
    ],
)
def test_exhaustion_is_incomplete_instead_of_infeasible(graphs, limit_name, reason):
    protocol = graphs.protocol
    raw = graphs.reference
    key = AttemptKey(
        raw["case_id"],
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    graph = ExpectedGraphCache(REPO, protocol)(key, RefinementSetting(5, 4, 16))
    model = nominal_loss_model(protocol.config)
    reported = next(
        row for row in raw["timed_results"] if row["policy"] == "with_waits"
    )
    limits = (1, 1 << 20) if limit_name == "max_working_bytes" else (0,)
    for limit in limits:
        one = TimingVerifier(TimingVerificationLimits(**{limit_name: limit})).prove(
            graph, key, horizon=16, tick_duration=reported["tick_duration"], model=model
        )
        assert not one.complete and one.reason == reason
        assert one.certified is None and one.optimistic is None
        assert one.structural_reason is None
        if limit == 1:
            # The topology preflight refuses before hop bounds exist.
            assert one.minimum_hops is None and one.eligible_edges == 0
            assert one.counters.label_bytes == one.counters.prepared_move_edges == 0
        else:
            # A later stop still preserves the topology proof.
            assert one.minimum_hops == 3
        if limit_name == "max_transition_cells":
            assert one.counters.attempted_cells > 0
            assert one.counters.evaluated_cells == 0


def test_structural_disconnection_can_be_finished_without_costs(graphs):
    protocol = graphs.protocol
    raw = graphs.reference
    key = AttemptKey(
        raw["case_id"],
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    graph = ExpectedGraphCache(REPO, protocol)(key, RefinementSetting(5, 4, 16))
    old_edges = graph.arrays["b_edges"]
    isolated_domain = replace(
        graph,
        arrays=graph.arrays | {"b_edges": np.zeros_like(old_edges)},
    )
    verdict = TimingVerifier().prove(
        isolated_domain,
        key,
        horizon=16,
        tick_duration=1.0,
        model=nominal_loss_model(protocol.config),
    )
    assert verdict.complete and verdict.reason is None
    assert verdict.structural_reason == "structurally_disconnected"
    assert verdict.minimum_hops is None and verdict.eligible_edges == 0
    assert verdict.counters.evaluated_cells == 0 and verdict.counters.label_bytes == 0


def test_certified_optimistic_cost_conventions_keep_unavailable_and_unknown_separate():
    s = LossStatus
    status = np.array(
        [
            s.CERTIFIED_FEASIBLE,
            s.UNRESOLVED_LIMIT,
            s.UNRESOLVED_LIMIT,
            s.UNRESOLVED_BRANCH,
            s.POWER_BALANCE_UNRESOLVED,
            s.CERTIFIED_INFEASIBLE_RATE,
            s.CERTIFIED_INFEASIBLE_EFFORT,
            s.INVALID_DURATION,
        ],
        dtype=np.uint8,
    )
    total = np.array([0.8, 0.2, np.nan, 3.0, np.inf, 0.6, 0.4, 0.5])
    zeros = np.zeros_like(total)
    bounds = np.zeros((len(total), 2))
    evaluation = LossEvaluation(
        status, status, zeros, zeros, zeros, total, zeros, zeros, zeros, bounds, bounds
    )
    certified, optimistic = _label_costs(evaluation)
    np.testing.assert_array_equal(certified, [0.8, *[np.inf] * 7])
    np.testing.assert_array_equal(optimistic, [0.8, 0.2, 0.0, 0.0, 0.0, *[np.inf] * 3])


@pytest.mark.parametrize("lower", [0.25, math.inf])
def test_exact_horizon_distinguishes_optimistic_only_from_proved_failure(lower):
    horizon = 2
    edges = np.array([[0, 1]], dtype=np.int64)
    holds = np.empty(0, dtype=np.int64)
    waits = np.empty(0)
    certified = np.full(horizon, np.inf)
    optimistic = np.array([0.0, lower])

    def costs(ids, durations):
        assert (ids == 0).all()
        return certified[durations - 1], optimistic[durations - 1]

    work = _Work(TimingVerificationLimits())
    actual = _verify_costs(
        2,
        0,
        1,
        horizon,
        edges,
        directed_hop_bounds(2, edges, 0, 1),
        holds,
        (waits, waits),
        costs,
        work,
    )
    assert actual == (math.inf, lower)
    assert work.evaluated_cells > 0
