"""Demonstrate the rejected stale snapshot with a live dummy observer only."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time


def read_in_child(repo: Path, progress: Path) -> None:
    sys.path.insert(0, str(repo / 'src'))
    from inequality_mechanisms.audits.planar_paths import RunAdmissionError
    from inequality_mechanisms.experiments.planar_paths import p05a_bounded_timing as timing

    read = timing._read
    status_path = progress.with_name('status.json')
    run_id = timing.SUCCESSOR_ID
    timing.job_path = lambda known_id: progress.parent if known_id == run_id else None
    timing.require_worker_monitor(progress, run_id)
    snapshot = {}

    def delayed_read(path: Path) -> dict:
        row = read(path)
        snapshot['read_age_seconds'] = time.monotonic() - row['monotonic']
        snapshot['rejected_snapshot_monotonic'] = row['monotonic']
        time.sleep(2.25)
        return row

    timing._read = delayed_read
    try:
        timing.require_worker_monitor(progress, run_id)
    except RunAdmissionError as error:
        snapshot['message'] = str(error)
    else:
        raise AssertionError('The aged snapshot unexpectedly passed')
    finally:
        timing._read = read
    now = time.monotonic()
    fresh = read(status_path)
    timing.require_worker_monitor(progress, run_id)
    snapshot.update(
        stale_snapshot_age_seconds=now - snapshot['rejected_snapshot_monotonic'],
        latest_snapshot_age_seconds=now - fresh['monotonic'],
        reported_parent_pid=fresh['driver_pid'],
        actual_parent_pid=os.getppid(),
        both_fresh_checks_passed=True,
    )
    assert snapshot['message'] == 'P05A worker requires its live outer observer'
    assert snapshot['stale_snapshot_age_seconds'] > 2 >= snapshot['latest_snapshot_age_seconds'] >= 0
    print(json.dumps(snapshot))


def run_dummy_observer(repo: Path) -> None:
    with tempfile.TemporaryDirectory(prefix='p05a-disposable-heartbeat-') as directory:
        folder = Path(directory).resolve()
        status = folder / 'status.json'
        last: float | None = None
        gaps: list[float] = []

        def announce() -> None:
            nonlocal last
            now = time.monotonic()
            if last is not None:
                gaps.append(now - last)
            last = now
            pending = folder / 'heartbeat.tmp'
            pending.write_text(json.dumps({
                'driver_pid': os.getpid(), 'pid': os.getpid(), 'state': 'running',
                'run_id': 'p05a_probe_timing_v2', 'monotonic': now,
            }))
            pending.replace(status)

        announce()
        with subprocess.Popen(
            [sys.executable, '-I', '-B', __file__, str(repo), str(folder/'worker_progress.json')],
            stdout=subprocess.PIPE, text=True,
        ) as child:
            end = time.monotonic() + 15
            while child.poll() is None:
                if time.monotonic() > end:
                    child.kill()
                    raise TimeoutError('Disposable guard child did not exit')
                announce()
                time.sleep(0.1)
            output, _ = child.communicate()
            if child.returncode != 0:
                raise RuntimeError(f'Disposable guard child exited {child.returncode}')
        result = json.loads(output)
        result.update(published_heartbeats=len(gaps) + 1, max_dummy_heartbeat_gap_seconds=max(gaps))
        assert max(gaps) < 2
        print(json.dumps(result, indent=2, sort_keys=True))


if __name__ == '__main__':
    if len(sys.argv) == 2:
        run_dummy_observer(Path(sys.argv[1]).resolve(strict=True))
    else:
        read_in_child(Path(sys.argv[1]), Path(sys.argv[2]))
