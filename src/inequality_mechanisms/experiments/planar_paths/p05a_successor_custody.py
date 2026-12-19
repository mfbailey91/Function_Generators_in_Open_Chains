"""Read-only authentication of both settled P05A timing attempts."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_monitored_admission import (
    ORIGINAL_ADMISSION,
    PREDECESSOR,
    SUCCESSOR_ID,
    TIMING_ID,
    V2_ADMISSION,
    V3_PREDECESSOR,
    V3_PREDECESSOR_SHA256,
    pointer,
)
from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run
from inequality_mechanisms.audits.planar_paths import RunInput, _verified_input_file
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
    return _settled_predecessor(repo, TIMING_ID)


def failed_predecessor(repo: Path) -> dict[str, Any]:
    """Authenticate both spent attempts against their locked original bytes."""
    repo = repo.resolve(strict=True)
    first = interrupted_predecessor(repo)
    # V2's admission permanently binds the v1 record. No later admission
    # can replace the ledger, journal, or measurement that incurred this charge.
    locked = RunInput(
        PREDECESSOR.as_posix(),
        "d58dd2c1aeb08be8e38b9563cc0307dd6b1b538acba9e91fb7c00ade1501bb17",
    )
    _verified_input_file(repo, locked)
    if pointer(PREDECESSOR, first)["sha256"] != locked.sha256:
        raise ProductionResumeError("P05A original interruption record changed")
    second = _settled_predecessor(repo, SUCCESSOR_ID)
    if pointer(V3_PREDECESSOR, second)["sha256"] != V3_PREDECESSOR_SHA256:
        raise ProductionResumeError("P05A failed timing custody record changed")
    return second


def _settled_predecessor(repo: Path, run_id: str) -> dict[str, Any]:
    """Match one original signed reservation, settlement and unsealed archive."""
    from .p05a_bounded_timing import _read, _read_secret, job_path

    if run_id == TIMING_ID:
        revision, outcome, charge = ORIGINAL_ADMISSION, "interrupted", 505_667_569
    elif run_id == SUCCESSOR_ID:
        revision, outcome, charge = V2_ADMISSION, "failed", 124_809_852
    else:
        raise ProductionResumeError("P05A unknown timing predecessor")

    repo = repo.resolve(strict=True)
    folder = job_path(run_id)
    authority = DurableSupervisor(folder / "authority.json", _read_secret(folder))
    run = inspect_p05a_run(repo, run_id)
    saved = _saved_diagnostic(repo, run_id, authority)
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
    if identity.source_revision != revision or _supervisor_key(genesis) != key:
        raise ProductionResumeError("P05A predecessor admission differs")
    root = repo / run.registered_root
    _assert_no_symlink_components(repo, root, label="P05A settled predecessor")
    ledger_path = root / "resume.json"
    _require_single_link(ledger_path)
    ledger = _duplicate_safe_json(ledger_path)
    _check_admitted_contract(ledger, genesis)
    unsettled = _check_accounting(
        ledger, limits, authority.read_meter, key.contract_sha256
    )
    journal = _check_journal(root, ledger, key.contract_sha256)
    history = _check_supervisor(authority, key, ledger)
    receipt = recover_diagnostic_receipt(repo, run_id, authority, "generation")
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
        or meter["status"] != outcome
        or meter["cpu_microseconds"] != charge
        or ledger["completed_shards"] != []
        or ledger["pending_shard"] is not None
        or {member.name for member in root.iterdir()}
        != {"resume.json", "attempt_journal.jsonl", ".v4_pending"}
        or any(pending.iterdir())
        or authority.readback_reservation(_readback_key(run_id, identity)) is not None
    ):
        raise ProductionResumeError(
            "P05A predecessor differs from its single settled generation"
        )
    _require_single_link(folder / "status.json")
    status = _read(folder / "status.json")
    with authority._transaction() as state:
        if status != state.get("bounded_timing_v1"):
            raise ProductionResumeError("P05A predecessor monitor record differs")
    if (
        status["run_id"] != run_id
        or status["repo"] != str(repo)
        or status["root"] != run.registered_root
        or status["source_revision"] != identity.source_revision
        or status["role"] != "generation"
        or status["state"] != "failed"
        or len(status["phases"]) != 1
    ):
        raise ProductionResumeError(
            "P05A predecessor lacks its terminal generation status"
        )
    phase = status["phases"][0]
    if run_id == TIMING_ID:
        if not status["reason"].startswith("KeyboardInterrupt"):
            raise ProductionResumeError("P05A operator interruption differs")
    elif (
        status["reason"] != "RunAdmissionError: Phase exited 1"
        or phase["returncode"] != 1
        or phase["worker_progress"]["reason"]
        != "P05A worker requires its live outer observer"
    ):
        raise ProductionResumeError("P05A predecessor observer failure differs")
    return {
        "schema_version": f"planar.paths.p05a.{outcome}_predecessor.v1",
        "run_id": run_id,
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
