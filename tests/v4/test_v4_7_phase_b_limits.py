"""Exercise the Phase B kernel watchdog and guarded native file boundaries."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudgetError,
    _archive_usage,
)

_WORKER = """
import json
import os
import resource
import sys
import time
from pathlib import Path

from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    open_phase_archive_file,
    publish_phase_archive_file,
    run_budgeted,
)

root = Path(sys.argv[1]).resolve()
case = sys.argv[2]
soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
if case == "cpu":
    # Reproduce the CLI's startup soft limit, which the worker may raise.
    resource.setrlimit(resource.RLIMIT_CPU, (1, hard))
budget = PhaseBBudget(
    aggregate_cpu_seconds=12,
    supervisor_cpu_seconds=5,
    worker_cpu_seconds=3,
    retained_bytes=128 * 1024,
    temporary_bytes=64 * 1024,
    combined_bytes=(90 if case == "publish" else 192) * 1024,
    peak_rss_bytes=(160 if case == "rss" else 512) * 1024**2,
    termination_margin_seconds=3,
    parent_retained_bytes=32 * 1024,
)

def worker(emit, stop_requested):
    def send(kind, **fields):
        emit({"event": kind, "worker_cpu_seconds": time.process_time(), **fields})
    send("cell_started", cell_id="synthetic")
    send("stage_started", stage=case, stage_id=5)
    if case == "cpu":
        try:
            os.fork()
        except OSError:
            pass
        else:
            raise RuntimeError("unexpected worker process creation")
        while True:
            pass
    if case == "rss":
        allocations = []
        for _ in range(300):
            allocations.append(b"r" * (2 * 1024**2))
            time.sleep(0.05)
    if case == "unmetered":
        (root / "unmetered").write_bytes(b"unexpected")
    stage = root / ".phase_pending"
    stage.mkdir()
    source = stage / "test.partial"
    with open_phase_archive_file(source) as stream:
        if case == "temporary":
            stream.write(b"x" * (60 * 1024))
            stream.write(b"x" * (8 * 1024))
        else:
            stream.write(b"data" * (11 * 1024))
    publish_phase_archive_file(source, root / "archive.zip")
    source.unlink()
    send("stage_completed", stage=case, stage_id=5)
    if case == "incomplete":
        return {"status": "incomplete"}
    send("cell_complete", cell_id="synthetic")
    return {"status": "complete"}

