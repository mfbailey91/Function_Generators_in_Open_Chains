"""Reproduce two aged worker reads without invoking a planner or opening a run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path


def lifespan(repo: Path, folder: Path) -> None:
    sys.path.insert(0, str(repo / "src"))
    from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as t
    from inequality_mechanisms.experiments.planar_paths import p05a_worker as w

    t.job_path = lambda run: folder
    progress = folder / "worker_progress.json"
    ticket = dict(
        role="phase",
        parent_pid=os.getppid(),
        run_id=t.V3_ID,
        resource_mode=t.MODE,
        progress_path=str(progress),
        source_revision="dummy",
        attempt={"phase": "generation"},
    )
    actual = t._read
    start_hold = threading.Event()

    def delayed_guard(path):
        row = actual(path)
        if (
            threading.current_thread() is not threading.main_thread()
            and path.name == "status.json"
        ):
            start_hold.set()
            # Explicitly yield just after the snapshot arrives. The main
            # thread will hold this interpreter for the next 2.25 s.
            time.sleep(0.01)
        return row

    t._read = delayed_guard
    with w._supervised_lifetime(ticket):
        t.bind_progress(progress, t.V3_ID)
        t.progress(stage_id="toy/begin")
        sys.setswitchinterval(10)
        for _ in range(2):
            start_hold.wait(0.45)
            start_hold.clear()
            end = time.monotonic() + 2.25
            while time.monotonic() < end:
                pass
        t.progress(stage_id="toy/end")
        time.sleep(0.4)


def driver(repo: Path, folder: Path) -> None:
    sys.path.insert(0, str(repo / "src"))
    from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as t

    t.job_path = lambda run: folder
    path = folder / "worker_progress.json"
    hello = dict(
        pid=os.getppid(),
        driver_pid=os.getpid(),
        state="running",
        role="generation",
        repo="dummy",
        root="dummy",
        run_id=t.V3_ID,
        start=time.monotonic(),
        source_revision="dummy",
    )
    t._write(folder / "hello.json", hello)
    deadline = time.monotonic() + 20
    while not (folder / "status.json").exists():
        if time.monotonic() > deadline:
            raise TimeoutError
        time.sleep(0.01)
    guard = t._DriverObserver(path, hello) if hasattr(t, "_DriverObserver") else None
    checks = 0
    with subprocess.Popen(
        [sys.executable, "-I", "-B", __file__, "worker", str(repo), str(folder)]
    ) as child:
        while child.poll() is None:
            if time.monotonic() > deadline:
                child.kill()
                raise TimeoutError
            if guard:
                failure = guard.failure(force=True)
                if failure:
                    child.kill()
                    raise AssertionError(failure)
                checks += 1
            time.sleep(0.15)
        rc = child.returncode
    row = t._read(path)
    print(
        json.dumps(
            {
                "exit": rc,
                "stage": row["stage_id"],
                "reason": row.get("reason"),
                "driver_checks": checks,
            }
        )
    )


def control(repo: Path) -> dict:
    with tempfile.TemporaryDirectory(prefix="two-snapshots-") as tmp:
        folder = Path(tmp)
        stamps = []
        with subprocess.Popen(
            [sys.executable, "-I", "-B", __file__, "driver", str(repo), tmp],
            stdout=subprocess.PIPE,
            text=True,
        ) as child:
            while child.poll() is None:
                if (folder / "hello.json").exists():
                    row = json.loads((folder / "hello.json").read_bytes())
                    stamps.append(time.monotonic())
                    temp = folder / "pending"
                    temp.write_text(json.dumps(row | {"monotonic": stamps[-1]}))
                    temp.replace(folder / "status.json")
                time.sleep(0.1)
            out, _ = child.communicate(timeout=2)
            assert child.returncode == 0
        data = json.loads(out)
        data["max_publisher_gap_seconds"] = max(
            b - a for a, b in zip(stamps, stamps[1:])
        )
        assert data["max_publisher_gap_seconds"] < 2
        data["source"] = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip()
        return data


if __name__ == "__main__":
    if sys.argv[1] == "worker":
        lifespan(*map(Path, sys.argv[2:]))
    elif sys.argv[1] == "driver":
        driver(*map(Path, sys.argv[2:]))
    else:
        old, new = map(control, map(Path, sys.argv[1:]))
        print(
            json.dumps(
                {
                    "kind": "disposable_only",
                    "holds_seconds": [2.25, 2.25],
                    "admitted_code": old,
                    "repaired_code": new,
                },
                indent=2,
            )
        )
        assert old["exit"] == 75 and "expired heartbeat" in old["reason"]
        assert (
            new["exit"] == 0 and new["stage"] == "toy/end" and new["driver_checks"] > 20
        )
