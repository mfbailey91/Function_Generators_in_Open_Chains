"""One supervised P05A timing attempt, with sampled process-tree accounting.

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
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NoReturn

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    TIMING_ID,
    TIMING_IDS,
    V4_ID,
    budget,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    SUCCESSOR_ID as SUCCESSOR_ID,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    V3_ID as V3_ID,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V5_ID,
    monitored_timing_caps,
)
from inequality_mechanisms.experiments.planar_paths.p05a_tree import (
    still_observed,
    tree_sample,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import _cpu

_ROLES = ("generation", "independent_replay", "verify")
_WALL_TERMINATION_RESERVE = 12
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


def _write(path: Path, row: Mapping[str, Any]) -> None:
    raw = json.dumps(row, allow_nan=False, sort_keys=True).encode() + b"\n"
    _check(len(raw) <= 65536, "Oversized monitoring record")
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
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
    _check(run_id in TIMING_IDS, "Unknown monitored timing run")
    return Path("/tmp").resolve() / f"planar-{os.getuid()}-{run_id}"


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
) -> Json:
    """Enforce the original two-second deadline and the process relationship."""
    _check(path.name == "worker_progress.json", "P05A progress filename differs")
    if run_id is not None:
        _check(
            path.parent == job_path(run_id), "P05A monitored job destination differs"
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
        self.expected = {k: expected[k] for k in _OBSERVER_KEYS}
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
                _read_observer(
                    self.path,
                    self.expected["run_id"],
                    expected=self.expected,
                    in_driver=True,
                )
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
    if _CURRENT is not None and _CURRENT[2] in TIMING_IDS:
        return "observer_lost missing driver binding"
    return None


def bind_progress(path: Path, run_id: str | None = None) -> None:
    global _PROGRESS
    _PROGRESS = (path, require_worker_monitor(path, run_id))


def progress(**values: Any) -> None:
    if _PROGRESS is not None:
        path, expected = _PROGRESS
        require_worker_monitor(path, expected=expected)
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
            and (run not in TIMING_IDS or folder == job_path(run)),
            "Invalid phase dispatch",
        )
    if run in TIMING_IDS:
        _DRIVER_OBSERVER = _DriverObserver(folder / "worker_progress.json", job)
    _CURRENT = (authority, role, run)
    require_active_supervisor(authority, role, run)
    worker_source_revision(repo, job["source_revision"])
    _check(run not in TIMING_IDS or run == V5_ID, "Historical timing dispatch")
    if run == V5_ID and role == "generation":
        _verify_previous_attempts(repo)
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
    wall_reserve = _WALL_TERMINATION_RESERVE if run_id == V5_ID else 0
    if row["peak_tree_rss_bytes"] > 1792 * 1024**2:
        return "observed_rss"
    if row["max_gap_seconds"] > 2:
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
) -> None:
    own = os.getpid()
    _check(own in sample, "Missing process-tree observer")
    rss = sum(item[0] for item in sample.values())
    total = sum(item[1] for item in sample.values())
    _check(
        rss > 0 and math.isfinite(total) and total >= 0,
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
        observed_ceiling_breach=row["observed_ceiling_breach"] or rss > 2**31,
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


def _announce(folder: Path, job: Json, row: Json) -> None:
    _write(
        folder / "status.json",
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


def _observe(
    driver: subprocess.Popen[bytes],
    folder: Path,
    job: Json,
    row: Json,
    baseline: float,
    phase_start: float,
) -> None:
    known: set[int] = set()
    last, heartbeat = phase_start, -math.inf
    real = time.time()
    run_id = job.get("run_id", TIMING_ID)
    try:
        while True:
            done = driver.poll() is not None
            sample = tree_sample()
            known = set(sample)
            now = time.monotonic()
            _sample(
                row,
                sample,
                now=now,
                last=last,
                start=job["start"],
                phase_start=phase_start,
                baseline=baseline,
                driver=driver.pid,
            )
            # Darwin's monotonic clock can pause while the laptop sleeps.
            civil = time.time()
            row["max_gap_seconds"] = max(row["max_gap_seconds"], civil - real)
            real = civil
            last = now
            _stop_if_limited(row, run_id)
            if not done and driver.pid not in known and driver.poll() is None:
                raise OSError("Live phase driver disappeared from observation")
            if done:
                _check(known == {os.getpid()}, "Unreaped descendants after exit")
                break
            if now - heartbeat >= 0.8:
                log = folder / (row["role"] + ".log")
                if log.stat().st_size > 8 * 1024**2:
                    raise TimeoutError("Operational log limit")
                for name in ("worker_progress", "publication"):
                    path = folder / (name + ".json")
                    if path.exists():
                        row[name] = _read(path)
                data_root = Path(job["repo"]) / job["root"]
                row["archive_bytes"] = sum(
                    item.stat().st_size
                    for item in data_root.glob("batches/*/*.json")
                    if not item.is_symlink()
                )
                _announce(folder, job, row)
                heartbeat = now
            time.sleep(max(0, 0.2 - (time.monotonic() - last)))
    finally:
        if driver.poll() is None:
            _terminate(driver, known)
        for name in ("worker_progress", "publication"):
            path = folder / (name + ".json")
            if path.exists():
                row[name] = _read(path)
        row["returncode"] = driver.returncode
        row["total_cpu_seconds"] = max(row["total_cpu_seconds"], _total_cpu())
        row["cpu_seconds"] = row["total_cpu_seconds"] - baseline
        row["wall_seconds"] = time.monotonic() - phase_start
        row["total_wall_seconds"] = time.monotonic() - job["start"]
    if run_id == V5_ID:
        _stop_if_limited(row, run_id)
    _check(driver.returncode == 0, f"Phase exited {driver.returncode}")
    _check(_watch_limits(row, run_id) is None, "Late resource stop")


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
            job.update(driver_pid=driver.pid, role=role, token=_digest(nonce))
            _save(authority, job)
            _announce(folder, job, row)
            assert driver.stdin is not None
            driver.stdin.write(dispatch + b"\n")
            driver.stdin.close()
            _observe(driver, folder, job, row, baseline, phase_start)
        finally:
            if driver.poll() is None:
                _terminate(driver, set())
    receipt = _read(folder / (role + ".json"))
    identity = receipt["identity"]
    _check(
        identity == job.setdefault("identity", identity)
        and identity["source_revision"] == job["source_revision"],
        "Wrong phase identity",
    )
    charge = receipt["measurement" if role == "verify" else "meter"]
    _check(
        charge["status"] == "completed"
        and receipt["science_sha256"]
        and receipt["science_sha256"]
        == job.setdefault("science_sha256", receipt["science_sha256"]),
        "Unsettled phase or science digest mismatch",
    )
    row["charge_sha256"] = _digest(charge)
    row["charged_microseconds"] = charge["cpu_microseconds"]
    run_id = job["run_id"]
    if run_id == V5_ID:
        # Include the final receipt checks and custody read in this phase.
        now = time.monotonic()
        total_cpu = max(row["total_cpu_seconds"], _total_cpu())
        row.update(
            cpu_seconds=total_cpu - baseline,
            total_cpu_seconds=total_cpu,
            wall_seconds=now - phase_start,
            total_wall_seconds=now - job["start"],
        )
        _stop_if_limited(row, run_id)
        cap = monitored_timing_caps(run_id).phase(role).aggregate_cpu_seconds
        _check(
            0 < row["charged_microseconds"] <= cap * 10**6,
            "Phase charged outside its approved CPU allowance",
        )


def verified_monitor_report(
    authority: DurableSupervisor, identity: ProductionIdentity
) -> Json:
    """Authenticate the observer's terminal gate without running another reader."""
    from .p05a_execution import _readback_key

    with authority._transaction() as state:
        job = state[_KEY]
    run_id = job["run_id"]
    caps = monitored_timing_caps(run_id)
    online_cpu = caps.aggregate_cpu_seconds - caps.handoff_cpu_seconds
    online_wall = caps.wall_seconds - caps.handoff_wall_seconds
    _check(
        job["state"] == "completed"
        and job["resource_mode"] == MODE
        and identity.campaign_id.rsplit("/", 1)[-1] == run_id
        and (run_id not in TIMING_IDS or authority.path.parent == job_path(run_id))
        and job["identity"] == asdict(identity)
        and job["source_revision"] == identity.source_revision
        and [r["role"] for r in job["phases"]] == list(_ROLES)
        and 0 < job["total_cpu_seconds"] <= online_cpu
        and 0 < job["total_wall_seconds"] <= online_wall
        and (run_id != V5_ID or job.get("approved_caps") == asdict(caps)),
        "Outer monitor did not certify a completed bounded job",
    )
    for row in job["phases"]:
        phase = caps.phase(row["role"])
        _check(
            row["samples"] > 0
            and row["returncode"] == 0
            and 0 < row["peak_tree_rss_bytes"] <= 1792 * 1024**2
            and not row["observed_ceiling_breach"]
            and not row.get("stop")
            and _watch_limits(row, run_id) is None
            and (0 < row["charged_microseconds"] or run_id != V5_ID)
            and 0 <= row["charged_microseconds"] <= phase.aggregate_cpu_seconds * 10**6,
            "A monitored phase failed resource settlement",
        )
    record = authority.readback_reservation(_readback_key(job["run_id"], identity))
    _check(
        record
        and job["phases"][-1]["charge_sha256"] == _digest(record["receipt"])
        and record["receipt"]["science_sha256"] == job["science_sha256"],
        "Observed and sealed reader charges differ",
    )
    report = {
        k: job[k]
        for k in (
            "resource_mode",
            "static_v3_qualified",
            "phases",
            "state",
            "total_cpu_seconds",
            "total_wall_seconds",
            "limitations",
        )
    }
    if run_id == V5_ID:
        report["approved_caps"] = job["approved_caps"]
    return report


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
    from inequality_mechanisms.audits.planar_p05a import (
        P05A_SOFTWARE_QUALIFICATION_ID,
    )
    from inequality_mechanisms.audits.v4_production_guard import P05A_RESULT_PARENT

    _check(
        (
            run_id == V5_ID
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
        resource_mode=MODE,
        static_v3_qualified=False,
        start=start,
        phases=[],
        limitations=(
            "Sampled tree RSS can miss transient allocations and children. "
            "CPU split is sampled. Total includes reaped children."
        ),
    )
    if run_id == V5_ID:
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
            state[_KEY] = job
    baseline, phase_start = 0.0, start
    try:
        for role in _ROLES:
            row = _new_sample(role)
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
        job["total_wall_seconds"] = time.monotonic() - start
        if (
            job["total_cpu_seconds"]
            > caps.aggregate_cpu_seconds - caps.handoff_cpu_seconds
            or job["total_wall_seconds"] > caps.wall_seconds - caps.handoff_wall_seconds
        ):
            job.update(state="censored", reason="Aggregate lifecycle limit")
        _save(authority, job)
        _write(folder / "status.json", job)
    verified_monitor_report(authority, ProductionIdentity(**job["identity"]))
    return job


def _lock_path() -> Path:
    return Path("/tmp").resolve() / f"planar-{os.getuid()}-p05a-timing.lock"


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
    folder = job_path(V5_ID)
    try:
        _lock_host(lock_fd)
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
            and initial["run_id"] == V5_ID
            and not os.path.lexists(repo / initial["root"]),
            "The detached coordinator lost its fresh successor claim",
        )
        _write(folder / "status.json", dict(initial, pid=os.getpid()))
        try:
            _coordinator_limits(V5_ID)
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
            V5_ID,
            initial["source_revision"],
            initial["start"],
            prepared=authority,
        )
    finally:
        os.close(lock_fd)


