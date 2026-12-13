"""Measure the exact mixed Phase C candidate through the native archive."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    frozen_population_task_ids,
    iter_population_cells,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    calibration_phases,
    population_campaign_design,
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationCellEmission,
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    PopulationPhaseProgress,
    run_population_phase,
)
from inequality_mechanisms.experiments.v4.population_phase_b import PHASE_A_MANIFEST
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_b_worker import (
    PhaseBInputs,
    _archive_replay,
    _evaluate,
    _Measurements,
    load_phase_b_inputs,
)

_REHEARSAL = Path(
    "docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_partial/"
    "fine_rehearsal.json"
)
_MIXED_PHASE = "mixed"
_MIXED_COUNTS = {"planning": 768, "flow": 1152}


class PhaseCMixedWorkerError(ValueError):
    """The mixed candidate no longer agrees with the committed fine rehearsal."""


def _ordered_id_hash(cells: Sequence[PopulationCell]) -> str:
    return hashlib.sha256(
        "".join(f"{cell.cell_id}\n" for cell in cells).encode()
    ).hexdigest()


def load_mixed_inputs(repo: Path) -> PhaseBInputs:
    """Rebuild the full fine roster and select the original diagnostic pair."""
    phase_a = read_population_json(repo / PHASE_A_MANIFEST)
    phase_b = load_phase_b_inputs(repo, phase_a)
    receipt = read_population_json(repo / _REHEARSAL)
    candidate = receipt["future_mixed_rehearsal_candidate"]
    pair_id = phase_b.cells[0].pair_id
    design = population_campaign_design(
        task_bank_digest=phase_b.tasks["sha256"],
        geometry_bank_digest=phase_b.geometry["sha256"],
        integrated_config=load_integrated_evaluation(repo),
    )
    columns = ("planning", "flow")
    phase = calibration_phases(design, finer_columns=columns)[2]
    if (
        receipt["phase_id"] != phase.phase_id
        or receipt["phase_columns"] != list(columns)
        or candidate["pair_id"] != pair_id
        or phase_b.design_digest != receipt["design_digest"]
        or population_digest(design) != phase_b.design_digest
        or phase.level.to_dict() != candidate["level"]
    ):
        raise PhaseCMixedWorkerError(
            "mixed pair design differs from the frozen receipt"
        )
    roster = tuple(
        iter_population_cells(
            population_allocation(phase_b.geometry),
            campaign_id=design["campaign_id"],
            task_ids=frozen_population_task_ids(phase_b.tasks),
            cohort=phase.cohort,
            resolution_id=phase.resolution_id,
            level=phase.level,
            calibration_columns=columns,
        )
    )
    cells = tuple(cell for cell in roster if cell.pair_id == pair_id)
    if (
        len(roster) != 15_360
        or _ordered_id_hash(roster) != receipt["ordered_cell_ids_sha256"]
        or len(cells) != candidate["cells"]
        or len({cell.task_id for cell in cells}) != candidate["distinct_tasks"]
        or Counter(cell.column_id for cell in cells) != _MIXED_COUNTS
        or _MIXED_COUNTS != candidate["cells_by_column"]
        or _ordered_id_hash(cells) != candidate["ordered_cell_ids_sha256"]
    ):
        raise PhaseCMixedWorkerError("mixed pair order differs from the frozen receipt")
    return PhaseBInputs(phase_b.geometry, phase_b.tasks, cells, phase_b.design_digest)


def mixed_phase_identity(
    inputs: PhaseBInputs, *, source_revision: str, environment_digest: str
) -> PopulationPhaseIdentity:
    first = inputs.cells[0]
    return PopulationPhaseIdentity(
        source_revision=source_revision,
        config_digest=inputs.design_digest,
        task_bank_digest=inputs.tasks["sha256"],
        population_bank_digest=inputs.geometry["sha256"],
        environment_digest=environment_digest,
        campaign_id=first.campaign_id,
        phase_id="phase_c_mixed",
        cohort=first.cohort,
        resolution_id=first.resolution_id,
    )


def mixed_phase_limits(budget: PhaseBBudget) -> PopulationPhaseLimits:
    """Apply the native phase limits inside the aggregate worker watchdog."""
    phase_bytes = budget.combined_bytes - budget.parent_retained_bytes
    pair_bytes = min(
        phase_bytes,
        budget.retained_bytes - budget.parent_retained_bytes,
        budget.peak_rss_bytes // 4,
    )
    cell_bytes = min(pair_bytes, 24 * 1024**2)
    return PopulationPhaseLimits(
        max_phase_bytes=phase_bytes,
        max_pair_bytes=pair_bytes,
        max_blob_bytes=min(cell_bytes, 16 * 1024**2),
        max_cell_blob_bytes=cell_bytes,
        max_cpu_seconds=float(budget.worker_cpu_seconds),
        max_rss_bytes=budget.peak_rss_bytes,
        progress_interval_seconds=30.0,
    )


def run_mixed_worker(
    repo: Path,
    output_root: Path,
    *,
    source_revision: str,
    environment_digest: str,
    emit: Callable[[dict[str, Any]], None],
    stop_requested: Callable[[], bool],
    limits: PhaseBBudget,
) -> dict[str, Any]:
    """Run a native mixed phase, then replay it independently if it publishes."""
    measures = _Measurements(emit)
    phases: dict[str, Any] = {}
    replayed: list[str] = []

    try:
        with measures.stage("load_verified_inputs", {}):
            inputs = load_mixed_inputs(repo)
        if stop_requested():
            raise KeyboardInterrupt
        measures.phase = _MIXED_PHASE
        path = output_root / _MIXED_PHASE
        native_limits = mixed_phase_limits(limits)
        identity = mixed_phase_identity(
            inputs,
            source_revision=source_revision,
            environment_digest=environment_digest,
        )

        def evaluator() -> PopulationEvaluator:
            return PopulationEvaluator(
                inputs.geometry,
                inputs.tasks,
                config_digest=inputs.design_digest,
                planning_enabled=True,
                observer=measures.stage,
            )

        primary = evaluator()

        def evaluate(cell: PopulationCell) -> PopulationCellEmission:
            if stop_requested():
                raise KeyboardInterrupt
            return _evaluate(primary, cell, measures)

        def validate(
            cell: PopulationCell, outcome: Mapping[str, Any], blobs: Mapping[str, bytes]
        ) -> None:
            with measures.stage("scientific_validation", {"cell_id": cell.cell_id}):
                primary.validate(cell, outcome, blobs)

        def progress(value: PopulationPhaseProgress) -> None:
            measures.event("phase_progress", progress=value.to_dict())

        with measures.stage("native_phase_generation", {}):
            result = run_population_phase(
                path,
                identity=identity,
                cells=inputs.cells,
                evaluate=evaluate,
                validate=validate,
                limits=native_limits,
                on_progress=progress,
                stop_requested=stop_requested,
                observer=measures.stage,
            )
        summary = {key: value for key, value in result.items() if key != "phase_root"}
        phases[_MIXED_PHASE] = summary
        measures.event("phase_result", **summary)

        if result["status"] == "complete" and not stop_requested():
            # Release primary cached geometry and trajectories before replay.
            del primary
            measures.lane = "replay"
            if _archive_replay(
                path,
                identity=identity,
                cells=inputs.cells,
                limits=native_limits,
                fresh=evaluator(),
                measures=measures,
                stop_requested=stop_requested,
            ):
                replayed.append(_MIXED_PHASE)
                measures.event("phase_replay_verified")
    except KeyboardInterrupt:
        measures.event("worker_interrupted")

    return {
        "status": "complete" if replayed else "incomplete",
        "phases": phases,
        "replay_verified_phases": replayed,
    }
