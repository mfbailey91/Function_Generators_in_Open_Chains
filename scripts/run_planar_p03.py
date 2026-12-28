#!/usr/bin/env python3
"""Generate the frozen, resource-limited P03 sustained-load smoke."""

import json
import resource
import time
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.load_study import run_load_study

if __name__ == "__main__":
    root = run_load_study(Path(__file__).resolve().parents[1])
    manifest = json.loads((root / "manifest.json").read_bytes())
    summary_file = root / "summary.json"
    status = (
        json.loads(summary_file.read_bytes())["status"]
        if summary_file.is_file()
        else None
    )
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    charge = time.process_time() + children.ru_utime + children.ru_stime
    if charge > manifest["settlement"]["terminal_cpu_upper_bound_seconds"]:
        raise ValueError("P03 publication exceeded the metered upper bound")
    print(
        json.dumps(
            {
                "package": str(root),
                "status": manifest["status"],
                "scientific_gate": status,
                "settlement": manifest["settlement"],
                "through_manifest_cpu_seconds": charge,
            },
            sort_keys=True,
        )
    )
    raise SystemExit(0 if manifest["status"] == "completed" and status == "pass" else 1)
