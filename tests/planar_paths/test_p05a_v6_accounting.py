"""Independent clocks and real direct-child reaping in disposable processes."""

from __future__ import annotations

import math
import os
import signal
import sys
import tempfile
import time
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

import pytest
from test_p05a_recovery import _RUN
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import p05a_execution as execution
from inequality_mechanisms.experiments.planar_paths import p05a_meter as meter
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as archive
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V6_ID,
    MonitoredPhaseCaps,
    monitored_timing_caps,
)

_CAPS = monitored_timing_caps(V6_ID)
_SMALL = MonitoredPhaseCaps(10, 5, 30, 3, 2)


@pytest.mark.parametrize("role", ["generation", "independent_replay", "verify"])
def test_independent_measured_boundaries(role: str) -> None:
    phase = _CAPS.phase(role)

    def stop(
        worker: float = 50_000, supervisor: float = 1_000, elapsed: float = 65_000
    ) -> str | None:
        return meter.measured_stop(
            phase, worker=worker, supervisor=supervisor, elapsed=elapsed
        )

    # The previous check spent an elapsed second as a whole CPU second.
    assert 65_000 + 1_000 >= 0.95 * _CAPS.generation.aggregate_cpu_seconds
    assert stop() is None
    assert stop(elapsed=phase.wall_seconds - 12.000001) is None
    assert stop(elapsed=phase.wall_seconds - 12) == "wall"
    assert stop(worker=phase.worker_cpu_seconds - 1e-6) is None
    assert stop(worker=phase.worker_cpu_seconds) == "worker_cpu"
    assert stop(supervisor=2_999.999999) is None
    assert stop(supervisor=3_000) == "supervisor_cpu"
    assert stop(supervisor=-0.1) == "invalid_counters"
    assert stop(worker=math.inf) == "invalid_counters"
    assert stop(elapsed=math.nan) == "invalid_counters"
    # Exercise the aggregate reserve independently of the individual limits.
    restricted = replace(phase, aggregate_cpu_seconds=51_600)
    assert (
        meter.measured_stop(restricted, worker=50_000, supervisor=1_000, elapsed=65_000)
        == "cpu_reserve"
    )


@pytest.mark.parametrize("values", [(100, 1.4), (33, 0.5), (33, math.nan), (0, 2.0)])
def test_worker_identity_and_cumulative_cpu_must_be_valid(
    monkeypatch: pytest.MonkeyPatch, values: tuple[int, float]
) -> None:
    clock = meter._WorkerClock()
    samples = iter([(33, 1.0), values])
    monkeypatch.setattr(meter, "process_cpu", lambda pid: next(samples))
    assert clock.sample(22) == 1.0
    with pytest.raises(meter.MeterUnavailable):
        clock.sample(22)


@pytest.mark.parametrize(
    "scenario", ["live", "missing", "first_reap", "over_cap", "kernel_exit_before_wait"]
)
def test_disposable_writer_reaps_exactly_one_child(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    repo, root, _ = isolated
    store = meter.DurableSupervisor.provision(repo.parent / "owner", b"p" * 32)
    caps = _SMALL
    code = "import time; time.sleep(.12)"
    expected = "completed"
    if scenario in ("first_reap", "over_cap"):
        wait4 = os.wait4
        monkeypatch.setattr(os, "wait4", lambda pid, _: wait4(pid, 0))
        if scenario == "over_cap":
            caps = replace(_SMALL, worker_cpu_seconds=1)
            code = "import time\nwhile time.process_time() < 1.02: pass"
            expected = "censored"
    elif scenario == "kernel_exit_before_wait":

        def exiting(pid: int) -> tuple[int, float]:
            raise meter.ProcessExiting(pid)

        def unexpected_signal(pid: int, sig: int) -> None:
            pytest.fail("Process with an exit timestamp was signaled")

        monkeypatch.setattr(meter, "process_cpu", exiting)
        monkeypatch.setattr(os, "killpg", unexpected_signal)
    elif scenario == "missing":

        def missing(pid: int) -> tuple[int, float]:
            raise ProcessLookupError(pid)

        monkeypatch.setattr(meter, "process_cpu", missing)
        code = "import time; time.sleep(10)"
        expected = "censored"
    elif sys.platform != "darwin":
        # The native observer must fail closed if libproc is unavailable.
        expected = "censored"

    with archive.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        attempt = writer.begin_attempt(10_000_000)
        observer = meter.AttemptMeter(store, attempt, root, rehearsal_caps=caps)
        rc = observer.run([sys.executable, "-S", "-c", code], cwd=repo)
        receipt = observer.finish()
        assert receipt.status == expected and writer.settle_attempt() == receipt
    data = store.measurements_for(attempt)
    (child,) = data["children"]
    if scenario == "over_cap":
        assert rc == 0 and child["stop"] == "worker_cpu"
        assert child["cpu_microseconds"] >= 1_000_000
    elif expected == "censored":
        assert rc == -signal.SIGKILL and "worker_observation" in child["stop"]
    else:
        assert rc == 0 and child["stop"] is None
        if scenario == "live":
            assert child["start_ticks"] > 0 and child["sampled_cpu_seconds"] > 0
        else:
            assert child["start_ticks"] is None
    payload = {"attempt": asdict(attempt), "meter": asdict(receipt)}
    assert execution.reaped_worker(store, payload) == (
        child["pid"],
        child["cpu_microseconds"] / 1e6,
    )
    payload["meter"]["cpu_microseconds"] += 1
    with pytest.raises(ProductionResumeError):
        execution.reaped_worker(store, payload)


@pytest.mark.parametrize("scenario", ["first_reap", "wall", "failed"])
def test_disposable_reader_wait4_survives_failure_and_first_poll(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    measured: dict[str, Any] = {}
    deadline = time.monotonic() + 5
    if scenario == "wall":
        code = "import time; time.sleep(10)"
        deadline = time.monotonic() + 0.1
    else:
        wait4 = os.wait4
        monkeypatch.setattr(os, "wait4", lambda pid, _: wait4(pid, 0))
        code = "raise SystemExit(37)" if scenario == "failed" else "pass"
    monkeypatch.setattr(
        execution, "worker_command", lambda _: [sys.executable, "-S", "-c", code]
    )
    with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as output:

        def watch() -> tuple[int, int]:
            return execution._watch_readback(
                tmp_path, source, output, deadline, 2 << 30, measured
            )

        if scenario == "wall":
            with pytest.raises(execution._ReadbackLimit):
                watch()
            assert measured["worker_exit"] == -signal.SIGKILL
        elif scenario == "failed":
            with pytest.raises(ProductionResumeError, match="exited"):
                watch()
            assert measured["worker_exit"] == 37
        else:
            pid, _ = watch()
            assert pid == measured["worker_pid"] and measured["worker_exit"] == 0
    assert measured["worker_cpu_microseconds"] > 0
    with pytest.raises(ChildProcessError):
        os.waitpid(measured["worker_pid"], os.WNOHANG)
