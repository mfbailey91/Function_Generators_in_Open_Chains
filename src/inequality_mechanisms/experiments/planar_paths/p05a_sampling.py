"""V6 sampling cadence, checked liveness and bounded, asynchronous reporting."""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V6_CUMULATIVE_GAP_MS,
    V6_MAX_GAP_MS,
    V6_POLL_MS,
    V6_WARNING_GAP_MS,
)
from inequality_mechanisms.experiments.planar_paths.p05a_tree import process_start

POLL = V6_POLL_MS / 1000
WARNING = V6_WARNING_GAP_MS / 1000
HARD = V6_MAX_GAP_MS / 1000
CUMULATIVE = V6_CUMULATIVE_GAP_MS / 1000

Json = dict[str, Any]
IDENTITY = (
    "run_id",
    "pid",
    "driver_pid",
    "source_revision",
    "role",
    "start",
    "repo",
    "root",
    "observer_birth",
    "driver_birth",
)


def _finite(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def cadence() -> Json:
    return dict(
        max_monotonic_gap_seconds=0.0,
        max_civil_gap_seconds=0.0,
        max_sampling_seconds=0.0,
        max_wakeup_lag_seconds=0.0,
        flagged_intervals=[],
        flagged_count=0,
        flagged_seconds=0.0,
        degraded_sampling=False,
        sequence=0,
    )


def record_interval(
    row: Json, mono: float, civil: float, sampling: float, wakeup: float
) -> None:
    """Only the sampler accounts for an interval, exactly once, in full."""
    if not all(map(_finite, (mono, civil, sampling, wakeup))):
        raise RunAdmissionError("Invalid sampling clock")
    row["sequence"] += 1
    gap = max(mono, civil)
    for field, value in (
        ("max_gap_seconds", gap),
        ("max_monotonic_gap_seconds", mono),
        ("max_civil_gap_seconds", civil),
        ("max_sampling_seconds", sampling),
        ("max_wakeup_lag_seconds", wakeup),
    ):
        row[field] = max(row[field], value)
    if gap > WARNING:
        row["flagged_intervals"].append(
            dict(sequence=row["sequence"], monotonic_seconds=mono, civil_seconds=civil)
        )
        row["flagged_count"] += 1
        row["flagged_seconds"] += gap
        row["degraded_sampling"] = True


def valid_cadence(row: Mapping[str, Any]) -> bool:
    """Reconcile both clocks, every recorded warning, and the latched limits."""
    fields = (
        "max_gap_seconds",
        "max_monotonic_gap_seconds",
        "max_civil_gap_seconds",
        "max_sampling_seconds",
        "max_wakeup_lag_seconds",
        "max_reporting_seconds",
        "flagged_seconds",
    )
    if (
        not all(_finite(row.get(key)) for key in fields)
        or type(row.get("sequence")) is not int
        or row["sequence"] != row["samples"]
        or type(row.get("reports")) is not int
        or not 0 < row["reports"] <= row["samples"]
        or not isinstance(row.get("flagged_intervals"), list)
    ):
        return False
    previous = 0
    gaps = []
    for interval in row["flagged_intervals"]:
        seq = interval["sequence"]
        mono, civil = interval["monotonic_seconds"], interval["civil_seconds"]
        if (
            type(seq) is not int
            or not previous < seq <= row["sequence"]
            or not _finite(mono)
            or not _finite(civil)
            or mono > row["max_monotonic_gap_seconds"]
            or civil > row["max_civil_gap_seconds"]
            or not WARNING < max(mono, civil) <= HARD
        ):
            return False
        previous = seq
        gaps.append(max(mono, civil))
    return bool(
        type(row.get("flagged_count")) is int
        and row["flagged_count"] == len(gaps)
        and row["flagged_seconds"] == sum(gaps) <= CUMULATIVE
        and row["degraded_sampling"] is bool(gaps)
        and row["max_gap_seconds"]
        == max(row["max_monotonic_gap_seconds"], row["max_civil_gap_seconds"])
        and (
            max(gaps) == row["max_gap_seconds"]
            if gaps
            else row["max_gap_seconds"] <= WARNING
        )
    )


def checked_heartbeat(
    path: Path,
    run: str,
    expected: Mapping[str, Any] | None,
    *,
    in_driver: bool,
    fresh: bool,
    read: Callable[[Path], Json],
) -> Json:
    """Read one sampled identity. Only commit gates wait through recoverable jitter."""
    started = time.monotonic()
    prior = expected
    while True:
        row = read(path.parent / "liveness.json")
        pid, driver = row.get("pid"), row.get("driver_pid")
        if (
            row.get("state") != "running"
            or row.get("run_id") != run
            or type(pid) is not int
            or type(driver) is not int
            or min(pid, driver) <= 0
            or driver != (os.getpid() if in_driver else os.getppid())
            or (in_driver and pid != os.getppid())
            or not all(key in row for key in IDENTITY)
            or (prior is not None and any(row[k] != prior[k] for k in IDENTITY))
            or row["observer_birth"] != process_start(pid)
            or row["driver_birth"] != process_start(driver)
        ):
            raise RunAdmissionError("P05A observer lost or identity changed")
        mono, civil, seq = row.get("monotonic"), row.get("civil"), row.get("sequence")
        if (
            mono is None
            or civil is None
            or not _finite(mono)
            or not _finite(civil)
            or type(seq) is not int
            or seq <= 0
            or type(row.get("recovered")) is not bool
            or not _finite(row.get("flagged_seconds"))
            or row["flagged_seconds"] > CUMULATIVE
        ):
            raise RunAdmissionError("Malformed P05A heartbeat")
        if prior is not None and "sequence" in prior:
            if (
                seq < prior["sequence"]
                or mono < prior["monotonic"]
                or civil < prior["civil"]
                or row["flagged_seconds"] < prior["flagged_seconds"]
                or (seq == prior["sequence"] and row != prior)
                or (seq > prior["sequence"] and mono == prior["monotonic"])
            ):
                raise RunAdmissionError("Regressing P05A heartbeat")
        now = time.monotonic()
        wall = time.time()
        if mono > now or civil > wall or max(now - mono, wall - civil) > HARD:
            raise RunAdmissionError("Expired or future P05A heartbeat")
        if not fresh or (row["recovered"] and max(now - mono, wall - civil) <= WARNING):
            return row
        if now - started >= HARD:
            raise RunAdmissionError("No fresh storage-checked P05A sample")
        prior = row
        time.sleep(0.02)


class Reporter:
    """One consumer and at most one queued snapshot. Drain before settlement."""

    def __init__(self, publish: Callable[[Json], None]):
        self._publish = publish
        self._ready = threading.Condition()
        self._latest: Json | None = None
        self._closing = False
        self._error: Exception | None = None
        self.reports = 0
        self.maximum = 0.0
        self.checked_sequence = 0
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, row: Json) -> None:
        with self._ready:
            if self._closing:
                raise RuntimeError("Reporter already closed")
            self._latest = dict(row, flagged_intervals=list(row["flagged_intervals"]))
            self._ready.notify()

    def require_healthy(self) -> None:
        if self._error is not None:
            raise self._error

    def _run(self) -> None:
        try:
            while True:
                with self._ready:
                    self._ready.wait_for(
                        lambda: self._closing or self._latest is not None
                    )
                    snapshot, self._latest = self._latest, None
                    if snapshot is None:
                        return
                before = time.monotonic()
                self._publish(snapshot)
                self.maximum = max(self.maximum, time.monotonic() - before)
                self.reports += 1
                self.checked_sequence = snapshot["sequence"]
        except Exception as exc:
            self._error = exc

    def close(self, row: Json, check: Callable[[], None] | None = None) -> None:
        with self._ready:
            self._closing = True
            self._ready.notify()
        deadline = time.monotonic() + HARD
        while self._thread.is_alive():
            self._thread.join(POLL)
            if check is not None:
                check()
            if self._thread.is_alive() and time.monotonic() >= deadline:
                raise TimeoutError("Unresponsive monitor reporter")
        row.update(reports=self.reports, max_reporting_seconds=self.maximum)
        self.require_healthy()
