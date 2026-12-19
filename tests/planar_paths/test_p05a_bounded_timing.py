"""Monitor and claim controls that never spend a registered diagnostic."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import (
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ID,
    V4_ID,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as timing


def test_duplicate_job_preserves_existing_authority(tmp_path: Path) -> None:
    folder = tmp_path / "only"
    first = timing._provision(folder)
    before = first.path.read_bytes()
    with pytest.raises(FileExistsError):
        timing._provision(folder)
    with pytest.raises(RunAdmissionError):
        timing.require_active_supervisor(first, "generation")
    assert first.path.read_bytes() == before


@pytest.mark.parametrize(
    "old_id,new_id",
    [
        (TIMING_ID, SUCCESSOR_ID),
        (TIMING_ID, V3_ID),
        (TIMING_ID, V4_ID),
        (SUCCESSOR_ID, V3_ID),
        (SUCCESSOR_ID, V4_ID),
        (V3_ID, V4_ID),
    ],
)
def test_successor_status_is_distinct_and_read_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, old_id: str, new_id: str
) -> None:
    original = tmp_path / old_id
    original.mkdir()
    payload = {"run_id": old_id, "state": "failed"}
    timing._write(original / "status.json", payload)
    monkeypatch.setattr(timing, "job_path", lambda run_id: tmp_path / run_id)
    assert timing.status(old_id) == payload
    assert timing.status(new_id)["state"] == "not_started"
    assert set(tmp_path.iterdir()) == {original}
    successor = tmp_path / new_id
    successor.mkdir()
    timing._write(successor / "status.json", payload)
    with pytest.raises(RunAdmissionError, match="different run"):
        timing.status(new_id)


@pytest.mark.parametrize("run_id", [TIMING_ID, SUCCESSOR_ID, V3_ID])
def test_historical_run_has_no_launch_entry(tmp_path: Path, run_id: str) -> None:
    with pytest.raises(RunAdmissionError, match="exact successor"):
        timing.launch(tmp_path, run_id)
    assert list(tmp_path.iterdir()) == []


def test_detached_child_retains_exclusive_host_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(timing, "_lock_path", lambda: tmp_path / "host.lock")
    with timing._host_lock() as fd:
        child = subprocess.Popen(
            [sys.executable, "-I", "-B", "-c", "import sys;sys.stdin.buffer.read(1)"],
            pass_fds=(fd,),
            start_new_session=True,
            stdin=subprocess.PIPE,
        )
    try:
        with (
            pytest.raises(RunAdmissionError, match="coordinator is active"),
            timing._host_lock(),
        ):
            pytest.fail("Detached child lost its host claim")
    finally:
        child.communicate(b"1", timeout=10)
    assert child.returncode == 0
    with timing._host_lock():
        assert list(tmp_path.iterdir()) == [tmp_path / "host.lock"]


@pytest.mark.parametrize(
    "key,value,reason",
    [
        ("peak_tree_rss_bytes", 1792 * 2**20, None),
        ("peak_tree_rss_bytes", 1792 * 2**20 + 1, "observed_rss"),
        ("max_gap_seconds", 2, None),
        ("max_gap_seconds", 2.001, "observer_gap"),
        ("cpu_seconds", 21000, "cpu_reserve"),
        ("total_wall_seconds", 86400, "wall_limit"),
        ("supervision_seconds", 3000, "supervisor_cpu"),
        ("worker_seconds", 18000, "worker_cpu"),
    ],
)
def test_observed_stops(key: str, value: float, reason: str | None) -> None:
    row = timing._new_sample("generation")
    row[key] = value
    assert timing._watch_limits(row) == reason


def test_reaped_usage_does_not_count_a_worker_twice() -> None:
    row = timing._new_sample("generation")
    root = os.getpid()
    clock = dict(start=0.0, phase_start=0.0, baseline=0.0, driver=root + 1)
    before = {root: (100, 1.0), root + 1: (100, 2.0), root + 2: (100, 6.0)}
    timing._sample(row, before, now=1.0, last=0.0, **clock)
    timing._sample(
        row, {root: (100, 1.0), root + 1: (100, 8.0)}, now=2.0, last=1.0, **clock
    )
    assert row["cpu_seconds"] == 9
    assert row["supervision_seconds"] == 3
    assert row["peak_tree_rss_bytes"] == 300


@pytest.mark.parametrize("condition", ["rss", "lost"])
def test_outer_monitor_stops_dummy_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, condition: str
) -> None:
    def injected() -> dict[int, tuple[int, float]]:
        if condition == "lost":
            raise OSError("lost child observation")
        return {os.getpid(): (2**31 + 1, 0.0)}

    monkeypatch.setattr(timing, "tree_sample", injected)
    with subprocess.Popen(
        [sys.executable, "-I", "-c", "import time; time.sleep(10)"],
        start_new_session=True,
    ) as dummy:
        now = time.monotonic()
        row = timing._new_sample("generation")
        with pytest.raises(OSError):
            timing._observe(dummy, tmp_path, {"start": now}, row, 0.0, now)
        assert dummy.poll() is not None
        assert row["observed_ceiling_breach"] == (condition == "rss")
