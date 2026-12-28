"""P05A.4 staged input binding and active through terminal file ownership."""

import hashlib
import json
import os
import signal
from pathlib import Path

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_portable_recovery import _completed
from test_p05a_recovery import _RUN, _child, _kill_at, _snapshot
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery


def _replace(path: Path, other: Path, data: bytes) -> None:
    other.write_bytes(data)
    assert path.stat().st_ino != other.stat().st_ino
    other.replace(path)


@pytest.mark.parametrize("alter", ["none", "score", "size", "inode", "alias", "opened"])
def test_staged_bytes_must_equal_publication_argument(isolated, monkeypatch, alter):
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    kwargs = dict(read_meter=_completed, supervisor=supervisor)
    original = recovery._write_shard_payload
    create = recovery._create_file
    supplied = b'{"score":1}'
    path = root / recovery._STAGED_SHARD
    other = repo.parent / "foreign.json"
    injected = []

    def opened(at):
        fd = create(at)
        if alter == "opened" and at == path:
            _replace(at, other, supplied)
            injected.append(alter)
        return fd

    def stage(fd, data):
        original(fd, data)
        if data == supplied and alter not in ("none", "opened"):
            before = path.stat().st_ino
            if alter == "score":
                path.write_bytes(b'{"score":2}')
                assert before == path.stat().st_ino
                assert path.stat().st_size == len(supplied)
            elif alter == "inode":
                _replace(path, other, supplied)
            elif alter == "size":
                path.write_bytes(supplied + b" ")
            elif alter == "alias":
                os.link(path, other)
            injected.append(alter)

    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        writer.begin_attempt(2_000)
        binding = recovery._binding(json.loads((root / "resume.json").read_bytes()))
        prior = supervisor.history(binding)
        monkeypatch.setattr(recovery, "_create_file", opened)
        monkeypatch.setattr(recovery, "_write_shard_payload", stage)
        if alter != "none":
            with pytest.raises(ProductionResumeError, match="shard|inode|hardlink"):
                writer.publish("first", supplied)
            assert injected == [alter]
            assert not (root / "cells/first.json").exists()
            assert supervisor.history(binding) == prior
            return
        writer.publish("first", supplied)
        writer.publish("second", b"second")
        writer.settle_attempt()
        writer.seal("completed", "all present")
    sealed = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **kwargs
    )
    assert sealed.read_shard("first") == supplied


@pytest.mark.parametrize("change", ["none", "different_bytes", "same_bytes"])
def test_interrupted_terminal_link_keeps_original_shard_inode(
    isolated, monkeypatch, change
):
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    kwargs = dict(read_meter=_completed, supervisor=supervisor)

    def act():
        with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
            writer.begin_attempt(2_000)
            writer.publish("first", b"first")
            writer.publish("second", b"other")
            writer.settle_attempt()
            _kill_at(monkeypatch, "_publish_without_replace")
            writer.seal("completed", "all present")

    _child(act)
    kwargs["expected_identity"] = identity
    binding = recovery._binding(json.loads((root / "resume.json").read_bytes()))
    prior = supervisor.history(binding)
    assert prior[-1].kind == "link"
    target = root / "cells/first.json"
    if change == "none":
        recovery.finish_interrupted_p05a_seal(repo, _RUN, **kwargs)
        assert supervisor.history(binding)[-1].kind == "finalize"
        sealed = recovery.verify_sealed_p05a(repo, _RUN, **kwargs)
        assert sealed.read_shard("first") == b"first"
        return
    _replace(
        target,
        repo.parent / "foreign.json",
        target.read_bytes() if change == "same_bytes" else b"stale",
    )
    before = _snapshot(root)
    with pytest.raises(ProductionResumeError, match="inode|bytes changed"):
        recovery.finish_interrupted_p05a_seal(repo, _RUN, **kwargs)
    assert supervisor.history(binding) == prior
    assert _snapshot(root) == before


