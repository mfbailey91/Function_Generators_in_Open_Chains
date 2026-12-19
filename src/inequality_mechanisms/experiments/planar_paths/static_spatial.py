"""Sample the mounted 2R force atlas under distinct physical measures."""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.experiments.planar_paths.protocol import (
    FULL_DOMAIN_ID,
    HISTORICAL_DOMAIN_ID,
    PlanarProtocol,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R
from inequality_mechanisms.mechanisms.fourbar import IndependentFourBars, PlanarFourBar
from inequality_mechanisms.mechanisms.gearbox import (
    EquivalentGearbox,
    FixedRatioGearbox,
)
from inequality_mechanisms.mechanisms.operating_branch import OperatingBranch
from inequality_mechanisms.mechanisms.output_mounting import MountedOutputMechanism
from inequality_mechanisms.metrics.static_wrench import NEAR_SINGULAR_CONDITION
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS
from inequality_mechanisms.transmission_geometry import DEFAULT_RANK_TOLERANCE_FACTOR

FloatArray = NDArray[np.float64]
RawSpatialArrays = Mapping[str, NDArray[Any]]
SpatialEmitter = Callable[[str, RawSpatialArrays], None]
_REGULAR, _NEAR_SINGULAR, _RANK_DEFICIENT, _SOURCE_FAILURE = range(4)
_STATUS_IDS = ("regular", "near_singular", "rank_deficient_ideal", "source_failure")


def _centers(lower: float, upper: float, n: int) -> FloatArray:
    return lower + ((np.arange(n, dtype=np.float64) + 0.5) / n) * (upper - lower)


def _midpoints(domain: CommonQDomain, n: int) -> FloatArray:
    axes = tuple(
        _centers(lo, hi, n) for lo, hi in zip(domain.lower, domain.upper, strict=True)
    )
    return np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 2)


def _cartesian_sheets(
    fk: Planar2R, x: FloatArray
) -> tuple[FloatArray, NDArray[np.int8]]:
    """Batch the two analytic 2R IK families once on the common Cartesian grid."""
    sq_radius = np.sum(x * x, axis=1)
    cos_q2 = (sq_radius - fk.L1**2 - fk.L2**2) / (2 * fk.L1 * fk.L2)
    reachable = (cos_q2 >= -1) & (cos_q2 <= 1)
    q2 = np.arccos(np.clip(cos_q2, -1, 1))
    signed_q2 = np.column_stack((q2, -q2))
    q1 = np.arctan2(x[:, 1], x[:, 0])[:, None] - np.arctan2(
        fk.L2 * np.sin(signed_q2), fk.L1 + fk.L2 * np.cos(signed_q2)
    )
    # Mounted 2R domains on this protocol lie within the principal joint chart.
    q1 = (q1 + np.pi) % (2 * np.pi) - np.pi
    q = np.stack((q1, signed_q2), axis=-1)
    sheets = np.tile(np.array([1, -1], dtype=np.int8), (len(x), 1))
    coincident = (q2 == 0) | (q2 == np.pi)
    sheets[coincident, 0] = 0
    q[coincident, 1] = np.nan
    # At the folded equal-link origin a continuum of elbows exists. It has
    # no unique two-sheet representation, and no frozen grid samples it.
    q[~reachable | ((sq_radius == 0) & (fk.L1 == fk.L2))] = np.nan
    return q, sheets


