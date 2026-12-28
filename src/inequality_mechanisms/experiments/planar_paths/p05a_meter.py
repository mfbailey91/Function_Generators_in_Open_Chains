"""Trusted supervisor for a single numerical worker per attempt.

Provision the journal outside the checkout, controlled by the supervisor, with
a separately held secret. The worker receives neither the secret nor an
authority handle. A signed, locked head records every snapshot change. Copying
back an older checkout, or restoring the snapshot alone, cannot rewind spending.
Authority storage and its head must themselves have independent rollback
protection. Their joint restoration and same-user hostile processes require a
deployment boundary which the isolated local rehearsal does not establish.

The attempt interval covers launch, child interpreter startup, parent work,
publication and child shutdown. An enclosing run accountant must also cover
the launcher's startup, operations between attempts, finalization and cleanup.
The watchdog samples the single child and supervisor. The monitored timing
diagnostic also requires an independent tree observer. Neither polling path
certifies a hard bound on allocations between samples.
"""

from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import math
import os
import re
import resource
import signal
import stat
import subprocess
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO, Literal

from inequality_mechanisms.audits.v4_production_guard import (
    MissionRegistryError,
    ProductionIdentity,
    _duplicate_safe_json,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    SPATIAL_STOP_BYTES,
    V6_ID,
    V6_WALL_RESERVE_SECONDS,
    MonitoredPhaseCaps,
    monitored_timing_caps,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    AttemptRequest,
    MeterReceipt,
    RecoveryLimits,
    SettlementRequest,
    _bytes,
    _request_binding,
    _supervisor_key,
)
from inequality_mechanisms.experiments.planar_paths.p05a_storage import (
    RSS_STOP as _RSS_STOP,
)
from inequality_mechanisms.experiments.planar_paths.p05a_storage import (
    AttemptStorage,
    Inode,
    StorageQuotaBusy,
    register_attempt_storage,
)
from inequality_mechanisms.experiments.planar_paths.p05a_storage import (
    effective_rss_stop as effective_rss_stop,
)
from inequality_mechanisms.experiments.planar_paths.p05a_supervisor import (
    SupervisorEvent,
    SupervisorHistory,
    SupervisorKey,
)
from inequality_mechanisms.experiments.planar_paths.p05a_tree import (
    ProcessExiting,
    process_cpu,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    _archive_usage,
    _cpu,
    _rss_monitor,
    _rss_peak,
)

_MAX_SIZE = 32 * 1024**2
# One authenticated snapshot, its atomic replacement, and the append-only head.
_MAX_LIVE_SIZE = 80 * 1024**2
_MAX_HEAD_SIZE = _MAX_LIVE_SIZE - 2 * _MAX_SIZE
# Explicitly fund a bounded stop even if the untrusted worker's events do not fit.
_METER_TAIL = 64 * 1024
_CUSTODY_TAIL = 16 * 1024
_VERSION = "planar.paths.p05a.authority.v1"
_State = dict[str, Any]
_Status = Literal["completed", "interrupted", "failed", "censored"]


class MeterUnavailable(RuntimeError):
    """Missing authority, unsupported data or an uncertain attempt."""


class ObserverLost(MeterUnavailable):
    """Monitoring stopped after a reservation that still needs settlement."""


def _check(condition: object) -> None:
    if not condition:
        raise MeterUnavailable("Unverified P05A authority or attempted operation")


def _digest(data: object) -> str:
    return hashlib.sha256(_bytes(data)).hexdigest()


def readback_measurement_valid(
    receipt: Mapping[str, Any], limits: Mapping[str, int], *, run_id: str | None = None
) -> bool:
    """Require actual spending for every settlement and bounds for success."""
    status = receipt.get("status")
    cpu = receipt.get("cpu_microseconds")
    wall = receipt.get("wall_seconds")
    rss = receipt.get("observed_rss_bytes")
    manifest = receipt.get("manifest_sha256")
    revision = receipt.get("verifier_revision")
    if (
        status not in ("completed", "censored", "failed")
        or type(cpu) is not int
        or cpu < 0
        or not isinstance(wall, (int, float))
        or isinstance(wall, bool)
        or wall < 0
        or (type(wall) is float and not math.isfinite(wall))
        or type(rss) is not int
        or rss <= 0
        or not isinstance(manifest, str)
        or re.fullmatch(r"[0-9a-f]{64}", manifest) is None
        or not isinstance(revision, str)
        or re.fullmatch(r"[0-9a-f]{40}", revision) is None
    ):
        return False
    if status != "completed":
        return True
    science = receipt.get("science_sha256")
    sampled = receipt.get("sampled_parent_and_worker_rss_bytes")
    return (
        0 < cpu <= limits["cpu_seconds"] * 1_000_000
        and 0 < wall <= limits["wall_seconds"]
        and type(sampled) is int
        and sampled >= 0
        and max(rss, sampled)
        <= effective_rss_stop(
            limits.get(
                "rss_bytes", SPATIAL_STOP_BYTES if run_id == SPATIAL_ID else _RSS_STOP
            ),
            run_id=run_id,
        )
        and isinstance(science, str)
        and re.fullmatch(r"[0-9a-f]{64}", science) is not None
        and all(
            type(receipt.get(field)) is int and receipt[field] > 0
            for field in ("worker_pid", "input_bytes", "capture_bytes")
        )
    )


