#!/usr/bin/env python3
"""Independently check the completed P02 comparison and a fixed replay witness."""

import json
import resource
import time
from pathlib import Path

from inequality_mechanisms.audits.planar_travel import verify_planar_travel

if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    config = repo / "configs/planar_paths/p02_travel_replay_v1.json"
    cap = json.loads(config.read_bytes())["independent_readback_cpu_seconds"]
    if type(cap) is not int or not 0 < cap <= 300:
        raise ValueError("Invalid P02 independent readback CPU limit")
    resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
    receipt = verify_planar_travel(repo)
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    charge = time.process_time() + child.ru_utime + child.ru_stime
    if charge > cap:
        raise ValueError("P02 independent readback exceeded its aggregate CPU ceiling")
    receipt.update({"readback_cpu_seconds": charge, "readback_cpu_ceiling": cap})
    print(json.dumps(receipt, sort_keys=True))
    raise SystemExit(0 if receipt["status"] == "pass" else 1)
