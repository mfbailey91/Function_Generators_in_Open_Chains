#!/usr/bin/env python3
"""Read-only probe: compare recorded identity across actual BLAS pool sizes.

Run with the repository's Python dependencies plus threadpoolctl available.
No scientific evaluation, campaign restart, or repository writes occur.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


CHILD = r'''
import json
import numpy as np
from threadpoolctl import threadpool_info
from inequality_mechanisms.experiments.v4.population_campaign_runtime import _environment
from inequality_mechanisms.experiments.v4.population_campaign_design import population_digest

np.eye(2) @ np.eye(2)
environment = _environment()
fields = ("user_api", "internal_api", "num_threads", "prefix", "version",
          "threading_layer", "architecture")
pools = [{key: pool.get(key) for key in fields}
         for pool in threadpool_info() if pool.get("user_api") == "blas"]
print(json.dumps({"recorded_environment": environment,
                  "recorded_environment_digest": population_digest(environment),
                  "actual_blas_pools": pools}))
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo_root", type=Path)
    parser.add_argument("--output", type=Path,
                        default=Path(__file__).with_suffix(".json"))
    args = parser.parse_args()
    repo = args.repo_root.resolve(strict=True)
    revision = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], check=True,
        capture_output=True, text=True,
    ).stdout.strip()
    rows = []
    for requested_threads in (1, 2):
        env = dict(os.environ)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONPATH"] = os.pathsep.join(
            [str(repo / "src"), env.get("PYTHONPATH", "")]
        )
        for key in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
                    "VECLIB_MAXIMUM_THREADS", "BLIS_NUM_THREADS"):
            env[key] = str(requested_threads)
        child = subprocess.run(
            [sys.executable, "-c", CHILD], env=env, cwd=repo,
            check=True, capture_output=True, text=True,
        )
        rows.append({"requested_blas_threads": requested_threads,
                     **json.loads(child.stdout)})
    equal = rows[0]["recorded_environment"] == rows[1]["recorded_environment"]
    actual = [[pool["num_threads"] for pool in row["actual_blas_pools"]]
              for row in rows]
    reproduced = equal and bool(actual[0]) and bool(actual[1]) and actual[0] != actual[1]
    result = {
        "reviewed_commit": revision,
        "scope": "Deterministic environment-identity probe; no timing or scientific workload",
        "recorded_environment_equal": equal,
        "actual_blas_thread_counts": actual,
        "portability_gap_reproduced": reproduced,
        "interpretation": (
            "The recorded environment can match while the actual BLAS execution "
            "configuration differs. Future profiled bounds must pin or verify this "
            "configuration. This probe does not claim that current blocked "
            "continuation was admitted, nor measure the runtime impact."
        ),
        "source_paths": [
            "src/inequality_mechanisms/experiments/v4/population_campaign_runtime.py:121-132",
            "src/inequality_mechanisms/experiments/v4/population_campaign.py:815-820",
        ],
        "runs": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({key: result[key] for key in (
        "reviewed_commit", "recorded_environment_equal",
        "actual_blas_thread_counts", "portability_gap_reproduced")}, indent=2))
    return 0 if reproduced else 1


if __name__ == "__main__":
    raise SystemExit(main())
