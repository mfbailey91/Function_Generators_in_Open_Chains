#!/usr/bin/env python3
"""Run the authorized, bounded Phase B qualification diagnostic."""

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
    PhaseBDiagnosticError,
    prepare_phase_b_launch,
    process_tree_cpu_seconds,
    publish_settlement,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    run_budgeted,
    validate_phase_b_supervision,
)
from inequality_mechanisms.experiments.v4.population_phase_b_worker import (
    run_phase_b_worker,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--run", action="store_true")
    parser.add_argument("--retained-calibration", type=Path, required=True)
    options = parser.parse_args()
    repo = CANONICAL_REPO_ROOT
    if options.run:
        # Set a soft startup limit. The hard parent limit is applied after fork
        # so the supervised worker can install its separate hard allowance.
        soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
        startup = 120 if soft == resource.RLIM_INFINITY else min(120, soft)
        resource.setrlimit(resource.RLIMIT_CPU, (startup, hard))
    launch = prepare_phase_b_launch(repo, options.retained_calibration)
    budget = PhaseBBudget(**launch.limits)
    validate_phase_b_supervision(budget)
    elapsed = process_tree_cpu_seconds()
    if elapsed >= budget.supervisor_cpu_seconds - 5:
        raise PhaseBDiagnosticError(
            "launch preflight exhausted its supervisor headroom"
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
    ) -> None:
        result = run_phase_b_worker(
            repo,
            root,
            launch.manifest,
            source_revision=launch.plan.identity.source_revision,
            environment_digest=record["execution_digest"],
            emit=emit,
            stop_requested=stop_requested,
        )
        emit({"event": "worker_result", "result": result})

    settled = run_budgeted(
        worker,
        journal=root / "supervisor.jsonl",
        archive_root=root,
        limits=budget,
    )
    # Include import, preflight and all kernel-charged child CPU. Round upward
    # with a small reserve for final settlement serialization.
    charge = math.ceil(process_tree_cpu_seconds() + 0.25)
    report = publish_settlement(launch, settled, charged_cpu=charge)
    print(strict_json(report))
    return int(
        charge > budget.aggregate_cpu_seconds
        or report["diagnostic_retained_bytes"] > budget.retained_bytes
        or settled["status"] in {"failed", "limit_breach"}
    )


if __name__ == "__main__":
    raise SystemExit(main())
