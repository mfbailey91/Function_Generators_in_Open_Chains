#!/usr/bin/env python3
"""Preflight or run the bounded Phase C mixed-pair qualification."""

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
from inequality_mechanisms.experiments.v4.population_phase_c import (
    prepare_mixed_launch,
    settle_mixed_diagnostic,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    run_mixed_worker,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument("--check", action="store_true")
    args.add_argument("--run", action="store_true")
    parser.add_argument("--retained-calibration", type=Path, required=True)
    options = parser.parse_args()
    if options.run:
        # The dedicated supervisor installs its hard partition after the fork.
        soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        startup = 120 if soft == resource.RLIM_INFINITY else min(120, soft)
        resource.setrlimit(resource.RLIMIT_CPU, (startup, hard))

    repo = CANONICAL_REPO_ROOT
    launch = prepare_mixed_launch(repo, options.retained_calibration)
    record = launch.record()
    if options.check:
        print(strict_json({**record, "status": "launch_gates_passed"}))
        return 0

    root = launch.plan.destination
    root.mkdir(exist_ok=False)
    publish_population_json(root / "launch.json", record)

    def worker(
        emit: Callable[[dict[str, Any]], None],
        stop_requested: Callable[[], bool],
    ) -> dict[str, Any]:
        return run_mixed_worker(
            repo,
            root,
            source_revision=launch.plan.identity.source_revision,
            environment_digest=record["execution_digest"],
            emit=emit,
            stop_requested=stop_requested,
            limits=launch.limits,
        )

    supervisor = run_budgeted(
        worker,
        journal=root / "supervisor.jsonl",
        archive_root=root,
        limits=launch.limits,
    )
    charge = math.ceil(process_tree_cpu_seconds() + 0.25)
    report = settle_mixed_diagnostic(launch, supervisor, charged_cpu=charge)
    print(strict_json(report))
    return int(
        not report["cpu_cap_satisfied"]
        or report["diagnostic_retained_bytes"] > launch.limits.retained_bytes
        or supervisor["status"] in {"failed", "limit_breach"}
    )


if __name__ == "__main__":
    raise SystemExit(main())
