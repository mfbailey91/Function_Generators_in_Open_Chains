#!/usr/bin/env python3
"""Verify a P04 package and freshly repeat every bounded loss block."""

import json
import resource
import time
from pathlib import Path

from threadpoolctl import threadpool_limits

from inequality_mechanisms.audits.planar_loss import verify_planar_loss

if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    config = repo / "configs/planar_paths/p04_loss_fixtures_v1.json"
    cap = json.loads(config.read_bytes())["independent_readback_cpu_seconds"]
    resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
    with threadpool_limits(limits=1):
        receipt = verify_planar_loss(repo)
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    charge = time.process_time() + children.ru_utime + children.ru_stime
    if charge > cap:
        raise ValueError("P04 independent verification exceeded its CPU allowance")
    print(
        json.dumps(
            receipt | {"cpu_seconds": charge, "cpu_ceiling": cap}, sort_keys=True
        )
    )
    raise SystemExit(0 if receipt["status"] == "pass" else 1)
