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
from collections.abc import Mapping
from pathlib import Path
from typing import Any, BinaryIO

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
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import _bytes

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
    return load_admitted_diagnostic_scope(repo, ticket["run_id"], read_only=reads_seal)


def _emit_frame(report: Mapping[str, Any], limit: int) -> None:
    body = _bytes(report)
    if len(body) > min(MAX_FRAME_BYTES, limit) - HEADER.size:
        raise ValueError("P05A worker result exceeds the capture allowance")
    sys.stdout.buffer.write(HEADER.pack(len(body)))
    sys.stdout.buffer.write(body)
    sys.stdout.buffer.flush()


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
    _cap(resource.RLIMIT_CPU, budget)
    _cap(resource.RLIMIT_FSIZE, capture)
    executable = worker_source_revision(repo, ticket["verifier_revision"])
    if role == "phase" and executable != ticket["source_revision"]:
        raise ValueError("P05A worker source differs from its attempt")
    scope = _registered_scope(repo, ticket)
    report: dict[str, Any] = {
        "schema": WORKER_SCHEMA,
        "role": role,
        "pid": os.getpid(),
        "config_sha256": ticket["config_sha256"],
        "verifier_revision": executable,
    }
    if role == "phase":
        phase = ticket["attempt"]["phase"]
        events: list[dict[str, Any]] = []
        shards, science = run_admitted_diagnostic(scope, phase, emit=events.append)
        report.update(
            phase=phase,
            attempt_sha256=ticket["attempt"]["binding_sha256"],
            contract_sha256=scope.contracts[phase].digest,
            science_sha256=science,
            events=events,
            shards={key: data.decode("utf-8") for key, data in shards.items()},
        )
        _emit_frame(report, capture)
        # Remain a real metered child through publication. EOF means the
        # supervisor stopped before the phase could finish.
        if control.read(1) != CONTINUE:
            os.kill(os.getpid(), signal.SIGTERM)
        return 0
    supplied_size = HEADER.unpack(control.read(HEADER.size))[0]
    if not 0 < supplied_size <= min(ticket["input_bytes"], MAX_FRAME_BYTES):
        raise ValueError("P05A independent readback input exceeds its allowance")
    supplied = read_frame(control.read(supplied_size))
    report["digests"] = {}
    report["proof_events"] = {}
    for phase in PHASES:
        item = supplied[phase]
        proofs: list[dict[str, Any]] = []
        report["digests"][phase] = verify_admitted_diagnostic(
            scope,
            phase,
            {key: data.encode("utf-8") for key, data in item["shards"].items()},
            events=item["events"],
            emit=proofs.append,
        )
        report["proof_events"][phase] = proofs
    _emit_frame(report, capture)
    return 0
