"""Portable custody and rollback tests using small committed Git fixtures."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a_recovery import (
    _RUN,
    _child,
    _git,
    _kill_at,
    _meter,
    _snapshot,
    _verified_recovery_fixture,
)
from test_p05a_recovery import (
    isolated as isolated,  # pytest needs the imported fixture in this module
)

from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionPathError,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery


def _completed(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
    return replace(_meter(request), status="completed")


def _publish_two_phases(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    *,
    interrupted: bool,
) -> tuple[Path, Path, ProductionIdentity, FixtureSupervisor, recovery.ReadMeter]:
    repo, root, identity = _verified_recovery_fixture(request, monkeypatch)
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    first = "generation/first"
    digest = hashlib.sha256(b"first").hexdigest()

    def meter(attempt: recovery.AttemptRequest) -> recovery.MeterReceipt:
        if interrupted and attempt.attempt_id == "attempt_0001":
            return _meter(attempt)
        return replace(
            _completed(attempt),
            revalidated_shards=((first, digest),) if attempt.kind == "retry" else (),
        )

    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=meter, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2_000)
        writer.publish(first, b"first")
        if not interrupted:
            writer.publish("generation/second", b"second")
            writer.settle_attempt()
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=meter, supervisor=supervisor, expected_identity=identity
    ) as writer:
        if interrupted:
            assert writer.spent_cpu_microseconds == 100
            writer.begin_attempt(2_000, kind="retry")
            writer.revalidate_retained(first, b"first")
            writer.publish("generation/second", b"second")
            writer.settle_attempt()
        writer.begin_attempt(2_000, phase="independent_replay")
        writer.publish("independent_replay/first", b"first")
        writer.settle_attempt()
        writer.seal("completed", "roster completed")
    return repo, root, identity, supervisor, meter


@pytest.mark.parametrize("interrupted", [False, True])
def test_seal_survives_nonlocal_git_clone(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    interrupted: bool,
) -> None:
    repo, root, identity, supervisor, meter = _publish_two_phases(
        request, monkeypatch, interrupted=interrupted
    )
    expected = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, read_meter=meter, supervisor=supervisor
    )
    _git(repo, "add", root.relative_to(repo).as_posix())
    _git(repo, "commit", "-qm", "separate sealed evidence commit")
    clone = tmp_path / "cloned"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    actual = recovery.verify_sealed_p05a(
        clone,
        _RUN,
        expected_identity=identity,
        read_meter=meter,
        supervisor=FixtureSupervisor(supervisor.path),
    )
    assert actual.root != expected.root
    assert (actual.root / "cells/a.json").stat().st_ino != (
        root / "cells/a.json"
    ).stat().st_ino
    assert actual.manifest_sha256 == expected.manifest_sha256
    assert actual.ledger_sha256 == expected.ledger_sha256
    assert actual.published_by == expected.published_by
    assert actual.metered_attempts == expected.metered_attempts
    assert actual.retained_verifications == expected.retained_verifications
    assert len(actual.retained_verifications) == int(interrupted)
    assert actual.spent_cpu_microseconds == (300 if interrupted else 200)
    for shard in actual.shards:
        assert actual.read_shard(shard.shard_id) == expected.read_shard(shard.shard_id)


def test_sealed_shard_read_rejects_aliased_ancestor(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    repo, root, identity, supervisor, meter = _publish_two_phases(
        request, monkeypatch, interrupted=False
    )
    package = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, read_meter=meter, supervisor=supervisor
    )
    assert package.read_shard("generation/first") == b"first"
    parent = root.parent
    moved = tmp_path / "aliased-parent"
    parent.rename(moved)
    parent.symlink_to(moved, target_is_directory=True)
    with pytest.raises(ProductionPathError, match="symlink"):
        package.read_shard("generation/first")


def _rewrite_seal(root: Path, ledger: dict[str, Any]) -> None:
    ledger_data = recovery._bytes(ledger)
    journal_data = b"".join(map(recovery._bytes, recovery._journal_records(ledger)))
    (root / "resume.json").write_bytes(ledger_data)
    (root / "attempt_journal.jsonl").write_bytes(journal_data)
    manifest = recovery._final_payload(
        ledger,
        ledger["p05a"]["terminal"],
        hashlib.sha256(ledger_data).hexdigest(),
        hashlib.sha256(journal_data).hexdigest(),
        (),
    )
    (root / "manifest.json").write_bytes(recovery._bytes(manifest))


@pytest.mark.parametrize(
    ("mutation", "reason"),
    [
        ("hardlinked_shard", "hardlink alias"),
        ("symlinked_shard", "symlink"),
        ("copied_draft", "staged finalization draft"),
        ("late_hardlink_draft", "staged finalization draft"),
        ("substituted_seal", "supervisor history"),
        ("missing_proof", "retry metering"),
        ("foreign_proof", "original same-phase publisher"),
    ],
)
def test_sealed_verification_rejects_forgery_and_aliases(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mutation: str,
    reason: str,
) -> None:
    repo, root, identity, supervisor, meter = _publish_two_phases(
        request, monkeypatch, interrupted=True
    )
    shard = root / "cells/a.json"
    if mutation == "hardlinked_shard":
        os.link(shard, tmp_path / "alias.json")
    elif mutation == "symlinked_shard":
        renamed = tmp_path / "alias.json"
        shard.rename(renamed)
        shard.symlink_to(renamed)
    elif mutation == "late_hardlink_draft":
        os.link(root / "manifest.json", root / ".v4_pending/manifest.json.partial")
        before = _snapshot(root)
        with pytest.raises(
            ProductionResumeError, match="no matching unfinalized supervisor link"
        ):
            recovery.finish_interrupted_p05a_seal(
                repo,
                _RUN,
                expected_identity=identity,
                read_meter=meter,
                supervisor=supervisor,
            )
        assert _snapshot(root) == before
    elif mutation == "copied_draft":
        shutil.copyfile(
            root / "manifest.json", root / ".v4_pending/manifest.json.partial"
        )
    else:
        ledger = json.loads((root / "resume.json").read_bytes())
        events = ledger["p05a"]["shard_events"]
        if mutation == "substituted_seal":
            ledger["p05a"]["terminal"]["reason"] = "rewritten local reason"
        elif mutation == "missing_proof":
            events[:] = [event for event in events if event["kind"] != "revalidate"]
        else:
            proof = next(event for event in events if event["kind"] == "revalidate")
            proof["record"]["inode"][-1] += 1
        _rewrite_seal(root, ledger)
    failure = (
        ProductionPathError if mutation == "symlinked_shard" else ProductionResumeError
    )
    with pytest.raises(failure, match=reason):
        recovery.verify_sealed_p05a(
            repo,
            _RUN,
            expected_identity=identity,
            read_meter=meter,
            supervisor=supervisor,
        )


@pytest.mark.parametrize("rollback", ["ledger_only", "journal_and_ledger"])
def test_joint_rollback_cannot_reuse_spent_attempt(
    isolated: tuple[Path, Path, ProductionIdentity], rollback: str
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=_meter, supervisor=supervisor
    ) as writer:
        initial = _snapshot(root)
        writer.begin_attempt(2_000)
        assert writer.settle_attempt().cpu_microseconds == 100
    for name, (_, data) in initial.items():
        if rollback == "journal_and_ledger" or name == "resume.json":
            (root / name).write_bytes(data)
    before = _snapshot(root)
    reason = (
        "durable attempt journal" if rollback == "ledger_only" else "supervisor history"
    )
    with (
        pytest.raises(ProductionResumeError, match=reason),
        recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=supervisor,
            expected_identity=identity,
        ),
    ):
        pytest.fail("rollback erased an independently settled charge")
    assert _snapshot(root) == before


def test_missing_root_with_history_stays_missing(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, _ = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=_meter, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2_000)
        writer.settle_attempt()
    shutil.rmtree(root)
    with (
        pytest.raises(ProductionResumeError, match="supervisor history"),
        recovery.open_p05a_writer(repo, _RUN, read_meter=_meter, supervisor=supervisor),
    ):
        pytest.fail("missing package erased an independently settled charge")
    assert not root.exists()


def test_supervisor_loss_is_distinct_from_verified_empty(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=_meter, supervisor=supervisor
    ):
        pass
    supervisor.path.unlink()
    unavailable = FixtureSupervisor(supervisor.path)
    before = _snapshot(root)
    with (
        pytest.raises(ProductionResumeError, match="supervisor history is unavailable"),
        recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=unavailable,
            expected_identity=identity,
        ),
    ):
        pytest.fail("missing supervisor treated as verified empty")
    assert _snapshot(root) == before
    assert not unavailable.path.exists()


def test_active_same_byte_shard_replacement_is_rejected(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=_completed, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2_000)
        writer.publish("first", b"first")
        writer.settle_attempt()
    shard = root / "cells/first.json"
    foreign = repo.parent / "replacement.json"
    foreign.write_bytes(shard.read_bytes())
    foreign.replace(shard)
    before = _snapshot(root)
    with (
        pytest.raises(ProductionResumeError, match="original inode differs"),
        recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_completed,
            supervisor=supervisor,
            expected_identity=identity,
        ),
    ):
        pytest.fail("replaced inode accepted for active resume")
    assert _snapshot(root) == before


def test_cross_checkout_reservation_uses_atomic_expected_history(
    isolated: tuple[Path, Path, ProductionIdentity], monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, root, _ = isolated
    clone = repo.parent / "competitor"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    other_root = clone / root.relative_to(repo)
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with (
        recovery.open_p05a_writer(
            repo, _RUN, read_meter=_completed, supervisor=supervisor
        ) as winner,
        recovery.open_p05a_writer(
            clone, _RUN, read_meter=_completed, supervisor=supervisor
        ) as loser,
    ):
        original = supervisor.compare_and_append

        def race(identity, expected, event):
            monkeypatch.setattr(supervisor, "compare_and_append", original)
            assert winner.begin_attempt(2_000).attempt_id == "attempt_0001"
            return original(identity, expected, event)

        monkeypatch.setattr(supervisor, "compare_and_append", race)
        before = _snapshot(other_root)
        with pytest.raises(ProductionResumeError, match="supervisor history changed"):
            loser.begin_attempt(2_000)
        assert _snapshot(other_root) == before
        assert winner.settle_attempt().cpu_microseconds == 100


@pytest.mark.parametrize("window", ["reserve", "settle"])
def test_death_after_supervisor_commit_before_any_local_update(
    isolated: tuple[Path, Path, ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    window: str,
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")

    def act() -> None:
        with recovery.open_p05a_writer(
            repo, _RUN, read_meter=_meter, supervisor=supervisor
        ) as writer:
            if window == "reserve":
                _kill_at(monkeypatch, "_append_supervisor")
            writer.begin_attempt(2_000)
            if window == "settle":
                _kill_at(monkeypatch, "_append_supervisor")
            writer.settle_attempt()

    _child(act)
    if window == "reserve":
        before = _snapshot(root)
        with (
            pytest.raises(ProductionResumeError, match="supervisor history conflicts"),
            recovery.open_p05a_writer(
                repo,
                _RUN,
                read_meter=_meter,
                supervisor=supervisor,
                expected_identity=identity,
            ),
        ):
            pytest.fail("unknown reserved attempt was reused")
        assert _snapshot(root) == before
    else:
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=supervisor,
            expected_identity=identity,
        ) as writer:
            assert writer.spent_cpu_microseconds == 100
            assert (
                writer.begin_attempt(2_000, kind="retry").attempt_id == "attempt_0002"
            )
            assert writer.settle_attempt().cpu_microseconds == 100
            assert writer.spent_cpu_microseconds == 200


def test_terminal_history_blocks_replayed_draft(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=_completed, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2_000)
        for shard in writer.missing_shards:
            writer.publish(shard, shard.encode())
        writer.settle_attempt()
        draft = _snapshot(root)
        writer.seal("completed", "roster completed")
    (root / "manifest.json").unlink()
    for name in ("resume.json", "attempt_journal.jsonl"):
        (root / name).write_bytes(draft[name][1])
    before = _snapshot(root)
    with (
        pytest.raises(ProductionResumeError, match="supervisor history conflicts"),
        recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_completed,
            supervisor=supervisor,
            expected_identity=identity,
        ),
    ):
        pytest.fail("replayed terminal history reopened a sealed run")
    assert _snapshot(root) == before
