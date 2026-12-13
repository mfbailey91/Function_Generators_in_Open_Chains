"""Run a frozen resource-profile slot through the native population archive."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationCellEmission,
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    PopulationPhaseProgress,
    _remaining_checkpoint_record,
    iter_remaining_population_cell_ids,
    run_population_phase,
    verify_population_phase_inventory,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_b_worker import (
    _archive_replay,
    _evaluate,
    _Measurements,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    mixed_phase_limits,
)

if TYPE_CHECKING:
    from inequality_mechanisms.experiments.v4.population_budget_profile_roster import (
        ProfilePhase,
        ProfileRoster,
    )


class ProfileWorkerError(ValueError):
    """The profiling archive or its planned checkpoint changed."""


def profile_phase_identity(
    roster: ProfileRoster,
    phase: ProfilePhase,
    *,
    source_revision: str,
    environment_digest: str,
) -> PopulationPhaseIdentity:
    """Bind the native phase to the diagnostic cell and bank identities."""
    first = phase.cells[0]
    return PopulationPhaseIdentity(
        source_revision=source_revision,
        config_digest=roster.design_digest,
        task_bank_digest=roster.tasks["sha256"],
        population_bank_digest=roster.geometry["sha256"],
        environment_digest=environment_digest,
        campaign_id=first.campaign_id,
        phase_id=phase.phase_id,
        cohort=first.cohort,
        resolution_id=first.resolution_id,
    )


def profile_phase_limits(limits: PhaseBBudget) -> PopulationPhaseLimits:
    """Apply the existing mixed native archive limits inside the slot watchdog."""
    return mixed_phase_limits(limits)


def _confirm_interruption(
    path: Path,
    phase: ProfilePhase,
    result: Mapping[str, Any],
    emitted: int,
) -> dict[str, Any] | None:
    progress = result["progress"]
    n_remaining = len(phase.cells) - emitted
    if (
        result["status"] != "incomplete_execution"
        or result.get("reason") != "controlled_shutdown"
        or phase.interrupt_after != emitted
        or progress["n_cells"] != len(phase.cells)
        or progress["n_verified"] != emitted
        or progress["n_attempts"] != emitted
        or progress["n_completed_pairs"] != 0
        or progress["n_remaining"] != n_remaining
    ):
        return None

    # Check the durable native cursor against the intended suffix and decode the
    # checkpoint itself before requesting a native append-only resume.
    remaining = tuple(iter_remaining_population_cell_ids(path))
    if remaining != tuple(cell.cell_id for cell in phase.cells[emitted:]):
        raise ProfileWorkerError(
            "planned interruption changed the remaining cell order"
        )
    checkpoint = _remaining_checkpoint_record(
        path,
        path / "remaining/checkpoint-0000.jsonl.gz",
        ledger={"next_cell_index": emitted, "n_cells": len(phase.cells)},
    )
    if (
        checkpoint != result["remaining_inventory"]
        or checkpoint["reason"] != "controlled_shutdown"
    ):
        raise ProfileWorkerError("planned interruption checkpoint changed")
    return {
        "progress": progress,
        "remaining_inventory": checkpoint,
        "emission_count": emitted,
        "remaining_ids_sha256": hashlib.sha256(
            "".join(f"{cell_id}\n" for cell_id in remaining).encode()
        ).hexdigest(),
    }


def run_profile_worker(
    roster: ProfileRoster,
    slot: str,
    root: Path,
    *,
    source_revision: str,
    environment_digest: str,
    limits: PhaseBBudget,
    emit: Callable[[dict[str, Any]], None],
    stop_requested: Callable[[], bool],
) -> dict[str, Any]:
    """Measure the slot in the preflighted root, stopping on any unexpected partial."""
    phases = roster.slots[slot]
    if not phases:
        raise ProfileWorkerError("profiling slot has no native worker phases")
    measures = _Measurements(emit)
    native_limits = profile_phase_limits(limits)
    results: dict[str, Any] = {}
    interruptions: dict[str, Any] = {}
    replayed: list[str] = []
    status = "incomplete"

    def evaluator(planning_enabled: bool) -> PopulationEvaluator:
        return PopulationEvaluator(
            roster.geometry,
            roster.tasks,
            config_digest=roster.design_digest,
            planning_enabled=planning_enabled,
            observer=measures.stage,
        )

    def generate(
        phase: ProfilePhase,
        path: Path,
        identity: PopulationPhaseIdentity,
        *,
        resume: bool,
        planning_enabled: bool,
    ) -> tuple[dict[str, Any], bool, int]:
        stage = "native_phase_resume" if resume else "native_phase_generation"
        interrupt_after = None if resume else phase.interrupt_after
        emitted = 0
        planned_stop = False
        primary = evaluator(planning_enabled)

        def evaluate(cell: PopulationCell) -> PopulationCellEmission:
            nonlocal emitted
            if stop_requested() or (
                interrupt_after is not None and emitted >= interrupt_after
            ):
                raise KeyboardInterrupt
            emission = _evaluate(primary, cell, measures)
            emitted += 1
            return emission

        def validate(
            cell: PopulationCell, outcome: Mapping[str, Any], blobs: Mapping[str, bytes]
        ) -> None:
            with measures.stage("scientific_validation", {"cell_id": cell.cell_id}):
                primary.validate(cell, outcome, blobs)

        def progress(value: PopulationPhaseProgress) -> None:
            measures.event("phase_progress", progress=value.to_dict())

        def should_stop() -> bool:
            nonlocal planned_stop
            if stop_requested():
                return True
            planned_stop = interrupt_after is not None and emitted >= interrupt_after
            return planned_stop

        with measures.stage(stage, {}):
            result = run_population_phase(
                path,
                identity=identity,
                cells=phase.cells,
                evaluate=evaluate,
                validate=validate,
                limits=native_limits,
                resume=resume,
                on_progress=progress,
                stop_requested=should_stop,
                observer=measures.stage,
            )
        # The worker's absolute paths are not portable artifact identities.
        summary = {key: value for key, value in result.items() if key != "phase_root"}
        return summary, planned_stop, emitted

    try:
        for phase in phases:
            if stop_requested():
                break
            measures.phase = phase.phase_id
            measures.lane = "primary"
            identity = profile_phase_identity(
                roster,
                phase,
                source_revision=source_revision,
                environment_digest=environment_digest,
            )
            path = root / phase.phase_id
            planning_enabled = any(cell.column_id == "planning" for cell in phase.cells)
            summary, planned_stop, emitted = generate(
                phase, path, identity, resume=False, planning_enabled=planning_enabled
            )
            results[phase.phase_id] = summary
            if planned_stop and not stop_requested():
                with measures.stage("verify_interruption_checkpoint", {}):
                    interruption = _confirm_interruption(path, phase, summary, emitted)
                if interruption is not None:
                    interruptions[phase.phase_id] = interruption
                    measures.event("phase_interrupted_for_resume", **interruption)
                    if not stop_requested():
                        summary, _, _ = generate(
                            phase,
                            path,
                            identity,
                            resume=True,
                            planning_enabled=planning_enabled,
                        )
                        results[phase.phase_id] = summary
            measures.event("phase_result", **summary)
            if summary["status"] != "complete" or stop_requested():
                break
            if (
                phase.interrupt_after is not None
                and phase.phase_id not in interruptions
            ):
                raise ProfileWorkerError("native phase missed its planned interruption")

            if phase.replay:
                measures.lane = "replay"
                if not _archive_replay(
                    path,
                    identity=identity,
                    cells=phase.cells,
                    limits=native_limits,
                    fresh=evaluator(planning_enabled),
                    measures=measures,
                    stop_requested=stop_requested,
                ):
                    break
                replayed.append(phase.phase_id)
                measures.event(
                    "phase_replay_verified", manifest_sha256=summary["manifest_sha256"]
                )
            else:
                with measures.stage("verify_archive_inventory", {}):
                    verify_population_phase_inventory(
                        path, identity=identity, cells=phase.cells, limits=native_limits
                    )
        else:
            status = "complete"
    except KeyboardInterrupt:
        measures.event("worker_interrupted")

    return {
        "status": status,
        "phases": results,
        "replay_verified_phases": replayed,
        "interruptions": interruptions,
    }
