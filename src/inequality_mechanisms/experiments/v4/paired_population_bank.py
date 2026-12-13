"""Geometry-only V4.7 mechanism pool and disjoint cohort allocation."""

from __future__ import annotations

import hashlib
import math
import re
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

import numpy as np
from numpy.random import Generator

from inequality_mechanisms.adapters.planar_2r_robot import (
    planar_2r_operating_branch_robot,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.controls import AtlasArm, identity_on_shared_q
from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    contains_closed_q_box,
    load_integrated_task_bank,
)
from inequality_mechanisms.mechanisms.branch_selection import (
    select_fourbar_monotonic_branch,
)
from inequality_mechanisms.mechanisms.fourbar import IndependentFourBars, PlanarFourBar
from inequality_mechanisms.mechanisms.operating_branch import (
    BranchCertificationError,
    OperatingBranch,
    equivalent_gearbox_branch,
)
from inequality_mechanisms.mechanisms.output_mounting import mount_operating_branch
from inequality_mechanisms.mechanisms.population import (
    CrankRockerPopulationSpec,
    follower_range,
    full_crank_cycle_assembles,
    is_strict_crank_rocker,
    transmission_ratio_bounds_ok,
)

GEOMETRY_SEED = 480701
ALLOCATION_SEED = 480702
SOLVER_SEED = 480703
BOOTSTRAP_SEED = 480704
CONFIRMATION_SOLVER_SEED = 480705
OUTER_PAIR_CAP = 20_000
POPULATION_CPU_LIMIT_SECONDS = 24 * 60 * 60
ACCEPTED_SIZE = 256
STRATUM_SIZE = 64
DESCRIPTOR_SAMPLE_COUNT = 65
_ALLOCATION = {
    "calibration": 2,
    "pilot": 4,
    "production": 32,
    "heldout": 8,
    "unused": 18,
}
_PROPOSAL = CrankRockerPopulationSpec(
    d=1.0,
    length_low=0.2,
    length_high=2.0,
    branch=1,
    grashof_margin=0.05,
    min_follower_range=0.5,
    min_abs_transmission_ratio=0.05,
    max_abs_transmission_ratio=20.0,
    n_crank_samples=361,
    max_draw_attempts=100_000,
)


class _BranchSettings(TypedDict):
    n_samples: int
    min_abs_gain: float
    min_u_width: float
    endpoint_margin_fraction: float
    table_samples_per_axis: int
    certification_samples_per_axis: int
    max_abs_gain: float | None
    residual_tol: float
    bisection_tol: float
    bisection_max_iter: int
    sector_choice: list[int]


_BRANCH_SETTINGS: _BranchSettings = {
    "n_samples": 361,
    "min_abs_gain": 0.05,
    "min_u_width": 0.3,
    "endpoint_margin_fraction": 0.02,
    "table_samples_per_axis": 65,
    "certification_samples_per_axis": 17,
    "max_abs_gain": None,
    "residual_tol": 1e-6,
    "bisection_tol": 1e-10,
    "bisection_max_iter": 100,
    "sector_choice": [0, 0],
}


class PairedPopulationBankError(ValueError):
    """The pre-outcome population definition or exact allocation failed."""


class UnfilledPopulationPool(PairedPopulationBankError):
    """A recorded campaign limit was reached with an incomplete accepted pool."""

    def __init__(
        self,
        accepted: int,
        ledger: list[dict[str, Any]],
        *,
        reason: str = "outer_pair_proposal_cap",
    ) -> None:
        super().__init__(
            f"accepted {accepted}/{ACCEPTED_SIZE} after {len(ledger)} "
            f"pair proposals ({reason})"
        )
        self.n_accepted = accepted
        self.ledger = ledger
        self.reason = reason


def _digest(obj: Any) -> str:
    return hashlib.sha256(strict_json(obj, indent=None).encode("utf-8")).hexdigest()


