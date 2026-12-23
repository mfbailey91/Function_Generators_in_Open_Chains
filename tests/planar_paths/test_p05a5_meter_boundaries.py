"""Live meter limits and independent topology admission in isolated fixtures."""

import math
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace

import pytest
from test_p05a2_graph import CASE_095, REPO
from test_p05a_recovery import _RUN
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.experiments.planar_paths import p05a_meter as meter_module
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as rec
from inequality_mechanisms.experiments.planar_paths import p05a_timing_proof as timing
from inequality_mechanisms.experiments.planar_paths.acceptance import (
    AttemptKey,
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)


@pytest.mark.parametrize("offset", [-1, 0, 1])
def test_meter_applies_the_wall_limit_even_if_first_poll_reaps(
    isolated, monkeypatch, offset
):
    repo, root, _ = isolated
    supervisor = meter_module.DurableSupervisor.provision(
        repo.parent / "auth", b"y" * 32
    )
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=supervisor, read_meter=supervisor.read_meter
    ) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = meter_module.AttemptMeter(supervisor, request, root)
        wait4 = os.wait4
        clock = meter_module.time
        start = 1_273_832
        elapsed = 4_000_000 + offset
        samples = iter([start, start + elapsed])
        with monkeypatch.context() as patch:
            # Keep a real process and kernel wait4 data. Force the first poll
            # to reap it so only the elapsed check at reap can decide the case.
            patch.setattr(meter_module.os, "wait4", lambda pid, _: wait4(pid, 0))
            patch.setattr(
                meter_module,
                "time",
                SimpleNamespace(
                    monotonic_ns=lambda: next(samples),
                    process_time_ns=clock.process_time_ns,
                ),
            )
            assert (
                meter.run([sys.executable, "-c", "pass"], cwd=repo, wall_seconds=0.004)
                == 0
            )
        receipt = meter.finish()
        assert receipt.status == ("censored" if offset > 0 else "completed")
        assert supervisor.measurements_for(request)["children"][0]["wall_ns"] == elapsed
        assert writer.settle_attempt() == receipt


@pytest.mark.parametrize("explicit", [False, True])
def test_meter_charges_inherited_and_explicit_regular_stderr(
    isolated, explicit, monkeypatch
):
    repo, root, _ = isolated
    supervisor = meter_module.DurableSupervisor.provision(
        repo.parent / "auth", b"y" * 32
    )
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=supervisor, read_meter=supervisor.read_meter
    ) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = meter_module.AttemptMeter(supervisor, request, root)
        baseline = 4096
        written = 1048577
        with tempfile.TemporaryFile() as stream:
            os.ftruncate(stream.fileno(), baseline)
            original = os.dup(2)
            try:
                os.dup2(stream.fileno(), 2)
                wait4 = os.wait4
                with monkeypatch.context() as patch:
                    # Exercise capture accounting when the first poll reaps.
                    patch.setattr(
                        meter_module.os, "wait4", lambda pid, _: wait4(pid, 0)
                    )
                    code = meter.run(
                        [
                            sys.executable,
                            "-S",
                            "-c",
                            f"import os;os.ftruncate(2,{baseline + written})",
                        ],
                        cwd=repo,
                        stdout=subprocess.DEVNULL,
                        stderr=stream if explicit else None,
                    )
            finally:
                os.dup2(original, 2)
                os.close(original)
            assert os.fstat(stream.fileno()).st_size == baseline + written
        receipt = meter.finish()
        assert code == 0 and receipt.status == "censored"
        assert receipt.temporary_bytes == written + (baseline if explicit else 0)


def test_same_suffix_copy_cannot_start_meter_or_steal_reservation(isolated):
    repo, root, _ = isolated
    supervisor = meter_module.DurableSupervisor.provision(
        repo.parent / "auth", b"y" * 32
    )
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=supervisor, read_meter=supervisor.read_meter
    ) as writer:
        request = writer.begin_attempt(2_000_000)
        counterfeit = repo.parent / "second_checkout" / root.relative_to(repo)
        shutil.copytree(root, counterfeit)
        with pytest.raises(meter_module.MeterUnavailable):
            meter_module.AttemptMeter(supervisor, request, counterfeit)
        meter = meter_module.AttemptMeter(supervisor, request, root)
        writer.publish("first", b"x" * 100_000)
        receipt = meter.finish()
        assert receipt.retained_bytes >= 100_000 and writer.settle_attempt() == receipt


def test_one_byte_shortage_never_constructs_topology(monkeypatch):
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
    verifier = timing.TimingVerifier(
        timing.TimingVerificationLimits(max_working_bytes=1)
    )

    def forbidden(*_args):
        pytest.fail("The one-byte limit must stop before topology is allocated")

    monkeypatch.setattr(timing, "_graph_topology", forbidden)
    with pytest.raises(
        timing.TimingVerificationIncomplete, match="working_memory_limit"
    ):
        verifier.checked_topology(graph, key, 1)
    duration = (
        1.5 * math.dist(graph.identity["q_start"], graph.identity["q_goal"]) / 0.1
    )
    proof = verifier.prove(
        graph,
        key,
        horizon=1,
        tick_duration=duration,
        model=nominal_loss_model(protocol.config),
    )
    assert not proof.complete and proof.reason == "working_memory_limit"
    assert proof.counters.label_bytes == proof.counters.prepared_move_edges == 0
