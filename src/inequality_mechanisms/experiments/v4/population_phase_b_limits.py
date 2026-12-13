"""Resource watchdogs for the single-worker V4.7 Phase B diagnostic."""

from __future__ import annotations

import ctypes
import errno
import json
import math
import os
import resource
import selectors
import signal
import stat
import sys
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, BinaryIO, cast

_EVENT_BYTES = 256 * 1024
_TERMINAL_JOURNAL_RESERVE = 8 * 1024
_POLL_SECONDS = 0.05
_SOFT_STOP_SECONDS = 1.0
_CPU_KERNEL_GRANULARITY_MARGIN = 3


class PhaseBBudgetError(RuntimeError):
    """A Phase B resource limit or its enforcement is unavailable."""


@dataclass(frozen=True, slots=True)
class PhaseBBudget:
    aggregate_cpu_seconds: int
    worker_cpu_seconds: int
    supervisor_cpu_seconds: int
    retained_bytes: int
    temporary_bytes: int
    combined_bytes: int
    peak_rss_bytes: int
    termination_margin_seconds: int = 30
    parent_retained_bytes: int = 4 * 1024 * 1024

    def __post_init__(self) -> None:
        if any(type(value) is not int or value <= 0 for value in asdict(self).values()):
            raise PhaseBBudgetError("diagnostic limits must be positive integers")
        if self.termination_margin_seconds < _CPU_KERNEL_GRANULARITY_MARGIN or (
            self.supervisor_cpu_seconds
            + self.worker_cpu_seconds
            + self.termination_margin_seconds
            > self.aggregate_cpu_seconds
        ):
            raise PhaseBBudgetError("diagnostic CPU limits leave no kernel margin")
        if (
            self.parent_retained_bytes <= _TERMINAL_JOURNAL_RESERVE * 2
            or self.parent_retained_bytes
            >= min(self.retained_bytes, self.combined_bytes)
        ):
            raise PhaseBBudgetError("diagnostic parent journal partition is invalid")


@dataclass(frozen=True, slots=True)
class _Usage:
    retained: int = 0
    temporary: int = 0

    @property
    def combined(self) -> int:
        return self.retained + self.temporary

    def add(self, path: Path, amount: int) -> _Usage:
        if _temporary_path(path):
            return _Usage(self.retained, self.temporary + amount)
        return _Usage(self.retained + amount, self.temporary)


def _temporary_path(path: Path) -> bool:
    return any(
        part in (".phase_pending", ".phase_runtime") or part.endswith(".partial")
        for part in path.parts
    )


def _archive_usage(
    root: Path, *, exclude: Path | None = None, concurrent: bool = False
) -> _Usage:
    retained = temporary = 0
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

    def scan(directory: Path, parent_fd: int | None = None) -> None:
        nonlocal retained, temporary
        try:
            fd = os.open(
                directory if parent_fd is None else directory.name,
                directory_flags,
                dir_fd=parent_fd,
            )
        except FileNotFoundError:
            # Only the supervisor samples while the worker removes task staging
            # directories. The archive root and worker checks must stay strict.
            if concurrent and parent_fd is not None:
                return
            raise
        try:
            with os.scandir(fd) as entries:
                for entry in entries:
                    path = directory / entry.name
                    try:
                        item = entry.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        if concurrent:
                            continue
                        raise
                    if stat.S_ISDIR(item.st_mode):
                        scan(path, fd)
                    elif not stat.S_ISREG(item.st_mode):
                        raise PhaseBBudgetError(
                            f"unsafe diagnostic archive member: {entry.name}"
                        )
                    elif path != exclude:
                        if _temporary_path(path.relative_to(root)):
                            temporary += item.st_size
                        else:
                            retained += item.st_size
        finally:
            os.close(fd)

    scan(root)
    return _Usage(retained, temporary)


