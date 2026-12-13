"""Freeze two velocity stress witnesses before running the Phase A verifier."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from fractions import Fraction
from pathlib import Path

RELATIVE = (
    "results/v4_review/v4_4_intrinsic_velocity_atlas/cases/"
    "span_j1_095_j2_095/velocity_samples.jsonl.gz"
)
REVIEWED = "b3d4496cb9d8cac6bbb7fa922ed5d4188ea9d8cf"


def freeze(repo: Path) -> dict:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()

    blob = git("rev-parse", f"{REVIEWED}:{RELATIVE}")
    if git("hash-object", RELATIVE) != blob:
        raise ValueError("velocity fixture changed")
    original_sample = (
        repo / "docs/software/planning/codex/V4_8_REVIEW_FIXES/retained_sample.json"
    ).read_bytes()
    preselected_lines = {
        item["line_number"]
        for item in json.loads(original_sample)["velocity"]
        if item["path"] == RELATIVE
    }
    candidates = []
    with gzip.open(repo / RELATIVE, "rb") as stream:
        for number, line in enumerate(stream, 1):
            if number in preselected_lines:
                continue
            row = json.loads(line)
            velocity = row.get("capability")
            if not velocity or not velocity["rank_reports"]["u_to_x"]["full_rank"]:
                continue
            if velocity["isotropic_speed"] <= 0:
                continue
            a, b, c, d = (
                Fraction(entry)
                for matrix_row in velocity["ray_jacobian"]
                for entry in matrix_row
            )
            determinant = a * d - b * c
            if not determinant:
                continue
            candidates.append(
                (
                    number,
                    line,
                    row,
                    velocity["isotropic_speed"],
                    (abs(a * d) + abs(b * c)) / abs(determinant),
                )
            )
    cancellation = max(candidates, key=lambda item: (item[4], -item[0]))
    tiny = min(
        (item for item in candidates if item[0] != cancellation[0]),
        key=lambda item: (item[3], item[0]),
    )
    selected = []
    for label, item in (
        ("largest_relative_determinant_cancellation", cancellation),
        ("smallest_positive_stored_inradius_among_remaining", tiny),
    ):
        number, line, row, radius, cancellation_score = item
        selected.append(
            {
                "selection": label,
                "path": RELATIVE,
                "line_number": number,
                "reviewed_git_blob": blob,
                "raw_line_sha256": hashlib.sha256(line).hexdigest(),
                "identity": {
                    field: row[field]
                    for field in (
                        "case_id",
                        "q_sample_id",
                        "mechanism_id",
                        "grid_index",
                    )
                },
                "selection_values": {
                    "stored_isotropic_speed": radius,
                    "determinant_cancellation_ratio": float(cancellation_score),
                },
            }
        )
    return {
        "schema_version": "v4.8.certification_followup_targeted_sample.v1",
        "reviewed_commit": REVIEWED,
        "selection_rule": (
            "Fixed span_j1_095_j2_095 atlas shard, excluding the frozen sample. "
            "Full-rank stored maps with a "
            "positive radius and nonzero exact determinant are eligible. Select "
            "the largest determinant cancellation ratio, then the smallest "
            "positive stored isotropic speed among remaining rows. Ties are "
            "resolved by file line order. Selection uses stored values only."
        ),
        "original_sample_sha256": hashlib.sha256(original_sample).hexdigest(),
        "selection_domain_n_eligible": len(candidates),
        "velocity": selected,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    print(
        json.dumps(freeze(parser.parse_args().repo.resolve()), indent=2, sort_keys=True)
    )