summary = run_budgeted(
    worker, journal=root / "audit.jsonl", archive_root=root, limits=budget,
)
print(json.dumps(summary))
"""


def _run(case: str, tmp_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cwd = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-c", _WORKER, str(tmp_path), case],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(cwd / "src")},
        check=True,
        text=True,
        capture_output=True,
        timeout=28,
    )
    summary = json.loads(result.stdout)
    rows = [
        json.loads(line) for line in (tmp_path / "audit.jsonl").read_text().splitlines()
    ]
    assert summary == rows[-1]
    assert summary["terminal_cpu_upper_bound_seconds"] <= 12
    return summary, rows


def test_budgeted_worker_writes_and_charges_the_native_hardlink_peak(
    tmp_path: Path,
) -> None:
    result, rows = _run("complete", tmp_path)
    assert result["status"] == "completed"
    assert rows[0]["storage_enforcement"] == "prewrite_logical_bytes_and_publication"
    assert result["peak_temporary_bytes"] == 44 * 1024
    assert result["peak_combined_bytes"] >= 88 * 1024
    assert (tmp_path / "archive.zip").stat().st_size == 44 * 1024


def test_temporary_bytes_are_refused_before_write(tmp_path: Path) -> None:
    result, rows = _run("temporary", tmp_path)
    assert result["status"] == "censored"
    assert "temporary archive byte limit" in result["reason"]
    assert any(row["event"] == "censored" for row in rows)
    assert (tmp_path / ".phase_pending" / "test.partial").stat().st_size == 60 * 1024
    assert not (tmp_path / "archive.zip").exists()


def test_publication_rejects_the_combined_logical_peak(tmp_path: Path) -> None:
    result, _ = _run("publish", tmp_path)
    assert result["status"] == "censored"
    assert "combined archive byte limit" in result["reason"]
    assert not (tmp_path / "archive.zip").exists()
    assert (tmp_path / ".phase_pending" / "test.partial").is_file()


def test_kernel_cpu_limit_censors_a_busy_worker_and_retains_lower_bound(
    tmp_path: Path,
) -> None:
    result, rows = _run("cpu", tmp_path)
    assert result["status"] == "censored"
    assert result["reason"] == "worker kernel CPU limit"
    assert 2 <= result["worker_cpu_seconds"] <= 6
    assert result["total_cpu_seconds"] < result["terminal_cpu_upper_bound_seconds"]
    reasons = {row["scope"]: row for row in rows if row["event"] == "censored"}
    assert set(reasons) == {"cell", "stage"}
    assert reasons["stage"]["stage_id"] == 5
    assert reasons["stage"]["completion_cpu_lower_bound"] > 1


def test_watchdog_stops_rss_growth_and_reports_kernel_high_water(
    tmp_path: Path,
) -> None:
    result, rows = _run("rss", tmp_path)
    assert "RSS watchdog" in result["reason"], result
    assert result["status"] in {"censored", "limit_breach"}
    assert result["aggregate_rss_upper_bound_bytes"] == (
        result["supervisor_peak_rss_bytes"] + result["worker_peak_rss_bytes"]
    )
    assert any(row["event"] == "censored" for row in rows)


def test_unmetered_output_is_refused(tmp_path: Path) -> None:
    result, _ = _run("unmetered", tmp_path)
    assert result["status"] == "censored"
    assert "unmetered file open" in result["reason"]
    assert not (tmp_path / "unmetered").exists()


def test_incomplete_native_return_is_not_completed(tmp_path: Path) -> None:
    result, rows = _run("incomplete", tmp_path)
    assert result["status"] == "censored"
    assert any(row["event"] == "censored" and row["scope"] == "cell" for row in rows)


@pytest.mark.parametrize("concurrent", [False, True])
def test_task_directory_disappears_between_stat_and_descent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, concurrent: bool
) -> None:
    task = tmp_path / ".phase_runtime" / "task"
    events = task / "events"
    events.mkdir(parents=True)
    (task / "events.zip").write_bytes(b"published")
    (tmp_path / "manifest.json").write_bytes(b"{}")
    original_open = os.open

    def open_directory(
        path: str | Path, flags: int, *, dir_fd: int | None = None
    ) -> int:
        if dir_fd is not None and path == events.name:
            events.rmdir()
        return original_open(path, flags, dir_fd=dir_fd)

    with monkeypatch.context() as patched:
        patched.setattr(os, "open", open_directory)
        if concurrent:
            usage = _archive_usage(tmp_path, concurrent=True)
            assert (usage.retained, usage.temporary) == (2, len(b"published"))
        else:
            with pytest.raises(FileNotFoundError) as exc:
                _archive_usage(tmp_path)
            assert exc.value.filename == events.name

    assert not events.exists()


def test_task_file_disappears_between_listing_and_stat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disappearing = tmp_path / "extracted-cell.partial"
    disappearing.write_bytes(b"transient")
    archive = tmp_path / "events.zip"
    archive.write_bytes(b"published")
    original_scandir = os.scandir

    @contextmanager
    def scandir_with_unlink(fd: int) -> Iterator[Iterator[os.DirEntry[str]]]:
        with original_scandir(fd) as entries:

            def unlink_before_yield() -> Iterator[os.DirEntry[str]]:
                for entry in entries:
                    if entry.name == disappearing.name:
                        disappearing.unlink()
                    yield entry

            yield unlink_before_yield()

    monkeypatch.setattr(os, "scandir", scandir_with_unlink)
    usage = _archive_usage(tmp_path, concurrent=True)
    assert (usage.retained, usage.temporary) == (archive.stat().st_size, 0)
    assert not disappearing.exists()


@pytest.mark.parametrize("error", [errno.EACCES, errno.EIO, errno.ENOTDIR])
def test_supervisor_propagates_non_enoent_directory_open_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: int
) -> None:
    directory = tmp_path / "active"
    directory.mkdir()
    original_open = os.open

    def open_directory(
        path: str | Path, flags: int, *, dir_fd: int | None = None
    ) -> int:
        if dir_fd is not None and path == directory.name:
            raise OSError(error, os.strerror(error), path)
        return original_open(path, flags, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", open_directory)
    with pytest.raises(OSError) as exc:
        _archive_usage(tmp_path, concurrent=True)
    assert exc.value.errno == error


def test_supervisor_propagates_directory_enumeration_permission_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    directory = tmp_path / "active"
    directory.mkdir()
    inode = directory.stat().st_ino
    original_scandir = os.scandir

    def scandir(fd: int) -> Any:
        if os.fstat(fd).st_ino == inode:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), directory)
        return original_scandir(fd)

    monkeypatch.setattr(os, "scandir", scandir)
    with pytest.raises(PermissionError):
        _archive_usage(tmp_path, concurrent=True)


def test_supervisor_requires_the_archive_root(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        _archive_usage(tmp_path / "missing", concurrent=True)


@pytest.mark.parametrize("kind", ["symlink", "fifo"])
def test_supervisor_rejects_unsafe_member(tmp_path: Path, kind: str) -> None:
    member = tmp_path / "unsafe"
    if kind == "symlink":
        member.symlink_to(tmp_path / "absent", target_is_directory=True)
    else:
        os.mkfifo(member)
    with pytest.raises(PhaseBBudgetError, match="unsafe diagnostic archive member"):
        _archive_usage(tmp_path, concurrent=True)


def test_supervisor_does_not_follow_directory_swapped_for_symlink(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "archive"
    member = root / "active"
    member.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    original_open = os.open

    def open_directory(
        path: str | Path, flags: int, *, dir_fd: int | None = None
    ) -> int:
        if dir_fd is not None and path == member.name:
            member.rmdir()
            member.symlink_to(outside, target_is_directory=True)
        return original_open(path, flags, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", open_directory)
    with pytest.raises(OSError) as exc:
        _archive_usage(root, concurrent=True)
    assert exc.value.errno in (errno.ELOOP, errno.ENOTDIR)
