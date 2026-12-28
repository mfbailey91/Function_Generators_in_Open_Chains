#!/usr/bin/env python3
"""Read back a fine resource witness and replay a completed probe."""

import argparse
import json
import resource
import time
from pathlib import Path

from threadpoolctl import threadpool_limits

from inequality_mechanisms.audits.planar_probe import verify_planar_probe
from inequality_mechanisms.experiments.planar_paths.probe_study import (
    PROBES,
    probe_config,
)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", choices=tuple(PROBES))
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    cap = probe_config(repo, args.run_id)["independent_readback_cpu_seconds"]
    resource.setrlimit(resource.RLIMIT_CPU, (cap, cap))
    with threadpool_limits(limits=1):
        result = verify_planar_probe(repo, args.run_id)
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    charge = time.process_time() + child.ru_utime + child.ru_stime
    if charge > cap:
        raise ValueError("P05 probe readback exceeded its CPU allowance")
    print(
        json.dumps(result | {"cpu_seconds": charge, "cpu_ceiling": cap}, sort_keys=True)
    )
    raise SystemExit(0 if result["status"] == "pass" else 1)
