"""Spatial-only coordination controls without a numerical start or live key."""

import json
import os
import subprocess
import sys
import time
from dataclasses import asdict
from pathlib import Path

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import (
    SPATIAL_BUDGET,
    SPATIAL_MODE,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as driver
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    V6_ID,
    monitored_timing_caps,
)

MIB = 1024**2


def test_spatial_phase_caps_reconcile_with_the_approved_draft():
    proposal = json.loads(
        (Path(__file__).resolve().parents[2] / SPATIAL_BUDGET.path).read_bytes()
    )
    approved = proposal["proposed_lifecycle"]
    caps = monitored_timing_caps(SPATIAL_ID)
    for role in driver._ROLES:
        phase = caps.phase(role)
        assert asdict(phase) == approved["phase_budgets"][role]
        assert phase.aggregate_cpu_seconds == (
            phase.worker_cpu_seconds
            + phase.supervisor_cpu_seconds
            + phase.termination_margin_seconds
        )
    assert (
        caps.aggregate_cpu_seconds == 3 * 93_600 + caps.handoff_cpu_seconds == 288_000
    )
    assert caps.wall_seconds == 3 * 115_200 + caps.handoff_wall_seconds == 360_000
    assert (driver.SPATIAL_STOP_BYTES, driver.SPATIAL_CEILING_BYTES) == (
        3584 * MIB,
        4096 * MIB,
    )
    assert caps != monitored_timing_caps(V6_ID)


@pytest.mark.parametrize("role", driver._ROLES)
@pytest.mark.parametrize(
    "field,limit,stop",
    [
        ("worker_seconds", 90_000, "worker_cpu"),
        ("supervision_seconds", 3_000, "supervisor_cpu"),
        ("cpu_seconds", 93_600 - 600, "cpu_reserve"),
        ("wall_seconds", 115_200 - 12, "wall_limit"),
        ("total_cpu_seconds", 280_800 - 600, "cpu_reserve"),
        ("total_wall_seconds", 345_600 - 12, "wall_limit"),
    ],
)
def test_spatial_stops_preserve_the_handoff_and_termination_reserves(
    role, field, limit, stop
):
    row = driver._new_sample(role)
    row[field] = limit - 0.001
    assert driver._watch_limits(row, SPATIAL_ID) is None
    row[field] = limit
    with pytest.raises(TimeoutError, match=stop):
        driver._stop_if_limited(row, SPATIAL_ID)
    assert row["stop"] == stop


@pytest.mark.parametrize(
    "peak,breach",
    [
        (3584 * MIB, False),
        (3584 * MIB + 1, False),
        (4096 * MIB, False),
        (4096 * MIB + 1, True),
    ],
)
def test_spatial_tree_stop_and_ceiling_are_distinct(peak, breach):
    row = driver._new_sample("verify")
    observer = os.getpid()
    driver._sample(
        row,
        {observer: (100, 0.25), observer + 1: (peak - 100, 0.5)},
        now=1,
        last=0,
        start=0,
        phase_start=0,
        baseline=0,
        driver=observer + 1,
        run_id=SPATIAL_ID,
    )
    assert row["observed_ceiling_breach"] is breach
    assert driver._watch_limits(row, V6_ID) == "observed_rss"
    assert driver._watch_limits(row, SPATIAL_ID) == (
        "observed_rss" if peak > 3584 * MIB else None
    )


@pytest.mark.parametrize(
    "intervals,reason",
    [
        ([2.0, 2.01], None),
        ([5, 5], None),
        ([4, 4, 2.01], "cumulative_observer_gap"),
        ([5.01], "observer_gap"),
    ],
)
def test_spatial_flags_and_debits_entire_gap_once(intervals, reason):
    row = driver._new_sample("independent_replay")
    for n, gap in enumerate(intervals):
        clocks = (gap, 0.2) if n % 2 else (0.2, gap)
        driver.sampling.record_interval(row, *clocks, 0.02, 0.01)
    assert row["flagged_seconds"] == sum(g for g in intervals if g > 2)
    assert driver._watch_limits(row, SPATIAL_ID) == reason


def test_spatial_job_cannot_be_relocated_by_home_or_taken_by_timing(
    tmp_path, monkeypatch
):
    canonical = driver.job_path(SPATIAL_ID)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert driver.job_path(SPATIAL_ID) == canonical
    assert canonical.name == SPATIAL_ID and canonical.parent.name == "Study A"
    with pytest.raises(RunAdmissionError, match="exact successor"):
        driver.launch(tmp_path, V6_ID)
    assert not list(tmp_path.iterdir())


