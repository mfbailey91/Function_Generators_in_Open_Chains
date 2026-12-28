"""Test publication reservations and last-mutation terminal validation."""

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


@pytest.mark.parametrize("slack", [200, 5000])
def test_publication_reserves_its_recoverable_tail(
    isolated: tuple[Path, Path, ProductionIdentity], slack: int
) -> None:
    repo, root, identity = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    arguments = {"supervisor": store, "read_meter": store.read_meter}
    with archive.open_p05a_writer(repo, _RUN, **arguments) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, request, root)
        before = _snapshot(root)
        retained = sum(len(data) for _, data in before.values())
        key = archive._supervisor_key(json.loads((root / "resume.json").read_bytes()))
        prior = store.history(key)
        payload = b"x" * ((1 << 20) - retained - slack)
        if slack == 200:
            with pytest.raises(ProductionResumeError, match="storage budget"):
                writer.publish("first", payload)
            assert _snapshot(root) == before and store.history(key) == prior
        else:
            writer.publish("first", payload)
        authenticated = meter.finish(interrupted=slack == 200)
        assert writer.settle_attempt() == authenticated
        assert authenticated.cpu_microseconds > 0
        assert authenticated.custody_event_count == int(slack == 5000)
    for _ in range(2):
        with archive.open_p05a_writer(
            repo, _RUN, expected_identity=identity, **arguments
        ) as writer:
            assert writer.spent_cpu_microseconds == authenticated.cpu_microseconds
            assert ("first" in writer.missing_shards) == (slack == 200)


@pytest.mark.parametrize("member", ["folder", "journal"])
def test_unreadable_terminal_state_never_finalizes(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    member: str,
) -> None:
    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    arguments = {"supervisor": store, "read_meter": store.read_meter}
    with archive.open_p05a_writer(repo, _RUN, **arguments) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, request, root)
        writer.publish("first", b"first")
        writer.publish("second", b"second")
        receipt = meter.finish()
        assert writer.settle_attempt() == receipt
        key = archive._supervisor_key(json.loads((root / "resume.json").read_bytes()))
        if member == "folder":
            (root / "unexpected").mkdir()
            reason = "unexpected or missing members"
        else:
            publish = archive._publish_without_replace

            def change_journal_after_link(src: Path, dst: Path) -> None:
                publish(src, dst)
                if dst.name == "manifest.json":
                    journal = root / "attempt_journal.jsonl"
                    journal.write_bytes(journal.read_bytes() + b" ")

            monkeypatch.setattr(
                archive, "_publish_without_replace", change_journal_after_link
            )
            reason = "ledger or journal"
        with pytest.raises(ProductionResumeError, match=reason):
            writer.seal("completed", "all present")
        history = store.history(key)
        assert history is not None
        assert all(event.kind != "finalize" for event in history)
        if member == "folder":
            assert all(event.kind != "seal" for event in history)
            assert (root / "unexpected").is_dir()
        else:
            assert (root / "attempt_journal.jsonl").read_bytes().endswith(b" ")
