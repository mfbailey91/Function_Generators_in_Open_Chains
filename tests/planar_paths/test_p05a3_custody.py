"""Admission and publication custody controls for P05A.3."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_portable_recovery import _completed
from test_p05a_recovery import _RUN, _child, _git, _kill_at, _meter, _snapshot
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery


@pytest.mark.parametrize("alteration", ["unchanged", "float", "bool"])
def test_admission_has_one_history_across_checkouts(
    isolated: tuple[Path, Path, ProductionIdentity], alteration: str
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    clone = repo.parent / "isolated-competitor"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    clone_root = clone / root.relative_to(repo)
    kwargs = dict(read_meter=_completed, supervisor=supervisor)
    with recovery.open_p05a_writer(clone, _RUN, **kwargs):
        pass
    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        assert writer.begin_attempt(2000).attempt_id == "attempt_0001"
        writer.publish("first", b"first")
        writer.publish("second", b"second")
        assert writer.settle_attempt().cpu_microseconds == 100
        writer.seal("completed", "all present")

    ledger = clone_root / "resume.json"
    payload = json.loads(ledger.read_bytes())
    if alteration != "unchanged":
        payload["p05a"]["limits"]["max_attempts"] = (
            3.0 if alteration == "float" else True
        )
        ledger.write_bytes(recovery._bytes(payload))
        (clone_root / "attempt_journal.jsonl").write_bytes(
            recovery._bytes(recovery._journal_header(payload))
        )
    before = _snapshot(clone_root)
    binding = recovery._binding(json.loads((root / "resume.json").read_bytes()))
    prior = supervisor.history(binding)
    reason = (
        "supervisor history" if alteration == "unchanged" else "registered contract"
    )
    with (
        pytest.raises(ProductionResumeError, match=reason),
        recovery.open_p05a_writer(clone, _RUN, expected_identity=identity, **kwargs),
    ):
        pytest.fail("second checkout can create a competing history")
    assert _snapshot(clone_root) == before and supervisor.history(binding) == prior
    sealed = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **kwargs
    )
    assert sealed.read_shard("first") == b"first"


@pytest.mark.parametrize("rollback", [False, True])
def test_paid_publication_survives_rollback_to_active_reservation(
    isolated: tuple[Path, Path, ProductionIdentity], rollback: bool
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    kwargs = dict(read_meter=_completed, supervisor=supervisor)
    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        assert writer.begin_attempt(2000).attempt_id == "attempt_0001"
        reservation = _snapshot(root)
        writer.publish("first", b"first")
        assert writer.settle_attempt().cpu_microseconds == 100

    if rollback:
        (root / "cells/first.json").unlink()
        (root / "cells").rmdir()
        for name, (_, value) in reservation.items():
            (root / name).write_bytes(value)
        before = _snapshot(root)
        with (
            pytest.raises(ProductionResumeError, match="supervisor history|custody"),
            recovery.open_p05a_writer(repo, _RUN, expected_identity=identity, **kwargs),
        ):
            pytest.fail("an authenticated paid publication was discarded")
        assert _snapshot(root) == before
        return

    with recovery.open_p05a_writer(
        repo, _RUN, expected_identity=identity, **kwargs
    ) as writer:
        assert writer.missing_shards == ("second",)
        assert writer.spent_cpu_microseconds == 100
        assert writer.begin_attempt(2000, kind="retry").attempt_id == "attempt_0002"
        writer.publish("second", b"second")
        assert writer.settle_attempt().cpu_microseconds == 100
        writer.seal("completed", "all present")
    sealed = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **kwargs
    )
    assert sealed.read_shard("first") == b"first"
    assert dict(sealed.published_by)["first"] == "attempt_0001"
    assert sealed.spent_cpu_microseconds == 200


def test_new_source_cannot_reclaim_a_spent_admission(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, _ = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    clone = repo.parent / "different-source"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    _git(
        clone,
        "-c",
        "user.name=fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "--allow-empty",
        "-qm",
        "new source",
    )
    kwargs = dict(read_meter=_completed, supervisor=supervisor)
    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        writer.begin_attempt(2000)
        writer.publish("first", b"first")
        writer.settle_attempt()
    clone_root = clone / root.relative_to(repo)
    with (
        pytest.raises(ProductionResumeError, match="supervisor history"),
        recovery.open_p05a_writer(clone, _RUN, **kwargs),
    ):
        pytest.fail("an existing admission was reissued after source changed")
    assert not clone_root.exists()


@pytest.mark.parametrize("stage", ["external", "journal", "link", "missing_stage"])
def test_authenticated_publication_crash_tail_recovers_only_exact_bytes(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    stage: str,
) -> None:
    import hashlib

    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    first_digest = hashlib.sha256(b"paid").hexdigest()

    def meter(request: recovery.SettlementRequest) -> recovery.MeterReceipt:
        if request.attempt_id == "attempt_0001":
            return _meter(request)
        return replace(
            _completed(request), revalidated_shards=(("first", first_digest),)
        )

    def act() -> None:
        with recovery.open_p05a_writer(
            repo, _RUN, read_meter=meter, supervisor=supervisor
        ) as writer:
            writer.begin_attempt(2000)
            hook = {
                "external": "_append_supervisor",
                "journal": "_append_attempt_event",
                "link": "_publish_without_replace",
                "missing_stage": "_append_supervisor",
            }
            _kill_at(monkeypatch, hook[stage])
            writer.publish("first", b"paid")

    _child(act)
    kwargs = dict(expected_identity=identity, read_meter=meter, supervisor=supervisor)
    if stage == "missing_stage":
        (root / recovery._STAGED_SHARD).unlink()
        before = _snapshot(root)
        with (
            pytest.raises(ProductionResumeError, match="authenticated publication"),
            recovery.open_p05a_writer(repo, _RUN, **kwargs),
        ):
            pytest.fail("missing stage was treated as fresh work")
        assert _snapshot(root) == before
        return

    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        assert writer.spent_cpu_microseconds == 100
        assert writer.missing_shards == ("second",)
        writer.begin_attempt(2000, kind="retry")
        writer.revalidate_retained("first", b"paid")
        writer.publish("second", b"second")
        writer.settle_attempt()
        writer.seal("completed", "all present")
    sealed = recovery.verify_sealed_p05a(repo, _RUN, **kwargs)
    assert sealed.spent_cpu_microseconds == 200
    assert sealed.read_shard("first") == b"paid"
    assert dict(sealed.published_by) == {
        "first": "attempt_0001",
        "second": "attempt_0002",
    }
    assert [item.custody_event_count for item in sealed.metered_attempts] == [1, 2]
    assert len(sealed.retained_verifications) == 1


def test_meter_cannot_authenticate_a_different_publication_digest(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, _ = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")

    def meter(request: recovery.SettlementRequest) -> recovery.MeterReceipt:
        return replace(_completed(request), custody_sha256="0" * 64)

    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=meter, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2000)
        writer.publish("first", b"paid")
        before = _snapshot(root)
        with pytest.raises(ProductionResumeError, match="meter settlement custody"):
            writer.settle_attempt()
        assert _snapshot(root) == before
