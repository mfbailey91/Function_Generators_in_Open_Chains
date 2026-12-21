"""Read-only authentication of the settled P05A timing attempts."""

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
    V3_ADMISSION,
    V3_ID,
    V3_PREDECESSOR,
    V3_PREDECESSOR_SHA256,
    V4_ADMISSION,
    V4_ID,
    V4_PREDECESSOR,
    V4_PREDECESSOR_SHA256,
    V5_ADMISSION,
    V5_GENERATION_US,
    V5_ID,
    V5_PREDECESSOR,
    V5_PREDECESSOR_SHA256,
    V5_REPLAY_US,
    V6_PREDECESSOR,
    V6_PREDECESSOR_SHA256,
    pointer,
)
from inequality_mechanisms.audits.p05a_qualification import digest
from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run
from inequality_mechanisms.audits.planar_paths import RunInput, _verified_input_file
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
    ProductionResumeError,
    _assert_no_symlink_components,
    _duplicate_safe_json,
    _git,
    load_mission_registry,
    sha256_file,
)
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    _phase_record,
    _readback_key,
    _saved_diagnostic,
    recover_diagnostic_receipt,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
    MeterUnavailable,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    AttemptRequest,
    _admitted_recovery_limits,
    _check_accounting,
    _check_admitted_contract,
    _check_journal,
    _check_supervisor,
    _new_payload,
    _require_single_link,
    _supervisor_key,
    _verify_shard_events,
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


def v3_failed_predecessor(repo: Path) -> dict[str, Any]:
    """Authenticate all three spent attempts without modifying their checkouts."""
    _verified_input_file(
        repo, RunInput(V3_PREDECESSOR.as_posix(), V3_PREDECESSOR_SHA256)
    )
    failed_predecessor(repo)
    third = _settled_predecessor(repo, V3_ID)
    if pointer(V4_PREDECESSOR, third)["sha256"] != V4_PREDECESSOR_SHA256:
        raise ProductionResumeError("P05A third timing custody record changed")
    return third


def v4_censored_predecessor(repo: Path) -> dict[str, Any]:
    """Authenticate the prior failures and v4's budget-limited settlement."""
    _verified_input_file(
        repo, RunInput(V4_PREDECESSOR.as_posix(), V4_PREDECESSOR_SHA256)
    )
    v3_failed_predecessor(repo)
    fourth = _settled_predecessor(repo, V4_ID)
    if pointer(V5_PREDECESSOR, fourth)["sha256"] != V5_PREDECESSOR_SHA256:
        raise ProductionResumeError("P05A fourth timing custody record changed")
    return fourth


def v5_censored_predecessor(repo: Path) -> dict[str, Any]:
    """Require all five original settlements before the one fresh v6 claim."""
    _verified_input_file(
        repo, RunInput(V5_PREDECESSOR.as_posix(), V5_PREDECESSOR_SHA256)
    )
    v4_censored_predecessor(repo)
    fifth = _settled_predecessor(repo, V5_ID)
    if pointer(V6_PREDECESSOR, fifth)["sha256"] != V6_PREDECESSOR_SHA256:
        raise ProductionResumeError("P05A fifth timing custody record changed")
    return fifth


def _predecessor_contract(run_id: str) -> tuple[str, str, int]:
    if run_id == TIMING_ID:
        return ORIGINAL_ADMISSION, "interrupted", 505_667_569
    if run_id == SUCCESSOR_ID:
        return V2_ADMISSION, "failed", 124_809_852
    if run_id == V3_ID:
        return V3_ADMISSION, "failed", 165_218_479
    if run_id == V4_ID:
        return V4_ADMISSION, "interrupted", 18_116_816_865
    if run_id == V5_ID:
        return V5_ADMISSION, "censored", V5_GENERATION_US + V5_REPLAY_US
    raise ProductionResumeError("P05A unknown timing predecessor")


