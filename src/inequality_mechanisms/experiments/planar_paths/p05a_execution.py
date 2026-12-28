"""Supervised launch and replay of exact registered P05A diagnostic phases."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import resource
import signal
import subprocess
import tempfile
import time
from collections.abc import Callable, Iterator, Mapping
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, BinaryIO, Literal, cast

from inequality_mechanisms.audits.p05a_monitored_admission import is_monitored, mode_for
from inequality_mechanisms.audits.p05a_qualification import digest
from inequality_mechanisms.audits.planar_p05a import (
    P05A_SOFTWARE_QUALIFICATION_ID,
    _campaign_inputs,
    inspect_p05a_run,
    load_p05a_diagnostic_admission,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    LifecycleMeter,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
    ObserverLost,
    effective_rss_stop,
    measured_stop,
    numerical_worker_environment,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID,
    V5_ID,
    V6_ID,
    MonitoredPhaseCaps,
    monitored_timing_caps,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    _MANIFEST,
    AttemptRequest,
    MeterReceipt,
    Phase,
    RecoveryWriter,
    SealedPackage,
    _bytes,
    _decode_receipt,
    _verified_phase_attempt,
    eligible_p05a_readback,
    finish_interrupted_p05a_seal,
    open_p05a_writer,
    verify_sealed_p05a,
)
from inequality_mechanisms.experiments.planar_paths.p05a_supervisor import (
    SupervisorKey,
)
from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
    CONTINUE,
    HEADER,
    MAX_CONTROL_BYTES,
    MAX_FRAME_BYTES,
    PHASES,
    WORKER_SCHEMA,
    chunk_ids,
    read_frame,
    worker_command,
    worker_source_revision,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    _cpu,
    _rss_monitor,
    _rss_peak,
)

_DIGEST = re.compile(r"[0-9a-f]{64}")
_PHASE_RECEIPT = "p05a_diagnostic_phase_receipt"
_SEAL_REASON = "generation and independent replay agree"


class DiagnosticPublicationInterrupted(RuntimeError):
    """A supervised phase was interrupted after a durable publication."""


@dataclass(frozen=True, slots=True)
class DiagnosticPhaseReceipt:
    identity: ProductionIdentity
    attempt: AttemptRequest
    meter: MeterReceipt
    science_sha256: str | None
    sealed: bool
    observed_lifecycle: Mapping[str, int] | None = None


def _phase_record(
    authority: DurableSupervisor, request: AttemptRequest, work_digest: str
) -> tuple[str, list[Mapping[str, Any]]]:
    events = list(authority.events_for(request))
    receipts = [event for event in events if event.get("event") == _PHASE_RECEIPT]
    science = receipts[0].get("science_sha256") if len(receipts) == 1 else None
    if (
        not isinstance(science, str)
        or not _DIGEST.fullmatch(science)
        or receipts[0].get("phase") != request.phase
        or receipts[0].get("attempt_sha256") != request.binding_sha256
        or receipts[0].get("work_contract_sha256") != work_digest
    ):
        raise ProductionResumeError(
            "P05A phase lacks its exact metered science receipt"
        )
    return science, [item for item in events if item.get("event") != _PHASE_RECEIPT]


@contextmanager
def _control_pipe() -> Iterator[tuple[BinaryIO, BinaryIO]]:
    receiver, sender = os.pipe()
    with os.fdopen(receiver, "rb", buffering=0) as reader:
        with os.fdopen(sender, "wb", buffering=0) as writer:
            yield reader, writer


def _monitor_ticket(
    config: Mapping[str, Any], authority: DurableSupervisor
) -> dict[str, str]:
    if not is_monitored(config):
        return {}
    return {
        "resource_mode": config["resource_mode"],
        "progress_path": str(authority.path.parent / "worker_progress.json"),
    }


def _ticket(
    role: str,
    run_id: str,
    identity: ProductionIdentity,
    *,
    cpu_seconds: int,
    capture_bytes: int,
    verifier_revision: str,
    **extra: Any,
) -> bytes:
    data = _bytes(
        {
            "schema": WORKER_SCHEMA,
            "role": role,
            "run_id": run_id,
            "parent_pid": os.getpid(),
            "source_revision": identity.source_revision,
            "config_sha256": identity.config_digest,
            "worker_cpu_seconds": cpu_seconds,
            "capture_bytes": capture_bytes,
            "verifier_revision": verifier_revision,
        }
        | extra
    )
    if len(data) > MAX_CONTROL_BYTES:
        raise ProductionResumeError("P05A control ticket exceeds its fixed bound")
    return data


def _frame_available(stream: BinaryIO, limit: int) -> dict[str, Any] | None:
    fd = stream.fileno()
    size = os.fstat(fd).st_size
    if size < HEADER.size:
        return None
    (length,) = HEADER.unpack(os.pread(fd, HEADER.size, 0))
    if not 0 < length <= min(limit, MAX_FRAME_BYTES) - HEADER.size:
        raise ProductionResumeError("P05A worker capture exceeds its registered cap")
    if size > HEADER.size + length:
        raise ProductionResumeError("P05A worker emitted trailing output")
    if size == HEADER.size + length:
        return read_frame(os.pread(fd, length, HEADER.size))
    return None


def _await_phase(stream: BinaryIO, limit: int, child: Future[int]) -> dict[str, Any]:
    while not child.done():
        ready = _frame_available(stream, limit)
        if ready is not None:
            return ready
        time.sleep(0.01)
    raise ProductionResumeError(
        f"P05A worker exited before publication ({child.result()})"
    )


def _phase_result(
    report: Mapping[str, Any],
    request: AttemptRequest,
    identity: ProductionIdentity,
    work_digest: str,
) -> tuple[str, dict[str, bytes], list[Mapping[str, Any]]]:
    science = report.get("science_sha256")
    shards, events = report.get("shards"), report.get("events")
    if (
        report.get("schema") != WORKER_SCHEMA
        or report.get("role") != "phase"
        or report.get("phase") != request.phase
        or report.get("attempt_sha256") != request.binding_sha256
        or report.get("config_sha256") != identity.config_digest
        or report.get("verifier_revision") != identity.source_revision
        or report.get("contract_sha256") != work_digest
        or type(report.get("pid")) is not int
        or report["pid"] <= 0
        or not isinstance(science, str)
        or not _DIGEST.fullmatch(science)
        or type(shards) is not dict
        or shards.keys() != chunk_ids(request.phase)
        or any(type(item) is not str for item in shards.values())
        or type(events) is not list
        or any(type(item) is not dict for item in events)
    ):
        raise ProductionResumeError(
            "P05A worker result differs from the admitted attempt"
        )
    return (
        science,
        {name: body.encode("utf-8") for name, body in shards.items()},
        events,
    )


def _require_driver_observer() -> None:
    from .p05a_bounded_timing import driver_observer_failure

    reason = driver_observer_failure(force=True)
    if reason is not None:
        raise ObserverLost(reason)


def _metered_phase(
    repo: Path,
    run_id: str,
    config: Mapping[str, Any],
    writer: RecoveryWriter,
    authority: DurableSupervisor,
    request: AttemptRequest,
    root: Path,
    predecessor: str | None,
    after_publication: Callable[[str], None] | None,
) -> DiagnosticPhaseReceipt:
    rehearsal_caps = None
    if run_id == P05A_SOFTWARE_QUALIFICATION_ID:
        from .p05a_bounded_timing import _DRIVER_OBSERVER

        if _DRIVER_OBSERVER is not None:
            # The isolated native rehearsal exercises the live CPU observer
            # with its own smaller allocations. No scientific ID is needed.
            limits = config["limits"]
            rehearsal_caps = MonitoredPhaseCaps(
                limits["aggregate_cpu_seconds"],
                limits["worker_cpu_seconds"],
                config["worker_wall_seconds"][request.phase],
                limits["supervisor_cpu_seconds"],
                limits["termination_margin_seconds"],
            )
    meter = AttemptMeter(authority, request, root, rehearsal_caps=rehearsal_caps)
    capture = min(MAX_FRAME_BYTES, config["recovery_limits"]["temporary_bytes"])
    ticket = _ticket(
        "phase",
        run_id,
        writer.identity,
        cpu_seconds=min(
            math.ceil(request.cpu_cap_microseconds / 1_000_000),
            config["limits"]["worker_cpu_seconds"],
        ),
        capture_bytes=capture,
        verifier_revision=writer.identity.source_revision,
        attempt=asdict(request),
        **_monitor_ticket(config, authority),
    )
    failure: Exception | None = None
    science: str | None = None
    events: list[Mapping[str, Any]] = []
    with (
        tempfile.TemporaryFile(dir=authority.path.parent) as output,
        _control_pipe() as (reader, sender),
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        sender.write(ticket)
        child = pool.submit(
            meter.run,
            worker_command(repo),
            cwd=repo,
            stdin=reader,
            stdout=output,
            stderr=subprocess.DEVNULL,
            wall_seconds=config["worker_wall_seconds"][request.phase],
        )
        try:
            response = _await_phase(output, capture, child)
            science, shards, events = _phase_result(
                response,
                request,
                writer.identity,
                digest(config["timing_work"][request.phase]),
            )
            worker_source_revision(repo, writer.identity.source_revision)
            if predecessor is not None and science != predecessor:
                raise ProductionResumeError(
                    "P05A independent replay science differs from generation"
                )
            for name, data in sorted(shards.items()):
                meter.require_observer()
                if name in writer.missing_shards:
                    writer.publish(name, data)
                    if after_publication is not None:
                        after_publication(name)
                elif name in writer.unverified_shards:
                    writer.revalidate_retained(name, data)
                else:
                    raise ProductionResumeError(
                        "P05A phase would replace a verified shard"
                    )
            meter.require_observer()
            sender.write(CONTINUE)
        except Exception as exc:
            failure = exc
        finally:
            sender.close()
        try:
            code: int | None = child.result()
        except ObserverLost as exc:
            # The observer failed after debit but before Popen. The meter
            # remains usable and must settle the parent charge exactly once.
            code = None
            failure = exc
        for item in events:
            meter.observe(item)
        if failure is None and code == 0:
            meter.observe(
                {
                    "event": _PHASE_RECEIPT,
                    "phase": request.phase,
                    "attempt_sha256": request.binding_sha256,
                    "science_sha256": science,
                    "worker_pid": response["pid"],
                    "work_contract_sha256": response["contract_sha256"],
                }
            )
        receipt = meter.finish(interrupted=failure is not None)
        writer.settle_attempt()
    if failure is not None and not isinstance(
        failure, DiagnosticPublicationInterrupted
    ):
        if receipt.status != "censored":
            raise failure
    complete = failure is None and code == 0 and receipt.status == "completed"
    if complete and request.phase == "independent_replay":
        _require_driver_observer()
        writer.seal("completed", _SEAL_REASON)
    return DiagnosticPhaseReceipt(
        writer.identity,
        request,
        receipt,
        science if complete else None,
        complete and request.phase == "independent_replay",
    )


def execute_diagnostic_phase(
    repo: Path,
    run_id: str,
    authority: DurableSupervisor,
    phase: Phase,
    *,
    expected_identity: ProductionIdentity | None = None,
    after_publication: Callable[[str], None] | None = None,
) -> DiagnosticPhaseReceipt:
    """Run one exact registered phase with source-owned worker and custody."""
    if phase not in PHASES or (expected_identity is None and phase != "generation"):
        raise ProductionResumeError("P05A replay requires the exact generated identity")
    lifecycle = LifecycleMeter()
    repo = repo.resolve(strict=True)
    run, config = load_p05a_diagnostic_admission(repo, run_id)
    if is_monitored(config):
        from .p05a_bounded_timing import require_active_supervisor

        if run_id != SPATIAL_ID or config["resource_mode"] != mode_for(run_id):
            raise RunAdmissionError("Historical P05A writers are closed")
        require_active_supervisor(authority, phase, run_id)
    if authority.path.is_relative_to(repo):
        raise ProductionResumeError(
            "P05A authority must be outside the admitted checkout"
        )
    root = repo / run.registered_root
    worker_source_revision(
        repo, expected_identity.source_revision if expected_identity else None
    )
    if (
        expected_identity is not None
        and phase == "independent_replay"
        and os.path.lexists(root / _MANIFEST)
    ):
        recovered: list[DiagnosticPhaseReceipt] = []

        def confirm_paid_replay(package: SealedPackage) -> None:
            _require_driver_observer()
            if package.status != "completed":
                raise ProductionResumeError("P05A cannot finish a censored replay")
            records = _sealed_phase_records(package, authority, config)
            generation = records["generation"][1]
            replay = records["independent_replay"][1]
            request, meter = _package_phase_attempt(package, "independent_replay")
            recovered.append(
                _paid_replay(package.identity, request, meter, generation, replay)
            )

        finish_interrupted_p05a_seal(
            repo,
            run_id,
            expected_identity=expected_identity,
            read_meter=authority.read_meter,
            supervisor=authority,
            before_finalize=confirm_paid_replay,
        )
        return replace(recovered[0], observed_lifecycle=lifecycle.summary(()))
    _require_driver_observer()
    with open_p05a_writer(
        repo,
        run_id,
        supervisor=authority,
        read_meter=authority.read_meter,
        expected_identity=expected_identity,
    ) as writer:
        predecessor = None
        if phase == "independent_replay":
            completed, _ = writer.verified_phase_attempt(
                "generation", chunk_ids("generation")
            )
            predecessor, _ = _phase_record(
                authority, completed, digest(config["timing_work"]["generation"])
            )
        if not chunk_ids(phase) & (
            set(writer.missing_shards) | writer.unverified_shards
        ):
            if phase != "independent_replay" or predecessor is None:
                raise ProductionResumeError("P05A phase is already complete")
            request, meter = writer.verified_phase_attempt(phase, chunk_ids(phase))
            science, _ = _phase_record(
                authority, request, digest(config["timing_work"][phase])
            )
            paid = _paid_replay(writer.identity, request, meter, predecessor, science)
            _require_driver_observer()
            writer.seal("completed", _SEAL_REASON)
            return replace(paid, observed_lifecycle=lifecycle.summary(()))
        retry = bool(writer.phase_attempts(phase))
        allowance = {
            "generation": "generation_cpu_seconds",
            "independent_replay": "replay_cpu_seconds",
        }
        seconds = config["allowance"][
            "retry_cpu_seconds" if retry else allowance[phase]
        ]
        _require_driver_observer()
        request = writer.begin_attempt(
            seconds * 1_000_000, phase=phase, kind="retry" if retry else "initial"
        )
        result = _metered_phase(
            repo,
            run_id,
            config,
            writer,
            authority,
            request,
            root,
            predecessor,
            after_publication,
        )

    return replace(result, observed_lifecycle=lifecycle.summary((result.meter,)))


def _paid_replay(
    identity: ProductionIdentity,
    request: AttemptRequest,
    meter: MeterReceipt,
    generation: str,
    replay: str,
) -> DiagnosticPhaseReceipt:
    if generation != replay:
        raise ProductionResumeError(
            "P05A independent replay science differs from generation"
        )
    return DiagnosticPhaseReceipt(identity, request, meter, replay, True)


@dataclass(frozen=True, slots=True)
class DiagnosticReadback:
    package: SealedPackage
    science_sha256: str
    accounting_key: str
    measurement: Mapping[str, Any]


def _readback_key(run_id: str, identity: ProductionIdentity) -> str:
    return hashlib.sha256(
        _bytes({"run_id": run_id, "identity": asdict(identity)})
    ).hexdigest()


def _saved_diagnostic(
    repo: Path, run_id: str, authority: DurableSupervisor
) -> tuple[SupervisorKey, ProductionIdentity] | None:
    if authority.path.is_relative_to(repo.resolve(strict=True)):
        raise ProductionResumeError("P05A receipt authority must be external")
    inputs = _campaign_inputs(inspect_p05a_run(repo, run_id))
    saved = authority.diagnostic_identity(inputs.campaign_id)
    if saved is not None:
        _, identity = saved
        if (
            inputs.campaign_id != identity.campaign_id
            or inputs.config_digest != identity.config_digest
            or inputs.bank_digest != identity.bank_digest
            or inputs.task_digest != identity.task_digest
        ):
            raise ProductionResumeError("P05A authority records a different admission")
    return saved


def saved_diagnostic_identity(
    repo: Path, run_id: str, authority: DurableSupervisor
) -> ProductionIdentity | None:
    """Return the original admitted identity even after loss of CLI output."""
    saved = _saved_diagnostic(repo, run_id, authority)
    return None if saved is None else saved[1]


def recover_diagnostic_receipt(
    repo: Path,
    run_id: str,
    authority: DurableSupervisor,
    receipt_for: Literal["identity", "generation", "independent_replay", "verify"],
) -> Mapping[str, Any]:
    """Retrieve authenticated external records without starting numerical work."""
    saved = _saved_diagnostic(repo, run_id, authority)
    if saved is None:
        raise ProductionResumeError("P05A has no authenticated diagnostic identity")
    key, identity = saved
    if receipt_for == "identity":
        return {"identity": asdict(identity)}
    if receipt_for == "verify":
        accounting_key = _readback_key(run_id, identity)
        read = authority.readback_reservation(accounting_key)
        if read is None:
            raise ProductionResumeError("P05A has no sealed verification reservation")
        measurement = read["receipt"]
        if measurement is None:
            raise ProductionResumeError("P05A sealed verification spending is unknown")
        manifest_digest = read.get("manifest_sha256")
        if read.get("custody") != asdict(key) or manifest_digest != measurement.get(
            "manifest_sha256"
        ):
            raise ProductionResumeError("P05A readback receipt differs from its seal")
        return {
            "identity": asdict(identity),
            "accounting_key": accounting_key,
            "manifest_sha256": manifest_digest,
            "science_sha256": measurement.get("science_sha256"),
            "measurement": measurement,
        }
    history = authority.history(key)
    if not history:
        raise ProductionResumeError("P05A has no authenticated phase history")
    requests = [
        AttemptRequest(**row)
        for event in history
        if event.kind == "reserve"
        and (row := json.loads(event.record))["phase"] == receipt_for
    ]
    if not requests:
        raise ProductionResumeError("P05A phase has no authenticated reservation")
    request = requests[-1]
    receipts = [
        _decode_receipt(row)
        for event in history
        if event.kind == "settle"
        and (row := json.loads(event.record))["attempt_id"] == request.attempt_id
    ]
    if len(receipts) != 1:
        raise ProductionResumeError("P05A phase spending is unknown")
    meter = receipts[0]
    science = None
    if meter.status == "completed":
        _, config = load_p05a_diagnostic_admission(repo, run_id, read_only=True)
        science, _ = _phase_record(
            authority, request, digest(config["timing_work"][receipt_for])
        )
    return asdict(
        DiagnosticPhaseReceipt(
            identity,
            request,
            meter,
            science,
            receipt_for == "independent_replay" and history[-1].kind == "finalize",
        )
    )


def reaped_worker(
    authority: DurableSupervisor, receipt: Mapping[str, Any]
) -> tuple[int, float]:
    """Read the single numerical child's wait4 charge, including on censor."""
    if "measurement" in receipt:
        reading = authority.readback_receipt(receipt["accounting_key"])
        if reading is None or _bytes(reading) != _bytes(receipt["measurement"]):
            raise ProductionResumeError("P05A unauthenticated reader usage")
        pid = reading.get("worker_pid")
        usage = reading.get("worker_cpu_microseconds")
        code = reading.get("worker_exit")
        charge = reading
    else:
        request = AttemptRequest(**receipt["attempt"])
        charge = receipt["meter"]
        data = authority.measurements_for(request)
        children = data["children"]
        if (
            len(children) != 1
            or charge["journal_sha256"] != hashlib.sha256(_bytes(data)).hexdigest()
            or charge["binding_sha256"] != request.binding_sha256
            or charge["cpu_microseconds"]
            != data["parent_cpu_microseconds"] + data["children_cpu_microseconds"]
        ):
            raise ProductionResumeError("P05A unauthenticated writer usage")
        child = children[0]
        pid = child["pid"]
        usage = child["cpu_microseconds"]
        code = child["exit"]
    if (
        type(pid) is not int
        or pid <= 0
        or type(usage) is not int
        or not 0 < usage <= charge["cpu_microseconds"]
        or type(code) is not int
        or (charge["status"] == "completed" and code != 0)
    ):
        raise ProductionResumeError("P05A invalid measured worker exit usage")
    return pid, usage / 1_000_000