def population_geometry_settings() -> dict[str, Any]:
    """Describe the exact proposal, branch, allocation, and descriptor settings."""
    return {
        "schema_version": "v4.7.population_geometry_settings.v1",
        "rng": "numpy.random.Generator(PCG64)",
        "seeds": {
            "geometry": GEOMETRY_SEED,
            "allocation": ALLOCATION_SEED,
            "solver": SOLVER_SEED,
            "bootstrap": BOOTSTRAP_SEED,
            "confirmation_solver": CONFIRMATION_SOLVER_SEED,
        },
        "proposal": _PROPOSAL.to_dict(),
        "monotone_branch_selector": {**_BRANCH_SETTINGS, "sector_choice": [0, 0]},
        "mount": "native_certified_midpoint_once",
        "matching": "span_after_mounting",
        "outer_pair_attempt_cap": OUTER_PAIR_CAP,
        "campaign_cpu_budget_seconds": POPULATION_CPU_LIMIT_SECONDS,
        "n_accepted_pairs": ACCEPTED_SIZE,
        "stratum_size": STRATUM_SIZE,
        "n_equal_q_fractions_per_axis": DESCRIPTOR_SAMPLE_COUNT,
        "per_stratum": dict(_ALLOCATION),
    }


def _proposal_reason(bar: PlanarFourBar) -> str | None:
    """Use the declared crank-rocker family for proposals only."""
    if not is_strict_crank_rocker(*bar.lengths, margin=_PROPOSAL.grashof_margin):
        return "not_strict_grashof_crank_rocker"
    n = _PROPOSAL.n_crank_samples
    if not full_crank_cycle_assembles(bar, n_samples=n):
        return "proposal_assembly_filter"
    lower, upper = follower_range(bar, n_samples=n)
    if upper - lower < _PROPOSAL.min_follower_range:
        return "proposal_follower_range_filter"
    if not transmission_ratio_bounds_ok(
        bar,
        r_min=_PROPOSAL.min_abs_transmission_ratio,
        r_max=_PROPOSAL.max_abs_transmission_ratio,
        n_samples=n,
    ):
        return "proposal_transmission_ratio_filter"
    return None


def _draw_axis(
    rng: Generator, *, axis: int, may_continue: Callable[[], bool] | None = None
) -> tuple[PlanarFourBar | None, list[dict[str, Any]]]:
    rows: list[dict[str, Any]] = []
    for draw in range(_PROPOSAL.max_draw_attempts):
        if may_continue is not None and not may_continue():
            return None, rows
        a, b, c = (
            float(v)
            for v in rng.uniform(_PROPOSAL.length_low, _PROPOSAL.length_high, size=3)
        )
        definition = {
            "a": a,
            "b": b,
            "c": c,
            "d": _PROPOSAL.d,
            "branch": _PROPOSAL.branch,
        }
        try:
            bar = PlanarFourBar(
                a,
                b,
                c,
                _PROPOSAL.d,
                branch=_PROPOSAL.branch,
                periodic=(_PROPOSAL.periodic,),
                name=f"axis_{axis}",
            )
        except ValueError:
            rows.append(
                {"draw_index": draw, **definition, "disposition": "invalid_geometry"}
            )
            continue
        reason = _proposal_reason(bar)
        rows.append(
            {"draw_index": draw, **definition, "disposition": reason or "accepted_axis"}
        )
        if reason is None:
            return bar, rows
    return None, rows


def _descriptor(branch: OperatingBranch, domain: CommonQDomain) -> dict[str, Any]:
    q_mid = 0.5 * (np.array(domain.lower) + np.array(domain.upper))
    cert = branch.certificate
    rows: list[dict[str, Any]] = []
    for axis in range(2):
        q_points = np.linspace(
            domain.lower[axis], domain.upper[axis], DESCRIPTOR_SAMPLE_COUNT
        )
        gains: list[float] = []
        for q_axis in q_points:
            q = q_mid.copy()
            q[axis] = q_axis
            u = branch.inverse(q)
            gains.append(abs(float(branch.jacobian(u)[axis, axis])))
        if any(not math.isfinite(gain) or gain <= 0.0 for gain in gains):
            raise PairedPopulationBankError("invalid gain in descriptor sample")
        logs = np.log(np.array(gains, dtype=np.float64))
        rows.append(
            {
                "axis": axis,
                "q_samples": q_points.tolist(),
                "log_abs_gain": logs.tolist(),
                "log_gain_variance": float(np.var(logs)),
                "mean_abs_gain": float(np.mean(gains)),
                "min_abs_gain": min(gains),
                "max_abs_gain": max(gains),
                "input_span": cert.input_upper[axis] - cert.input_lower[axis],
                "output_span": cert.output_upper[axis] - cert.output_lower[axis],
            }
        )
    return {
        "axes": rows,
        "mean_log_gain_variance": 0.5 * sum(row["log_gain_variance"] for row in rows),
        "gain_asymmetry": abs(rows[0]["mean_abs_gain"] - rows[1]["mean_abs_gain"]),
        "min_abs_gain": min(row["min_abs_gain"] for row in rows),
        "max_abs_gain": max(row["max_abs_gain"] for row in rows),
    }


