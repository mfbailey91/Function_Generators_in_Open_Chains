"""Check the staged scientific bytes agree with the supplied publication."""

import json

import pytest
from p05a2_supervisor_fixture import FixtureSupervisor
from test_p05a2_portable_recovery import _completed
from test_p05a_recovery import _RUN
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery


@pytest.mark.parametrize("alter", [False, True])
def test_staged_bytes_must_equal_publication_argument(isolated, monkeypatch, alter):
    repo, root, identity = isolated
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    kwargs = dict(read_meter=_completed, supervisor=supervisor)
    original = recovery._write_shard_payload
    supplied = b'{"score":1}'

    def stage(fd, data):
        original(fd, data)
        if alter and data == supplied:
            path = root / recovery._STAGED_SHARD
            before = path.stat().st_ino
            path.write_bytes(b'{"score":2}')
            assert before == path.stat().st_ino
            assert path.stat().st_size == len(supplied)

    with recovery.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        writer.begin_attempt(2_000)
        binding = recovery._binding(json.loads((root / "resume.json").read_bytes()))
        prior = supervisor.history(binding)
        monkeypatch.setattr(recovery, "_write_shard_payload", stage)
        try:
            writer.publish("first", supplied)
        except ProductionResumeError:
            assert alter
            assert not (root / "cells/first.json").exists()
            assert supervisor.history(binding) == prior
            return
        writer.publish("second", b"second")
        writer.settle_attempt()
        writer.seal("completed", "all present")
    sealed = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, **kwargs
    )
    assert sealed.read_shard("first") == supplied
    assert not alter
