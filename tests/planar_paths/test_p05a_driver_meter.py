"""Disposable children and real meter settlement at the observer boundaries."""

from __future__ import annotations

import signal
import sys
import tempfile
import time
from pathlib import Path

import pytest
from test_p05a_recovery import _RUN, _SHARDS
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.p05a_monitored_admission import V3_ID
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as timing,
)
from inequality_mechanisms.experiments.planar_paths import p05a_execution as execution
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as archive
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_worker import HEADER

_LOST = "observer_lost injected"


def test_only_registered_drivers_need_an_observer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(timing, "_DRIVER_OBSERVER", None)
    monkeypatch.setattr(timing, "_CURRENT", None)
    assert timing.driver_observer_failure(force=True) is None
    monkeypatch.setattr(timing, "_CURRENT", (object(), "generation", _RUN))
    assert timing.driver_observer_failure(force=True) is None
    monkeypatch.setattr(timing, "_CURRENT", (object(), "generation", V3_ID))
    assert timing.driver_observer_failure(force=True) is not None


@pytest.mark.parametrize("before_spawn", [True, False])
def test_stopped_debit_never_publishes(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    before_spawn: bool,
) -> None:
    repo, root, identity = isolated
    authority = DurableSupervisor.provision(repo.parent / "owner", b"p" * 32)
    config = {
        "limits": {"worker_cpu_seconds": 2},
        "recovery_limits": {"temporary_bytes": 1048576},
        "worker_wall_seconds": {"generation": 3},
        "timing_work": {"generation": {}},
    }
    forced = 0

    def lose(*, force: bool = False) -> str | None:
        nonlocal forced
        forced += int(force)
        return _LOST if forced >= (1 if before_spawn else 2) else None

    body = archive._bytes({})
    frame = HEADER.pack(len(body)) + body
    code = f"import os;os.write(1, {frame!r});os.read(0,4096);os.read(0,1)"
    monkeypatch.setattr(timing, "driver_observer_failure", lose)
    monkeypatch.setattr(
        execution, "worker_command", lambda _: [sys.executable, "-S", "-c", code]
    )
    monkeypatch.setattr(
        execution, "worker_source_revision", lambda *args: identity.source_revision
    )
    monkeypatch.setattr(
        execution, "_phase_result", lambda *args: ("a" * 64, {"first": b"never"}, [])
    )
    with archive.open_p05a_writer(
        repo, _RUN, supervisor=authority, read_meter=authority.read_meter
    ) as writer:
        attempt = writer.begin_attempt(3_000_000)
        result = execution._metered_phase(
            repo, _RUN, config, writer, authority, attempt, root, None, None
        )
        assert result.meter.status == "censored" and result.science_sha256 is None
        assert set(writer.missing_shards) == set(_SHARDS)
        data = authority.measurements_for(attempt)
        assert data["observer_stop"] == _LOST
        assert data["parent_cpu_microseconds"] > 0
        assert len(data["children"]) == (0 if before_spawn else 1)
        if not before_spawn:
            assert data["children"][0]["stop"] == _LOST
            assert data["children_cpu_microseconds"] > 0


@pytest.mark.parametrize("live", [False, True])
def test_observer_stop_at_poll_or_reap_preserves_child_usage(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    live: bool,
) -> None:
    repo, root, _ = isolated
    authority = DurableSupervisor.provision(repo.parent / "owner", b"p" * 32)
    forced = 0

    def lose(*, force: bool = False) -> str | None:
        nonlocal forced
        forced += int(force)
        return _LOST if (live and not force) or forced == 2 else None

    monkeypatch.setattr(timing, "driver_observer_failure", lose)
    with archive.open_p05a_writer(
        repo, _RUN, supervisor=authority, read_meter=authority.read_meter
    ) as writer:
        attempt = writer.begin_attempt(3_000_000)
        meter = AttemptMeter(authority, attempt, root)
        code = "import time;time.sleep(5)" if live else "pass"
        rc = meter.run([sys.executable, "-S", "-c", code], cwd=repo)
        assert rc == (-signal.SIGKILL if live else 0)
        receipt = meter.finish()
        assert receipt.status == "censored" and writer.settle_attempt() == receipt
        data = authority.measurements_for(attempt)
        (child,) = data["children"]
        assert child["stop"] == _LOST and child["exit"] == rc
        assert data["children_cpu_microseconds"] >= child["cpu_microseconds"]
        assert data["observer_stop"] == _LOST


@pytest.mark.parametrize("when", ["spawn", "running", "reap"])
def test_readback_observer_stop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str
) -> None:
    forced = 0

    def lose(*, force: bool = False) -> str | None:
        nonlocal forced
        forced += int(force)
        if when == "spawn" or (when == "running" and not force) or forced >= 2:
            return _LOST
        return None

    code = "pass" if when == "reap" else "import time;time.sleep(5)"
    monkeypatch.setattr(timing, "driver_observer_failure", lose)
    monkeypatch.setattr(
        execution, "worker_command", lambda _: [sys.executable, "-S", "-c", code]
    )
    with (
        tempfile.TemporaryFile() as control,
        tempfile.TemporaryFile() as output,
        pytest.raises(execution._ReadbackLimit, match=_LOST),
    ):
        execution._watch_readback(
            tmp_path, control, output, time.monotonic() + 2, 2 << 30
        )
    assert forced == (1 if when == "spawn" else 2)