def _axis_lift(
    bar: PlanarFourBar,
    q_native: FloatArray,
    lower: float,
    upper: float,
    residual_tol: float,
) -> tuple[FloatArray, FloatArray, NDArray[np.bool_]]:
    """Vectorized Freudenstein lift with original assembly and interval checks."""
    k1, k2, k3 = bar.freudenstein_K
    aq = np.sin(q_native)
    bq = k2 + np.cos(q_native)
    cq = k1 * np.cos(q_native) + k3
    radial = np.hypot(aq, bq)
    phase = np.arctan2(aq, bq)
    with np.errstate(divide="ignore", invalid="ignore"):
        alpha = np.arccos(np.clip(cq / radial, -1.0, 1.0))
    u = phase[:, None] + alpha[:, None] * np.array([1.0, -1.0])
    # Place each algebraic crank candidate on the same chart as its certificate.
    mid = (lower + upper) / 2
    u += 2 * np.pi * np.rint((mid - u) / (2 * np.pi))
    au = -np.sin(u)
    bu = k1 - np.cos(u)
    cu = k2 * np.cos(u) - k3
    ru = np.hypot(au, bu)
    with np.errstate(divide="ignore", invalid="ignore"):
        follower = np.arctan2(au, bu) + bar.branch * np.arccos(
            np.clip(cu / ru, -1.0, 1.0)
        )
    residual = (follower - q_native[:, None] + np.pi) % (2 * np.pi) - np.pi
    denominator = k1 * np.sin(follower) + np.sin(u - follower)
    numerator = k2 * np.sin(u) + np.sin(u - follower)
    valid = (
        (np.abs(cq) <= radial)[:, None]
        & (np.abs(cu) <= ru)
        & (np.abs(residual) <= residual_tol)
        & (u >= lower)
        & (u <= upper)
        & (np.abs(denominator) > 1e-10)
    )
    selected = np.argmax(valid, axis=1)
    rows = np.arange(len(u))
    with np.errstate(divide="ignore", invalid="ignore"):
        gain = numerator[rows, selected] / denominator[rows, selected]
    return u[rows, selected], gain, valid.sum(axis=1) == 1


def _gains(branch: OperatingBranch, q: FloatArray) -> FloatArray:
    mechanism = branch.mechanism
    if isinstance(mechanism, (EquivalentGearbox, FixedRatioGearbox)):
        return np.broadcast_to(np.asarray(mechanism.ratios), q.shape)
    if not (
        isinstance(mechanism, MountedOutputMechanism)
        and isinstance(mechanism.native, IndependentFourBars)
    ):
        raise ValueError("unregistered spatial transmission")
    gains = np.empty_like(q)
    resolved = np.ones(len(q), dtype=np.bool_)
    certificate = branch.certificate
    q_native = q + mechanism.q_offset_rad
    for axis, bar in enumerate(mechanism.native.bars):
        _, gains[:, axis], good = _axis_lift(
            bar,
            q_native[:, axis],
            certificate.input_lower[axis],
            certificate.input_upper[axis],
            branch.residual_tol,
        )
        good &= np.sign(gains[:, axis]) == certificate.monotonic_sign[axis]
        resolved &= good
    for index in np.flatnonzero(~resolved):
        try:
            gains[index] = np.diag(branch.jacobian(branch.inverse(q[index])))
        except ValueError:
            # A failed lift is retained as a source failure by _force_samples.
            gains[index] = np.nan
    return gains


def _force_samples(
    fk: Planar2R,
    arms: Mapping[str, AtlasArm],
    q: FloatArray,
    directions: FloatArray,
    effort_box: FloatArray,
) -> tuple[FloatArray, NDArray[np.uint8], FloatArray, FloatArray]:
    """Return composite maps, inherited whole-set states, rays and radius."""
    q1 = q[:, 0]
    q12 = q1 + q[:, 1]
    link2_x = fk.L2 * np.cos(q12)
    link2_y = fk.L2 * np.sin(q12)
    jf = np.empty((len(q), 2, 2), dtype=np.float64)
    jf[:, 0, 0] = -fk.L1 * np.sin(q1) - link2_y
    jf[:, 1, 0] = fk.L1 * np.cos(q1) + link2_x
    jf[:, 0, 1] = -link2_y
    jf[:, 1, 1] = link2_x
    maps = np.empty((len(q), len(arms), 2, 2), dtype=np.float64)
    status = np.full((len(q), len(arms)), _SOURCE_FAILURE, dtype=np.uint8)
    for axis, arm in enumerate(arms.values()):
        gains = _gains(arm.branch, q)
        j_xu = jf * gains[:, None, :]
        maps[:, axis] = j_xu
        valid = np.all(np.isfinite(j_xu), axis=(1, 2))
        sigmas = np.linalg.svd(j_xu[valid], compute_uv=False)
        tolerance = 2 * np.finfo(np.float64).eps * DEFAULT_RANK_TOLERANCE_FACTOR
        rank_two = sigmas[:, 1] > tolerance * sigmas[:, 0]
        with np.errstate(divide="ignore", invalid="ignore"):
            near = sigmas[:, 0] / sigmas[:, 1] >= NEAR_SINGULAR_CONDITION
        status[valid, axis] = np.where(
            rank_two, np.where(near, _NEAR_SINGULAR, _REGULAR), _RANK_DEFICIENT
        )
    projections = np.abs(np.einsum("naij,di->nadj", maps, directions))
    norms = np.linalg.norm(maps, axis=2)
    raw = np.concatenate((projections, norms[:, :, None, :]), axis=2)
    demand = np.max(np.where(raw > DIRECTION_EPS, raw / effort_box, 0.0), axis=-1)
    # NaN is reserved for a failed lift. Infinity is the typed ideal ray/radius.
    with np.errstate(divide="ignore"):
        capacity = np.where(status[:, :, None] == _SOURCE_FAILURE, np.nan, 1 / demand)
    det_jf = np.abs(fk.L1 * fk.L2 * np.sin(q[:, 1]))
    return maps, status, capacity, det_jf


