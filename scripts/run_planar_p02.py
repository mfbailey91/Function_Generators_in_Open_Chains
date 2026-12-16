#!/usr/bin/env python3
"""Run the admitted P02 archive and same-curve travel replay."""

import json
import resource
import time
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.travel_study import run_travel_study

if __name__ == "__main__":
    root = run_travel_study(Path(__file__).resolve().parents[1])
    bundle = json.loads((root / "manifest.json").read_bytes())
    summary_file = root / "summary.json"
    status = (
        json.loads(summary_file.read_bytes())["status"]
        if summary_file.is_file()
        else None
    )
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    through_manifest_cpu_seconds = (
        time.process_time() + children.ru_utime + children.ru_stime
    )
    if (
        through_manifest_cpu_seconds
        > bundle["settlement"]["terminal_cpu_upper_bound_seconds"]
    ):
        raise ValueError("P02 publication exceeded the recorded resource upper bound")
    print(
        json.dumps(
            {
                "package": str(root),
                "status": bundle["status"],
                "scientific_gate": status,
                "settlement": bundle["settlement"],
                "through_manifest_cpu_seconds": through_manifest_cpu_seconds,
            },
            sort_keys=True,
        )
    )
    raise SystemExit(0 if bundle["status"] == "completed" and status == "pass" else 1)
