"""Apply corrected checks to the preselected V4.4 records without editing them."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from collections import defaultdict
from pathlib import Path

from inequality_mechanisms.audits import v4_4_tracking_artifact as tracking
from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    V4_4VerificationUnresolved,
    verify_velocity_record,
)

HERE = Path(__file__).resolve().parent


def _read_records(repo, sample):
    by_path = defaultdict(dict)
    records = {}
    for item in (*sample["velocity"], *sample["tracking"]):
        relative = item["path"]
        number = item["line_number"]
        by_path[relative][number] = item
    for relative, entries in by_path.items():
        current_blob = subprocess.check_output(
            ["git", "hash-object", relative], cwd=repo, text=True
        ).strip()
        if any(current_blob != row["reviewed_git_blob"] for row in entries.values()):
            raise ValueError(f"retained blob changed: {relative}")
        with gzip.open(repo / relative, "rb") as stream:
            for number, line in enumerate(stream, 1):
                if number not in entries:
                    continue
                if (
                    hashlib.sha256(line).hexdigest()
                    != entries[number]["raw_line_sha256"]
                ):
                    raise ValueError(f"retained line changed: {relative}:{number}")
                records[relative, number] = json.loads(line)
                if number == max(entries):
                    break
        if any((relative, number) not in records for number in entries):
            raise ValueError(f"retained line not found: {relative}")
    return records


def _check(check, *args, **kwargs):
    try:
        check(*args, **kwargs)
    except V4_4VerificationUnresolved as error:
        return {"outcome": "unresolved", "reason": str(error)}
    except V4_4ArtifactError as error:
        return {"outcome": "rejected", "reason": str(error)}
    return {"outcome": "passed"}


def audit(repo):
    sample_path = HERE / "retained_sample.json"
    sample = json.loads(sample_path.read_bytes())
    records = _read_records(repo, sample)
    velocities = [
        {
            **item,
            **_check(
                verify_velocity_record, records[item["path"], item["line_number"]]
            ),
            "live_geometry": {"outcome": "not_checked"},
        }
        for item in sample["velocity"]
    ]

    config = tracking.load_velocity_tracking_experiment()
    contract = tracking.load_effective_tracking_contract()
    grids = tuple(tuple(item) for item in config["study"]["grid_indices"])
    case_ids = tuple(
        sorted(
            {
                item["identity"]["start_identity"]["case_id"]
                for item in sample["tracking"]
            }
        )
    )
    starts = tracking.load_tracking_starts(case_ids, grids)
    specs = {
        spec.run_id: spec
        for _, spec in tracking.iter_tracking_run_specs(
            config, scope="study", starts=starts
        )
    }
    arms = tracking._resolved_arms(case_ids)
    runs = []
    by_record = defaultdict(list)
    for item in sample["tracking"]:
        by_record[item["path"], item["line_number"]].append(item)
    for identity, strata in by_record.items():
        record = records[identity]
        spec = specs[record["run_id"]]
        arithmetic = _check(
            tracking._verify_result,
            record,
            spec=spec,
            effective_contract=contract,
            plant=None,
            deep_stride=1,
        )
        live = {
            "outcome": "not_checked",
            "reason": "retained trajectory did not pass the arithmetic verification",
        }
        if arithmetic["outcome"] == "passed":
            plant = tracking.OperatingBranchTrackingPlant(
                arms[spec.start_identity["case_id"]][spec.mechanism_id].robot
            )
            live = _check(
                tracking._verify_result,
                record,
                spec=spec,
                effective_contract=contract,
                plant=plant,
                deep_stride=1,
            )
        runs.append(
            {
                "sample_entries": strata,
                "run_id": spec.run_id,
                "steps": len(record["steps"]),
                "retained_trajectory": arithmetic,
                "live_geometry": live,
            }
        )

    def counts(rows):
        return {
            key: sum(row["outcome"] == key for row in rows)
            for key in ("passed", "rejected", "unresolved", "not_checked")
        }

    return {
        "schema_version": "v4.8.review_fix_retained_impact.v1",
        "source_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip(),
        "reviewed_commit": sample["reviewed_commit"],
        "sample_sha256": hashlib.sha256(sample_path.read_bytes()).hexdigest(),
        "scope": "Frozen subset only. Velocity is retained-data arithmetic. "
        "Tracking uses frozen starts and contracts, then separately replays "
        "each available live snapshot for trajectories passing arithmetic.",
        "velocity_counts": counts(velocities),
        "tracking_retained_counts": counts(
            [row["retained_trajectory"] for row in runs]
        ),
        "tracking_live_counts": counts([row["live_geometry"] for row in runs]),
        "unrepresented_velocity_strata": sample["unrepresented_velocity_strata"],
        "unrepresented_tracking_strata": sample["unrepresented_tracking_strata"],
        "velocity": velocities,
        "tracking": runs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            audit(args.repo.resolve()), indent=2, sort_keys=True, allow_nan=False
        )
    )