class _HighWater:
    def __init__(self) -> None:
        self.retained = self.temporary = self.combined = 0

    def add(self, usage: _Usage) -> None:
        self.retained = max(self.retained, usage.retained)
        self.temporary = max(self.temporary, usage.temporary)
        self.combined = max(self.combined, usage.combined)

    def to_dict(self) -> dict[str, int]:
        return {
            "peak_retained_bytes": self.retained,
            "peak_temporary_bytes": self.temporary,
            "peak_combined_bytes": self.combined,
        }


@dataclass(slots=True)
class _StorageBudget:
    root: Path
    journal: Path
    limits: PhaseBBudget
    peak: _HighWater
    guard_cpu_seconds: float = 0.0

    def location(self, path: Path) -> Path:
        if not path.is_absolute():
            path = path.absolute()
        if path.resolve() != path or path == self.journal:
            raise PhaseBBudgetError("unsafe path in diagnostic output")
        try:
            return path.relative_to(self.root)
        except ValueError as exc:
            raise PhaseBBudgetError(
                "diagnostic write outside its archive root"
            ) from exc

    def _check(self, usage: _Usage) -> None:
        if (
            usage.retained
            > self.limits.retained_bytes - self.limits.parent_retained_bytes
        ):
            raise PhaseBBudgetError("retained archive byte limit")
        if usage.temporary > self.limits.temporary_bytes:
            raise PhaseBBudgetError("temporary archive byte limit")
        if (
            usage.combined
            > self.limits.combined_bytes - self.limits.parent_retained_bytes
        ):
            raise PhaseBBudgetError("combined archive byte limit")
        self.peak.add(usage)

    def extend(self, path: Path, logical_end: int) -> None:
        start = time.process_time()
        try:
            name = self.location(path)
            before = _archive_usage(self.root, exclude=self.journal)
            before_size = path.stat().st_size
            self._check(before.add(name, max(0, logical_end - before_size)))
        finally:
            self.guard_cpu_seconds += time.process_time() - start

    def publish(self, origin: Path, target: Path, *, replace: bool) -> None:
        start = time.process_time()
        try:
            origin_name = self.location(origin)
            target_name = self.location(target)
            before = _archive_usage(self.root, exclude=self.journal)
            size = origin.stat().st_size
            if replace:
                before = before.add(origin_name, -size)
                if target.exists():
                    before = before.add(target_name, -target.stat().st_size)
            self._check(before.add(target_name, size))
        finally:
            self.guard_cpu_seconds += time.process_time() - start


_STORAGE: ContextVar[_StorageBudget | None] = ContextVar(
    "phase_b_storage", default=None
)
_WRITE_PERMISSION: ContextVar[bool] = ContextVar(
    "phase_b_write_permission", default=False
)


def _audit_archive_write(event: str, args: tuple[Any, ...]) -> None:
    budget = _STORAGE.get()
    if budget is None:
        return
    if event == "open":
        flags = args[2]
        writing = flags & (
            os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_TRUNC | os.O_CREAT
        )
        if writing and not _WRITE_PERMISSION.get():
            raise PhaseBBudgetError("unmetered file open in diagnostic worker")
    elif event in ("os.link", "os.rename", "os.truncate", "os.symlink"):
        if not _WRITE_PERMISSION.get():
            raise PhaseBBudgetError(
                "unmetered archive publication in diagnostic worker"
            )
    elif event in ("os.remove", "os.rmdir", "os.mkdir"):
        budget.location(Path(os.fsdecode(args[0])))


class _GuardedFile:
    def __init__(self, stream: BinaryIO, path: Path, budget: _StorageBudget) -> None:
        self.stream = stream
        self.path = path
        self.budget = budget

    def write(self, payload: bytes) -> int:
        self.budget.extend(self.path, self.stream.tell() + len(payload))
        return self.stream.write(payload)

    def writelines(self, lines: Any) -> None:
        for line in lines:
            self.write(line)

    def truncate(self, size: int | None = None) -> int:
        raise PhaseBBudgetError("unmetered file truncation in diagnostic worker")

    def __getattr__(self, name: str) -> Any:
        return getattr(self.stream, name)


