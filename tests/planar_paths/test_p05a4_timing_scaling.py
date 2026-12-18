"""Isolated small-graph tests for the P05A.3 verifier's local work limits.

Run from the planar checkout with PYTHONPATH including src. This exercises
only the verifier. It does not invoke a production adapter, producer, or
scientific run. Local overrides are test inputs, not proposed run limits.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import pytest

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


@pytest.fixture(scope="module", params=["neutral_000", "application_000"])
def proof(request):
    repo = Path.cwd()
    protocol = load_p05a_protocol(repo)
    config = protocol.config["p04_losses"]
    model = nominal_loss_model(protocol.config)
    expected = ExpectedGraphCache(repo, protocol)
    application = request.param == "application_000"
    key = AttemptKey(
        "span_j1_175_j2_175" if application else "span_j1_145_j2_145",
        "application" if application else "neutral",
        request.param,
        "identity_on_shared_q",
        "full_paired",
        "timed_loss",
    )

    def check(ticks, limits, *, no_wait=False):
        graph = expected(key, RefinementSetting(17, 4, ticks))
        q = graph.arrays["q"]
        start, goal = graph.arrays["endpoints"]
        assert (len(q), len(graph.arrays["directed_edges"])) == (
            (1523, 10696) if application else (1091, 7312)
        )
        dt = (
            config["timed_sensitivity"]["duration_factor"]
            * math.dist(q[start], q[goal])
            / (config["q_feed"] * ticks)
        )
        policy = replace(key, objective="timed_loss_no_wait") if no_wait else key
        result = TimingVerifier(limits).prove(
            graph, policy, horizon=ticks, tick_duration=dt, model=model
        )
        print(
            request.param,
            ticks,
            limits.cache_bytes,
            limits.max_relaxations,
            policy.objective,
            limits.block_cells,
            result,
        )
        return result

    return check, application


def test_small_native_verifier_cache_cost(proof):
    # Pin the reviewed limits for a reproducible baseline across default changes.
    limits = TimingVerificationLimits(
        max_transition_cells=4_000_000,
        max_relaxations=40_000_000,
        cache_bytes=4 * 1024**2,
        block_cells=2048,
    )
    proof, application = proof
    small = proof(64, limits)
    roomy = proof(64, replace(limits, cache_bytes=16 * 1024**2))
    assert not small.complete and small.reason == "transition_cell_limit"
    assert small.certified is small.optimistic is None
    assert small.counters.evaluated_cells <= limits.max_transition_cells
    assert roomy.complete and roomy.reason is None
    assert roomy.certified == roomy.optimistic
    assert roomy.certified == pytest.approx(
        0.5842773149273947 if application else 0.0387267201614225, rel=1e-12, abs=1e-12
    )
    assert small.counters.evaluated_cells > 7 * roomy.counters.evaluated_cells
    if application:
        assert roomy.counters.evaluated_cells == 559_090
    assert small.counters.repeated_cells and small.counters.cache_evictions
    assert roomy.counters.repeated_cells == roomy.counters.cache_evictions == 0
    assert small.counters.denied_cells > 0
    alternate = replace(limits, cache_bytes=16 * 1024**2, block_cells=1024)
    tiled = proof(64, alternate)
    assert tiled.complete and tiled.certified == roomy.certified == tiled.optimistic
    assert tiled.counters.cache_peak_bytes <= alternate.cache_bytes
    no_wait = proof(64, alternate, no_wait=True)
    assert no_wait.complete and no_wait.certified == no_wait.optimistic
    assert roomy.certified <= no_wait.certified
    assert no_wait.counters.hold_evaluations == no_wait.counters.hold_relaxations == 0


def test_larger_cache_cannot_remove_independent_relaxation_limit(proof):
    limits = TimingVerificationLimits(
        max_transition_cells=4_000_000,
        max_relaxations=40_000_000,
        cache_bytes=24 * 1024**2,
        block_cells=2048,
    )
    proof, application = proof
    stopped = proof(128, limits)
    assert not stopped.complete and stopped.reason == "relaxation_limit"
    assert stopped.certified is stopped.optimistic is None
    assert stopped.counters.evaluated_cells < limits.max_transition_cells
    assert stopped.counters.attempted_relaxations > limits.max_relaxations
    complete = proof(128, replace(limits, max_relaxations=80_000_000))
    assert complete.complete and complete.reason is None
    assert complete.certified == complete.optimistic
    assert complete.certified is not None and math.isfinite(complete.certified)
    assert complete.certified == pytest.approx(
        0.5471424431260534 if application else 0.03733518643710106, rel=1e-12, abs=1e-12
    )
    assert complete.counters.attempted_relaxations <= 80_000_000
    if application:
        assert complete.counters.performed_relaxations == 68_965_480
    assert stopped.counters.performed_relaxations <= limits.max_relaxations
    assert stopped.counters.denied_relaxations > 0
    no_wait = proof(128, replace(limits, max_relaxations=80_000_000), no_wait=True)
    assert no_wait.complete and no_wait.certified == no_wait.optimistic
    assert complete.certified <= no_wait.certified
    assert no_wait.counters.hold_evaluations == no_wait.counters.hold_relaxations == 0
