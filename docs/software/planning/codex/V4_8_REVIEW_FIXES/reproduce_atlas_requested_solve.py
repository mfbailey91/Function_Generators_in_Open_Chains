"""Read the historical atlas row that exposed producer-side LAPACK cancellation."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import subprocess
from fractions import Fraction
from itertools import islice
from pathlib import Path

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4VerificationUnresolved,
    verify_velocity_record,
)
from inequality_mechanisms.metrics.velocity import _solve_full_rank_planar

CASE = "span_j1_095_j2_095"
SAMPLE = f"{CASE}__q_0000_0001"
ROOTS = ("v4_4_intrinsic_velocity_atlas", "v4_4_velocity_atlas_corrective")


def _backward_errors(matrix, rates, target):
    rounded_rates = tuple(Fraction(float(value)) for value in rates)
    errors = []
    for row, rhs in zip(matrix, target, strict=True):
        left, right = (
            Fraction(float(entry)) * rate
            for entry, rate in zip(row, rounded_rates, strict=True)
        )
        exact_rhs = Fraction(float(rhs))
        scale = abs(left) + abs(right) + abs(exact_rhs)
        errors.append(float(abs(left + right - exact_rhs) / scale) if scale else 0.0)
    return errors


def check(repo):
    records = []
    bound = float(64 * np.finfo(np.float64).eps)
    for root in ROOTS:
        relative = Path(
            "results/v4_review", root, "cases", CASE, "velocity_samples.jsonl.gz"
        )
        path = repo / relative
        with gzip.open(path, "rb") as stream:
            (line,) = islice(stream, 3, 4)
        row = json.loads(line)
        if row["q_sample_id"] != SAMPLE or row["mechanism_id"] != "fourbar":
            raise ValueError("retained atlas row identity changed")
        try:
            verify_velocity_record(row)
        except V4_4VerificationUnresolved as error:
            original_disposition = str(error)
        else:
            raise ValueError("retained atlas repro should be numerically unresolved")
        (request,) = [
            item
            for item in row["ik_requests"]
            if (item["direction"], item["policy"], item["rate_policy"])
            == ("positive_x", "exact", "report_only")
        ]
        matrix = row["capability"]["j_xu"]
        target = request["target_velocity"]
        original = request["result"]["requested_rates"]
        corrected = _solve_full_rank_planar(np.asarray(matrix), np.asarray(target))
        prior_error = _backward_errors(matrix, original, target)
        corrected_error = _backward_errors(matrix, corrected, target)
        if max(prior_error) <= bound or max(corrected_error) > bound:
            raise ValueError("producer fallback regression did not reproduce")
        records.append(
            {
                "row": SAMPLE,
                "arm": "fourbar",
                "path": relative.as_posix(),
                "line_number": 4,
                "raw_line_sha256": hashlib.sha256(line).hexdigest(),
                "git_blob": subprocess.check_output(
                    ["git", "hash-object", relative.as_posix()], cwd=repo, text=True
                ).strip(),
                "requested_target": target,
                "raw_jacobian": matrix,
                "condition_number": row["capability"]["rank_reports"]["u_to_x"][
                    "condition_number"
                ],
                "archived_rates": original,
                "archived_componentwise_backward_errors": prior_error,
                "archived_row_disposition": "unresolved",
                "reason": original_disposition,
                "corrected_producer_rates_recomputed_in_memory": corrected.tolist(),
                "corrected_componentwise_backward_errors": corrected_error,
            }
        )
    return {
        "schema_version": "v4.8.review_fix_atlas_requested_solve_followup.v1",
        "source_revision": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=repo, text=True
        ).strip(),
        "scope": "Targeted trace of the fresh integration regression. Distinct "
        "from the frozen stratified sample. Historical rows are preserved.",
        "policy": "exact",
        "rate_policy": "report_only",
        "direction": "positive_x",
        "componentwise_backward_error_bound": bound,
        "records": records,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            check(args.repo.resolve()), sort_keys=True, indent=2, allow_nan=False
        )
    )
