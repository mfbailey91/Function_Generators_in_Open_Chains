"""Durable, append-only transactions for a positively admitted P05A package.

The source-owned meter reader must independently authenticate a settlement for
the exact attempt. A killed process with no verifiable settlement leaves the
package held. These transactions do not launch numerical work or grant budget.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict, dataclass
from functools import wraps
from pathlib import Path
from typing import (
    Any,
    ClassVar,
    Concatenate,
    Literal,
    ParamSpec,
    Protocol,
    TypeVar,
    runtime_checkable,
)

from inequality_mechanisms.audits.planar_p05a import (
    inspect_p05a_run,
    preflight_p05a_fresh,
    preflight_p05a_resume,
    verify_p05a_admitted_inputs,
)
from inequality_mechanisms.audits.planar_paths import RunInput
from inequality_mechanisms.audits.v4_production_guard import (
    MAX_PRODUCTION_METADATA_BYTES,
    MAX_PRODUCTION_SHARD_BYTES,
    P05A_MISSION_REL,
    P05A_RESUME_SCHEMA,
    ProductionIdentity,
    ProductionResumeError,
    VerifiedShard,
    _assert_mission_branch,
    _assert_no_symlink_components,
    _bounded_tree_members,
    _duplicate_safe_json,
    _git,
    _parent_directories,
    _resolve_registered_destination,
    _validate_production_identity,
    load_mission_registry,
    sha256_file,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    SPATIAL_STOP_BYTES,
)
from inequality_mechanisms.experiments.planar_paths.p05a_storage import (
    StorageQuotaBusy,
    effective_rss_stop,
    observe_writer_storage,
    writer_storage_operation,
)
from inequality_mechanisms.experiments.planar_paths.p05a_supervisor import (
    RunSupervisor,
    SupervisorEvent,
    SupervisorHistory,
    SupervisorKey,
)

_LEGACY_RECEIPT_SCHEMA = "planar.paths.package.p05a.v2"
_FULL_RECEIPT_SCHEMA = "planar.paths.package.p05a.v3"
_RECEIPT_SCHEMA = "planar.paths.package.p05a.v4"
_MAX_SEAL_REASON_BYTES = 128
_CUSTODY_PROTOCOL = "planar.paths.p05a.publication.v1"
# Keep the original namespace for discovery, including every v2 reservation.
_SUPERVISOR_NAMESPACE = "planar.paths.p05a.supervisor.v2"
_EMPTY_CUSTODY_SHA256 = hashlib.sha256(b"[]\n").hexdigest()
_NEXT = Path(".v4_pending/resume.json.next")
_STAGED_SHARD = Path(".v4_pending/shard.partial")
_STAGED_MANIFEST = Path(".v4_pending/manifest.json.partial")
_MANIFEST = Path("manifest.json")
_LEDGER = Path("resume.json")
_JOURNAL = Path("attempt_journal.jsonl")
Phase = Literal["generation", "independent_replay"]
AttemptKind = Literal["initial", "retry"]
_PHASE_FIELDS = {
    "generation": "generation_cpu_seconds",
    "independent_replay": "replay_cpu_seconds",
    "retry": "retry_cpu_seconds",
}
_SHA256 = re.compile(r"[0-9a-f]{64}")
_PEAK_FIELDS = ("retained_bytes", "temporary_bytes", "combined_bytes", "rss_bytes")


@dataclass(frozen=True, slots=True)
class RecoveryLimits:
    """Registered aggregate and per-package limits for checkpointed execution."""

    cpu_microseconds: int
    retained_bytes: int
    temporary_bytes: int
    combined_bytes: int
    rss_bytes: int
    max_attempts: int

    # Keep the six-field ledger unchanged. The admitted scope selects the
    # concrete limits type, never an extra field supplied in a recovery record.
    _run_id: ClassVar[str | None] = None

    @staticmethod
    def for_run(run_id: str | None, **limits: int) -> RecoveryLimits:
        cls = _SpatialRecoveryLimits if run_id == SPATIAL_ID else RecoveryLimits
        return cls(**limits)

    @property
    def rss_stop(self) -> int:
        return effective_rss_stop(self.rss_bytes, run_id=self._run_id)

    def __post_init__(self) -> None:
        if (
            any(type(value) is not int or value <= 0 for value in asdict(self).values())
            or self.combined_bytes < self.retained_bytes
            or self.combined_bytes < self.temporary_bytes
            or (
                self.rss_bytes != SPATIAL_STOP_BYTES
                if self._run_id == SPATIAL_ID
                else self.rss_bytes > 2**31
            )
        ):
            raise ProductionResumeError("invalid registered recovery limits")


class _SpatialRecoveryLimits(RecoveryLimits):
    __slots__ = ()
    _run_id = SPATIAL_ID


@dataclass(frozen=True, slots=True)
class AttemptRequest:
    """Operands an independent meter receipt must authenticate."""

    attempt_id: str
    binding_sha256: str
    cpu_cap_microseconds: int
    phase: Phase = "generation"
    kind: AttemptKind = "initial"
    archive_root_inode: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        inode = self.archive_root_inode
        if inode is not None:
            _require(
                isinstance(inode, (tuple, list))
                and len(inode) == 2
                and all(type(value) is int and value >= 0 for value in inode)
                and inode[1] > 0,
                "P05A attempt archive identity is invalid",
            )
            object.__setattr__(self, "archive_root_inode", tuple(inode))


@dataclass(frozen=True, slots=True)
class SettlementRequest(AttemptRequest):
    """Expected custody a meter must authenticate along with spending."""

    custody_event_count: int = 0
    custody_sha256: str = _EMPTY_CUSTODY_SHA256


@dataclass(frozen=True, slots=True)
class MeterReceipt:
    """Verified external meter output, with CPU rounded upward to microseconds."""

    attempt_id: str
    binding_sha256: str
    status: Literal["completed", "interrupted", "censored", "failed"]
    cpu_microseconds: int
    retained_bytes: int
    temporary_bytes: int
    combined_bytes: int
    rss_bytes: int
    journal_sha256: str
    revalidated_shards: tuple[tuple[str, str], ...] = ()
    custody_event_count: int = 0
    custody_sha256: str = _EMPTY_CUSTODY_SHA256


@dataclass(frozen=True, slots=True)
class RetainedVerification:
    """A same-phase retry independently checked immutable published bytes."""

    binding_sha256: str
    phase: Phase
    shard_id: str
    sha256: str
    publisher_attempt_id: str
    retry_attempt_id: str
    inode: tuple[int, int]


ReadMeter = Callable[[SettlementRequest], MeterReceipt | None]


@runtime_checkable
class _IdentitySupervisor(RunSupervisor, Protocol):
    """External stores that can recover an identity without the local ledger."""

    def remember_diagnostic_identity(
        self, key: SupervisorKey, identity: ProductionIdentity
    ) -> None: ...

    def diagnostic_identity(
        self, campaign_id: str
    ) -> tuple[SupervisorKey, ProductionIdentity] | None: ...


def _bytes(payload: object) -> bytes:
    return (
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode()


def _require(condition: object, message: str) -> None:
    if not condition:
        raise ProductionResumeError(message)


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _ensure_dirs(root: Path, parent: Path) -> None:
    _assert_no_symlink_components(root, parent, label="P05A package directory")
    for part in parent.relative_to(root).parts:
        next_dir = root / part
        if not next_dir.exists():
            next_dir.mkdir(mode=0o700)
            _sync_dir(root)
        root = next_dir


@contextmanager
def _locked(root: Path) -> Iterator[int]:
    """Use the directory inode as the lock so a crash leaves no stale lock file."""
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ProductionResumeError("P05A requires an exclusive writer") from exc
        yield fd
    finally:
        os.close(fd)


def _inode(path: Path) -> list[int]:
    info = path.lstat()
    _require(stat.S_ISREG(info.st_mode), f"unsafe P05A file {path.name}")
    return [info.st_dev, info.st_ino]


def _create_file(path: Path) -> int:
    return os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)


def _write_shard_payload(fd: int, data: bytes) -> None:
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def _write_manifest_draft(path: Path, data: bytes) -> None:
    _write_shard_payload(_create_file(path), data)
    _sync_dir(path.parent)


def _publish_without_replace(source: Path, destination: Path) -> None:
    os.link(source, destination, follow_symlinks=False)
    _sync_dir(destination.parent)


def _binding(payload: Mapping[str, Any]) -> str:
    contract = {
        key: payload[key]
        for key in (
            "schema_version",
            "mission_id",
            "registered_root",
            "identity",
            "expected_shards",
        )
    }
    contract["supervisor_protocol"] = _SUPERVISOR_NAMESPACE
    contract["limits"] = payload["p05a"]["limits"]
    contract["phase_caps"] = payload["p05a"]["phase_caps"]
    return hashlib.sha256(_bytes(contract)).hexdigest()


def _supervisor_key(genesis: Mapping[str, Any]) -> SupervisorKey:
    slot = {
        "mission_id": genesis["mission_id"],
        "registered_root": genesis["registered_root"],
    }
    return SupervisorKey(hashlib.sha256(_bytes(slot)).hexdigest(), _binding(genesis))


def _journal_record(kind: str, record: Any) -> dict[str, Any]:
    return {"kind": kind, "record": record}


def _journal_header(
    payload: Mapping[str, Any], run_binding: str | None = None
) -> dict[str, Any]:
    return _journal_record("run", {"binding_sha256": run_binding or _binding(payload)})


def _create_attempt_journal(
    root: Path, payload: Mapping[str, Any], run_binding: str
) -> None:
    data = _bytes(_journal_header(payload, run_binding))
    _write_shard_payload(_create_file(root / _JOURNAL), data)
    _sync_dir(root)


def _append_attempt_event(root: Path, event: Mapping[str, Any]) -> None:
    path = root / _JOURNAL
    _inode(path)
    fd = os.open(path, os.O_APPEND | os.O_WRONLY | os.O_NOFOLLOW)
    _write_shard_payload(fd, _bytes(event))


@dataclass(frozen=True, slots=True)
class _JournalPosition:
    sha256: str
    reservations: int
    tail_present: bool = False


def _check_journal(
    root: Path,
    payload: Mapping[str, Any],
    run_binding: str,
    permitted_tail: Mapping[str, Any] | None = None,
) -> _JournalPosition:
    """The local journal fences every ledger checkpoint inside the package."""
    try:
        records = _journal_records(payload, run_binding)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ProductionResumeError(
            "P05A durable attempt journal ledger is invalid"
        ) from exc
    path = root / _JOURNAL
    _assert_no_symlink_components(root, path, label="P05A durable attempt journal")
    _require(path.is_file(), "P05A durable attempt journal is missing")
    _require_single_link(path)
    with path.open("rb") as stream:
        data = stream.read(MAX_PRODUCTION_METADATA_BYTES + 1)
    prefix = b"".join(map(_bytes, records))
    tail_present = permitted_tail is not None and data == prefix + _bytes(
        permitted_tail
    )
    _require(
        len(data) <= MAX_PRODUCTION_METADATA_BYTES and (data == prefix or tail_present),
        "P05A durable attempt journal disagrees with the ledger; spending is held",
    )
    reservations = sum(
        line.startswith(b'{"kind":"reserve",') for line in data.splitlines()
    )
    return _JournalPosition(
        hashlib.sha256(data).hexdigest(), reservations, tail_present
    )


def _journal_records(
    payload: Mapping[str, Any], run_binding: str | None = None
) -> list[dict[str, Any]]:
    state = payload["p05a"]
    records = [_journal_header(payload, run_binding)]
    events: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in state["shard_events"]:
        events[row["record"]["attempt_id"]].append(row)
    for entry in state["attempts"]:
        request = entry["request"]
        records.append(_journal_record("reserve", request))
        records.extend(events.pop(request["attempt_id"], ()))
        if entry["receipt"] is not None:
            records.append(_journal_record("settle", entry["receipt"]))
    _require(
        not events, "P05A durable attempt journal has an unknown publication attempt"
    )
    if state["seal_requested"]:
        records.append(_journal_record("seal", state["terminal"]))
    return records


def _local_supervisor_history(payload: Mapping[str, Any]) -> SupervisorHistory:
    modern = payload["p05a"].get("custody_protocol") == _CUSTODY_PROTOCOL
    events = []
    for entry in _journal_records(payload)[1:]:
        kind = entry["kind"]
        if kind == "reserve":
            events.append(SupervisorEvent("reserve", _bytes(entry["record"])))
        elif kind == "settle":
            events.append(SupervisorEvent("settle", _bytes(entry["record"])))
        elif modern and kind == "publication":
            events.append(SupervisorEvent("publication", _bytes(entry["record"])))
        elif modern and kind == "revalidate":
            events.append(SupervisorEvent("revalidate", _bytes(entry["record"])))
    return tuple(events)


def _authoritative_history(
    supervisor: RunSupervisor, key: SupervisorKey
) -> SupervisorHistory:
    history = supervisor.history(key)
    _require(
        history is not None,
        "P05A supervisor history is unavailable; spending is unknown",
    )
    assert history is not None
    return history


def _check_supervisor(
    supervisor: RunSupervisor,
    key: SupervisorKey,
    payload: Mapping[str, Any],
    allowed_tail: SupervisorEvent | None = None,
) -> SupervisorHistory:
    expected = _local_supervisor_history(payload)
    actual = _authoritative_history(supervisor, key)
    _require(
        actual == expected
        or (allowed_tail is not None and actual == (*expected, allowed_tail)),
        "P05A supervisor history conflicts with local reservation, custody or spending",
    )
    return actual


def _append_supervisor(
    supervisor: RunSupervisor,
    key: SupervisorKey,
    expected: SupervisorHistory,
    event: SupervisorEvent,
) -> None:
    _require(
        supervisor.compare_and_append(key, expected, event),
        "P05A supervisor history changed or is unavailable; operation was held",
    )


def _seal_event(manifest_data: bytes) -> SupervisorEvent:
    return SupervisorEvent(
        "seal", _bytes({"manifest_sha256": hashlib.sha256(manifest_data).hexdigest()})
    )


@dataclass(frozen=True, slots=True)
class _SealingCheckpoint:
    history: SupervisorHistory
    authorized: bool
    inode: list[int] | None
    finalized: bool


def _check_seal_history(
    supervisor: RunSupervisor,
    key: SupervisorKey,
    payload: Mapping[str, Any],
    intent: SupervisorEvent,
) -> _SealingCheckpoint:
    expected = _local_supervisor_history(payload)
    history = _authoritative_history(supervisor, key)
    tail = history[len(expected) :]
    _require(
        history[: len(expected)] == expected
        and len(tail) <= 3
        and (not tail or tail[0] == intent),
        "P05A supervisor history conflicts with local reservation, spending or seal",
    )
    inode = None
    if len(tail) >= 2:
        try:
            inode = json.loads(tail[1].record)["inode"]
        except (KeyError, TypeError, ValueError) as exc:
            raise ProductionResumeError(
                "P05A supervisor link event is invalid"
            ) from exc
        _require(
            isinstance(inode, list)
            and len(inode) == 2
            and all(type(value) is int and value >= 0 for value in inode)
            and inode[1] > 0
            and tail[1] == _seal_link(intent, inode),
            "P05A supervisor link event is invalid",
        )
    if len(tail) == 3:
        _require(
            tail[2] == SupervisorEvent("finalize", intent.record),
            "P05A supervisor finalization event is invalid",
        )
    return _SealingCheckpoint(history, bool(tail), inode, len(tail) == 3)


def _seal_link(intent: SupervisorEvent, inode: list[int]) -> SupervisorEvent:
    return SupervisorEvent(
        "link", _bytes({**json.loads(intent.record), "inode": inode})
    )


def _check_manifest_draft(
    root: Path, intent: SupervisorEvent, staged_inode: list[int] | None
) -> None:
    draft = root / _STAGED_MANIFEST
    _assert_no_symlink_components(root, draft, label="P05A finalization draft")
    _require_single_link(draft)
    _require(
        (staged_inode is None or _inode(draft) == staged_inode)
        and sha256_file(draft, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
        == json.loads(intent.record)["manifest_sha256"],
        "P05A interrupted finalization draft differs from the supervisor seal",
    )


def _request_binding(
    run_binding: str,
    attempt_id: str,
    cpu_cap: int,
    phase: str,
    kind: str,
    archive_root_inode: tuple[int, int] | None = None,
) -> str:
    identity = {
        "run_binding_sha256": run_binding,
        "attempt_id": attempt_id,
        "cpu_cap_microseconds": cpu_cap,
        "phase": phase,
        "kind": kind,
    }
    if archive_root_inode is not None:
        identity["archive_root_inode"] = archive_root_inode
    return hashlib.sha256(_bytes(identity)).hexdigest()


def _phase_bucket(request: AttemptRequest) -> str:
    return "retry" if request.kind == "retry" else request.phase


def _attempt_spending(attempts: list[dict[str, Any]]) -> dict[str, int]:
    charges = dict.fromkeys(_PHASE_FIELDS, 0)
    for entry in attempts:
        if entry["receipt"] is not None:
            charges[_phase_bucket(AttemptRequest(**entry["request"]))] += entry[
                "receipt"
            ]["cpu_microseconds"]
    return charges


def _staged_revalidations(
    state: Mapping[str, Any], attempt_id: str
) -> tuple[tuple[str, str], ...]:
    return tuple(
        sorted(
            (event["record"]["shard_id"], event["record"]["sha256"])
            for event in state["shard_events"]
            if event["kind"] == "revalidate"
            and event["record"]["attempt_id"] == attempt_id
        )
    )


def _settlement_request(
    request: AttemptRequest, state: Mapping[str, Any]
) -> SettlementRequest:
    if state.get("custody_protocol") != _CUSTODY_PROTOCOL:
        return SettlementRequest(**asdict(request))
    events = [
        event
        for event in state["shard_events"]
        if event["record"]["attempt_id"] == request.attempt_id
    ]
    return SettlementRequest(
        **asdict(request),
        custody_event_count=len(events),
        custody_sha256=hashlib.sha256(_bytes(events)).hexdigest(),
    )


def _receipt_record(receipt: MeterReceipt, state: Mapping[str, Any]) -> dict[str, Any]:
    record = asdict(receipt)
    if state.get("custody_protocol") != _CUSTODY_PROTOCOL:
        del record["custody_event_count"]
        del record["custody_sha256"]
    return record


def _verified_charge(
    entry: Mapping[str, Any],
    read_meter: ReadMeter,
    limits: RecoveryLimits,
    state: Mapping[str, Any],
) -> MeterReceipt:
    request = _settlement_request(AttemptRequest(**entry["request"]), state)
    receipt = read_meter(request)
    _require(
        receipt is not None, f"P05A attempt {request.attempt_id} spending is unknown"
    )
    assert receipt is not None
    _require(
        receipt.attempt_id == request.attempt_id
        and receipt.binding_sha256 == request.binding_sha256
        and receipt.status in {"completed", "interrupted", "censored", "failed"}
        and isinstance(receipt.journal_sha256, str)
        and _SHA256.fullmatch(receipt.journal_sha256)
        and all(
            type(value) is int and 0 <= value <= cap
            for value, cap in (
                (receipt.cpu_microseconds, request.cpu_cap_microseconds),
                (receipt.retained_bytes, limits.retained_bytes),
                (receipt.temporary_bytes, limits.temporary_bytes),
                (receipt.combined_bytes, limits.combined_bytes),
                (receipt.rss_bytes, limits.rss_bytes),
            )
        )
        and 0 < receipt.cpu_microseconds
        and 0 < receipt.rss_bytes
        and (receipt.status == "censored" or receipt.rss_bytes <= limits.rss_stop)
        and receipt.combined_bytes
        >= max(receipt.retained_bytes, receipt.temporary_bytes),
        "P05A meter receipt is inconsistent with the exact attempt or resource caps",
    )
    expected = _staged_revalidations(state, request.attempt_id)
    _require(
        receipt.revalidated_shards
        == (expected if receipt.status == "completed" else ()),
        "P05A retry metering does not authenticate the exact regenerated bytes",
    )
    _require(
        type(receipt.custody_event_count) is int
        and receipt.custody_event_count == request.custody_event_count
        and receipt.custody_sha256 == request.custody_sha256,
        "P05A meter settlement custody differs from authenticated publication history",
    )
    if entry["receipt"] is not None:
        _require(
            _bytes(entry["receipt"]) == _bytes(_receipt_record(receipt, state)),
            "P05A recorded meter receipt changed",
        )
    return receipt


def _shard_phase(shard_id: str) -> str | None:
    prefix = shard_id.partition("/")[0]
    return prefix if prefix in {"generation", "independent_replay"} else None


def _requests(state: Mapping[str, Any]) -> dict[str, AttemptRequest]:
    return {
        row["request"]["attempt_id"]: AttemptRequest(**row["request"])
        for row in state["attempts"]
    }


def _publications(state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    return {
        event["record"]["shard_id"]: event["record"]
        for event in state["shard_events"]
        if event["kind"] == "publication"
    }


def _decode_receipt(raw: Mapping[str, Any]) -> MeterReceipt:
    return MeterReceipt(
        **(
            dict(raw)
            | {
                "revalidated_shards": tuple(
                    (name, digest) for name, digest in raw["revalidated_shards"]
                )
            }
        )
    )


def _settled_receipts(state: Mapping[str, Any]) -> dict[str, MeterReceipt]:
    return {
        row["request"]["attempt_id"]: _decode_receipt(row["receipt"])
        for row in state["attempts"]
        if row["receipt"] is not None
    }


def _retained_verifications(
    state: Mapping[str, Any],
) -> tuple[RetainedVerification, ...]:
    receipts = _settled_receipts(state)
    verified = []
    for event in state["shard_events"]:
        if event["kind"] != "revalidate":
            continue
        proof = dict(event["record"])
        retry = proof.pop("attempt_id")
        receipt = receipts.get(retry)
        if receipt is not None and receipt.status == "completed":
            proof["inode"] = tuple(proof["inode"])
            verified.append(RetainedVerification(**proof, retry_attempt_id=retry))
    return tuple(verified)


def _verified_phase_attempt(
    phase: Phase,
    shard_ids: frozenset[str],
    requests: tuple[AttemptRequest, ...],
    receipts: tuple[MeterReceipt, ...],
    publishers: Mapping[str, str],
    revalidations: tuple[RetainedVerification, ...],
) -> tuple[AttemptRequest, MeterReceipt]:
    """Require one completed attempt to account for every shard in a phase."""
    eligible = {
        receipt.attempt_id: receipt
        for receipt in receipts
        if receipt.status == "completed"
    }
    candidates = {
        request.attempt_id: request
        for request in requests
        if request.phase == phase and request.attempt_id in eligible
    }
    for name in shard_ids:
        covering = {publishers.get(name)}
        covering.update(
            item.retry_attempt_id
            for item in revalidations
            if item.shard_id == name and item.phase == phase
        )
        candidates = {
            key: value for key, value in candidates.items() if key in covering
        }
    _require(
        len(candidates) == 1,
        "P05A phase custody lacks one complete verifying attempt",
    )
    request = next(iter(candidates.values()))
    return request, eligible[request.attempt_id]


def _missing_verifications(payload: Mapping[str, Any]) -> set[str]:
    state = payload["p05a"]
    receipts = _settled_receipts(state)
    verified = {proof.shard_id for proof in _retained_verifications(state)}
    return {
        row["shard_id"]
        for row in payload["completed_shards"]
        if row["shard_id"] not in verified
        and (
            (receipt := receipts.get(state["shard_attempts"][row["shard_id"]])) is None
            or receipt.status != "completed"
        )
    }


def _require_single_link(path: Path) -> None:
    info = path.lstat()
    _require(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
        f"unsafe P05A regular file or hardlink alias: {path.name}",
    )


def _verify_original_file(
    root: Path,
    original: Mapping[str, Any],
    *,
    location: Literal["staged", "linked", "final"] = "final",
) -> None:
    """Verify the sole staged/final name or exactly the two in-flight names."""
    temp, final = root / _STAGED_SHARD, root / original["path"]
    names = (
        (temp, final)
        if location == "linked"
        else (temp if location == "staged" else final,)
    )
    reason = "P05A retained shard bytes changed or original inode differs"

    def check_names() -> None:
        for name in names:
            _assert_no_symlink_components(root, name, label="P05A retained shard")
            _require(name.is_file(), "P05A retained shard is missing")
            info = name.lstat()
            _require(
                stat.S_ISREG(info.st_mode)
                and [info.st_dev, info.st_ino] == original["inode"]
                and info.st_size == original["size_bytes"],
                reason,
            )
            _require(info.st_nlink == len(names), "P05A shard has a hardlink alias")

    check_names()
    _require(
        sha256_file(names[0], max_bytes=MAX_PRODUCTION_SHARD_BYTES)
        == original["sha256"],
        reason,
    )
    check_names()


def _finish_shard_link(
    root: Path,
    record: Mapping[str, Any],
    *,
    recovered: bool,
    observe: Callable[[], object],
) -> None:
    """Make fresh and recovered publications follow the same inode checks."""
    temp, target = root / _STAGED_SHARD, root / record["path"]
    if not recovered:
        _verify_original_file(root, record, location="staged")
        _assert_no_symlink_components(root, target, label="P05A shard")
        _publish_without_replace(temp, target)
    if not recovered or temp.exists():
        observe()
        _verify_original_file(root, record, location="linked")
        if recovered:
            # The crash may have happened before fsync of the final directory.
            _sync_dir(target.parent)
        temp.unlink()
        _sync_dir(temp.parent)
    _verify_original_file(root, record)


def _terminal_inventory(
    root: Path, shards: set[str], *, linked: bool, draft: bool
) -> tuple[int, int]:
    """Require exactly the members that the immutable archive can authenticate."""
    required = {_LEDGER.as_posix(), _JOURNAL.as_posix(), *shards}
    if linked:
        required.add(_MANIFEST.as_posix())
    if draft:
        required.add(_STAGED_MANIFEST.as_posix())
    files, directories = _bounded_tree_members(root)
    _require(
        files == required
        and directories
        <= _parent_directories(required | {_STAGED_MANIFEST.as_posix()}),
        "P05A sealed archive has unexpected or missing members",
    )
    for path in (_LEDGER, _JOURNAL):
        _require_single_link(root / path)
    retained = sum(
        (root / path).stat().st_size
        for path in required
        if path != _STAGED_MANIFEST.as_posix()
    )
    temporary = (root / _STAGED_MANIFEST).stat().st_size if draft else 0
    return retained, temporary


def _terminal_ledger_digest(root: Path, payload: Mapping[str, Any]) -> str:
    """Authenticate the file against the intended canonical checkpoint bytes."""
    ledger = root / _LEDGER
    _require_single_link(ledger)
    expected = hashlib.sha256(_bytes(payload)).hexdigest()
    _require(
        sha256_file(ledger, max_bytes=MAX_PRODUCTION_METADATA_BYTES) == expected,
        "P05A terminal ledger differs from its checkpoint",
    )
    return expected


def _verify_terminal_files(
    root: Path,
    manifest_inode: list[int] | None,
    digest: str,
    publications: tuple[Mapping[str, Any], ...],
) -> None:
    """Keep active custody through the last local mutation before finalize."""
    manifest = root / _MANIFEST
    _require_single_link(manifest)
    _require(
        _inode(manifest) == manifest_inode
        and sha256_file(manifest, max_bytes=MAX_PRODUCTION_METADATA_BYTES) == digest,
        "P05A linked manifest differs from its supervisor authorization",
    )
    _terminal_inventory(
        root, {record["path"] for record in publications}, linked=True, draft=False
    )
    sealed = _duplicate_safe_json(manifest)
    for path, field in (
        (_LEDGER, "resume_sha256"),
        (_JOURNAL, "attempt_journal_sha256"),
    ):
        _require(
            sha256_file(root / path, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
            == sealed[field],
            "P05A terminal ledger or journal differs from its linked manifest",
        )
    for record in publications:
        _verify_original_file(root, record)
    _require(
        sha256_file(manifest, max_bytes=MAX_PRODUCTION_METADATA_BYTES) == digest,
        "P05A terminal manifest changed during validation",
    )


def _verify_shard_events(
    root: Path, payload: Mapping[str, Any], run_binding: str, *, sealed: bool = False
) -> tuple[RetainedVerification, ...]:
    """Reconcile durable original publishers and completed retry proof."""
    state = payload["p05a"]
    requests = _requests(state)
    receipts = _settled_receipts(state)
    original: dict[str, Mapping[str, Any]] = {}
    modern = state.get("custody_protocol") == _CUSTODY_PROTOCOL
    seen_checks: set[tuple[str, str]] = set()
    for row in state["shard_events"]:
        item, kind = row["record"], row["kind"]
        shard_id = item["shard_id"]
        request = requests[item["attempt_id"]]
        if kind == "publication":
            _require(
                set(item)
                == (
                    {"attempt_id", "shard_id", "path", "sha256", "inode", "size_bytes"}
                    | ({"binding_sha256", "phase"} if modern else set())
                )
                and (
                    not modern
                    or item["binding_sha256"] == run_binding
                    and item["phase"] == request.phase
                )
                and isinstance(item["sha256"], str)
                and _SHA256.fullmatch(item["sha256"])
                and isinstance(item["inode"], list)
                and len(item["inode"]) == 2
                and all(type(value) is int and value >= 0 for value in item["inode"])
                and item["inode"][1] > 0
                and type(item["size_bytes"]) is int
                and 0 <= item["size_bytes"] <= MAX_PRODUCTION_SHARD_BYTES
                and shard_id not in original
                and _shard_phase(shard_id) in {None, request.phase},
                "P05A durable original publication is inconsistent",
            )
            original[shard_id] = item
            continue
        stored = original.get(shard_id)
        publisher = requests.get(item.get("publisher_attempt_id", ""))
        receipt = receipts.get(publisher.attempt_id) if publisher else None
        key = (request.attempt_id, shard_id)
        _require(
            kind == "revalidate"
            and set(item)
            == {
                "attempt_id",
                "binding_sha256",
                "phase",
                "shard_id",
                "sha256",
                "publisher_attempt_id",
                "inode",
            }
            and stored is not None
            and publisher is not None
            and request.kind == "retry"
            and request.phase == publisher.phase == item["phase"]
            and run_binding == item["binding_sha256"]
            and stored["attempt_id"] == publisher.attempt_id
            and stored["inode"] == item["inode"]
            and stored["sha256"] == item["sha256"]
            and receipt is not None
            and receipt.status in {"interrupted", "failed"}
            and key not in seen_checks,
            "P05A retained verification differs from the original same-phase publisher",
        )
        seen_checks.add(key)

    represented = set()
    for row in payload["completed_shards"]:
        shard_id = row["shard_id"]
        event = original.get(shard_id)
        _require(
            event is not None
            and event["path"] == row["path"]
            and event["sha256"] == row["sha256"]
            and event["attempt_id"] == state["shard_attempts"].get(shard_id),
            "P05A completed shard differs from its durable original publication",
        )
        assert event is not None
        if sealed:
            _require(
                (root / event["path"]).stat().st_size == event["size_bytes"],
                "P05A sealed shard size differs from its durable publication",
            )
        else:
            _verify_original_file(root, event)
        represented.add(shard_id)

    pending = payload["pending_shard"]
    if pending is not None and state["pending_sha256"] is not None:
        shard_id = pending["shard_id"]
        event = original.get(shard_id)
        temporary = root / pending["temp_path"]
        candidate = temporary if temporary.exists() else root / pending["path"]
        _require(
            event is not None
            and candidate.stat().st_size == event["size_bytes"]
            and event["path"] == pending["path"]
            and event["attempt_id"] == state["shard_attempts"].get(shard_id)
            and event["inode"] == state["pending_inode"]
            and event["sha256"] == state["pending_sha256"],
            "P05A pending shard differs from its durable original publication",
        )
        represented.add(shard_id)
    _require(set(original) == represented, "P05A durable publication roster differs")
    verified = _retained_verifications(state)
    _require(
        len(verified) == len({proof.shard_id for proof in verified}),
        "P05A retained shard has duplicate completed repair proofs",
    )
    return verified


def _finish_pending(payload: dict[str, Any]) -> None:
    pending, state = payload["pending_shard"], payload["p05a"]
    if state["pending_sha256"] is not None and state["pending_published"]:
        payload["completed_shards"].append(
            {
                "shard_id": pending["shard_id"],
                "path": pending["path"],
                "sha256": state["pending_sha256"],
            }
        )
        payload["completed_shards"].sort(key=lambda item: item["shard_id"])
    else:
        state["shard_attempts"].pop(pending["shard_id"])
    payload["pending_shard"] = None
    state.update(pending_sha256=None, pending_inode=None, pending_published=False)


_Args = ParamSpec("_Args")
_Result = TypeVar("_Result")


def _storage_inode(fd: int) -> tuple[int, int]:
    info = os.fstat(fd)
    return info.st_dev, info.st_ino


@contextmanager
def _coordinated_storage(fd: int) -> Iterator[None]:
    try:
        with writer_storage_operation(_storage_inode(fd)):
            yield
    except StorageQuotaBusy as exc:
        raise ProductionResumeError(str(exc)) from exc


def _storage_write(
    method: Callable[Concatenate[RecoveryWriter, _Args], _Result],
) -> Callable[Concatenate[RecoveryWriter, _Args], _Result]:
    @wraps(method)
    def guarded(
        writer: RecoveryWriter, /, *args: _Args.args, **kwargs: _Args.kwargs
    ) -> _Result:
        with _coordinated_storage(writer._fd):
            return method(writer, *args, **kwargs)

    return guarded


class RecoveryWriter:
    """An exclusive writer with immutable result members and a mutable ledger."""

    def __init__(
        self,
        root: Path,
        fd: int,
        payload: dict[str, Any],
        limits: RecoveryLimits,
        read_meter: ReadMeter,
        supervisor: RunSupervisor,
        supervisor_key: SupervisorKey,
        work_attempt_caps: Mapping[str, int],
        shared_retry_policy: bool,
    ) -> None:
        self._work_attempt_caps = work_attempt_caps
        self._shared_retry_policy = shared_retry_policy
        self._supervisor_key = supervisor_key
        self._run_binding = supervisor_key.contract_sha256
        self._root, self._fd, self._payload = root, fd, payload
        self._limits, self._read_meter = limits, read_meter
        self._supervisor = supervisor

    @property
    def missing_shards(self) -> tuple[str, ...]:
        present = {row["shard_id"] for row in self._payload["completed_shards"]}
        return tuple(
            item["shard_id"]
            for item in self._payload["expected_shards"]
            if item["shard_id"] not in present
        )

    @property
    def identity(self) -> ProductionIdentity:
        return ProductionIdentity(**self._payload["identity"])

    @property
    def unverified_shards(self) -> frozenset[str]:
        return frozenset(_missing_verifications(self._payload))

    def phase_attempts(self, phase: str) -> tuple[AttemptRequest, ...]:
        return tuple(
            request
            for request in _requests(self._state).values()
            if request.phase == phase
        )

    def completed_phase_attempts(self, phase: str) -> tuple[AttemptRequest, ...]:
        settled = _settled_receipts(self._state)
        return tuple(
            request
            for request in self.phase_attempts(phase)
            if request.attempt_id in settled
            and settled[request.attempt_id].status == "completed"
        )

    @property
    def supervisor_key(self) -> SupervisorKey:
        return self._supervisor_key

    def verified_phase_attempt(
        self, phase: Phase, shard_ids: frozenset[str]
    ) -> tuple[AttemptRequest, MeterReceipt]:
        """Read phase custody from the authenticated state under the writer lock."""
        self._assert_locked_root()
        return _verified_phase_attempt(
            phase,
            shard_ids,
            self.phase_attempts(phase),
            tuple(_settled_receipts(self._state).values()),
            self._state["shard_attempts"],
            _retained_verifications(self._state),
        )

    @property
    def spent_cpu_microseconds(self) -> int:
        result = self._state["spent_cpu_microseconds"]
        assert type(result) is int
        return result

    @property
    def _state(self) -> dict[str, Any]:
        value = self._payload["p05a"]
        assert isinstance(value, dict)
        return value

    def _assert_locked_root(self) -> None:
        live = self._root.lstat()
        held = os.fstat(self._fd)
        _require(
            live.st_dev == held.st_dev
            and live.st_ino == held.st_ino
            and stat.S_ISDIR(live.st_mode),
            "P05A writer root was replaced",
        )

    def _storage(self) -> tuple[int, int]:
        self._assert_locked_root()
        files, _ = _bounded_tree_members(self._root)
        retained = temporary = 0
        for path in files:
            size = (self._root / path).lstat().st_size
            if Path(path).parts[0] == ".v4_pending":
                temporary += size
            else:
                retained += size
        return retained, observe_writer_storage(
            _storage_inode(self._fd), retained, temporary
        )

    def _check_storage(self, retained: int, temporary: int) -> None:
        _require(
            retained <= self._limits.retained_bytes
            and temporary <= self._limits.temporary_bytes
            and retained + temporary <= self._limits.combined_bytes,
            "P05A archive storage budget exhausted",
        )

    def _budget_growth(self, *, retained: int = 0, temporary: int = 0) -> None:
        live_retained, live_temporary = self._storage()
        self._check_storage(live_retained + retained, live_temporary + temporary)

    def _reserve_storage_tail(
        self,
        request: AttemptRequest,
        *,
        publication: tuple[dict[str, str], dict[str, Any]] | None = None,
        staged: bool = False,
    ) -> None:
        """Check live storage through a publication or retry and its seal tail."""
        retained, temporary = self._storage()
        old = (self._root / _LEDGER).stat().st_size
        fixed = retained - old
        journal = (self._root / _JOURNAL).stat().st_size
        size = 0
        payload = deepcopy(self._payload)
        state = payload["p05a"]

        def checkpoint(
            retained_add: int, temporary_add: int, event_bytes: int = 0
        ) -> None:
            nonlocal old, fixed, journal
            new = len(_bytes(payload))
            fixed += event_bytes
            journal += event_bytes
            _require(
                max(new, journal) <= MAX_PRODUCTION_METADATA_BYTES,
                "P05A publication metadata exceeds its cap",
            )
            self._check_storage(
                fixed + retained_add + old, temporary + temporary_add + new
            )
            self._check_storage(fixed + retained_add + new, temporary + temporary_add)
            old = new

        if publication is not None:
            pending, record = publication
            size = record["size_bytes"]
            if staged:
                # The actual staging name is already counted. Reintroduce its
                # size only at the live states where it will still be present.
                self._check_storage(retained, temporary)
                temporary -= size
            else:
                payload["pending_shard"] = pending
                state["shard_attempts"][record["shard_id"]] = request.attempt_id
                checkpoint(0, 0)
                state["pending_inode"] = record["inode"]
                checkpoint(0, 0)
            event = _journal_record("publication", record)
            state["shard_events"].append(event)
            state["pending_sha256"] = record["sha256"]
            checkpoint(0, size, len(_bytes(event)))
            self._check_storage(fixed + old + size, temporary + size)
            state["pending_published"] = True
            _finish_pending(payload)
            checkpoint(size, 0)
        else:
            reservation = asdict(request)
            state["attempts"].append({"request": reservation, "receipt": None})
            checkpoint(0, 0, len(_bytes(_journal_record("reserve", reservation))))
            needs_proof = _missing_verifications(payload)
            publishers = _requests(state)
            for shard, original in sorted(_publications(state).items()):
                publisher_id = original["attempt_id"]
                if (
                    shard not in needs_proof
                    or publishers[publisher_id].phase != request.phase
                ):
                    continue
                event = _journal_record(
                    "revalidate",
                    {
                        "attempt_id": request.attempt_id,
                        "binding_sha256": self._run_binding,
                        "phase": request.phase,
                        "shard_id": shard,
                        "sha256": original["sha256"],
                        "publisher_attempt_id": publisher_id,
                        "inode": original["inode"],
                    },
                )
                state["shard_events"].append(event)
                checkpoint(0, 0, len(_bytes(event)))

        # Allow the charge to be checkpointed even when the worker was interrupted.
        settlement = _settlement_request(request, state)
        receipt = asdict(
            MeterReceipt(
                request.attempt_id,
                request.binding_sha256,
                "interrupted",
                request.cpu_cap_microseconds,
                self._limits.retained_bytes,
                self._limits.temporary_bytes,
                self._limits.combined_bytes,
                self._limits.rss_bytes,
                "0" * 64,
                _staged_revalidations(state, request.attempt_id),
                settlement.custody_event_count,
                settlement.custody_sha256,
            )
        )
        state["attempts"][-1]["receipt"] = receipt
        state["spent_cpu_microseconds"] = self._limits.cpu_microseconds
        for name in _PEAK_FIELDS:
            state["peak_metered"][name] = receipt[name]
        checkpoint(size, 0, len(_bytes(_journal_record("settle", receipt))))
        state["seal_requested"] = True
        terminal = {"status": "completed", "reason": "x" * (_MAX_SEAL_REASON_BYTES - 3)}
        state["terminal"] = terminal
        checkpoint(size, 0, len(_bytes(_journal_record("seal", terminal))))
        completed = {row["shard_id"] for row in payload["completed_shards"]}
        missing = tuple(
            row["shard_id"]
            for row in payload["expected_shards"]
            if row["shard_id"] not in completed
        )
        manifest = len(
            _bytes(_final_payload(payload, terminal, "0" * 64, "0" * 64, missing))
        )
        _require(
            manifest <= MAX_PRODUCTION_METADATA_BYTES, "P05A manifest is too large"
        )
        # Account for the staged and linked manifest names at the same time.
        self._check_storage(fixed + old + size + manifest, temporary + manifest)

    def _checkpoint(self, *, fresh: bool = False) -> None:
        data = _bytes(self._payload)
        _require(len(data) <= MAX_PRODUCTION_METADATA_BYTES, "P05A ledger is too large")
        self._budget_growth(temporary=len(data))
        stage, ledger = self._root / _NEXT, self._root / _LEDGER
        _assert_no_symlink_components(self._root, stage, label="P05A checkpoint")
        _write_shard_payload(_create_file(stage), data)
        self._storage()
        if fresh:
            self._budget_growth(retained=len(data))
            _publish_without_replace(stage, ledger)
            stage.unlink()
        else:
            _inode(ledger)
            files, _ = _bounded_tree_members(self._root)
            retained = sum(
                (self._root / path).lstat().st_size
                for path in files
                if Path(path).parts[0] != ".v4_pending"
            )
            _require(
                retained - ledger.stat().st_size + len(data)
                <= self._limits.retained_bytes,
                "P05A ledger cannot fit the retained budget",
            )
            os.replace(stage, ledger)
            _sync_dir(self._root)
        _sync_dir(stage.parent)

    def _active(self) -> dict[str, Any] | None:
        attempts = self._state["attempts"]
        if not attempts or attempts[-1]["receipt"] is not None:
            return None
        active = attempts[-1]
        assert isinstance(active, dict)
        return active

    def _append(self, kind: str, record: Any) -> dict[str, Any]:
        event = _journal_record(kind, record)
        journal = self._root / _JOURNAL
        size = len(_bytes(event))
        _require(
            journal.lstat().st_size + size <= MAX_PRODUCTION_METADATA_BYTES,
            "P05A durable attempt journal exceeds its metadata cap",
        )
        self._budget_growth(retained=size)
        _append_attempt_event(self._root, event)
        return event

    @_storage_write
    def begin_attempt(
        self,
        cpu_cap_microseconds: int,
        *,
        phase: Phase = "generation",
        kind: AttemptKind = "initial",
    ) -> AttemptRequest:
        """Durably reserve a unique phase-bounded attempt before work starts."""
        self._assert_locked_root()
        _require(not self._state["terminal"], "P05A terminal attempt cannot run")
        _require(self._active() is None, "P05A attempt has unsettled spending")
        journal = _check_journal(self._root, self._payload, self._run_binding)
        history = _check_supervisor(
            self._supervisor, self._supervisor_key, self._payload
        )
        _check_accounting(
            self._payload, self._limits, self._read_meter, self._run_binding
        )
        _verify_shard_events(self._root, self._payload, self._run_binding)
        _require(
            phase in {"generation", "independent_replay"},
            "P05A attempt phase is invalid",
        )
        _require(kind in {"initial", "retry"}, "P05A attempt kind is invalid")
        _require(
            self.missing_shards
            or (kind == "retry" and _missing_verifications(self._payload)),
            "P05A package has no missing work or retained verification",
        )
        attempts = self._state["attempts"]
        _require(
            type(cpu_cap_microseconds) is int
            and 0
            < cpu_cap_microseconds
            <= self._limits.cpu_microseconds - self.spent_cpu_microseconds
            and journal.reservations < self._limits.max_attempts,
            "P05A attempt budget exhausted",
        )
        prior_phase_attempts = sum(
            entry["request"]["phase"] == phase for entry in attempts
        )
        if phase in self._work_attempt_caps:
            _require(
                prior_phase_attempts < self._work_attempt_caps[phase],
                "P05A cumulative timing work attempt budget exhausted",
            )
        _require(
            bool(prior_phase_attempts) == (kind == "retry"),
            "P05A phase initial/retry order differs",
        )
        ordinal = journal.reservations + 1
        attempt_id = f"attempt_{ordinal:04d}"
        root_info = os.fstat(self._fd)
        archive_root_inode = (root_info.st_dev, root_info.st_ino)
        request = AttemptRequest(
            attempt_id,
            _request_binding(
                self._run_binding,
                attempt_id,
                cpu_cap_microseconds,
                phase,
                kind,
                archive_root_inode,
            ),
            cpu_cap_microseconds,
            phase,
            kind,
            archive_root_inode,
        )
        bucket = _phase_bucket(request)
        _require(
            cpu_cap_microseconds + _attempt_spending(attempts)[bucket]
            <= self._state["phase_caps"][bucket],
            "P05A phase CPU reservation exceeds the registered partition",
        )
        if kind == "retry":
            if self._shared_retry_policy:
                reserved_phases = {entry["request"]["phase"] for entry in attempts}
                unfunded = {"generation", "independent_replay"} - reserved_phases
                mandatory = sum(self._state["phase_caps"][name] for name in unfunded)
                _require(
                    not any(entry["request"]["kind"] == "retry" for entry in attempts)
                    and journal.reservations + 1 + len(unfunded)
                    <= self._limits.max_attempts
                    and self.spent_cpu_microseconds + cpu_cap_microseconds + mandatory
                    <= self._limits.cpu_microseconds,
                    "P05A shared retry would consume another mandatory reservation",
                )
        # Every start consumes a slot, including the first generation and replay.
        # Fund its journal, checkpoint, interrupted settlement and seal first.
        self._reserve_storage_tail(request)
        record = asdict(request)
        _append_supervisor(
            self._supervisor,
            self._supervisor_key,
            history,
            SupervisorEvent("reserve", _bytes(record)),
        )
        self._append("reserve", record)
        attempts.append({"request": record, "receipt": None})
        self._checkpoint()
        return request

    @_storage_write
    def revalidate_retained(self, shard_id: str, regenerated: bytes) -> None:
        """Check separately regenerated bytes without replacing the retained file."""
        self._assert_locked_root()
        _check_journal(self._root, self._payload, self._run_binding)
        history = _check_supervisor(
            self._supervisor, self._supervisor_key, self._payload
        )
        _verify_shard_events(self._root, self._payload, self._run_binding)
        active = self._active()
        _require(
            active is not None, "P05A revalidation needs a metered same phase retry"
        )
        assert active is not None
        request = AttemptRequest(**active["request"])
        original = _publications(self._state).get(shard_id)
        _require(
            original is not None and shard_id in _missing_verifications(self._payload),
            "P05A retained publisher does not need verification",
        )
        assert original is not None
        publisher = _requests(self._state)[original["attempt_id"]]
        _require(
            request.kind == "retry" and request.phase == publisher.phase,
            "P05A revalidation needs a metered same phase retry",
        )
        digest = original["sha256"]
        _require(
            isinstance(regenerated, bytes)
            and len(regenerated) <= MAX_PRODUCTION_SHARD_BYTES
            and hashlib.sha256(regenerated).hexdigest() == digest,
            "P05A independently regenerated bytes do not match the retained shard",
        )
        _verify_original_file(self._root, original)
        _require(
            not any(
                name == shard_id
                for name, _ in _staged_revalidations(self._state, request.attempt_id)
            ),
            "P05A retained shard verification is duplicated in this retry",
        )
        record = {
            "attempt_id": request.attempt_id,
            "binding_sha256": self._run_binding,
            "phase": request.phase,
            "shard_id": shard_id,
            "sha256": digest,
            "publisher_attempt_id": publisher.attempt_id,
            "inode": original["inode"],
        }
        _append_supervisor(
            self._supervisor,
            self._supervisor_key,
            history,
            SupervisorEvent("revalidate", _bytes(record)),
        )
        self._state["shard_events"].append(self._append("revalidate", record))
        self._checkpoint()

    @_storage_write
    def publish(self, shard_id: str, data: bytes) -> None:
        """Record an in-flight file, sync its exact bytes, and publish once."""
        self._assert_locked_root()
        _check_journal(self._root, self._payload, self._run_binding)
        history = _check_supervisor(
            self._supervisor, self._supervisor_key, self._payload
        )
        _verify_shard_events(self._root, self._payload, self._run_binding)
        active = self._active()
        _require(active is not None, "P05A shard needs an active metered attempt")
        assert active is not None
        _require(not self._state["terminal"], "P05A terminal package cannot append")
        _require(self._payload["pending_shard"] is None, "P05A has an in-flight shard")
        _require(shard_id in self.missing_shards, "P05A shard is unknown or completed")
        _require(
            isinstance(data, bytes) and len(data) <= MAX_PRODUCTION_SHARD_BYTES,
            "P05A scientific shard exceeds its format ceiling",
        )
        request = AttemptRequest(**active["request"])
        _require(
            _shard_phase(shard_id) in {None, request.phase},
            "P05A shard publication is outside the attempt phase",
        )
        paths = {
            entry["shard_id"]: entry["path"]
            for entry in self._payload["expected_shards"]
        }
        path = self._root / paths[shard_id]
        temp = self._root / _STAGED_SHARD
        _assert_no_symlink_components(self._root, path, label="P05A shard")
        _assert_no_symlink_components(self._root, temp, label="P05A pending shard")
        _require(not path.exists() and not temp.exists(), "P05A shard path is occupied")
        # The immutable caller bytes are authoritative, including on recovery.
        digest = hashlib.sha256(data).hexdigest()
        pending = {
            "shard_id": shard_id,
            "path": paths[shard_id],
            "temp_path": _STAGED_SHARD.as_posix(),
        }
        record = {
            "attempt_id": request.attempt_id,
            "binding_sha256": self._run_binding,
            "phase": request.phase,
            "shard_id": shard_id,
            "path": paths[shard_id],
            "sha256": digest,
            "inode": [2**64 - 1, 2**64 - 1],
            "size_bytes": len(data),
        }
        self._reserve_storage_tail(request, publication=(pending, record))
        self._payload["pending_shard"] = pending
        self._state["shard_attempts"][shard_id] = active["request"]["attempt_id"]
        self._checkpoint()
        # Commit the staged inode before making any partial scientific write.
        fd = _create_file(temp)
        try:
            opened = os.fstat(fd)
            token = [opened.st_dev, opened.st_ino]
            _require(
                stat.S_ISREG(opened.st_mode)
                and opened.st_nlink == 1
                and token == _inode(temp),
                "P05A staged shard differs from its opened inode",
            )
            _sync_dir(temp.parent)
            self._state["pending_inode"] = token
            self._checkpoint()
        except BaseException:
            os.close(fd)
            raise
        _write_shard_payload(fd, data)
        record["inode"] = self._state["pending_inode"]
        self._assert_locked_root()
        _verify_original_file(self._root, record, location="staged")
        self._reserve_storage_tail(request, publication=(pending, record), staged=True)
        _append_supervisor(
            self._supervisor,
            self._supervisor_key,
            history,
            SupervisorEvent("publication", _bytes(record)),
        )
        self._state["shard_events"].append(self._append("publication", record))
        self._state["pending_sha256"] = digest
        self._checkpoint()
        _ensure_dirs(self._root, path.parent)
        self._budget_growth(retained=len(data))
        _finish_shard_link(self._root, record, recovered=False, observe=self._storage)
        self._state["pending_published"] = True
        _finish_pending(self._payload)
        self._checkpoint()

    @_storage_write
    def settle_attempt(self) -> MeterReceipt:
        """Persist the independently recovered charge for the active attempt."""
        self._assert_locked_root()
        active = self._active()
        _require(active is not None, "P05A has no active attempt to settle")
        assert active is not None
        _check_journal(self._root, self._payload, self._run_binding)
        _check_supervisor(self._supervisor, self._supervisor_key, self._payload)
        _verify_shard_events(self._root, self._payload, self._run_binding)
        _require(
            self._payload["pending_shard"] is None,
            "P05A cannot settle while a shard publication is pending",
        )
        receipt = _verified_charge(active, self._read_meter, self._limits, self._state)
        self._record_receipt(active, receipt)
        self._checkpoint()
        return receipt

    def _record_receipt(
        self, entry: dict[str, Any], receipt: MeterReceipt, *, journaled: bool = False
    ) -> None:
        _require(
            all(
                prior["receipt"] is None
                or prior["receipt"]["journal_sha256"] != receipt.journal_sha256
                for prior in self._state["attempts"]
            ),
            "P05A meter journal was reused",
        )
        request = AttemptRequest(**entry["request"])
        bucket = _phase_bucket(request)
        _require(
            _attempt_spending(self._state["attempts"])[bucket]
            + receipt.cpu_microseconds
            <= self._state["phase_caps"][bucket],
            "P05A settled phase CPU exceeds the registered partition",
        )
        record = _receipt_record(receipt, self._state)
        event = SupervisorEvent("settle", _bytes(record))
        history = _check_supervisor(
            self._supervisor, self._supervisor_key, self._payload, event
        )
        if not history or history[-1] != event:
            _append_supervisor(self._supervisor, self._supervisor_key, history, event)
        if not journaled:
            self._append("settle", record)
        self._state["spent_cpu_microseconds"] += receipt.cpu_microseconds
        for name in _PEAK_FIELDS:
            self._state["peak_metered"][name] = max(
                self._state["peak_metered"][name], getattr(receipt, name)
            )
        entry["receipt"] = record
        if receipt.status == "censored":
            self._state["terminal"] = {"status": "censored", "reason": "metered censor"}

    @_storage_write
    def seal(self, status: Literal["completed", "censored"], reason: str) -> None:
        """Publish an immutable terminal marker; a seal can never be reopened."""
        self._assert_locked_root()
        _require(
            status in {"completed", "censored"}
            and type(reason) is str
            and bool(reason)
            and len(_bytes(reason)) <= _MAX_SEAL_REASON_BYTES,
            "invalid P05A seal",
        )
        _require(self._active() is None, "P05A cannot seal without verified spending")
        _require(
            self._payload["pending_shard"] is None, "P05A cannot seal pending writes"
        )
        journal = _check_journal(self._root, self._payload, self._run_binding)
        _check_accounting(
            self._payload, self._limits, self._read_meter, self._run_binding
        )
        _verify_shard_events(self._root, self._payload, self._run_binding)
        candidate = _local_seal_event(self._root, self._payload, journal)
        if candidate is None:
            _check_supervisor(self._supervisor, self._supervisor_key, self._payload)
        else:
            checkpoint = _check_seal_history(
                self._supervisor, self._supervisor_key, self._payload, candidate
            )
            _require(
                not checkpoint.finalized, "P05A supervisor seal is already finalized"
            )
        terminal = {"status": status, "reason": reason}
        prior = self._state["terminal"]
        if status == "censored":
            _require(
                prior is not None and prior.get("status") == "censored",
                "P05A censor requires an independently verified meter stop",
            )
        _require(
            prior in (None, terminal)
            or (
                prior == {"status": "censored", "reason": "metered censor"}
                and status == "censored"
            ),
            "P05A interrupted terminal disposition differs",
        )
        _require(
            status != "completed" or not self.missing_shards, "P05A seal is incomplete"
        )
        _require(
            status != "completed" or not _missing_verifications(self._payload),
            "P05A retained shard requires completed same-phase retry verification",
        )
        path, draft = self._root / _MANIFEST, self._root / _STAGED_MANIFEST
        _require(
            not path.exists() and not path.is_symlink(), "P05A package is finalized"
        )
        publications = tuple(_publications(self._state).values())
        _terminal_inventory(
            self._root,
            {record["path"] for record in publications},
            linked=False,
            draft=draft.exists(),
        )
        _terminal_ledger_digest(self._root, self._payload)
        if draft.exists():
            _require(
                candidate is not None, "P05A sealed archive contains a foreign draft"
            )
            assert candidate is not None
            _check_manifest_draft(self._root, candidate, checkpoint.inode)
        if not self._state["seal_requested"]:
            self._append("seal", terminal)
            self._state["seal_requested"] = True
            self._state["terminal"] = terminal
            self._checkpoint()
        manifest = _final_payload(
            self._payload,
            terminal,
            _terminal_ledger_digest(self._root, self._payload),
            _check_journal(self._root, self._payload, self._run_binding).sha256,
            self.missing_shards,
        )
        data = _bytes(manifest)
        _require(
            len(data) <= MAX_PRODUCTION_METADATA_BYTES, "P05A manifest is too large"
        )
        intent = _seal_event(data)
        checkpoint = _check_seal_history(
            self._supervisor, self._supervisor_key, self._payload, intent
        )
        self._budget_growth(
            retained=len(data), temporary=len(data) if checkpoint.inode is None else 0
        )
        history = checkpoint.history
        _require(not checkpoint.finalized, "P05A supervisor seal is already finalized")
        if not checkpoint.authorized:
            _append_supervisor(self._supervisor, self._supervisor_key, history, intent)
            history = (*history, intent)
        manifest_inode = checkpoint.inode
        if manifest_inode is None:
            _write_manifest_draft(draft, data)
            manifest_inode = _inode(draft)
            _check_manifest_draft(self._root, intent, manifest_inode)
            event = _seal_link(intent, manifest_inode)
            _append_supervisor(self._supervisor, self._supervisor_key, history, event)
            history = (*history, event)
        _check_manifest_draft(self._root, intent, manifest_inode)
        _publish_without_replace(draft, path)
        _require(
            _inode(path) == _inode(draft) == manifest_inode
            and path.stat().st_nlink == 2,
            "P05A linked and staged manifests differ",
        )
        draft.unlink()
        _sync_dir(draft.parent)
        self._assert_locked_root()
        _verify_terminal_files(
            self._root,
            manifest_inode,
            hashlib.sha256(data).hexdigest(),
            publications,
        )
        _append_supervisor(
            self._supervisor,
            self._supervisor_key,
            history,
            SupervisorEvent("finalize", intent.record),
        )


def _final_payload(
    payload: Mapping[str, Any],
    terminal: Mapping[str, str],
    ledger_sha256: str,
    attempt_journal_sha256: str,
    missing: tuple[str, ...],
    *,
    schema: str | None = None,
) -> dict[str, Any]:
    version = schema or (
        _RECEIPT_SCHEMA
        if payload["p05a"].get("custody_protocol") == _CUSTODY_PROTOCOL
        else _LEGACY_RECEIPT_SCHEMA
    )
    # The v4 archive already authenticates the complete resume ledger by
    # hash. Keep the ledger itself as the one copy of its accounting.
    records = dict(payload)
    if version == _RECEIPT_SCHEMA:
        records["p05a"] = {
            name: payload["p05a"][name]
            for name in ("spent_cpu_microseconds", "peak_metered")
        }
    return records | {
        "schema_version": version,
        "package_status": terminal["status"],
        "status": terminal["status"],
        "reason": terminal["reason"],
        "resume_sha256": ledger_sha256,
        "attempt_journal_sha256": attempt_journal_sha256,
        "missing_shard_ids": list(missing),
    }


def _local_seal_event(
    root: Path, payload: Mapping[str, Any], journal: _JournalPosition
) -> SupervisorEvent | None:
    if not payload["p05a"]["seal_requested"]:
        return None
    completed = {row["shard_id"] for row in payload["completed_shards"]}
    missing = tuple(
        row["shard_id"]
        for row in payload["expected_shards"]
        if row["shard_id"] not in completed
    )
    return _seal_event(
        _bytes(
            _final_payload(
                payload,
                payload["p05a"]["terminal"],
                sha256_file(root / _LEDGER, max_bytes=MAX_PRODUCTION_METADATA_BYTES),
                journal.sha256,
                missing,
            )
        )
    )


def _admitted_recovery_limits(
    repo: Path, config: RunInput
) -> tuple[RecoveryLimits, dict[str, int], dict[str, int], bool]:
    config_path = repo / config.path
    _assert_no_symlink_components(repo, config_path, label="P05A recovery limits")
    with config_path.open("rb") as stream:
        raw_config = stream.read(MAX_PRODUCTION_METADATA_BYTES + 1)
    _require(
        len(raw_config) <= MAX_PRODUCTION_METADATA_BYTES
        and hashlib.sha256(raw_config).hexdigest() == config.sha256,
        "P05A recovery config differs from its admitted digest",
    )

    def unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        values = dict(pairs)
        _require(len(pairs) == len(values), "duplicate field in P05A recovery config")
        return values

    try:
        configuration = json.loads(raw_config, object_pairs_hook=unique_keys)
        limits = RecoveryLimits.for_run(
            configuration.get("run_id"), **configuration["recovery_limits"]
        )
        seconds = {
            phase: configuration["allowance"][key]
            for phase, key in _PHASE_FIELDS.items()
        }
        _require(
            all(
                type(value) is int and value >= (phase != "retry")
                for phase, value in seconds.items()
            ),
            "P05A generation, replay and retry CPU budgets were not registered",
        )
        phase_caps = {phase: value * 1_000_000 for phase, value in seconds.items()}
        _require(
            limits.cpu_microseconds <= sum(phase_caps.values()),
            "P05A aggregate CPU exceeds the registered phase allowances",
        )
        work_caps: dict[str, int] = {}
        if "timing_work" in configuration:
            work = configuration["timing_work"]
            phases = {"generation", "independent_replay"}
            _require(
                isinstance(work, dict) and set(work) == phases,
                "P05A timing work requires both admitted phases",
            )
            for phase in phases:
                contract = work[phase]
                attempts = contract["max_attempts"]
                _require(
                    type(attempts) is int
                    and attempts > 0
                    and all(
                        type(contract[f"max_attempt_{unit}"]) is int
                        and type(contract[f"max_total_{unit}"]) is int
                        and 0
                        <= attempts * contract[f"max_attempt_{unit}"]
                        <= contract[f"max_total_{unit}"]
                        for unit in ("cells", "relaxations")
                    ),
                    "P05A cumulative timing work allowance is invalid",
                )
                work_caps[phase] = attempts
        shared_retry = (
            bool(work_caps)
            and {"worker_wall_seconds", "sealed_verification"} <= configuration.keys()
        )
        return limits, phase_caps, work_caps, shared_retry
    except (TypeError, KeyError, ValueError) as exc:
        raise ProductionResumeError("P05A recovery limits were not registered") from exc


def _new_payload(
    root: str,
    mission: str,
    identity: ProductionIdentity,
    expected: Mapping[str, str],
    limits: RecoveryLimits,
    phase_caps: dict[str, int],
) -> dict[str, Any]:
    return {
        "schema_version": P05A_RESUME_SCHEMA,
        "mission_id": mission,
        "registered_root": root,
        "package_status": "incomplete",
        "identity": asdict(identity),
        "expected_shards": [
            {"shard_id": shard, "path": path}
            for shard, path in sorted(expected.items())
        ],
        "completed_shards": [],
        "pending_shard": None,
        "p05a": {
            "custody_protocol": _CUSTODY_PROTOCOL,
            "limits": asdict(limits),
            "phase_caps": phase_caps,
            "attempts": [],
            "shard_events": [],
            "seal_requested": False,
            "spent_cpu_microseconds": 0,
            "peak_metered": dict.fromkeys(_PEAK_FIELDS, 0),
            "shard_attempts": {},
            "pending_sha256": None,
            "pending_inode": None,
            "pending_published": False,
            "terminal": None,
        },
    }


def _check_accounting(
    payload: dict[str, Any],
    limits: RecoveryLimits,
    read_meter: ReadMeter,
    run_binding: str,
) -> tuple[dict[str, Any], MeterReceipt] | None:
    state = payload["p05a"]
    _require(
        isinstance(state, dict)
        and set(state)
        == (
            {
                "limits",
                "phase_caps",
                "attempts",
                "shard_events",
                "seal_requested",
                "spent_cpu_microseconds",
                "peak_metered",
                "shard_attempts",
                "pending_sha256",
                "pending_inode",
                "pending_published",
                "terminal",
            }
            | ({"custody_protocol"} if "custody_protocol" in state else set())
        )
        and _bytes(state["limits"]) == _bytes(asdict(limits))
        and state.get("custody_protocol", _CUSTODY_PROTOCOL) == _CUSTODY_PROTOCOL
        and isinstance(state["phase_caps"], dict)
        and set(state["phase_caps"]) == set(_PHASE_FIELDS)
        and all(
            type(cap) is int and cap >= (phase != "retry")
            for phase, cap in state["phase_caps"].items()
        )
        and isinstance(state["shard_events"], list)
        and type(state["seal_requested"]) is bool
        and (not state["seal_requested"] or state["terminal"] is not None)
        and isinstance(state["attempts"], list)
        and len(state["attempts"]) <= limits.max_attempts
        and isinstance(state["shard_attempts"], dict)
        and state["pending_published"] is False,
        "P05A recovery accounting differs from the registered contract",
    )
    terminal = state["terminal"]
    _require(
        terminal is None
        or (
            isinstance(terminal, dict)
            and set(terminal) == {"reason", "status"}
            and terminal["status"] in {"completed", "censored"}
            and isinstance(terminal["reason"], str)
            and terminal["reason"]
        ),
        "P05A terminal intent is invalid",
    )
    spending = 0
    peaks = dict.fromkeys(_PEAK_FIELDS, 0)
    active = None
    known_ids = set()
    initial_phases = set()
    phase_spending = dict.fromkeys(_PHASE_FIELDS, 0)
    journals = set()
    for i, entry in enumerate(state["attempts"], start=1):
        _require(
            isinstance(entry, dict)
            and set(entry) == {"receipt", "request"}
            and isinstance(entry["request"], dict)
            and set(entry["request"])
            == {
                "attempt_id",
                "binding_sha256",
                "cpu_cap_microseconds",
                "phase",
                "kind",
            }
            | ({"archive_root_inode"} & entry["request"].keys()),
            "P05A attempt ledger field mismatch",
        )
        request = AttemptRequest(**entry["request"])
        _require(
            request.attempt_id == f"attempt_{i:04d}"
            and request.phase in {"generation", "independent_replay"}
            and request.kind in {"initial", "retry"}
            and (request.phase in initial_phases) == (request.kind == "retry")
            and type(request.cpu_cap_microseconds) is int
            and 0 < request.cpu_cap_microseconds <= limits.cpu_microseconds - spending
            and request.binding_sha256
            == _request_binding(
                run_binding,
                request.attempt_id,
                request.cpu_cap_microseconds,
                request.phase,
                request.kind,
                request.archive_root_inode,
            ),
            "P05A prior attempt identity or CPU reservation is invalid",
        )
        known_ids.add(request.attempt_id)
        initial_phases.add(request.phase)
        bucket = _phase_bucket(request)
        _require(
            phase_spending[bucket] + request.cpu_cap_microseconds
            <= state["phase_caps"][bucket],
            "P05A past attempt exceeds the phase CPU partition",
        )
        verified = _verified_charge(entry, read_meter, limits, state)
        _require(
            verified.journal_sha256 not in journals, "P05A meter journal was reused"
        )
        journals.add(verified.journal_sha256)
        _require(
            verified.status != "censored"
            or (
                i == len(state["attempts"])
                and (
                    entry["receipt"] is None
                    or (terminal is not None and terminal["status"] == "censored")
                )
            ),
            "P05A accounting reopened a censored attempt",
        )
        if entry["receipt"] is None:
            _require(
                i == len(state["attempts"]) and terminal is None,
                "P05A ledger has an out-of-order unsettled attempt",
            )
            active = (entry, verified)
        else:
            spending += verified.cpu_microseconds
            phase_spending[bucket] += verified.cpu_microseconds
            for name in _PEAK_FIELDS:
                peaks[name] = max(peaks[name], getattr(verified, name))
    _require(
        type(state["spent_cpu_microseconds"]) is int
        and spending == state["spent_cpu_microseconds"] <= limits.cpu_microseconds
        and state["peak_metered"] == peaks,
        "P05A cumulative CPU charge does not reconcile",
    )
    if terminal is not None and terminal["status"] == "censored":
        _require(
            bool(state["attempts"])
            and state["attempts"][-1]["receipt"]["status"] == "censored",
            "P05A censor requires an independently verified meter stop",
        )
    expected = {entry["shard_id"] for entry in payload["completed_shards"]}
    pending = payload["pending_shard"]
    if pending:
        expected.add(pending["shard_id"])
        _require(
            state["shard_attempts"].get(pending["shard_id"]) in known_ids,
            "P05A in-flight shard has no authorized attempt",
        )
    _require(
        set(state["shard_attempts"]) == expected
        and set(state["shard_attempts"].values()) <= known_ids,
        "P05A shard attempt inventory does not reconcile",
    )
    return active


def _check_pending(
    root: Path, payload: Mapping[str, Any], expected: Mapping[str, str]
) -> tuple[dict[str, str], str | None]:
    state = payload.get("p05a")
    _require(isinstance(state, dict), "P05A accounting section is absent")
    assert isinstance(state, dict)
    pending = payload.get("pending_shard")
    temp = root / _STAGED_SHARD
    digest = state.get("pending_sha256")
    token = state.get("pending_inode")
    _assert_no_symlink_components(root, temp, label="P05A pending shard")
    if pending is None:
        _require(
            digest is None and token is None and not temp.exists(),
            "P05A orphaned staged shard",
        )
        return {}, None
    _require(
        isinstance(pending, dict)
        and set(pending) == {"shard_id", "path", "temp_path"}
        and isinstance(pending["shard_id"], str)
        and pending["temp_path"] == _STAGED_SHARD.as_posix()
        and (
            token is None
            or (
                isinstance(token, list)
                and len(token) == 2
                and all(type(item) is int and item > 0 for item in token)
            )
        )
        and (digest is None or (isinstance(digest, str) and _SHA256.fullmatch(digest))),
        "P05A pending record is invalid",
    )
    _require(
        pending["shard_id"] in expected
        and pending["path"] == expected[pending["shard_id"]],
        "P05A pending record differs from the expected shard bank",
    )
    target = root / expected[pending["shard_id"]]
    _assert_no_symlink_components(root, target, label="P05A pending target")
    temp_exists, published = temp.exists(), target.exists()
    actual = None
    if temp_exists:
        _require(_inode(temp) == token, "P05A pending temporary inode is unknown")
        _require(
            temp.stat().st_nlink == (2 if published else 1),
            "P05A pending temporary file has foreign hardlink aliases",
        )
        actual = sha256_file(temp, max_bytes=MAX_PRODUCTION_SHARD_BYTES)
        _require(
            digest is None or actual == digest, "P05A pending temporary bytes changed"
        )
    recovery = {}
    if published:
        _require(
            isinstance(digest, str)
            and _inode(target) == token
            and target.stat().st_nlink == (2 if temp_exists else 1),
            "P05A unverified bytes occupy a pending target",
        )
        assert isinstance(digest, str)
        recovery[pending["shard_id"]] = digest
    _require(
        digest is None or temp_exists or published,
        "P05A verified pending bytes are missing",
    )
    return recovery, actual


def _restore(
    writer: RecoveryWriter, *, recovered: bool, retain_terminal_draft: bool
) -> None:
    root, payload = writer._root, writer._payload
    drafts = (_NEXT,) if retain_terminal_draft else (_NEXT, _STAGED_MANIFEST)
    for member in drafts:
        path = root / member
        if path.exists():
            _inode(path)
            path.unlink()
            _sync_dir(path.parent)
    pending = payload["pending_shard"]
    if pending is None:
        return
    temp = root / _STAGED_SHARD
    digest = payload["p05a"]["pending_sha256"]
    if digest is not None:
        record = _publications(payload["p05a"])[pending["shard_id"]]
        if not recovered:
            _ensure_dirs(root, (root / pending["path"]).parent)
            writer._budget_growth(retained=record["size_bytes"])
        _finish_shard_link(root, record, recovered=recovered, observe=writer._storage)
    elif temp.exists():
        # Only an uncommitted partial write lacks an external publication.
        temp.unlink()
        _sync_dir(temp.parent)
    payload["p05a"]["pending_published"] = digest is not None
    _finish_pending(payload)


def _check_admitted_contract(
    payload: Any, genesis: Mapping[str, Any], *, legacy_readback: bool = False
) -> None:
    fields = set(genesis) - {"completed_shards", "pending_shard", "p05a"}
    _require(
        isinstance(payload, dict)
        and set(payload) == set(genesis)
        and all(_bytes(payload[key]) == _bytes(genesis[key]) for key in fields)
        and isinstance(payload["p05a"], dict)
        and _bytes(payload["p05a"].get("limits")) == _bytes(genesis["p05a"]["limits"])
        and _bytes(payload["p05a"].get("phase_caps"))
        == _bytes(genesis["p05a"]["phase_caps"])
        and (
            "custody_protocol" not in payload["p05a"]
            if legacy_readback
            else payload["p05a"].get("custody_protocol") == _CUSTODY_PROTOCOL
        ),
        "P05A recovery ledger differs from the typed registered contract",
    )


def _exact_custody_tail(
    history: SupervisorHistory, payload: Mapping[str, Any]
) -> dict[str, Any] | None:
    prefix = _local_supervisor_history(payload)
    if history[: len(prefix)] != prefix or len(history) != len(prefix) + 1:
        return None
    tail = history[-1]
    if tail.kind not in {"publication", "revalidate", "settle"}:
        return None
    try:
        record = json.loads(tail.record)
        _require(
            isinstance(record, dict) and _bytes(record) == tail.record,
            "P05A authenticated custody checkpoint is not canonical",
        )
        request = payload["p05a"]["attempts"][-1]
        _require(
            request["receipt"] is None
            and request["request"]["attempt_id"] == record.get("attempt_id"),
            "P05A authenticated custody checkpoint has no matching active attempt",
        )
    except (IndexError, TypeError, ValueError) as exc:
        raise ProductionResumeError(
            "P05A authenticated custody checkpoint is invalid"
        ) from exc
    return _journal_record(tail.kind, record)


def _project_publication_tail(
    root: Path, payload: dict[str, Any], event: dict[str, Any], run_binding: str
) -> None:
    """Project one external publication or retry proof before changing the package."""
    state = payload["p05a"]
    record = event["record"]
    if event["kind"] == "publication":
        pending = payload["pending_shard"]
        temp = root / _STAGED_SHARD
        _require(
            pending is not None
            and pending["shard_id"] == record.get("shard_id")
            and pending["path"] == record.get("path")
            and state["pending_sha256"] is None
            and state["pending_inode"] is not None
            and record.get("inode") == state["pending_inode"]
            and (not (root / pending["path"]).exists())
            and temp.is_file()
            and _inode(temp) == record["inode"]
            and sha256_file(temp, max_bytes=MAX_PRODUCTION_SHARD_BYTES)
            == record.get("sha256"),
            "P05A authenticated publication is missing its exact staged bytes",
        )
        state["pending_sha256"] = record["sha256"]
    try:
        state["shard_events"].append(event)
        _verify_shard_events(root, payload, run_binding)
    except (KeyError, TypeError, AttributeError) as exc:
        raise ProductionResumeError(
            "P05A authenticated publication or retry proof is invalid"
        ) from exc


@contextmanager
def open_p05a_writer(
    repo: Path,
    run_id: str,
    *,
    read_meter: ReadMeter,
    supervisor: RunSupervisor,
    expected_identity: ProductionIdentity | None = None,
) -> Iterator[RecoveryWriter]:
    """Open a fresh package or explicitly resume its exact committed identity.

    The execution adapter must supply authenticated meter receipts and durable
    supervisor history from outside the package rollback boundary. It must
    account for startup, checkpoints, interruptions and finalization.
    """
    repo = repo.resolve(strict=True)
    admission = inspect_p05a_run(repo, run_id)
    if admission.status != "admitted" or admission.config is None:
        # The common preflight provides the exact reservation disposition.
        preflight_p05a_fresh(repo, run_id)
        raise ProductionResumeError("P05A run is reserved")
    limits, phase_caps, work_caps, shared_retry = _admitted_recovery_limits(
        repo, admission.config
    )
    expected = dict(admission.expected_shards)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    _assert_mission_branch(repo, registry)
    root = _resolve_registered_destination(
        repo, registry, registered_root=admission.registered_root, destination=None
    )
    _assert_no_symlink_components(repo, root, label="P05A writer root")
    if expected_identity is None or not os.path.lexists(root):
        plan = preflight_p05a_fresh(repo, run_id)
        _require(plan.destination == root, "P05A preflight root differs")
        payload = _new_payload(
            plan.registered_root,
            plan.mission_id,
            plan.identity,
            expected,
            limits,
            phase_caps,
        )
        supervisor_key = _supervisor_key(payload)
        run_binding = supervisor_key.contract_sha256
        _check_supervisor(supervisor, supervisor_key, payload)
        if expected_identity is not None:
            # The previous process may have saved the identity and died before
            # mkdir. Only the exact authenticated, unspent admission can proceed.
            _require(
                plan.identity == expected_identity
                and isinstance(supervisor, _IdentitySupervisor)
                and supervisor.diagnostic_identity(plan.identity.campaign_id)
                == (supervisor_key, plan.identity),
                "P05A missing destination has no matching pre-start identity",
            )
        if isinstance(supervisor, _IdentitySupervisor):
            # The authority lock serializes the first save. A failed identity
            # reservation must leave the fresh destination absent.
            supervisor.remember_diagnostic_identity(supervisor_key, plan.identity)
        _ensure_dirs(repo, root.parent)
        root.mkdir(mode=0o700)
        _sync_dir(root.parent)
        with _locked(root) as fd:
            _check_supervisor(supervisor, supervisor_key, payload)
            (root / _NEXT.parent).mkdir(mode=0o700)
            _sync_dir(root)
            writer = RecoveryWriter(
                root,
                fd,
                payload,
                limits,
                read_meter,
                supervisor,
                supervisor_key,
                work_caps,
                shared_retry,
            )
            writer._budget_growth(
                retained=len(_bytes(_journal_header(payload, run_binding)))
            )
            _create_attempt_journal(root, payload, run_binding)
            writer._checkpoint(fresh=True)
            yield writer
        return

    inputs = verify_p05a_admitted_inputs(repo, admission)
    _validate_production_identity(expected_identity)
    _require(
        (
            inputs.config_digest,
            inputs.bank_digest,
            inputs.task_digest,
            inputs.campaign_id,
        )
        == (
            expected_identity.config_digest,
            expected_identity.bank_digest,
            expected_identity.task_digest,
            expected_identity.campaign_id,
        )
        and _git(repo, "rev-parse", "HEAD").strip()
        == expected_identity.source_revision,
        "P05A source revision or input identity differs from admission",
    )
    genesis = _new_payload(
        admission.registered_root,
        registry.mission_id,
        expected_identity,
        expected,
        limits,
        phase_caps,
    )
    supervisor_key = _supervisor_key(genesis)
    run_binding = supervisor_key.contract_sha256
    if isinstance(supervisor, _IdentitySupervisor):
        _require(
            supervisor.diagnostic_identity(expected_identity.campaign_id)
            == (supervisor_key, expected_identity),
            "P05A resume requires the original authenticated pre-start identity",
        )
    with _locked(root) as fd:
        if (root / _MANIFEST).exists() or (root / _MANIFEST).is_symlink():
            raise ProductionResumeError("a finalized P05A package may never be resumed")
        ledger = root / _LEDGER
        _assert_no_symlink_components(root, ledger, label="P05A ledger")
        _require(ledger.is_file(), "P05A resume requires the durable initial ledger")
        _require_single_link(ledger)
        payload = _duplicate_safe_json(ledger)
        _check_admitted_contract(payload, genesis)
        history = _authoritative_history(supervisor, supervisor_key)
        exact_tail = _exact_custody_tail(history, payload)
        journal = _check_journal(root, payload, run_binding, exact_tail)
        recovery, temp_digest = _check_pending(root, payload, expected)
        plan_resume = preflight_p05a_resume(
            repo,
            run_id,
            expected_identity=expected_identity,
            recoverable_shards=recovery,
            pending_temp_sha256=temp_digest,
        )
        _require(plan_resume.destination == root, "P05A resume root differs")
        _require(
            not (root / _STAGED_MANIFEST).exists()
            or payload["p05a"].get("terminal") is not None,
            "P05A has an orphaned terminal draft",
        )
        recovery_custody = exact_tail is not None and exact_tail["kind"] != "settle"
        if recovery_custody:
            assert exact_tail is not None
            _project_publication_tail(root, payload, exact_tail, run_binding)
        pending_charge = _check_accounting(payload, limits, read_meter, run_binding)
        _verify_shard_events(root, payload, run_binding)
        allowed_tail = (
            SupervisorEvent(
                "settle", _bytes(_receipt_record(pending_charge[1], payload["p05a"]))
            )
            if pending_charge is not None
            else _local_seal_event(root, payload, journal)
        )
        staged_inode = None
        if allowed_tail is not None and allowed_tail.kind == "seal":
            checkpoint = _check_seal_history(
                supervisor, supervisor_key, payload, allowed_tail
            )
            _require(
                not checkpoint.finalized, "P05A supervisor seal is already finalized"
            )
            staged_inode = checkpoint.inode
            history = checkpoint.history
        else:
            history = _check_supervisor(
                supervisor, supervisor_key, payload, allowed_tail
            )
        draft = root / _STAGED_MANIFEST
        if draft.exists() or staged_inode is not None:
            _require(
                draft.is_file()
                and allowed_tail is not None
                and allowed_tail.kind == "seal"
                and history[len(_local_supervisor_history(payload)) :][:1]
                == (allowed_tail,),
                "P05A interrupted finalization draft differs from the supervisor seal",
            )
            assert allowed_tail is not None
            _check_manifest_draft(root, allowed_tail, staged_inode)
        writer = RecoveryWriter(
            root,
            fd,
            payload,
            limits,
            read_meter,
            supervisor,
            supervisor_key,
            work_caps,
            shared_retry,
        )
        with _coordinated_storage(fd):
            if recovery_custody:
                assert exact_tail is not None
                if not journal.tail_present:
                    writer._append(exact_tail["kind"], exact_tail["record"])
                writer._checkpoint()
            _restore(
                writer,
                recovered=bool(plan_resume.recovered_shards),
                retain_terminal_draft=staged_inode is not None,
            )
            if pending_charge is not None:
                writer._record_receipt(
                    *pending_charge,
                    journaled=journal.tail_present and not recovery_custody,
                )
            writer._checkpoint()
        yield writer


@dataclass(frozen=True, slots=True)
class SealedPackage:
    """Read-only custody receipt for one exact finalized P05A package."""

    root: Path
    identity: ProductionIdentity
    status: Literal["completed", "censored"]
    manifest_sha256: str
    ledger_sha256: str
    shards: tuple[VerifiedShard, ...]
    missing_shard_ids: tuple[str, ...]
    spent_cpu_microseconds: int
    protected_locks: int
    retained_bytes: int
    interrupted_final_link: bool
    published_by: tuple[tuple[str, str], ...]
    metered_attempts: tuple[MeterReceipt, ...]
    retained_verifications: tuple[RetainedVerification, ...] = ()
    attempt_requests: tuple[AttemptRequest, ...] = ()
    shard_sizes: tuple[tuple[str, int], ...] = ()

    def read_shard(self, shard_id: str) -> bytes:
        """Return only a previously verified shard, rechecking bytes at use."""
        shard = next((row for row in self.shards if row.shard_id == shard_id), None)
        if shard is None:
            raise ProductionResumeError(f"P05A sealed shard is absent: {shard_id}")
        _assert_no_symlink_components(
            Path(self.root.anchor), shard.path, label="P05A sealed shard"
        )
        try:
            fd = os.open(shard.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                _require(
                    stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                    f"P05A sealed shard is aliased or non-regular: {shard_id}",
                )
                body = stream.read(MAX_PRODUCTION_SHARD_BYTES + 1)
        except OSError as exc:
            raise ProductionResumeError(
                f"P05A sealed shard is unreadable: {shard_id}"
            ) from exc
        _require(
            len(body) == info.st_size == dict(self.shard_sizes)[shard_id]
            and len(body) <= MAX_PRODUCTION_SHARD_BYTES
            and hashlib.sha256(body).hexdigest() == shard.sha256,
            f"P05A sealed shard bytes changed: {shard_id}",
        )
        return body


def _sealed_rows(
    root: Path, raw: object, expected: Mapping[str, str]
) -> tuple[VerifiedShard, ...]:
    _require(isinstance(raw, list), "P05A sealed completed inventory is invalid")
    assert isinstance(raw, list)
    found: dict[str, VerifiedShard] = {}
    for row in raw:
        _require(
            isinstance(row, dict)
            and set(row) == {"shard_id", "path", "sha256"}
            and isinstance(row["shard_id"], str)
            and row["shard_id"] in expected
            and row["shard_id"] not in found
            and expected[row["shard_id"]] == row["path"]
            and isinstance(row["sha256"], str)
            and _SHA256.fullmatch(row["sha256"]),
            "P05A sealed shard row differs from its frozen inventory",
        )
        path = root / row["path"]
        _assert_no_symlink_components(root, path, label="P05A sealed shard")
        _require(path.is_file(), f"P05A sealed shard is missing: {row['shard_id']}")
        _require_single_link(path)
        _require(
            sha256_file(path, max_bytes=MAX_PRODUCTION_SHARD_BYTES) == row["sha256"],
            f"P05A sealed shard bytes changed: {row['shard_id']}",
        )
        found[row["shard_id"]] = VerifiedShard(
            row["shard_id"], row["path"], path, row["sha256"]
        )
    _require(list(found) == sorted(found), "P05A sealed shard order differs")
    return tuple(found.values())


@dataclass(frozen=True, slots=True)
class _VerifiedSeal:
    package: SealedPackage
    supervisor_key: SupervisorKey
    checkpoint: _SealingCheckpoint
    publications: tuple[Mapping[str, Any], ...]


def _verify_seal(
    repo: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    read_meter: ReadMeter,
    supervisor: RunSupervisor,
    locked_cleanup_fd: int | None = None,
) -> _VerifiedSeal:
    repo = repo.resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    _assert_mission_branch(repo, registry)
    admission = inspect_p05a_run(repo, run_id)
    inputs = verify_p05a_admitted_inputs(repo, admission, read_only=True)
    _validate_production_identity(expected_identity)
    _require(
        inputs.config_digest == expected_identity.config_digest
        and inputs.bank_digest == expected_identity.bank_digest
        and inputs.task_digest == expected_identity.task_digest
        and inputs.campaign_id == expected_identity.campaign_id,
        "P05A sealed identity differs from admission",
    )
    source = expected_identity.source_revision
    _require(
        _git(repo, "merge-base", source, "HEAD").strip() == source,
        "P05A sealed source is not an ancestor of the review source",
    )
    for item in (admission.config, admission.bank, admission.task):
        assert item is not None
        _require(
            _git(repo, "rev-parse", f"{source}:{item.path}").strip()
            == _git(repo, "rev-parse", f"HEAD:{item.path}").strip(),
            f"P05A reviewed input differs from generation source: {item.path}",
        )
    original_registry = json.loads(_git(repo, "show", f"{source}:{P05A_MISSION_REL}"))
    live_registry = _duplicate_safe_json(registry.mission_path)
    _require(
        original_registry["mission_id"] == registry.mission_id
        and original_registry["run_admissions"][run_id]
        == live_registry["run_admissions"][run_id],
        "P05A sealed source admission differs from the review registry",
    )
    locks = verify_mission_locks(repo, registry)
    for lock in locks:
        _require(
            _git(repo, "rev-parse", f"{source}:{lock.path}").strip() == lock.object_id,
            f"P05A sealed source does not preserve predecessor lock: {lock.path}",
        )
    root = _resolve_registered_destination(
        repo, registry, registered_root=admission.registered_root, destination=None
    )
    assert admission.config is not None
    config, phase_caps, _, _ = _admitted_recovery_limits(repo, admission.config)
    expected = dict(admission.expected_shards)
    genesis = _new_payload(
        admission.registered_root,
        registry.mission_id,
        expected_identity,
        expected,
        config,
        phase_caps,
    )
    supervisor_key = _supervisor_key(genesis)
    run_binding = supervisor_key.contract_sha256
    manifest, ledger = root / _MANIFEST, root / _LEDGER
    for member in (manifest, ledger):
        _assert_no_symlink_components(root, member, label="P05A sealed metadata")
        _require(member.is_file(), f"P05A sealed metadata is absent: {member.name}")
    _require_single_link(ledger)
    current = _duplicate_safe_json(ledger)
    final = _duplicate_safe_json(manifest)
    _require(
        isinstance(final, dict)
        and final.get("schema_version")
        in {_RECEIPT_SCHEMA, _FULL_RECEIPT_SCHEMA, _LEGACY_RECEIPT_SCHEMA},
        "P05A sealed receipt version is invalid",
    )
    legacy_readback = final["schema_version"] == _LEGACY_RECEIPT_SCHEMA
    _require(
        not legacy_readback or locked_cleanup_fd is None,
        "P05A legacy publication history is available only for sealed readback",
    )
    _check_admitted_contract(current, genesis, legacy_readback=legacy_readback)
    _require(current["pending_shard"] is None, "P05A sealed ledger has a pending shard")
    journal_digest = _check_journal(root, current, run_binding).sha256
    rows = _sealed_rows(root, current["completed_shards"], expected)
    missing = tuple(sorted(set(expected) - {row.shard_id for row in rows}))
    terminal = current["p05a"].get("terminal")
    _require(
        isinstance(terminal, dict)
        and set(terminal) == {"status", "reason"}
        and terminal["status"] in {"completed", "censored"}
        and isinstance(terminal["reason"], str)
        and terminal["reason"]
        and (terminal["status"] != "completed" or not missing),
        "P05A sealed terminal status or denominator is invalid",
    )
    assert isinstance(terminal, dict)
    ledger_digest = sha256_file(ledger, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
    _require(
        _bytes(final)
        == _bytes(
            _final_payload(
                current,
                terminal,
                ledger_digest,
                journal_digest,
                missing,
                schema=final["schema_version"],
            )
        ),
        "P05A manifest differs from its verified ledger and shard roster",
    )
    # Portable identities only apply to readback; that path must authenticate
    # the external finalize event below before returning a sealed package.
    authenticated = _verify_shard_events(
        root, current, run_binding, sealed=locked_cleanup_fd is None
    )
    _require(
        _check_accounting(current, config, read_meter, run_binding) is None,
        "P05A sealed package carries unknown spending",
    )
    _require(
        terminal["status"] != "completed" or not _missing_verifications(current),
        "P05A sealed retained shard requires completed same-phase retry verification",
    )
    _require(
        current["p05a"]["seal_requested"]
        and current["p05a"]["pending_sha256"] is None
        and current["p05a"]["pending_inode"] is None,
        "P05A sealed ledger still has a pending shard transaction",
    )
    manifest_digest = sha256_file(manifest, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
    intent = SupervisorEvent("seal", _bytes({"manifest_sha256": manifest_digest}))
    checkpoint = _check_seal_history(supervisor, supervisor_key, current, intent)
    interrupted_link = (root / _STAGED_MANIFEST).exists()
    if locked_cleanup_fd is None:
        _require(
            not interrupted_link,
            "P05A sealed archive contains a staged finalization draft",
        )
        _require_single_link(manifest)
        _require(checkpoint.finalized, "P05A supervisor finalization is incomplete")
    else:
        held, actual = os.fstat(locked_cleanup_fd), root.lstat()
        _require(
            (held.st_dev, held.st_ino) == (actual.st_dev, actual.st_ino)
            and stat.S_ISDIR(actual.st_mode),
            "P05A interrupted finalization root differs from its exclusive lock",
        )
        _require(
            not checkpoint.finalized
            and checkpoint.inode is not None
            and _inode(manifest) == checkpoint.inode,
            "P05A interrupted manifest has no matching unfinalized supervisor link",
        )
        if interrupted_link:
            duplicate = root / _STAGED_MANIFEST
            _require(
                _inode(duplicate) == checkpoint.inode and manifest.stat().st_nlink == 2,
                "P05A interrupted package contains a foreign finalization draft",
            )
        else:
            _require_single_link(manifest)
    retained, temporary = _terminal_inventory(
        root, {row.relative_path for row in rows}, linked=True, draft=interrupted_link
    )
    _require(
        retained <= config.retained_bytes
        and temporary <= config.temporary_bytes
        and retained + temporary <= config.combined_bytes,
        "P05A sealed archive exceeds the registered storage envelope",
    )
    package = SealedPackage(
        root,
        expected_identity,
        terminal["status"],
        manifest_digest,
        ledger_digest,
        rows,
        missing,
        current["p05a"]["spent_cpu_microseconds"],
        len(locks),
        retained,
        interrupted_link,
        tuple(sorted(current["p05a"]["shard_attempts"].items())),
        tuple(_decode_receipt(row["receipt"]) for row in current["p05a"]["attempts"]),
        authenticated,
        tuple(_requests(current["p05a"]).values()),
        tuple(
            sorted(
                (shard_id, event["size_bytes"])
                for shard_id, event in _publications(current["p05a"]).items()
            )
        ),
    )

    return _VerifiedSeal(
        package,
        supervisor_key,
        checkpoint,
        tuple(_publications(current["p05a"]).values()),
    )


def verify_sealed_p05a(
    repo: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    read_meter: ReadMeter,
    supervisor: RunSupervisor,
) -> SealedPackage:
    """Verify exact, alias-free sealed custody and independent terminal history."""
    return _verify_seal(
        repo,
        run_id,
        expected_identity=expected_identity,
        read_meter=read_meter,
        supervisor=supervisor,
    ).package


@contextmanager
def eligible_p05a_readback(
    repo: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    supervisor: RunSupervisor,
) -> Iterator[tuple[SupervisorKey, SupervisorEvent]]:
    """Coordinate reservation against the authenticated finalization under lock."""
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    _assert_mission_branch(repo, registry)
    admission = inspect_p05a_run(repo, run_id)
    assert admission.config is not None
    root = _resolve_registered_destination(
        repo, registry, registered_root=admission.registered_root, destination=None
    )
    limits, caps, _, _ = _admitted_recovery_limits(repo, admission.config)
    genesis = _new_payload(
        admission.registered_root,
        registry.mission_id,
        expected_identity,
        dict(admission.expected_shards),
        limits,
        caps,
    )
    key = _supervisor_key(genesis)
    _require(root.is_dir(), "P05A sealed verification requires a finalized package")
    with _locked(root) as fd:
        manifest = root / _MANIFEST
        _require(
            os.path.samestat(os.fstat(fd), root.lstat())
            and manifest.is_file()
            and not os.path.lexists(root / _STAGED_MANIFEST),
            "P05A sealed verification requires a finalized package",
        )
        _require_single_link(manifest)
        history = _authoritative_history(supervisor, key)
        digest = sha256_file(manifest, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
        final = SupervisorEvent("finalize", _bytes({"manifest_sha256": digest}))
        _require(
            bool(history) and history[-1] == final,
            "P05A sealed verification requires authenticated finalization",
        )
        payload = _duplicate_safe_json(manifest)
        _require(
            payload.get("package_status") == "completed",
            "P05A cannot replay a censored sealed diagnostic",
        )
        yield key, final


def finish_interrupted_p05a_seal(
    repo: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    read_meter: ReadMeter,
    supervisor: RunSupervisor,
    before_finalize: Callable[[SealedPackage], None] | None = None,
) -> None:
    """Finish only the authenticated final link transaction under an exclusive lock."""
    repo = repo.resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    admission = inspect_p05a_run(repo, run_id)
    root = _resolve_registered_destination(
        repo, registry, registered_root=admission.registered_root, destination=None
    )
    with _locked(root) as fd, _coordinated_storage(fd):
        verified = _verify_seal(
            repo,
            run_id,
            expected_identity=expected_identity,
            read_meter=read_meter,
            supervisor=supervisor,
            locked_cleanup_fd=fd,
        )
        if before_finalize is not None:
            before_finalize(verified.package)
        # Make the already verified terminal name durable before unlinking the
        # staged name, including death just after link() and before its fsync.
        os.fsync(fd)
        if verified.package.interrupted_final_link:
            pending_fd = os.open(
                _STAGED_MANIFEST.parent,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=fd,
            )
            try:
                info = os.stat(
                    _STAGED_MANIFEST.name, dir_fd=pending_fd, follow_symlinks=False
                )
                _require(
                    stat.S_ISREG(info.st_mode)
                    and info.st_nlink == 2
                    and [info.st_dev, info.st_ino] == verified.checkpoint.inode,
                    "P05A staged manifest changed before interrupted cleanup",
                )
                os.unlink(_STAGED_MANIFEST.name, dir_fd=pending_fd)
                os.fsync(pending_fd)
            finally:
                os.close(pending_fd)
        _verify_terminal_files(
            root,
            verified.checkpoint.inode,
            verified.package.manifest_sha256,
            verified.publications,
        )
        _append_supervisor(
            supervisor,
            verified.supervisor_key,
            verified.checkpoint.history,
            SupervisorEvent(
                "finalize",
                _bytes({"manifest_sha256": verified.package.manifest_sha256}),
            ),
        )
