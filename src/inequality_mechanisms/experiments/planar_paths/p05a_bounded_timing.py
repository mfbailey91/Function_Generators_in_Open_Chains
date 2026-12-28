"""One supervised P05A diagnostic attempt, with sampled process-tree accounting.

The outside process never does numerical work. Each of its three children
operates the admitted execution API in a fresh interpreter. Each in turn
spawns a single isolated numerical worker. Only the outer process advances
the authenticated phase roster. A second invocation cannot reset the job.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import resource
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator, Mapping
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    MONITORED_IDS,
    SPATIAL_MODE,
    TIMING_ID,
    _approved_budget,
    budget,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    SUCCESSOR_ID as SUCCESSOR_ID,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    V3_ID as V3_ID,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    V4_ID as V4_ID,
)
from inequality_mechanisms.audits.planar_p05a import P05A_SOFTWARE_QUALIFICATION_ID
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_CEILING_BYTES,
    SPATIAL_ID,
    SPATIAL_STOP_BYTES,
    V5_ID,
    V6_ID,
    V6_WALL_RESERVE_SECONDS,
    monitored_timing_caps,
    v6_sampling_policy,
)
from inequality_mechanisms.experiments.planar_paths.p05a_tree import (
    process_start,
    tree_sample,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import _cpu

from . import p05a_sampling as sampling
from .p05a_tree import observed_starts, still_observed

_ACTIVE = (SPATIAL_ID, P05A_SOFTWARE_QUALIFICATION_ID)
_SAMPLED = (V6_ID, *_ACTIVE)

_ROLES = ("generation", "independent_replay", "verify")
_WALL_TERMINATION_RESERVE = V6_WALL_RESERVE_SECONDS
_KEY = "bounded_timing_v1"
_PROGRESS: tuple[Path, dict[str, Any]] | None = None
_CURRENT: tuple[DurableSupervisor, str, str] | None = None
_CHILD = (
    "import sys;sys.path[:0]=sys.argv[1:3];"
    "from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing "
    "import drive_phase;drive_phase()"
)
_COORDINATOR = (
    "import sys;sys.path[:0]=sys.argv[1:3];"
    "from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing "
    "import coordinate;coordinate(int(sys.argv[3]))"
)
Json = dict[str, Any]


def _check(condition: object, reason: str) -> None:
    if not condition:
        raise RunAdmissionError(reason)


def _write(path: Path, row: Mapping[str, Any], *, durable: bool = True) -> None:
    raw = json.dumps(row, allow_nan=False, sort_keys=True).encode() + b"\n"
    _check(len(raw) <= 65536, "Oversized monitoring record")
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            if durable:
                os.fsync(fd)
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def _read(path: Path) -> Json:
    with path.open("rb") as handle:
        raw = handle.read(65537)
    if len(raw) > 65536:
        raise ValueError("Oversized monitoring record")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Malformed monitor response")
    return data


def _digest(data: object) -> str:
    return hashlib.sha256(
        json.dumps(data, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def job_path(run_id: str = TIMING_ID) -> Path:
    """Locate a fixed host-local claim across source checkouts."""
    _check(run_id in MONITORED_IDS, "Unknown monitored diagnostic run")
    if run_id == SPATIAL_ID:
        # HOME is configurable. A changed environment must never mint another
        # identity for a spent claim.
        import pwd

        return (
            Path(pwd.getpwuid(os.getuid()).pw_dir)
            / "Library/Application Support/Function Generators in Open Chains"
            / "P05A/Study A"
            / SPATIAL_ID
        )
    return Path("/tmp").resolve() / f"planar-{os.getuid()}-{run_id}"


def _require_private_directory(path: Path) -> None:
    info = path.lstat()
    _check(
        stat.S_ISDIR(info.st_mode)
        and stat.S_IMODE(info.st_mode) == 0o700
        and info.st_uid == os.getuid()
        and path.resolve(strict=True) == path,
        "Expected a private, unaliased P05A custody directory",
    )


def require_spatial_location(repo: Path) -> None:
    """Require the durable execution checkout beside the private claim."""
    parent = job_path(SPATIAL_ID).parent
    _require_private_directory(parent)
    _check(
        repo == parent / "work" and repo.resolve(strict=True) == repo,
        "Unexpected spatial execution checkout",
    )


def _rss_stop(run_id: str) -> int:
    return SPATIAL_STOP_BYTES if run_id == SPATIAL_ID else 1792 * 1024**2


_OBSERVER_KEYS = (
    "run_id",
    "pid",
    "driver_pid",
    "source_revision",
    "role",
    "start",
    "repo",
    "root",
)


def require_worker_monitor(
    path: Path, run_id: str | None = None, *, expected: Mapping[str, Any] | None = None
) -> Json:
    """Check startup and synchronous worker reports against the live driver."""
    return _read_observer(path, run_id, expected=expected, in_driver=False)


def _read_observer(
    path: Path,
    run_id: str | None,
    *,
    expected: Mapping[str, Any] | None,
    in_driver: bool,
    fresh: bool = True,
) -> Json:
    """Historical readers retain the original two-second deadline."""
    _check(path.name == "worker_progress.json", "P05A progress filename differs")
    run = run_id if run_id is not None else (expected or {}).get("run_id")
    if run_id is not None and run_id != P05A_SOFTWARE_QUALIFICATION_ID:
        _check(
            path.parent == job_path(run_id), "P05A monitored job destination differs"
        )
    if run in _SAMPLED:
        return sampling.checked_heartbeat(
            path, str(run), expected, in_driver=in_driver, fresh=fresh, read=_read
        )
    started = time.monotonic()
    first_stamp: float | None = None
    while True:
        row = _read(path.parent / "status.json")
        parent = os.getppid()
        stamp = row.get("monotonic")
        pid = row.get("pid")

        def reject(reason: str) -> NoReturn:
            raise RunAdmissionError(
                f"P05A observer {reason} first={first_stamp!r} "
                f"stamp={str(stamp)[:32]} started={started} checked={time.monotonic()} "
                f"parent={parent} driver={str(row.get('driver_pid'))[:24]} "
                f"pid={str(pid)[:24]} state={str(row.get('state'))[:24]} "
                f"run={str(row.get('run_id'))[:64]} role={str(row.get('role'))[:24]} "
                f"source={str(row.get('source_revision'))[:40]}"
            )

        if run_id is not None and row.get("run_id") != run_id:
            reject("wrong run")
        if row.get("state") != "running":
            reject("not running")
        driver = os.getpid() if in_driver else parent
        if type(row.get("driver_pid")) is not int or row["driver_pid"] != driver:
            reject("wrong parent")
        if in_driver and pid != parent:
            reject("wrong coordinator parent")
        if type(pid) is not int or not 0 < pid < 2**31:
            reject("invalid pid")
        if (
            isinstance(stamp, bool)
            or not isinstance(stamp, (float, int))
            or not 0 <= stamp < math.inf
        ):
            reject("invalid timestamp")
        if expected is not None:
            for key in _OBSERVER_KEYS:
                if row.get(key) != expected.get(key):
                    reject(f"changed {key}")
        try:
            os.kill(pid, 0)
        except OSError as exc:
            reject(f"unavailable errno={exc.errno}")
        now = time.monotonic()
        if stamp > now:
            reject("future timestamp")
        if first_stamp is not None and stamp <= first_stamp:
            reject("heartbeat did not advance")
        if now - stamp <= 2:
            return row
        # Never wait for a heartbeat or give a missing publisher extra time.
        if in_driver or first_stamp is not None or started - stamp > 2:
            reject("expired heartbeat")
        first_stamp, expected = stamp, row


class _DriverObserver:
    """Check the coordinator outside the numerical interpreter and latch loss."""

    def __init__(self, path: Path, expected: Mapping[str, Any]) -> None:
        self.path = path
        keys = sampling.IDENTITY if expected["run_id"] in _SAMPLED else _OBSERVER_KEYS
        self.expected = {k: expected[k] for k in keys}
        self._last_check: float | None = None
        self._failure: str | None = None
        self._lock = threading.Lock()

    def failure(self, *, force: bool = False) -> str | None:
        # The wait thread and the publication thread share one terminal result.
        with self._lock:
            if self._failure is not None:
                return self._failure
            now = time.monotonic()
            if (
                not force
                and self._last_check is not None
                and now - self._last_check < 0.2
            ):
                return None
            try:
                latest = _read_observer(
                    self.path,
                    self.expected["run_id"],
                    expected=self.expected,
                    in_driver=True,
                    fresh=force,
                )
                if latest["run_id"] in _SAMPLED:
                    self.expected = latest
            except Exception as exc:
                # Report through the existing kill, reap and charge path.
                self._failure = f"observer_lost {type(exc).__name__} {exc}"[:512]
            self._last_check = now
            return self._failure


_DRIVER_OBSERVER: _DriverObserver | None = None


def driver_observer_failure(*, force: bool = False) -> str | None:
    """Only a monitored phase driver has an outer observer to check."""
    if _DRIVER_OBSERVER is not None:
        return _DRIVER_OBSERVER.failure(force=force)
    if _CURRENT is not None and _CURRENT[2] in MONITORED_IDS:
        return "observer_lost missing driver binding"
    return None


def bind_progress(
    path: Path, run_id: str | None = None, *, expected: Mapping[str, Any] | None = None
) -> None:
    global _PROGRESS
    if run_id in (V6_ID, SPATIAL_ID) and _PROGRESS is not None:
        require_bound_progress(path)
        return
    _PROGRESS = (path, require_worker_monitor(path, run_id, expected=expected))


def require_bound_progress(path: Path) -> None:
    """Share the same latched identity and sequence across worker frame checks."""
    if _PROGRESS is None or path != _PROGRESS[0]:
        raise RunAdmissionError("Missing P05A worker monitor binding")
    expected = _PROGRESS[1]
    latest = require_worker_monitor(path, expected=expected)
    if latest["run_id"] in (V6_ID, SPATIAL_ID):
        expected.update(latest)


def progress(**values: Any) -> None:
    if _PROGRESS is not None:
        path = _PROGRESS[0]
        require_bound_progress(path)
        _write(path, dict(values, pid=os.getpid(), monotonic=time.monotonic()))


def require_active_supervisor(
    authority: DurableSupervisor, phase: str, run_id: str = TIMING_ID
) -> None:
    """Reject direct invocations before a write, reservation or reader debit."""
    _check(
        _CURRENT == (authority, phase, run_id),
        "P05A monitored timing requires the bounded coordinator",
    )
    with authority._transaction() as state:
        claim = state[_KEY]
        _check(
            claim["pid"] == os.getppid()
            and claim["driver_pid"] == os.getpid()
            and claim["role"] == phase
            and claim["run_id"] == run_id
            and claim["state"] == "running",
            "P05A supervisor claim differs",
        )
    failure = driver_observer_failure(force=True)
    if failure:
        raise RunAdmissionError(failure)


def _provision(folder: Path) -> DurableSupervisor:
    folder.mkdir(mode=0o700, parents=False, exist_ok=False)
    secret = os.urandom(32)
    with os.fdopen(
        os.open(folder / "key", os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600),
        "wb",
    ) as handle:
        handle.write(secret)
        handle.flush()
        os.fsync(handle.fileno())
    return DurableSupervisor.provision(folder / "authority.json", secret)


def _read_secret(folder: Path) -> bytes:
    path = folder / "key"
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        st = os.fstat(fd)
        _check(
            stat.S_ISREG(st.st_mode)
            and st.st_uid == os.getuid()
            and st.st_nlink == 1
            and not st.st_mode & 0o077
            and st.st_size == 32,
            "Unexpected authority key metadata",
        )
        return stream.read(32)


def drive_phase() -> None:
    """One private, live-parent dispatch. No worker receives the authority."""
    global _CURRENT, _DRIVER_OBSERVER
    from .p05a_execution import (
        execute_diagnostic_phase,
        readback_diagnostic_seal,
        recover_diagnostic_receipt,
        saved_diagnostic_identity,
    )
    from .p05a_worker import worker_source_revision

    dispatch = json.loads(sys.stdin.buffer.readline(4096))
    folder = Path(dispatch["folder"])
    authority = DurableSupervisor(folder / "authority.json", _read_secret(folder))
    repo = Path.cwd().resolve()
    with authority._transaction() as state:
        job = state[_KEY]
        role = job["role"]
        run = job["run_id"]
        _check(
            job["driver_pid"] == os.getpid()
            and job["pid"] == os.getppid()
            and job["token"] == _digest(dispatch["nonce"])
            and role == _ROLES[len(job["phases"])]
            and job["repo"] == str(repo)
            and (run not in MONITORED_IDS or folder == job_path(run)),
            "Invalid phase dispatch",
        )
    _check(run in _ACTIVE, "Historical timing dispatch")
    _DRIVER_OBSERVER = _DriverObserver(folder / "worker_progress.json", job)
    _CURRENT = (authority, role, run)
    require_active_supervisor(authority, role, run)
    worker_source_revision(repo, job["source_revision"])
    identity = saved_diagnostic_identity(repo, run, authority)
    _check((role == "generation") == (identity is None), "Wrong identity handoff")
    if role == "verify":
        if identity is None:
            raise ValueError("Missing authenticated generation identity")
        readback_diagnostic_seal(repo, run, authority, identity)
    else:
        result = execute_diagnostic_phase(
            repo,
            run,
            authority,
            role,
            expected_identity=identity,
            after_publication=lambda name: _write(
                folder / "publication.json",
                {"shard": name, "role": role, "monotonic": time.monotonic()},
            ),
        )
        _check(result.meter.status == "completed", f"Meter {result.meter.status}")
        _check(role != "independent_replay" or result.sealed, "Seal incomplete")
    failure = driver_observer_failure(force=True)
    if failure:
        raise RunAdmissionError(failure)

    receipt = recover_diagnostic_receipt(repo, run, authority, role)
    _write(folder / (role + ".json"), receipt)


def _total_cpu() -> float:
    return time.process_time() + _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))


def _watch_limits(row: Json, run_id: str = TIMING_ID) -> str | None:
    caps = monitored_timing_caps(run_id)
    phase = caps.phase(row["role"])
    # The one-shot numerical lifecycle cannot spend the allowance approved
    # for offline verification and handoff. Keep time to stop and reap.
    wall_reserve = (
        _WALL_TERMINATION_RESERVE if run_id in (V5_ID, V6_ID, SPATIAL_ID) else 0
    )
    if row["peak_tree_rss_bytes"] > _rss_stop(run_id):
        return "observed_rss"
    if run_id in _SAMPLED:
        if row["max_gap_seconds"] > sampling.HARD:
            return "observer_gap"
        if row["flagged_seconds"] > sampling.CUMULATIVE:
            return "cumulative_observer_gap"
    elif row["max_gap_seconds"] > 2:
        return "observer_gap"
    if (
        row["wall_seconds"] >= phase.wall_seconds - wall_reserve
        or row["total_wall_seconds"]
        >= caps.wall_seconds - caps.handoff_wall_seconds - wall_reserve
    ):
        return "wall_limit"
    if row["supervision_seconds"] >= phase.supervisor_cpu_seconds:
        return "supervisor_cpu"
    if row["worker_seconds"] >= phase.worker_cpu_seconds:
        return "worker_cpu"
    if (
        row["cpu_seconds"]
        >= phase.aggregate_cpu_seconds - phase.termination_margin_seconds
        or row["total_cpu_seconds"]
        >= caps.aggregate_cpu_seconds
        - caps.handoff_cpu_seconds
        - phase.termination_margin_seconds
    ):
        return "cpu_reserve"
    return None


def _stop_if_limited(row: Json, run_id: str) -> None:
    if reason := _watch_limits(row, run_id):
        row["stop"] = reason
        raise TimeoutError(reason)


def _sample(
    row: Json,
    sample: dict[int, tuple[int, float]],
    *,
    now: float,
    last: float,
    start: float,
    phase_start: float,
    baseline: float,
    driver: int,
    run_id: str = TIMING_ID,
) -> None:
    own = os.getpid()
    _check(own in sample, "Missing process-tree observer")
    rss = sum(item[0] for item in sample.values())
    total = sum(item[1] for item in sample.values())
    _check(
        all(
            type(r) is int
            and r > 0
            and type(c) in (int, float)
            and math.isfinite(c)
            and c >= 0
            for r, c in sample.values()
        )
        and math.isfinite(total)
        and total >= 0,
        "Invalid process-tree counters",
    )
    # Before reap, each parent includes only children that have exited and
    # been waited for. Never add historical PID peaks to a live snapshot.
    if driver in sample:
        worker = total - sample[own][1] - sample[driver][1]
        row["worker_seconds"] = max(row["worker_seconds"], worker)
        row["supervision_seconds"] = max(
            row["supervision_seconds"],
            total - baseline - row["worker_seconds"],
        )
    row.update(
        samples=row["samples"] + 1,
        observed_tree_rss_bytes=rss,
        peak_tree_rss_bytes=max(row["peak_tree_rss_bytes"], rss),
        observed_ceiling_breach=row["observed_ceiling_breach"]
        or rss > (SPATIAL_CEILING_BYTES if run_id == SPATIAL_ID else 2**31),
        max_gap_seconds=max(row["max_gap_seconds"], now - last),
        total_wall_seconds=now - start,
        wall_seconds=now - phase_start,
        cpu_seconds=max(row["cpu_seconds"], total - baseline),
        total_cpu_seconds=max(row["total_cpu_seconds"], total),
    )


def _terminate(driver: subprocess.Popen[bytes], known: set[int]) -> None:
    # The numerical process has its own session. Stop it first so the driver
    # can reap it and retain a terminal receipt where possible.
    for pid in known - {driver.pid, os.getpid()}:
        try:
            if still_observed(pid) and os.getpgid(pid) == pid:
                os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        driver.wait(timeout=3)
    except subprocess.TimeoutExpired:
        driver.kill()
        driver.wait(timeout=5)


def _announce(path: Path, job: Json, row: Json) -> None:
    _write(
        path,
        {
            "pid": job["pid"],
            "driver_pid": job.get("driver_pid"),
            "source_revision": job["source_revision"],
            "run_id": job["run_id"],
            "repo": job["repo"],
            "root": job["root"],
            "start": job["start"],
            "started_utc": job.get("started_utc"),
            "state": job["state"],
            "role": job.get("role"),
            "monotonic": time.monotonic(),
            **row,
        },
    )


def _save(authority: DurableSupervisor, job: Json) -> None:
    with authority._transaction(write=True) as state:
        previous = state.get(_KEY)
        if previous is not None:
            _check(
                previous["pid"] == os.getpid()
                and previous["state"] == "running"
                and previous["source_revision"] == job["source_revision"],
                "The original monitor has already settled",
            )
        state[_KEY] = job


def _new_sample(role: str) -> Json:
    return {
        "role": role,
        "samples": 0,
        **sampling.cadence(),
        "max_gap_seconds": 0.0,
        "peak_tree_rss_bytes": 0,
        "observed_ceiling_breach": False,
        "supervision_seconds": 0.0,
        "worker_seconds": 0.0,
        "cpu_seconds": 0.0,
        "total_cpu_seconds": 0.0,
        "wall_seconds": 0.0,
        "total_wall_seconds": 0.0,
    }


def _report_fields(folder: Path, job: Json, row: Json) -> None:
    if (folder / (row["role"] + ".log")).stat().st_size > 8 * 1024**2:
        raise TimeoutError("Operational log limit")
    for name in ("worker_progress", "publication"):
        path = folder / (name + ".json")
        if path.exists():
            row[name] = _read(path)
    root = Path(job["repo"]) / job["root"]
    size = 0
    for item in root.glob("batches/*/*.json"):
        if item.is_symlink():
            raise RunAdmissionError("Aliased diagnostic shard")
        size += item.stat().st_size
    if size > 128 * 1024**2:
        raise TimeoutError("Retained archive limit")
    row["archive_bytes"] = size


def _wall(job: Json, row: Json, phase_start: float, now: float, civil: float) -> None:
    row["wall_seconds"] = max(now - phase_start, civil - row["phase_civil"])
    prior = job["phases"][-1]["total_wall_seconds"] if job["phases"] else 0.0
    row["total_wall_seconds"] = max(
        now - job["start"], civil - job["start_civil"], prior + row["wall_seconds"]
    )


def _teardown_sample(job: Json, row: Json, baseline: float, phase_start: float) -> None:
    """Continue metering the coordinator, reporter and receipt helpers after reap."""
    awake = time.monotonic()
    sample = tree_sample()
    now, civil = time.monotonic(), time.time()
    _check(
        observed_starts().get(os.getpid()) == job["observer_birth"],
        "Lost monitor at phase handoff",
    )
    last = row["last_monotonic"]
    _sample(
        row,
        sample,
        now=now,
        last=last,
        start=job["start"],
        phase_start=phase_start,
        baseline=baseline,
        driver=-1,
        run_id=job["run_id"],
    )
    sampling.record_interval(
        row,
        now - last,
        civil - row["last_civil"],
        now - awake,
        max(0.0, awake - last - sampling.POLL),
    )
    row.update(last_monotonic=now, last_civil=civil)
    _wall(job, row, phase_start, now, civil)
    _stop_if_limited(row, job["run_id"])


def _observe(
    driver: subprocess.Popen[bytes],
    folder: Path,
    job: Json,
    row: Json,
    baseline: float,
    phase_start: float,
    dispatch: bytes | None = None,
) -> None:
    known: set[int] = set()
    last, reported = phase_start, -math.inf
    real = row.setdefault("phase_civil", time.time())
    run_id = job.get("run_id", TIMING_ID)
    recovery = 0
    births: dict[int, int] = {}

    commit = threading.Lock()
    closed = False

    def report(snapshot: Json) -> None:
        _report_fields(folder, job, snapshot)
        stage = folder / (snapshot["role"] + ".running")
        _announce(stage, job, snapshot)
        # Only a completed staging file reaches this short critical section.
        # Once closed, even a late fsync cannot replace terminal status.
        with commit:
            if not closed:
                os.replace(stage, folder / "status.json")

    def tick() -> None:
        _teardown_sample(job, row, baseline, phase_start)

    reporter = sampling.Reporter(report)
    try:
        while True:
            awake = time.monotonic()
            done = driver.poll() is not None
            sample = tree_sample()
            known = set(sample)
            now, civil = time.monotonic(), time.time()
            _sample(
                row,
                sample,
                now=now,
                last=last,
                start=job["start"],
                phase_start=phase_start,
                baseline=baseline,
                driver=driver.pid,
                run_id=run_id,
            )
            sampling.record_interval(
                row,
                now - last,
                civil - real,
                now - awake,
                max(0.0, awake - last - sampling.POLL),
            )
            if max(now - last, civil - real) > sampling.WARNING:
                recovery = row["sequence"]
            last, real = now, civil
            row.update(last_monotonic=now, last_civil=civil)
            if run_id in _SAMPLED:
                _wall(job, row, phase_start, now, civil)
            _stop_if_limited(row, run_id)
            reporter.require_healthy()
            if not done and driver.pid not in known:
                if driver.poll() is None:
                    raise OSError("Live phase driver disappeared from observation")
                done = True
            if done:
                _check(known == {os.getpid()}, "Unreaped descendants after exit")
                break
            current = observed_starts()
            _check(
                current.get(os.getpid()) == job["observer_birth"]
                and current.get(driver.pid) == job["driver_birth"]
                and all(
                    current[k] == births[k] for k in current.keys() & births.keys()
                ),
                "Replaced process in sampled tree",
            )
            births = current
            if now - reported >= 0.8 or recovery == row["sequence"]:
                reporter.submit(row)
                reported = now
            recovered = reporter.checked_sequence >= recovery
            # No timer or status writer can refresh this record. The timestamp
            # belongs to a completed, limit-checked traversal.
            _write(
                folder / "liveness.json",
                {
                    **{k: job[k] for k in sampling.IDENTITY},
                    "state": "running",
                    "sequence": row["sequence"],
                    "monotonic": now,
                    "civil": civil,
                    "flagged_seconds": row["flagged_seconds"],
                    "recovered": recovered,
                },
                durable=False,
            )
            if (
                dispatch is not None
                and recovered
                and max(time.monotonic() - now, time.time() - civil) <= sampling.WARNING
            ):
                assert driver.stdin is not None
                driver.stdin.write(dispatch + b"\n")
                driver.stdin.close()
                dispatch = None
            time.sleep(max(0, sampling.POLL - (time.monotonic() - last)))
    finally:
        # Revoke liveness before termination. A stale running status cannot
        # enable a debit or publication, even while the reporter drains.
        try:
            (folder / "liveness.json").unlink(missing_ok=True)
        finally:
            if driver.poll() is None:
                _terminate(driver, known)
            row["returncode"] = driver.returncode
            row["live_worker_seconds"] = row["worker_seconds"]
            row["live_supervision_seconds"] = row["supervision_seconds"]
            row["live_cpu_seconds"] = row["cpu_seconds"]
            with commit:
                closed = True
            if sys.exc_info()[0] is None:
                reporter.close(row, tick)
            else:
                try:
                    reporter.close(row)
                except Exception as exc:
                    row["reporter_error"] = str(exc)[:256]
    _check(driver.returncode == 0, f"Phase exited {driver.returncode}")


def _final_cost(job: Json, row: Json, baseline: float, phase_start: float) -> None:
    """Use the enclosing counter after reap, never the sum of sampled peaks."""
    total = _total_cpu()
    measured = total - baseline
    row.update(cpu_seconds=measured, total_cpu_seconds=total)
    _wall(job, row, phase_start, time.monotonic(), time.time())
    if "worker_pid" in row:
        worker = row["worker_seconds"]
        _check(
            math.isfinite(total) and 0 < worker <= measured,
            "Impossible reaped CPU split",
        )
        row["supervision_seconds"] = measured - worker
    _stop_if_limited(row, job["run_id"])


def _settle_phase(
    authority: DurableSupervisor,
    job: Json,
    row: Json,
    baseline: float,
    phase_start: float,
) -> None:
    from .p05a_execution import reaped_worker, recover_diagnostic_receipt

    repo = Path(job["repo"])
    role, run = row["role"], job["run_id"]
    folder = authority.path.parent

    def recover() -> tuple[Mapping[str, Any], int, float]:
        receipt = recover_diagnostic_receipt(repo, run, authority, role)
        return receipt, *reaped_worker(authority, receipt)

    if row.get("returncode") == 0 and not row.get("stop"):
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(recover)
            while not pending.done():
                time.sleep(sampling.POLL)
                _teardown_sample(job, row, baseline, phase_start)
            receipt, pid, worker = pending.result()
    else:
        receipt, pid, worker = recover()
    row.update(worker_pid=pid, worker_seconds=worker)
    charge = receipt["measurement" if role == "verify" else "meter"]
    row.update(
        charge_sha256=_digest(charge), charged_microseconds=charge["cpu_microseconds"]
    )
    _final_cost(job, row, baseline, phase_start)
    _check(
        _digest(_read(folder / (role + ".json"))) == _digest(receipt),
        "Phase file differs from authenticated receipt",
    )
    identity = receipt["identity"]
    _check(
        identity == job.setdefault("identity", identity)
        and identity["source_revision"] == job["source_revision"]
        and receipt["science_sha256"]
        and receipt["science_sha256"]
        == job.setdefault("science_sha256", receipt["science_sha256"]),
        "Wrong phase identity or science digest",
    )
    _check(
        valid_charge(
            row, role, receipt, ProductionIdentity(**identity), job["science_sha256"]
        ),
        "Unsettled or inconsistent phase charge",
    )
    _check(sampling.valid_cadence(row), "Incomplete sampler accounting")
    _final_cost(job, row, baseline, phase_start)


def _phase(
    authority: DurableSupervisor,
    job: Json,
    row: Json,
    baseline: float,
    phase_start: float,
) -> None:
    folder = authority.path.parent
    repo = Path(job["repo"])
    role = row["role"]
    nonce = os.urandom(32).hex()
    dispatch = json.dumps({"folder": str(folder), "nonce": nonce}).encode()
    with (folder / (role + ".log")).open("xb") as err:
        driver = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                _CHILD,
                str(repo / "src"),
                str(repo / "scripts"),
            ],
            cwd=repo,
            start_new_session=True,
            stdin=subprocess.PIPE,
            stderr=err,
            stdout=subprocess.DEVNULL,
        )
        try:
            job.update(
                driver_pid=driver.pid,
                driver_birth=process_start(driver.pid),
                role=role,
                token=_digest(nonce),
            )
            _save(authority, job)
            _observe(driver, folder, job, row, baseline, phase_start, dispatch)
        except BaseException:
            if driver.poll() is None:
                _terminate(driver, set())
            # Do not replace the first failure with an unavailable receipt.
            try:
                _settle_phase(authority, job, row, baseline, phase_start)
            except Exception as exc:
                row["settlement_detail"] = f"{type(exc).__name__}: {exc}"[:500]
            raise
        else:
            _settle_phase(authority, job, row, baseline, phase_start)
        finally:
            if driver.stdin is not None:
                driver.stdin.close()
            first_error = sys.exc_info()[0]
            try:
                _report_fields(folder, job, row)
                if first_error is None:
                    _teardown_sample(job, row, baseline, phase_start)
                    _check(sampling.valid_cadence(row), "Invalid teardown cadence")
            finally:
                try:
                    _final_cost(job, row, baseline, phase_start)
                except Exception:
                    if first_error is None:
                        raise


def _positive(value: Any) -> bool:
    return type(value) in (int, float) and 0 < value < math.inf


def valid_charge(
    row: Mapping[str, Any],
    role: str,
    receipt: Mapping[str, Any],
    identity: ProductionIdentity,
    science: str,
) -> bool:
    """Same containment and binding check at settlement and both offline gates."""
    from .p05a_execution import _readback_key

    run = identity.campaign_id.rsplit("/", 1)[-1]
    phase = monitored_timing_caps(run).phase(role)
    read = role == "verify"
    charge = receipt.get("measurement" if read else "meter")
    amount = row.get("charged_microseconds")
    if (
        row.get("role") != role
        or not isinstance(charge, Mapping)
        or receipt.get("identity") != asdict(identity)
        or not science
        or receipt.get("science_sha256") != science
        or charge.get("status") != "completed"
        or row.get("charge_sha256") != _digest(charge)
        or type(amount) is not int
        or type(charge.get("cpu_microseconds")) is not int
        or amount != charge["cpu_microseconds"]
        or not 0 < amount <= phase.aggregate_cpu_seconds * 10**6
        or not _positive(row.get("cpu_seconds"))
        or not _positive(row.get("wall_seconds"))
        # Parent and child are rounded up separately to whole microseconds.
        or amount > math.floor(row["cpu_seconds"] * 10**6) + 2
    ):
        return False
    if read:
        return bool(
            receipt.get("accounting_key") == _readback_key(run, identity)
            and charge.get("science_sha256") == science
            and charge.get("verifier_revision") == identity.source_revision
            and receipt.get("manifest_sha256")
            and receipt["manifest_sha256"] == charge.get("manifest_sha256")
        )
    request = receipt.get("attempt")
    return bool(
        isinstance(request, Mapping)
        and request.get("phase") == role
        and request.get("kind") == "initial"
        and request.get("attempt_id")
        == charge.get("attempt_id")
        == f"attempt_{_ROLES.index(role) + 1:04d}"
        and request.get("binding_sha256")
        and request["binding_sha256"] == charge.get("binding_sha256")
        and type(request.get("cpu_cap_microseconds")) is int
        and amount <= request["cpu_cap_microseconds"]
    )


def _verify_totals(job: Json, identity: ProductionIdentity) -> None:
    run = job["run_id"]
    caps = monitored_timing_caps(run)
    online_cpu = caps.aggregate_cpu_seconds - caps.handoff_cpu_seconds
    online_wall = caps.wall_seconds - caps.handoff_wall_seconds
    _check(
        job["state"] == "completed"
        and job["resource_mode"] == (SPATIAL_MODE if run == SPATIAL_ID else MODE)
        and job["static_v3_qualified"] is False
        and run in (*MONITORED_IDS, P05A_SOFTWARE_QUALIFICATION_ID)
        and identity.campaign_id.rsplit("/", 1)[-1] == run
        and job["identity"] == asdict(identity)
        and job["source_revision"] == identity.source_revision
        and [r["role"] for r in job["phases"]] == list(_ROLES)
        and _positive(job["total_cpu_seconds"])
        and job["total_cpu_seconds"] <= online_cpu
        and _positive(job["total_wall_seconds"])
        and job["total_wall_seconds"] <= online_wall
        and (
            run not in (V5_ID, V6_ID, SPATIAL_ID)
            or job.get("approved_caps") == asdict(caps)
        )
        and (
            run not in _SAMPLED
            or (
                job.get("sampling_policy") == v6_sampling_policy()
                and job.get("degraded_sampling")
                is any(r["degraded_sampling"] for r in job["phases"])
            )
        ),
        "Outer monitor did not certify a completed bounded job",
    )
    cpu = wall = 0.0
    for row in job["phases"]:
        _check(
            type(row["samples"]) is int
            and row["samples"] > 0
            and type(row["returncode"]) is int
            and row["returncode"] == 0
            and 0 < row["peak_tree_rss_bytes"] <= _rss_stop(run)
            and row["observed_ceiling_breach"] is False
            and not row.get("stop")
            and all(
                _positive(row[key])
                for key in (
                    "cpu_seconds",
                    "total_cpu_seconds",
                    "wall_seconds",
                    "total_wall_seconds",
                )
            )
            and all(
                type(row[key]) in (float, int) and 0 <= row[key] < math.inf
                for key in ("worker_seconds", "supervision_seconds", "max_gap_seconds")
            )
            and _watch_limits(row, run) is None
            and abs(row["total_cpu_seconds"] - cpu - row["cpu_seconds"]) <= 1e-6
            and row["total_wall_seconds"] >= wall + row["wall_seconds"] - 1e-6
            and row["total_cpu_seconds"] <= job["total_cpu_seconds"]
            and row["total_wall_seconds"] <= job["total_wall_seconds"]
            and (
                run not in _SAMPLED
                or (
                    sampling.valid_cadence(row)
                    and _positive(row["worker_seconds"])
                    and abs(
                        row["cpu_seconds"]
                        - row["worker_seconds"]
                        - row["supervision_seconds"]
                    )
                    <= 1e-6
                )
            ),
            "A monitored phase failed resource settlement",
        )
        cpu, wall = row["total_cpu_seconds"], row["total_wall_seconds"]


def verified_monitor_report(
    authority: DurableSupervisor, identity: ProductionIdentity
) -> Json:
    """Authenticate all three charges without running another reader."""
    from .p05a_execution import reaped_worker, recover_diagnostic_receipt

    with authority._transaction() as state:
        job = state[_KEY]
    run = job["run_id"]
    _check(
        run not in MONITORED_IDS or authority.path.parent == job_path(run),
        "Wrong monitor authority",
    )
    _verify_totals(job, identity)
    for row in job["phases"]:
        role = row["role"]
        receipt = recover_diagnostic_receipt(Path(job["repo"]), run, authority, role)
        _check(
            valid_charge(row, role, receipt, identity, job["science_sha256"]),
            "A monitored phase failed resource settlement against its receipt",
        )
        if run in _SAMPLED:
            _check(
                reaped_worker(authority, receipt)
                == (row["worker_pid"], row["worker_seconds"]),
                "Phase direct CPU differs from reaped usage",
            )
    return {
        k: job[k]
        for k in (
            "resource_mode",
            "static_v3_qualified",
            "phases",
            "state",
            "total_cpu_seconds",
            "total_wall_seconds",
            "limitations",
            "approved_caps",
            "sampling_policy",
            "degraded_sampling",
            "science_sha256",
        )
        if k in job
    }


def probe_monitor() -> Json:
    """Observe a real disposable child in an independent session, then reap it."""
    with subprocess.Popen(
        [sys.executable, "-I", "-B", "-c", "import sys;sys.stdin.buffer.read(1)"],
        stdin=subprocess.PIPE,
        start_new_session=True,
    ) as child:
        try:
            first = tree_sample()
            time.sleep(0.2)
            last = tree_sample()
            _check(
                all(
                    child.pid in sample
                    and sample[child.pid][0] > 0
                    and sample[os.getpid()][0] > 0
                    for sample in (first, last)
                ),
                "Independent child not observed",
            )
        finally:
            child.communicate(b"1", timeout=5)
    _check(child.returncode == 0, "Observer dummy failed")
    return {
        "status": "observed",
        "dummy_peak": max(first[child.pid][0], last[child.pid][0]),
    }


def _supervise(
    repo: Path,
    folder: Path,
    run_id: str,
    revision: str,
    start: float,
    *,
    prepared: DurableSupervisor | None = None,
) -> Json:
    from inequality_mechanisms.audits.v4_production_guard import P05A_RESULT_PARENT

    _check(
        (
            run_id == SPATIAL_ID
            and folder == job_path(run_id)
            and prepared is not None
            and prepared.path.parent == folder
        )
        or (run_id == P05A_SOFTWARE_QUALIFICATION_ID and prepared is None),
        "Wrong job identity or external location",
    )
    caps = monitored_timing_caps(run_id)
    authority = prepared if prepared is not None else _provision(folder)
    job: Json = dict(
        pid=os.getpid(),
        repo=str(repo),
        root=str(P05A_RESULT_PARENT / run_id),
        run_id=run_id,
        state="running",
        source_revision=revision,
        resource_mode=SPATIAL_MODE if run_id == SPATIAL_ID else MODE,
        static_v3_qualified=False,
        start=start,
        start_civil=time.time() - (time.monotonic() - start),
        observer_birth=process_start(os.getpid()),
        sampling_policy=v6_sampling_policy(),
        phases=[],
        limitations=(
            "Sampled tree RSS can miss transient allocations and children. "
            "Worker CPU is measured at reap. Total includes all supervised processes."
        ),
    )
    if run_id == SPATIAL_ID:
        job["approved_caps"] = asdict(caps)
    if prepared is not None:
        with authority._transaction(write=True) as state:
            initial = state[_KEY]
            _check(
                initial["state"] == "starting"
                and all(
                    initial[name] == job[name]
                    for name in ("repo", "root", "run_id", "source_revision", "start")
                ),
                "The previously claimed timing job changed before execution",
            )
            job["started_utc"] = initial["started_utc"]
            job["start_civil"] = initial["start_civil"]
            state[_KEY] = job
    baseline, phase_start = 0.0, start
    try:
        for role in _ROLES:
            row = _new_sample(role)
            row["phase_civil"] = (
                job["start_civil"] if not job["phases"] else time.time()
            )
            try:
                _phase(authority, job, row, baseline, phase_start)
            finally:
                job["phases"].append(row)
            baseline = row["total_cpu_seconds"]
            phase_start = time.monotonic()
        job["state"] = "completed"
    except BaseException as exc:
        if isinstance(exc, KeyboardInterrupt):
            job["state"] = "interrupted"
        else:
            job["state"] = "censored" if isinstance(exc, TimeoutError) else "failed"
        job["reason"] = f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        job.pop("token", None)
        job["total_cpu_seconds"] = _total_cpu()
        job["total_wall_seconds"] = max(
            time.monotonic() - start,
            time.time() - job["start_civil"],
            job["phases"][-1]["total_wall_seconds"] if job["phases"] else 0,
        )
        job["degraded_sampling"] = any(r["degraded_sampling"] for r in job["phases"])
        if (
            job["total_cpu_seconds"]
            > caps.aggregate_cpu_seconds - caps.handoff_cpu_seconds
            or job["total_wall_seconds"] > caps.wall_seconds - caps.handoff_wall_seconds
        ):
            job.update(state="censored", reason="Aggregate lifecycle limit")
        if job["state"] == "completed":
            try:
                _verify_totals(job, ProductionIdentity(**job["identity"]))
            except Exception as exc:
                job.update(state="failed", reason=f"{type(exc).__name__}: {exc}"[:500])
        _save(authority, job)
        _write(folder / "status.json", job)
    _check(job["state"] == "completed", "Monitor settlement failed")
    return job


def _lock_path() -> Path:
    return job_path(SPATIAL_ID).parent / "spatial.lock"


def _lock_host(fd: int) -> None:
    info = os.fstat(fd)
    _check(
        stat.S_ISREG(info.st_mode)
        and info.st_uid == os.getuid()
        and info.st_nlink == 1
        and not info.st_mode & 0o077
        and os.path.samestat(info, _lock_path().lstat()),
        "Unexpected monitored timing lock metadata",
    )
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError as exc:
        raise RunAdmissionError(
            "Another monitored timing coordinator is active"
        ) from exc


@contextmanager
def _host_lock() -> Iterator[int]:
    fd = os.open(_lock_path(), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        _lock_host(fd)
        yield fd
    finally:
        # The detached child inherits the open description. Unlocking it here
        # would release the child's claim as well.
        os.close(fd)


def _coordinator_limits(run_id: str, *, apply: bool = True) -> None:
    # Each fresh driver inherits file and CPU limits. Its worker needs to
    # inherit enough for the largest admitted role before applying its own cap.
    caps = monitored_timing_caps(run_id)
    inherited_cpu = max(caps.phase(role).aggregate_cpu_seconds for role in _ROLES)
    for which, cap in (
        (resource.RLIMIT_CPU, inherited_cpu),
        (resource.RLIMIT_FSIZE, 32 * 1024**2 + 4100),
    ):
        soft, hard = resource.getrlimit(which)
        _check(
            all(n == resource.RLIM_INFINITY or n >= cap for n in (soft, hard)),
            "Insufficient inherited resource limits",
        )
        if apply:
            resource.setrlimit(which, (cap, cap))


def coordinate(lock_fd: int) -> None:
    """Enter the signed starting claim only with the inherited host lock."""
    repo = Path.cwd().resolve(strict=True)
    folder = job_path(SPATIAL_ID)
    try:
        _lock_host(lock_fd)
        require_spatial_location(repo)
        _require_private_directory(folder)
        _check(
            sys.flags.isolated
            and sys.dont_write_bytecode
            and os.getsid(0) == os.getpid(),
            "P05A coordinator must start in its isolated session",
        )
        authority = DurableSupervisor(folder / "authority.json", _read_secret(folder))
        with authority._transaction() as state:
            initial = state[_KEY]
        _check(
            initial["state"] == "starting"
            and initial["repo"] == str(repo)
            and initial["run_id"] == SPATIAL_ID
            and not os.path.lexists(repo / initial["root"]),
            "The detached coordinator lost its fresh successor claim",
        )
        _write(folder / "status.json", dict(initial, pid=os.getpid()))
        try:
            _coordinator_limits(SPATIAL_ID)
        except BaseException as exc:
            failed = dict(
                initial, state="failed", reason=f"{type(exc).__name__}: {exc}"[:500]
            )
            with authority._transaction(write=True) as state:
                _check(state[_KEY] == initial, "The starting authority changed")
                state[_KEY] = failed
            _write(folder / "status.json", failed)
            raise
        _supervise(
            repo,
            folder,
            SPATIAL_ID,
            initial["source_revision"],
            initial["start"],
            prepared=authority,
        )
    finally:
        os.close(lock_fd)


def _ready_successor(repo: Path) -> Json:
    from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness

    spec = budget(repo, SPATIAL_ID)
    ready = launch_readiness(repo, SPATIAL_ID)
    _check(
        ready["decision"] == "ready"
        and not ready["blockers"]
        and ready.get("run_id") == SPATIAL_ID
        and ready.get("resource_mode") == SPATIAL_MODE
        and ready.get("approved_budget") == _approved_budget(SPATIAL_ID)
        and ready["registry_status"] == "admitted"
        and ready["verified_predecessor_locks"] == 36
        and list(ready["shape"]) == [129, 32, 256]
        and ready["registered_root"] == spec["destination"]
        and not os.path.lexists(repo / spec["destination"]),
        f"Admission held: {ready}",
    )
    _coordinator_limits(SPATIAL_ID, apply=False)
    return ready


def launch(repo: Path, run_id: str) -> Json:
    """Claim one spatial run, then enter its coordinator in a new session."""
    _check(run_id == SPATIAL_ID, "Only the exact successor Study A may be launched")
    _check(sys.flags.isolated and sys.dont_write_bytecode, "Use isolated -I -B")
    folder = job_path(run_id)
    require_spatial_location(repo)
    with _host_lock() as fd:
        _check(not os.path.lexists(folder), "This host has a successor claim already")
        ready = _ready_successor(repo)
        probe_monitor()
        initial = {
            "run_id": run_id,
            "state": "starting",
            "repo": str(repo),
            "root": ready["registered_root"],
            "source_revision": ready["source_revision"],
            "started_utc": datetime.now(UTC).isoformat(),
            "start": time.monotonic(),
            "start_civil": time.time(),
        }
        authority = _provision(folder)
        _write(folder / "status.json", initial)
        with authority._transaction(write=True) as state:
            state[_KEY] = initial
        try:
            with (folder / "coordinator.log").open("xb") as log:
                process = subprocess.Popen(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-c",
                        _COORDINATOR,
                        str(repo / "src"),
                        str(repo / "scripts"),
                        str(fd),
                    ],
                    cwd=repo,
                    start_new_session=True,
                    pass_fds=(fd,),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=log,
                )
        except OSError as exc:
            failed = dict(initial, state="failed", reason=f"OSError: {exc}"[:500])
            with authority._transaction(write=True) as state:
                _check(state[_KEY] == initial, "The starting authority changed")
                state[_KEY] = failed
            _write(folder / "status.json", failed)
            raise
    return dict(initial, pid=process.pid, status_path=str(folder / "status.json"))


def status(run_id: str) -> Json:
    """Read the stable status without creating a new claim."""
    folder = job_path(run_id)
    path = folder / "status.json"
    if not os.path.lexists(folder):
        return {"run_id": run_id, "state": "not_started", "status_path": str(path)}
    if run_id == SPATIAL_ID:
        _require_private_directory(folder)
    row = _read(path)
    _check(row.get("run_id") == run_id, "Timing status belongs to a different run")
    return row
