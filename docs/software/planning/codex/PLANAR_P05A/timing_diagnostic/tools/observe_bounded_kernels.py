"""Measure reduced coefficient and duration calls, plus a bounded wire round trip."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import tempfile
import time

resource.setrlimit(resource.RLIMIT_CPU, (15, 16))
resource.setrlimit(resource.RLIMIT_FSIZE, (8 * 1024**2, 8 * 1024**2))
signal.alarm(30)
repo, observed = map(Path, sys.argv[1:])
sys.path.insert(0, str(repo / "src"))

import numpy as np

from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model, _timeout_cost
from inequality_mechanisms.experiments.planar_paths.p05a_graph import realize_graph_geometry
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import load_p05a_protocol
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import _bytes
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import _label_costs
from inequality_mechanisms.experiments.planar_paths.p05a_worker import HEADER, MAX_FRAME_BYTES, read_frame
from inequality_mechanisms.metrics.quasistatic_losses import prepare_loss_constraints

protocol = load_p05a_protocol(repo)
graph = json.loads(observed.read_bytes())["graph_identity"]
geometry = realize_graph_geometry(repo, protocol, graph["case_id"])
start, goal = map(np.asarray, (graph["q_start"], graph["q_goal"]))
deadline = 1.5 * math.dist(start, goal) / 0.10
tick = deadline / 512
rng = np.random.default_rng(58211)
origins = start + rng.uniform(-0.005, 0.005, size=(1024, 2))
targets = origins + rng.uniform(-0.015, 0.015, size=(1024, 2))
model = nominal_loss_model(protocol.config)
rows = []
for name, arm in geometry.arms.items():
    before = time.process_time_ns()
    coefficients = prepare_loss_constraints(
        arm, origins, targets, graph["direction"], model, edge_n_samples=32, batch_size=256
    )
    preparation_ns = time.process_time_ns() - before
    for block in (32, 128, 1024, 2048):
        if block == 2048:
            calls = [
                (np.tile(np.arange(64) + (n % 16) * 64, 32),
                 np.repeat(np.arange(1, 33) + 32 * (n % 16), 64))
                for n in range(32)
            ]
            def evaluate(indices, durations):
                return _label_costs(coefficients.evaluate(tick * durations, indices=indices))
        else:
            calls = [
                (np.arange(block) + (n % (1024 // block)) * block, 1 + 16 * n)
                for n in range(32)
            ]
            def evaluate(indices, durations):
                return _timeout_cost(coefficients, tick * durations, indices)
        times = []
        for ids, durations in calls:
            before = time.process_time_ns()
            result = evaluate(ids, durations)
            times.append(time.process_time_ns()-before)
            assert len(result[0]) == block
        rows.append({
            "arm": name, "cells_per_call": block, "calls": len(calls),
            "measure_ns_min": min(times), "measure_ns_max": max(times),
            "measure_ns_sum": sum(times), "coefficient_prepare_1024_ns": preparation_ns,
        })

# Real canonical bytes/parser and file I/O, on dummy records in a disposable temporary file.
dummy = {
    phase: {"shards": {"primary": _bytes({"description": "x" * 1_000_000}).decode()},
            "events": [{"event": "bounded_control", "notes": "b" * 131_072}]}
    for phase in ("generation", "independent_replay")
}
before = time.process_time()
frame = _bytes(dummy)
with tempfile.TemporaryFile(dir=observed.parent) as f:
    f.write(HEADER.pack(len(frame)))
    f.write(frame)
    f.flush()
    os.fsync(f.fileno())
    f.seek(0)
    decoded = read_frame(f.read(HEADER.unpack(f.read(HEADER.size))[0]))
    assert decoded == dummy
archive_cpu = time.process_time() - before
usage = resource.getrusage(resource.RUSAGE_SELF)
print(json.dumps({
    "scope": "synthetic fixed endpoints and wire data, no search, production archive, or authority",
    "source": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
    "geometry_sha256": graph["sha256"], "deadline_seconds": deadline, "tick_seconds": tick,
    "bounded_duration_calls": rows,
    "serialization_example": {
        "bytes": len(frame), "cpu_seconds": archive_cpu, "header_bytes": HEADER.size,
        "runtime_frame_cap_bytes": MAX_FRAME_BYTES,
        "sha256": hashlib.sha256(frame).hexdigest(),
    },
    "self_rss_kernel_high_water_bytes": usage.ru_maxrss,
    "cpu_limit": [15, 16], "wall_alarm_seconds": 30, "file_limit_bytes": 8 * 1024**2,
}, indent=2))
