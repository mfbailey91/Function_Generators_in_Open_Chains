"""Characterize the P05A.3 default verifier on small, isolated graphs.

This checks historical local limits, not the larger, future production envelope.
No campaign is executed. The graphs are test-only 9/4 and 17/4 fixtures.
"""

import math
from dataclasses import replace

import pytest
from test_p05a2_graph import CASE_095, REPO

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerificationLimits,
    TimingVerifier,
)


@pytest.fixture(scope="module")
def proof_inputs():
    protocol = load_p05a_protocol(REPO)
    key = AttemptKey(
        CASE_095,
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    return protocol, key, ExpectedGraphCache(REPO, protocol)


@pytest.mark.parametrize(
    "grid,ticks,expected",
    [(9, 256, None), (9, 512, "relaxation_limit"), (17, 256, "relaxation_limit")],
)
def test_frozen_small_proof_limit(proof_inputs, grid, ticks, expected):
    protocol, key, resolve = proof_inputs
    graph = resolve(key, RefinementSetting(grid, 4, ticks))
    duration = (
        1.5 * math.dist(graph.identity["q_start"], graph.identity["q_goal"]) / 0.10
    )
    limits = TimingVerificationLimits(
        max_transition_cells=4_000_000,
        max_relaxations=40_000_000,
        max_working_bytes=768 * 1024**2,
        block_cells=2048,
        cache_bytes=4 * 1024**2,
    )
    proof = TimingVerifier(limits).prove(
        graph,
        key,
        horizon=ticks,
        tick_duration=duration / ticks,
        model=nominal_loss_model(protocol.config),
    )
    print(grid, ticks, proof)
    assert proof.reason == expected
    if expected is None:
        assert proof.complete
        assert (
            proof.certified
            == proof.optimistic
            == pytest.approx(0.04130910357254081, abs=1e-13)
        )
    else:
        assert not proof.complete
        assert proof.certified is proof.optimistic is None
        assert proof.counters.attempted_relaxations > limits.max_relaxations

    if (grid, ticks) == (9, 512):
        # Isolated structural bound for two passes, including optional holds.
        n = len(graph.arrays["q"])
        eligible = TimingVerifier.topology(graph, key, ticks).eligible_edges
        cap = 2 * (eligible * ticks * (ticks + 1) // 2 + n * ticks)
        assert cap == 80_022_528
        complete = TimingVerifier(replace(limits, max_relaxations=cap)).prove(
            graph,
            key,
            horizon=ticks,
            tick_duration=duration / ticks,
            model=nominal_loss_model(protocol.config),
        )
        print(grid, ticks, cap, complete)
        assert complete.complete and complete.reason is None
        assert (
            complete.certified
            == complete.optimistic
            == pytest.approx(0.041282066289829625, rel=1e-12, abs=1e-13)
        )
        assert limits.max_relaxations < complete.counters.attempted_relaxations <= cap
        assert complete.counters.performed_relaxations == 58_957_938
        no_wait = TimingVerifier(replace(limits, max_relaxations=cap)).prove(
            graph,
            replace(key, objective="timed_loss_no_wait"),
            horizon=ticks,
            tick_duration=duration / ticks,
            model=nominal_loss_model(protocol.config),
        )
        print(grid, ticks, cap, "no_wait", no_wait)
        assert no_wait.complete and no_wait.certified == no_wait.optimistic
        assert complete.certified <= no_wait.certified
        assert (
            no_wait.counters.hold_evaluations == no_wait.counters.hold_relaxations == 0
        )
