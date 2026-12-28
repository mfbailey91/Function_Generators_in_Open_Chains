"""External accounting checks with real small subprocesses and custody."""

import json
import os
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest
from test_p05a_recovery import _LIMITS, _RUN, _SHARDS, _isolated_repo
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.experiments.planar_paths import p05a_meter as meter_module
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as rec
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
    MeterUnavailable,
)

_SECRET = b"X" * 32


def test_worker_death_retry_meter_on_reopen(isolated):
    repo, root, identity = isolated
    path = repo.parent / "authority"
    store = DurableSupervisor.provision(path, _SECRET)
    kwargs = dict(supervisor=store, read_meter=store.read_meter)
    with rec.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        req = writer.begin_attempt(2_000_000)
        with pytest.raises(MeterUnavailable):
            AttemptMeter(store, replace(req, cpu_cap_microseconds=2_000_000.0), root)
        meter = AttemptMeter(store, req, root)
        with pytest.raises(MeterUnavailable):
            AttemptMeter(store, req, root)
        with tempfile.TemporaryFile() as output:
            with pytest.raises(ValueError, match="temporary file"):
                meter.run([sys.executable, "-V"], cwd=repo, stdout=output.fileno())
            assert (
                meter.run(
                    [sys.executable, "-c", "print('payload')"],
                    cwd=repo,
                    stdout=output,
                )
                == 0
            )
            output.seek(0)
            writer.publish("first", output.read())
        meter.observe({"name": "counter", "evaluated": 9})
        assert (
            meter.run(
                [sys.executable, "-c", "import os; os.kill(os.getpid(), 9)"], cwd=repo
            )
            == -signal.SIGKILL
        )
        receipt = meter.finish()
        assert receipt.status == "interrupted"
        assert receipt.cpu_microseconds > 0
        assert receipt.retained_bytes >= len(b"payload\n")
        assert receipt.temporary_bytes >= len(b"payload\n")
        assert receipt.combined_bytes >= receipt.retained_bytes + len(b"payload\n")
        assert receipt.rss_bytes > 0 and receipt.custody_event_count == 1
        assert store.read_meter(rec.SettlementRequest(**asdict(req))) is None
        assert writer.settle_attempt() == receipt
        with pytest.raises(MeterUnavailable):
            meter.finish()
    store = DurableSupervisor(path, _SECRET)
    assert store.events_for(req) == ({"name": "counter", "evaluated": 9},)
    assert len(store.measurements_for(req)["children"]) == 2
    assert store.measurements_for(req)["children"][1]["exit"] == -signal.SIGKILL
    with rec.open_p05a_writer(
        repo,
        _RUN,
        expected_identity=identity,
        read_meter=store.read_meter,
        supervisor=store,
    ) as writer:
        retry = writer.begin_attempt(950_000, kind="retry")
        meter = AttemptMeter(store, retry, root)
        writer.revalidate_retained("first", b"payload\n")
        writer.publish("second", b"second")
        again = meter.finish()
        assert again == writer.settle_attempt()
        assert again.status == "completed" and len(again.revalidated_shards) == 1
        assert again.custody_event_count == 2
        writer.seal("completed", "both shards")
    archive = rec.verify_sealed_p05a(
        repo,
        _RUN,
        expected_identity=identity,
        read_meter=store.read_meter,
        supervisor=store,
    )
    assert (
        archive.spent_cpu_microseconds
        == receipt.cpu_microseconds + again.cpu_microseconds
    )
    assert archive.read_shard("first") == b"payload\n"


def test_timeout_and_empty_custody(isolated):
    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "auth", _SECRET)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        with pytest.raises(ValueError):
            meter.run([sys.executable, "-V"], cwd=repo, stdout=subprocess.PIPE)
        assert (
            meter.run(
                [sys.executable, "-c", "import time;time.sleep(5)"],
                cwd=repo,
                wall_seconds=0.075,
            )
            < 0
        )
        receipt = meter.finish()
        assert receipt.custody_event_count == 0 and receipt.status == "censored"
        assert writer.settle_attempt() == receipt
        writer.seal("censored", "isolated wall cap")
        assert json.loads((root / "manifest.json").read_text())["status"] == "censored"


def test_meter_death_keeps_unknown_spending_held(isolated):
    repo, root, _ = isolated
    path = repo.parent / "auth"
    store = DurableSupervisor.provision(path, _SECRET)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        AttemptMeter(store, req, root)
        after = DurableSupervisor(path, _SECRET)
        assert after.read_meter(rec.SettlementRequest(**asdict(req))) is None
        with pytest.raises(MeterUnavailable):
            AttemptMeter(after, req, root)
        with pytest.raises(rec.ProductionResumeError, match="spending is unknown"):
            writer.settle_attempt()


