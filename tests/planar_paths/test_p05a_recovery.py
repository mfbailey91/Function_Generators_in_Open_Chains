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
from p05a2_supervisor_fixture import FixtureSupervisor

from inequality_mechanisms.audits import v4_production_guard as guard
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as recovery

_RUN = "isolated_recovery"
_SHARDS = {"first": "cells/first.json", "second": "cells/second.json"}
_LIMITS = {
    "cpu_microseconds": 21_000_000,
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
    FixtureSupervisor.create(tmp_path.resolve() / "supervisor.sqlite")
    return _isolated_repo(
        tmp_path,
        monkeypatch,
        run_id=_RUN,
        shards=_SHARDS,
        configuration={
            "recovery_limits": _LIMITS,
            "allowance": {
                "generation_cpu_seconds": 10,
                "replay_cpu_seconds": 10,
                "retry_cpu_seconds": 1,
            },
        },
    )


def _isolated_repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    run_id: str,
    shards: dict[str, str],
    configuration: dict[str, Any],
) -> tuple[Path, Path, guard.ProductionIdentity]:
    """Commit a tiny fixture registry before exercising the shared writer."""
    assert run_id.startswith("isolated_") or run_id == "p05a_rehearsal_v1"
    repo = tmp_path.resolve() / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "codex/planar-load-paths")
    _git(repo, "config", "user.name", "A5 isolated tests")
    _git(repo, "config", "user.email", "isolated-a5@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    (repo / "frozen").mkdir()
    (repo / "frozen" / "evidence").write_text("protected bytes", encoding="utf-8")
    config = repo / "config.json"
    config.write_text(json.dumps(configuration), encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-qm", "frozen operands")
    base = _git(repo, "rev-parse", "HEAD")
    root_rel = (guard.P05A_RESULT_PARENT / run_id).as_posix()
    mission = repo / guard.P05A_MISSION_REL
    mission.parent.mkdir(parents=True)
    mission.write_text(
        json.dumps(
            {
                "schema_version": "planar.paths.mission.p05a.v1",
                "study_id": "planar_2r_p05a_v1",
                "run_admissions": {run_id: {"expected_shards": shards}},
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
        f"planar_2r_p05a_v1/{run_id}",
    )
    source = _git(repo, "rev-parse", "HEAD")
    admission = SimpleNamespace(
        registered_root=root_rel,
        config=SimpleNamespace(path="config.json", sha256=inputs.config_digest),
        bank=SimpleNamespace(path="frozen/evidence", sha256=inputs.bank_digest),
        task=SimpleNamespace(path="frozen/evidence", sha256=inputs.task_digest),
        expected_shards=tuple(shards.items()),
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
            expected_shards=shards,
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
        custody_event_count=request.custody_event_count
        if isinstance(request, recovery.SettlementRequest)
        else 0,
        custody_sha256=request.custody_sha256
        if isinstance(request, recovery.SettlementRequest)
        else hashlib.sha256(b"[]\n").hexdigest(),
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
    "window",
    [
        "before",
        "partial",
        "publish",
        "checkpoint",
        "finalize",
        "authorized_before_link",
    ],
)
def test_kill_and_resume_preserve_owned_bytes(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    window: str,
) -> None:
    repo, root, identity = isolated

    def meter(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
        receipt = _meter(request)
        if request.attempt_id == "attempt_0001":
            return (
                replace(receipt, status="completed")
                if window in {"finalize", "authorized_before_link"}
                else receipt
            )
        retained = ("first", hashlib.sha256(b"first").hexdigest())
        return replace(
            receipt,
            status="completed",
            revalidated_shards=(retained,)
            if window in {"publish", "checkpoint"}
            else (),
        )

    def act() -> None:
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
        ) as writer:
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
            if window == "authorized_before_link":
                append = recovery._append_supervisor

                def die_after_link(*args: Any) -> None:
                    append(*args)
                    if args[-1].kind == "link":
                        os.kill(os.getpid(), signal.SIGKILL)

                monkeypatch.setattr(recovery, "_append_supervisor", die_after_link)
            else:
                _kill_at(monkeypatch, "_write_manifest_draft")
            writer.seal("completed", "all roster items accounted")

    _child(act)
    before = _snapshot(root)
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
        expected_identity=identity,
    ) as writer:
        assert writer.spent_cpu_microseconds == 100
        missing = writer.missing_shards
        if missing:
            writer.begin_attempt(2_000, kind="retry")
            if window in {"publish", "checkpoint"}:
                writer.revalidate_retained("first", b"first")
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
            read_meter=meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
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
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=_meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
        writer.begin_attempt(2_000)
        writer.publish("first", b"first")
    before = _snapshot(root)
    with pytest.raises(guard.ProductionResumeError, match="unknown"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=lambda _: None,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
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
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            expected_identity=identity,
        ):
            pytest.fail("foreign shard authorized")
    assert _snapshot(root) == before


def test_exclusive_writer_and_exhausted_cap(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=_meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
        with pytest.raises(guard.ProductionResumeError, match="exclusive"):
            with recovery.open_p05a_writer(
                repo,
                _RUN,
                read_meter=_meter,
                supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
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
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=_meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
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
    with (
        pytest.raises(
            (guard.ProductionResumeError, guard.ProductionPathError),
            match="mismatch|changed|source revision|symlink|durable attempt journal",
        ),
        recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            expected_identity=identity,
        ),
    ):
        pytest.fail("altered, aliased or stale archive accepted")
    assert _snapshot(root) == before


def test_censor_is_terminal_and_retains_charge(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated

    def censored(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
        return replace(_meter(request), status="censored")

    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=censored,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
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
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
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
            with recovery.open_p05a_writer(
                repo,
                _RUN,
                read_meter=no_meter,
                supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            ) as writer:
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
    published = recovery._settlement_request(attempt, ledger["p05a"])
    reading = {
        "custody_event_count": published.custody_event_count,
        "custody_sha256": published.custody_sha256,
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
        custody_event_count=published.custody_event_count,
        custody_sha256=published.custody_sha256,
    )

    def actual_meter(
        request: recovery.SettlementRequest,
    ) -> recovery.MeterReceipt | None:
        return receipt if request == published else None

    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=actual_meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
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


@pytest.mark.parametrize("window", ["after_link", "after_cleanup"])
def test_locked_interrupted_finalization_never_reopens_sealed_package(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    window: str,
) -> None:
    repo, root, identity = isolated

    def meter(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
        return replace(_meter(request), status="completed")

    def act() -> None:
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
        ) as writer:
            writer.begin_attempt(2_000)
            writer.publish("first", b"first")
            writer.publish("second", b"second")
            writer.settle_attempt()
            if window == "after_link":
                _kill_at(monkeypatch, "_publish_without_replace")
            else:
                append = recovery._append_supervisor

                def die_before_finalize(*args: Any) -> None:
                    if args[-1].kind == "finalize":
                        os.kill(os.getpid(), signal.SIGKILL)
                    append(*args)

                monkeypatch.setattr(recovery, "_append_supervisor", die_before_finalize)
            writer.seal("completed", "all roster items accounted")

    _child(act)
    before = _snapshot(root)
    with pytest.raises(guard.ProductionResumeError, match="finalized"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            expected_identity=identity,
        ):
            pytest.fail("published terminal marker reopened")
    supervisor = FixtureSupervisor(repo.parent / "supervisor.sqlite")
    with pytest.raises(
        guard.ProductionResumeError,
        match="staged finalization draft|finalization is incomplete",
    ):
        recovery.verify_sealed_p05a(
            repo,
            _RUN,
            expected_identity=identity,
            read_meter=meter,
            supervisor=supervisor,
        )
    assert _snapshot(root) == before
    recovery.finish_interrupted_p05a_seal(
        repo, _RUN, expected_identity=identity, read_meter=meter, supervisor=supervisor
    )
    package = recovery.verify_sealed_p05a(
        repo, _RUN, expected_identity=identity, read_meter=meter, supervisor=supervisor
    )
    assert package.status == "completed"
    assert not package.missing_shard_ids and not package.interrupted_final_link
    assert package.protected_locks == 1 and package.spent_cpu_microseconds == 100
    assert package.read_shard("second") == b"second"
    before.pop(".v4_pending/manifest.json.partial", None)
    assert _snapshot(root) == before
    with pytest.raises(
        guard.ProductionResumeError, match="no matching unfinalized supervisor link"
    ):
        recovery.finish_interrupted_p05a_seal(
            repo,
            _RUN,
            expected_identity=identity,
            read_meter=meter,
            supervisor=supervisor,
        )
    (root / "cells/second.json").write_bytes(b"tampered")
    with pytest.raises(guard.ProductionResumeError, match="bytes changed"):
        package.read_shard("second")
    with pytest.raises(guard.ProductionResumeError, match="bytes changed"):
        recovery.verify_sealed_p05a(
            repo,
            _RUN,
            expected_identity=identity,
            read_meter=meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
        )


def test_rolled_back_ledger_cannot_erase_charge_or_reissue_attempt(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, identity = isolated
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=_meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
        ledger = root / "resume.json"
        initial = ledger.read_bytes()
        first = writer.begin_attempt(2_000)
        assert first.attempt_id == "attempt_0001"
        assert writer.settle_attempt().cpu_microseconds == 100

    ledger.write_bytes(initial)
    before = _snapshot(root)
    with pytest.raises(guard.ProductionResumeError, match="durable attempt journal"):
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            expected_identity=identity,
        ):
            pytest.fail("rolled-back ledger authorized work")
    assert _snapshot(root) == before
    records = (root / "attempt_journal.jsonl").read_bytes()
    assert b'"cpu_microseconds":100' in records


def test_separate_generation_replay_and_retry_cpu_partitions(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
) -> None:
    repo, root, _identity = isolated

    def meter(request: recovery.AttemptRequest) -> recovery.MeterReceipt:
        charge = 1_000_000 if request.kind == "retry" else 8_000_000
        return replace(_meter(request), status="completed", cpu_microseconds=charge)

    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
        before = _snapshot(root)
        with pytest.raises(guard.ProductionResumeError, match="phase CPU"):
            writer.begin_attempt(10_000_001)
        assert _snapshot(root) == before
        writer.begin_attempt(8_000_000)
        writer.settle_attempt()
        with pytest.raises(guard.ProductionResumeError, match="phase CPU"):
            writer.begin_attempt(1_000_001, kind="retry")
        writer.begin_attempt(1_000_000, kind="retry")
        writer.settle_attempt()
        writer.begin_attempt(8_000_000, phase="independent_replay")
        writer.settle_attempt()
        assert writer.spent_cpu_microseconds == 17_000_000


def _verified_recovery_fixture(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr(
        sys.modules[__name__],
        "_SHARDS",
        {
            "generation/first": "cells/a.json",
            "generation/second": "cells/b.json",
            "independent_replay/first": "replay/a.json",
        },
    )
    return request.getfixturevalue("isolated")


@pytest.mark.parametrize(
    "verification",
    ["missing", "exact", "different", "cross_phase", "wrong_meter", "foreign"],
)
def test_interrupted_publication_requires_exact_metered_same_phase_retry(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    verification: str,
) -> None:
    repo, root, identity = _verified_recovery_fixture(request, monkeypatch)
    shard_id = "generation/first"
    digest = hashlib.sha256(b"first").hexdigest()

    def meter(attempt: recovery.AttemptRequest) -> recovery.MeterReceipt:
        receipt = _meter(attempt)
        if attempt.attempt_id == "attempt_0001":
            return receipt
        checks = ()
        if attempt.kind == "retry" and verification in {"exact", "wrong_meter"}:
            checks = ((shard_id, digest if verification == "exact" else "9" * 64),)
        return replace(receipt, status="completed", revalidated_shards=checks)

    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    ) as writer:
        writer.begin_attempt(2_000)
        writer.publish(shard_id, b"first")

    original = _snapshot(root)["cells/a.json"]
    with recovery.open_p05a_writer(
        repo,
        _RUN,
        read_meter=meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
        expected_identity=identity,
    ) as writer:
        assert writer.spent_cpu_microseconds == 100
        if verification == "cross_phase":
            writer.begin_attempt(2_000, phase="independent_replay")
            with pytest.raises(guard.ProductionResumeError, match="same phase"):
                writer.revalidate_retained(shard_id, b"first")
            return
        writer.begin_attempt(2_000, kind="retry")
        if verification == "different":
            with pytest.raises(guard.ProductionResumeError, match="regenerated bytes"):
                writer.revalidate_retained(shard_id, b"other")
            return
        if verification == "foreign":
            with pytest.raises(guard.ProductionResumeError, match="retained publisher"):
                writer.revalidate_retained("generation/foreign", b"first")
            return
        if verification in {"exact", "wrong_meter"}:
            writer.revalidate_retained(shard_id, b"first")
        writer.publish("generation/second", b"second")
        if verification == "wrong_meter":
            with pytest.raises(guard.ProductionResumeError, match="retry metering"):
                writer.settle_attempt()
            return
        writer.settle_attempt()
        writer.begin_attempt(2_000, phase="independent_replay")
        writer.publish("independent_replay/first", b"first")
        writer.settle_attempt()
        if verification == "missing":
            before = _snapshot(root)
            with pytest.raises(
                guard.ProductionResumeError, match="retained shard requires"
            ):
                writer.seal("completed", "all files published")
            assert _snapshot(root) == before
            return
        writer.seal("completed", "all files independently verified")
    sealed = recovery.verify_sealed_p05a(
        repo,
        _RUN,
        expected_identity=identity,
        read_meter=meter,
        supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
    )
    assert sealed.spent_cpu_microseconds == 300
    assert sealed.read_shard(shard_id) == original[1]
    assert _snapshot(root)["cells/a.json"] == original
    assert dict(sealed.published_by)[shard_id] == "attempt_0001"
    (proof,) = sealed.retained_verifications
    assert (
        proof.shard_id,
        proof.sha256,
        proof.publisher_attempt_id,
        proof.retry_attempt_id,
    ) == (
        shard_id,
        digest,
        "attempt_0001",
        "attempt_0002",
    )


@pytest.mark.parametrize(
    "window", ["root", "initial_ledger", "reservation", "pre_inode", "settlement"]
)
def test_early_kill_and_journal_checkpoint_gaps_fail_closed(
    isolated: tuple[Path, Path, guard.ProductionIdentity],
    monkeypatch: pytest.MonkeyPatch,
    window: str,
) -> None:
    repo, root, identity = isolated

    def act() -> None:
        if window == "root":

            def just_created(_root: Path):
                os.kill(os.getpid(), signal.SIGKILL)

            monkeypatch.setattr(recovery, "_locked", just_created)
        if window == "initial_ledger":
            _kill_at(monkeypatch, "_create_attempt_journal")
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
        ) as writer:
            if window == "reservation":
                _kill_at(monkeypatch, "_append_attempt_event")
            writer.begin_attempt(2_000)
            if window == "pre_inode":
                original = recovery._create_file

                def stage(path: Path) -> int:
                    fd = original(path)
                    if path.name == "shard.partial":
                        os.kill(os.getpid(), signal.SIGKILL)
                    return fd

                monkeypatch.setattr(recovery, "_create_file", stage)
                writer.publish("first", b"first")
            else:
                _kill_at(monkeypatch, "_append_attempt_event")
                writer.settle_attempt()

    _child(act)
    before = _snapshot(root)
    if window == "settlement":
        with recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            expected_identity=identity,
        ) as writer:
            assert writer.spent_cpu_microseconds == 100
        return
    with (
        pytest.raises(
            guard.ProductionResumeError,
            match="initial ledger|durable attempt journal|inode is unknown",
        ),
        recovery.open_p05a_writer(
            repo,
            _RUN,
            read_meter=_meter,
            supervisor=FixtureSupervisor(repo.parent / "supervisor.sqlite"),
            expected_identity=identity,
        ),
    ):
        pytest.fail("uncheckpointed transaction authorized")
    assert _snapshot(root) == before
