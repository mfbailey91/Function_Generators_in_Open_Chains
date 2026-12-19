#!/usr/bin/env python3
"""Check the complete P03 package and freshly replay its frozen smoke."""

import json
import resource
import time
from pathlib import Path

from threadpoolctl import threadpool_limits

from inequality_mechanisms.audits.planar_load import verify_planar_load

if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    config = repo / "configs/planar_paths/p03_load_smoke_v1.json"
    cap = json.loads(config.read_bytes())["independent_readback_cpu_seconds"]
    if type(cap) is not int or not 0 < cap <= 900:
        raise ValueError("Invalid P03 independent readback CPU limit")
    resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
    with threadpool_limits(limits=1):
        receipt = verify_planar_load(repo)
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    charge = time.process_time() + child.ru_utime + child.ru_stime
    if charge > cap:
        raise ValueError("P03 readback exceeded the recorded aggregate limit")
    receipt.update({"readback_cpu_seconds": charge, "readback_cpu_ceiling": cap})
    print(json.dumps(receipt, sort_keys=True))
    raise SystemExit(0 if receipt["status"] == "pass" else 1)