@dataclass(frozen=True, slots=True)
class PopulationGeometry:
    pair_id: str
    axis_ids: tuple[str, str]
    arms: Mapping[str, AtlasArm]
    descriptors: Mapping[str, Any]


def realize_population_pair(
    bars: tuple[PlanarFourBar, PlanarFourBar], domain: CommonQDomain
) -> PopulationGeometry:
    """Find the specified regular sectors, mount once, and make both controls."""
    # Exact geometry/branch/mount fields enter identity. Draw order and
    # repeated construction do not rename a geometry.
    definitions = [{"lengths": list(bar.lengths), "branch": bar.branch} for bar in bars]
    native = select_fourbar_monotonic_branch(
        IndependentFourBars(list(bars), name=f"population_{_digest(definitions)[:16]}"),
        **_BRANCH_SETTINGS,
    )
    cert = native.certificate
    offset = [
        (lo + hi) * 0.5
        for lo, hi in zip(cert.output_lower, cert.output_upper, strict=True)
    ]
    mounted = mount_operating_branch(native, offset)
    mounted_cert = mounted.certificate
    if not contains_closed_q_box(
        mounted_cert.output_lower, mounted_cert.output_upper, domain.lower, domain.upper
    ):
        raise PairedPopulationBankError("required_q_domain_not_contained")
    ids = tuple(
        _digest(
            {
                **definition,
                "u_interval": [cert.input_lower[axis], cert.input_upper[axis]],
                "q_mount_offset": offset[axis],
            }
        )
        for axis, definition in enumerate(definitions)
    )
    fourbar_id = f"pair_{_digest(ids)}"
    gearbox = equivalent_gearbox_branch(
        mounted, matching_rule="span", name="span_matched_gearbox"
    )
    identity = identity_on_shared_q(mounted)
    branches = {
        "fourbar": mounted,
        "span_matched_gearbox": gearbox,
        "identity_on_shared_q": identity,
    }
    for branch in branches.values():
        for actual, expected in (
            (branch.certificate.output_lower, mounted_cert.output_lower),
            (branch.certificate.output_upper, mounted_cert.output_upper),
        ):
            if not np.allclose(actual, expected, rtol=0.0, atol=1e-12):
                raise PairedPopulationBankError(
                    "population controls do not share mounted Q"
                )
    arms = {
        arm_id: AtlasArm(
            mechanism_id=arm_id,
            branch=branch,
            robot=planar_2r_operating_branch_robot(branch, L1=1.0, L2=1.0),
            provenance={"pair_id": fourbar_id, "branch_id": branch.branch_id},
        )
        for arm_id, branch in branches.items()
    }
    return PopulationGeometry(
        fourbar_id, (ids[0], ids[1]), arms, _descriptor(mounted, domain)
    )