@contextmanager
def open_phase_archive_file(path: Path) -> Iterator[BinaryIO]:
    """Open a new file at a native production writer's exclusive-write boundary."""
    budget = _STORAGE.get()
    if budget is None:
        with path.open("xb") as stream:
            yield stream
        return
    budget.location(path)
    permission = _WRITE_PERMISSION.set(True)
    try:
        stream = path.open("xb")
    finally:
        _WRITE_PERMISSION.reset(permission)
    with stream:
        yield cast(BinaryIO, _GuardedFile(stream, path, budget))


def publish_phase_archive_file(
    origin: Path, target: Path, *, replace: bool = False
) -> None:
    """Check the logical namespace's projected size before atomic publication."""
    budget = _STORAGE.get()
    if budget is not None:
        budget.publish(origin, target, replace=replace)
    permission = _WRITE_PERMISSION.set(True)
    try:
        if replace:
            os.replace(origin, target)
        else:
            os.link(origin, target)
    finally:
        _WRITE_PERMISSION.reset(permission)


class _DarwinTaskInfo(ctypes.Structure):
    # struct proc_taskinfo in Darwin's sys/proc_info.h.
    _fields_ = [
        ("virtual_size", ctypes.c_uint64),
        ("resident_size", ctypes.c_uint64),
        ("cpu_times", ctypes.c_uint64 * 4),
        ("other", ctypes.c_int32 * 12),
    ]


def _rss_monitor() -> Callable[[int], int]:
    if sys.platform == "darwin":
        proc_pidinfo = ctypes.CDLL(None, use_errno=True).proc_pidinfo
        proc_pidinfo.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint64,
            ctypes.c_void_p,
            ctypes.c_int,
        ]
        proc_pidinfo.restype = ctypes.c_int

        def darwin(pid: int) -> int:
            result = _DarwinTaskInfo()
            size = ctypes.sizeof(result)
            ctypes.set_errno(0)
            if proc_pidinfo(pid, 4, 0, ctypes.byref(result), size) != size:
                number = ctypes.get_errno()
                if number in (0, errno.ESRCH):
                    raise ProcessLookupError(pid)
                raise OSError(number, os.strerror(number))
            return int(result.resident_size)

        return darwin
    if sys.platform.startswith("linux"):
        page_size = os.sysconf("SC_PAGE_SIZE")

        def linux(pid: int) -> int:
            try:
                return page_size * int(
                    Path(f"/proc/{pid}/statm").read_text().split()[1]
                )
            except FileNotFoundError as exc:
                raise ProcessLookupError(pid) from exc

        return linux
    raise PhaseBBudgetError("unsupported host RSS watchdog")


def _cpu(usage: Any) -> float:
    return float(usage.ru_utime + usage.ru_stime)


def _rss_peak(usage: Any) -> int:
    return int(usage.ru_maxrss) * (1 if sys.platform == "darwin" else 1024)


def _supervisor_stop_at(limits: PhaseBBudget) -> float:
    # Preserve CPU for stopping the worker, joining it, and settling the journal.
    return limits.supervisor_cpu_seconds - min(8.0, limits.supervisor_cpu_seconds / 4)


def validate_phase_b_supervision(
    limits: PhaseBBudget, *, prelaunch_cpu_seconds: float = 0.0
) -> None:
    """Fail before package initialization when the host watchdog is unavailable."""
    if (
        not all(hasattr(os, name) for name in ("fork", "wait4", "geteuid"))
        or os.geteuid() == 0
    ):
        raise PhaseBBudgetError("diagnostic requires an unprivileged fork/wait4 host")
    if not math.isfinite(prelaunch_cpu_seconds) or prelaunch_cpu_seconds < 0:
        raise PhaseBBudgetError("invalid external startup CPU charge")
    prior_children = _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))
    if (
        prelaunch_cpu_seconds
        + prior_children
        + limits.worker_cpu_seconds
        + limits.supervisor_cpu_seconds
        + limits.termination_margin_seconds
        > limits.aggregate_cpu_seconds
    ):
        raise PhaseBBudgetError("startup CPU leaves insufficient diagnostic headroom")
    if _cpu(resource.getrusage(resource.RUSAGE_SELF)) >= _supervisor_stop_at(limits):
        raise PhaseBBudgetError(
            "supervisor startup exhausted its CPU settlement margin"
        )
    _, cpu_hard = resource.getrlimit(resource.RLIMIT_CPU)
    needed = max(limits.worker_cpu_seconds, limits.supervisor_cpu_seconds)
    if cpu_hard != resource.RLIM_INFINITY and cpu_hard < needed:
        raise PhaseBBudgetError(
            "inherited CPU limit is below the diagnostic partitions"
        )
    try:
        rss = _rss_monitor()(os.getpid())
    except (OSError, AttributeError, ValueError, IndexError) as exc:
        raise PhaseBBudgetError("current-process RSS watchdog is unavailable") from exc
    if not 0 < rss < limits.peak_rss_bytes:
        raise PhaseBBudgetError("supervisor cannot fit the diagnostic RSS ceiling")