def _check_file(fd: int) -> None:
    info = os.fstat(fd)
    _check(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_uid == os.geteuid()
        and not info.st_mode & 0o077
    )


def _authority_tail(state: _State) -> tuple[int, int]:
    """Reserve bytes and head appends through each outstanding settlement."""
    space = appends = 0
    if state.get("bounded_timing_v1", {}).get("state") == "running":
        # The outer coordinator writes one final status, bounded to 64 KiB.
        space += 64 * 1024
        appends += 1
    for slot in state["slots"].values():
        active = slot["active"]
        if active is not None:
            # Worker start, publication of two shards, meter and settlement.
            attempt = state["attempts"][active]
            if attempt["result"] is None:
                published = sum(
                    event["kind"] in {"publication", "revalidate"}
                    and event["record"]["attempt_id"]
                    == attempt["request"]["attempt_id"]
                    for event in slot["history"]
                )
                space += _METER_TAIL
                appends += int(not attempt["started"]) + max(0, 2 - published) + 1
            space += _CUSTODY_TAIL
            appends += 1
        previous = slot["history"][-1]["kind"] if slot["history"] else None
        if previous not in (None, "finalize"):
            # Three bounded terminal custody events remain after settlement.
            count = {"seal": 2, "link": 1}.get(previous, 3)
            space += count * 1024
            appends += count
    for read in state.get("sealed_reads", {}).values():
        if read["receipt"] is None:
            space += _CUSTODY_TAIL
            appends += 1
    return space, appends


def _entries(slot: _State) -> SupervisorHistory:
    return tuple(
        SupervisorEvent(row["kind"], _bytes(row["record"])) for row in slot["history"]
    )


def _slot(state: _State, key: SupervisorKey) -> _State | None:
    for value in (key.contract_sha256, key.admission_sha256):
        _check(
            type(value) is str
            and len(value) == 64
            and bytes.fromhex(value).hex() == value
        )
    slot: _State | None = state["slots"].get(key.admission_sha256)
    if slot is not None:
        _check(slot["contract"] == key.contract_sha256)
    else:
        _check(
            all(
                entry["contract"] != key.contract_sha256
                for entry in state["slots"].values()
            )
        )
    return slot


def _attempt(state: _State, request: AttemptRequest) -> tuple[_State, _State]:
    entry: _State = state["attempts"][request.binding_sha256]
    expected = {
        field: getattr(request, field) for field in AttemptRequest.__dataclass_fields__
    }
    if (
        expected["archive_root_inode"] is None
        and "archive_root_inode" not in entry["request"]
    ):
        # Historical settled receipts use the original request schema.
        del expected["archive_root_inode"]
    _check(_bytes(expected) == _bytes(entry["request"]))
    return entry, state["slots"][entry["slot"]]


def _custody(slot: _State, request: AttemptRequest) -> list[_State]:
    return [
        event
        for event in slot["history"]
        if event["kind"] in {"publication", "revalidate"}
        and event["record"]["attempt_id"] == request.attempt_id
    ]