def _ready_successor(repo: Path) -> Json:
    from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness

    spec = budget(repo, V5_ID)
    ready = launch_readiness(repo, V5_ID)
    _check(
        ready["decision"] == "ready"
        and not ready["blockers"]
        and ready.get("run_id") == V5_ID
        and ready.get("resource_mode") == MODE
        and ready["registry_status"] == "admitted"
        and ready["verified_predecessor_locks"] == 36
        and list(ready["shape"]) == [65, 32, 512]
        and ready["registered_root"] == spec["destination"]
        and not os.path.lexists(repo / spec["destination"]),
        f"Admission held: {ready}",
    )
    _coordinator_limits(V5_ID, apply=False)
    return ready


def _verify_previous_attempts(repo: Path) -> None:
    from inequality_mechanisms.audits.p05a_monitored_admission import (
        _predecessor_input,
    )
    from inequality_mechanisms.audits.planar_p05a import load_p05a_diagnostic_admission
    from inequality_mechanisms.audits.planar_paths import _verified_input_file
    from inequality_mechanisms.audits.v4_production_guard import _duplicate_safe_json

    from .p05a_successor_custody import v4_censored_predecessor

    _, config = load_p05a_diagnostic_admission(repo, V5_ID)
    locked = _predecessor_input(config["predecessor"], V5_ID)
    submitted = _duplicate_safe_json(_verified_input_file(repo, locked))
    _check(
        submitted["run_id"] == V4_ID and submitted == v4_censored_predecessor(repo),
        "Live timing stop differs from the v5 predecessor pin",
    )


def launch(repo: Path, run_id: str) -> Json:
    """Start the single committed successor in a detached process."""
    _check(run_id == V5_ID, "Only the exact successor may be launched")
    _check(sys.flags.isolated and sys.dont_write_bytecode, "Use isolated -I -B")
    folder = job_path(run_id)
    with _host_lock() as fd:
        _check(not os.path.lexists(folder), "This host has a successor claim already")
        ready = _ready_successor(repo)
        _verify_previous_attempts(repo)
        probe_monitor()
        initial = {
            "run_id": run_id,
            "state": "starting",
            "repo": str(repo),
            "root": ready["registered_root"],
            "source_revision": ready["source_revision"],
            "started_utc": datetime.now(UTC).isoformat(),
            "start": time.monotonic(),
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
    row = _read(path)
    _check(row.get("run_id") == run_id, "Timing status belongs to a different run")
    return row
