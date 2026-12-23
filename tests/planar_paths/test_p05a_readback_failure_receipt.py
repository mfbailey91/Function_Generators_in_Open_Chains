"""Paid sealed-read failures retain the authenticated manifest and charge."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from test_p05a_recovery import _RUN
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.planar_paths import PlanarRunAdmission, RunInput
from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_execution as execution,
)
from inequality_mechanisms.experiments.planar_paths import (
    p05a_recovery as archive,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
    MeterUnavailable,
)


@pytest.mark.parametrize(
    ("error_type", "status"),
    [(ProductionResumeError, "failed"), (TimeoutError, "censored")],
)
def test_paid_readback_preserves_error_and_receipt(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    error_type: type[Exception],
    status: str,
) -> None:
    repo, root, identity = isolated
    authority = DurableSupervisor.provision(repo.parent / "read-authority", b"R" * 32)
    with archive.open_p05a_writer(
        repo, _RUN, supervisor=authority, read_meter=authority.read_meter
    ) as writer:
        authority.remember_diagnostic_identity(writer.supervisor_key, identity)
        attempt = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(authority, attempt, root)
        writer.publish("first", b"first")
        writer.publish("second", b"second")
        meter.finish()
        writer.settle_attempt()
        writer.seal("completed", "fixture sealed")

    admission = PlanarRunAdmission(
        _RUN,
        root.relative_to(repo).as_posix(),
        "admitted",
        "isolated receipt fixture",
        config=RunInput("config.json", identity.config_digest),
        bank=RunInput("frozen/evidence", identity.bank_digest),
        task=RunInput("frozen/evidence", identity.task_digest),
    )
    config = {
        "sealed_verification": {
            "cpu_seconds": 30,
            "wall_seconds": 30,
            "max_attempts": 1,
        },
        "recovery_limits": {"rss_bytes": 2 << 30},
    }
    monkeypatch.setattr(
        execution,
        "load_p05a_diagnostic_admission",
        lambda *_, **__: (admission, config),
    )
    monkeypatch.setattr(execution, "inspect_p05a_run", lambda *_: admission)
    monkeypatch.setattr(
        execution, "worker_source_revision", lambda *_: identity.source_revision
    )
    original = error_type("original reader failure")

    def fail(*_: object) -> None:
        raise original

    monkeypatch.setattr(execution, "_readback_process", fail)
    with pytest.raises(error_type) as caught:
        execution.readback_diagnostic_seal(repo, _RUN, authority, identity)
    assert caught.value is original

    recovered = execution.recover_diagnostic_receipt(repo, _RUN, authority, "verify")
    receipt = recovered["measurement"]
    assert receipt["status"] == status
    assert (
        receipt["manifest_sha256"]
        == hashlib.sha256((root / "manifest.json").read_bytes()).hexdigest()
    )
    assert receipt["verifier_revision"] == identity.source_revision
    assert receipt["cpu_microseconds"] >= 0
    assert recovered["science_sha256"] is None
    with pytest.raises(MeterUnavailable):
        execution.readback_diagnostic_seal(repo, _RUN, authority, identity)
    assert authority.readback_receipt(recovered["accounting_key"]) == receipt
