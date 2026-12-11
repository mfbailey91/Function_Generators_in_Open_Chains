"""Level-specific resource bounds for an unchanged paired population design."""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from typing import Any, Literal

from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
)
from inequality_mechanisms.experiments.v4.integrated_motion import TRACKING_DURATION
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    ARTIFACT_BUDGET_BYTES,
    CPU_BUDGET_SECONDS,
    MAX_RAM_FRACTION,
    PopulationLevel,
    PopulationMatrixError,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    ALL_COLUMNS,
    PopulationPhase,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import HORIZON

SCHEMA = "v4.7.population_resource_projection.v2"
REPRESENTATION = "population_phase_v1_pair_zip_and_lossless_trajectory_blobs"


@dataclass(frozen=True, slots=True)
class ResourceWork:
    """Work with comparable numerical, input, and recording conditions."""

    column: str
    policy: str
    cohort: str
    numerical_inputs: tuple[tuple[str, int | float], ...]
    execution_digest: str
    representation: str = REPRESENTATION

    def to_dict(self) -> dict[str, Any]:
        return {**asdict(self), "numerical_inputs": dict(self.numerical_inputs)}


def resource_work(
    *,
    column: str,
    policy: str,
    cohort: str,
    level: PopulationLevel,
    execution_digest: str,
    representation: str = REPRESENTATION,
) -> ResourceWork:
    if (
        (column, policy) not in REQUIRED_POLICY_CELLS
        or not execution_digest
        or not cohort
        or not representation
    ):
        raise PopulationMatrixError("invalid resource work identity")
    parameters: dict[str, tuple[tuple[str, int | float], ...]] = {
        "planning": (
            ("grid_n", level.planning_n),
            ("edge_n_samples", level.edge_n_samples),
        ),
        "tracking": (("dt", level.tracking_dt), ("horizon", TRACKING_DURATION)),
        "flow": (("dt", level.flow_dt), ("horizon", HORIZON)),
        # The frozen static unit-direction calculation has no grid or integrator.
        "force": (),
    }
    return ResourceWork(
        column, policy, cohort, parameters[column], execution_digest, representation
    )


def _work_indicators(work: ResourceWork) -> dict[str, int]:
    inputs = dict(work.numerical_inputs)
    if work.column == "planning":
        return {"nominal_grid_vertices": int(inputs["grid_n"]) ** 2}
    if work.column in {"tracking", "flow"}:
        return {"nominal_time_steps": math.ceil(inputs["horizon"] / inputs["dt"])}
    return {}


_CPU_FIELDS = (
    "generation_cpu_seconds",
    "scientific_validation_cpu_seconds",
    "independent_replay_cpu_seconds",
    "shared_overhead_cpu_seconds",
)
_BYTE_FIELDS = ("retained_bytes", "temporary_bytes", "peak_rss_bytes")


def _nonnegative(value: float) -> bool:
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


@dataclass(frozen=True, slots=True)
class ResourceCosts:
    """Per-cell components; shared costs are conservatively allocated per cell."""

    generation_cpu_seconds: float
    scientific_validation_cpu_seconds: float
    independent_replay_cpu_seconds: float
    shared_overhead_cpu_seconds: float
    retained_bytes: int
    temporary_bytes: int
    peak_rss_bytes: int

    def __post_init__(self) -> None:
        if not all(
            _nonnegative(getattr(self, name)) for name in _CPU_FIELDS
        ) or not all(
            type(getattr(self, name)) is int and getattr(self, name) >= 0
            for name in _BYTE_FIELDS
        ):
            raise PopulationMatrixError("resource costs must be finite and nonnegative")

    @property
    def cpu_seconds(self) -> float:
        return math.fsum(getattr(self, name) for name in _CPU_FIELDS)


@dataclass(frozen=True, slots=True)
class ResourceObservation:
    """One completed sample or a censored lower bound, already charged to the ledger."""

    observation_id: str
    status: Literal["completed", "censored"]
    charged_cpu_seconds: float
    costs: ResourceCosts | None = None

    def __post_init__(self) -> None:
        if (
            not self.observation_id
            or not _nonnegative(self.charged_cpu_seconds)
            or self.status not in {"completed", "censored"}
            or (self.status == "completed") != (self.costs is not None)
            or (
                self.costs is not None
                and self.charged_cpu_seconds != self.costs.cpu_seconds
            )
        ):
            raise PopulationMatrixError("invalid resource observation")


@dataclass(frozen=True, slots=True)
class ResourceProfile:
    """Observed work plus a separately justified bound on comparable future work."""

    work: ResourceWork
    observations: tuple[ResourceObservation, ...]
    bound: ResourceCosts | None = None
    bound_evidence: str | None = None
    independent_censor_bound: str | None = None

    def __post_init__(self) -> None:
        if (
            len({item.observation_id for item in self.observations})
            != len(self.observations)
            or (self.bound is None) != (not self.bound_evidence)
            or (self.independent_censor_bound is not None and self.bound is None)
        ):
            raise PopulationMatrixError("invalid resource profile provenance")
        if self.bound is not None:
            for observation in self.observations:
                if observation.charged_cpu_seconds > self.bound.cpu_seconds or (
                    observation.costs is not None
                    and any(
                        getattr(observation.costs, field.name)
                        > getattr(self.bound, field.name)
                        for field in fields(ResourceCosts)
                    )
                ):
                    raise PopulationMatrixError(
                        "resource bound is below an observed cost"
                    )

    @property
    def gap(self) -> str | None:
        if (
            any(item.status == "censored" for item in self.observations)
            and not self.independent_censor_bound
        ):
            return "censored_work_has_no_independent_completion_bound"
        if self.bound is None:
            return "observations_without_justified_bound"
        if not self.observations:
            return "no_observations"
        return None


