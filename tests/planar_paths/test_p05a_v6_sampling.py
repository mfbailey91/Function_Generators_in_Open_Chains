"""Clock, identity, charge and native reporting controls with no real authority."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as timing
from inequality_mechanisms.experiments.planar_paths import p05a_sampling as sampling
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V5_ID,
    V6_ID,
)


@pytest.mark.parametrize("role", timing._ROLES)
@pytest.mark.parametrize("civil", [True, False])
@pytest.mark.parametrize(
    "intervals,stop",
    [
        ([2], None),
        ([2.000001], None),
        ([5], None),
        ([5.000001], "observer_gap"),
        ([5, 5], None),
        ([5, 3, 2.000001], "cumulative_observer_gap"),
        ([2.535593032836914], None),
    ],
)
def test_one_charge_per_sample(role, civil, intervals, stop):
    row = timing._new_sample(role)
    for gap in intervals:
        mono, wall = (0.2, gap) if civil else (gap, 0.2)
        sampling.record_interval(row, mono, wall, 0.05, 0.1)
        row["samples"] += 1
    row.update(reports=1, max_reporting_seconds=2.535593)
    assert timing._watch_limits(row, V6_ID) == stop
    assert row["flagged_seconds"] == sum(x for x in intervals if x > 2)
    assert row["degraded_sampling"] is (max(intervals) > 2)
    assert sampling.valid_cadence(row) == (stop is None)
    if max(intervals) > 2:
        assert timing._watch_limits(row, V5_ID) == "observer_gap"
        row["flagged_count"] -= 1
        assert not sampling.valid_cadence(row)


@pytest.fixture
def heartbeat(monkeypatch, tmp_path):
    row = dict(
        pid=42,
        driver_pid=43,
        observer_birth=84,
        driver_birth=86,
        run_id=V6_ID,
        repo=str(tmp_path),
        root="external",
        role="verify",
        start=10.0,
        source_revision="a" * 40,
        state="running",
        monotonic=99.0,
        civil=100.0,
        recovered=True,
        flagged_seconds=0.0,
        sequence=2,
    )
    monkeypatch.setattr(
        sampling,
        "time",
        SimpleNamespace(
            monotonic=lambda: 101.03575524990447,
            time=lambda: 102.0,
            sleep=lambda _: None,
        ),
    )
    monkeypatch.setattr(sampling, "process_start", lambda pid: 2 * pid)
    monkeypatch.setattr(
        sampling, "os", SimpleNamespace(getpid=lambda: 43, getppid=lambda: 42)
    )
    monkeypatch.setattr(timing, "job_path", lambda run: tmp_path)
    return row, tmp_path / "worker_progress.json"


@pytest.mark.parametrize(
    "key,value",
    [
        ("role", "generation"),
        ("source_revision", "b" * 40),
        ("pid", 45),
        ("driver_birth", 1),
        ("sequence", 1),
        ("sequence", True),
        ("monotonic", 98.0),
        ("state", "failed"),
        ("civil", float("nan")),
        ("flagged_seconds", 10.1),
        ("recovered", 1),
    ],
)
def test_loss_is_latched(heartbeat, monkeypatch, key, value):
    row, path = heartbeat
    observer = timing._DriverObserver(path, row)
    monkeypatch.setattr(timing, "_read", lambda _: row.copy())
    assert observer.failure() is None
    before = row[key]
    row[key] = value
    reason = observer.failure(force=True)
    assert reason and "observer_lost" in reason
    row[key] = before
    assert observer.failure(force=True) == reason


@pytest.mark.parametrize("driver", [True, False])
@pytest.mark.parametrize("age", [2.0, 2.0357552499044687, 5.0, 5.0001])
def test_v6_fresh_boundary_and_recovery(heartbeat, monkeypatch, driver, age):
    row, path = heartbeat
    if not driver:
        monkeypatch.setattr(sampling.os, "getppid", lambda: 43)
    clock = SimpleNamespace(
        monotonic=lambda: 100.0, time=lambda: 100.0, sleep=lambda _: None
    )
    monkeypatch.setattr(sampling, "time", clock)
    row.update(monotonic=100.0 - age, civil=100.0 - age)

    def read(fresh, items):
        return sampling.checked_heartbeat(
            path, V6_ID, row, in_driver=driver, fresh=fresh, read=lambda _: next(items)
        )

    if age > 5:
        with pytest.raises(RunAdmissionError, match="Expired"):
            read(False, iter([row]))
        return
    for _ in range(3):
        assert read(False, iter([row])) == row
    recovery = row | dict(sequence=3, monotonic=99.9, civil=99.9, recovered=False)
    recovered = row | dict(sequence=4, monotonic=100.0, civil=100.0)
    assert read(True, iter([row, recovery, recovered])) == (
        row if age <= 2 else recovered
    )


@pytest.mark.parametrize("role", timing._ROLES)
def test_receipt_cpu_can_reach_supervisor_limit(monkeypatch, role):
    now = time.monotonic()
    job = dict(start=now, start_civil=time.time(), phases=[], run_id=V6_ID)
    row = timing._new_sample(role)
    row.update(worker_pid=1, worker_seconds=50_000.0, phase_civil=time.time())
    monkeypatch.setattr(timing, "_total_cpu", lambda: 52_999.99)
    timing._final_cost(job, row, 0.0, now)
    assert row["supervision_seconds"] < 3000
    monkeypatch.setattr(timing, "_total_cpu", lambda: 53_000.0)
    with pytest.raises(TimeoutError, match="supervisor_cpu"):
        timing._final_cost(job, row, 0.0, now)
    monkeypatch.setattr(timing, "_total_cpu", lambda: 49_999.0)
    with pytest.raises(RunAdmissionError, match="Impossible"):
        timing._final_cost(job, row, 0.0, now)


def test_one_exclusive_claim_even_on_race(tmp_path):
    def claim(_):
        try:
            return timing._provision(tmp_path / "private").path.exists()
        except FileExistsError:
            return False

    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(claim, [1, 2])) == [False, True]


_DRIVER = """
import os,sys,time,subprocess,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as timing
folder=Path(sys.argv[2])
dispatch=json.loads(sys.stdin.buffer.readline())
path=folder/"worker_progress.json"
before=timing._read(folder/"liveness.json")
assert before["sequence"]>=1
guard=timing._DriverObserver(path,before)
child=subprocess.Popen([sys.executable,"-IB","-c",dispatch["child"],sys.argv[1],str(path)])
while child.poll() is None:
    assert guard.failure(force=True) is None
    time.sleep(.1)
