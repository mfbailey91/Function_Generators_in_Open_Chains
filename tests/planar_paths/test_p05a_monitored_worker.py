"""No live registration, authority, or scientific launch in these checks."""

import json
import os
import subprocess
import sys
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import MODE, TIMING_ID
from inequality_mechanisms.audits.planar_paths import (
    PlanarRunAdmission,
    RunAdmissionError,
    RunInput,
)
from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as supervisor,
)
from inequality_mechanisms.experiments.planar_paths import p05a_diagnostic as diagnostic
from inequality_mechanisms.experiments.planar_paths import p05a_execution as execution
from inequality_mechanisms.experiments.planar_paths import p05a_worker as worker
from inequality_mechanisms.search.timed_paths_streaming import (
    solve_timed_path_streaming,
    timing_progress,
)


@pytest.mark.parametrize("read_only", [False, True])
def test_no_direct_worker_access_to_monitored_graph(tmp_path, read_only):
    with pytest.raises(RunAdmissionError, match="ticket"):
        diagnostic._worker_monitor(
            tmp_path, TIMING_ID, {"resource_mode": MODE}, None, read_only
        )
    with pytest.raises(RunAdmissionError, match="unexpected"):
        diagnostic._worker_monitor(
            tmp_path, TIMING_ID, {}, {"resource_mode": MODE}, read_only
        )


def test_frame_escaping_rejected_before_debit(tmp_path, monkeypatch):
    repo = tmp_path / "checkout"
    repo.mkdir()
    authority = SimpleNamespace(
        path=tmp_path / "test-authority", reserve_readback=Mock(), read_meter=Mock()
    )
    identity = ProductionIdentity(
        "a" * 40, "b" * 64, "c" * 64, "d" * 64, f"planar_2r_p05a_v1/{TIMING_ID}"
    )
    run = PlanarRunAdmission(
        TIMING_ID,
        "test",
        "admitted",
        "unit test",
        RunInput("config.json", identity.config_digest),
        RunInput("bank.json", identity.bank_digest),
        RunInput("task.json", identity.task_digest),
    )
    config = {
        "timing_work": dict.fromkeys(worker.PHASES, {}),
        "sealed_verification": {"cpu_seconds": 10, "wall_seconds": 12},
        "recovery_limits": {
            "temporary_bytes": 10000,
            "combined_bytes": 20000,
            "rss_bytes": 2**31,
        },
    }
    package = SimpleNamespace(
        manifest_sha256="e" * 64,
        status="completed",
        retained_bytes=42,
        identity=identity,
    )
    final = SimpleNamespace(
        record=json.dumps({"manifest_sha256": package.manifest_sha256})
    )
    monkeypatch.setattr(
        execution, "load_p05a_diagnostic_admission", lambda *a, **kw: (run, config)
    )
    monkeypatch.setattr(
        execution, "worker_source_revision", lambda *a: identity.source_revision
    )
    monkeypatch.setattr(
        execution, "eligible_p05a_readback", lambda *a, **kw: nullcontext((None, final))
    )
    monkeypatch.setattr(execution, "verify_sealed_p05a", lambda *a, **kw: package)
    inputs = {phase: '"' * 200 for phase in worker.PHASES}
    digests = dict.fromkeys(worker.PHASES, "f" * 64)
    monkeypatch.setattr(execution, "_sealed_input", lambda *a: (inputs, digests))
    monkeypatch.setattr(execution, "MAX_FRAME_BYTES", 512)
    with pytest.raises(ProductionResumeError, match="frame allowance"):
        execution.readback_diagnostic_seal(repo, TIMING_ID, authority, identity)
    authority.reserve_readback.assert_not_called()


def test_worker_status_and_bounded_proof_events(tmp_path, monkeypatch):
    snapshots = []
    monkeypatch.setattr(
        supervisor, "progress", lambda **values: snapshots.append(values)
    )
    scope = SimpleNamespace(
        monitor_path=tmp_path / "worker_progress.json",
        read_only=True,
        reader_proof_limits={"max_transition_cells": 7, "max_relaxations": 3},
    )
    stream = worker._WorkerEvents(scope, 1024)
    event = {
        "event": "p05a_timing_proof",
        "evaluated_cells": 7,
        "attempted_relaxations": 3,
    }
    stream.collect(event)
    assert snapshots[-1]["evaluated_cells"] == 7
    with pytest.raises(ValueError, match="proof work"):
        stream.collect(event)
    assert stream.events == [event]
    with pytest.raises(ValueError, match="frame"):
        stream.collect({"event": "x" * 2048})


def test_progress_reports_ticks_without_changing_solution():
    def solve():
        return solve_timed_path_streaming(
            2,
            [(0, 1)],
            3,
            0,
            1,
            lambda ids, d: (np.ones(len(ids)), np.zeros(len(ids), dtype=bool)),
        )

    original = solve()
    snapshots = []
    token = timing_progress.set(snapshots.append)
    try:
        assert solve() == original
    finally:
        timing_progress.reset(token)
    assert [s["tick"] for s in snapshots if s["stage"] == "certified"] == [0, 1, 2]
    assert snapshots[-1]["stage"] == "reconstruction"


def test_observer_death_stops_disposable_worker_and_preserves_counters(tmp_path):
    # The helper only exercises worker lifetime. It cannot open a run.
    code = """
import os, sys, time, pathlib, subprocess
sys.path.insert(0, sys.argv[1])
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as monitor, p05a_worker,
)
folder = pathlib.Path(sys.argv[2])
monitor.job_path = lambda _run_id: folder
path = folder / "worker_progress.json"
with subprocess.Popen(
    [sys.executable, "-I", "-B", "-c", "import sys;sys.stdin.buffer.read()"],
    stdin=subprocess.PIPE,
) as publisher:
    status = dict(driver_pid=os.getppid(), pid=publisher.pid, state="running",
                  run_id=monitor.TIMING_ID, monotonic=time.monotonic(),
                  role="verify", source_revision="dummy")
    monitor._write(folder / "status.json", status)
    ticket = dict(run_id=monitor.TIMING_ID, resource_mode=monitor.MODE,
                  role="readback", source_revision="dummy", progress_path=str(path),
                  parent_pid=os.getppid())
    with p05a_worker._supervised_lifetime(ticket):
        monitor.bind_progress(path)
        monitor.progress(tick=8, evaluated_cells=12)
        publisher.communicate(timeout=5)
        assert publisher.returncode == 0
        time.sleep(4)
"""
    child = subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            "-c",
            code,
            str(Path(worker.__file__).parents[3]),
            str(tmp_path),
        ],
        timeout=30,
        capture_output=True,
    )
    assert child.returncode == 75, child.stderr
    latest = json.loads((tmp_path / "worker_progress.json").read_text())
    assert (latest["tick"], latest["evaluated_cells"]) == (8, 12)
    assert latest["error"] == "ProcessLookupError"
    heartbeat = json.loads((tmp_path / "status.json").read_text())
    assert latest["monotonic"] - heartbeat["monotonic"] < 2.0
    assert latest["pid"] != os.getpid() and latest["monotonic"] <= time.monotonic()