def _elbow_envelope(
    sample_index: NDArray[np.int64],
    sheet: NDArray[np.int8],
    status: NDArray[np.uint8],
    capacity: FloatArray,
    *,
    regular_only: bool,
) -> tuple[NDArray[np.int64], NDArray[np.int32], FloatArray]:
    """Choose an elbow per arm and direction, retaining unavailable slots."""
    observed, grouped = np.unique(sample_index, return_inverse=True)
    shape = (len(observed), *capacity.shape[1:])
    best = np.full(shape, -np.inf, dtype=np.float64)
    best_row = np.full(shape, -1, dtype=np.int32)
    # Positive elbow wins an exact tie. A coalesced posture is a single row.
    for branch in (1, -1, 0):
        rows = np.flatnonzero(sheet == branch)
        slots = grouped[rows]
        eligible = (
            status[rows] == _REGULAR
            if regular_only
            else status[rows] != _SOURCE_FAILURE
        )
        values = np.where(eligible[:, :, None], capacity[rows], -np.inf)
        improvement = values > best[slots]
        best[slots] = np.where(improvement, values, best[slots])
        best_row[slots] = np.where(improvement, rows[:, None, None], best_row[slots])
    return observed, best_row, np.where(best_row >= 0, best, np.nan)


def _summarize(
    capacity: FloatArray,
    regular: NDArray[np.bool_],
    weights: FloatArray,
    arm_ids: tuple[str, ...],
    metric_ids: tuple[str, ...],
) -> dict[str, Any]:
    """Compute denominators and area-weighted statistics on each sample measure."""
    results: dict[str, Any] = {}
    for column, metric_id in enumerate(metric_ids):
        rows = capacity[:, :, column]
        valid = np.isfinite(rows) & (rows > 0) & regular[:, :, column]
        paired = valid[:, 0] & valid[:, 1]
        ratio = rows[paired, 0] / rows[paired, 1]
        paired_weights = weights[paired]
        paired_weight = float(paired_weights.sum())
        detail: dict[str, Any] = {}
        for index, arm_id in enumerate(arm_ids):
            finite = valid[:, index]
            eligible_weight = float(weights[finite].sum())
            meets = finite & (rows[:, index] >= 1.0)
            meet_weight = float(weights[meets].sum())
            detail[arm_id] = {
                "regular_finite_positive": int(finite.sum()),
                "regular_finite_weight": eligible_weight,
                "all_admissible_ideal_unbounded": int(
                    np.isposinf(rows[:, index]).sum()
                ),
                "missing_value": int(np.isnan(rows[:, index]).sum()),
                "absolute_capacity_weighted_mean": (
                    float(
                        np.dot(weights[finite], rows[finite, index]) / eligible_weight
                    )
                    if eligible_weight
                    else None
                ),
                "unit_demand_feasible": int(meets.sum()),
                "unit_demand_feasible_weight": meet_weight,
                "unit_demand_feasible_fraction_of_finite_regular_weight": (
                    meet_weight / eligible_weight if eligible_weight else None
                ),
            }
        results[metric_id] = {
            "arms": detail,
            "paired_fourbar_over_gearbox": {
                "finite_positive": int(paired.sum()),
                "weight": paired_weight,
                "above_one": int(np.count_nonzero(ratio > 1)),
                "below_one": int(np.count_nonzero(ratio < 1)),
                "equal_one": int(np.count_nonzero(ratio == 1)),
                "geometric_mean": (
                    float(np.exp(np.dot(paired_weights, np.log(ratio)) / paired_weight))
                    if paired_weight
                    else None
                ),
            },
        }
    return results


def _physical_area(domain: CommonQDomain) -> float:
    return math.prod(hi - lo for lo, hi in zip(domain.lower, domain.upper, strict=True))