def _package_phase_attempt(
    package: SealedPackage, phase: Phase
) -> tuple[AttemptRequest, MeterReceipt]:
    return _verified_phase_attempt(
        phase,
        chunk_ids(phase),
        package.attempt_requests,
        package.metered_attempts,
        dict(package.published_by),
        package.retained_verifications,
    )


def _sealed_phase_records(
    package: SealedPackage, authority: DurableSupervisor, config: Mapping[str, Any]
) -> dict[Phase, tuple[list[Mapping[str, Any]], str]]:
    records: dict[Phase, tuple[list[Mapping[str, Any]], str]] = {}
    for name in PHASES:
        phase = cast(Phase, name)
        request, _ = _package_phase_attempt(package, phase)
        science, events = _phase_record(
            authority, request, digest(config["timing_work"][phase])
        )
        records[phase] = (events, science)
    return records


def _sealed_input(
    package: SealedPackage, authority: DurableSupervisor, config: Mapping[str, Any]
) -> tuple[dict[str, Any], dict[str, str]]:
    input_rows: dict[str, Any] = {}
    digests: dict[str, str] = {}
    for phase, (events, science) in _sealed_phase_records(
        package, authority, config
    ).items():
        digests[phase] = science
        input_rows[phase] = {
            "events": events,
            "shards": {
                name: package.read_shard(name).decode("utf-8")
                for name in chunk_ids(phase)
            },
        }
    return input_rows, digests