def _append(
    state: _State, key: SupervisorKey, slot: _State, event: SupervisorEvent
) -> None:
    """Canonical transitions with independently metered settlements."""
    history = slot["history"]
    previous = history[-1]["kind"] if history else None
    row = json.loads(event.record)
    _check(isinstance(row, dict) and _bytes(row) == event.record)
    record = {"kind": event.kind, "record": row}
    _check(record not in history)
    if event.kind == "reserve":
        _check(previous in (None, "settle"))
        req = AttemptRequest(**row)
        _check(_bytes(asdict(req)) == event.record)
        count = sum(r["kind"] == "reserve" for r in history)
        _check(
            req.attempt_id == f"attempt_{count + 1:04d}"
            and type(req.cpu_cap_microseconds) is int
            and req.cpu_cap_microseconds > 0
            and req.phase in ("generation", "independent_replay")
            and req.kind in ("initial", "retry")
        )
        _check(
            req.binding_sha256
            == _request_binding(
                key.contract_sha256,
                req.attempt_id,
                req.cpu_cap_microseconds,
                req.phase,
                req.kind,
                req.archive_root_inode,
            )
        )
        _check(req.binding_sha256 not in state["attempts"])
        _check(
            (req.kind == "retry")
            == any(
                r["kind"] == "reserve" and r["record"]["phase"] == req.phase
                for r in history
            )
        )
        if previous == "settle":
            _check(history[-1]["record"]["status"] != "censored")
        state["attempts"][req.binding_sha256] = {
            "request": row,
            "slot": key.admission_sha256,
            "started": False,
            "result": None,
        }
        slot["active"] = req.binding_sha256
    elif event.kind in ("publication", "revalidate", "settle"):
        _check(previous in ("reserve", "publication", "revalidate"))
        attempt = state["attempts"][slot["active"]]
        request = attempt["request"]
        _check(attempt["started"] and row["attempt_id"] == request["attempt_id"])
        if event.kind == "settle":
            _check(
                attempt["result"] is not None
                and _bytes(attempt["result"]["receipt"]) == event.record
                and row["retained_bytes"]
                >= sum(
                    published["record"]["size_bytes"]
                    for published in history
                    if published["kind"] == "publication"
                )
            )
            slot["active"] = None
        else:
            _check(
                attempt["result"] is None
                and row["phase"] == request["phase"]
                and row["binding_sha256"] == key.contract_sha256
            )
            _check(event.kind != "revalidate" or request["kind"] == "retry")
    elif event.kind == "seal":
        _check(previous == "settle")
    elif event.kind == "link":
        _check(
            previous == "seal"
            and history[-1]["record"]["manifest_sha256"] == row["manifest_sha256"]
        )
    else:
        _check(
            event.kind == "finalize"
            and previous == "link"
            and _bytes(history[-2]["record"]) == event.record
        )
    history.append(record)


