"""Reject seal checkpoint corruption before recording authoritative intent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from test_p05a_recovery import _RUN, _snapshot
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as archive
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
)


@pytest.mark.parametrize("change", ["none", "status", "spend", "shard"])
def test_seal_digest_authenticates_intended_final_checkpoint(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    change: str,
) -> None:
    repo, root, identity = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    args = dict(supervisor=store, read_meter=store.read_meter)
    with archive.open_p05a_writer(repo, _RUN, **args) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, request, root)
        writer.publish("first", b"first")
        writer.publish("second", b"second")
        receipt = meter.finish()
        assert writer.settle_attempt() == receipt
        ledger = root / "resume.json"
        key = archive._supervisor_key(json.loads(ledger.read_bytes()))
        checkpoint = writer._checkpoint

        def mutate_after_checkpoint() -> None:
            checkpoint()
            payload = json.loads(ledger.read_bytes())
            assert payload["p05a"]["seal_requested"]
            if change == "status":
                payload["package_status"] = "completed"
            elif change == "spend":
                payload["p05a"]["spent_cpu_microseconds"] += 1
            elif change == "shard":
                payload["completed_shards"].pop()
            ledger.write_bytes(archive._bytes(payload))

        if change == "none":
            writer.seal("completed", "all present")
        else:
            monkeypatch.setattr(writer, "_checkpoint", mutate_after_checkpoint)
            with pytest.raises(
                ProductionResumeError,
                match="terminal ledger differs from its checkpoint",
            ):
                writer.seal("completed", "all present")
            events = store.history(key)
            assert events is not None
            assert all(
                event.kind not in {"seal", "link", "finalize"} for event in events
            )
            assert not (root / "manifest.json").exists()
            return

    package = archive.verify_sealed_p05a(repo, _RUN, expected_identity=identity, **args)
    assert package.read_shard("first") == b"first"
    assert package.spent_cpu_microseconds == receipt.cpu_microseconds


@pytest.mark.parametrize("slack", [4200, 5000, 9000])
def test_retry_reserves_repairs_settlement_and_seal_before_reservation(
    isolated: tuple[Path, Path, ProductionIdentity], slack: int
) -> None:
    repo, root, identity = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    args = dict(supervisor=store, read_meter=store.read_meter)
    resume = dict(args, expected_identity=identity)
    with archive.open_p05a_writer(repo, _RUN, **args) as writer:
        request = writer.begin_attempt(2_000_000)
        key = archive._supervisor_key(json.loads((root / "resume.json").read_bytes()))
        meter = AttemptMeter(store, request, root)
        writer.publish("first", b"first")
        used = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
        second = b"x" * ((1 << 20) - used - slack)
        writer.publish("second", second)
        receipt = meter.finish(interrupted=True)
        assert writer.settle_attempt() == receipt

    if slack < 9000:
        for _ in range(2):
            with archive.open_p05a_writer(repo, _RUN, **resume) as writer:
                prior = store.history(key)
                before = _snapshot(root)
                with pytest.raises(ProductionResumeError, match="storage budget"):
                    writer.begin_attempt(500_000, kind="retry")
                assert _snapshot(root) == before and store.history(key) == prior
                assert writer.spent_cpu_microseconds == receipt.cpu_microseconds
        return

    with archive.open_p05a_writer(repo, _RUN, **resume) as writer:
        request = writer.begin_attempt(500_000, kind="retry")
        meter = AttemptMeter(store, request, root)
        writer.revalidate_retained("first", b"first")
        writer.revalidate_retained("second", second)
        retry = meter.finish()
        assert writer.settle_attempt() == retry
        writer.seal("completed", "all present")

    package = archive.verify_sealed_p05a(repo, _RUN, **resume)
    assert package.read_shard("first") == b"first"
    assert package.read_shard("second") == second
    assert set(dict(package.published_by).values()) == {"attempt_0001"}
    assert (
        package.spent_cpu_microseconds
        == receipt.cpu_microseconds + retry.cpu_microseconds
    )


def test_work_contract_caps_attempts_across_reopens(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, root, identity = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    args = dict(supervisor=store, read_meter=store.read_meter)

    admitted_limits = archive._admitted_recovery_limits

    def limit_work_attempts(repo: Path, config):
        limits, cpu, _, shared_retry = admitted_limits(repo, config)
        assert limits.max_attempts >= 3
        return limits, cpu, {"generation": 1, "independent_replay": 1}, shared_retry

    monkeypatch.setattr(archive, "_admitted_recovery_limits", limit_work_attempts)
    with archive.open_p05a_writer(repo, _RUN, **args) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, request, root)
        receipt = meter.finish(interrupted=True)
        assert writer.settle_attempt() == receipt
    key = archive._supervisor_key(json.loads((root / "resume.json").read_bytes()))
    prior = store.history(key)
    for _ in range(2):
        with archive.open_p05a_writer(
            repo, _RUN, expected_identity=identity, **args
        ) as writer:
            with pytest.raises(ProductionResumeError, match="cumulative timing work"):
                writer.begin_attempt(500_000, kind="retry")
            assert store.history(key) == prior


def test_capture_growth_during_staging_cannot_create_custody(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, root, identity = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    args = dict(supervisor=store, read_meter=store.read_meter)
    payload = b"x" * 600_000
    extra_capture = 0
    write = archive._write_shard_payload
    observe = archive.observe_writer_storage

    def write_before_capture_grows(fd: int, data: bytes) -> None:
        nonlocal extra_capture
        write(fd, data)
        if data is payload:
            extra_capture = 600_000

    def observe_late_capture(
        inode: tuple[int, int], retained: int, temporary: int
    ) -> int:
        return observe(inode, retained, temporary) + extra_capture

    with archive.open_p05a_writer(repo, _RUN, **args) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, request, root)
        key = archive._supervisor_key(json.loads((root / "resume.json").read_bytes()))
        prior = store.history(key)
        monkeypatch.setattr(archive, "_write_shard_payload", write_before_capture_grows)
        monkeypatch.setattr(archive, "observe_writer_storage", observe_late_capture)
        with pytest.raises(ProductionResumeError, match="storage budget"):
            writer.publish("first", payload)
        assert store.history(key) == prior
        assert not (root / "cells/first.json").exists()
        extra_capture = 0
        receipt = meter.finish(interrupted=True)
        assert receipt.custody_event_count == 0

    with archive.open_p05a_writer(
        repo, _RUN, expected_identity=identity, **args
    ) as writer:
        assert writer.missing_shards == ("first", "second")
        assert writer.spent_cpu_microseconds == receipt.cpu_microseconds
        assert not (root / archive._STAGED_SHARD).exists()