class _ReadbackLimit(TimeoutError):
    """A monitored readback stopped at a registered resource limit."""

    def __init__(self, message: str, peak: int = 0) -> None:
        super().__init__(message)
        self.sampled_rss = peak


def _check_readback_observer(peak: int, *, force: bool = False) -> None:
    from .p05a_bounded_timing import driver_observer_failure

    reason = driver_observer_failure(force=force)
    if reason is not None:
        raise _ReadbackLimit(reason, peak)


def _watch_readback(
    repo: Path,
    control: BinaryIO,
    output: BinaryIO,
    deadline: float,
    rss_limit: int,
    measured: dict[str, Any] | None = None,
    *,
    run_id: str | None = None,
) -> tuple[int, int]:
    """Supervise the dedicated reader and join it even on an interrupted caller."""
    rss = _rss_monitor()
    rss_limit = effective_rss_stop(rss_limit, run_id=run_id)
    peak = 0
    _check_readback_observer(peak, force=True)
    with subprocess.Popen(
        worker_command(repo),
        cwd=repo,
        stdin=control,
        stdout=output,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=numerical_worker_environment(),
    ) as child:

        def reap(flags: int) -> bool:
            # Popen.poll(), wait() and kill() can all consume the wait status
            # without exposing the direct reader's exit CPU.
            if measured is None:
                # Historical adapters retain the prior poll/wait contract.
                return child.poll() is not None if flags else child.wait() is not None
            waited, status, usage = os.wait4(child.pid, flags)
            if not waited:
                return False
            child.returncode = os.waitstatus_to_exitcode(status)
            if measured is not None:
                measured.update(
                    worker_pid=child.pid,
                    worker_exit=child.returncode,
                    worker_cpu_microseconds=math.ceil(_cpu(usage) * 1e6),
                )
            return True

        try:
            while not reap(os.WNOHANG):
                _check_readback_observer(peak)
                if time.monotonic() >= deadline:
                    raise _ReadbackLimit("P05A readback wall allowance exhausted", peak)
                try:
                    peak = max(peak, rss(os.getpid()) + rss(child.pid))
                except ProcessLookupError:
                    continue
                if peak > rss_limit:
                    raise _ReadbackLimit(
                        "P05A readback observed RSS exceeded its allowance", peak
                    )
                time.sleep(0.01)
        except BaseException:
            if child.returncode is None and not reap(os.WNOHANG):
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    if not reap(os.WNOHANG):
                        os.kill(child.pid, signal.SIGKILL)
                if child.returncode is None:
                    reap(0)
            _check_readback_observer(peak, force=True)
            raise
        _check_readback_observer(peak, force=True)
        if measured is not None and time.monotonic() >= deadline:
            raise _ReadbackLimit("P05A readback wall allowance exhausted", peak)
        if child.returncode:
            raise ProductionResumeError(
                f"P05A sealed verification exited ({child.returncode})"
            )
        return child.pid, peak