class DurableSupervisor:
    """An explicitly provisioned, external, authenticated compare-and-append store."""

    def __init__(self, path: Path, secret: bytes) -> None:
        _check(type(secret) is bytes and len(secret) >= 32)
        self.path = path.parent.resolve() / path.name
        self._secret = secret
        self._head = self.path.with_name(self.path.name + ".head")

    @classmethod
    def provision(cls, path: Path, secret: bytes) -> DurableSupervisor:
        """Create a new empty authority once. Missing files are never auto-created."""
        authority = cls(path, secret)
        _check(not any((folder / ".git").exists() for folder in authority.path.parents))
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
        fd = os.open(authority._head, flags, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            os.close(os.open(authority.path, flags, 0o600))
            authority._save(fd, {"schema": _VERSION, "slots": {}, "attempts": {}})
        finally:
            os.close(fd)
        return authority

    def _mac(self, raw: bytes) -> bytes:
        label = os.fsencode(self.path) + b"\x00"
        return hmac.digest(self._secret, label + raw, "sha256")

    def _save(self, fd: int, state: _State) -> None:
        raw = _bytes(state)
        reserve, appends = _authority_tail(state)
        head = os.fstat(fd).st_size
        _check(len(raw) + reserve <= _MAX_SIZE)
        _check(head + 32 * (1 + appends) <= _MAX_HEAD_SIZE)
        # Account for both snapshots concurrently. Check space before replacing
        # a reservation, including the next settlement and atomic overlap.
        current = self.path.lstat().st_size
        disk = os.statvfs(self.path.parent)
        _check(disk.f_bavail * disk.f_frsize >= _MAX_LIVE_SIZE - current - head)
        stage = self.path.with_name(self.path.name + ".next")
        tmp_fd = os.open(
            stage, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
        try:
            with os.fdopen(tmp_fd, "wb") as stream:
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(stage, self.path)
            # Between replace and the head fsync a crash causes a hold. Never
            # repair the head by trusting the contents of the snapshot alone.
            _check(os.write(fd, self._mac(raw)) == 32)
            os.fsync(fd)
            directory = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            stage.unlink(missing_ok=True)

    @contextmanager
    def _transaction(self, *, write: bool = False) -> Iterator[_State]:
        try:
            fd = os.open(
                self._head,
                (os.O_RDWR if write else os.O_RDONLY) | os.O_NOFOLLOW | os.O_NONBLOCK,
            )
            try:
                fcntl.flock(fd, fcntl.LOCK_EX if write else fcntl.LOCK_SH)
                _check_file(fd)
                length = os.lseek(fd, 0, os.SEEK_END)
                _check(32 <= length <= _MAX_HEAD_SIZE and length % 32 == 0)
                tag = os.pread(fd, 32, length - 32)
                source = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                with os.fdopen(source, "rb") as stream:
                    _check_file(source)
                    raw = stream.read(_MAX_SIZE + 1)
                _check(
                    len(raw) <= _MAX_SIZE and hmac.compare_digest(tag, self._mac(raw))
                )
                state = json.loads(raw)
                _check(state["schema"] == _VERSION)
                yield state
                if write:
                    self._save(fd, state)
            finally:
                os.close(fd)
        except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
            raise MeterUnavailable(
                "P05A authority could not authenticate operation"
            ) from exc

    def history(self, key: SupervisorKey) -> SupervisorHistory | None:
        try:
            with self._transaction() as state:
                slot = _slot(state, key)
                return () if slot is None else _entries(slot)
        except MeterUnavailable:
            return None

    def compare_and_append(
        self, key: SupervisorKey, expected: SupervisorHistory, event: SupervisorEvent
    ) -> bool:
        try:
            with self._transaction(write=True) as state:
                slot = _slot(state, key)
                if slot is None:
                    _check(not expected and event.kind == "reserve")
                    slot = {
                        "contract": key.contract_sha256,
                        "history": [],
                        "active": None,
                    }
                    state["slots"][key.admission_sha256] = slot
                _check(_entries(slot) == expected)
                _append(state, key, slot, event)
        except MeterUnavailable:
            return False
        return True

    def remember_diagnostic_identity(
        self, key: SupervisorKey, identity: ProductionIdentity
    ) -> None:
        """Preserve the first admitted identity independently of archive and stdout."""
        row = {"key": asdict(key), "identity": asdict(identity)}
        with self._transaction(write=True) as state:
            if _slot(state, key) is None:
                # Reserve the source-bound admission before creating any files.
                # An empty slot records no resource debit or permission to start.
                state["slots"][key.admission_sha256] = {
                    "contract": key.contract_sha256,
                    "history": [],
                    "active": None,
                }
            previous = state.setdefault("diagnostics", {}).setdefault(
                identity.campaign_id, row
            )
            _check(previous == row)

    def diagnostic_identity(
        self, campaign_id: str
    ) -> tuple[SupervisorKey, ProductionIdentity] | None:
        with self._transaction() as state:
            row = state.get("diagnostics", {}).get(campaign_id)
            if row is None:
                return None
            key = SupervisorKey(**row["key"])
            _slot(state, key)
            return key, ProductionIdentity(**row["identity"])

    def reserve_readback(
        self,
        key: str,
        limits: Mapping[str, int],
        *,
        custody: SupervisorKey,
        finalization: SupervisorEvent,
    ) -> None:
        """Debit the independent one-use verification outside sealed custody."""
        with self._transaction(write=True) as state:
            slot = _slot(state, custody)
            _check(
                finalization.kind == "finalize"
                and slot is not None
                and bool(slot["history"])
                and _entries(slot)[-1] == finalization
            )
            reads = state.setdefault("sealed_reads", {})
            _check(key not in reads and limits["max_attempts"] == 1)
            reads[key] = {
                "limits": dict(limits),
                "receipt": None,
                "custody": asdict(custody),
                "manifest_sha256": json.loads(finalization.record)["manifest_sha256"],
            }

    def settle_readback(self, key: str, receipt: Mapping[str, Any]) -> None:
        with self._transaction(write=True) as state:
            read = state["sealed_reads"][key]
            _check(
                read["receipt"] is None
                and (
                    "manifest_sha256" not in read
                    or receipt.get("manifest_sha256") == read["manifest_sha256"]
                )
                and readback_measurement_valid(
                    receipt,
                    read["limits"],
                    run_id=state.get("bounded_timing_v1", {}).get("run_id"),
                )
            )
            read["receipt"] = json.loads(_bytes(dict(receipt)))

    def readback_receipt(self, key: str) -> Mapping[str, Any] | None:
        read = self.readback_reservation(key)
        return None if read is None else read["receipt"]

    def readback_reservation(self, key: str) -> Mapping[str, Any] | None:
        with self._transaction() as state:
            value: dict[str, Any] | None = state.get("sealed_reads", {}).get(key)
            return value

    def _result(self, request: AttemptRequest) -> _State:
        with self._transaction() as state:
            entry, slot = _attempt(state, request)
            result: _State = entry["result"]
            _check(result is not None)
            receipt = result["receipt"]
            _check(_digest(result["measurements"]) == receipt["journal_sha256"])
            expected = SettlementRequest(
                **entry["request"],
                custody_event_count=receipt["custody_event_count"],
                custody_sha256=receipt["custody_sha256"],
            )
            if isinstance(request, SettlementRequest):
                _check(_bytes(asdict(expected)) == _bytes(asdict(request)))
            custody = _custody(slot, request)
            _check(
                expected.custody_event_count == len(custody)
                and expected.custody_sha256 == _digest(custody)
            )
            return result

    def read_meter(self, request: SettlementRequest) -> MeterReceipt | None:
        try:
            _check(isinstance(request, SettlementRequest))
            row = self._result(request)["receipt"]
            row["revalidated_shards"] = tuple(map(tuple, row["revalidated_shards"]))
            return MeterReceipt(**row)
        except MeterUnavailable:
            return None

    def events_for(self, request: AttemptRequest) -> tuple[_State, ...]:
        return tuple(self._result(request)["measurements"]["events"])

    def measurements_for(self, request: AttemptRequest) -> _State:
        result: _State = self._result(request)["measurements"]
        return result


def _children_cpu() -> float:
    return _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))


