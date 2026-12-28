"""Process-local coordination of an attempt's capture and archive storage."""

from __future__ import annotations

import os
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from weakref import WeakValueDictionary

from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    SPATIAL_STOP_BYTES,
)

Inode = tuple[int, int]
RSS_STOP = 1792 * 1024**2


def effective_rss_stop(recovery_rss_bytes: int, *, run_id: str | None = None) -> int:
    """Clamp the allowance to the exact scope's observed stop, even for readers."""
    if type(recovery_rss_bytes) is not int or recovery_rss_bytes <= 0:
        raise ValueError("Invalid P05A recovery RSS allowance")
    stop = SPATIAL_STOP_BYTES if run_id == SPATIAL_ID else RSS_STOP
    return min(stop, recovery_rss_bytes)


class StorageQuotaBusy(RuntimeError):
    """The registered meter and writer cannot mutate storage simultaneously."""


class AttemptStorage:
    """Track distinct capture inodes and observed simultaneous storage peaks."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._writer_lock = threading.RLock()
        self._capture: dict[Inode, tuple[int, int]] = {}
        self._live: Mapping[Inode, tuple[int, int]] = {}
        self._retained = self._temporary = self._combined = 0
        self.finished = False

    @contextmanager
    def writer_operation(self) -> Iterator[None]:
        if not self._writer_lock.acquire(blocking=False):
            raise StorageQuotaBusy(
                "P05A archive storage mutation is already in progress"
            )
        try:
            yield
        finally:
            self._writer_lock.release()

    @contextmanager
    def capturing(self, streams: Mapping[Inode, tuple[int, int]]) -> Iterator[None]:
        with self._lock:
            self._live = streams
        try:
            yield
        finally:
            with self._lock:
                self._live = {}

    def _capture_bytes(self) -> int:
        for inode, (fd, baseline) in self._live.items():
            size = os.fstat(fd).st_size
            original, peak = self._capture.get(inode, (baseline, 0))
            original = min(original, baseline)
            self._capture[inode] = original, max(peak, size - original)
        # Retain each peak through the attempt. A closed descriptor does not
        # prove that the file was reclaimed, and reopening adds no new file.
        return sum(peak for _, peak in self._capture.values())

    @property
    def capture_bytes(self) -> int:
        with self._lock:
            return self._capture_bytes()

    def observe_archive(self, retained: int, temporary: int) -> int:
        with self._lock:
            total_temporary = temporary + self._capture_bytes()
            self._retained = max(self._retained, retained)
            self._temporary = max(self._temporary, total_temporary)
            self._combined = max(self._combined, retained + total_temporary)
            return total_temporary

    @property
    def peaks(self) -> tuple[int, int, int]:
        with self._lock:
            return self._retained, self._temporary, self._combined


_registry: WeakValueDictionary[Inode, AttemptStorage] = WeakValueDictionary()
_registry_lock = threading.Lock()


def register_attempt_storage(inode: Inode, storage: AttemptStorage) -> None:
    with _registry_lock:
        prior = _registry.get(inode)
        if prior is not None and not prior.finished:
            raise StorageQuotaBusy("P05A archive already has an active storage meter")
        _registry[inode] = storage


def _lookup(inode: Inode) -> AttemptStorage | None:
    with _registry_lock:
        return _registry.get(inode)


@contextmanager
def writer_storage_operation(inode: Inode) -> Iterator[None]:
    storage = _lookup(inode)
    if storage is None:
        yield
    else:
        with storage.writer_operation():
            yield


def capture_temporary_bytes(inode: Inode) -> int:
    storage = _lookup(inode)
    if storage is None:
        return 0
    return storage.capture_bytes


def observe_writer_storage(inode: Inode, retained: int, temporary: int) -> int:
    storage = _lookup(inode)
    if storage is None:
        return temporary
    return storage.observe_archive(retained, temporary)