def _event_bytes(event: Mapping[str, Any]) -> bytes:
    return (json.dumps(event, separators=(",", ":"), allow_nan=False) + "\n").encode()


class _Journal:
    def __init__(self, stream: BinaryIO, limit: int) -> None:
        self.stream = stream
        self.limit = limit
        self.size = 0

    def publish(self, event: Mapping[str, Any], *, terminal: bool = False) -> None:
        encoded = _event_bytes(event)
        ceiling = self.limit if terminal else self.limit - _TERMINAL_JOURNAL_RESERVE
        if self.size + len(encoded) > ceiling:
            raise PhaseBBudgetError("supervisor journal byte limit")
        self.stream.write(encoded)
        self.stream.flush()
        os.fsync(self.stream.fileno())
        self.size += len(encoded)


_Worker = Callable[
    [Callable[[dict[str, Any]], None], Callable[[], bool]],
    Mapping[str, Any] | None,
]


def _run_child(
    worker: _Worker,
    write_fd: int,
    root: Path,
    journal: Path,
    limits: PhaseBBudget,
) -> None:
    storage = _StorageBudget(root, journal, limits, _HighWater())
    token = _STORAGE.set(storage)
    stopped = False
    status = 1

    def emit(event: dict[str, Any]) -> None:
        encoded = _event_bytes(event)
        if len(encoded) > _EVENT_BYTES:
            raise PhaseBBudgetError("diagnostic worker event exceeds its limit")
        remaining = memoryview(encoded)
        while remaining:
            remaining = remaining[os.write(write_fd, remaining) :]

    def handle_stop(_number: int, _frame: Any) -> None:
        nonlocal stopped
        stopped = True
        raise KeyboardInterrupt("diagnostic supervisor requested stop")

    try:
        signal.signal(signal.SIGTERM, handle_stop)
        resource.setrlimit(
            resource.RLIMIT_CPU, (limits.worker_cpu_seconds, limits.worker_cpu_seconds)
        )
        resource.setrlimit(resource.RLIMIT_NPROC, (0, 0))
        sys.addaudithook(_audit_archive_write)
        storage._check(_archive_usage(root, exclude=journal))
        emit(
            {
                "event": "native_worker_limits_enabled",
                "worker_cpu_seconds": time.process_time(),
            }
        )
        result = worker(emit, lambda: stopped)
        if result is not None:
            emit({"event": "worker_result", "result": result})
        status = 0
    except KeyboardInterrupt:
        emit({"event": "worker_interrupted", "worker_cpu_seconds": time.process_time()})
        status = 130
    except Exception as exc:
        emit(
            {
                "event": "worker_error",
                "reason": f"{type(exc).__name__}: {exc}"[:1000],
                "budget_error": isinstance(exc, PhaseBBudgetError),
                "worker_cpu_seconds": time.process_time(),
            }
        )
    finally:
        emit(
            {
                "event": "worker_storage_high_water",
                "storage_guard_cpu_seconds": storage.guard_cpu_seconds,
                **storage.peak.to_dict(),
            }
        )
        _STORAGE.reset(token)
        os.close(write_fd)
        os._exit(status)