def _observations(
    *,
    fk: Planar2R,
    arms: Mapping[str, AtlasArm],
    sample_index: NDArray[np.int64],
    q: FloatArray,
    sheet: NDArray[np.int8],
    directions: FloatArray,
    effort_box: FloatArray,
    metric_ids: tuple[str, ...],
    weight: float,
    n: int,
    spatial_domain: CommonQDomain,
    cartesian: bool,
) -> tuple[dict[str, Any], dict[str, NDArray[Any]]]:
    j_xu, status, capacity, det_jf = _force_samples(fk, arms, q, directions, effort_box)
    primary = np.broadcast_to((status == _REGULAR)[:, :, None], capacity.shape)
    weights = np.full(len(q), weight)
    arm_ids = tuple(arms)
    detail: dict[str, Any] = {
        "cells": n * n if n else len(q),
        "postures": len(q),
        "sample_weight": weight,
        "status_counts": {
            arm_id: {
                name: int(np.count_nonzero(status[:, i] == s))
                for s, name in enumerate(_STATUS_IDS)
            }
            for i, arm_id in enumerate(arms)
        },
    }
    raw: dict[str, NDArray[Any]] = {
        "sample_index": sample_index.astype(np.int32),
        "q": q,
        "sheet": sheet,
        "j_xu": j_xu,
        "status": status,
        "grid_n": np.asarray(n, dtype=np.int16),
        "lower": np.asarray(spatial_domain.lower),
        "upper": np.asarray(spatial_domain.upper),
    }
    if cartesian:
        observed, best, envelope = _elbow_envelope(
            sample_index, sheet, status, capacity, regular_only=True
        )
        _, best_ideal, ideal = _elbow_envelope(
            sample_index, sheet, status, capacity, regular_only=False
        )
        multiplicity = np.bincount(sample_index, minlength=n * n)
        detail.update(
            {
                "postures_per_cell": np.bincount(multiplicity, minlength=3).tolist(),
                "unique_cartesian_area_estimate": len(observed) * weight,
                "multiplicity_counted_cartesian_area_estimate": len(q) * weight,
                "elbow_positive": _summarize(
                    capacity[sheet == 1],
                    primary[sheet == 1],
                    weights[sheet == 1],
                    arm_ids,
                    metric_ids,
                ),
                "elbow_negative": _summarize(
                    capacity[sheet == -1],
                    primary[sheet == -1],
                    weights[sheet == -1],
                    arm_ids,
                    metric_ids,
                ),
                "uniform_x_multiplicity": _summarize(
                    capacity,
                    primary,
                    weights,
                    arm_ids,
                    metric_ids,
                ),
                "unique_x": _summarize(
                    envelope,
                    best >= 0,
                    np.full(len(observed), weight),
                    arm_ids,
                    metric_ids,
                ),
                "unique_x_ideal": {
                    metric_id: {
                        "different_selected_elbows_with_both_arms_available": int(
                            np.count_nonzero(
                                (best[:, 0, j] >= 0)
                                & (best[:, 1, j] >= 0)
                                & (best[:, 0, j] != best[:, 1, j])
                            )
                        ),
                        "ideal_envelope_unbounded_by_arm": {
                            arm_id: int(np.isposinf(ideal[:, i, j]).sum())
                            for i, arm_id in enumerate(arms)
                        },
                    }
                    for j, metric_id in enumerate(metric_ids)
                },
            }
        )
        raw.update(
            {
                "best_sample_index": observed.astype(np.int32),
                "best_row": best,
                "best_ideal_row": best_ideal,
                "postures_per_cell": multiplicity.astype(np.uint8),
            }
        )
    elif n:
        detail.update(
            {
                "joint_area": len(q) * weight,
                "jacobian_weighted_posture_area": float(np.dot(det_jf, weights)),
                "uniform_q": _summarize(
                    capacity, primary, weights, arm_ids, metric_ids
                ),
                "q_to_x_jacobian_weighted_control": _summarize(
                    capacity,
                    primary,
                    weights * det_jf,
                    arm_ids,
                    metric_ids,
                ),
            }
        )
        raw["abs_det_jf"] = det_jf
    else:
        detail["goal_samples"] = _summarize(
            capacity, primary, weights, arm_ids, metric_ids
        )
    return detail, raw


