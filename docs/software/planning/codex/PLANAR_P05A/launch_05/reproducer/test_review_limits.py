"""Verify that small isolated software limits reject over-budget work."""

import math
import os
import sys
import tempfile

import pytest
from test_p05a_recovery import _RUN, isolated as isolated
from test_p05a2_graph import CASE_095, REPO
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as rec
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
)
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


@pytest.mark.parametrize("small", [False, True])
def test_topology_with_hop_shortage_respects_local_budget(small):
    protocol = load_p05a_protocol(REPO)
    key = AttemptKey(
        CASE_095,
        "neutral",
        "neutral_000",
        "identity_on_shared_q",
        "historical_b",
        "timed_loss",
    )
    graph = ExpectedGraphCache(REPO, protocol)(key, RefinementSetting(5, 4, 16))
    duration = (
        1.5 * math.dist(graph.identity["q_start"], graph.identity["q_goal"]) / 0.1
    )
    ceiling = 1 if small else 768 * 1024**2
    proof = TimingVerifier(TimingVerificationLimits(max_working_bytes=ceiling)).prove(
        graph,
        key,
        horizon=1,
        tick_duration=duration,
        model=nominal_loss_model(protocol.config),
    )
    print(
        "bytes allowed",
        ceiling,
        "nodes",
        len(graph.arrays["q"]),
        "edges",
        len(graph.arrays["directed_edges"]),
        "result",
        proof.complete,
        proof.structural_reason,
        proof.reason,
    )
    if small:
        assert not proof.complete and proof.reason == "working_memory_limit"
    else:
        assert proof.complete and proof.structural_reason == "structural_tick_shortage"


@pytest.mark.parametrize("delay", [0.1, 0.006])
def test_exit_between_polls(isolated, delay):
    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"r" * 32)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        meter.run(["/bin/sleep", str(delay)], cwd=repo, wall_seconds=0.004)
        receipt = meter.finish()
        assert writer.settle_attempt() == receipt
        child = store.measurements_for(req)["children"][0]
        print(
            "sleep",
            delay,
            "wall cap",
            0.004,
            "measured",
            child["wall_ns"] / 1e9,
            "return code",
            child["exit"],
            "stop",
            child["stop"],
            "receipt",
            receipt.status,
        )
        assert receipt.status == "censored"


@pytest.mark.parametrize("explicit", [True, False])
def test_capture_accounting(isolated, explicit):
    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"r" * 32)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        with tempfile.TemporaryFile() as capture:
            saved = os.dup(1)
            try:
                if not explicit:
                    os.dup2(capture.fileno(), 1)
                code = meter.run(
                    [
                        sys.executable,
                        "-c",
                        "import os,time;os.ftruncate(1,1048577);time.sleep(.05)",
                    ],
                    cwd=repo,
                    stdout=capture if explicit else None,
                )
            finally:
                os.dup2(saved, 1)
                os.close(saved)
            actual = os.fstat(capture.fileno()).st_size
        receipt = meter.finish()
        print(
            "explicit",
            explicit,
            "captured",
            actual,
            "temporary",
            receipt.temporary_bytes,
            "receipt",
            receipt.status,
            "exit",
            code,
        )
        if receipt.temporary_bytes > 1 << 20:
            with pytest.raises(rec.ProductionResumeError, match="resource caps"):
                writer.settle_attempt()
        else:
            assert writer.settle_attempt() == receipt
        if actual > 1 << 20:
            assert receipt.temporary_bytes >= actual and receipt.status == "censored"
        else:
            assert not explicit and code != 0
