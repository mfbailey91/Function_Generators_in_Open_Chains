#!/usr/bin/env python3
"""Independently check hashes, custody and spatial arithmetic in P01."""

import json
import resource
import time
from pathlib import Path

from inequality_mechanisms.audits.planar_static import verify_planar_static

if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    config = repo / "configs/planar_paths/p01_static_controls_v1.json"
    cap = json.loads(config.read_bytes())["independent_readback_cpu_seconds"]
    if type(cap) is not int or not 0 < cap <= 60:
        raise ValueError("Invalid P01 readback CPU ceiling")
    resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
    report = verify_planar_static(repo)
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    report["readback_cpu_seconds"] = (
        time.process_time() + child.ru_utime + child.ru_stime
    )
    report["readback_cpu_ceiling"] = cap
    if report["readback_cpu_seconds"] > cap:
        raise ValueError("P01 independent readback exceeded its aggregate CPU ceiling")
    print(json.dumps(report, sort_keys=True))