def allocate_population_pool(
    candidates: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Allocate distinct geometry-only quartile strata with the frozen seed."""
    if len(candidates) != ACCEPTED_SIZE:
        raise PairedPopulationBankError(
            "the population pool must contain exactly 256 pairs"
        )
    ids: set[str] = set()
    scores: list[tuple[float, str]] = []
    for row in candidates:
        pair_id = row["pair_id"]
        score = float(row["descriptors"]["mean_log_gain_variance"])
        if pair_id in ids or not math.isfinite(score):
            raise PairedPopulationBankError(
                "duplicate pair ID or invalid geometry descriptor"
            )
        ids.add(pair_id)
        scores.append((score, pair_id))
    scores.sort()
    rng = np.random.Generator(np.random.PCG64(ALLOCATION_SEED))
    groups: list[dict[str, Any]] = []
    for stratum, offset in enumerate(range(0, len(scores), STRATUM_SIZE)):
        part = scores[offset : offset + STRATUM_SIZE]
        members = sorted(pair_id for _, pair_id in part)
        permuted = [members[index] for index in rng.permutation(len(members))]
        start = 0
        assigned: dict[str, list[str]] = {}
        for cohort, count in _ALLOCATION.items():
            assigned[cohort] = permuted[start : start + count]
            start += count
        groups.append(
            {
                "stratum": stratum,
                "weight": 0.25,
                "descriptor_min": part[0][0],
                "descriptor_max": part[-1][0],
                "sorted_descriptor_members": [pair_id for _, pair_id in part],
                "allocation": assigned,
            }
        )
    return groups


def build_population_bank(
    *, source_revision: str, repo_root: Path = CANONICAL_REPO_ROOT
) -> dict[str, Any]:
    """Consume the frozen V4.6 task bank and author only geometry and allocation."""
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", source_revision) is None:
        raise PairedPopulationBankError("a full committed source revision is required")
    bank = load_integrated_task_bank(repo_root)
    domain_row = bank["geometry"]["required_q_domain"]
    domain = CommonQDomain(tuple(domain_row["lower"]), tuple(domain_row["upper"]))
    rng = np.random.Generator(np.random.PCG64(GEOMETRY_SEED))
    ledger: list[dict[str, Any]] = []
    accepted: list[dict[str, Any]] = []
    axis_ids: set[str] = set()
    pair_ids: set[str] = set()
    deadline = time.process_time() + POPULATION_CPU_LIMIT_SECONDS

    def may_continue() -> bool:
        return time.process_time() < deadline

    for attempt in range(OUTER_PAIR_CAP):
        if not may_continue():
            raise UnfilledPopulationPool(
                len(accepted), ledger, reason="cpu_time_budget"
            )
        axis_a, draws_a = _draw_axis(rng, axis=0, may_continue=may_continue)
        axis_b, draws_b = _draw_axis(rng, axis=1, may_continue=may_continue)
        row: dict[str, Any] = {
            "proposal_index": attempt,
            "axis_proposals": [draws_a, draws_b],
        }
        ledger.append(row)
        if not may_continue():
            row["disposition"] = "cpu_time_budget"
            raise UnfilledPopulationPool(
                len(accepted), ledger, reason="cpu_time_budget"
            )
        if axis_a is None or axis_b is None:
            row["disposition"] = "axis_proposal_cap_exhausted"
            continue
        try:
            geometry = realize_population_pair((axis_a, axis_b), domain)
        except BranchCertificationError as exc:
            row.update(disposition="branch_certification_failed", detail=str(exc))
            continue
        except PairedPopulationBankError as exc:
            if str(exc) != "required_q_domain_not_contained":
                raise
            row["disposition"] = "required_q_domain_not_contained"
            continue
        if not may_continue():
            row["disposition"] = "cpu_time_budget"
            raise UnfilledPopulationPool(
                len(accepted), ledger, reason="cpu_time_budget"
            )
        row.update(pair_id=geometry.pair_id, axis_ids=list(geometry.axis_ids))
        if geometry.pair_id in pair_ids:
            row["disposition"] = "duplicate_pair"
            continue
        if len(set(geometry.axis_ids)) != 2 or any(
            axis in axis_ids for axis in geometry.axis_ids
        ):
            row["disposition"] = "duplicate_axis"
            continue
        pair_ids.add(geometry.pair_id)
        axis_ids.update(geometry.axis_ids)
        row["disposition"] = "accepted_pair"
        accepted.append(
            {
                "pair_id": geometry.pair_id,
                "axis_ids": list(geometry.axis_ids),
                "proposal_index": attempt,
                "descriptors": dict(geometry.descriptors),
                "branches": {
                    arm_id: arm.branch.to_dict()
                    for arm_id, arm in geometry.arms.items()
                },
            }
        )
        if len(accepted) == ACCEPTED_SIZE:
            break
    if len(accepted) != ACCEPTED_SIZE:
        raise UnfilledPopulationPool(len(accepted), ledger)
    body = {
        "schema_version": "v4.7.paired_population_geometry_bank.v1",
        "source_revision": source_revision,
        "task_bank_digest": bank["sha256"],
        "required_q_domain": domain_row,
        "settings": population_geometry_settings(),
        "proposal_ledger": ledger,
        "pairs": accepted,
        "strata": allocate_population_pool(accepted),
    }
    return {**body, "sha256": _digest(body)}