def _equal_case_average(
    groups: Mapping[str, list[dict[str, Any]]],
    arm_ids: tuple[str, ...],
    metric_ids: tuple[str, ...],
) -> dict[str, Any]:
    def mean(values: list[float | None], *, geometric: bool = False) -> dict[str, Any]:
        average: float | None
        retained = [value for value in values if value is not None]
        if retained and geometric:
            average = math.exp(math.fsum(math.log(x) for x in retained) / len(retained))
        else:
            average = math.fsum(retained) / len(retained) if retained else None
        return {"eligible_cases": len(retained), "mean": average}

    return {
        name: {
            metric_id: {
                "geometric_mean_of_case_geometric_means": mean(
                    [
                        row[metric_id]["paired_fourbar_over_gearbox"]["geometric_mean"]
                        for row in summaries
                    ],
                    geometric=True,
                ),
                "attempted_cases": len(summaries),
                "arms": {
                    arm_id: {
                        "absolute_capacity": mean(
                            [
                                row[metric_id]["arms"][arm_id][
                                    "absolute_capacity_weighted_mean"
                                ]
                                for row in summaries
                            ]
                        ),
                        "unit_demand_feasible_fraction": mean(
                            [
                                row[metric_id]["arms"][arm_id][
                                    "unit_demand_feasible_fraction_of_finite_regular_weight"
                                ]
                                for row in summaries
                            ]
                        ),
                    }
                    for arm_id in arm_ids
                },
            }
            for metric_id in metric_ids
        }
        for name, summaries in groups.items()
    }


