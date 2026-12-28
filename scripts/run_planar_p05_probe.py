#!/usr/bin/env python3
"""Run one guarded P05 fine resource witness."""

import argparse
import json
import resource
import time
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.probe_study import PROBES, run_probe

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", choices=tuple(PROBES))
    args = parser.parse_args()
    root = run_probe(Path(__file__).resolve().parents[1], args.run_id)
    result = json.loads((root / "manifest.json").read_bytes())
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    charge = time.process_time() + child.ru_utime + child.ru_stime
    print(
        json.dumps(
            {
                "run_id": args.run_id,
                "status": result["status"],
                "settlement": result["settlement"],
                "through_manifest_cpu_seconds": charge,
            },
            sort_keys=True,
        )
    )
    raise SystemExit(0 if result["status"] == "completed" else 1)
