#!/usr/bin/env python3
"""Generate the admitted P01 static controls package."""

import json
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.static_study import run_static_study

if __name__ == "__main__":
    root = run_static_study(Path(__file__).resolve().parents[1])
    manifest = json.loads((root / "manifest.json").read_bytes())
    print(
        json.dumps(
            {
                "package": str(root),
                "status": manifest["status"],
                "settlement": manifest["settlement"],
            },
            sort_keys=True,
        )
    )
    raise SystemExit(0 if manifest["status"] == "completed" else 1)
