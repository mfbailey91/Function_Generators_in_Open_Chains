"""Exercise shared P05A storage and reap-time memory under a tiny registry."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from test_p05a_recovery import _LIMITS, _RUN, _SHARDS, _isolated_repo
from test_p05a_recovery import isolated as isolated

from inequality_mechanisms.experiments.planar_paths import p05a_meter as meter_module
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as rec


def test_reusing_a_capture_inode_does_not_count_its_bytes_twice(isolated):
    repo, root, _ = isolated
    supervisor = meter_module.DurableSupervisor.provision(
        repo.parent / "owner", b"s" * 32
    )
    with (
        rec.open_p05a_writer(
            repo, _RUN, supervisor=supervisor, read_meter=supervisor.read_meter
        ) as writer,
        tempfile.TemporaryFile() as capture,
    ):
        request = writer.begin_attempt(2_000_000)
        meter = meter_module.AttemptMeter(supervisor, request, root)
        assert (
            meter.run(
                [sys.executable, "-S", "-c", "import os; os.ftruncate(1,600000)"],
                cwd=repo,
                stdout=capture,
                stderr=capture,
            )
            == 0
        )
        assert (
            meter.run(
                [sys.executable, "-S", "-c", "pass"],
                cwd=repo,
                stdout=capture,
                stderr=subprocess.DEVNULL,
            )
            == 0
        )
        receipt = meter.finish()
        assert receipt.status == "completed"
        assert receipt.temporary_bytes == 600_000
        assert writer.settle_attempt() == receipt


@pytest.mark.parametrize("capture_size", [100_000, 600_000])
def test_archive_publication_observes_the_concurrent_live_capture(
    isolated, capture_size
):
    repo, root, _ = isolated
    supervisor = meter_module.DurableSupervisor.provision(
        repo.parent / "owner", b"s" * 32
    )
    ready, release = repo.parent / "capture-ready", repo.parent / "release-worker"
    command = [
        sys.executable,
        "-S",
        "-c",
        "import os, pathlib, sys, time\n"
        "os.ftruncate(1, int(sys.argv[1]))\n"
        "pathlib.Path(sys.argv[2]).touch()\n"
        "while not pathlib.Path(sys.argv[3]).exists():\n"
        "    time.sleep(.01)\n",
        str(capture_size),
        str(ready),
        str(release),
    ]
    with (
        rec.open_p05a_writer(
            repo, _RUN, supervisor=supervisor, read_meter=supervisor.read_meter
        ) as writer,
        tempfile.TemporaryFile() as capture,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        request = writer.begin_attempt(6_000_000)
        meter = meter_module.AttemptMeter(supervisor, request, root)
        running = pool.submit(
            meter.run, command, cwd=repo, stdout=capture, stderr=subprocess.DEVNULL
        )
        decision = capture_size + 600_000 <= _LIMITS["temporary_bytes"]
        try:
            deadline = time.monotonic() + 4
            while (
                not ready.exists()
                and not running.done()
                and time.monotonic() < deadline
            ):
                time.sleep(0.005)
            assert ready.exists() and not running.done()
            assert os.fstat(capture.fileno()).st_size == capture_size
            if decision:
                writer.publish("first", b"x" * 600_000)
            else:
                with pytest.raises(rec.ProductionResumeError, match="storage budget"):
                    writer.publish("first", b"x" * 600_000)
                assert set(writer.missing_shards) == set(_SHARDS)
        finally:
            release.touch()
        assert running.result() == 0
        receipt = meter.finish()
        assert receipt.status == "completed"
        if decision:
            # Include the actual staged payload and concurrent ledger draft.
            assert receipt.temporary_bytes > capture_size + 600_000
            assert receipt.temporary_bytes <= _LIMITS["temporary_bytes"]
        else:
            assert receipt.temporary_bytes == capture_size
        assert writer.settle_attempt() == receipt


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
