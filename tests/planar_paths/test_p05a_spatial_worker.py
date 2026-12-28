"""Study A ticket, writer and sealed reader checks without numerical execution."""

import json
import os
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from scripts.check_planar_p05a_timing_evidence import _check_readback
from test_p05a_timing_evidence import _package

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MODE,
    SPATIAL_ID,
    SPATIAL_MODE,
    TIMING_IDS,
    V6_ID,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_diagnostic as diagnostic
from inequality_mechanisms.experiments.planar_paths import p05a_execution as execution
from inequality_mechanisms.experiments.planar_paths import p05a_meter as meter
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery
from inequality_mechanisms.experiments.planar_paths import p05a_worker as worker

STOP = 3584 << 20


@pytest.fixture
def config():
    draft = json.loads(
        (
            Path(__file__).resolve().parents[2]
            / "docs/software/planning/codex/PLANAR_P05A/spatial_v1/admission.draft.json"
        ).read_bytes()
    )
    return {
        "run_id": SPATIAL_ID,
        "resource_mode": SPATIAL_MODE,
        "recovery_limits": draft["proposed_recovery_limits"],
        "sealed_verification": draft["proposed_sealed_verification"],
        "transport": draft["proposed_transport"],
    }


def test_spatial_recovery_uses_external_run_id_and_keeps_six_fields(config):
    raw = config["recovery_limits"]
    limits = recovery.RecoveryLimits.for_run(SPATIAL_ID, **raw)
    assert asdict(limits) == raw
    assert replace(limits).rss_stop == STOP
    for change in (-1, 1):
        with pytest.raises(ProductionResumeError):
            replace(limits, rss_bytes=STOP + change)
    with pytest.raises(TypeError):
        recovery.RecoveryLimits.for_run(V6_ID, **raw, _run_id=SPATIAL_ID)
    for run_id in (*TIMING_IDS, None):
        with pytest.raises(ProductionResumeError):
            recovery.RecoveryLimits.for_run(run_id, **raw)
        previous = recovery.RecoveryLimits.for_run(
            run_id, **(raw | {"rss_bytes": 2**31})
        )
        assert previous.rss_stop == 1792 << 20


def test_spatial_writer_stops_at_its_own_bound_and_verifies_charges(config):
    limits = recovery.RecoveryLimits.for_run(SPATIAL_ID, **config["recovery_limits"])
    observed = SimpleNamespace(
        _limits=limits,
        _worker_rss=0,
        _peak_rss=STOP,
        _retained=1,
        _temporary=2,
        _combined=3,
    )
    assert meter.AttemptMeter._stop_reason(observed) is None
    observed._peak_rss += 1
    assert meter.AttemptMeter._stop_reason(observed) == "rss"

    request = recovery.AttemptRequest("attempt_0001", "b" * 64, 93_600_000_000)
    receipt = recovery.MeterReceipt(
        request.attempt_id,
        request.binding_sha256,
        "completed",
        500,
        1,
        2,
        3,
        STOP,
        "c" * 64,
    )

    def verify(peak):
        return recovery._verified_charge(
            {"request": asdict(request), "receipt": None},
            lambda _: replace(receipt, rss_bytes=peak),
            limits,
            {"shard_events": []},
        )

    assert verify(STOP) == receipt
    with pytest.raises(ProductionResumeError, match="resource caps"):
        verify(STOP + 1)


