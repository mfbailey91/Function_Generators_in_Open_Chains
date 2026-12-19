"""Monitor and claim controls that never spend a registered diagnostic."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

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