def project_population_work(
    phases: Sequence[PopulationPhase],
    *,
    execution_digest: str,
    profiles: Sequence[ResourceProfile],
    spent_cpu_seconds: float,
    retained_bytes: int,
    spent_peak_rss_bytes: int,
    available_ram_bytes: int,
    workers: int = 1,
) -> dict[str, Any]:
    """Project the exact stated workload, leaving unmatched profiles unresolved."""
    if (
        not _nonnegative(spent_cpu_seconds)
        or any(
            type(v) is not int or v < 0
            for v in (retained_bytes, spent_peak_rss_bytes, available_ram_bytes)
        )
        or available_ram_bytes == 0
        or type(workers) is not int
        or workers not in (1, 2)
    ):
        raise PopulationMatrixError("invalid resource ledger or worker configuration")
    by_work = {profile.work: profile for profile in profiles}
    all_observations = tuple(
        item for profile in profiles for item in profile.observations
    )
    if len(by_work) != len(profiles) or len(
        {item.observation_id for item in all_observations}
    ) != len(all_observations):
        raise PopulationMatrixError("duplicate resource profiles or observations")
    observed_cpu_seconds = math.fsum(
        item.charged_cpu_seconds for item in all_observations
    )
    if observed_cpu_seconds > spent_cpu_seconds:
        raise PopulationMatrixError(
            "profile observation CPU is missing from the spent ledger"
        )

    policy_count = Counter(column for column, _ in REQUIRED_POLICY_CELLS)
    components = {name: 0.0 for name in _CPU_FIELDS}
    counts = dict.fromkeys(ALL_COLUMNS, 0)
    future_retained_bytes = 0
    max_cell_temporary_bytes = 0
    max_cell_rss = 0
    workload: list[dict[str, Any]] = []
    requested_profiles: set[ResourceWork] = set()
    for phase in phases:
        by_column = phase.counts()
        for column, policy in REQUIRED_POLICY_CELLS:
            n_cells = by_column[column] // policy_count[column]
            if n_cells == 0:
                continue
            counts[column] += n_cells
            work = resource_work(
                column=column,
                policy=policy,
                cohort=phase.cohort,
                level=phase.level,
                execution_digest=execution_digest,
            )
            profile = by_work.get(work)
            requested_profiles.add(work)
            gap = "no_exact_profile" if profile is None else profile.gap
            bound = None if profile is None or gap is not None else profile.bound
            workload.append(
                {
                    "phase_id": phase.phase_id,
                    "resolution_id": phase.resolution_id,
                    "work": work.to_dict(),
                    "work_indicators": _work_indicators(work),
                    "n_cells": n_cells,
                    "profile_gap": gap,
                    "bound_evidence": profile.bound_evidence
                    if bound is not None and profile is not None
                    else None,
                    "per_cell_bound": asdict(bound) if bound is not None else None,
                }
            )
            if bound is None:
                continue
            for name in _CPU_FIELDS:
                components[name] += n_cells * getattr(bound, name)
            future_retained_bytes += n_cells * bound.retained_bytes
            max_cell_temporary_bytes = max(
                max_cell_temporary_bytes, bound.temporary_bytes
            )
            max_cell_rss = max(max_cell_rss, bound.peak_rss_bytes)

    qualified = all(row["profile_gap"] is None for row in workload)
    subtotal_cpu = math.fsum((spent_cpu_seconds, *components.values()))
    subtotal_retained = retained_bytes + future_retained_bytes
    subtotal_peak = subtotal_retained + workers * max_cell_temporary_bytes
    subtotal_rss = max(spent_peak_rss_bytes, workers * max_cell_rss)
    # Unknown work cannot salvage a budget that the accounted subtotal already exceeds.
    within_limits = {
        "cpu_seconds": subtotal_cpu < CPU_BUDGET_SECONDS,
        "artifact_bytes": subtotal_retained <= ARTIFACT_BUDGET_BYTES,
        "peak_artifact_bytes": subtotal_peak <= ARTIFACT_BUDGET_BYTES,
        "peak_rss": subtotal_rss <= MAX_RAM_FRACTION * available_ram_bytes,
    }
    if not all(within_limits.values()):
        status = "exceeds_envelope"
    else:
        status = "within_envelope" if qualified else "insufficient_profile"
    measured = [
        {
            **asdict(profile),
            "work": profile.work.to_dict(),
            "matches_future_work": profile.work in requested_profiles,
        }
        for profile in profiles
    ]
    return {
        "schema_version": SCHEMA,
        "resource_projection_status": status,
        "profile_method": "exact_work_identity_with_explicit_component_bounds",
        "n_cells_remaining": sum(counts.values()),
        "remaining_cells_by_column": counts,
        "workload": workload,
        "measured_profiles": measured,
        "workers": workers,
        "spent_cpu_seconds": spent_cpu_seconds,
        "observation_cpu_already_in_spent_ledger": observed_cpu_seconds,
        "retained_bytes": retained_bytes,
        "already_observed_peak_rss_bytes": spent_peak_rss_bytes,
        "qualified_future_cpu_components": components,
        "qualified_future_retained_bytes": future_retained_bytes,
        "qualified_future_concurrent_temporary_bytes": workers
        * max_cell_temporary_bytes,
        "projected_total_cpu_seconds": subtotal_cpu if qualified else None,
        "projected_total_artifact_bytes": subtotal_retained if qualified else None,
        "projected_peak_artifact_bytes": subtotal_peak if qualified else None,
        "projected_worker_rss_bytes": subtotal_rss if qualified else None,
        "limits_satisfied": {
            name: value if qualified or not value else None
            for name, value in within_limits.items()
        },
        "reuse_assumption": "Shared work and retention are allotted in each bound",
    }