def measured_stop(
    caps: MonitoredPhaseCaps, *, worker: float, supervisor: float, elapsed: float
) -> str | None:
    """Check independent clocks, retaining the funded stop and reap margins."""
    if not all(
        type(value) in (int, float) and 0 <= value < math.inf
        for value in (worker, supervisor, elapsed)
    ):
        return "invalid_counters"
    if elapsed >= caps.wall_seconds - V6_WALL_RESERVE_SECONDS:
        return "wall"
    if worker >= caps.worker_cpu_seconds:
        return "worker_cpu"
    if supervisor >= caps.supervisor_cpu_seconds:
        return "supervisor_cpu"
    if (
        worker + supervisor
        >= caps.aggregate_cpu_seconds - caps.termination_margin_seconds
    ):
        return "cpu_reserve"
    return None


@dataclass(slots=True)
class _WorkerClock:
    """Track the same unreaped process. Never use elapsed time as CPU."""

    birth: int | None = None
    seconds: float = 0.0

    def sample(self, pid: int) -> float:
        birth, seconds = process_cpu(pid)
        if (
            type(birth) is not int
            or birth <= 0
            or (self.birth is not None and self.birth != birth)
            or type(seconds) not in (int, float)
            or not self.seconds <= seconds < math.inf
        ):
            raise MeterUnavailable("Invalid P05A numerical process identity or CPU")
        self.birth, self.seconds = birth, seconds
        return seconds


def _output(stream: BinaryIO | int | None, inherited: int) -> BinaryIO | int:
    if stream is not None:
        return stream
    try:
        if stat.S_ISREG(os.fstat(inherited).st_mode):
            return inherited
    except OSError:
        pass
    return subprocess.DEVNULL


def _capture_fds(
    *streams: tuple[BinaryIO | int, bool],
) -> dict[Inode, tuple[int, int]]:
    captures: dict[Inode, tuple[int, int]] = {}
    for stream, inherited in streams:
        fd = stream if isinstance(stream, int) else stream.fileno()
        if fd < 0:
            continue
        info = os.fstat(fd)
        _check(stat.S_ISREG(info.st_mode))
        inode = (info.st_dev, info.st_ino)
        baseline = info.st_size if inherited else 0
        if inode not in captures or baseline < captures[inode][1]:
            captures[inode] = fd, baseline
    return captures