def test_meter_requires_right_archive_before_spending(isolated):
    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "auth", _SECRET)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        dummy = repo.parent / "empty"
        dummy.mkdir()
        with pytest.raises(MeterUnavailable):
            AttemptMeter(store, req, dummy)
        meter = AttemptMeter(store, req, root)
        receipt = meter.finish()
        assert receipt.status == "completed"
        assert writer.settle_attempt() == receipt


def test_output_storage_watchdog_keeps_full_charge(isolated):
    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "auth", _SECRET)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        with tempfile.TemporaryFile() as capture:
            assert (
                meter.run(
                    [
                        sys.executable,
                        "-c",
                        "import os,time;os.ftruncate(1,1048577);time.sleep(5)",
                    ],
                    cwd=repo,
                    stdout=capture,
                )
                == -signal.SIGKILL
            )
        receipt = meter.finish()
        assert receipt.status == "censored" and receipt.temporary_bytes == 1048577
        assert store.measurements_for(req)["children"][0]["stop"] == "storage"
        with pytest.raises(rec.ProductionResumeError, match="resource caps"):
            writer.settle_attempt()


def test_authority_check_does_not_permit_overlapping_launch_or_finish(
    isolated, monkeypatch
):
    from contextlib import contextmanager
    from threading import Event

    repo, root, _ = isolated
    store = DurableSupervisor.provision(repo.parent / "auth", _SECRET)
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=store, read_meter=store.read_meter
    ) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        ready, release = Event(), Event()
        original = store._transaction

        @contextmanager
        def pause(*args, **kwargs):
            if not ready.is_set():
                ready.set()
                assert release.wait(5)
            with original(*args, **kwargs) as data:
                yield data

        monkeypatch.setattr(store, "_transaction", pause)
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(meter.run, [sys.executable, "-c", "pass"], cwd=repo)
            try:
                assert ready.wait(5)
                with pytest.raises(MeterUnavailable):
                    meter.run([sys.executable, "-c", "pass"], cwd=repo)
                with pytest.raises(MeterUnavailable):
                    meter.finish()
            finally:
                release.set()
            assert first.result() == 0
        assert meter.finish() == writer.settle_attempt()


@pytest.mark.parametrize("memory_mib", [8, 280])
def test_kernel_reap_peak_is_applied_before_another_child(
    tmp_path, monkeypatch, memory_mib
):
    repo, root, _ = _isolated_repo(
        tmp_path,
        monkeypatch,
        run_id=_RUN,
        shards=_SHARDS,
        configuration={
            "recovery_limits": _LIMITS | {"rss_bytes": 256 << 20},
            "allowance": {
                "generation_cpu_seconds": 10,
                "replay_cpu_seconds": 10,
                "retry_cpu_seconds": 1,
            },
        },
    )
    supervisor = meter_module.DurableSupervisor.provision(
        repo.parent / "owner", b"s" * 32
    )
    with rec.open_p05a_writer(
        repo, _RUN, supervisor=supervisor, read_meter=supervisor.read_meter
    ) as writer:
        request = writer.begin_attempt(2_000_000)
        meter = meter_module.AttemptMeter(supervisor, request, root)
        real_wait = os.wait4
        with monkeypatch.context() as patch:
            # Force the first poll to reap. The observation still comes from the
            # kernel and does not depend on the sampled worker RSS.
            patch.setattr(meter_module.os, "wait4", lambda pid, _: real_wait(pid, 0))
            assert (
                meter.run(
                    [
                        sys.executable,
                        "-S",
                        "-c",
                        "import sys\n"
                        "pages = bytearray(int(sys.argv[1]) << 20)\n"
                        "for pos in range(0, len(pages), 4096):\n"
                        "    pages[pos] = 1\n",
                        str(memory_mib),
                    ],
                    cwd=repo,
                )
                == 0
            )
        second = [sys.executable, "-S", "-c", "pass"]
        if memory_mib > 256:
            with pytest.raises(meter_module.MeterUnavailable):
                meter.run(second, cwd=repo)
        else:
            assert meter.run(second, cwd=repo) == 0
        receipt = meter.finish()
        children = supervisor.measurements_for(request)["children"]
        if memory_mib > 256:
            assert receipt.status == "censored"
            assert len(children) == 1 and children[0]["stop"] == "rss"
            assert children[0]["rss_bytes"] > 256 << 20
        else:
            assert receipt.status == "completed"
            assert len(children) == 2 and all(row["stop"] is None for row in children)
            assert writer.settle_attempt() == receipt
