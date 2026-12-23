"""Monitor and claim controls that never spend a registered diagnostic."""

import os
import subprocess
import sys
import time
from contextlib import nullcontext
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import (
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ID,
    V4_ID,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as timing
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V5_ID,
    V6_ID,
    monitored_timing_caps,
)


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
        (V4_ID, V5_ID),
        (V5_ID, V6_ID),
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


@pytest.mark.parametrize("run_id", [TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID])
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


@pytest.mark.parametrize(
    "role,worker,aggregate,wall",
    [
        ("generation", 64_800, 68_400, 82_800),
        ("independent_replay", 64_800, 68_400, 82_800),
        ("verify", 82_800, 86_400, 108_000),
    ],
)
def test_v5_observed_stops_hold_each_role_to_its_own_budget(
    role: str, worker: int, aggregate: int, wall: int
) -> None:
    thresholds = (
        ("worker_seconds", worker, "worker_cpu"),
        ("cpu_seconds", aggregate - 600, "cpu_reserve"),
        ("supervision_seconds", 3000, "supervisor_cpu"),
        ("wall_seconds", wall - 12, "wall_limit"),
        ("total_cpu_seconds", 230_400 - 7_200 - 600, "cpu_reserve"),
        ("total_wall_seconds", 288_000 - 14_400 - 12, "wall_limit"),
    )
    for field, value, expected in thresholds:
        row = timing._new_sample(role)
        row[field] = value - 0.001
        assert timing._watch_limits(row, V5_ID) is None
        row[field] = value
        with pytest.raises(TimeoutError, match=expected):
            timing._stop_if_limited(row, V5_ID)
        assert row["stop"] == expected


def test_v5_coordinator_inherits_enough_cpu_for_reader(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    limits = {}
    monkeypatch.setattr(
        timing.resource, "getrlimit", lambda _: (timing.resource.RLIM_INFINITY,) * 2
    )
    monkeypatch.setattr(
        timing.resource, "setrlimit", lambda which, pair: limits.update({which: pair})
    )
    timing._coordinator_limits(V5_ID, apply=False)
    assert limits == {}
    timing._coordinator_limits(V5_ID)
    assert limits[timing.resource.RLIMIT_CPU] == (86_400, 86_400)
    assert limits[timing.resource.RLIMIT_FSIZE] == (32 * 1024**2 + 4100,) * 2
    monkeypatch.setattr(timing.resource, "getrlimit", lambda _: (86_399, 86_400))
    with pytest.raises(RunAdmissionError, match="Insufficient inherited resource"):
        timing._coordinator_limits(V5_ID, apply=False)


@pytest.mark.parametrize("run_id", [V4_ID, V5_ID, V6_ID])
def test_monitor_readback_uses_committed_run_and_role_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, run_id: str
) -> None:
    identity = ProductionIdentity(
        "1" * 40, "a" * 64, "b" * 64, "c" * 64, f"timing/{run_id}"
    )
    caps = monitored_timing_caps(run_id)
    legacy = run_id == V4_ID
    from inequality_mechanisms.experiments.planar_paths import (
        p05a_execution as execution,
    )

    science = "f" * 64
    receipts = {}
    rows = []
    for n, role in enumerate(timing._ROLES, 1):
        row = timing._new_sample(role)
        charge = dict(cpu_microseconds=n * 1_000_000, status="completed")
        receipt = dict(identity=asdict(identity), science_sha256=science)
        if role == "verify":
            charge.update(
                science_sha256=science,
                verifier_revision=identity.source_revision,
                manifest_sha256="e" * 64,
            )
            receipt.update(
                measurement=charge,
                manifest_sha256="e" * 64,
                accounting_key=execution._readback_key(run_id, identity),
            )
        else:
            request = dict(attempt_id=f"attempt_{n:04d}", binding_sha256=str(n) * 64)
            charge.update(request)
            receipt.update(
                attempt=request
                | dict(phase=role, kind="initial", cpu_cap_microseconds=10_000_000),
                meter=charge,
            )
        receipts[role] = receipt
        timing.sampling.record_interval(row, 0.2, 0.2, 0.01, 0)
        row.update(
            samples=1,
            reports=1,
            max_reporting_seconds=0.2,
            returncode=0,
            peak_tree_rss_bytes=1200,
            charged_microseconds=n * 1_000_000,
            charge_sha256=timing._digest(charge),
            worker_pid=n,
            worker_seconds=0.9,
            supervision_seconds=3.1,
            cpu_seconds=4.0,
            wall_seconds=6.0,
            total_cpu_seconds=4.0 * n,
            total_wall_seconds=6.0 * n,
        )
        rows.append(row)
    job = dict(
        state="completed",
        resource_mode=timing.MODE,
        static_v3_qualified=False,
        run_id=run_id,
        identity=asdict(identity),
        source_revision=identity.source_revision,
        phases=rows,
        repo=str(tmp_path),
        total_cpu_seconds=12.0,
        total_wall_seconds=18.0,
        science_sha256=science,
        limitations="test monitor",
        degraded_sampling=False,
        sampling_policy=timing.v6_sampling_policy(),
    )
    if not legacy:
        job["approved_caps"] = asdict(caps)
    monkeypatch.setattr(timing, "job_path", lambda _: tmp_path)
    monkeypatch.setattr(
        execution,
        "recover_diagnostic_receipt",
        lambda repo, run, auth, role: receipts[role],
    )
    monkeypatch.setattr(
        execution,
        "reaped_worker",
        lambda auth, receipt: (list(receipts.values()).index(receipt) + 1, 0.9),
    )
    authority = SimpleNamespace(
        path=tmp_path / "authority.json",
        _transaction=lambda: nullcontext({timing._KEY: job}),
    )
    report = timing.verified_monitor_report(authority, identity)
    assert ("approved_caps" in report) == (not legacy)
    for row in rows:
        for key, value in [
            ("charged_microseconds", row["charged_microseconds"] + 1),
            ("charged_microseconds", float(row["charged_microseconds"])),
            ("charge_sha256", rows[(row["worker_pid"]) % 3]["charge_sha256"]),
            ("cpu_seconds", 0.0),
            ("wall_seconds", float("nan")),
            ("total_cpu_seconds", 0.1),
            ("total_wall_seconds", 0.1),
        ]:
            original = row[key]
            row[key] = value
            with pytest.raises(RunAdmissionError, match="resource settlement"):
                timing.verified_monitor_report(authority, identity)
            row[key] = original
    job["total_cpu_seconds"] = caps.aggregate_cpu_seconds - caps.handoff_cpu_seconds + 1
    with pytest.raises(RunAdmissionError, match="completed bounded job"):
        timing.verified_monitor_report(authority, identity)