def _authenticate_predecessor(
    run_id: str,
) -> tuple[Path, DurableSupervisor, dict[str, Any]]:
    """Resolve the original physical archive from its signed terminal status."""
    from .p05a_bounded_timing import _read_secret, job_path

    revision, _, _ = _predecessor_contract(run_id)
    folder = job_path(run_id)
    _assert_no_symlink_components(folder.parent, folder, label="P05A timing authority")
    authority = DurableSupervisor(folder / "authority.json", _read_secret(folder))
    _require_single_link(folder / "status.json")
    try:
        status = _duplicate_safe_json(folder / "status.json")
        with authority._transaction() as state:
            signed = state.get("bounded_timing_v1")
            if run_id == V5_ID and (
                len(state["slots"]) != 1
                or next(iter(state["slots"].values()))["active"] is not None
                or len(state["attempts"]) != 2
                or state.get("sealed_reads", {}) != {}
            ):
                raise ProductionResumeError("P05A v5 authority inventory differs")
    except (ValueError, MeterUnavailable) as exc:
        raise ProductionResumeError(
            "P05A predecessor monitor could not authenticate"
        ) from exc
    if not isinstance(status, dict) or digest(status) != digest(signed):
        raise ProductionResumeError("P05A predecessor monitor record differs")
    if (
        status.get("run_id") != run_id
        or status.get("root") != (P05A_RESULT_PARENT / run_id).as_posix()
        or status.get("source_revision") != revision
        or status.get("role")
        != ("independent_replay" if run_id == V5_ID else "generation")
        or status.get("state") != ("censored" if run_id in (V4_ID, V5_ID) else "failed")
        or not isinstance(status.get("phases"), list)
        or len(status["phases"]) != (2 if run_id == V5_ID else 1)
        or not isinstance(status.get("repo"), str)
    ):
        raise ProductionResumeError("P05A predecessor lacks its terminal phase status")
    if run_id == V4_ID:
        phase = status["phases"][0]
        if (
            not isinstance(phase, dict)
            or status.get("reason") != "TimeoutError: worker_cpu"
            or phase.get("role") != "generation"
            or phase.get("stop") != "worker_cpu"
            or phase.get("returncode") != 1
            or phase.get("archive_bytes") != 0
            or type(phase.get("worker_seconds")) not in (float, int)
            or not 18_000 <= phase["worker_seconds"] <= status["total_cpu_seconds"]
        ):
            raise ProductionResumeError("P05A predecessor CPU censor differs")
    if run_id == V5_ID:
        generation, replay = status["phases"]
        if (
            not isinstance(generation, dict)
            or not isinstance(replay, dict)
            or generation.get("role") != "generation"
            or generation.get("returncode") != 0
            or generation.get("charged_microseconds") != V5_GENERATION_US
            or replay.get("role") != "independent_replay"
            or replay.get("returncode") != 1
            or replay.get("stop") != "observer_gap"
            or replay.get("max_gap_seconds") != 2.535593032836914
            or status.get("reason") != "TimeoutError: observer_gap"
        ):
            raise ProductionResumeError("P05A predecessor replay censor differs")
    checkout = Path(status["repo"])
    if (
        not checkout.is_absolute()
        or checkout.resolve(strict=True).as_posix() != status["repo"]
        or not checkout.is_dir()
    ):
        raise ProductionResumeError("P05A predecessor checkout is not physical")
    if run_id == V5_ID and _git(checkout, "rev-parse", "HEAD").strip() != revision:
        raise ProductionResumeError("P05A v5 execution checkout revision differs")
    return checkout, authority, status


def historical_timing_repo(run_id: str) -> Path:
    """Return the verified host checkout that retains this run's original files."""
    checkout, _, _ = _authenticate_predecessor(run_id)
    return checkout


def _settled_predecessor(repo: Path, run_id: str) -> dict[str, Any]:
    """Match the original signed reservations, settlements and unsealed archive."""
    revision, outcome, charge = _predecessor_contract(run_id)
    checkout, authority, status = _authenticate_predecessor(run_id)
    repo = repo.resolve(strict=True)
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
    if (
        identity.source_revision != revision
        or _supervisor_key(genesis) != key
        or status["root"] != run.registered_root
    ):
        raise ProductionResumeError("P05A predecessor admission differs")
    root = checkout / run.registered_root
    _assert_no_symlink_components(checkout, root, label="P05A settled predecessor")
    ledger_path = root / "resume.json"
    _require_single_link(ledger_path)
    ledger = _duplicate_safe_json(ledger_path)
    _check_admitted_contract(ledger, genesis)
    unsettled = _check_accounting(
        ledger, limits, authority.read_meter, key.contract_sha256
    )
    history = _check_supervisor(authority, key, ledger)
    if run_id == V5_ID:
        if (
            unsettled is not None
            or [event.kind for event in history]
            != ["reserve", "publication", "publication", "settle", "reserve", "settle"]
            or status["identity"] != asdict(identity)
            or authority.readback_reservation(_readback_key(run_id, identity))
            is not None
        ):
            raise ProductionResumeError("P05A v5 reservations or publications differ")
        config = _duplicate_safe_json(_verified_input_file(repo, run.config))
        work = digest(config["timing_work"]["generation"])
        request = AttemptRequest(**ledger["p05a"]["attempts"][0]["request"])
        science, _ = _phase_record(authority, request, work)
        if science != status["science_sha256"]:
            raise ProductionResumeError("P05A v5 signed generation science differs")
        return _replay_censor_record(root, ledger, key.contract_sha256, status)
    journal = _check_journal(root, ledger, key.contract_sha256)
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
    phase = status["phases"][0]
    progress = phase["worker_progress"]
    if run_id == TIMING_ID:
        if not status["reason"].startswith("KeyboardInterrupt"):
            raise ProductionResumeError("P05A operator interruption differs")
    elif run_id != V4_ID and (
        status["reason"] != "RunAdmissionError: Phase exited 1"
        or phase["returncode"] != 1
        or (
            run_id == SUCCESSOR_ID
            and progress["reason"] != "P05A worker requires its live outer observer"
        )
        or (
            run_id == V3_ID
            and (
                not progress["reason"].startswith("P05A observer expired heartbeat ")
                or progress["stage"] != "stage_started"
                or not progress["stage_id"].endswith("/65.32.512/cold_lattice")
            )
        )
    ):
        raise ProductionResumeError("P05A predecessor observer failure differs")
    disposition = "censored" if run_id == V4_ID else outcome
    result = {
        "schema_version": f"planar.paths.p05a.{disposition}_predecessor.v1",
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
        "last_worker_progress": progress,
    }
    if run_id == V4_ID:
        result.update(outer_status=status["state"], outer_stop=phase["stop"])
    return result


