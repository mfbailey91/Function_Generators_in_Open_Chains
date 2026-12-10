"""Frozen V4.7 calibration ladder and post-calibration work identities."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
)
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    integrated_evaluation_digest,
)
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    BOOTSTRAP_SEED,
    CONFIRMATION_SOLVER_SEED,
    SOLVER_SEED,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    ARTIFACT_BUDGET_BYTES,
    CPU_BUDGET_SECONDS,
    MAX_RAM_FRACTION,
    PopulationLevel,
    PopulationMatrixError,
)

CAMPAIGN_ID = "v4.7_paired_population_v1"
POPULATION_RESULT_ROOT = "results/v4_review/v4_7_paired_population_corrective"
NUMERICAL_COLUMNS = ("planning", "tracking", "flow")
ALL_COLUMNS = ("planning", "tracking", "force", "flow")
_GRIDS = (33, 65, 129, 257)
_TIMESTEPS = (0.01, 0.005, 0.0025, 0.00125)
_COHORT_COUNTS = {
    "calibration": 8,
    "pilot": 16,
    "production": 128,
    "heldout": 32,
    "heldout_refinement": 8,
}
TASKS_PER_PAIR = 128
ARMS_PER_TASK = 3


def population_digest(payload: Mapping[str, Any]) -> str:
    return hashlib.sha256(strict_json(dict(payload), indent=None).encode()).hexdigest()


def population_campaign_design(
    *,
    task_bank_digest: str,
    geometry_bank_digest: str,
    integrated_config: Mapping[str, Any],
) -> dict[str, Any]:
    """Bind immutable task, geometry, solver, and resource settings."""
    edge_samples = integrated_config["edge_n_samples"]
    if type(edge_samples) is not int or edge_samples not in (32, 64):
        raise PopulationMatrixError(
            "population requires the frozen V4.6 edge resolution"
        )
    return {
        "schema_version": "v4.7.population_campaign_design.v1",
        "campaign_id": CAMPAIGN_ID,
        "task_bank_digest": task_bank_digest,
        "geometry_bank_digest": geometry_bank_digest,
        "integrated_config_digest": integrated_evaluation_digest(integrated_config),
        "task_counts": {"neutral": 64, "application": 64},
        "cohort_counts": dict(_COHORT_COUNTS),
        "policy_cells": [list(cell) for cell in REQUIRED_POLICY_CELLS],
        "planning_grid_ladder": list(_GRIDS[:3]),
        "integration_timestep_ladder": list(_TIMESTEPS[:3]),
        "calibrated_edge_n_samples": edge_samples,
        "confirmation_fallback_grid": _GRIDS[3],
        "confirmation_fallback_timestep": _TIMESTEPS[3],
        "inherited_integrated_tracking_dt": integrated_config["tracking_dt"],
        "inherited_integrated_flow_dt": integrated_config["flow_dt"],
        "solver_seed": SOLVER_SEED,
        "confirmation_solver_seed": CONFIRMATION_SOLVER_SEED,
        "bootstrap_seed": BOOTSTRAP_SEED,
        "max_cpu_seconds": CPU_BUDGET_SECONDS,
        "max_artifact_bytes": ARTIFACT_BUDGET_BYTES,
        "max_ram_fraction": MAX_RAM_FRACTION,
        "workers": 1,
    }


@dataclass(frozen=True, slots=True)
class PopulationPhase:
    """Exact cells for one named phase at one declared set of resolutions."""

    phase_id: str
    cohort: str
    resolution_id: str
    level: PopulationLevel
    columns: tuple[str, ...]

    def counts(self) -> dict[str, int]:
        per_column = {
            name: sum(column == name for column, _ in REQUIRED_POLICY_CELLS)
            for name in self.columns
        }
        instances = _COHORT_COUNTS[self.cohort] * TASKS_PER_PAIR * ARMS_PER_TASK
        return {name: per_column.get(name, 0) * instances for name in ALL_COLUMNS}


def calibration_phases(
    design: Mapping[str, Any], *, finer_columns: Sequence[str] = NUMERICAL_COLUMNS
) -> tuple[PopulationPhase, ...]:
    """Declare all base attempts and a reproducible numerical-only ladder."""
    edge_samples = int(design["calibrated_edge_n_samples"])
    if not finer_columns or tuple(finer_columns) != tuple(
        name for name in NUMERICAL_COLUMNS if name in finer_columns
    ):
        raise PopulationMatrixError("invalid fine calibration column inventory")
    return tuple(
        PopulationPhase(
            f"calibration_{index}",
            "calibration",
            f"calibration_level_{index}",
            PopulationLevel(
                _GRIDS[index], edge_samples, _TIMESTEPS[index], _TIMESTEPS[index]
            ),
            columns,
        )
        for index, columns in enumerate(
            (ALL_COLUMNS, NUMERICAL_COLUMNS, tuple(finer_columns))
        )
    )


def fine_calibration_columns(
    design: Mapping[str, Any],
    adjacent: Mapping[str, Mapping[str, Any]],
) -> tuple[str, ...]:
    """Request the finest level for failed columns and changed event statuses."""
    if set(adjacent) != set(NUMERICAL_COLUMNS):
        raise PopulationMatrixError("three complete numerical comparisons are required")
    return tuple(
        name
        for name in NUMERICAL_COLUMNS
        if (
            not adjacent[name]["passes"]
            or adjacent[name]["counts"].get("boundary_or_rank_event", 0)
            or not _respects_inherited_step(design, name, 0)
        )
    )


def _respects_inherited_step(
    design: Mapping[str, Any], column: str, index: int
) -> bool:
    if column == "planning":
        return True
    return _TIMESTEPS[index] <= float(design[f"inherited_integrated_{column}_dt"])


def freeze_numerical_choice(
    design: Mapping[str, Any],
    *,
    coarse_to_middle: Mapping[str, Mapping[str, Any]],
    middle_to_fine: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Select coarsest passing resolutions and bind complete comparison reports."""
    needed = fine_calibration_columns(design, coarse_to_middle)
    if set(middle_to_fine) != set(needed):
        raise PopulationMatrixError(
            "finest comparison is required for each selected column"
        )
    chosen: dict[str, int] = {}
    for name in NUMERICAL_COLUMNS:
        coarse = coarse_to_middle[name]
        if coarse.get("column") != name:
            raise PopulationMatrixError("coarse comparison column identity changed")
        if name in needed:
            fine = middle_to_fine[name]
            if fine.get("column") != name:
                raise PopulationMatrixError("fine comparison column identity changed")
            if fine["counts"].get("unexplained_regular_status_flip", 0):
                continue
        if coarse["passes"] and _respects_inherited_step(design, name, 0):
            chosen[name] = 0
        elif middle_to_fine[name]["passes"] and _respects_inherited_step(
            design, name, 1
        ):
            chosen[name] = 1
    status = (
        "selected" if len(chosen) == len(NUMERICAL_COLUMNS) else "resolution_limited"
    )
    level = None
    finer = None
    if status == "selected":
        edge_samples = int(design["calibrated_edge_n_samples"])
        level = PopulationLevel(
            _GRIDS[chosen["planning"]],
            edge_samples,
            _TIMESTEPS[chosen["tracking"]],
            _TIMESTEPS[chosen["flow"]],
        ).to_dict()
        finer = PopulationLevel(
            _GRIDS[chosen["planning"] + 1],
            edge_samples,
            _TIMESTEPS[chosen["tracking"] + 1],
            _TIMESTEPS[chosen["flow"] + 1],
        ).to_dict()
    body = {
        "schema_version": "v4.7.population_numerical_choice.v1",
        "design_digest": population_digest(design),
        "status": status,
        "selected_ladder_indices": chosen,
        "production_level": level,
        "heldout_refinement_level": finer,
        "coarse_to_middle_digests": {
            name: population_digest(report) for name, report in coarse_to_middle.items()
        },
        "middle_to_fine_digests": {
            name: population_digest(report) for name, report in middle_to_fine.items()
        },
    }
    return {**body, "sha256": population_digest(body)}


def post_calibration_phases(
    design: Mapping[str, Any], choice: Mapping[str, Any]
) -> tuple[PopulationPhase, ...]:
    """Require a completed calibrated choice before scheduling fixed cohorts."""
    if (
        choice["status"] != "selected"
        or choice["design_digest"] != population_digest(design)
        or choice["sha256"]
        != population_digest(
            {key: value for key, value in choice.items() if key != "sha256"}
        )
    ):
        raise PopulationMatrixError("the population numerical gate has not passed")
    production_level = PopulationLevel(**choice["production_level"])
    finer_level = PopulationLevel(**choice["heldout_refinement_level"])
    return (
        *(
            PopulationPhase(
                cohort, cohort, "production_resolution", production_level, ALL_COLUMNS
            )
            for cohort in ("pilot", "production", "heldout")
        ),
        PopulationPhase(
            "heldout_refinement",
            "heldout_refinement",
            "heldout_next_finer",
            finer_level,
            NUMERICAL_COLUMNS,
        ),
    )