@pytest.mark.parametrize("phase", ["generation", "independent_replay", "verify"])
def test_only_spatial_ticket_uses_new_worker_caps(tmp_path, config, phase):
    ticket = {
        "run_id": SPATIAL_ID,
        "resource_mode": SPATIAL_MODE,
        "role": "readback" if phase == "verify" else "phase",
        "attempt": {
            "phase": phase,
            "kind": "initial",
            "cpu_cap_microseconds": 93_600_000_000,
        },
        "worker_cpu_seconds": 90_000,
    }
    worker._check_monitored_ticket(ticket)
    if phase != "verify":
        for change in ({"kind": "retry"}, {"cpu_cap_microseconds": 90_000_000_000}):
            with pytest.raises(ValueError, match="initial reservation"):
                worker._check_monitored_ticket(
                    ticket | {"attempt": ticket["attempt"] | change}
                )
    for old in TIMING_IDS:
        with pytest.raises(ValueError, match="spatial ticket"):
            worker._check_monitored_ticket(
                ticket | {"run_id": old, "resource_mode": MODE}
            )
    for changes in (
        {"resource_mode": MODE},
        {"worker_cpu_seconds": 90_000.0},
        {"worker_cpu_seconds": 93_600},
        {"worker_cpu_seconds": 82_800},
    ):
        with pytest.raises(ValueError):
            worker._check_monitored_ticket(ticket | changes)
    for invalid in (None, ticket | {"run_id": V6_ID}):
        with pytest.raises(RunAdmissionError, match="supervisor ticket"):
            diagnostic._worker_monitor(
                tmp_path, SPATIAL_ID, config, invalid, phase == "verify"
            )


def test_spatial_reader_frame_includes_exact_dispatch(tmp_path, config, monkeypatch):
    package = _package(tmp_path, SPATIAL_ID)
    monkeypatch.setattr(
        execution,
        "_sealed_input",
        lambda *_: ({}, dict.fromkeys(worker.PHASES, "f" * 64)),
    )
    frame = execution._prepare_readback(
        SPATIAL_ID,
        config,
        package,
        SimpleNamespace(path=tmp_path / "authority.json"),
        package.identity.source_revision,
    )
    ticket = json.loads(frame.ticket)
    worker._check_monitored_ticket(ticket)
    assert ticket["worker_cpu_seconds"] == 90_000
    assert ticket["capture_bytes"] == 32 << 20
    assert ticket["parent_pid"] == os.getpid()
    assert ticket["role"] == "readback" and ticket["run_id"] == SPATIAL_ID


@pytest.mark.parametrize(
    "field", ["observed_rss_bytes", "sampled_parent_and_worker_rss_bytes"]
)
def test_authenticated_spatial_settlement_and_offline_limits(tmp_path, config, field):
    package = _package(tmp_path, SPATIAL_ID)
    digests = dict.fromkeys(worker.PHASES, "f" * 64)
    limits = config["sealed_verification"]
    # Disposable authenticated store, no scientific job or numerical reader.
    store = meter.DurableSupervisor.provision(tmp_path / "fixture.json", b"s" * 32)
    with store._transaction(write=True) as state:
        state["bounded_timing_v1"] = {"run_id": SPATIAL_ID}
        state["sealed_reads"] = {"fixture": {"limits": limits, "receipt": None}}
    reading = dict(
        status="completed",
        manifest_sha256=package.manifest_sha256,
        science_sha256="f" * 64,
        verifier_revision=package.identity.source_revision,
        proof_events_by_phase=dict.fromkeys(worker.PHASES, 12),
        cpu_microseconds=5_000_000,
        wall_seconds=6,
        observed_rss_bytes=STOP,
        sampled_parent_and_worker_rss_bytes=STOP,
        worker_pid=123,
        input_bytes=101,
        capture_bytes=30,
    )
    receipt = dict(
        identity=asdict(package.identity),
        science_sha256="f" * 64,
        manifest_sha256=package.manifest_sha256,
        measurement=reading,
    )
    assert not meter.readback_measurement_valid(reading, limits, run_id=V6_ID)
    over = reading | {field: STOP + 1}
    with pytest.raises(meter.MeterUnavailable):
        store.settle_readback("fixture", over)
    with pytest.raises(ValueError, match="reader receipt"):
        _check_readback(receipt | {"measurement": over}, package, digests, config)
    store.settle_readback("fixture", reading)
    assert store.readback_receipt("fixture") == reading
    _check_readback(receipt, package, digests, config)
    with pytest.raises(meter.MeterUnavailable):
        store.settle_readback("fixture", reading)