@dataclass(frozen=True, slots=True)
class _ReaderFrame:
    ticket: bytes
    body: bytes
    capture: int
    digests: dict[str, str]


def _prepare_readback(
    run_id: str,
    config: Mapping[str, Any],
    package: SealedPackage,
    authority: DurableSupervisor,
    verifier_revision: str,
) -> _ReaderFrame:
    """Size the canonical, escaped two-phase frame before the one-use debit."""
    inputs, digests = _sealed_input(package, authority, config)
    if len(set(digests.values())) != 1:
        raise ProductionResumeError("P05A sealed generation and replay disagree")
    body = _bytes(inputs)
    limits = config["recovery_limits"]
    staging = min(
        limits["temporary_bytes"], limits["combined_bytes"] - package.retained_bytes
    )
    if len(body) > MAX_FRAME_BYTES:
        raise ProductionResumeError(
            "P05A sealed numerical input exceeds the frame allowance"
        )
    capture = min(
        MAX_FRAME_BYTES, staging - len(body) - MAX_CONTROL_BYTES - HEADER.size
    )
    if capture <= HEADER.size or (is_monitored(config) and capture != MAX_FRAME_BYTES):
        raise ProductionResumeError("P05A sealed verification lacks staging allowance")
    worker_cpu = config["sealed_verification"]["cpu_seconds"]
    if is_monitored(config):
        role_cpu = (
            monitored_timing_caps(run_id).verify.worker_cpu_seconds
            if run_id in (V5_ID, V6_ID, SPATIAL_ID)
            else config["limits"]["worker_cpu_seconds"]
        )
        worker_cpu = min(worker_cpu, role_cpu)
    ticket = _ticket(
        "readback",
        run_id,
        package.identity,
        cpu_seconds=worker_cpu,
        capture_bytes=capture,
        input_bytes=len(body),
        verifier_revision=verifier_revision,
        **_monitor_ticket(config, authority),
    )
    return _ReaderFrame(ticket, body, capture, digests)