def test_spatial_requires_durable_private_location_and_fresh_claim(
    tmp_path, monkeypatch
):
    parent = tmp_path.resolve() / "Study A"
    parent.mkdir(mode=0o700)
    repo = parent / "work"
    repo.mkdir()
    folder = parent / SPATIAL_ID
    monkeypatch.setattr(driver, "job_path", lambda _: folder)
    driver.require_spatial_location(repo)
    parent.chmod(0o755)
    with pytest.raises(RunAdmissionError, match="private"):
        driver.require_spatial_location(repo)
    parent.chmod(0o700)
    alias = parent.with_name("alias")
    alias.symlink_to(parent, target_is_directory=True)
    with pytest.raises(RunAdmissionError, match="unaliased"):
        driver._require_private_directory(alias)
    with pytest.raises(RunAdmissionError, match="checkout"):
        driver.require_spatial_location(alias / "work")
    assert driver.status(SPATIAL_ID)["state"] == "not_started"
    assert not folder.exists()
    first = driver._provision(folder)
    original = first.path.read_bytes()
    driver._write(folder / "status.json", dict(run_id=SPATIAL_ID, state="interrupted"))
    assert driver.status(SPATIAL_ID)["state"] == "interrupted"
    with pytest.raises(FileExistsError):
        driver._provision(folder)
    assert first.path.read_bytes() == original


def test_spatial_censor_reaps_a_disposable_child_and_revokes_liveness(
    tmp_path, monkeypatch
):
    with subprocess.Popen(
        [sys.executable, "-IB", "-c", "import time; time.sleep(20)"],
        start_new_session=True,
    ) as child:
        monkeypatch.setattr(
            driver,
            "tree_sample",
            lambda: {os.getpid(): (100, 0.2), child.pid: (3584 * MIB, 0.1)},
        )
        start = time.monotonic()
        job = dict(run_id=SPATIAL_ID, start=start, start_civil=time.time(), phases=[])
        row = driver._new_sample("generation")
        with pytest.raises(TimeoutError, match="observed_rss"):
            driver._observe(child, tmp_path, job, row, 0, start)
        assert child.poll() is not None
        assert not (tmp_path / "liveness.json").exists()
        assert row["stop"] == "observed_rss" and not row["observed_ceiling_breach"]


def test_spatial_readback_rejects_wrong_mode_limits_and_replayed_charges():
    identity = ProductionIdentity(
        "1" * 40, "a" * 64, "b" * 64, "c" * 64, f"diagnostic/{SPATIAL_ID}"
    )
    rows = []
    for n, role in enumerate(driver._ROLES, 1):
        row = driver._new_sample(role)
        driver.sampling.record_interval(row, 0.2, 0.2, 0.01, 0)
        row.update(
            samples=1,
            reports=1,
            max_reporting_seconds=0.2,
            returncode=0,
            peak_tree_rss_bytes=3000 * MIB,
            worker_seconds=10,
            supervision_seconds=2,
            cpu_seconds=12,
            wall_seconds=14,
            total_cpu_seconds=12 * n,
            total_wall_seconds=14 * n,
        )
        rows.append(row)
    job = dict(
        state="completed",
        resource_mode=SPATIAL_MODE,
        static_v3_qualified=False,
        run_id=SPATIAL_ID,
        identity=asdict(identity),
        source_revision=identity.source_revision,
        phases=rows,
        total_cpu_seconds=36,
        total_wall_seconds=42,
        degraded_sampling=False,
        approved_caps=asdict(monitored_timing_caps(SPATIAL_ID)),
        sampling_policy=driver.v6_sampling_policy(),
    )
    driver._verify_totals(job, identity)
    for overrides in (
        {"resource_mode": driver.MODE},
        {"approved_caps": asdict(monitored_timing_caps(V6_ID))},
        {"total_cpu_seconds": 280_801},
        {"total_wall_seconds": 345_601},
    ):
        with pytest.raises(RunAdmissionError):
            driver._verify_totals(job | overrides, identity)
    for overrides in (
        {"total_cpu_seconds": 24},
        {"peak_tree_rss_bytes": 3584 * MIB + 1},
        {"worker_seconds": 11},
    ):
        with pytest.raises(RunAdmissionError):
            driver._verify_totals(
                job | {"phases": [*rows[:-1], rows[-1] | overrides]}, identity
            )