def _replay_censor_record(
    root: Path, ledger: dict[str, Any], binding: str, status: dict[str, Any]
) -> dict[str, Any]:
    """Reconcile the v5 terminal ledger with its signed two-phase settlement."""
    from .p05a_bounded_timing import _digest

    journal = _check_journal(root, ledger, binding)
    if journal.reservations != 2:
        raise ProductionResumeError("P05A v5 requires two original reservations")
    _verify_shard_events(root, ledger, binding)
    state = ledger["p05a"]
    archive = root.lstat()
    inode = [archive.st_dev, archive.st_ino]
    generation, replay = status["phases"]
    expected = (
        ("attempt_0001", "generation", "completed", V5_GENERATION_US),
        ("attempt_0002", "independent_replay", "censored", V5_REPLAY_US),
    )
    settlements = {}
    for (attempt, role, outcome, debit), entry in zip(
        expected, state["attempts"], strict=True
    ):
        request, meter = entry["request"], entry["receipt"]
        if (
            request["archive_root_inode"] != inode
            or request["attempt_id"] != attempt
            or request["kind"] != "initial"
            or request["phase"] != role
            or meter["status"] != outcome
            or meter["cpu_microseconds"] != debit
        ):
            raise ProductionResumeError("P05A v5 phase, charge or archive differs")
        settlements[role] = meter
    if (
        generation["charge_sha256"] != _digest(settlements["generation"])
        or state["seal_requested"]
        or state["terminal"] != {"reason": "metered censor", "status": "censored"}
        or ledger["pending_shard"] is not None
        or state["pending_sha256"] is not None
        or state["pending_inode"] is not None
        or state["shard_attempts"]
        != {"generation/primary": "attempt_0001", "generation/timed": "attempt_0001"}
    ):
        raise ProductionResumeError("P05A v5 unsealed archive settlement differs")
    for folder, names in (
        (root, {"resume.json", "attempt_journal.jsonl", ".v4_pending", "batches"}),
        (root / ".v4_pending", set()),
        (root / "batches", {"generation"}),
        (root / "batches/generation", {"primary.json", "timed.json"}),
    ):
        _assert_no_symlink_components(root, folder, label="P05A v5 partial archive")
        if not folder.is_dir() or {path.name for path in folder.iterdir()} != names:
            raise ProductionResumeError("P05A v5 partial archive inventory differs")
    return {
        "schema_version": "planar.paths.p05a.replay_censored_predecessor.v1",
        "run_id": V5_ID,
        "identity": status["identity"],
        "signed_status_sha256": digest(status),
        "archive_root_inode": inode,
        "status": state["terminal"]["status"],
        "cpu_microseconds": state["spent_cpu_microseconds"],
        "phase_settlements": settlements,
        "ledger_sha256": sha256_file(root / "resume.json"),
        "attempt_journal_sha256": journal.sha256,
        "published_shards": len(ledger["completed_shards"]),
        "shard_sha256": {
            row["shard_id"]: row["sha256"] for row in ledger["completed_shards"]
        },
        "generation_science_sha256": status["science_sha256"],
        "replay_attempts": 1,
        "sealed_readbacks": 0,
        "verified_rows": 0,
        "outer_cpu_seconds": status["total_cpu_seconds"],
        "outer_wall_seconds": status["total_wall_seconds"],
        "outer_status": status["state"],
        "outer_stop": replay["stop"],
        "max_gap_seconds": replay["max_gap_seconds"],
        "observed_tree_rss_bytes": max(
            row["peak_tree_rss_bytes"] for row in status["phases"]
        ),
        "last_worker_progress": replay["worker_progress"],
    }
