"""Crash-window and custody checks in isolated resumable packages."""

from __future__ import annotations

import hashlib
import json
import math
import os
import signal
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from inequality_mechanisms.audits import v4_production_guard as guard
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery

_RUN = "isolated_recovery"
_SHARDS = {"first": "cells/first.json", "second": "cells/second.json"}
_LIMITS = {
    "cpu_microseconds": 10_000_000,
    "retained_bytes": 1 << 20,
    "temporary_bytes": 1 << 20,
    "combined_bytes": 2 << 20,
    "rss_bytes": 2 << 30,
    "max_attempts": 3,
}


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


@pytest.fixture
def isolated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, guard.ProductionIdentity]:
    """Use the actual common topology, source, and ledger validator."""
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "codex/planar-load-paths")
    _git(repo, "config", "user.name", "A5 isolated tests")
    _git(repo, "config", "user.email", "isolated-a5@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "frozen").mkdir()
    (repo / "frozen" / "evidence").write_text("protected bytes", encoding="utf-8")
    config = repo / "config.json"
    config.write_text(json.dumps({"recovery_limits": _LIMITS}), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "frozen operands")
    base = _git(repo, "rev-parse", "HEAD")
    root_rel = (guard.P05A_RESULT_PARENT / _RUN).as_posix()
    mission = repo / guard.P05A_MISSION_REL
    mission.parent.mkdir(parents=True)
    mission.write_text(
        json.dumps(
            {
                "schema_version": "planar.paths.mission.p05a.v1",
                "study_id": "planar_2r_p05a_v1",
                "run_admissions": {_RUN: {"expected_shards": _SHARDS}},
                "mission_id": "a5_test",
                "branch": "codex/planar-load-paths",
                "base_commit": base,
                "protected_roots": [
                    {
                        "path": "frozen",
                        "baseline_git_tree": _git(repo, "rev-parse", "HEAD:frozen"),
                    }
                ],
                "frozen_contracts": [],
                "stages": [{"id": "A5", "result_roots": [root_rel]}],
            }
        ),
        encoding="utf-8",
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "isolated registry")
    inputs = guard.CampaignInputs(
        guard.sha256_file(config),
        "b" * 64,
        "c" * 64,
        f"planar_2r_p05a_v1/{_RUN}",
    )
    source = _git(repo, "rev-parse", "HEAD")
    admission = SimpleNamespace(
        registered_root=root_rel,
        config=SimpleNamespace(path="config.json", sha256=inputs.config_digest),
        bank=SimpleNamespace(path="frozen/evidence", sha256=inputs.bank_digest),
        task=SimpleNamespace(path="frozen/evidence", sha256=inputs.task_digest),
        expected_shards=tuple(_SHARDS.items()),
        status="admitted",
    )
    # The parent branch tests P05A's exact admission policy. This fixture tests
    # the actual common guard and transactions in a tiny unrelated Git tree.
    monkeypatch.setattr(recovery, "inspect_p05a_run", lambda *_: admission)
    monkeypatch.setattr(guard, "_assert_planar_admission", lambda *a, **k: None)
    monkeypatch.setattr(
        recovery, "verify_p05a_admitted_inputs", lambda *_, **__: inputs
    )
    monkeypatch.setattr(
        recovery,
        "preflight_p05a_fresh",
        lambda repo, run_id: guard.preflight_fresh_generation(
            repo,
            registered_root=root_rel,
            inputs=inputs,
            mission_path=guard.P05A_MISSION_REL,
        ),
    )
    monkeypatch.setattr(
        recovery,
        "preflight_p05a_resume",
        lambda repo, run_id, **kwargs: guard.preflight_resume_generation(
            repo,
            registered_root=root_rel,
            expected_shards=_SHARDS,
            mission_path=guard.P05A_MISSION_REL,
            **kwargs,
        ),
    )
    return (
        repo,
        repo / root_rel,
        guard.ProductionIdentity(
            source,
            inputs.config_digest,
            inputs.bank_digest,
            inputs.task_digest,
            inputs.campaign_id,
        ),
    )


def _meter(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
    return recovery.MeterReceipt(
        request.attempt_id,
        request.binding_sha256,
        "interrupted",
        100,
        100,
        100,
        200,
        10_000,
        hashlib.sha256(request.attempt_id.encode()).hexdigest(),
    )


def _kill_at(monkeypatch: pytest.MonkeyPatch, hook: str) -> None:
    original = getattr(recovery, hook)

    def interrupted(*args: Any, **kwargs: Any) -> Any:
        result = original(*args, **kwargs)
        os.kill(os.getpid(), signal.SIGKILL)
        return result

    monkeypatch.setattr(recovery, hook, interrupted)


def _child(action: Any) -> None:
    pid = os.fork()
    if pid == 0:
        try:
            action()
        except BaseException:
            import traceback

            traceback.print_exc()
            os._exit(5)
        os._exit(0)
    _, status = os.waitpid(pid, 0)
    assert os.waitstatus_to_exitcode(status) == -signal.SIGKILL


def _snapshot(root: Path) -> dict[str, tuple[int, bytes]]:
    return {
        p.relative_to(root).as_posix(): (p.stat().st_ino, p.read_bytes())
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.mark.parametrize(
    "window", ["before", "partial", "publish", "checkpoint", "finalize"]
)
def test_kill_and_resume_preserve_owned_bytes(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    window: str,
) -> None:
    repo, root, identity = isolated

    def act() -> None:
        with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
            writer.begin_attempt(2_000)
            if window == "before":
                os.kill(os.getpid(), signal.SIGKILL)
            if window == "partial":
                original = recovery._write_shard_payload

                def partial(fd: int, data: bytes) -> None:
                    if data == b"first":
                        os.write(fd, data[:2])
                        os.fsync(fd)
                        os.kill(os.getpid(), signal.SIGKILL)
                    original(fd, data)

                monkeypatch.setattr(recovery, "_write_shard_payload", partial)
            elif window == "publish":
                _kill_at(monkeypatch, "_publish_without_replace")
            writer.publish("first", b"first")
            if window == "checkpoint":
                os.kill(os.getpid(), signal.SIGKILL)
            writer.publish("second", b"second")
            writer.settle_attempt()
            _kill_at(monkeypatch, "_write_manifest_draft")
            writer.seal("completed", "all roster items accounted")

    _child(act)
    before = _snapshot(root)
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=_meter,
        expected_identity=identity,
    ) as writer:
        assert writer.spent_cpu_microseconds == 100
        missing = writer.missing_shards
        if missing:
            writer.begin_attempt(2_000)
            for item in missing:
                writer.publish(item, item.encode())
            writer.settle_attempt()
        writer.seal("completed", "all roster items accounted")
    after = _snapshot(root)
    assert after["cells/first.json"][1] == b"first"
    assert after["cells/second.json"][1] == b"second"
    for name in ("cells/first.json", "cells/second.json"):
        if name in before:
            assert before[name] == after[name]
    with pytest.raises(guard.ProductionResumeError, match="finalized"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            expected_identity=identity,
        ):
            pytest.fail("terminal manifest reopened")
    manifest = json.loads(after["manifest.json"][1])
    assert manifest["status"] == "completed"
    assert manifest["p05a"]["spent_cpu_microseconds"] in (100, 200)


def test_unknown_charge_and_foreign_member_fail_before_any_write(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
        writer.begin_attempt(2_000)
        writer.publish("first", b"first")
    before = _snapshot(root)
    with pytest.raises(guard.ProductionResumeError, match="unknown"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=lambda _: None,
            expected_identity=identity,
        ):
            pytest.fail("unknown spending authorized")
    assert _snapshot(root) == before

    stranger = root / "cells/second.json"
    stranger.write_bytes(b"other work")
    before = _snapshot(root)
    with pytest.raises(guard.ProductionResumeError, match="unverified"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            expected_identity=identity,
        ):
            pytest.fail("foreign shard authorized")
    assert _snapshot(root) == before


def test_exclusive_writer_and_exhausted_cap(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
        with pytest.raises(guard.ProductionResumeError, match="exclusive"):
            with recovery.open_p05a_writer(
                repo,
                _RUN,
                read_meter=_meter,
                expected_identity=identity,
            ):
                pytest.fail("writer lock allowed two holders")
        before = _snapshot(root)
        with pytest.raises(guard.ProductionResumeError, match="exhausted"):
            writer.begin_attempt(_LIMITS["cpu_microseconds"] + 1)
        assert _snapshot(root) == before


@pytest.mark.parametrize("alteration", ["completed", "receipt", "source", "symlink"])
def test_resume_rejects_tamper_without_mutation(
    isolated: tuple[Path, Path, guard.ProductionIdentity], alteration: str
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
        writer.begin_attempt(2_000)
        writer.publish("first", b"first")
        writer.settle_attempt()
    if alteration == "completed":
        (root / "cells/first.json").write_bytes(b"altered")
    if alteration == "receipt":
        ledger = root / "resume.json"
        payload = json.loads(ledger.read_bytes())
        payload["p05a"]["attempts"][0]["receipt"]["cpu_microseconds"] += 1
        payload["p05a"]["spent_cpu_microseconds"] += 1
        ledger.write_text(json.dumps(payload), encoding="utf-8")
    if alteration == "source":
        _git(repo, "commit", "-qm", "new source", "--allow-empty")
    if alteration == "symlink":
        (root / "cells/second.json").symlink_to(root / "cells/first.json")
    before = _snapshot(root)
    with pytest.raises(
        (guard.ProductionResumeError, guard.ProductionPathError),
        match="mismatch|changed|source revision|symlink",
    ):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            expected_identity=identity,
        ):
            pytest.fail("altered, aliased or stale archive accepted")
    assert _snapshot(root) == before


def test_censor_is_terminal_and_retains_charge(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated

    def censored(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
        return replace(_meter(request), status="censored")

    with recovery.open_p05a_writer(repo, _RUN, read_meter=censored) as writer:
        writer.begin_attempt(2_000)
        writer.publish("first", b"first")
        writer.settle_attempt()
        with pytest.raises(guard.ProductionResumeError, match="terminal"):
            writer.begin_attempt(2_000)
        writer.seal("censored", "memory watchdog")
    before = _snapshot(root)
    package = json.loads(before["manifest.json"][1])
    assert package["missing_shard_ids"] == ["second"]
    assert package["p05a"]["spent_cpu_microseconds"] == 100
    assert package["p05a"]["peak_metered"]["rss_bytes"] == 10_000
    with pytest.raises(guard.ProductionResumeError, match="finalized"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=censored,
            expected_identity=identity,
        ):
            pytest.fail("sealed censor reopened")
    assert _snapshot(root) == before


def test_sigkill_charge_from_actual_wait4_receipt(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated

    def no_meter(_: recovery.AttemptRequest) -> None:
        return None

    pid = os.fork()
    if pid == 0:
        try:
            with recovery.open_p05a_writer(repo, _RUN, read_meter=no_meter) as writer:
                writer.begin_attempt(2_000_000)
                writer.publish("first", b"first")
                os.kill(os.getpid(), signal.SIGKILL)
        finally:
            os._exit(5)

    child, status, usage = os.wait4(pid, 0)
    assert child == pid and os.waitstatus_to_exitcode(status) == -signal.SIGKILL
    ledger = json.loads((root / "resume.json").read_bytes())
    attempt = recovery.AttemptRequest(**ledger["p05a"]["attempts"][0]["request"])
    charge = math.ceil(1_000_000 * (usage.ru_utime + usage.ru_stime))
    rss = usage.ru_maxrss * (1 if sys.platform == "darwin" else 1024)
    reading = {
        "attempt": attempt.attempt_id,
        "binding": attempt.binding_sha256,
        "signal": status,
        "cpu_microseconds": charge,
        "rss": rss,
    }
    receipt = recovery.MeterReceipt(
        attempt.attempt_id,
        attempt.binding_sha256,
        "interrupted",
        charge,
        0,
        0,
        0,
        rss,
        hashlib.sha256(json.dumps(reading, sort_keys=True).encode()).hexdigest(),
    )

    def actual_meter(request: recovery.AttemptRequest) -> recovery.MeterReceipt | None:
        return receipt if request == attempt else None

    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=actual_meter,
        expected_identity=identity,
    ) as writer:
        assert writer.missing_shards == ("second",)
        assert writer.spent_cpu_microseconds == charge
    retained = json.loads((root / "resume.json").read_bytes())
    assert retained["p05a"]["peak_metered"]["rss_bytes"] == rss
    assert (
        retained["p05a"]["attempts"][0]["receipt"]["journal_sha256"]
        == receipt.journal_sha256
    )


def test_sealed_readback_rehashes_members_and_preserves_terminal_link(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, root, identity = isolated

    def act() -> None:
        with recovery.open_p05a_writer(repo, _RUN, read_meter=_meter) as writer:
            writer.begin_attempt(2_000)
            writer.publish("first", b"first")
            writer.publish("second", b"second")
            writer.settle_attempt()
            _kill_at(monkeypatch, "_publish_without_replace")
            writer.seal("completed", "all roster items accounted")

    _child(act)
    before = _snapshot(root)
    with pytest.raises(guard.ProductionResumeError, match="finalized"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            expected_identity=identity,
        ):
            pytest.fail("published terminal marker reopened")
    package = recovery.verify_sealed_p05a(
        repo,
        _RUN,
        expected_identity=identity,
        read_meter=_meter,
    )
    assert package.status == "completed"
    assert not package.missing_shard_ids and package.interrupted_final_link
    assert package.protected_locks == 1 and package.spent_cpu_microseconds == 100
    assert package.read_shard("second") == b"second"
    assert _snapshot(root) == before
    (root / "cells/second.json").write_bytes(b"tampered")
    with pytest.raises(guard.ProductionResumeError, match="bytes changed"):
        package.read_shard("second")
    with pytest.raises(guard.ProductionResumeError, match="bytes changed"):
        recovery.verify_sealed_p05a(
            repo,
            _RUN,
            expected_identity=identity,
            read_meter=_meter,
        )
