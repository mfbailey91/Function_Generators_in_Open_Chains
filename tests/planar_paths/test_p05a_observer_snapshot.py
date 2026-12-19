"""Worker heartbeat regressions in disposable directories with no live authority."""

import os
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as timing,
)
from inequality_mechanisms.experiments.planar_paths import p05a_worker as worker


@pytest.fixture
def observer(tmp_path, monkeypatch):
    path = tmp_path / "worker_progress.json"
    row = dict(
        pid=os.getpid(),
        driver_pid=os.getppid(),
        run_id=timing.SUCCESSOR_ID,
        role="generation",
        source_revision="dummy",
        state="running",
        start=80.0,
        monotonic=99.5,
        repo="/dummy",
        root="dummy",
    )
    monkeypatch.setattr(timing, "job_path", lambda run_id: tmp_path)
    clock = Mock(return_value=100.0)
    monkeypatch.setattr(timing, "time", SimpleNamespace(monotonic=clock))
    read = Mock(return_value=row)
    monkeypatch.setattr(timing, "_read", read)
    return path, row, read, clock


def test_threshold_and_snapshot_delayed_inside_check(observer):
    path, row, read, clock = observer
    row["monotonic"] = 98.0
    assert timing.require_worker_monitor(path, timing.SUCCESSOR_ID) == row
    assert read.call_count == 1
    read.reset_mock()
    new = dict(row, monotonic=102.2)
    read.side_effect = [row, new]
    clock.side_effect = [100.0, 102.25, 102.3]
    assert timing.require_worker_monitor(path, timing.SUCCESSOR_ID) == new
    assert read.call_count == 2


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"monotonic": 97.99}, "expired heartbeat"),
        ({"monotonic": 100.01}, "future timestamp"),
        ({"monotonic": float("nan")}, "invalid timestamp"),
        ({"monotonic": True}, "invalid timestamp"),
        ({"pid": -1}, "invalid pid"),
        ({"pid": True}, "invalid pid"),
        ({"state": "failed"}, "not running"),
        ({"run_id": "alien"}, "wrong run"),
        ({"driver_pid": -1}, "wrong parent"),
    ],
)
def test_bad_first_read_never_retried(observer, change, reason):
    path, row, read, _ = observer
    read.return_value = dict(row, **change)
    with pytest.raises(RunAdmissionError, match=reason) as error:
        timing.require_worker_monitor(path, timing.SUCCESSOR_ID)
    assert read.call_count == 1
    for label in ("stamp=", "started=", "checked=", "parent=", "driver=", "pid="):
        assert label in str(error.value)


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"monotonic": 99.5}, "did not advance"),
        ({"monotonic": 100.1}, "expired heartbeat"),
        ({"monotonic": 104.0}, "future timestamp"),
        ({"pid": os.getppid()}, "changed pid"),
        ({"role": "verify"}, "changed role"),
        ({"source_revision": "other"}, "changed source_revision"),
        ({"start": 82.0}, "changed start"),
        ({"repo": "/moved"}, "changed repo"),
        ({"root": "other"}, "changed root"),
        ({"driver_pid": -1}, "wrong parent"),
        ({"run_id": "other"}, "wrong run"),
        ({"state": "failed"}, "not running"),
    ],
)
def test_one_reopen_no_grace_or_replacement(observer, change, reason):
    path, row, read, clock = observer
    new = dict(row, monotonic=102.2)
    new.update(change)
    read.side_effect = [row, new]
    clock.side_effect = [100.0, 102.25, 102.3, 102.4]
    with pytest.raises(RunAdmissionError, match=reason) as error:
        timing.require_worker_monitor(path, timing.SUCCESSOR_ID)
    assert read.call_count == 2
    assert "first=99.5" in str(error.value)


def test_dead_observer_fails_without_refresh(observer, monkeypatch):
    path, _, read, _ = observer
    fake = SimpleNamespace(
        getppid=os.getppid, kill=Mock(side_effect=ProcessLookupError)
    )
    monkeypatch.setattr(timing, "os", fake)
    with pytest.raises(RunAdmissionError, match="unavailable"):
        timing.require_worker_monitor(path, timing.SUCCESSOR_ID)
    assert read.call_count == 1


def test_progress_keeps_original_identity_and_stage(observer, monkeypatch):
    path, row, read, _ = observer
    monkeypatch.setattr(timing, "_PROGRESS", None)
    timing.bind_progress(path, timing.SUCCESSOR_ID)
    write = Mock()
    monkeypatch.setattr(timing, "_write", write)
    stream = worker._WorkerEvents(
        SimpleNamespace(monitor_path=path, read_only=False), 1024
    )
    for stage in ("generation/first", "generation/second"):
        stream.observe({"event": "stage_started", "stage_id": stage})
        assert write.call_args.args[1]["stage_id"] == stage
    read.return_value = dict(row, run_id=timing.TIMING_ID)
    with pytest.raises(RunAdmissionError, match="changed run_id"):
        timing.progress(tick=42)
    assert write.call_count == 2