@pytest.mark.parametrize(
    "window", ["before_link", "after_link", "after_unlink", "manifest_link"]
)
def test_changes_before_finalization_cannot_advance_history(
    isolated, monkeypatch, window
):
    repo, root, _ = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    link = recovery._publish_without_replace
    unlink = Path.unlink
    target = root / "cells/first.json"
    staged = root / recovery._STAGED_SHARD
    injected = []

    def during_link(source, destination):
        link(source, destination)
        if window == "after_link" and destination == target:
            assert source.stat().st_nlink == 2
            source.write_bytes(b"other")
            injected.append(window)
        if window == "manifest_link" and destination.name == "manifest.json":
            _replace(target, repo.parent / "foreign.json", b"first")
            injected.append(window)

    def during_unlink(path, *args, **kwargs):
        unlink(path, *args, **kwargs)
        if window == "after_unlink" and path == staged:
            _replace(target, repo.parent / "foreign.json", b"first")
            injected.append(window)

    ensure = recovery._ensure_dirs

    def before_link(base, parent):
        ensure(base, parent)
        if window == "before_link" and parent == target.parent:
            staged.write_bytes(b"other")
            injected.append(window)

    with recovery.open_p05a_writer(
        repo, _RUN, read_meter=_completed, supervisor=supervisor
    ) as writer:
        writer.begin_attempt(2_000)
        binding = recovery._binding(json.loads((root / "resume.json").read_bytes()))
        monkeypatch.setattr(recovery, "_publish_without_replace", during_link)
        monkeypatch.setattr(recovery, "_ensure_dirs", before_link)
        monkeypatch.setattr(Path, "unlink", during_unlink)
        if window == "manifest_link":
            writer.publish("first", b"first")
            writer.publish("second", b"other")
            writer.settle_attempt()
            with pytest.raises(ProductionResumeError, match="inode"):
                writer.seal("completed", "all present")
            assert supervisor.history(binding)[-1].kind == "link"
        else:
            with pytest.raises(ProductionResumeError, match="inode|shard|publication"):
                writer.publish("first", b"first")
            event = supervisor.history(binding)[-1]
            assert event.kind == "publication"
            assert (
                json.loads(event.record)["sha256"]
                == hashlib.sha256(b"first").hexdigest()
            )
            if window == "before_link":
                assert not target.exists()
            if window == "after_link":
                assert staged.exists()
        assert injected == [window]


@pytest.mark.parametrize("window", ["shard_unlink", "manifest_unlink", "finalize"])
def test_real_death_after_unlink_or_final_append(isolated, monkeypatch, window):
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    kwargs = dict(read_meter=_completed, supervisor=supervisor)

    def act():
        unlink = Path.unlink
        append = recovery._append_supervisor

        def interrupted(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if (window == "shard_unlink" and path == root / recovery._STAGED_SHARD) or (
                window == "manifest_unlink" and path == root / recovery._STAGED_MANIFEST
            ):
                os.kill(os.getpid(), signal.SIGKILL)

        def appended(*args):
            append(*args)
            if window == "finalize" and args[-1].kind == "finalize":
                os.kill(os.getpid(), signal.SIGKILL)

        monkeypatch.setattr(Path, "unlink", interrupted)
        monkeypatch.setattr(recovery, "_append_supervisor", appended)
        with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
            writer.begin_attempt(2_000)
            writer.publish("first", b"first")
            writer.publish("second", b"other")
            writer.settle_attempt()
            writer.seal("completed", "all present")

    _child(act)
    kwargs["expected_identity"] = identity
    binding = recovery._binding(json.loads((root / "resume.json").read_bytes()))
    history = supervisor.history(binding)
    if window == "shard_unlink":
        assert history[-1].kind == "publication"
        with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
            assert writer.missing_shards == ("second",)
            assert writer.spent_cpu_microseconds == 100
        assert (root / "cells/first.json").read_bytes() == b"first"
        return
    if window == "manifest_unlink":
        assert history[-1].kind == "link"
        recovery.finish_interrupted_p05a_seal(repo, _RUN, **kwargs)
    assert supervisor.history(binding)[-1].kind == "finalize"
    sealed = recovery.verify_sealed_p05a(repo, _RUN, **kwargs)
    assert sealed.read_shard("first") == b"first"
    assert sealed.read_shard("second") == b"other"