def _readback_process(
    repo: Path,
    run_id: str,
    config: Mapping[str, Any],
    package: SealedPackage,
    authority: DurableSupervisor,
    deadline: float,
    verifier_revision: str,
    prepared: _ReaderFrame | None = None,
    measured: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    frame = prepared or _prepare_readback(
        run_id, config, package, authority, verifier_revision
    )
    body, digests, capture = frame.body, frame.digests, frame.capture
    with (
        tempfile.TemporaryFile(dir=authority.path.parent) as control,
        tempfile.TemporaryFile(dir=authority.path.parent) as output,
    ):
        control.write(frame.ticket)
        control.write(HEADER.pack(len(body)))
        control.write(body)
        control.seek(0)
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError(
                "P05A sealed verification wall allowance exhausted during preparation"
            )
        worker_pid, sampled_rss = _watch_readback(
            repo,
            control,
            output,
            deadline,
            config["recovery_limits"]["rss_bytes"],
            measured,
            run_id=run_id,
        )
        report = _frame_available(output, capture)
        if (
            report is None
            or report.get("schema") != WORKER_SCHEMA
            or report.get("role") != "readback"
            or report.get("config_sha256") != package.identity.config_digest
            or report.get("digests") != digests
            or report.get("verifier_revision") != verifier_revision
            or report.get("pid") != worker_pid
        ):
            raise ProductionResumeError("P05A sealed numerical verification differs")
        metrics = {
            "worker_pid": worker_pid,
            "sampled_parent_and_worker_rss_bytes": sampled_rss,
            "proof_events_by_phase": {
                name: len(report["proof_events"][name]) for name in PHASES
            },
            "input_bytes": os.fstat(control.fileno()).st_size,
            "capture_bytes": os.fstat(output.fileno()).st_size,
            "manifest_sha256": package.manifest_sha256,
            "verifier_revision": verifier_revision,
        }
    return digests["generation"], metrics


def readback_diagnostic_seal(
    repo: Path,
    run_id: str,
    authority: DurableSupervisor,
    expected_identity: ProductionIdentity,
) -> DiagnosticReadback:
    """Read an authenticated seal and debit fresh numerical verification separately."""
    start = time.monotonic()
    cpu_start = time.process_time() + _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))
    repo = repo.resolve(strict=True)
    if authority.path.is_relative_to(repo):
        raise ProductionResumeError("P05A verification authority must be external")
    run, config = load_p05a_diagnostic_admission(repo, run_id, read_only=True)
    if is_monitored(config):
        from .p05a_bounded_timing import require_active_supervisor

        if run_id != SPATIAL_ID or config["resource_mode"] != mode_for(run_id):
            raise RunAdmissionError("Historical P05A readers are closed")
        require_active_supervisor(authority, "verify", run_id)
    if _campaign_inputs(run).campaign_id != expected_identity.campaign_id:
        raise ProductionResumeError("P05A readback campaign identity differs")
    assert run.config and run.bank and run.task
    if (run.config.sha256, run.bank.sha256, run.task.sha256) != (
        expected_identity.config_digest,
        expected_identity.bank_digest,
        expected_identity.task_digest,
    ):
        raise ProductionResumeError(
            "P05A readback requires the exact admitted identity"
        )
    limits = config["sealed_verification"]
    verifier_revision = worker_source_revision(repo, expected_identity.source_revision)
    key = _readback_key(run_id, expected_identity)
    with eligible_p05a_readback(
        repo, run_id, expected_identity=expected_identity, supervisor=authority
    ) as (custody, finalization):
        manifest_digest = json.loads(finalization.record)["manifest_sha256"]
        package = verify_sealed_p05a(
            repo,
            run_id,
            expected_identity=expected_identity,
            read_meter=authority.read_meter,
            supervisor=authority,
        )
        if package.status != "completed":
            raise ProductionResumeError(
                "P05A cannot replay a censored sealed diagnostic"
            )
        if package.manifest_sha256 != manifest_digest:
            raise ProductionResumeError(
                "P05A finalized manifest differs from the readback reservation"
            )
        prepared = (
            _prepare_readback(run_id, config, package, authority, verifier_revision)
            if run.expected_shards or "timing_work" in config
            else None
        )
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        rss = _rss_peak(resource.getrusage(resource.RUSAGE_SELF)) + _rss_peak(children)
        rss_stop = effective_rss_stop(
            config["recovery_limits"]["rss_bytes"], run_id=run_id
        )
        if rss > rss_stop:
            raise _ReadbackLimit("P05A readback RSS exhausted before reservation", rss)
        cpu = time.process_time() + _cpu(resource.getrusage(resource.RUSAGE_CHILDREN))
        if (
            time.monotonic() - start >= limits["wall_seconds"]
            or cpu - cpu_start >= limits["cpu_seconds"]
        ):
            raise _ReadbackLimit(
                "P05A sealed verification allowance exhausted before reservation"
            )
        _check_readback_observer(rss, force=True)
        authority.reserve_readback(
            key, limits, custody=custody, finalization=finalization
        )
    data: dict[str, Any] = {
        "status": "failed",
        "manifest_sha256": manifest_digest,
        "verifier_revision": verifier_revision,
    }
    measured = data if run_id in (SPATIAL_ID, P05A_SOFTWARE_QUALIFICATION_ID) else None
    try:
        science, metrics = _readback_process(
            repo,
            run_id,
            config,
            package,
            authority,
            start + limits["wall_seconds"],
            verifier_revision,
            prepared,
            measured,
        )
        worker_source_revision(repo, verifier_revision)
        _check_readback_observer(
            metrics["sampled_parent_and_worker_rss_bytes"], force=True
        )
        data.update(metrics, science_sha256=science, status="completed")
    except (TimeoutError, subprocess.TimeoutExpired) as exc:
        if isinstance(exc, _ReadbackLimit):
            data["sampled_parent_and_worker_rss_bytes"] = exc.sampled_rss
            data["stop"] = str(exc)[:512]
        data["status"] = "censored"
        raise
    finally:
        children = resource.getrusage(resource.RUSAGE_CHILDREN)
        elapsed = time.monotonic() - start
        cpu = time.process_time() + _cpu(children) - cpu_start
        rss = _rss_peak(resource.getrusage(resource.RUSAGE_SELF)) + _rss_peak(children)
        if run_id == SPATIAL_ID:
            worker = data.get("worker_cpu_microseconds", 0) / 1e6
            stop = measured_stop(
                monitored_timing_caps(run_id).verify,
                worker=worker,
                supervisor=cpu - worker,
                elapsed=elapsed,
            )
            if stop or (data["status"] == "completed" and worker <= 0):
                data["status"] = "censored"
                data.setdefault("stop", stop or "missing_worker_cpu")
        if (
            elapsed > limits["wall_seconds"]
            or cpu > limits["cpu_seconds"]
            or max(rss, data.get("sampled_parent_and_worker_rss_bytes", 0)) > rss_stop
        ):
            data["status"] = "censored"
        data.update(
            cpu_microseconds=math.ceil(cpu * 1_000_000),
            wall_seconds=elapsed,
            observed_rss_bytes=rss,
        )
        authority.settle_readback(key, data)
    if data["status"] != "completed":
        raise ProductionResumeError(
            "P05A independent sealed readback exceeded a registered allowance"
        )
    return DiagnosticReadback(package, science, key, data)
