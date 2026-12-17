#!/usr/bin/env python3
"""Rebuild and compare the exact P05 review payload and API identities."""

import json
from pathlib import Path

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    require,
    verify_study_package,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol

from inequality_mechanisms.experiments.planar_paths.review_study import (
    REVIEW_FILES,
    REVIEW_RUN_ID,
    review_outputs,
)

if __name__ == "__main__":
    repo = Path(__file__).resolve().parents[1]
    protocol = load_planar_protocol(repo)
    root, manifest, receipt = verify_study_package(repo, REVIEW_RUN_ID, REVIEW_FILES)
    config = read_object(repo / f"configs/planar_paths/{REVIEW_RUN_ID}.json")
    require(manifest["status"] == "completed", "Incomplete P05 review package")
    expected = review_outputs(repo, protocol, config)
    require(
        all(
            (root / path).read_bytes() == expected[key]
            for key, path in REVIEW_FILES.items()
        ),
        "P05 review differs from the authenticated sources",
    )
    status = read_object(root / "status.json")
    print(
        json.dumps(
            receipt
            | {
                "status": "pass",
                "scientific_status": status["scientific_status"],
                "calibration": status["calibration"]["status"],
                "deterministic": status["deterministic"]["status"],
            },
            sort_keys=True,
        )
    )
