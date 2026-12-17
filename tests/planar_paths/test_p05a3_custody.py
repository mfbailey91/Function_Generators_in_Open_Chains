"""Admission and publication custody controls for P05A.3."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_portable_recovery import _completed
from test_p05a_recovery import _RUN, _git, _snapshot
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
