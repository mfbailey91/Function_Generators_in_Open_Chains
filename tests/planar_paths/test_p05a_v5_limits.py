"""Check the v5 and v6 writers and sealed reader use distinct admitted worker caps."""

import json
import os
from types import SimpleNamespace

import pytest

from inequality_mechanisms.audits.p05a_monitored_admission import MODE, V4_ID
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths import (
    p05a_bounded_timing as timing,
)
from inequality_mechanisms.experiments.planar_paths import p05a_diagnostic as diagnostic
from inequality_mechanisms.experiments.planar_paths import p05a_execution as execution
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V5_ID,
    V6_ID,
    monitored_timing_caps,
)


@pytest.mark.parametrize("run_id", [V5_ID, V6_ID])
def test_caps_add_up_with_handoff_and_teardown(run_id):
    limits = monitored_timing_caps(run_id)
    phases = tuple(
        limits.phase(r) for r in ("generation", "independent_replay", "verify")
    )
    assert (
        sum(p.aggregate_cpu_seconds for p in phases) + limits.handoff_cpu_seconds
        == 230_400
    )
    assert sum(p.wall_seconds for p in phases) + limits.handoff_wall_seconds == 288_000
    assert all(
        p.worker_cpu_seconds + p.supervisor_cpu_seconds + p.termination_margin_seconds
        == p.aggregate_cpu_seconds
        for p in phases
    )


@pytest.mark.parametrize(
    ("run_id", "reader_seconds"), [(V4_ID, 18_000), (V5_ID, 82_800), (V6_ID, 82_800)]
)
def test_sealed_ticket_reads_role_limit_instead_of_writer_limit(
    tmp_path, monkeypatch, run_id, reader_seconds
):
    budget = monitored_timing_caps(run_id)
    config = {
        "resource_mode": MODE,
        "limits": {"worker_cpu_seconds": budget.generation.worker_cpu_seconds},
        "sealed_verification": {"cpu_seconds": budget.verify.aggregate_cpu_seconds},
        "recovery_limits": {"temporary_bytes": 2**27, "combined_bytes": 2**28},
    }
    repo = tmp_path / "repo"
    repo.mkdir()
    identity = ProductionIdentity(
        "a" * 40, "b" * 64, "c" * 64, "d" * 64, f"planar_2r_p05a_v1/{run_id}"
    )
    package = SimpleNamespace(retained_bytes=1, identity=identity)
    authority = SimpleNamespace(path=tmp_path / "auth")
    monkeypatch.setattr(
        execution,
        "_sealed_input",
        lambda *_: ({}, dict.fromkeys(("generation", "independent_replay"), "a")),
    )
    frame = execution._prepare_readback(
        run_id, config, package, authority, identity.source_revision
    )
    assert json.loads(frame.ticket)["worker_cpu_seconds"] == reader_seconds


def test_v6_monitor_accepts_only_correct_worker_cpu_for_the_role(tmp_path, monkeypatch):
    caps = monitored_timing_caps(V6_ID)
    repo = tmp_path / "repo"
    repo.mkdir()
    progress = tmp_path / "worker_progress.json"
    config = {
        "resource_mode": MODE,
        "limits": {"worker_cpu_seconds": caps.generation.worker_cpu_seconds},
        "transport": {"max_captured_output_including_header_bytes": 1000},
    }
    monkeypatch.setattr(timing, "bind_progress", lambda *_: None)
    monkeypatch.setattr(timing, "progress", lambda **_: None)
    monkeypatch.setattr(
        diagnostic,
        "sys",
        SimpleNamespace(flags=SimpleNamespace(isolated=True), dont_write_bytecode=True),
    )
    ticket = {
        "run_id": V6_ID,
        "role": "phase",
        "resource_mode": MODE,
        "parent_pid": os.getppid(),
        "source_revision": "a" * 40,
        "verifier_revision": "a" * 40,
        "progress_path": str(progress),
        "worker_cpu_seconds": caps.generation.worker_cpu_seconds,
        "capture_bytes": 1000,
    }
    assert diagnostic._worker_monitor(repo, V6_ID, config, ticket, False) == progress
    reader = ticket | {"role": "readback"}
    with pytest.raises(RunAdmissionError, match="live supervisor ticket"):
        diagnostic._worker_monitor(repo, V6_ID, config, reader, True)
    reader["worker_cpu_seconds"] = caps.verify.worker_cpu_seconds
    assert diagnostic._worker_monitor(repo, V6_ID, config, reader, True) == progress
    with pytest.raises(RunAdmissionError, match="live supervisor ticket"):
        diagnostic._worker_monitor(
            repo, V6_ID, config, reader | {"role": "phase"}, False
        )

    with pytest.raises(RunAdmissionError, match="live supervisor ticket"):
        diagnostic._worker_monitor(
            repo, V5_ID, config, reader | {"run_id": V5_ID}, True
        )
    with pytest.raises(RunAdmissionError, match="live supervisor ticket"):
        diagnostic._worker_monitor(
            repo, V6_ID, config, reader | {"worker_cpu_seconds": 82_800.0}, True
        )
