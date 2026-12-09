"""Prospective V4.7 matrix identities and resource-bounded cohort accounting."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    CONFIRMATION_SOLVER_SEED,
    POPULATION_CPU_LIMIT_SECONDS,
    SOLVER_SEED,
)

CPU_BUDGET_SECONDS = POPULATION_CPU_LIMIT_SECONDS
ARTIFACT_BUDGET_BYTES = 8 * 1024**3
MAX_RAM_FRACTION = 0.50
_COHORT_PER_STRATUM = {
    "calibration": 2,
    "pilot": 4,
    "production": 32,
    "heldout": 8,
    "unused": 18,
}
_PRIMARY_TASK_IDS = tuple(
    f"{bank_id}_{index:03}"
    for bank_id in ("neutral", "application")
    for index in range(64)
)
_NONREFINED_COLUMNS = ("force",)


class PopulationMatrixError(ValueError):
    """The requested work is inconsistent with the frozen V4.7 matrix."""


@dataclass(frozen=True, slots=True)
class PopulationLevel:
    """Declared numerical resolutions for the three time/grid-sensitive columns."""

    planning_n: int
    edge_n_samples: int
    tracking_dt: float
    flow_dt: float

    def __post_init__(self) -> None:
        if self.planning_n < 2 or self.edge_n_samples < 2:
            raise PopulationMatrixError("planning resolution is invalid")
        for dt in (self.tracking_dt, self.flow_dt):
            if not math.isfinite(dt) or dt <= 0.0:
                raise PopulationMatrixError(
                    "population integration timesteps must be positive"
                )

    def to_dict(self) -> dict[str, float | int]:
        return {
            "planning_n": self.planning_n,
            "edge_n_samples": self.edge_n_samples,
            "tracking_dt": self.tracking_dt,
            "flow_dt": self.flow_dt,
        }


@dataclass(frozen=True, slots=True)
class PopulationAllocation:
    """Canonical cohorts with explicit ordered heldout refinement subset."""

    pairs_by_cohort: Mapping[str, tuple[str, ...]]
    stratum_of_pair: Mapping[str, int]
    heldout_refinement_pairs: tuple[str, ...]


def population_allocation(bank: Mapping[str, Any]) -> PopulationAllocation:
    """Reject missing, duplicated, swapped or mixed cohort membership."""
    pairs = [pair["pair_id"] for pair in bank["pairs"]]
    if len(pairs) != 256 or len(set(pairs)) != 256:
        raise PopulationMatrixError("all 256 unique geometric pair IDs are required")
    grouped: dict[str, list[str]] = {cohort: [] for cohort in _COHORT_PER_STRATUM}
    stratum_by_pair: dict[str, int] = {}
    refine: list[str] = []
    strata = bank["strata"]
    if [record["stratum"] for record in strata] != list(range(4)):
        raise PopulationMatrixError("expected the four ordered descriptor strata")
    for index, row in enumerate(strata):
        cohorts = row["allocation"]
        if set(cohorts) != set(_COHORT_PER_STRATUM):
            raise PopulationMatrixError("the expected cohorts or reserve are absent")
        members: set[str] = set()
        for tag, count in _COHORT_PER_STRATUM.items():
            ids = cohorts[tag]
            if len(ids) != count or len(set(ids)) != count:
                raise PopulationMatrixError(
                    f"stratum {index} has the wrong {tag} count"
                )
            if any(pair_id in stratum_by_pair for pair_id in ids):
                raise PopulationMatrixError("a pair is assigned more than once")
            for pair_id in ids:
                stratum_by_pair[pair_id] = index
            grouped[tag].extend(ids)
            members.update(ids)
        if members != set(row["sorted_descriptor_members"]):
            raise PopulationMatrixError(
                "cohorts do not partition their declared descriptor stratum"
            )
        refine.extend(cohorts["heldout"][:2])
    if set(stratum_by_pair) != set(pairs):
        raise PopulationMatrixError("cohorts do not cover the frozen geometry pool")
    return PopulationAllocation(
        {tag: tuple(ids) for tag, ids in grouped.items()},
        stratum_by_pair,
        tuple(refine),
    )


def frozen_population_task_ids(task_bank: Mapping[str, Any]) -> tuple[str, ...]:
    """Require both separately weighted 64-task banks in their frozen order."""
    actual = tuple(
        row["task_id"] for bank in task_bank["banks"] for row in bank["tasks"]
    )
    if actual != _PRIMARY_TASK_IDS:
        raise PopulationMatrixError(
            "missing, duplicated or reordered physical population tasks"
        )
    return actual


@dataclass(frozen=True, slots=True)
class PopulationCell:
    campaign_id: str
    cohort: str
    pair_id: str
    stratum: int
    task_id: str
    arm_id: str
    column_id: str
    policy_id: str
    seed: int
    resolution_id: str
    level: PopulationLevel

    def to_dict(self) -> dict[str, Any]:
        return {
            "campaign_id": self.campaign_id,
            "cohort": self.cohort,
            "pair_id": self.pair_id,
            "stratum": self.stratum,
            "task_id": self.task_id,
            "arm_id": self.arm_id,
            "column_id": self.column_id,
            "policy_id": self.policy_id,
            "seed": self.seed,
            "resolution_id": self.resolution_id,
            "level": self.level.to_dict(),
        }

    @property
    def cell_id(self) -> str:
        return hashlib.sha256(
            strict_json(self.to_dict(), indent=None).encode()
        ).hexdigest()


def iter_population_cells(
    allocation: PopulationAllocation,
    *,
    campaign_id: str,
    task_ids: Sequence[str],
    cohort: str,
    resolution_id: str,
    level: PopulationLevel,
    calibration_columns: Sequence[str] | None = None,
) -> Iterator[PopulationCell]:
    """Walk the deterministic arm/policy cells for a declared cohort and level."""
    if tuple(task_ids) != _PRIMARY_TASK_IDS or not campaign_id or not resolution_id:
        raise PopulationMatrixError(
            "a population matrix requires the full frozen task identities"
        )
    if cohort == "heldout_refinement":
        pairs = allocation.heldout_refinement_pairs
        required_columns = {"planning", "tracking", "flow"}
    elif cohort in ("calibration", "pilot", "production", "heldout"):
        pairs = allocation.pairs_by_cohort[cohort]
        required_columns = {"planning", "tracking", "force", "flow"}
    else:
        raise PopulationMatrixError("cohort cannot enter the population run matrix")
    if calibration_columns is not None:
        requested = set(calibration_columns)
        if (
            cohort != "calibration"
            or not requested
            or not requested.issubset(required_columns)
        ):
            raise PopulationMatrixError(
                "column subsets are reserved for calibration ladders"
            )
        required_columns = requested
    seed = (
        CONFIRMATION_SOLVER_SEED
        if cohort in ("heldout", "heldout_refinement")
        else SOLVER_SEED
    )
    for pair_id in pairs:
        for task_id in task_ids:
            for arm_id in FROZEN_MECHANISM_IDS:
                for column, policy in REQUIRED_POLICY_CELLS:
                    if column in required_columns:
                        yield PopulationCell(
                            campaign_id,
                            cohort,
                            pair_id,
                            allocation.stratum_of_pair[pair_id],
                            task_id,
                            arm_id,
                            column,
                            policy,
                            seed,
                            resolution_id,
                            level,
                        )


def project_population_budget(
    *,
    completed_cpu_seconds: float,
    completed_artifact_bytes: int,
    remaining_cells_by_column: Mapping[str, int],
    cpu_seconds_per_cell: Mapping[str, float],
    artifact_bytes_per_cell: Mapping[str, float],
    peak_work_unit_rss_bytes: int,
    available_ram_bytes: int,
    max_workers: int,
) -> dict[str, Any]:
    """Project resource bounds without shrinking, resampling or dropping a column."""
    columns = {"planning", "tracking", "force", "flow"}
    if any(
        set(values) != columns
        for values in (
            remaining_cells_by_column,
            cpu_seconds_per_cell,
            artifact_bytes_per_cell,
        )
    ):
        raise PopulationMatrixError(
            "budget projection must account for all four columns"
        )
    if (
        max_workers not in (1, 2)
        or not math.isfinite(completed_cpu_seconds)
        or completed_cpu_seconds < 0.0
        or min(completed_artifact_bytes, peak_work_unit_rss_bytes, available_ram_bytes)
        < 0
        or available_ram_bytes == 0
        or any(
            type(count) is not int or count < 0
            for count in remaining_cells_by_column.values()
        )
        or any(
            not math.isfinite(v) or v < 0
            for v in (*cpu_seconds_per_cell.values(), *artifact_bytes_per_cell.values())
        )
    ):
        raise PopulationMatrixError("invalid measured resource inputs")
    remaining_cpu = math.fsum(
        remaining_cells_by_column[name] * cpu_seconds_per_cell[name]
        for name in sorted(columns)
    )
    remaining_bytes = math.ceil(
        math.fsum(
            remaining_cells_by_column[name] * artifact_bytes_per_cell[name]
            for name in sorted(columns)
        )
    )
    total_cpu = completed_cpu_seconds + remaining_cpu
    total_bytes = completed_artifact_bytes + remaining_bytes
    rss = max_workers * peak_work_unit_rss_bytes
    limits = {
        "cpu_seconds": total_cpu <= CPU_BUDGET_SECONDS,
        "artifact_bytes": total_bytes <= ARTIFACT_BUDGET_BYTES,
        "peak_rss": rss <= MAX_RAM_FRACTION * available_ram_bytes,
    }
    return {
        "n_cells_remaining": sum(remaining_cells_by_column.values()),
        "projected_total_cpu_seconds": total_cpu,
        "projected_total_artifact_bytes": total_bytes,
        "projected_worker_rss_bytes": rss,
        "limits_satisfied": limits,
        "resource_projection_status": "within_envelope"
        if all(limits.values())
        else "exceeds_envelope",
    }
