"""Exercise the live timing observer using no scientific input or worker."""

from __future__ import annotations

import ctypes
import errno
import os
import resource
import subprocess
import sys
import time
from typing import Any

import pytest

from inequality_mechanisms.experiments.planar_paths import p05a_tree

# Synchronize across two setsid boundaries. Each process has bounded lifetime
# even if the test runner exits unexpectedly.
_CHILD = """
import subprocess, sys, time
with subprocess.Popen(
    [sys.executable, "-IB", "-c",
     "import time; time.sleep(10)"],
    start_new_session=True
) as grandchild:
    try:
        while time.process_time() < .05:
            pass
        print(grandchild.pid, time.process_time(), flush=True)
        sys.stdin.buffer.read(1)
    finally:
        grandchild.terminate()
        grandchild.wait()
"""


def _cpu() -> float:
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + usage.ru_utime + usage.ru_stime


def test_live_tree_and_reaped_cpu() -> None:
    if sys.platform != "darwin":
        with pytest.raises(OSError, match="requires Darwin"):
            p05a_tree.tree_sample()
        return
    root = os.getpid()
    # Exclude unrelated children reaped earlier in a long pytest process.
    start_lower = _cpu()
    before = p05a_tree.tree_sample()[root]
    start_upper = _cpu()
    assert before[0] > 0
    with subprocess.Popen(
        [sys.executable, "-IB", "-c", _CHILD],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        start_new_session=True,
    ) as child:
        assert child.stdout and child.stdin
        assert not p05a_tree.still_observed(child.pid)
        assert p05a_tree.tree_sample()[child.pid][0] > 0
        assert p05a_tree.still_observed(child.pid)
        grandchild, child_seconds = child.stdout.readline().split()
        try:
            rows = p05a_tree.tree_sample()
            assert all(rows[pid][0] > 0 for pid in (root, child.pid, int(grandchild)))
            assert float(child_seconds) - 0.001 <= rows[child.pid][1]
            assert rows[child.pid][1] <= float(child_seconds) + 0.05
            assert rows[root][1] >= before[1]
        finally:
            child.stdin.close()
            assert child.wait(timeout=5) == 0
    assert not p05a_tree.still_observed(child.pid)
    lower = _cpu()
    after = p05a_tree.tree_sample()
    upper = _cpu()
    assert child.pid not in after and int(grandchild) not in after
    delta = after[root][1] - before[1]
    assert lower - start_upper - 0.001 <= delta <= upper - start_lower + 0.001
    assert delta >= float(child_seconds) - 0.001


def test_no_silent_telemetry_loss(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "platform", "unsupported")
    with pytest.raises(OSError, match="requires Darwin"):
        p05a_tree._DarwinTree()


def test_child_loss_and_reparenting(monkeypatch: pytest.MonkeyPatch) -> None:
    tree = object.__new__(p05a_tree._DarwinTree)
    tree._previous = {}
    tree._seconds_per_tick = 1.0
    children = {1: [2, 3], 2: [], 3: []}
    starts = {1: 11, 2: 12}

    def read(pid: int) -> p05a_tree._Usage:
        if pid not in starts:
            raise ProcessLookupError(errno.ESRCH, "already gone")
        return p05a_tree._Usage(start=starts[pid], rss=1, user=2, child_system=3)

    monkeypatch.setattr(tree, "_read", read)
    monkeypatch.setattr(tree, "_child_pids", children.__getitem__)
    assert tree.sample(1) == {1: (1, 5.0), 2: (1, 5.0)}
    children[1] = []
    assert 2 in tree.sample(1)
    assert tree.still_observed(2)
    starts[2] += 1
    assert not tree.still_observed(2)
    assert 2 not in tree.sample(1)
    del starts[1]
    with pytest.raises(ProcessLookupError):
        tree.sample(1)


def test_observer_overflow_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    tree = object.__new__(p05a_tree._DarwinTree)
    monkeypatch.setattr(
        tree, "_children", lambda *args: p05a_tree._MAX_PROCESSES, raising=False
    )
    with pytest.raises(OSError, match="Cannot enumerate"):
        tree._child_pids(1)


def test_zero_pages_during_exec_requires_a_real_reading(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tree = object.__new__(p05a_tree._DarwinTree)
    samples = iter((0, 123, 0, 0, 0, 0))

    def usage(pid: int, flavor: int, buf: Any) -> int:
        row = ctypes.cast(buf, ctypes.POINTER(p05a_tree._Usage)).contents
        row.start = 1
        row.rss = next(samples)
        return 0

    monkeypatch.setattr(tree, "_usage", usage, raising=False)
    assert tree._read(1).rss == 123
    with pytest.raises(OSError, match="lacks a positive RSS"):
        tree._read(1)
