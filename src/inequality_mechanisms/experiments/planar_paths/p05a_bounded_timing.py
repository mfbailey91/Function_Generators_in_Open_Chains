"""One supervised P05A timing attempt, with sampled process-tree accounting.

The outside process never does numerical work. Each of its three children
operates the admitted execution API in a fresh interpreter. Each in turn
spawns a single isolated numerical worker. Only the outer process advances
the authenticated phase roster. A second invocation cannot reset the job.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import resource
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    TIMING_ID,
    budget,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_tree import (
    still_observed,
    tree_sample,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import _cpu

_ROLES = ("generation", "independent_replay", "verify")
_KEY = "bounded_timing_v1"
_PROGRESS: Path | None = None
_CURRENT: tuple[DurableSupervisor, str] | None = None
_CHILD = (
    "import sys;sys.path[:0]=sys.argv[1:3];"
    "from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing "
    "import drive_phase;drive_phase()"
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


def job_path() -> Path:
    """Use one stable host-local claim across all source checkouts."""
    return Path("/tmp").resolve() / f"planar-{os.getuid()}-{TIMING_ID}"


def require_worker_monitor(path: Path) -> None:
    row = _read(path.parent / "status.json")
    _check(
        path.name == "worker_progress.json"
        and row["state"] == "running"
        and row["driver_pid"] == os.getppid()
        and 0 <= time.monotonic() - row["monotonic"] <= 2,
        "P05A worker requires its live outer observer",
    )
    os.kill(row["pid"], 0)


def bind_progress(path: Path) -> None:
    global _PROGRESS
    _PROGRESS = path


def progress(**values: Any) -> None:
    if _PROGRESS is not None:
        require_worker_monitor(_PROGRESS)
        _write(_PROGRESS, dict(values, pid=os.getpid(), monotonic=time.monotonic()))


def require_active_supervisor(authority: DurableSupervisor, phase: str) -> None:
    """Reject direct invocations before a write, reservation or reader debit."""
    _check(
        _CURRENT == (authority, phase),
        "P05A monitored timing requires the bounded coordinator",
    )
    with authority._transaction() as state:
        claim = state[_KEY]
        _check(
            claim["pid"] == os.getppid()
            and claim["driver_pid"] == os.getpid()
            and claim["role"] == phase
            and claim["state"] == "running",
            "P05A supervisor claim differs",
        )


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
            st.st_uid == os.getuid()
            and st.st_nlink == 1
            and not st.st_mode & 0o077
            and st.st_size == 32,
            "Unexpected authority key metadata",
        )
        return stream.read(32)


def drive_phase() -> None:
    """One private, live-parent dispatch. No worker receives the authority."""
    global _CURRENT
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
            and (run != TIMING_ID or folder == job_path()),
            "Invalid phase dispatch",
        )
    _CURRENT = (authority, role)
    require_active_supervisor(authority, role)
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
    receipt = recover_diagnostic_receipt(repo, run, authority, role)
    _write(folder / (role + ".json"), receipt)


def _total_cpu() -> float:
    return time.process_time() + _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))


def _watch_limits(row: Json) -> str | None:
    if row["peak_tree_rss_bytes"] > 1792 * 1024**2:
        return "observed_rss"
    if row["max_gap_seconds"] > 2:
        return "observer_gap"
    if row["wall_seconds"] >= 28800 or row["total_wall_seconds"] >= 86400:
        return "wall_limit"
    if row["supervision_seconds"] >= 3000:
        return "supervisor_cpu"
    if row["worker_seconds"] >= 18000:
        return "worker_cpu"
    if row["cpu_seconds"] >= 21000 or row["total_cpu_seconds"] >= 64200:
        return "cpu_reserve"
    return None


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
            reason = _watch_limits(row)
            if reason is not None:
                row["stop"] = reason
                raise TimeoutError(reason)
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
    _check(driver.returncode == 0, f"Phase exited {driver.returncode}")
    _check(_watch_limits(row) is None, "Late resource stop")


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


def verified_monitor_report(
    authority: DurableSupervisor, identity: ProductionIdentity
) -> Json:
    """Authenticate the observer's terminal gate without running another reader."""
    from .p05a_execution import _readback_key

    with authority._transaction() as state:
        job = state[_KEY]
    _check(
        job["state"] == "completed"
        and job["resource_mode"] == MODE
        and job["identity"] == asdict(identity)
        and job["source_revision"] == identity.source_revision
        and [r["role"] for r in job["phases"]] == list(_ROLES)
        and 0 < job["total_cpu_seconds"] <= 64800
        and 0 < job["total_wall_seconds"] <= 86400,
        "Outer monitor did not certify a completed bounded job",
    )
    for row in job["phases"]:
        _check(
            row["samples"] > 0
            and row["returncode"] == 0
            and 0 < row["peak_tree_rss_bytes"] <= 1792 * 1024**2
            and not row["observed_ceiling_breach"]
            and not row.get("stop")
            and _watch_limits(row) is None
            and 0 <= row["charged_microseconds"] <= 21600 * 10**6,
            "A monitored phase failed resource settlement",
        )
    record = authority.readback_reservation(_readback_key(job["run_id"], identity))
    _check(
        record
        and job["phases"][-1]["charge_sha256"] == _digest(record["receipt"])
        and record["receipt"]["science_sha256"] == job["science_sha256"],
        "Observed and sealed reader charges differ",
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
        )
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
    repo: Path, folder: Path, run_id: str, revision: str, start: float
) -> Json:
    from inequality_mechanisms.audits.planar_p05a import (
        P05A_SOFTWARE_QUALIFICATION_ID,
    )
    from inequality_mechanisms.audits.v4_production_guard import P05A_RESULT_PARENT

    _check(
        (run_id == TIMING_ID and folder == job_path())
        or run_id == P05A_SOFTWARE_QUALIFICATION_ID,
        "Wrong job identity or external location",
    )
    authority = _provision(folder)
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
        job["state"] = "censored" if isinstance(exc, TimeoutError) else "failed"
        job["reason"] = f"{type(exc).__name__}: {exc}"[:500]
        raise
    finally:
        job.pop("token", None)
        job["total_cpu_seconds"] = _total_cpu()
        job["total_wall_seconds"] = time.monotonic() - start
        if job["total_cpu_seconds"] > 64800 or job["total_wall_seconds"] > 86400:
            job.update(state="censored", reason="Aggregate lifecycle limit")
        _save(authority, job)
        _write(folder / "status.json", job)
    verified_monitor_report(authority, ProductionIdentity(**job["identity"]))
    return job