def numerical_worker_environment(
    env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Use the registered single numerical thread for every worker role."""
    environment = dict(os.environ if env is None else env)
    environment.update(
        OMP_NUM_THREADS="1",
        MKL_NUM_THREADS="1",
        BLIS_NUM_THREADS="1",
        OPENBLAS_NUM_THREADS="1",
        NUMEXPR_NUM_THREADS="1",
        VECLIB_MAXIMUM_THREADS="1",
    )
    return environment


class AttemptMeter:
    """Single-use trusted observer started only on a new durable reservation.

    CPU is the parent process delta plus the larger of reaped-child totals
    and the direct wait4 measurements (never their sum). Only one child may
    run at a time. The receipt keeps independently measured high-water values
    apart from the recorded scientific execution events.
    """

    def __init__(
        self,
        supervisor: DurableSupervisor,
        request: AttemptRequest,
        root: Path,
        *,
        rehearsal_caps: MonitoredPhaseCaps | None = None,
    ) -> None:
        self._exclusive = threading.Lock()
        self._pid = os.getpid()
        self._started = time.monotonic_ns()
        self._parent_start = time.process_time_ns()
        self._children_start = _children_cpu()
        self._supervisor = supervisor
        self._req = request
        self._root = root.resolve(strict=True)
        self._caps = (
            monitored_timing_caps(self._root.name).phase(request.phase)
            if self._root.name in (V6_ID, SPATIAL_ID)
            else rehearsal_caps
        )
        if self._caps is not None:
            _check(
                self._caps.aggregate_cpu_seconds * 1_000_000
                == request.cpu_cap_microseconds
            )
        _check(
            type(request) is AttemptRequest
            and not supervisor.path.is_relative_to(self._root)
        )
        try:
            ledger = _duplicate_safe_json(self._root / "resume.json")
            key = _supervisor_key(ledger)
            self._limits = RecoveryLimits.for_run(
                self._root.name, **ledger["p05a"]["limits"]
            )
            _check(
                self._root.parts[-len(Path(ledger["registered_root"]).parts) :]
                == Path(ledger["registered_root"]).parts
            )
            _check(
                _bytes(ledger["p05a"]["attempts"][-1]["request"])
                == _bytes(asdict(request))
            )
            self._root_stat = self._root.lstat()
            _check(
                stat.S_ISDIR(self._root_stat.st_mode)
                and request.archive_root_inode is not None
                and _bytes(request.archive_root_inode)
                == _bytes([self._root_stat.st_dev, self._root_stat.st_ino])
            )
        except (
            MissionRegistryError,
            OSError,
            ValueError,
            KeyError,
            TypeError,
            IndexError,
        ) as exc:
            raise MeterUnavailable("Meter requires the exact reserved archive") from exc
        self._status: _Status = "completed"
        self._observer_stop: str | None = None
        self._worker_stop: str | None = None
        self._done = self._running = False
        self._events: list[_State] = []
        self._event_bytes = 0
        self._event_digest = hashlib.sha256()
        self._children: list[_State] = []
        self._peak_rss = self._worker_rss = 0
        self._retained = self._temporary = self._combined = 0
        self._storage = AttemptStorage()
        self._rss = _rss_monitor()
        self._sample()
        _check(self._stop_reason() is None)
        with supervisor._transaction(write=True) as state:
            entry, slot = _attempt(state, request)
            _check(
                entry["slot"] == key.admission_sha256
                and slot["contract"] == key.contract_sha256
            )
            _check(not entry["started"] and slot["active"] == request.binding_sha256)
            entry["started"] = True
            try:
                register_attempt_storage(
                    (self._root_stat.st_dev, self._root_stat.st_ino), self._storage
                )
            except StorageQuotaBusy as exc:
                raise MeterUnavailable(str(exc)) from exc

    def _active(self) -> None:
        _check(self._pid == os.getpid() and not self._done)

    def observe(self, event: Mapping[str, Any]) -> None:
        """Freeze an observation immediately, independently of supplied charges."""
        with self._claim():
            self._active()
            _check(isinstance(event, Mapping))
            encoded = _bytes(dict(event))
            self._event_bytes += len(encoded)
            self._event_digest.update(encoded)
            if self._event_bytes <= _MAX_SIZE:
                self._events.append(json.loads(encoded))

    def _assert_root(self) -> None:
        try:
            current = self._root.lstat()
        except OSError as exc:
            raise MeterUnavailable("P05A metered archive is unavailable") from exc
        _check(os.path.samestat(self._root_stat, current))

    def _sample(self, child: int | None = None) -> None:
        self._assert_root()
        usage = _archive_usage(
            self._root, concurrent=self._running or child is not None
        )
        self._storage.observe_archive(usage.retained, usage.temporary)
        self._retained, self._temporary, self._combined = self._storage.peaks
        rss = self._rss(self._pid)
        if child is not None:
            try:
                rss += self._rss(child)
            except ProcessLookupError:
                # A child which exited between wait4 and this read is
                # accounted for with the kernel high-water value below.
                pass
        self._peak_rss = max(self._peak_rss, rss)

    def _observed_rss(self) -> int:
        return max(
            self._peak_rss,
            _rss_peak(resource.getrusage(resource.RUSAGE_SELF)) + self._worker_rss,
        )

    def _check_observer(self, *, force: bool = False) -> str | None:
        from .p05a_bounded_timing import driver_observer_failure

        reason = driver_observer_failure(force=force)
        if reason is not None and self._observer_stop is None:
            self._observer_stop = reason[:512]
        return self._observer_stop

    def require_observer(self) -> None:
        """Check the live observer before spawning or publishing a worker frame."""
        reason = self._check_observer(force=True) or self._worker_stop
        if reason is not None:
            raise ObserverLost(reason)

    def _stop_reason(self) -> str | None:
        limits = self._limits
        rss = self._observed_rss() if self._worker_rss else self._peak_rss
        if rss > limits.rss_stop:
            return "rss"
        if (
            self._retained > limits.retained_bytes
            or self._temporary > limits.temporary_bytes
            or self._combined > limits.combined_bytes
        ):
            return "storage"
        return None

    def _cpu_parts(self) -> tuple[int, int]:
        parent = (time.process_time_ns() - self._parent_start + 999) // 1000
        children = max(
            sum(child["cpu_microseconds"] for child in self._children),
            math.ceil((_children_cpu() - self._children_start) * 1_000_000),
        )
        return parent, children

    def _measured_stop(self, live: float | None = None) -> str | None:
        if self._caps is None:
            return None
        # RUSAGE_CHILDREN contains the direct worker only after wait4, along
        # with any helpers reaped by the driver (e.g. source checks).
        parent, children = self._cpu_parts()
        accounted = sum(item["cpu_microseconds"] for item in self._children)
        return measured_stop(
            self._caps,
            worker=accounted / 1e6 if live is None else live,
            supervisor=(parent + children - accounted) / 1e6,
            elapsed=(time.monotonic_ns() - self._started) / 1e9,
        )

    @contextmanager
    def _claim(self) -> Iterator[None]:
        _check(self._exclusive.acquire(blocking=False))
        try:
            yield
        finally:
            self._exclusive.release()

    @contextmanager
    def _storage_operation(self) -> Iterator[None]:
        try:
            with self._storage.writer_operation():
                yield
        except StorageQuotaBusy as exc:
            raise MeterUnavailable(str(exc)) from exc

    def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str] | None = None,
        stdin: BinaryIO | None = None,
        stdout: BinaryIO | int | None = None,
        stderr: BinaryIO | int | None = None,
        wall_seconds: float | None = None,
    ) -> int:
        """Launch and reap a worker with temporary capture or discarded output."""
        with self._claim():
            return self._run(
                argv,
                cwd=cwd,
                env=env,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                wall_seconds=wall_seconds,
            )

    def _run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path,
        env: Mapping[str, str] | None = None,
        stdin: BinaryIO | None = None,
        stdout: BinaryIO | int | None = None,
        stderr: BinaryIO | int | None = None,
        wall_seconds: float | None = None,
    ) -> int:
        """Launch and reap a worker with temporary capture or discarded output."""
        self._active()
        _check(not self._running and self._status == "completed")
        if stdin is not None and not stat.S_ISFIFO(os.fstat(stdin.fileno()).st_mode):
            raise ValueError("Use an anonymous control pipe for metered worker input")
        if (
            any(
                isinstance(obj, int)
                and obj not in (subprocess.DEVNULL, subprocess.STDOUT)
                for obj in (stdout, stderr)
            )
            or stdout == subprocess.STDOUT
        ):
            raise ValueError("Use a temporary file for metered worker output")
        child_stdout, child_stderr = _output(stdout, 1), _output(stderr, 2)
        streams = _capture_fds(
            (child_stdout, stdout is None), (child_stderr, stderr is None)
        )
        limit = self._req.cpu_cap_microseconds
        if wall_seconds is None:
            wall_seconds = 2 * limit / 1_000_000 + 10
        _check(math.isfinite(wall_seconds) and wall_seconds > 0)
        with self._supervisor._transaction() as state:
            entry, slot = _attempt(state, self._req)
            _check(
                slot["active"] == self._req.binding_sha256
                and entry["started"]
                and entry["result"] is None
            )
        # Older contracts keep their conservative elapsed-time proxy. V6 and
        # Study A have separate worker, supervisor, termination and wall limits.
        start = time.monotonic_ns()
        legacy_soft = limit * 95 // 100
        clock = _WorkerClock()
        if self._caps is None:
            _check(sum(self._cpu_parts()) < legacy_soft)
        else:
            _check(not self._children and self._measured_stop() is None)
        with self._storage.capturing(streams):
            self._sample()
            _check(self._stop_reason() is None)
            environment = numerical_worker_environment(env)
            # No worker exists yet. An observer stop here can still be settled
            # with the actual parent charge and no synthetic child return code.
            self.require_observer()
            self._running = True
            try:
                proc = subprocess.Popen(
                    list(argv),
                    cwd=cwd,
                    env=environment,
                    stdin=stdin if stdin is not None else subprocess.DEVNULL,
                    stdout=child_stdout,
                    stderr=child_stderr,
                    start_new_session=True,
                )
                reason = None
                try:
                    while True:
                        waited, status, usage = os.wait4(proc.pid, os.WNOHANG)
                        if waited:
                            reaped_ns = time.monotonic_ns() - start
                            break
                        try:
                            self._sample(proc.pid)
                            elapsed = time.monotonic_ns() - start
                            reason = (
                                reason or self._check_observer() or self._stop_reason()
                            )
                            if reason is None:
                                if elapsed > wall_seconds * 1e9:
                                    reason = "wall"
                                elif self._caps is not None:
                                    reason = self._measured_stop(clock.sample(proc.pid))
                                elif (
                                    sum(self._cpu_parts()) + (elapsed + 999) // 1000
                                    >= legacy_soft
                                ):
                                    reason = "cpu_reserve"
                        except ProcessExiting:
                            # Darwin can set the kernel exit timestamp before
                            # wait4(WNOHANG) is ready. The task has exited. Reap
                            # this exact child without polling or signaling it.
                            waited, status, usage = os.wait4(proc.pid, 0)
                            _check(waited == proc.pid)
                            reaped_ns = time.monotonic_ns() - start
                            break
                        except (OSError, MeterUnavailable) as exc:
                            if self._caps is None:
                                raise
                            if isinstance(exc, OSError):
                                # Exit may race libproc. Only wait4 resolves
                                # a disappeared worker, never a bad counter.
                                waited, status, usage = os.wait4(proc.pid, os.WNOHANG)
                                if waited:
                                    reaped_ns = time.monotonic_ns() - start
                                    break
                            reason = f"worker_observation: {exc}"[:512]
                        if reason is not None:
                            if self._caps is not None:
                                self._worker_stop = reason
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            except PermissionError:
                                # Darwin can refuse a group signal after a fast
                                # worker exit. Only a real reap establishes that
                                # this was an exit race and preserves its usage.
                                waited, status, usage = os.wait4(proc.pid, os.WNOHANG)
                                if not waited:
                                    if self._caps is None:
                                        raise
                                    try:
                                        os.kill(proc.pid, signal.SIGKILL)
                                    except ProcessLookupError:
                                        pass
                                    waited, status, usage = os.wait4(proc.pid, 0)
                                    _check(waited == proc.pid)
                                reaped_ns = time.monotonic_ns() - start
                                break
                        time.sleep(0.01)
                except BaseException:
                    proc.kill()
                    proc.wait()
                    raise
                code = os.waitstatus_to_exitcode(status)
                proc.returncode = code
                if self._caps is not None:
                    self._worker_stop = reason or "worker_reaped"
                observer_stop = self._check_observer(force=True)
                reason = reason or observer_stop
                peak = _rss_peak(usage)
                self._worker_rss = max(self._worker_rss, peak)
                self._sample()
                reason = reason or self._stop_reason()
                if reason is None and reaped_ns > wall_seconds * 1e9:
                    reason = "wall"
                self._children.append(
                    {
                        "exit": code,
                        "pid": proc.pid,
                        "stop": reason,
                        "rss_bytes": peak,
                        "cpu_microseconds": math.ceil(_cpu(usage) * 1e6),
                        "wall_ns": reaped_ns,
                    }
                )
                if self._caps is not None:
                    child = self._children[-1]
                    child.update(
                        start_ticks=clock.birth, sampled_cpu_seconds=clock.seconds
                    )
                    reason = reason or self._measured_stop()
                    if code == 0 and child["cpu_microseconds"] <= 0:
                        reason = reason or "missing_worker_cpu"
                    child["stop"] = reason
                if reason is not None:
                    self._status = "censored"
                elif code < 0:
                    self._status = "interrupted"
                elif code > 0:
                    self._status = "failed"
                return code
            except BaseException:
                # No reliable wait/usage information. Never manufacture a receipt.
                self._done = True
                raise
            finally:
                self._running = False

    def finish(self, *, interrupted: bool = False) -> MeterReceipt:
        with self._claim(), self._storage_operation():
            receipt = self._finish(interrupted=interrupted)
            self._storage.finished = True
            return receipt

    def _finish(self, *, interrupted: bool) -> MeterReceipt:
        self._active()
        _check(not self._running)
        self._done = True
        request = self._req
        with self._supervisor._transaction(write=True) as state:
            entry, slot = _attempt(state, request)
            _check(
                slot["active"] == request.binding_sha256
                and entry["started"]
                and entry["result"] is None
            )
            custody = _custody(slot, request)
            self._sample()
            rss = self._observed_rss()
            observer_stop = self._check_observer(force=True)
            if (
                observer_stop is not None
                or self._stop_reason() is not None
                or rss > self._limits.rss_stop
            ):
                self._status = "censored"
            if interrupted and self._status == "completed":
                self._status = "interrupted"
            proofs = tuple(
                sorted(
                    (event["record"]["shard_id"], event["record"]["sha256"])
                    for event in custody
                    if event["kind"] == "revalidate"
                )
            )
            parent, children = self._cpu_parts()
            if (
                parent + children > request.cpu_cap_microseconds
                or self._measured_stop() is not None
            ):
                self._status = "censored"
            # Each canonical newline takes the place of a JSON array separator.
            # Reject the entire frame on overflow. Preserve its size, digest and
            # actual spending, without authenticating a partial science record.
            rejected: dict[str, Any] = {}
            if (
                self._event_bytes + len(_bytes(state)) + _authority_tail(state)[0]
                > _MAX_SIZE
            ):
                self._status = "censored"
                rejected = {
                    "stop": "authority_capacity",
                    "rejected_event_bytes": self._event_bytes,
                    "rejected_event_jsonl_sha256": self._event_digest.hexdigest(),
                }
            measurements = {
                **rejected,
                "request": entry["request"],
                "events": [] if rejected else self._events,
                "children": self._children,
                "parent_cpu_microseconds": parent,
                "children_cpu_microseconds": children,
                "sampled_tree_rss_bytes": self._peak_rss,
                "wall_ns": time.monotonic_ns() - self._started,
                "custody_sha256": _digest(custody),
                "status": self._status,
                "rss_bytes": rss,
                "retained_bytes": self._retained,
                "temporary_bytes": self._temporary,
                "combined_bytes": self._combined,
            }
            if observer_stop is not None:
                measurements["observer_stop"] = observer_stop
            receipt = MeterReceipt(
                request.attempt_id,
                request.binding_sha256,
                self._status,
                parent + children,
                self._retained,
                self._temporary,
                self._combined,
                rss,
                _digest(measurements),
                proofs if self._status == "completed" else (),
                len(custody),
                _digest(custody),
            )
            self._assert_root()
            entry["result"] = {"receipt": asdict(receipt), "measurements": measurements}
        return receipt