def run_static_spatial(
    root: Path,
    protocol: PlanarProtocol,
    *,
    emit: SpatialEmitter | None = None,
) -> dict[str, Any]:
    """Evaluate the frozen spatial measures; optionally stream raw numeric shards."""
    config = protocol.config
    p01 = config["p01_force_atlas"]
    matrix = config["matrix"]
    arm_ids = tuple(matrix["arm_ids"])
    domain_ids = (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
    fk = Planar2R(*config["robot"]["links"])
    effort_box = np.asarray(config["robot"]["effort_box_each_axis"], dtype=np.float64)
    direction_records = [*p01["directions"], p01["additional_direction"]]
    directions = np.asarray(
        [row["world"] for row in direction_records], dtype=np.float64
    )
    directions /= np.linalg.norm(directions, axis=1, keepdims=True)
    metric_ids = (*[row["id"] for row in direction_records], "isotropic_radius")
    x_spec = p01["unique_x_grid"]
    x_box = CommonQDomain(
        tuple(x_spec["bounds"]["lower"]), tuple(x_spec["bounds"]["upper"])
    )
    x_levels = tuple(x_spec["bins_per_axis_ladder"])
    q_n = int(config["numerics"]["grid_ladder"][-1])
    x_grids = {n: _cartesian_sheets(fk, _midpoints(x_box, n)) for n in x_levels}
    groups: dict[str, list[dict[str, Any]]] = {}
    case_results: dict[str, Any] = {}
    registry = load_frozen_v3_6d_registry(repo_root=root)
    for mounted in realize_mounted_cases(registry):
        case_id = mounted.case.case_id
        case_results[case_id] = {"domains": {}, "goals": {}}
        maps = arms_for_realized(mounted, L1=fk.L1, L2=fk.L2)
        arms = {arm_id: maps[arm_id] for arm_id in arm_ids}
        for domain_id in domain_ids:
            domain = protocol.domain(case_id, domain_id)
            if any(abs(bound) >= np.pi for bound in (*domain.lower, *domain.upper)):
                raise ValueError(
                    "spatial domain exceeds the represented principal joint chart"
                )
            q_grid = _midpoints(domain, q_n)
            detail, raw = _observations(
                fk=fk,
                arms=arms,
                sample_index=np.arange(len(q_grid), dtype=np.int64),
                q=q_grid,
                sheet=np.sign(q_grid[:, 1]).astype(np.int8),
                directions=directions,
                effort_box=effort_box,
                metric_ids=metric_ids,
                weight=_physical_area(domain) / len(q_grid),
                n=q_n,
                spatial_domain=domain,
                cartesian=False,
            )
            case: dict[str, Any] = {
                "uniform_q": detail,
                "cartesian": {},
                "cartesian_refinement": [],
            }
            case_results[case_id]["domains"][domain_id] = case
            for group in ("uniform_q", "q_to_x_jacobian_weighted_control"):
                groups.setdefault(f"{domain_id}/{group}", []).append(detail[group])
            if emit is not None:
                emit(f"{case_id}/{domain_id}/uniform_q", raw)
            previous: dict[str, Any] | None = None
            for n, (q_centers, sheets) in x_grids.items():
                admitted = np.all(
                    (q_centers >= domain.lower) & (q_centers <= domain.upper), axis=-1
                )
                spatial, samples = _observations(
                    fk=fk,
                    arms=arms,
                    sample_index=np.nonzero(admitted)[0],
                    q=q_centers[admitted],
                    sheet=sheets[admitted],
                    directions=directions,
                    effort_box=effort_box,
                    metric_ids=metric_ids,
                    weight=_physical_area(x_box) / (n * n),
                    n=n,
                    spatial_domain=x_box,
                    cartesian=True,
                )
                samples["admitted_q_lower"] = np.asarray(domain.lower)
                samples["admitted_q_upper"] = np.asarray(domain.upper)
                case["cartesian"][str(n)] = spatial
                for group in ("uniform_x_multiplicity", "unique_x"):
                    groups.setdefault(f"{domain_id}/{group}/{n}", []).append(
                        spatial[group]
                    )
                if previous is not None:
                    case["cartesian_refinement"].append(
                        {
                            "coarse_bins_per_axis": previous["bins_per_axis"],
                            "fine_bins_per_axis": n,
                            "unique_cartesian_area_delta": spatial[
                                "unique_cartesian_area_estimate"
                            ]
                            - previous["unique_cartesian_area_estimate"],
                            "multiplicity_cartesian_area_delta": (
                                spatial["multiplicity_counted_cartesian_area_estimate"]
                                - previous[
                                    "multiplicity_counted_cartesian_area_estimate"
                                ]
                            ),
                        }
                    )
                spatial["bins_per_axis"] = n
                previous = spatial
                if emit is not None:
                    emit(f"{case_id}/{domain_id}/cartesian_{n}", samples)
        for bank in protocol.task_bank["banks"]:
            rows = bank["tasks"]
            bank_id = bank["bank_id"]
            goal_q = np.asarray([row["q_goal"] for row in rows], dtype=np.float64)
            detail, raw = _observations(
                fk=fk,
                arms=arms,
                sample_index=np.arange(len(rows), dtype=np.int64),
                q=goal_q,
                sheet=np.sign(goal_q[:, 1]).astype(np.int8),
                directions=directions,
                effort_box=effort_box,
                metric_ids=metric_ids,
                weight=1.0,
                n=0,
                spatial_domain=protocol.historical_domain,
                cartesian=False,
            )
            # A goal has its frozen physical q, also in the expanded paired box.
            detail["shared_domains"] = list(domain_ids)
            raw["task_id"] = np.asarray([row["task_id"] for row in rows], dtype=np.str_)
            raw["x"] = np.asarray([row["x_goal"] for row in rows], dtype=np.float64)
            case_results[case_id]["goals"][bank_id] = detail
            groups.setdefault(f"{bank_id}_goals", []).append(detail["goal_samples"])
            if emit is not None:
                emit(f"{case_id}/{HISTORICAL_DOMAIN_ID}/{bank_id}_goals", raw)
    if sorted(case_results) != sorted(matrix["case_ids"]):
        raise ValueError("spatial cases differ from the frozen registry")
    return {
        "schema_version": "planar.paths.p01.spatial.v1",
        "arm_order": list(arm_ids),
        "metric_order": list(metric_ids),
        "direction_world_vectors": dict(
            zip(metric_ids[:-1], directions.tolist(), strict=True)
        ),
        "status_codes": dict(enumerate(_STATUS_IDS)),
        "raw_observations": {
            "sheet": {"-1": "negative", "0": "coalesced", "1": "positive"},
            "absent_best_row": -1,
            "cartesian_cells": "x-major row order at equal-area centers",
            "cartesian_postures": "one raw map per certified Q lift of each X bin",
            "best_row": "local posture row for each observed bin, arm and metric",
            "unit_demand": "magnitude one in normalized effort units",
            "ratio_counts": "binary64 vs one for regular finite pairs",
            "q_sampling": "equal-area midpoint samples at the highest frozen grid size",
            "joint_vs_x_weight": "Q area, Q area times abs(det J), or X area",
        },
        "cases": case_results,
        "equal_case": _equal_case_average(groups, arm_ids, metric_ids),
    }