def launch(repo: Path) -> Json:
    """Use only the committed admission on this host. A second start is refused."""
    from inequality_mechanisms.audits.p05a_launch_readiness import launch_readiness

    _check(sys.flags.isolated and sys.dont_write_bytecode, "Use isolated -I -B")
    _check(not os.path.lexists(job_path()), "This host has a timing job already")
    spec = budget(repo)
    ready = launch_readiness(repo, TIMING_ID)
    _check(
        ready["decision"] == "ready"
        and not ready["blockers"]
        and ready.get("resource_mode") == MODE
        and ready["registry_status"] == "admitted"
        and ready["verified_predecessor_locks"] == 36
        and list(ready["shape"]) == [65, 32, 512]
        and ready["registered_root"] == spec["destination"]
        and not os.path.lexists(repo / spec["destination"]),
        f"Admission held: {ready}",
    )
    probe_monitor()
    # Each fresh driver inherits file and CPU limits. The numerical worker
    # sets its tighter dedicated limits before consuming its ticket.
    for which, cap in (
        (resource.RLIMIT_CPU, 21600),
        (resource.RLIMIT_FSIZE, 32 * 1024**2 + 4100),
    ):
        soft, hard = resource.getrlimit(which)
        _check(
            all(n == resource.RLIM_INFINITY or n >= cap for n in (soft, hard)),
            "Insufficient inherited resource limits",
        )
        resource.setrlimit(which, (cap, cap))
    return _supervise(
        repo, job_path(), TIMING_ID, ready["source_revision"], time.monotonic()
    )
