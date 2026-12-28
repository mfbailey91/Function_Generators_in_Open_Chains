#!/usr/bin/env python3
"""Run the admitted quasistatic loss fixtures and coarse smoke."""

import json
import resource
import time
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.loss_controls import loss_controls
from inequality_mechanisms.experiments.planar_paths.loss_study import run_loss_study

if __name__ == "__main__":
    root = run_loss_study(Path(__file__).resolve().parents[1], controls=loss_controls)
    archive = json.loads((root / "manifest.json").read_bytes())
    children = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = time.process_time() + children.ru_utime + children.ru_stime
    print(
        json.dumps(
            {
                "status": archive["status"],
                "settlement": archive["settlement"],
                "through_manifest_cpu_seconds": cpu,
                "package": str(root),
            },
            sort_keys=True,
        )
    )
    raise SystemExit(0 if archive["status"] == "completed" else 1)
