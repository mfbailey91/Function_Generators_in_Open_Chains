"""Disposable driver and worker checks with no scientific run or live authority."""

import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_p05a_recovery import _LIMITS, _RUN, _SHARDS, _isolated_repo

from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as timing,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_meter as meter,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_recovery as recovery,
)


def _status(folder):
    return dict(
        run_id=timing.V3_ID,
        driver_pid=os.getpid(),
        pid=os.getppid(),
        role="generation",
        state="running",
        start=time.monotonic(),
        monotonic=time.monotonic(),
        root="disposable",
        repo=str(folder),
        source_revision="dummy",
    )


@pytest.fixture
def dummy_publisher(tmp_path, monkeypatch):
    # A sandbox may disallow signaling the test runner's own parent. Use a
    # distinct live test PID for unit checks and a real process chain below.
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", "import sys;sys.stdin.buffer.read()"],
        stdin=subprocess.PIPE,
    ) as publisher:
        monkeypatch.setattr(timing.os, "getppid", lambda: publisher.pid)
        monkeypatch.setattr(timing, "job_path", lambda run: tmp_path)
        try:
            yield _status(tmp_path)
        finally:
            publisher.communicate(timeout=5)


@pytest.mark.parametrize(
    "field,value",
    [
        ("driver_pid", -1),
        ("pid", -1),
        ("role", "verify"),
        ("state", "failed"),
        ("run_id", timing.SUCCESSOR_ID),
        ("source_revision", "replacement"),
        ("start", -1),
        ("repo", "/other"),
        ("root", "other"),
        ("monotonic", False),
    ],
)
def test_driver_observer_latches_wrong_identity(
    tmp_path, dummy_publisher, field, value
):
    status = tmp_path / "status.json"
    initial = dummy_publisher
    observer = timing._DriverObserver(tmp_path / "worker_progress.json", initial)
    timing._write(status, initial)
    assert observer.failure() is None
    timing._write(status, initial | {field: value})
    error = observer.failure(force=True)
    assert error and error.startswith("observer_lost ")
    timing._write(status, initial)
    assert observer.failure() == observer.failure(force=True) == error


def test_driver_observer_checks_exact_deadline_and_missing_status(
    tmp_path, monkeypatch, dummy_publisher
):
    status = tmp_path / "status.json"
    initial = dummy_publisher
    path = tmp_path / "worker_progress.json"
    observer = timing._DriverObserver(path, initial)
    timing._write(status, initial)
    now = initial["monotonic"] + 2
    monkeypatch.setattr(timing, "time", SimpleNamespace(monotonic=lambda: now))
    assert observer.failure() is None
    now += 0.00001
    assert "expired heartbeat" in observer.failure(force=True)
    status.unlink()
    assert "FileNotFoundError" in timing._DriverObserver(path, initial).failure()


# Delay two worker-local snapshots beyond the deadline while the driver and
# publisher run independently. Keep holding the GIL when the publisher freezes.
_BUSY_WORKER = """
import os, pathlib, sys, threading, time
sys.path.insert(0, sys.argv[1])
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as timing, p05a_worker,
)
folder = pathlib.Path(sys.argv[2])
timing.job_path = lambda run_id: folder
path = folder / "worker_progress.json"
ticket = dict(run_id=timing.V3_ID, resource_mode=timing.MODE, role="phase",
              parent_pid=os.getppid(), attempt={"phase": "generation"},
              source_revision="dummy", progress_path=str(path))
background_reads = []
read = timing._read
def track_reads(item):
    if threading.current_thread() != threading.main_thread():
        background_reads.append(item)
    return read(item)
timing._read = track_reads

def hold(seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        pass

with p05a_worker._supervised_lifetime(ticket):
    timing.bind_progress(path, timing.V3_ID)
    sys.setswitchinterval(15)
    intervals = []
    for tick in (1, 2):
        stamp = timing._read(folder / "status.json")["monotonic"]
        started = time.monotonic()
        hold(2.1)
        ended = time.monotonic()
        assert ended - stamp > 2
        intervals.append([started, ended])
        time.sleep(0.05)
        timing.progress(tick=tick, evaluated_cells=12*tick, intervals=intervals,
                        background_reads=len(background_reads))
    (folder / "freeze").touch()
    hold(6)
"""


def _run_disposable(folder, monkeypatch):
    repo, root, _ = _isolated_repo(
        folder,
        monkeypatch,
        run_id=_RUN,
        shards=_SHARDS,
        configuration={
            "recovery_limits": _LIMITS | {"cpu_microseconds": 41_000_000},
            "allowance": {
                "generation_cpu_seconds": 30,
                "replay_cpu_seconds": 10,
                "retry_cpu_seconds": 1,
            },
        },
    )
    path = folder / "worker_progress.json"
    status = folder / "status.json"
    initial = _status(folder)
    monkeypatch.setattr(timing, "job_path", lambda run_id: folder)
    observer = timing._DriverObserver(path, initial)
    monkeypatch.setattr(timing, "_DRIVER_OBSERVER", observer)
    reads = []
    read = timing._read

    def track(item):
        row = read(item)
        if item == status:
            reads.append(row["monotonic"])
        return row

    monkeypatch.setattr(timing, "_read", track)
    stop = threading.Event()

    def publish():
        while not stop.wait(0.1) and not (folder / "freeze").exists():
            timing._write(status, dict(initial, monotonic=time.monotonic()))

    store = meter.DurableSupervisor.provision(folder / "test-authority", b"x" * 32)
    with recovery.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        request = writer.begin_attempt(30_000_000)
        driver = meter.AttemptMeter(store, request, root)
        timing._write(status, dict(initial, monotonic=time.monotonic()))
        publisher = threading.Thread(target=publish)
        publisher.start()
        try:
            code = driver.run(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    "-c",
                    _BUSY_WORKER,
                    str(Path(timing.__file__).parents[3]),
                    str(folder),
                ],
                cwd=repo,
                wall_seconds=20,
            )
            reaped = time.monotonic()
        finally:
            stop.set()
            publisher.join()
        receipt = driver.finish()
        assert writer.settle_attempt() == receipt
    assert code == -signal.SIGKILL and (folder / "freeze").exists()
    assert 2 <= reaped - read(status)["monotonic"] <= 2.5
    assert receipt.status == "censored" and receipt.cpu_microseconds > 0
    report = store.measurements_for(request)
    (child,) = report["children"]
    assert child["exit"] == code and child["cpu_microseconds"] > 0
    assert child["stop"] == report["observer_stop"] == observer.failure()
    assert "expired heartbeat" in child["stop"]
    last = read(path)
    assert last["pid"] == child["pid"]
    assert (last["tick"], last["evaluated_cells"], last["background_reads"]) == (
        2,
        24,
        0,
    )
    assert len(last["intervals"]) == 2
    for start, end in last["intervals"]:
        assert end - start > 2
        assert len({stamp for stamp in reads if start <= stamp <= end}) >= 2


def test_busy_worker_survives_live_publisher_then_driver_stops_on_freeze(tmp_path):
    # Isolate the driver's OS lifetime RSS from unrelated tests in this suite.
    code = """
import pathlib, sys
sys.path[:0] = sys.argv[1:3]
import pytest
from test_p05a_driver_guard import _run_disposable
with pytest.MonkeyPatch.context() as patch:
    _run_disposable(pathlib.Path(sys.argv[3]), patch)
"""
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            code,
            str(Path(__file__).parent),
            str(Path(timing.__file__).parents[3]),
            str(tmp_path),
        ],
        check=True,
        timeout=45,
    )
