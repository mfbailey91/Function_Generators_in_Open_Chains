"""Recheck the frozen original and targeted Phase A samples read-only."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import verify_velocity_record

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "V4_8_REVIEW_FIXES"
OUTCOMES = ("passed", "rejected", "unresolved", "not_checked")


def audit_samples(repo: Path) -> dict:
    sys.path.insert(0, str(PRIOR))
    from audit_retained_sample import _check, _read_records, audit

    target_path = HERE / "targeted_sample.json"
    target_bytes = target_path.read_bytes()
    target_sample = json.loads(target_bytes)
    if (
        hashlib.sha256((PRIOR / "retained_sample.json").read_bytes()).hexdigest()
        != (target_sample["original_sample_sha256"])
    ):
        raise ValueError("prior frozen sample differs from the sample exclusion")
    readback = _read_records(
        repo, {"velocity": target_sample["velocity"], "tracking": []}
    )
    targeted = [
        {
            **item,
            **_check(
                verify_velocity_record, readback[item["path"], item["line_number"]]
            ),
            "live_geometry": {"outcome": "not_checked"},
        }
        for item in target_sample["velocity"]
    ]
    return {
        "schema_version": "v4.8.certification_followup_retained_impact.v1",
        "source_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip(),
        "original_frozen_sample": audit(repo),
        "targeted_sample_sha256": hashlib.sha256(target_bytes).hexdigest(),
        "targeted_outcome_counts": {
            key: sum(row["outcome"] == key for row in targeted) for key in OUTCOMES
        },
        "targeted_records": targeted,
        "scope": "Bounded retained readback with independent live checks only for "
        "the specified tracking trajectories.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit_samples(args.repo.resolve()), indent=2, allow_nan=False))