assert child.returncode==0
"""

_CHILD = """
import sys,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as timing
path=Path(sys.argv[2])
timing.bind_progress(path,timing.P05A_SOFTWARE_QUALIFICATION_ID)
start=time.monotonic()
seq=set()
while time.monotonic()-start<3.6:
    timing.progress(tick=len(seq))
    seq.add(timing._read(path.parent/"liveness.json")["sequence"])
    busy=time.monotonic()+.15
    while time.monotonic()<busy:
        pass
assert len(seq)>8
"""


def test_busy_child_keeps_genuine_samples_through_blocked_reporting(
    tmp_path, monkeypatch
):
    if sys.platform != "darwin":
        with pytest.raises(OSError, match="Darwin"):
            timing.process_start(os.getpid())
        return
    import json

    root = Path(__file__).resolve().parents[2]
    original = timing._announce
    delays = []

    def block(path, job, row):
        if not delays:
            delays.append(time.monotonic())
            time.sleep(2.535593)
        original(path, job, row)

    monkeypatch.setattr(timing, "_announce", block)
    (tmp_path / "generation.log").touch()
    row = timing._new_sample("generation")
    with subprocess.Popen(
        [sys.executable, "-IB", "-c", _DRIVER, str(root / "src"), str(tmp_path)],
        stdin=subprocess.PIPE,
        start_new_session=True,
    ) as driver:
        now = time.monotonic()
        job = dict(
            pid=os.getpid(),
            driver_pid=driver.pid,
            observer_birth=timing.process_start(os.getpid()),
            driver_birth=timing.process_start(driver.pid),
            start=now,
            start_civil=time.time(),
            role="generation",
            source_revision="a" * 40,
            state="running",
            repo=str(tmp_path),
            root="disposable",
            phases=[],
            run_id=timing.P05A_SOFTWARE_QUALIFICATION_ID,
        )
        timing._observe(
            driver,
            tmp_path,
            job,
            row,
            timing._total_cpu(),
            now,
            json.dumps(dict(child=_CHILD)).encode(),
        )
    assert row["reports"] >= 2 and row["max_reporting_seconds"] >= 2.535593
    assert row["samples"] > 12 and row["flagged_count"] == 0
    assert not (tmp_path / "liveness.json").exists()
    assert timing._read(tmp_path / "worker_progress.json")["tick"] > 8
    assert sampling.valid_cadence(row)
    print(json.dumps(row, sort_keys=True))


def test_failed_reporter_is_terminal_and_drops_pending_updates():
    def reject(_):
        raise OSError("storage unavailable")

    reporter = sampling.Reporter(reject)
    row = timing._new_sample("verify")
    reporter.submit(row)
    with pytest.raises(OSError, match="storage unavailable"):
        reporter.close(row)
    with pytest.raises(RuntimeError, match="already closed"):
        reporter.submit(row)


def test_worker_cannot_rebind_identity_after_startup(heartbeat, monkeypatch):
    row, path = heartbeat
    monkeypatch.setattr(sampling.os, "getppid", lambda: 43)
    row.update(monotonic=101.0, civil=102.0)
    monkeypatch.setattr(timing, "_PROGRESS", None)
    monkeypatch.setattr(timing, "_read", lambda _: row.copy())
    timing.bind_progress(path, V6_ID, expected=row)
    row.update(role="generation", sequence=3)
    with pytest.raises(RunAdmissionError, match="identity changed"):
        timing.bind_progress(path, V6_ID)
    with pytest.raises(RunAdmissionError, match="identity changed"):
        timing.progress(tick=1)
    assert not path.exists()


@pytest.mark.parametrize("counter", [-1.0, float("nan"), float("inf"), True])
def test_invalid_counter_is_not_hidden_by_other_processes(counter):
    with pytest.raises(RunAdmissionError, match="Invalid process-tree"):
        timing._sample(
            timing._new_sample("generation"),
            {os.getpid(): (100, 10.0), 1: (100, counter)},
            now=1.0,
            last=0.0,
            start=0.0,
            phase_start=0.0,
            baseline=0.0,
            driver=1,
        )
