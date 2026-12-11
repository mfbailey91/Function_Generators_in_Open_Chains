"""Resolved retained-start matrix and V4-406/407 tracking execution."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import (
    V4_4ArtifactError,
    strict_json,
)
from inequality_mechanisms.experiments.span_cases import (
    generate_span_cases,
    realize_mounted_span_case,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench import (
    ConsumedSourceRow,
    assert_v4_2b_source_lock,
    evaluate_restored_row,
    iter_retained_atlas_rows,
    pair_physical_samples,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import (
    arms_for_realized,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_config import (
    load_velocity_tracking_experiment,
    tracking_experiment_digest,
    tracking_policies,
)
from inequality_mechanisms.experiments.v4.velocity_tracking_tasks import (
    load_effective_tracking_contract,
)
from inequality_mechanisms.metrics.velocity import (
    NEAR_SINGULAR_CONDITION,
    velocity_capability_from_snapshot,
)
from inequality_mechanisms.tracking.cartesian import (
    OperatingBranchTrackingPlant,
    TrackingPlant,
    TrackingPolicy,
    TrackingResult,
    TrackingRunSpec,
    run_cartesian_tracking,
)
from inequality_mechanisms.transmission_geometry.differential import RankReport
from inequality_mechanisms.transmission_geometry.snapshot import (
    KinematicGeometrySnapshot,
)

TRACKING_SELECTION_SCHEMA = "v4.4.velocity.tracking.selection.v1"
TRACKING_START_SCHEMA = "v4.4.velocity.tracking.start.v1"


@dataclass(frozen=True, slots=True)
class TrackingStartArm:
    """Retained arm-specific start with its initial capability scale."""

    mechanism_id: str
    source: ConsumedSourceRow
    isotropic_speed: float

    @property
    def snapshot(self) -> KinematicGeometrySnapshot:
        snapshot = self.source.row.snapshot
        if snapshot is None:
            raise V4_4ArtifactError("tracking start is missing its retained snapshot")
        return snapshot


@dataclass(frozen=True, slots=True)
class TrackingStart:
    """One exact retained physical triplet selected before outcomes."""

    case_id: str
    q_sample_id: str
    grid_index: tuple[int, int]
    arms: Mapping[str, TrackingStartArm]

    @property
    def start_identity(self) -> dict[str, Any]:
        return {
            "case_id": self.case_id,
            "q_sample_id": self.q_sample_id,
            "grid_index": list(self.grid_index),
        }

    @property
    def isotropic_speeds(self) -> dict[str, float]:
        return {
            mechanism_id: float(arm.isotropic_speed)
            for mechanism_id, arm in self.arms.items()
        }

    @property
    def shared_x(self) -> tuple[float, float]:
        values = [tuple(arm.snapshot.x) for arm in self.arms.values()]
        reference = np.asarray(values[0], dtype=np.float64)
        if any(
            not np.allclose(reference, value, atol=1e-9, rtol=0.0)
            for value in values[1:]
        ):
            raise V4_4ArtifactError("tracking start arms do not share mounted X")
        return (float(reference[0]), float(reference[1]))

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": TRACKING_START_SCHEMA,
            **self.start_identity,
            "shared_x": list(self.shared_x),
            "arms": {
                mechanism_id: {
                    "source_relpath": arm.source.identity.source_relpath,
                    "source_revision": arm.source.identity.source_revision,
                    "config_digest": arm.source.identity.config_digest,
                    "u": list(arm.snapshot.u),
                    "q": list(arm.snapshot.q),
                    "x": list(arm.snapshot.x),
                    "isotropic_speed": arm.isotropic_speed,
                    "rank_u_to_x": arm.snapshot.rank_u_to_x.to_dict(),
                }
                for mechanism_id, arm in self.arms.items()
            },
        }


def _selected_consumed(
    case_ids: Sequence[str], grid_indices: Sequence[tuple[int, int]]
) -> list[ConsumedSourceRow]:
    wanted = set(grid_indices)
    selected: list[ConsumedSourceRow] = []
    for case_id in case_ids:
        for identity, row in iter_retained_atlas_rows(case_id):
            if identity.grid_index not in wanted:
                continue
            selected.append(evaluate_restored_row(identity, row, evaluate_wrench=False))
    return selected


def load_tracking_starts(
    case_ids: Sequence[str],
    grid_indices: Sequence[tuple[int, int]],
    *,
    verify_source: bool = True,
) -> tuple[TrackingStart, ...]:
    """Resolve exact retained triplets without nearest-cell matching."""
    if verify_source:
        assert_v4_2b_source_lock()
    if not case_ids or not grid_indices:
        raise V4_4ArtifactError("tracking start selection must be nonempty")
    consumed = _selected_consumed(case_ids, grid_indices)
    pairs = pair_physical_samples(consumed)
    expected = len(case_ids) * len(grid_indices)
    if len(pairs) != expected:
        raise V4_4ArtifactError(
            f"tracking selection expected {expected} triplets, got {len(pairs)}"
        )
    case_order = {case_id: index for index, case_id in enumerate(case_ids)}
    grid_order = {grid: index for index, grid in enumerate(grid_indices)}
    pairs.sort(key=lambda pair: (case_order[pair.case_id], grid_order[pair.grid_index]))
    starts: list[TrackingStart] = []
    for pair in pairs:
        if pair.grid_index not in grid_order:
            raise V4_4ArtifactError("tracking source grid identity changed")
        arms: dict[str, TrackingStartArm] = {}
        for mechanism_id, item in pair.arms.items():
            snapshot = item.row.snapshot
            if snapshot is None or item.source_failure_code is not None:
                raise V4_4ArtifactError("retained tracking start has a source failure")
            capability = velocity_capability_from_snapshot(snapshot)
            arms[mechanism_id] = TrackingStartArm(
                mechanism_id=mechanism_id,
                source=item,
                isotropic_speed=float(capability.isotropic_speed),
            )
        start = TrackingStart(
            case_id=pair.case_id,
            q_sample_id=pair.q_sample_id,
            grid_index=pair.grid_index,
            arms=arms,
        )
        start.shared_x
        starts.append(start)
    return tuple(starts)


def tracking_selection_record(
    config: Mapping[str, Any],
    *,
    scope: str,
    starts: Sequence[TrackingStart],
) -> dict[str, Any]:
    """Retain the pre-outcome starts, axes, and exact denominators."""
    if scope not in ("smoke", "study"):
        raise ValueError("tracking scope must be smoke or study")
    common = config["common"]
    scoped = config[scope]
    record: dict[str, Any] = {
        "schema_version": TRACKING_SELECTION_SCHEMA,
        "scope": scope,
        "config_digest": tracking_experiment_digest(config),
        "case_ids": list(scoped["case_ids"]),
        "grid_indices": [list(grid) for grid in scoped["grid_indices"]],
        "mechanisms": list(common["mechanisms"]),
        "modes": list(common["modes"]),
        "paths": list(common["paths"]),
        "base_dt": common["base_dt"],
        "duration": common["duration"],
        "kp": common["kp"],
        "starts": [start.to_dict() for start in starts],
        "expected_base_runs": int(scoped["expected_base_runs"]),
        "selection_statement": config["selection_statement"],
    }
    all_policies = tracking_policies(config)
    if scope == "smoke":
        wanted = set(scoped["policy_ids"])
        record["policies"] = [
            policy.to_dict() for policy in all_policies if policy.policy_id in wanted
        ]
    else:
        record["policies"] = [policy.to_dict() for policy in all_policies]
        record["refinement"] = dict(scoped["refinement"])
    record["selection_digest"] = hashlib.sha256(
        strict_json(record, indent=None).encode()
    ).hexdigest()
    return record


def _resolved_arms(case_ids: Sequence[str]) -> dict[str, Mapping[str, Any]]:
    registry = load_frozen_v3_6d_registry()
    cases = {case.case_id: case for case in generate_span_cases()}
    result: dict[str, Mapping[str, Any]] = {}
    for case_id in case_ids:
        if case_id not in cases:
            raise V4_4ArtifactError(f"unknown realized tracking case {case_id}")
        realized = realize_mounted_span_case(cases[case_id], registry)
        result[case_id] = arms_for_realized(realized, L1=1.0, L2=1.0)
    return result


def _policy_selection(
    config: Mapping[str, Any], *, scope: str
) -> tuple[TrackingPolicy, ...]:
    policies = tracking_policies(config)
    if scope == "study":
        return policies
    wanted = set(config["smoke"]["policy_ids"])
    return tuple(policy for policy in policies if policy.policy_id in wanted)


def _run_id(
    start: TrackingStart,
    *,
    mechanism_id: str,
    mode: str,
    path_id: str,
    policy: TrackingPolicy,
    dt: float,
) -> str:
    text = "|".join(
        (
            start.case_id,
            start.q_sample_id,
            mechanism_id,
            mode,
            path_id,
            policy.policy_id,
            f"{dt:.12g}",
        )
    )
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def iter_tracking_run_specs(
    config: Mapping[str, Any],
    *,
    scope: str,
    starts: Sequence[TrackingStart],
) -> Iterator[tuple[TrackingStart, TrackingRunSpec]]:
    """Yield the frozen base matrix followed by declared study refinements."""
    if scope not in ("smoke", "study"):
        raise ValueError("tracking scope must be smoke or study")
    common = config["common"]
    policies = _policy_selection(config, scope=scope)
    for start in starts:
        for mechanism_id in common["mechanisms"]:
            arm = start.arms[mechanism_id]
            for mode in common["modes"]:
                for path_id in common["paths"]:
                    for policy in policies:
                        dt = float(common["base_dt"])
                        yield (
                            start,
                            TrackingRunSpec(
                                run_id=_run_id(
                                    start,
                                    mechanism_id=mechanism_id,
                                    mode=mode,
                                    path_id=path_id,
                                    policy=policy,
                                    dt=dt,
                                ),
                                mechanism_id=mechanism_id,
                                mode=mode,
                                path_id=path_id,
                                start_identity=start.start_identity,
                                start_u=tuple(float(v) for v in arm.snapshot.u),  # type: ignore[arg-type]
                                start_x=start.shared_x,
                                isotropic_speeds=start.isotropic_speeds,
                                policy=policy,
                                dt=dt,
                                duration=float(common["duration"]),
                                kp=float(common["kp"]),
                            ),
                        )
    if scope != "study":
        return
    refinement = config["study"]["refinement"]
    refinement_grids = {tuple(grid) for grid in refinement["grid_indices"]}
    for start in starts:
        if start.grid_index not in refinement_grids:
            continue
        for mechanism_id in common["mechanisms"]:
            arm = start.arms[mechanism_id]
            for mode in refinement["modes"]:
                for path_id in refinement["paths"]:
                    for policy in policies:
                        for raw_dt in common["refinement_dt"]:
                            dt = float(raw_dt)
                            yield (
                                start,
                                TrackingRunSpec(
                                    run_id=_run_id(
                                        start,
                                        mechanism_id=mechanism_id,
                                        mode=mode,
                                        path_id=path_id,
                                        policy=policy,
                                        dt=dt,
                                    ),
                                    mechanism_id=mechanism_id,
                                    mode=mode,
                                    path_id=path_id,
                                    start_identity=start.start_identity,
                                    start_u=tuple(float(v) for v in arm.snapshot.u),  # type: ignore[arg-type]
                                    start_x=start.shared_x,
                                    isotropic_speeds=start.isotropic_speeds,
                                    policy=policy,
                                    dt=dt,
                                    duration=float(common["duration"]),
                                    kp=float(common["kp"]),
                                ),
                            )


def _assert_live_start_matches(
    plant: TrackingPlant,
    retained: TrackingStartArm,
) -> None:
    live = plant.snapshot_at(retained.snapshot.u)
    for name, left, right in (
        ("Q", live.q, retained.snapshot.q),
        ("X", live.x, retained.snapshot.x),
        ("J_g", live.j_u_to_q, retained.snapshot.j_u_to_q),
        ("J_f", live.j_q_to_x, retained.snapshot.j_q_to_x),
        ("J_xu", live.j_u_to_x, retained.snapshot.j_u_to_x),
    ):
        if not np.allclose(left, right, atol=1e-9, rtol=1e-12):
            raise V4_4ArtifactError(
                f"live tracking start {name} disagrees with retained source"
            )
    for name, source_rank, live_rank in (
        ("U-to-Q", retained.snapshot.rank_u_to_q, live.rank_u_to_q),
        ("Q-to-X", retained.snapshot.rank_q_to_x, live.rank_q_to_x),
        ("U-to-X", retained.snapshot.rank_u_to_x, live.rank_u_to_x),
    ):
        _assert_rank_replay_matches(source_rank, live_rank, name=name)

    retained_policy = retained.snapshot.provenance.get("rank_tolerance_policy")
    live_policy = live.provenance.get("rank_tolerance_policy")
    if (
        not isinstance(retained_policy, Mapping)
        or not isinstance(live_policy, Mapping)
        or dict(retained_policy) != dict(live_policy)
    ):
        raise V4_4ArtifactError("live tracking start rank-tolerance policy changed")
    if _rank_status(retained.snapshot.rank_u_to_x) != _rank_status(live.rank_u_to_x):
        raise V4_4ArtifactError(
            "live tracking start inherited physical rank status changed"
        )


def _rank_status(report: RankReport) -> str:
    """Return the consumed physical rank class without comparing diagnostics."""
    if report.rank == 0:
        return "bounded_zero_rank"
    if report.rank < report.required_full_rank:
        return "bounded_rank_deficient"
    if (
        report.condition_number is not None
        and report.condition_number >= NEAR_SINGULAR_CONDITION
    ):
        return "near_singular"
    return "regular"


def _assert_rank_replay_matches(
    retained: RankReport,
    live: RankReport,
    *,
    name: str,
) -> None:
    """Require the inherited rank decision while tolerating SVD diagnostics.

    Re-evaluating the same finite matrix can change last-bit singular values
    and amplify that drift in ill-conditioned condition numbers. Those
    diagnostics do not select the inherited rank. The structural rank decision,
    cutoff policy, and tightly replayed numerical cutoff remain scientific inputs.
    """
    retained_decision = (
        retained.shape,
        retained.rank,
        retained.required_full_rank,
        retained.full_rank,
    )
    live_decision = (
        live.shape,
        live.rank,
        live.required_full_rank,
        live.full_rank,
    )
    if retained_decision != live_decision:
        raise V4_4ArtifactError(
            f"live tracking start inherited {name} rank decision changed"
        )
    if not math.isclose(
        retained.tolerance,
        live.tolerance,
        rel_tol=1e-12,
        abs_tol=0.0,
    ):
        raise V4_4ArtifactError(
            f"live tracking start inherited {name} rank tolerance changed"
        )


def run_tracking_scope(
    *,
    scope: str,
    config_path: Path | None = None,
    case_ids: Sequence[str] | None = None,
    mechanism_ids: Sequence[str] | None = None,
    limit: int | None = None,
) -> Iterator[TrackingResult]:
    """Execute a deterministic scope in matrix order, optionally for diagnostics."""
    config = load_velocity_tracking_experiment(config_path)
    selected = config[scope]
    declared_cases = tuple(str(case_id) for case_id in selected["case_ids"])
    used_cases = declared_cases if case_ids is None else tuple(case_ids)
    if not used_cases or not set(used_cases).issubset(declared_cases):
        raise ValueError("tracking case filter must be a nonempty declared subset")
    if len(used_cases) != len(set(used_cases)):
        raise ValueError("tracking case filter contains duplicates")
    declared_mechanisms = tuple(str(item) for item in config["common"]["mechanisms"])
    used_mechanisms = (
        declared_mechanisms if mechanism_ids is None else tuple(mechanism_ids)
    )
    if not used_mechanisms or not set(used_mechanisms).issubset(declared_mechanisms):
        raise ValueError("tracking mechanism filter must be a declared subset")
    if len(used_mechanisms) != len(set(used_mechanisms)):
        raise ValueError("tracking mechanism filter contains duplicates")
    used_mechanism_set = set(used_mechanisms)
    grids = tuple((int(grid[0]), int(grid[1])) for grid in selected["grid_indices"])
    starts = load_tracking_starts(used_cases, grids)
    arms_by_case = _resolved_arms(used_cases)
    effective = load_effective_tracking_contract()
    seen_starts: set[tuple[str, str, str]] = set()
    yielded = 0
    for start, spec in iter_tracking_run_specs(config, scope=scope, starts=starts):
        if spec.mechanism_id not in used_mechanism_set:
            continue
        arm = arms_by_case[start.case_id][spec.mechanism_id]
        plant = OperatingBranchTrackingPlant(arm.robot)
        retained = start.arms[spec.mechanism_id]
        start_key = (start.case_id, start.q_sample_id, spec.mechanism_id)
        if start_key not in seen_starts:
            _assert_live_start_matches(plant, retained)
            seen_starts.add(start_key)
        yield run_cartesian_tracking(plant, spec, effective)
        yielded += 1
        if limit is not None and yielded >= limit:
            return


__all__ = [
    "TRACKING_SELECTION_SCHEMA",
    "TRACKING_START_SCHEMA",
    "TrackingStart",
    "TrackingStartArm",
    "iter_tracking_run_specs",
    "load_tracking_starts",
    "run_tracking_scope",
    "tracking_selection_record",
]
