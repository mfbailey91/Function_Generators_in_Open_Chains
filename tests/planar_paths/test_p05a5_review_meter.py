"""Exercise shared P05A storage and reap-time memory under a tiny registry."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from p05a4_supervisor_case import run_supervisor_case
from test_p05a_recovery import _LIMITS, _RUN, _SHARDS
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
    request, tmp_path, memory_mib
):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")
