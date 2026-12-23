"""Check the timing job's pre-start, stop and durable settlement boundaries."""

from __future__ import annotations

import hashlib
from dataclasses import replace

import pytest
from test_p05a_recovery import _RUN, _snapshot
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_meter as meter
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as archive


@pytest.mark.parametrize("saved", [False, True])
def test_zero_spend_crash_on_both_sides_of_identity_save(isolated, monkeypatch, saved):
    repo, root, identity = isolated
    store = meter.DurableSupervisor.provision(repo.parent / "authority", b"x" * 32)
    args = {"supervisor": store, "read_meter": store.read_meter}
    original = store.remember_diagnostic_identity

    def interrupt(key, value):
        if saved:
            original(key, value)
        raise InterruptedError("identity")

    with monkeypatch.context() as patch:
        patch.setattr(store, "remember_diagnostic_identity", interrupt)
        with (
            pytest.raises(InterruptedError),
            archive.open_p05a_writer(repo, _RUN, **args),
        ):
            pytest.fail("worker reached after interruption")
    assert not root.exists()
    row = store.diagnostic_identity(identity.campaign_id)
    if saved:
        assert row and row[1] == identity and store.history(row[0]) == ()
    else:
        assert row is None
    with (
        pytest.raises(ProductionResumeError, match="pre-start identity"),
        archive.open_p05a_writer(
            repo,
            _RUN,
            expected_identity=replace(identity, source_revision="a" * 40),
            **args,
        ),
    ):
        pytest.fail("forged source admitted")
    assert not root.exists()
    with archive.open_p05a_writer(
        repo, _RUN, expected_identity=identity if saved else None, **args
    ) as writer:
        assert writer.spent_cpu_microseconds == 0
        assert store.history(writer.supervisor_key) == ()


def test_occupied_zero_work_root_needs_original_authority(isolated):
    repo, root, identity = isolated
    store = meter.DurableSupervisor.provision(repo.parent / "authority", b"x" * 32)
    with archive.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        assert writer.identity == identity
    before = _snapshot(root)
    conflict = meter.DurableSupervisor.provision(repo.parent / "other", b"y" * 32)
    with (
        pytest.raises(ProductionResumeError, match="pre-start identity"),
        archive.open_p05a_writer(
            repo,
            _RUN,
            expected_identity=identity,
            supervisor=conflict,
            read_meter=conflict.read_meter,
        ),
    ):
        pytest.fail("unrelated store accepted a foreign checkpoint")
    assert _snapshot(root) == before
    with archive.open_p05a_writer(
        repo,
        _RUN,
        expected_identity=identity,
        supervisor=store,
        read_meter=store.read_meter,
    ) as writer:
        assert writer.spent_cpu_microseconds == 0


@pytest.mark.parametrize("cap", ["_MAX_SIZE", "_MAX_HEAD_SIZE"])
def test_no_authority_debit_without_settlement_headroom(isolated, monkeypatch, cap):
    repo, root, _ = isolated
    store = meter.DurableSupervisor.provision(repo.parent / "authority", b"x" * 32)
    with archive.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        prior = _snapshot(root), store.path.read_bytes(), store._head.read_bytes()
        monkeypatch.setattr(meter, cap, 16 << 10 if cap == "_MAX_SIZE" else 96)
        with pytest.raises(ProductionResumeError, match="unavailable"):
            writer.begin_attempt(2_000_000)
        assert (
            _snapshot(root),
            store.path.read_bytes(),
            store._head.read_bytes(),
        ) == prior
        assert store.history(writer.supervisor_key) == ()


def test_authority_overflow_rejects_frame_but_retains_meter(isolated, monkeypatch):
    repo, root, _ = isolated
    store = meter.DurableSupervisor.provision(repo.parent / "authority", b"x" * 32)
    monkeypatch.setattr(meter, "_MAX_SIZE", 128 << 10)
    with archive.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        request = writer.begin_attempt(2_000_000)
        observer = meter.AttemptMeter(store, request, root)
        event = {"label": '"' * (70 << 10)}
        observer.observe(event)
        receipt = observer.finish()
        assert receipt.status == "censored" and receipt.cpu_microseconds > 0
        assert writer.settle_attempt() == receipt
        writer.seal("censored", "authority capacity")
    data = store.measurements_for(request)
    assert data["events"] == [] and data["stop"] == "authority_capacity"
    raw = archive._bytes(event)
    assert data["rejected_event_jsonl_sha256"] == hashlib.sha256(raw).hexdigest()
    assert data["rejected_event_bytes"] == len(raw)
    assert store.path.stat().st_size <= meter._MAX_SIZE


@pytest.mark.parametrize(
    "field", ["sampled_parent_and_worker_rss_bytes", "observed_rss_bytes"]
)
@pytest.mark.parametrize("cap", [2**31, 10_000])
def test_receipt_uses_the_first_rss_stop_for_both_peaks(field, cap):
    stop = min(1792 << 20, cap)
    limits = {"cpu_seconds": 10, "wall_seconds": 10, "rss_bytes": cap}
    data = dict(
        status="completed",
        manifest_sha256="a" * 64,
        verifier_revision="b" * 40,
        cpu_microseconds=1,
        wall_seconds=1,
        observed_rss_bytes=stop,
        sampled_parent_and_worker_rss_bytes=stop,
        science_sha256="c" * 64,
        worker_pid=1,
        input_bytes=2,
        capture_bytes=3,
    )
    assert meter.readback_measurement_valid(data, limits)
    data[field] = stop + 1
    assert not meter.readback_measurement_valid(data, limits)
    data["status"] = "censored"
    assert meter.readback_measurement_valid(data, limits)
