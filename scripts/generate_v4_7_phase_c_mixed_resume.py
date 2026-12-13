#!/usr/bin/env python3
"""Preflight or continue the frozen Phase C mixed-pair diagnostic."""

from __future__ import annotations

import argparse
import math
import resource
from collections.abc import Callable
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    publish_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    process_tree_cpu_seconds,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import run_budgeted
from inequality_mechanisms.experiments.v4.population_phase_c_resume import (
    prepare_mixed_resume,
    settle_mixed_resume,
)
from inequality_mechanisms.experiments.v4.population_phase_c_resume_worker import (
    run_mixed_resume_worker,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--run", action="store_true")
    parser.add_argument(
        "--retry",
        action="store_true",
        help="Use the verified 1,155-cell watchdog checkpoint",
    )
    parser.add_argument("--retained-calibration", type=Path, required=True)
    options = parser.parse_args()
    if options.run:
        # Bound initial verification. The supervisor installs its own partition.
        soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        startup = 120 if soft == resource.RLIM_INFINITY else min(120, soft)
        resource.setrlimit(resource.RLIMIT_CPU, (startup, hard))

    repo = CANONICAL_REPO_ROOT
    launch = prepare_mixed_resume(
        repo, options.retained_calibration, retry=options.retry
    )
    record = launch.record()
    if options.check:
        print(strict_json({**record, "status": "launch_gates_passed"}))
        return 0

    root = launch.plan.destination
    root.mkdir(exist_ok=False)
    publish_population_json(root / "launch.json", record)

    def worker(
        emit: Callable[[dict[str, Any]], None], stop_requested: Callable[[], bool]
    ) -> dict[str, Any]:
        return run_mixed_resume_worker(
            repo,
            root,
            prior_root=launch.prior_root,
            prior_launch=launch.prior_launch,
            prior_custody=launch.prior_custody,
            prior_cursor=launch.manifest["predecessor"]["cursor"],
            prior_remaining_ids_sha256=launch.manifest["predecessor"][
                "remaining_ids_sha256"
            ],
            limits=launch.limits,
            emit=emit,
            stop_requested=stop_requested,
            prior_native_limits_digest=launch.predecessor_native_limits_digest,
        )

    supervisor = run_budgeted(
        worker,
        journal=root / "supervisor.jsonl",
        archive_root=root,
        limits=launch.limits,
    )
    # Count this invocation and its children, including verified import and replay.
    charge = math.ceil(process_tree_cpu_seconds() + 0.25)
    report = settle_mixed_resume(launch, supervisor, charged_cpu=charge)
    print(strict_json(report))
    return int(
        not report["cpu_cap_satisfied"]
        or report["diagnostic_retained_bytes"] > launch.limits.retained_bytes
        or supervisor["status"] in {"failed", "limit_breach"}
    )


if __name__ == "__main__":
    raise SystemExit(main())
