"""Level-specific resource bounds for an unchanged paired population design."""

from __future__ import annotations

import math
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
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
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.experiments.v4.potential_flow_contract import HORIZON

SCHEMA = "v4.8.population_resource_projection.v3"
PROFILE_INPUT_SCHEMA = "v4.8.population_resource_profiles.v1"
_OBSERVATION_ONLY_SCHEMA = "v4.7.population_resource_projection.v2"
REPRESENTATION = "population_phase_v1_pair_zip_and_lossless_trajectory_blobs"
_WORK_INPUTS = {
    "planning": ("grid_n", "edge_n_samples"),
    "tracking": ("dt", "horizon"),
    "flow": ("dt", "horizon"),
    "force": (),
}
_SHARED_PLANNING_INPUTS = ("shared_planning_grid_n", "shared_planning_edge_n_samples")


@dataclass(frozen=True, slots=True)
class ResourceWork:
    """Work with comparable numerical, input, and recording conditions."""

    column: str
    policy: str
    cohort: str
    numerical_inputs: tuple[tuple[str, int | float], ...]
    execution_digest: str
    representation: str = REPRESENTATION
    phase_columns: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        record = {**asdict(self), "numerical_inputs": dict(self.numerical_inputs)}
        if not self.phase_columns:
            record.pop("phase_columns")
        return record


