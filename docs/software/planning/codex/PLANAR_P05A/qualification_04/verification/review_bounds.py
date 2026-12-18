"""Recompute the two conditional worksheets without creating a production root.

Run from the repository root. This is a read-only review aid, with no launcher.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_memory import (
    PROCESS_TREE_CEILING,
    WATCHDOG_RESERVE,
    verified_historical_dimensions,
)
from inequality_mechanisms.audits.p05a_qualification import (
    DIAGNOSTIC_SHAPES,
    DiagnosticDesign,
    component_reservations,
    digest,
)
from inequality_mechanisms.audits.planar_p05a import (
    P05A_RESULT_PARENT,
    _reviewed_memory_inputs,
)
from inequality_mechanisms.audits.planar_paths import RunAdmissionError
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)


def review(repo: Path, run_id: str, source: str) -> dict[str, Any]:
    graph = verified_historical_dimensions(repo, run_id)
    shape = DIAGNOSTIC_SHAPES[run_id]
    path = repo / P05A_RESULT_PARENT / run_id
    if path.exists() or path.is_symlink():
        raise ValueError("Reserved diagnostic root is occupied")
    environment = capture_population_environment(archive_root=path)
    # These digests identify this arithmetic exercise only.
    scope = digest(["conditional_worksheet_only", run_id, asdict(graph), shape])
    identity = resource_execution_identity(
        environment,
        source_revision=source,
        design_digest=scope,
        workers=1,
        cache_regime="p05a_phase_local_solver_and_verifier",
    )
    issues = execution_identity_issues(identity, workers=1, require_storage=True)
    design = DiagnosticDesign(run_id, graph, shape, source, scope, digest(identity))
    charges = component_reservations(design)
    stages = {name: sum(values.values()) for name, values in charges.items()}
    try:
        _reviewed_memory_inputs(repo, run_id)
    except RunAdmissionError as exc:
        reason = str(exc)
    else:
        raise ValueError("New review inputs require a new decision")
    ceiling = PROCESS_TREE_CEILING - WATCHDOG_RESERVE
    h = shape[-1]
    move = graph.directed_edges * h * (h + 1) // 2
    hold = graph.nodes * h
    return {
        "purpose": "conditional_worksheet_only",
        "source": source,
        "graph": asdict(graph),
        "shape": shape,
        "review_status": reason,
        "processor": environment["processor"],
        "execution_identity_issues": issues,
        "production_authorized": False,
        "historical_full_move_arcs_per_pass": move,
        "historical_indexed_holds_per_pass": hold,
        "twelve_slot_two_pass_upper_without_repeats": 24 * move + 12 * hold,
        "partial_reservations_per_phase": charges,
        "stage_bytes": stages,
        "residual_capacity_bytes": ceiling - max(stages.values()),
        "preflight_ceiling_bytes": ceiling,
        "production_decision": "held",
    }


if __name__ == "__main__":
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    print(
        json.dumps(
            {k: review(Path.cwd(), k, revision) for k in DIAGNOSTIC_SHAPES}, indent=2
        )
    )
