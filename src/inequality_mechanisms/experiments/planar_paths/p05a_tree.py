"""Darwin process-tree sampling for the single P05A timing coordinator.

The observation is neither atomic nor an upper bound. A fork and exit entirely
between polls may escape sampling. A process reaped during traversal can be
absent from one reading before its CPU appears in the next parent's reading.
"""

from __future__ import annotations

import ctypes
import errno
import os
import sys
import time
from functools import lru_cache

_MAX_PROCESSES = 256


class _Usage(ctypes.Structure):
    # sys/resource.h, struct rusage_info_v1. CPU times are Mach absolute ticks.
    _fields_ = [
        ("uuid", ctypes.c_uint8 * 16),
        ("user", ctypes.c_uint64),
        ("system", ctypes.c_uint64),
        ("wakeups_pageins_wired", ctypes.c_uint64 * 4),
        ("rss", ctypes.c_uint64),
        ("footprint", ctypes.c_uint64),
        ("start", ctypes.c_uint64),
        ("exit", ctypes.c_uint64),
        ("child_user", ctypes.c_uint64),
        ("child_system", ctypes.c_uint64),
        ("child_wakeups_pageins_elapsed", ctypes.c_uint64 * 4),
    ]


class _DarwinTree:
    def __init__(self) -> None:
        if sys.platform != "darwin":
            raise OSError("P05A process-tree monitoring requires Darwin libproc")
        lib = ctypes.CDLL(None, use_errno=True)
        try:
            self._usage = lib.proc_pid_rusage
            self._children = lib.proc_listchildpids
            clock = lib.mach_timebase_info
        except AttributeError as exc:
            raise OSError("Missing process-tree observation API") from exc
        self._usage.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
        self._children.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
        clock.argtypes = [ctypes.c_void_p]
        scale = (ctypes.c_uint32 * 2)()
        if clock(ctypes.byref(scale)) or not all(scale):
            raise OSError("Cannot convert Darwin CPU ticks")
        self._seconds_per_tick = scale[0] / scale[1] / 1_000_000_000
        self._previous: dict[int, int] = {}

    def _read(self, pid: int) -> _Usage:
        data = _Usage()
        # macOS can return success with zero resident pages for a task
        # during exec. Require an actual reading of that same process.
        for delay in (0.0, 0.0005, 0.001, 0.002):
            if delay:
                time.sleep(delay)
            birth = data.start
            ctypes.set_errno(0)
            if self._usage(pid, 1, ctypes.byref(data)):
                number = ctypes.get_errno()
                raise OSError(number, "P05A process usage unavailable", str(pid))
            if not data.start or (birth and data.start != birth):
                raise OSError("P05A process identity lost during observation")
            if data.rss:
                return data
        raise OSError("P05A process lacks a positive RSS reading")

    def _child_pids(self, pid: int) -> list[int]:
        # libproc returns a PID count. A full buffer may be truncated.
        pids = (ctypes.c_int * _MAX_PROCESSES)()
        ctypes.set_errno(0)
        count = self._children(pid, pids, ctypes.sizeof(pids))
        number = ctypes.get_errno()
        if number or not 0 <= count < len(pids):
            raise OSError(number, "Cannot enumerate P05A children", str(pid))
        children = pids[:count]
        if any(child <= 0 for child in children) or len(set(children)) != count:
            raise OSError("Invalid P05A child list")
        return children

    def still_observed(self, pid: int) -> bool:
        birth = self._previous.get(pid)
        if birth is None:
            return False
        try:
            row = self._read(pid)
        except OSError:
            return False
        return bool(row.start == birth and not row.exit)

    def sample(self, root: int) -> dict[int, tuple[int, float]]:
        seen: dict[int, int] = {}
        rows: dict[int, tuple[int, float]] = {}
        # Read each parent before its live children to avoid charging already
        # reaped CPU twice. Walking ancestry also covers new sessions.
        pending = [root]
        # Keep reparented descendants only while the original PID identity
        # survives. Never follow a recycled PID solely on a previous sample.
        for remembered in (False, True):
            if remembered:
                pending.extend(self._previous.keys() - seen.keys())
            while pending:
                pid = pending.pop()
                if pid in seen:
                    continue
                try:
                    row = self._read(pid)
                    if remembered and pid in self._previous:
                        if row.start != self._previous[pid]:
                            continue
                    if len(seen) >= _MAX_PROCESSES:
                        raise OSError("P05A process-tree observation overflow")
                    seen[pid] = row.start
                    ticks = row.user + row.system + row.child_user + row.child_system
                    rows[pid] = (row.rss, ticks * self._seconds_per_tick)
                    pending.extend(self._child_pids(pid))
                except ProcessLookupError as exc:
                    if pid == root or exc.errno != errno.ESRCH:
                        raise
                    # Exited between enumeration and read. Its parent's
                    # cumulative reaped time will include the charge.
        self._previous = seen
        return rows


@lru_cache(maxsize=1)
def _observer(root: int) -> _DarwinTree:
    # A forked interpreter must not inherit its parent's tracked descendants.
    return _DarwinTree()


def tree_sample() -> dict[int, tuple[int, float]]:
    """Sample this coordinator and descendants, including distinct sessions.

    Values are RSS bytes and cumulative CPU seconds including reaped children.
    Sum within one snapshot only. Never add a previous PID charge to this sum.
    Call from one observer thread. Any OSError means monitoring is unavailable.
    """
    root = os.getpid()
    return _observer(root).sample(root)


def still_observed(pid: int) -> bool:
    """Require the same live process as the latest sample before signaling."""
    return _observer(os.getpid()).still_observed(pid)


class ProcessExiting(ProcessLookupError):
    """Libproc has recorded an exit timestamp, potentially before waitability."""


def process_cpu(pid: int) -> tuple[int, float]:
    """Return Mach birth ticks and direct CPU, excluding reaped children."""
    tree = _observer(os.getpid())
    row = tree._read(pid)
    if row.exit:
        raise ProcessExiting(errno.ESRCH, "Exited P05A process", str(pid))
    return int(row.start), float((row.user + row.system) * tree._seconds_per_tick)


def process_start(pid: int) -> int:
    """Bind observer checks to one process lifetime across PID reuse."""
    return process_cpu(pid)[0]


def observed_starts() -> dict[int, int]:
    """Return identities captured by the last complete tree traversal."""
    return _observer(os.getpid())._previous.copy()