class _Progress:
    def __init__(self) -> None:
        self.cells: dict[str, dict[str, Any]] = {}
        self.stages: dict[Any, dict[str, Any]] = {}
        self.limit_error: str | None = None
        self.storage_report: dict[str, Any] | None = None
        self.worker_started = False
        self.worker_result: Mapping[str, Any] | None = None

    def observe(self, event: dict[str, Any]) -> None:
        kind = event.get("event")
        cell = event.get("cell_id")
        key = event.get("stage_id", (event.get("stage"), cell))
        if kind == "cell_started" and isinstance(cell, str):
            self.cells[cell] = event
        elif kind == "cell_complete" and isinstance(cell, str):
            self.cells.pop(cell, None)
        elif kind == "stage_started":
            self.stages[key] = event
        elif kind in ("stage_completed", "stage_interrupted"):
            self.stages.pop(key, None)
        elif kind == "worker_error" and event.get("budget_error"):
            self.limit_error = str(event.get("reason"))
        elif kind == "worker_storage_high_water":
            self.storage_report = event
        elif kind == "native_worker_limits_enabled":
            self.worker_started = True
        elif kind == "worker_result" and isinstance(event.get("result"), Mapping):
            self.worker_result = event["result"]

    def censored(self, worker_cpu: float, reason: str) -> Iterator[dict[str, Any]]:
        for scope, active in (("cell", self.cells), ("stage", self.stages)):
            for event in active.values():
                cpu = event.get("worker_cpu_seconds")
                boundary = float(cpu) if isinstance(cpu, (int, float)) else None
                yield {
                    "event": "censored",
                    "scope": scope,
                    "cell_id": event.get("cell_id"),
                    "stage": event.get("stage"),
                    "stage_id": event.get("stage_id"),
                    "reason": reason,
                    "worker_cpu_at_start_seconds": boundary,
                    "completion_cpu_lower_bound": max(0.0, worker_cpu - boundary)
                    if boundary is not None
                    else None,
                }


def _collect_worker(
    pid: int,
    read_fd: int,
    root: Path,
    journal: _Journal,
    limits: PhaseBBudget,
    progress: _Progress,
    peak: _HighWater,
) -> tuple[int, Any, str | None]:
    rss = _rss_monitor()
    buffer = bytearray()
    read_open = True
    reason = None
    signalled_at = None
    receipt: tuple[int, Any] | None = None
    subscription = selectors.DefaultSelector()
    subscription.register(read_fd, selectors.EVENT_READ)
    # Leave substantial room for allocations between measurements. wait4
    # high-water remains authoritative; the poll is not a kernel RSS cap.
    rss_stop_at = limits.peak_rss_bytes * 7 // 8
    supervisor_stop_at = _supervisor_stop_at(limits)

    def request_stop(_number: int, _frame: Any) -> None:
        nonlocal reason
        if reason is None:
            reason = "supervisor interrupted"

    previous_handlers = {
        signum: signal.signal(signum, request_stop)
        for signum in (signal.SIGINT, signal.SIGTERM)
    }
    try:
        while receipt is None or read_open:
            if receipt is None:
                waited, status, usage = os.wait4(pid, os.WNOHANG)
                if waited:
                    receipt = status, usage
            if reason is None and receipt is None:
                if _cpu(resource.getrusage(resource.RUSAGE_SELF)) >= supervisor_stop_at:
                    reason = "supervisor CPU settlement margin"
            if reason is None:
                if receipt is None:
                    try:
                        if rss(pid) + rss(os.getpid()) > rss_stop_at:
                            reason = "aggregate RSS watchdog threshold"
                    except ProcessLookupError:
                        pass
                    except (OSError, ValueError, IndexError):
                        reason = "unavailable RSS watchdog sampling"
                try:
                    current = _archive_usage(root, concurrent=True)
                    peak.add(current)
                    if (
                        current.retained > limits.retained_bytes
                        or current.temporary > limits.temporary_bytes
                        or current.combined > limits.combined_bytes
                    ):
                        reason = "observed archive storage cap breach"
                except (OSError, PhaseBBudgetError):
                    reason = "unavailable archive watchdog sampling"
            if reason is not None and receipt is None:
                now = time.monotonic()
                try:
                    if signalled_at is None:
                        os.kill(pid, signal.SIGTERM)
                        signalled_at = now
                    elif now - signalled_at >= _SOFT_STOP_SECONDS:
                        os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

            if not read_open:
                if receipt is None:
                    time.sleep(_POLL_SECONDS)
                continue

            if not subscription.select(_POLL_SECONDS):
                continue
            chunk = os.read(read_fd, 64 * 1024)
            if not chunk:
                read_open = False
                subscription.unregister(read_fd)
                if buffer:
                    reason = reason or "incomplete diagnostic worker event"
                continue
            buffer.extend(chunk)
            if b"\n" not in buffer and len(buffer) > _EVENT_BYTES:
                buffer.clear()
                reason = reason or "oversized diagnostic worker event"
            while (end := buffer.find(b"\n")) >= 0:
                raw = bytes(buffer[:end])
                del buffer[: end + 1]
                try:
                    if len(raw) > _EVENT_BYTES:
                        raise PhaseBBudgetError("oversized diagnostic worker event")
                    event = json.loads(raw)
                    if not isinstance(event, dict):
                        raise PhaseBBudgetError("invalid diagnostic worker event")
                    journal.publish(event)
                    progress.observe(event)
                except (ValueError, PhaseBBudgetError, OSError) as exc:
                    reason = reason or f"worker journal: {exc}"
        assert receipt is not None
        return receipt[0], receipt[1], reason
    finally:
        for signum, handler in previous_handlers.items():
            signal.signal(signum, handler)
        subscription.close()
        os.close(read_fd)
        if receipt is None:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)


