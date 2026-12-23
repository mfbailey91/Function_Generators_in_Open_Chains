#!/usr/bin/env python3
"""Publish the guarded P05 review packet from verified retained evidence."""

import json
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.review_study import run_review

if __name__ == "__main__":
    root = run_review(Path(__file__).resolve().parents[1])
    manifest = json.loads((root / "manifest.json").read_bytes())
    print(json.dumps({"status": manifest["status"], "root": str(root)}, sort_keys=True))
    raise SystemExit(0 if manifest["status"] == "completed" else 1)
