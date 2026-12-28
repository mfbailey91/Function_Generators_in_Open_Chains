"""Fresh interpreter for admitted diagnostic math, with no archive write authority."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import resource
import signal
import stat
import struct
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any, BinaryIO

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MONITORED_IDS,
    mode_for,
)
from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run
from inequality_mechanisms.audits.v4_production_guard import (
    ProductionSourceError,
    _assert_no_symlink_components,
    _duplicate_safe_json,
)
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    AdmittedDiagnosticScope,
    load_admitted_diagnostic_scope,
    run_admitted_diagnostic,
    verify_admitted_diagnostic,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    V6_ID,
    monitored_timing_caps,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import _bytes
from inequality_mechanisms.search.timed_paths_streaming import timing_progress

PHASES = ("generation", "independent_replay")
FAMILIES = ("primary", "timed")
HEADER = struct.Struct("!I")
WORKER_SCHEMA = "planar.paths.p05a.worker.v1"
MAX_CONTROL_BYTES = 4096
MAX_FRAME_BYTES = 32 << 20
CONTINUE = b"\x01"
_BOOTSTRAP = (
    "import sys; sys.path.insert(0, sys.argv[1]); "
    "from inequality_mechanisms.experiments.planar_paths.p05a_worker import main; "
    "raise SystemExit(main())"
)


_EXECUTABLE_INPUTS = ("src", "scripts", "pyproject.toml")


def worker_source_revision(repo: Path, expected: str | None = None) -> str:
    """Bind every executable input the fresh interpreter can load to Git bytes."""

    def git(*args: str) -> bytes:
        return subprocess.check_output(["git", *args], cwd=repo)

    source = git("rev-parse", "HEAD").decode().strip()
    if expected is not None and source != expected:
        raise ProductionSourceError("P05A worker executable revision changed")
    algorithm = git("rev-parse", "--show-object-format").decode().strip()
    tree = git("ls-tree", "-r", "-z", source, "--", *_EXECUTABLE_INPUTS)
    if not tree:
        raise ProductionSourceError("P05A worker executable tree is absent")
    for entry in tree.rstrip(b"\0").split(b"\0"):
        metadata, name = entry.split(b"\t", 1)
        mode, kind, oid = metadata.split()
        if kind != b"blob" or mode not in (b"100644", b"100755"):
            raise ProductionSourceError(
                "P05A worker executable tree has a nonregular member"
            )
        file = repo / os.fsdecode(name)
        _assert_no_symlink_components(repo, file, label="P05A executable source")
        fd = os.open(file, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise ProductionSourceError(
                    f"P05A executable input is nonregular: {file.name}"
                )
            digest = hashlib.new(algorithm, usedforsecurity=False)
            digest.update(f"blob {info.st_size}\0".encode())
            while block := stream.read(1024 * 1024):
                digest.update(block)
        if digest.hexdigest().encode() != oid:
            raise ProductionSourceError(
                f"P05A executable input differs from Git: {os.fsdecode(name)}"
            )
    extra = git("ls-files", "-z", "--others", "--", *_EXECUTABLE_INPUTS)
    for value in extra.rstrip(b"\0").split(b"\0") if extra else ():
        additional = Path(os.fsdecode(value))
        if not (
            additional.parent.name == "__pycache__" and additional.suffix == ".pyc"
        ):
            raise ProductionSourceError(
                f"P05A executable input is untracked: {additional}"
            )
    if git("rev-parse", "HEAD").decode().strip() != source:
        raise ProductionSourceError("P05A worker source changed during inspection")
    return source


def worker_command(repo: Path) -> tuple[str, ...]:
    """Pin imports to the guarded checkout in a new isolated interpreter."""
    return sys.executable, "-I", "-B", "-c", _BOOTSTRAP, str(repo / "src"), str(repo)


def chunk_ids(phase: str) -> frozenset[str]:
    return frozenset(f"{phase}/{name}" for name in FAMILIES)


def read_frame(data: bytes) -> dict[str, Any]:
    report = json.loads(data)
    if (
        type(report) is not dict
        or len(data) > MAX_FRAME_BYTES
        or _bytes(report) != data
    ):
        raise ValueError("P05A worker frame is noncanonical")
    return report


def _read_ticket(stream: BinaryIO) -> dict[str, Any]:
    data = stream.readline(MAX_CONTROL_BYTES + 1)
    if not data.endswith(b"\n") or len(data) > MAX_CONTROL_BYTES:
        raise ValueError("P05A worker requires a bounded control ticket")
    return read_frame(data)


def _cap(kind: int, granted: int) -> None:
    if type(granted) is not int or granted <= 0:
        raise ValueError("P05A worker requires a positive kernel limit")
    _, hard = resource.getrlimit(kind)
    enforced = granted if hard == resource.RLIM_INFINITY else min(granted, hard)
    resource.setrlimit(kind, (enforced, enforced))


def _registered_scope(repo: Path, ticket: Mapping[str, Any]) -> AdmittedDiagnosticScope:
    reads_seal = ticket["role"] == "readback"
    admission = inspect_p05a_run(repo, ticket["run_id"])
    if admission.status != "admitted" or admission.config is None:
        raise ValueError("P05A worker requires a committed admitted run")
    if ticket["config_sha256"] != admission.config.sha256:
        raise ValueError("P05A worker ticket differs from its admitted config")
    if not reads_seal:
        root = repo / admission.registered_root
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            current = os.fstat(fd)
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                ledger = _duplicate_safe_json(root / "resume.json")
            else:
                raise ValueError("P05A phase worker requires its live exclusive writer")
        finally:
            os.close(fd)
        active = ledger["p05a"]["attempts"][-1]
        if (
            not stat.S_ISDIR(current.st_mode)
            or active["receipt"] is not None
            or active["request"] != ticket["attempt"]
            or active["request"]["archive_root_inode"]
            != [current.st_dev, current.st_ino]
            or ledger["identity"]["source_revision"] != ticket["source_revision"]
            or ledger["identity"]["config_digest"] != admission.config.sha256
        ):
            raise ValueError("P05A worker is outside the current locked reservation")
    return load_admitted_diagnostic_scope(
        repo, ticket["run_id"], read_only=reads_seal, _worker_ticket=ticket
    )


def _emit_frame(report: Mapping[str, Any], limit: int) -> None:
    body = _bytes(report)
    if len(body) > min(MAX_FRAME_BYTES, limit) - HEADER.size:
        raise ValueError("P05A worker result exceeds the capture allowance")
    sys.stdout.buffer.write(HEADER.pack(len(body)))
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


class _WorkerEvents:
    """Keep the final wire bounded, with independent, lossy progress snapshots."""

    def __init__(self, scope: AdmittedDiagnosticScope, capture: int) -> None:
        self._remaining = min(capture, MAX_FRAME_BYTES) - HEADER.size
        self._monitored = scope.monitor_path is not None
        self._proof_limits = scope.reader_proof_limits if scope.read_only else None
        self._cells = self._relaxations = 0
        self._last = 0.0
        self._state: dict[str, Any] = {}
        self.events: list[dict[str, Any]] = []

    def observe(self, values: dict[str, Any]) -> None:
        if not self._monitored:
            return
        from .p05a_bounded_timing import progress

        stage = values.get("stage") or values.get("phase") or values.get("event")
        changed = stage != self._state.get("stage") or values.get(
            "stage_id"
        ) != self._state.get("stage_id")
        if changed:
            self._state.pop("tick", None)
            self._state.pop("stage_id", None)
        if values.get("arm_id") and (
            values["arm_id"] != self._state.get("arm_id")
            or values.get("domain") != self._state.get("domain")
            or values.get("policy") != self._state.get("policy")
        ):
            self._state.clear()
            changed = True
        self._state["stage"] = stage
        for field in (
            "stage_id",
            "arm_id",
            "domain",
            "policy",
            "tick",
            "diagnostic_phase",
        ):
            if field in values:
                self._state[field] = values[field]
        details = values.get("details", values)
        if not isinstance(details, Mapping):
            details = values
        for field, counter in (
            ("evaluated_cells", "duration_cells_evaluated_cumulative"),
            ("attempted_relaxations", "attempted_relaxations_cumulative"),
        ):
            if counter in details or field in details:
                self._state[field] = details.get(counter, details.get(field))
        now = time.monotonic()
        if changed or now - self._last >= 10:
            progress(**self._state, worker_cpu_seconds=time.process_time())
            self._last = now

    def collect(self, event: dict[str, Any]) -> None:
        self._remaining -= len(_bytes(event))
        if self._remaining < 0:
            raise ValueError("P05A event stream exceeds the worker frame")
        if self._proof_limits and event.get("event") == "p05a_timing_proof":
            self._cells += event["evaluated_cells"]
            self._relaxations += event["attempted_relaxations"]
            if (
                self._cells > self._proof_limits["max_transition_cells"]
                or self._relaxations > self._proof_limits["max_relaxations"]
            ):
                raise ValueError("P05A sealed reader exceeded its proof work")
        self.observe(event)
        self.events.append(event)


def _report_failure(path: Path, exc: Exception) -> None:
    """Preserve latest available counters when the final science frame is lost."""
    from .p05a_bounded_timing import _read, _write

    row: dict[str, Any] = {}
    with suppress(OSError, ValueError):
        saved = _read(path)
        if saved.get("pid") == os.getpid():
            row = saved
    row.update(
        pid=os.getpid(),
        monotonic=time.monotonic(),
        worker_cpu_seconds=time.process_time(),
        error=type(exc).__name__,
        reason=str(exc)[:512],
    )
    _write(path, row)


@contextmanager
def _supervised_lifetime(ticket: Mapping[str, Any]) -> Iterator[None]:
    """Do not let a separately sessioned worker outlive its driver or observer."""
    run_id = ticket["run_id"]
    if run_id not in MONITORED_IDS:
        if "resource_mode" in ticket:
            raise ValueError("P05A worker mode outside a monitored admission")
        yield
        return
    from .p05a_bounded_timing import bind_progress, job_path, require_worker_monitor

    path = Path(ticket["progress_path"])
    if (
        ticket.get("resource_mode") != mode_for(run_id)
        or path != job_path(run_id) / "worker_progress.json"
    ):
        raise ValueError("P05A monitored job destination differs")
    status = require_worker_monitor(path, run_id)
    role = "verify" if ticket["role"] == "readback" else ticket["attempt"]["phase"]
    if status["role"] != role or status["source_revision"] != ticket["source_revision"]:
        raise ValueError("P05A monitored worker dispatch differs")
    if run_id in (V6_ID, SPATIAL_ID):
        bind_progress(path, run_id, expected=status)
    done = threading.Event()

    def check_parent() -> None:
        while not done.wait(0.25):
            try:
                # Never time a file read in this background thread. The
                # numerical thread may hold the GIL across both snapshots.
                # The independent phase driver enforces heartbeat freshness.
                if os.getppid() != status["driver_pid"]:
                    raise ValueError("P05A worker lost its phase driver")
                os.kill(status["pid"], 0)
            except Exception as exc:
                try:
                    _report_failure(path, exc)
                finally:
                    # The numerical thread can be inside a long native call.
                    os._exit(75)

    guard = threading.Thread(target=check_parent, daemon=True)
    guard.start()
    try:
        yield
    except Exception as exc:
        with suppress(Exception):
            _report_failure(path, exc)
        raise
    finally:
        done.set()
        guard.join()


def _check_monitored_ticket(ticket: Mapping[str, Any]) -> None:
    run_id = ticket["run_id"]
    if run_id != SPATIAL_ID or ticket.get("resource_mode") != mode_for(run_id):
        raise ValueError("P05A requires a fresh monitored spatial ticket")
    phase = "verify" if ticket["role"] == "readback" else ticket["attempt"]["phase"]
    limits = monitored_timing_caps(run_id).phase(phase)
    if ticket["role"] == "phase" and (
        phase not in PHASES
        or ticket["attempt"].get("kind") != "initial"
        or ticket["attempt"].get("cpu_cap_microseconds")
        != limits.aggregate_cpu_seconds * 1_000_000
    ):
        raise ValueError("P05A spatial worker requires a single initial reservation")
    if (
        type(ticket["worker_cpu_seconds"]) is not int
        or ticket["worker_cpu_seconds"] != limits.worker_cpu_seconds
    ):
        raise ValueError("P05A numerical worker CPU ticket differs from role")


def main() -> int:
    """Consume only a supervisor control ticket and emit one bounded result."""
    repo = Path(sys.argv[2]).resolve(strict=True)
    if Path(__file__).resolve() != repo / "src" / Path(
        *__name__.split(".")
    ).with_suffix(".py"):
        raise ValueError("P05A worker must run the source of its admitted checkout")
    control = sys.stdin.buffer
    ticket = _read_ticket(control)
    if (
        ticket.get("schema") != WORKER_SCHEMA
        or ticket.get("parent_pid") != os.getppid()
    ):
        raise ValueError("P05A worker has no live supervisor ticket")
    role = ticket["role"]
    if role == "phase" and not stat.S_ISFIFO(os.fstat(0).st_mode):
        raise ValueError("P05A phase worker requires the supervisor control pipe")
    if role not in ("phase", "readback"):
        raise ValueError("P05A worker role is not admitted")
    budget, capture = ticket["worker_cpu_seconds"], ticket["capture_bytes"]
    if ticket["run_id"] in MONITORED_IDS:
        _check_monitored_ticket(ticket)
    _cap(resource.RLIMIT_CPU, budget)
    _cap(resource.RLIMIT_FSIZE, capture)
    with _supervised_lifetime(ticket):
        return _run(repo, ticket, control)


def _check_frame_monitor(scope: AdmittedDiagnosticScope) -> None:
    if scope.monitor_path is not None:
        from .p05a_bounded_timing import require_bound_progress

        require_bound_progress(scope.monitor_path)


def _run(repo: Path, ticket: Mapping[str, Any], control: BinaryIO) -> int:
    role, capture = ticket["role"], ticket["capture_bytes"]
    executable = worker_source_revision(repo, ticket["verifier_revision"])
    if role == "phase" and executable != ticket["source_revision"]:
        raise ValueError("P05A worker source differs from its attempt")
    scope = _registered_scope(repo, ticket)
    stream = _WorkerEvents(scope, capture)
    if scope.monitor_path is not None:
        timing_progress.set(stream.observe)
    report: dict[str, Any] = {
        "schema": WORKER_SCHEMA,
        "role": role,
        "pid": os.getpid(),
        "config_sha256": ticket["config_sha256"],
        "verifier_revision": executable,
    }
    if role == "phase":
        phase = ticket["attempt"]["phase"]
        stream.observe({"stage": "primary", "diagnostic_phase": phase})
        shards, science = run_admitted_diagnostic(scope, phase, emit=stream.collect)
        report.update(
            phase=phase,
            attempt_sha256=ticket["attempt"]["binding_sha256"],
            contract_sha256=scope.contracts[phase].digest,
            science_sha256=science,
            events=stream.events,
            shards={key: data.decode("utf-8") for key, data in shards.items()},
        )
        stream.observe({"stage": "publishing"})
        _check_frame_monitor(scope)
        _emit_frame(report, capture)
        # Remain a real metered child through publication. EOF means the
        # supervisor stopped before the phase could finish.
        if control.read(1) != CONTINUE:
            os.kill(os.getpid(), signal.SIGTERM)
        _check_frame_monitor(scope)
        return 0
    supplied_size = HEADER.unpack(control.read(HEADER.size))[0]
    if not 0 < supplied_size == ticket["input_bytes"] <= MAX_FRAME_BYTES:
        raise ValueError("P05A independent readback input exceeds its allowance")
    supplied = read_frame(control.read(supplied_size))
    if control.read(1) or set(supplied) != set(PHASES):
        raise ValueError("P05A independent reader input has an invalid roster or tail")
    report["digests"] = {}
    report["proof_events"] = {}
    for phase in PHASES:
        item = supplied[phase]
        stream.events = []
        stream.observe({"stage": "seal_verification", "diagnostic_phase": phase})
        report["digests"][phase] = verify_admitted_diagnostic(
            scope,
            phase,
            {key: data.encode("utf-8") for key, data in item["shards"].items()},
            events=item["events"],
            emit=stream.collect,
        )
        report["proof_events"][phase] = stream.events
    stream.observe({"stage": "reader_complete"})
    _check_frame_monitor(scope)
    _emit_frame(report, capture)
    return 0
