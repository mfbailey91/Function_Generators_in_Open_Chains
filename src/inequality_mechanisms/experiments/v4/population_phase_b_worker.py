"""Execute the fixed Phase B diagnostic inside a preflighted, budgeted worker."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from itertools import count
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    population_allocation,
)
from inequality_mechanisms.experiments.v4.population_bank_artifact import (
    load_population_geometry_bank,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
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
    _cell_from_dict,
    iter_population_phase_outcomes,
    run_population_phase,
    verify_population_phase_inventory,
)

_PRIOR_WORKLOAD = Path(
    "docs/software/planning/codex/V4_8_REVIEW_FIXES/profile_workload.json"
)
_EXPECTED_ORDER = (
    ("planning", "astar"),
    ("planning", "dijkstra"),
    ("flow", "q_euclidean"),
    ("flow", "u_covariant_q_control"),
    ("flow", "u_euclidean"),
)


class PhaseBWorkerError(ValueError):
    """The diagnostic workload or native archived scientific replay differs."""


@dataclass(frozen=True, slots=True)
class PhaseBInputs:
    geometry: Mapping[str, Any]
    tasks: Mapping[str, Any]
    cells: tuple[PopulationCell, ...]
    design_digest: str


def load_phase_b_inputs(repo_root: Path, manifest: Mapping[str, Any]) -> PhaseBInputs:
    """Authenticate the predecessor order, native cells and production input banks."""
    for name, digest in manifest["frozen_configuration_sha256"].items():
        path = repo_root / name
        if sha256_file(path) != digest:
            raise PhaseBWorkerError(f"frozen Phase B configuration changed: {name}")
    predecessor = repo_root / _PRIOR_WORKLOAD
    if (
        sha256_file(predecessor)
        != manifest["predecessors"]["old_diagnostic_workload_sha256"]
    ):
        raise PhaseBWorkerError("prior ordered diagnostic workload changed")
    previous = read_population_json(predecessor)["cells"]
    cells = []
    for ordinal, row in enumerate(manifest["ordered_cells"], 1):
        prior_index = row["predecessor_ordinal_zero_based"]
        if row["ordinal"] != ordinal or not 0 <= prior_index < len(previous):
            raise PhaseBWorkerError(
                "Phase B ordinal no longer identifies its prior cell"
            )
        source = {
            key: value
            for key, value in row.items()
            if key not in {"ordinal", "predecessor_ordinal_zero_based"}
        }
        if source != previous[prior_index]:
            raise PhaseBWorkerError("Phase B cell differs from its frozen prior record")
        payload = {key: value for key, value in source.items() if key != "cell_id"}
        cell = _cell_from_dict(payload)
        if cell.to_dict() != payload or cell.cell_id != row["cell_id"]:
            raise PhaseBWorkerError("Phase B cell ID or canonical parameters changed")
        cells.append(cell)

    if tuple((c.column_id, c.policy_id) for c in cells) != _EXPECTED_ORDER:
        raise PhaseBWorkerError("Phase B must preserve the five-cell policy ordering")
    first = cells[0]
    if (
        manifest["predecessors"]["first_previously_censored_cell_id"] != first.cell_id
        or first.cohort != "calibration"
        or first.level.planning_n != 129
        or first.level.edge_n_samples != 32
        or first.level.flow_dt != 0.0025
        or len({(c.pair_id, c.task_id, c.arm_id, c.level) for c in cells}) != 1
    ):
        raise PhaseBWorkerError("Phase B no longer begins on its censored fine tuple")

    geometry = load_population_geometry_bank(repo_root)
    tasks = load_integrated_task_bank(repo_root)
    design = population_campaign_design(
        task_bank_digest=tasks["sha256"],
        geometry_bank_digest=geometry["sha256"],
        integrated_config=load_integrated_evaluation(repo_root),
    )
    design_digest = population_digest(design)
    allocation = population_allocation(geometry)
    if (
        design_digest != manifest["scientific_design_digest"]
        or allocation.stratum_of_pair.get(first.pair_id) != first.stratum
        or first.pair_id not in allocation.pairs_by_cohort["calibration"]
    ):
        raise PhaseBWorkerError("Phase B design or calibration assignment changed")
    return PhaseBInputs(geometry, tasks, tuple(cells), design_digest)


class _Measurements:
    """Publish inclusive wall and process CPU timings, including open stages."""

    def __init__(self, emit: Callable[[dict[str, Any]], None]) -> None:
        self.emit = emit
        self.wall_start = time.monotonic()
        self.sequence = count()
        self.phase: str | None = None
        self.lane = "primary"
        self.cell_id: str | None = None

    def event(self, name: str, **payload: Any) -> None:
        self.emit(
            {
                "event": name,
                "phase": self.phase,
                "lane": self.lane,
                "cell_id": self.cell_id,
                "worker_cpu_seconds": time.process_time(),
                "wall_seconds": time.monotonic() - self.wall_start,
                **payload,
            }
        )

    @contextmanager
    def stage(self, name: str, details: Mapping[str, Any]) -> Iterator[None]:
        current_cell = details.get("cell_id", self.cell_id)
        previous_cell = self.cell_id
        self.cell_id = current_cell
        descriptor = {
            "stage": name,
            "stage_id": next(self.sequence),
            "details": dict(details),
        }
        if name == "native_cell":
            self.event("cell_started", attempt=details["attempt"])
        self.event("stage_started", **descriptor)
        started_cpu = time.process_time()
        started_wall = time.monotonic()
        try:
            yield
        except BaseException as exc:
            self.event(
                "stage_interrupted",
                **descriptor,
                detail=type(exc).__name__,
                elapsed_cpu_seconds=time.process_time() - started_cpu,
                elapsed_wall_seconds=time.monotonic() - started_wall,
            )
            raise
        else:
            self.event(
                "stage_completed",
                **descriptor,
                elapsed_cpu_seconds=time.process_time() - started_cpu,
                elapsed_wall_seconds=time.monotonic() - started_wall,
            )
            if name == "retained_cell":
                self.event("cell_complete")
        finally:
            self.cell_id = previous_cell


def phase_b_limits(manifest: Mapping[str, Any]) -> PopulationPhaseLimits:
    """Reserve half of the diagnostic storage allowance for each archive phase."""
    caps = manifest["caps"]
    phase_bytes = (
        min(
            int(caps["additional_retained_bytes"]),
            int(caps["additional_temporary_bytes"]),
        )
        // 2
    )
    rss = int(caps["aggregate_process_tree_peak_rss_bytes"])
    pair_bytes = min(phase_bytes, rss // 4)
    cell_bytes = min(pair_bytes, 24 * 1024**2)
    return PopulationPhaseLimits(
        max_phase_bytes=phase_bytes,
        max_pair_bytes=pair_bytes,
        max_blob_bytes=min(cell_bytes, 16 * 1024**2),
        max_cell_blob_bytes=cell_bytes,
        max_cpu_seconds=float(caps["worker_hard_cpu_seconds"]),
        max_rss_bytes=rss,
        progress_interval_seconds=30.0,
    )


def phase_b_identity(
    inputs: PhaseBInputs, *, phase: str, source_revision: str, environment_digest: str
) -> PopulationPhaseIdentity:
    first = inputs.cells[0]
    return PopulationPhaseIdentity(
        source_revision=source_revision,
        config_digest=inputs.design_digest,
        task_bank_digest=inputs.tasks["sha256"],
        population_bank_digest=inputs.geometry["sha256"],
        environment_digest=environment_digest,
        campaign_id=first.campaign_id,
        phase_id=f"phase_b_{phase}",
        cohort=first.cohort,
        resolution_id=first.resolution_id,
    )


def _evaluate(
    evaluator: PopulationEvaluator, cell: PopulationCell, measures: _Measurements
) -> PopulationCellEmission:
    outcome, blobs = evaluator.evaluate(cell)
    result = outcome["result"]
    flow_fields = {}
    if cell.column_id == "flow":
        flow_fields = {
            "dt": result["spec"]["dt"],
            "scheduled_horizon": result["spec"]["horizon"],
            "final_t": result["final_t"],
            "attempted_steps": result["attempted_steps"],
            "completed_steps": result["completed_steps"],
        }
    measures.event(
        "scientific_outcome",
        cell_id=cell.cell_id,
        column_id=cell.column_id,
        policy_id=cell.policy_id,
        scientific_status=outcome["status"],
        **flow_fields,
    )
    return PopulationCellEmission(outcome, blobs)


def _archive_replay(
    path: Path,
    *,
    identity: PopulationPhaseIdentity,
    cells: tuple[PopulationCell, ...],
    limits: PopulationPhaseLimits,
    fresh: PopulationEvaluator,
    measures: _Measurements,
    stop_requested: Callable[[], bool],
) -> bool:
    with measures.stage("verify_archive_inventory", {}):
        verify_population_phase_inventory(
            path, identity=identity, cells=cells, limits=limits
        )

    def validate(
        cell: PopulationCell, outcome: Mapping[str, Any], blobs: Mapping[str, bytes]
    ) -> None:
        with measures.stage("scientific_validation", {"cell_id": cell.cell_id}):
            fresh.validate(cell, outcome, blobs)

    stream = iter_population_phase_outcomes(
        path, identity=identity, cells=cells, validate=validate, limits=limits
    )
    try:
        for expected in cells:
            if stop_requested():
                return False
            with measures.stage("read_archive_next", {"cell_id": expected.cell_id}):
                cell, outcome, blobs = next(stream)
            if cell != expected:
                raise PhaseBWorkerError(
                    "archive readback departed from frozen cell order"
                )
            if stop_requested():
                return False
            with measures.stage("independent_replay", {"cell_id": cell.cell_id}):
                repeated = _evaluate(fresh, cell, measures)
                if strict_json(repeated.outcome) != strict_json(dict(outcome)) or dict(
                    repeated.blobs
                ) != dict(blobs):
                    raise PhaseBWorkerError(
                        f"independent replay differs: {cell.cell_id}"
                    )
            measures.event("cell_replay_verified", cell_id=cell.cell_id)
        with measures.stage("finish_archive_readback", {}):
            # Exhausting native readback independently authenticates phase totals.
            if next(stream, None) is not None:
                raise PhaseBWorkerError("archive has additional unplanned cells")
    finally:
        stream.close()
    return True


def run_phase_b_worker(
    repo_root: Path,
    output_root: Path,
    manifest: Mapping[str, Any],
    *,
    source_revision: str,
    environment_digest: str,
    emit: Callable[[dict[str, Any]], None],
    stop_requested: Callable[[], bool],
) -> dict[str, Any]:
    """Run primary generation before replay in the preflighted diagnostic root."""
    measures = _Measurements(emit)
    with measures.stage("load_verified_inputs", {}):
        inputs = load_phase_b_inputs(repo_root, manifest)
    limits = phase_b_limits(manifest)
    completed: list[
        tuple[Path, PopulationPhaseIdentity, tuple[PopulationCell, ...]]
    ] = []

    def evaluator(phase: str) -> PopulationEvaluator:
        return PopulationEvaluator(
            inputs.geometry,
            inputs.tasks,
            config_digest=inputs.design_digest,
            planning_enabled=phase == "planning",
            observer=measures.stage,
        )

    def evaluate(cell: PopulationCell) -> PopulationCellEmission:
        if stop_requested():
            raise KeyboardInterrupt
        return _evaluate(primary, cell, measures)

    def validate(
        cell: PopulationCell, outcome: Mapping[str, Any], blobs: Mapping[str, bytes]
    ) -> None:
        with measures.stage("scientific_validation", {"cell_id": cell.cell_id}):
            primary.validate(cell, outcome, blobs)

    phase_results = {}
    replayed = []
    try:
        for phase in ("planning", "flow"):
            if stop_requested():
                break
            measures.phase = phase
            primary = evaluator(phase)
            cells = tuple(cell for cell in inputs.cells if cell.column_id == phase)
            path = output_root / phase
            identity = phase_b_identity(
                inputs,
                phase=phase,
                source_revision=source_revision,
                environment_digest=environment_digest,
            )

            def progress(value: PopulationPhaseProgress) -> None:
                measures.event("phase_progress", progress=value.to_dict())

            with measures.stage("native_phase_generation", {}):
                result = run_population_phase(
                    path,
                    identity=identity,
                    cells=cells,
                    evaluate=evaluate,
                    validate=validate,
                    limits=limits,
                    on_progress=progress,
                    stop_requested=stop_requested,
                    observer=measures.stage,
                )
            # Paths inside the worker/sandbox are not portable artifact identities.
            summary = {
                key: value for key, value in result.items() if key != "phase_root"
            }
            phase_results[phase] = summary
            measures.event("phase_result", **summary)
            if result["status"] != "complete":
                break
            completed.append((path, identity, cells))

        measures.lane = "replay"
        for path, identity, cells in completed:
            if stop_requested():
                break
            measures.phase = path.name
            if not _archive_replay(
                path,
                identity=identity,
                cells=cells,
                limits=limits,
                fresh=evaluator(path.name),
                measures=measures,
                stop_requested=stop_requested,
            ):
                break
            replayed.append(path.name)
            measures.event("phase_replay_verified")
    except KeyboardInterrupt:
        measures.event("worker_interrupted")
        return {
            "status": "incomplete",
            "phases": phase_results,
            "replay_verified_phases": replayed,
        }

    return {
        "status": "complete" if len(replayed) == 2 else "incomplete",
        "phases": phase_results,
        "replay_verified_phases": replayed,
    }
