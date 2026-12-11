"""Select a bounded retained sample without importing a corrected verifier."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from pathlib import Path

REVIEWED_HEAD = "54df6d8e3a0eb5e60a1e42689fa0b98e9c26f2fc"
STRATA = ("regular", "near_singular", "rank_deficient")
BASE = Path("results/v4_review")


def stratum(status: str) -> str | None:
    if status in STRATA:
        return status
    if status in ("bounded_zero_rank", "bounded_rank_deficient"):
        return "rank_deficient"
    return None


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def freeze(repo: Path) -> dict:
    atlas = sorted(
        repo.glob(
            str(
                BASE / "v4_4_intrinsic_velocity_atlas/cases/*/velocity_samples.jsonl.gz"
            )
        )
    )
    tracking = sorted(
        repo.glob(
            str(
                BASE
                / "v4_4_velocity_tracking_study/cases/span_j1_095_j2_095"
                / "mechanisms/*/runs.jsonl.gz"
            )
        )
    )
    config = BASE / "v4_4_velocity_tracking_study/config.json"
    study = json.loads((repo / config).read_bytes())
    policies = {
        (row["ik_policy"], row["rate_policy"], row["damping"])
        for row in study["common"]["policies"]
    }

    def record_id(path: Path, line: bytes, number: int, identity: dict) -> dict:
        rel = path.relative_to(repo).as_posix()
        return {
            "path": rel,
            "line_number": number,
            "reviewed_git_blob": git(repo, "rev-parse", f"{REVIEWED_HEAD}:{rel}"),
            "raw_line_sha256": hashlib.sha256(line).hexdigest(),
            "identity": identity,
        }

    velocity = {}
    for path in atlas:
        with gzip.open(path, "rb") as stream:
            for number, line in enumerate(stream, 1):
                row = json.loads(line)
                capability = row.get("capability") or {}
                label = stratum(capability.get("status"))
                if label is None or label in velocity:
                    continue
                velocity[label] = record_id(
                    path,
                    line,
                    number,
                    {
                        field: row[field]
                        for field in (
                            "case_id",
                            "q_sample_id",
                            "mechanism_id",
                            "grid_index",
                            "source_revision",
                        )
                    },
                )
                velocity[label]["policy_rate_pairs"] = sorted(
                    {
                        (item["policy"], item["rate_policy"])
                        for item in row["ik_requests"]
                    }
                )
                if len(velocity) == len(STRATA):
                    break
        if len(velocity) == len(STRATA):
            break
    runs = {}
    observed_policy_triples = set()
    for path in tracking:
        with gzip.open(path, "rb") as stream:
            for number, line in enumerate(stream, 1):
                row = json.loads(line)
                policy = row["policy"]["policy_id"]
                definition = row["policy"]
                observed_policy_triples.add(
                    (
                        definition["ik_policy"],
                        definition["rate_policy"],
                        definition["damping"],
                    )
                )
                for step in row["steps"]:
                    label = stratum(step["physical_status"])
                    if label is None or (policy, label) in runs:
                        continue
                    runs[policy, label] = record_id(
                        path,
                        line,
                        number,
                        {
                            "run_id": row["run_id"],
                            "mechanism_id": row["mechanism_id"],
                            "start_identity": row["start_identity"],
                            "path_id": row["path_id"],
                            "witness_step_index": step["index"],
                        },
                    )
    observed_policies = sorted({policy for policy, _ in runs})
    if observed_policy_triples != policies or len(observed_policies) != len(policies):
        raise ValueError(f"unexpected policy inventory: {observed_policies}")
    return {
        "schema_version": "v4.8.review_fix_retained_sample.v1",
        "reviewed_commit": REVIEWED_HEAD,
        "selection_rule": (
            "First path in lexical order, then first 1-based gzip line and first "
            "step in recorded order. Inspect recorded rank labels only. Use the "
            "first velocity row per stratum and its entire request inventory. For "
            "tracking use the first run per policy and stratum in the three arm "
            "files of the fixed lexically first study case. Audit each selected "
            "trajectory in full, once."
        ),
        "velocity_files_in_selection_domain": len(atlas),
        "tracking_files_in_selection_domain": [
            path.relative_to(repo).as_posix() for path in tracking
        ],
        "velocity": [
            {"stratum": label, **velocity[label]}
            for label in STRATA
            if label in velocity
        ],
        "tracking": [
            {"policy_id": policy, "stratum": label, **item}
            for (policy, label), item in sorted(runs.items())
        ],
        "unrepresented_velocity_strata": [
            label for label in STRATA if label not in velocity
        ],
        "unrepresented_tracking_strata": [
            {"policy_id": policy, "stratum": label}
            for policy in observed_policies
            for label in STRATA
            if (policy, label) not in runs
        ],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    print(json.dumps(freeze(args.repo.resolve()), indent=2, sort_keys=True))
