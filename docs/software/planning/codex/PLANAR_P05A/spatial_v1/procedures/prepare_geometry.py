"""Meter a single read-only array identity pass after spatial software qualification."""

import json
import os
import resource
import signal
import subprocess
import sys
import time
from pathlib import Path

REPO = Path.cwd().resolve()
OUT = REPO.parent / "review"
RUN = "p05a_probe_spatial_v1"
sys.path[:0] = [str(REPO / "src"), str(REPO / "scripts")]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=REPO, text=True).strip()


def cpu():
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    return time.process_time() + children.ru_utime + children.ru_stime


def observe():
    from inequality_mechanisms.audits.p05a_memory import verified_historical_dimensions
    from inequality_mechanisms.experiments.planar_paths.acceptance import (
        AttemptKey,
        RefinementSetting,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_graph import (
        ExpectedGraphCache,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
        load_p05a_protocol,
    )

    history = verified_historical_dimensions(REPO, RUN)
    resolve = ExpectedGraphCache(REPO, load_p05a_protocol(REPO))
    key = AttemptKey(
        "span_j1_175_j2_175",
        "application",
        "application_000",
        "fourbar",
        "historical_b",
        "timed_loss",
    )
    start = time.monotonic()
    graph = resolve(key, RefinementSetting(129, 32, 256))
    n, e = len(graph.arrays["q"]), len(graph.arrays["directed_edges"])
    assert (n, e) == (history.nodes, history.directed_edges)
    return {
        "shape": [129, 32, 256],
        "graph_identity": graph.identity,
        "nodes": n,
        "directed_edges": e,
        "historical_b_directed_edges": int(graph.arrays["b_edges"].sum()),
        "array_bytes": {k: int(v.nbytes) for k, v in graph.arrays.items()},
        "self_peak_rss_bytes_darwin": resource.getrusage(
            resource.RUSAGE_SELF
        ).ru_maxrss,
        "graph_wall_seconds": time.monotonic() - start,
    }


def verify_source():
    from inequality_mechanisms.audits.p05a_monitored_admission import budget
    from inequality_mechanisms.audits.planar_p05a import inspect_p05a_run
    from inequality_mechanisms.experiments.planar_paths.p05a_bounded_timing import (
        job_path,
        require_spatial_location,
    )

    require_spatial_location(REPO)
    run = inspect_p05a_run(REPO, RUN)
    receipt = json.loads((OUT / "qualified-S.json").read_bytes())
    assert run.status == "reserved" and receipt["status"] == "pass"
    assert receipt["verified_disposable_rows"] == 30 and receipt["run_id"] == RUN
    assert receipt["source_revision"] == git("rev-parse", "HEAD")
    assert git("branch", "--show-current") == budget(REPO, RUN)["branch"]
    assert not git("status", "--porcelain")
    assert not os.path.lexists(REPO / run.registered_root)
    assert not os.path.lexists(job_path(RUN))
    return receipt["source_revision"]


def supervise():
    from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
        SPATIAL_STOP_BYTES,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_sampling import (
        CUMULATIVE,
        HARD,
        cadence,
        record_interval,
    )
    from inequality_mechanisms.experiments.planar_paths.p05a_tree import tree_sample

    revision = verify_source()
    assert "AC Power" in subprocess.check_output(["pmset", "-g", "batt"], text=True)
    row = dict(cadence(), max_gap_seconds=0.0)
    peak = 0
    with (
        (OUT / "graph-identity.json").open("xb") as output,
        (OUT / "graph-identity.stderr").open("xb") as error,
    ):
        mono, civil = time.monotonic(), time.time()
        child = subprocess.Popen(
            [sys.executable, "-IB", __file__, "--child"],
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=error,
            start_new_session=True,
        )
        try:
            while child.poll() is None:
                now, utc = time.monotonic(), time.time()
                snap = tree_sample()
                peak = max(peak, sum(v[0] for v in snap.values()))
                record_interval(
                    row,
                    now - mono,
                    utc - civil,
                    time.monotonic() - now,
                    max(0, now - mono - 0.2),
                )
                mono, civil = now, utc
                if (
                    peak >= SPATIAL_STOP_BYTES
                    or row["max_gap_seconds"] > HARD
                    or row["flagged_seconds"] > CUMULATIVE
                    or sum(v[1] for v in snap.values()) > 1800
                    or max(utc - START_CIVIL, now - START_MONO) > 2400
                ):
                    raise RuntimeError("Identity preparation reached a stop limit")
                time.sleep(max(0, now + 0.2 - time.monotonic()))
        finally:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
            status = child.wait()
        if status:
            raise RuntimeError(f"Identity preparation exit {status}")
    record = json.loads((OUT / "graph-identity.json").read_bytes())
    assert record["self_peak_rss_bytes_darwin"] < SPATIAL_STOP_BYTES
    assert verify_source() == revision
    record.update(
        revision=revision,
        dirty=False,
        started_civil=START_CIVIL,
        started_monotonic=START_MONO,
        sampled_peak_tree_bytes=peak,
        cadence=row,
        ended_civil=time.time(),
        aggregate_cpu_seconds=cpu(),
        aggregate_wall_seconds=max(
            time.time() - START_CIVIL, time.monotonic() - START_MONO
        ),
    )
    with (OUT / "geometry.json").open("x") as f:
        json.dump(record, f, indent=2, allow_nan=False)
    print(json.dumps(record, sort_keys=True))


if __name__ == "__main__":
    if not (__debug__ and sys.flags.isolated and sys.dont_write_bytecode):
        raise SystemExit("Require isolated -IB with assertions")
    os.umask(0o077)
    START_MONO, START_CIVIL = time.monotonic(), time.time()
    resource.setrlimit(resource.RLIMIT_FSIZE, (1048576, 1048576))
    resource.setrlimit(resource.RLIMIT_CPU, (1800, 1801))
    if sys.argv[1:] == ["--child"]:
        assert os.getppid() > 1
        verify_source()
        print(json.dumps(observe(), allow_nan=False))
    elif len(sys.argv) == 1:
        supervise()
    else:
        raise SystemExit("No arguments accepted")