def resource_work(
    *,
    column: str,
    policy: str,
    cohort: str,
    level: PopulationLevel,
    execution_digest: str,
    representation: str = REPRESENTATION,
    phase_columns: tuple[str, ...] = (),
) -> ResourceWork:
    if (
        (column, policy) not in REQUIRED_POLICY_CELLS
        or not execution_digest
        or not cohort
        or not representation
    ):
        raise PopulationMatrixError("invalid resource work identity")
    parameters: dict[str, tuple[int | float, ...]] = {
        "planning": (level.planning_n, level.edge_n_samples),
        "tracking": (level.tracking_dt, TRACKING_DURATION),
        "flow": (level.flow_dt, HORIZON),
        "force": (),
    }
    # In mixed phases the first cell can pay planning lattice construction.
    inputs = tuple(zip(_WORK_INPUTS[column], parameters[column], strict=True))
    if column != "planning" and "planning" in phase_columns:
        inputs += tuple(
            zip(
                _SHARED_PLANNING_INPUTS,
                (level.planning_n, level.edge_n_samples),
                strict=True,
            )
        )
    return ResourceWork(
        column,
        policy,
        cohort,
        inputs,
        execution_digest,
        representation,
        phase_columns,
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
    return type(value) in (float, int) and 0 <= value <= sys.float_info.max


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
    execution_identity: Mapping[str, Any] | None = None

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


def _profile_object(
    value: Any,
    required: set[str],
    label: str,
    *,
    optional: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or not required <= value.keys() <= required | optional
    ):
        raise PopulationMatrixError(f"invalid resource profile {label} fields")
    return value


def _profile_costs(value: Any) -> ResourceCosts | None:
    if value is None:
        return None
    record = _profile_object(
        value, {field.name for field in fields(ResourceCosts)}, "cost"
    )
    result = ResourceCosts(**record)
    try:
        result.cpu_seconds
    except OverflowError as exc:
        raise PopulationMatrixError(
            "resource profile total CPU cost is not finite"
        ) from exc
    return result


def _profile_work(value: Any) -> ResourceWork:
    record = _profile_object(
        value, {field.name for field in fields(ResourceWork)}, "work"
    )
    column, policy, cohort = record["column"], record["policy"], record["cohort"]
    if (
        not all(
            isinstance(item, str) and item.strip() for item in (column, policy, cohort)
        )
        or (column, policy) not in REQUIRED_POLICY_CELLS
        or record["representation"] != REPRESENTATION
    ):
        raise PopulationMatrixError("invalid resource profile work identity")
    phase_columns = record["phase_columns"]
    if (
        not isinstance(phase_columns, list)
        or column not in phase_columns
        or phase_columns != [name for name in ALL_COLUMNS if name in phase_columns]
    ):
        raise PopulationMatrixError("invalid resource profile phase columns")
    inputs = _WORK_INPUTS[column]
    if column != "planning" and "planning" in phase_columns:
        inputs += _SHARED_PLANNING_INPUTS
    values = _profile_object(record["numerical_inputs"], set(inputs), "numerical input")
    if not all(
        _nonnegative(value)
        and (
            value > 0
            if name in ("dt", "horizon")
            else type(value) is int and value >= 2
        )
        for name, value in values.items()
    ):
        raise PopulationMatrixError("invalid resource profile numerical input")
    return ResourceWork(
        column,
        policy,
        cohort,
        tuple((name, values[name]) for name in inputs),
        record["execution_digest"],
        REPRESENTATION,
        tuple(phase_columns),
    )


def _profile_observation(value: Any) -> ResourceObservation:
    record = _profile_object(
        value,
        {"observation_id", "status", "charged_cpu_seconds"},
        "observation",
        optional=frozenset({"costs"}),
    )
    observation_id = record["observation_id"]
    status = record["status"]
    if (
        not isinstance(observation_id, str)
        or not observation_id.strip()
        or status not in ("completed", "censored")
    ):
        raise PopulationMatrixError("invalid resource profile observation identity")
    return ResourceObservation(
        observation_id,
        status,
        record["charged_cpu_seconds"],
        _profile_costs(record.get("costs")),
    )


def parse_resource_profiles(payload: Mapping[str, Any]) -> tuple[ResourceProfile, ...]:
    """Parse proposed bounds without granting admission to any scientific phase."""
    envelope = _profile_object(payload, {"schema_version", "profiles"}, "document")
    rows = envelope["profiles"]
    if (
        envelope["schema_version"] != PROFILE_INPUT_SCHEMA
        or not isinstance(rows, list)
        or not rows
    ):
        raise PopulationMatrixError(
            "expected a versioned, nonempty resource profile list"
        )
    profiles = []
    for value in rows:
        row = _profile_object(
            value,
            {"work", "observations", "execution_identity"},
            "entry",
            optional=frozenset({"bound", "bound_evidence", "independent_censor_bound"}),
        )
        work = _profile_work(row["work"])
        identity = row["execution_identity"]
        workers = identity.get("workers") if isinstance(identity, dict) else None
        if (
            type(workers) is not int
            or workers not in (1, 2)
            or execution_identity_issues(
                identity, workers=workers, require_storage=True
            )
            or population_digest(identity) != work.execution_digest
        ):
            raise PopulationMatrixError(
                "invalid or mismatched resource profile execution identity"
            )
        observations = row["observations"]
        evidence = row.get("bound_evidence")
        censor_evidence = row.get("independent_censor_bound")
        if not isinstance(observations, list) or any(
            item is not None and (not isinstance(item, str) or not item.strip())
            for item in (evidence, censor_evidence)
        ):
            raise PopulationMatrixError(
                "invalid resource profile observations or provenance"
            )
        profiles.append(
            ResourceProfile(
                work,
                tuple(_profile_observation(item) for item in observations),
                bound=_profile_costs(row.get("bound")),
                bound_evidence=evidence,
                independent_censor_bound=censor_evidence,
                execution_identity=identity,
            )
        )
    observation_ids = [
        observation.observation_id
        for profile in profiles
        for observation in profile.observations
    ]
    if len({profile.work for profile in profiles}) != len(profiles) or len(
        set(observation_ids)
    ) != len(observation_ids):
        raise PopulationMatrixError("duplicate resource profiles or observations")
    return tuple(profiles)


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
    execution_identity: Mapping[str, Any] | None = None,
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

    # Historical diagnostic readbacks have no prospective bounds and must continue
    # reproducing their v2 record without guessed fields.
    legacy_readback = execution_identity is None and all(
        profile.execution_identity is None and profile.bound is None
        for profile in profiles
    )
    has_prospective_bound = any(profile.bound is not None for profile in profiles)
    future_issues = execution_identity_issues(
        execution_identity, workers=workers, require_storage=has_prospective_bound
    )
    if (
        execution_identity is not None
        and population_digest(execution_identity) != execution_digest
    ):
        future_issues.append("execution_digest_mismatch")
    profile_issues = {}
    for measured_profile in profiles:
        observed = measured_profile.execution_identity
        issues = execution_identity_issues(
            observed,
            workers=workers,
            require_storage=measured_profile.bound is not None,
        )
        if (
            observed is not None
            and population_digest(observed) != measured_profile.work.execution_digest
        ):
            issues.append("observation_execution_digest_mismatch")
        profile_issues[measured_profile.work] = issues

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
                phase_columns=() if legacy_readback else phase.columns,
            )
            profile = by_work.get(work)
            requested_profiles.add(work)
            gap = "no_exact_profile" if profile is None else profile.gap
            if not legacy_readback:
                if future_issues:
                    gap = "unverified_future_execution_identity"
                elif profile is not None and profile_issues[work]:
                    gap = "unverified_profile_execution_identity"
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
    measured = []
    for profile in profiles:
        record = asdict(profile)
        if legacy_readback:
            record.pop("execution_identity")
        else:
            record["execution_identity_issues"] = profile_issues[profile.work]
        record.update(
            work=profile.work.to_dict(),
            matches_future_work=profile.work in requested_profiles
            and (
                legacy_readback
                or (not future_issues and not profile_issues[profile.work])
            ),
        )
        measured.append(record)
    return {
        "schema_version": _OBSERVATION_ONLY_SCHEMA if legacy_readback else SCHEMA,
        **(
            {}
            if legacy_readback
            else {
                "bound_scope": "machine_specific",
                "execution_identity": execution_identity,
                "execution_identity_issues": future_issues,
            }
        ),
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
