"""Exercise publication custody at the finalization boundary in an isolated repo."""

import json

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_portable_recovery import _completed
from test_p05a_recovery import _RUN, _child, _kill_at, _snapshot
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery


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
    replacement = repo.parent / "foreign.json"
    replacement.write_bytes(target.read_bytes() if change == "same_bytes" else b"stale")
    assert target.stat().st_ino != replacement.stat().st_ino
    replacement.replace(target)
    before = _snapshot(root)
    with pytest.raises(ProductionResumeError, match="inode|bytes changed"):
        recovery.finish_interrupted_p05a_seal(repo, _RUN, **kwargs)
    assert supervisor.history(binding) == prior
    assert _snapshot(root) == before
