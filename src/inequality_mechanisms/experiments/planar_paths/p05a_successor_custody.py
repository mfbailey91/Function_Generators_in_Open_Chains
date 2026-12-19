"""Read-only authentication of the recorded interrupted first timing attempt."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_monitored_admission import (
    ORIGINAL_ADMISSION,
    TIMING_ID,
)
from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    ProductionResumeError,
    _assert_no_symlink_components,
    _duplicate_safe_json,
    load_mission_registry,
    sha256_file,
)
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    _readback_key,
    _saved_diagnostic,
    recover_diagnostic_receipt,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import DurableSupervisor
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    _admitted_recovery_limits,
    _check_accounting,
    _check_admitted_contract,
    _check_journal,
    _check_supervisor,
    _new_payload,
    _require_single_link,
    _supervisor_key,
)


def interrupted_predecessor(repo: Path) -> dict[str, Any]:
    """Match the original live archive, journal and authority without appending."""
    from .p05a_bounded_timing import _read, _read_secret, job_path

    repo = repo.resolve(strict=True)
    folder = job_path(TIMING_ID)
    authority = DurableSupervisor(folder / "authority.json", _read_secret(folder))
    run = inspect_p05a_run(repo, TIMING_ID)
    saved = _saved_diagnostic(repo, TIMING_ID, authority)
    if run.config is None or saved is None:
        raise ProductionResumeError("P05A predecessor has no original custody")
    key, identity = saved
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    limits, caps, _, _ = _admitted_recovery_limits(repo, run.config)
    genesis = _new_payload(
        run.registered_root,
        registry.mission_id,
        identity,
        dict(run.expected_shards),
        limits,
        caps,
    )
    if (
        identity.source_revision != ORIGINAL_ADMISSION
        or _supervisor_key(genesis) != key
    ):
        raise ProductionResumeError("P05A predecessor admission differs")
    root = repo / run.registered_root
    _assert_no_symlink_components(repo, root, label="P05A interrupted predecessor")
    ledger_path = root / "resume.json"
    _require_single_link(ledger_path)
    ledger = _duplicate_safe_json(ledger_path)
    _check_admitted_contract(ledger, genesis)
    unsettled = _check_accounting(
        ledger, limits, authority.read_meter, key.contract_sha256
    )
    journal = _check_journal(root, ledger, key.contract_sha256)
    history = _check_supervisor(authority, key, ledger)
    receipt = recover_diagnostic_receipt(repo, TIMING_ID, authority, "generation")
    attempt, meter = receipt["attempt"], receipt["meter"]
    archive = root.lstat()
    pending = root / ".v4_pending"
    _assert_no_symlink_components(root, pending, label="P05A predecessor pending")
    if (
        unsettled is not None
        or [event.kind for event in history] != ["reserve", "settle"]
        or journal.reservations != 1
        or tuple(attempt["archive_root_inode"]) != (archive.st_dev, archive.st_ino)
        or attempt["attempt_id"] != "attempt_0001"
        or attempt["phase"] != "generation"
        or attempt["kind"] != "initial"
        or meter["status"] != "interrupted"
        or meter["cpu_microseconds"] != 505_667_569
        or ledger["completed_shards"] != []
        or ledger["pending_shard"] is not None
        or {member.name for member in root.iterdir()}
        != {"resume.json", "attempt_journal.jsonl", ".v4_pending"}
        or any(pending.iterdir())
        or authority.readback_reservation(_readback_key(TIMING_ID, identity))
        is not None
    ):
        raise ProductionResumeError(
            "P05A predecessor is not the one settled interruption"
        )
    status = _read(folder / "status.json")
    with authority._transaction() as state:
        if status != state.get("bounded_timing_v1"):
            raise ProductionResumeError("P05A predecessor monitor record differs")
    if (
        status["run_id"] != TIMING_ID
        or status["source_revision"] != identity.source_revision
        or status["role"] != "generation"
        or status["state"] != "failed"
        or not status["reason"].startswith("KeyboardInterrupt")
        or len(status["phases"]) != 1
    ):
        raise ProductionResumeError(
            "P05A predecessor has no settled operator interruption"
        )
    phase = status["phases"][0]
    return {
        "schema_version": "planar.paths.p05a.interrupted_predecessor.v1",
        "run_id": TIMING_ID,
        "identity": asdict(identity),
        "attempt_id": attempt["attempt_id"],
        "status": meter["status"],
        "cpu_microseconds": meter["cpu_microseconds"],
        "ledger_sha256": sha256_file(ledger_path),
        "attempt_journal_sha256": journal.sha256,
        "measurement_journal_sha256": meter["journal_sha256"],
        "custody_sha256": meter["custody_sha256"],
        "published_shards": 0,
        "replay_attempts": 0,
        "sealed_readbacks": 0,
        "verified_rows": 0,
        "outer_cpu_seconds": status["total_cpu_seconds"],
        "outer_wall_seconds": status["total_wall_seconds"],
        "observed_tree_rss_bytes": phase["peak_tree_rss_bytes"],
        "last_worker_progress": phase["worker_progress"],
    }