def run_budgeted(
    worker: _Worker,
    *,
    journal: Path,
    archive_root: Path,
    limits: PhaseBBudget,
    prelaunch_cpu_seconds: float = 0.0,
) -> dict[str, Any]:
    """Run one forked worker and retain its durable diagnostic settlement.

    The caller uses a dedicated supervisor process. The external prelaunch
    charge covers resource work outside that process and its collected children.
    """
    validate_phase_b_supervision(limits, prelaunch_cpu_seconds=prelaunch_cpu_seconds)
    if archive_root.is_symlink() or not archive_root.is_dir():
        raise PhaseBBudgetError(
            "diagnostic requires a prepared registered archive root"
        )
    root = archive_root.resolve()
    if journal.parent.resolve() != root or journal.is_symlink():
        raise PhaseBBudgetError("supervisor journal must be a fresh root member")
    log_path = root / journal.name
    initial = _archive_usage(root)
    _StorageBudget(root, log_path, limits, _HighWater())._check(initial)
    # The journal partition also reserves room for the caller's post-worker
    # settlement material inside the registered package.
    journal_limit = limits.parent_retained_bytes - _TERMINAL_JOURNAL_RESERVE
    startup_children = _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))
    started = time.monotonic()
    peak = _HighWater()
    peak.add(initial)
    progress = _Progress()

    with log_path.open("xb") as stream:
        log = _Journal(stream, journal_limit)
        log.publish(
            {
                "event": "profile_started",
                "limits": asdict(limits),
                "prelaunch_cpu_seconds": prelaunch_cpu_seconds,
                "startup_child_cpu_seconds": startup_children,
                "rss_enforcement": "margin_watchdog_verified_against_wait4_high_water",
                "storage_enforcement": "prewrite_logical_bytes_and_publication",
            }
        )
        read_fd, write_fd = os.pipe()
        launch_read, launch_write = os.pipe()
        pid = os.fork()
        if pid == 0:
            os.close(read_fd)
            os.close(launch_write)
            stream.close()
            permit = os.read(launch_read, 1)
            os.close(launch_read)
            if permit == b"1":
                _run_child(worker, write_fd, root, log_path, limits)
            os._exit(1)
        os.close(write_fd)
        os.close(launch_read)
        try:
            # The worker waits until the supervisor has installed its hard cap.
            # Set the parent's limit after fork so the worker can raise its
            # inherited startup soft limit to its separate partition.
            resource.setrlimit(
                resource.RLIMIT_CPU,
                (limits.supervisor_cpu_seconds, limits.supervisor_cpu_seconds),
            )
            os.write(launch_write, b"1")
        except BaseException:
            os.close(read_fd)
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            raise
        finally:
            os.close(launch_write)
        status, usage, reason = _collect_worker(
            pid, read_fd, root, log, limits, progress, peak
        )
        worker_cpu = _cpu(usage)
        supervisor = resource.getrusage(resource.RUSAGE_SELF)
        supervisor_cpu = _cpu(supervisor)
        worker_peak = _rss_peak(usage)
        supervisor_peak = _rss_peak(supervisor)
        rss_upper = worker_peak + supervisor_peak
        total_cpu = (
            prelaunch_cpu_seconds + startup_children + supervisor_cpu + worker_cpu
        )
        exit_code = os.waitstatus_to_exitcode(status)
        reason = reason or progress.limit_error
        cpu_stop = exit_code == -signal.SIGXCPU or (
            exit_code == -signal.SIGKILL and worker_cpu >= limits.worker_cpu_seconds - 1
        )
        if cpu_stop and reason is None:
            reason = "worker kernel CPU limit"
        breached = (
            total_cpu > limits.aggregate_cpu_seconds
            or rss_upper > limits.peak_rss_bytes
            or reason == "observed archive storage cap breach"
        )
        if breached:
            outcome = "limit_breach"
            reason = reason or "authoritative resource high water exceeds the cap"
        elif cpu_stop or reason or exit_code == 130:
            outcome = "censored"
            reason = reason or "execution interruption"
        elif exit_code or not progress.worker_started:
            outcome = "failed"
            reason = "worker exited before completing the diagnostic"
        elif (
            progress.cells
            or progress.stages
            or (
                progress.worker_result
                and progress.worker_result.get("status") == "incomplete"
            )
        ):
            outcome = "censored"
            reason = "worker returned an incomplete diagnostic"
        else:
            outcome = "completed"
        for mark in progress.censored(
            worker_cpu, reason or "open event after worker exit"
        ):
            log.publish(mark, terminal=True)

        storage_data = peak.to_dict()
        report = progress.storage_report
        if report is not None:
            for key in ("peak_retained_bytes", "peak_combined_bytes"):
                storage_data[key] = max(storage_data[key], int(report[key]) + log.size)
            key = "peak_temporary_bytes"
            storage_data[key] = max(storage_data[key], int(report[key]))
        result = {
            "event": "profile_settled",
            "status": outcome,
            "reason": reason,
            "worker_exit_code": exit_code,
            "prelaunch_cpu_seconds": prelaunch_cpu_seconds,
            "startup_child_cpu_seconds": startup_children,
            "supervisor_cpu_seconds": supervisor_cpu,
            "worker_cpu_seconds": worker_cpu,
            "total_cpu_seconds": total_cpu,
            "terminal_cpu_upper_bound_seconds": (
                prelaunch_cpu_seconds
                + startup_children
                + limits.supervisor_cpu_seconds
                + limits.worker_cpu_seconds
                + limits.termination_margin_seconds
            ),
            "elapsed_wall_seconds": time.monotonic() - started,
            "worker_peak_rss_bytes": worker_peak,
            "supervisor_peak_rss_bytes": supervisor_peak,
            "aggregate_rss_upper_bound_bytes": rss_upper,
            **storage_data,
            "storage_highwater_basis": (
                "native_prewrite_and_samples_before_final_journal"
                if report is not None
                else "samples_after_interrupted_worker_lower_bound"
            ),
            "storage_guard_cpu_seconds": report.get("storage_guard_cpu_seconds")
            if report is not None
            else None,
        }
        log.publish(result, terminal=True)
    return result
