"""Portable custody and rollback tests using small committed Git fixtures."""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

import pytest
from test_p05a_recovery import _git, _meter, _RUN, _snapshot, isolated

from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    ProductionResumeError,
)
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery


def _completed(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
    return replace(_meter(request), status="completed")


def test_seal_survives_nonlocal_git_clone(
    isolated: tuple[Path, Path, ProductionIdentity], tmp_path: Path
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(repo, _RUN, read_meter=_completed) as writer:
        writer.begin_attempt(2_000)
        for shard in writer.missing_shards:
            writer.publish(shard, shard.encode())
        writer.settle_attempt()
        writer.seal("completed", "roster completed")
    expected = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, read_meter=_completed
    )
    _git(repo, "add", root.relative_to(repo).as_posix())
    _git(repo, "commit", "-qm", "separate sealed evidence commit")
    clone = tmp_path / "cloned"
    _git(repo, "clone", "--no-local", str(repo), str(clone))
    actual = recovery.verify_sealed_p05a(
        clone, _RUN, expected_identity=identity, read_meter=_completed
    )
    assert actual.root != expected.root
    assert actual.manifest_sha256 == expected.manifest_sha256
    assert actual.published_by == expected.published_by
    assert actual.metered_attempts == expected.metered_attempts
    assert actual.read_shard("first") == expected.read_shard("first") == b"first"


def test_joint_rollback_cannot_reuse_spent_attempt(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
        initial = _snapshot(root)
        writer.begin_attempt(2_000)
        writer.settle_attempt()
    for name, (_, data) in initial.items():
        (root / name).write_bytes(data)
    before = _snapshot(root)
    with pytest.raises(ProductionResumeError, match="supervisor.*history"):
        with recovery.open_p05a_writer(
            repo, _RUN, read_meter=_meter, expected_identity=identity
        ):
            pytest.fail("joint rollback erased an independently settled charge")
    assert _snapshot(root) == before


def test_missing_root_with_history_stays_missing(
    isolated: tuple[Path, Path, ProductionIdentity],
) -> None:
    repo, root, _ = isolated
    with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
        writer.begin_attempt(2_000)
        writer.settle_attempt()
    shutil.rmtree(root)
    with pytest.raises(ProductionResumeError, match="supervisor.*history"):
        with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter):
            pytest.fail("missing package erased an independently settled charge")
    assert not root.exists()
