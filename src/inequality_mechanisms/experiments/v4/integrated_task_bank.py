"""Prospective V4.6 physical tasks and shared-domain preflight.

Bank membership depends only on the frozen mounted geometry and the declared
PCG64 proposal stream. Solver and controller outcomes are outside this layer.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.span_cases import RealizedSpanCase
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
    FROZEN_V3_6D_REGISTRY_DIGEST,
    FROZEN_V4_2B_CONFIG_DIGEST,
    FROZEN_V4_2B_FILES_DIGEST,
    FROZEN_V4_2B_SOURCE_REVISION,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    common_mounted_q_box,
    inset_q_box,
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized
from inequality_mechanisms.kinematics.planar_2r import Planar2R

AUTHORING_REL = Path("configs/v4/integrated_task_authoring_v1.json")
BANK_REL = Path("configs/v4/integrated_task_bank_v1.json")
BANK_SCHEMA = "v4.6.integrated_task_bank.v1"
BANK_IDS = ("neutral", "application")
_PATH_IDS = ("axis_x", "axis_y", "diagonal", "circle_ccw")
_N_TASKS = 64
_PROPOSAL_CAP = 100_000
_MIN_DISPLACEMENT = 0.05
_GOAL_FRACTIONS = (0.60, 0.90)
_FK = Planar2R(L1=1.0, L2=1.0)
_AUTHORING_V1 = {
    "schema_version": "v4.6.integrated_task_authoring.v1",
    "shape": "closed_axis_aligned_mounted_q_box",
    "inset_fraction_each_side": 0.10,
    "link_lengths": [_FK.L1, _FK.L2],
    "rng": "numpy.random.Generator(PCG64)",
    "minimum_q_displacement_rad": _MIN_DISPLACEMENT,
    "proposal_cap_per_bank": _PROPOSAL_CAP,
    "goal_kind": "exact_output",
    "neutral": {
        "n_tasks": _N_TASKS,
        "seed": 46601,
        "sampling_measure": "uniform_common_q_product",
        "directions": "eight_compass_directions_from_positive_x",
        "tracking_paths": list(_PATH_IDS),
    },
    "application": {
        "n_tasks": _N_TASKS,
        "seed": 46602,
        "sampling_measure": "uniform_common_q_start_and_goal_subrectangle",
        "goal_axis_fraction": list(_GOAL_FRACTIONS),
        "direction": [0.0, 1.0],
        "tracking_path": "axis_y",
    },
}


class IntegratedTaskBankError(ValueError):
    """The authoring contract, geometry, or task-bank replay failed."""


class IntegratedTaskProposalLimit(IntegratedTaskBankError):
    """The exact proposal cap was exhausted."""

    failure_code = "proposal_cap_exhausted"

    def __init__(self, bank_id: str, ledger: list[dict[str, Any]]) -> None:
        super().__init__(
            f"{bank_id} did not accept {_N_TASKS} tasks in {_PROPOSAL_CAP} proposals"
        )
        self.bank_id = bank_id
        self.ledger = ledger


def _digest(value: Mapping[str, Any]) -> str:
    return hashlib.sha256(strict_json(value, indent=None).encode("utf-8")).hexdigest()


def integrated_task_bank_digest(bank: Mapping[str, Any]) -> str:
    """Compute the canonical body digest without its own digest field."""
    return _digest({key: value for key, value in bank.items() if key != "sha256"})


def _load_object(path: Path, *, limit: int) -> dict[str, Any]:
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise IntegratedTaskBankError(f"{path.name} exceeds {limit} bytes")
    try:
        value = read_json_text(raw.decode("utf-8"))
    except ValueError as exc:
        raise IntegratedTaskBankError(f"{path.name} is not strict JSON") from exc
    if not isinstance(value, dict):
        raise IntegratedTaskBankError(f"{path.name} must contain an object")
    return value


def load_integrated_task_authoring(
    repo_root: Path = CANONICAL_REPO_ROOT,
) -> dict[str, Any]:
    """Load and authenticate the exact v1 prospective settings."""
    payload = _load_object(repo_root / AUTHORING_REL, limit=16_384)
    if strict_json(payload) != strict_json(_AUTHORING_V1):
        raise IntegratedTaskBankError("V4.6 v1 task authoring settings changed")
    return payload


def _bounds(lo: NDArray[np.float64], hi: NDArray[np.float64]) -> dict[str, list[float]]:
    return {"lower": lo.tolist(), "upper": hi.tolist()}


def contains_closed_q_box(
    certificate_lower: Any,
    certificate_upper: Any,
    required_lower: Any,
    required_upper: Any,
) -> bool:
    """Test exact closed-box containment, including both endpoint faces."""
    cert_lo, cert_hi, lo, hi = (
        np.asarray(x, dtype=np.float64)
        for x in (certificate_lower, certificate_upper, required_lower, required_upper)
    )
    if any(
        x.shape != (2,) or not np.isfinite(x).all() for x in (cert_lo, cert_hi, lo, hi)
    ):
        raise IntegratedTaskBankError("Q bounds must be finite two-vectors")
    if np.any(cert_hi <= cert_lo) or np.any(hi <= lo):
        raise IntegratedTaskBankError("Q boxes must have two positive widths")
    return bool(np.all(cert_lo <= lo) and np.all(hi <= cert_hi))


def _canonical_geometry(
    repo_root: Path,
) -> tuple[tuple[RealizedSpanCase, ...], dict[str, Any]]:
    registry = load_frozen_v3_6d_registry(repo_root=repo_root)
    cases = realize_mounted_cases(registry)
    intersection_lo, intersection_hi = common_mounted_q_box(cases)
    lo, hi = inset_q_box(intersection_lo, intersection_hi, inset_fraction=0.10)
    return cases, {
        "v4_2b_source_revision": FROZEN_V4_2B_SOURCE_REVISION,
        "v4_2b_files_digest": FROZEN_V4_2B_FILES_DIGEST,
        "v4_2b_config_digest": FROZEN_V4_2B_CONFIG_DIGEST,
        "span_registry_digest": FROZEN_V3_6D_REGISTRY_DIGEST,
        "case_ids": [case.case.case_id for case in cases],
        "common_mounted_q_box": _bounds(intersection_lo, intersection_hi),
        "required_q_domain": _bounds(lo, hi),
    }


def integrated_geometry_preflight(
    repo_root: Path = CANONICAL_REPO_ROOT,
) -> list[dict[str, Any]]:
    """Reconstruct the 51 canonical arm eligibility records from certificates."""
    all_cases, geometry = _canonical_geometry(repo_root)
    required = geometry["required_q_domain"]
    rows: list[dict[str, Any]] = []
    for case in all_cases:
        arms = arms_for_realized(case, L1=_FK.L1, L2=_FK.L2)
        for arm_id in FROZEN_MECHANISM_IDS:
            cert = arms[arm_id].branch.certificate
            lower = np.asarray(cert.output_lower, dtype=np.float64)
            upper = np.asarray(cert.output_upper, dtype=np.float64)
            contains = contains_closed_q_box(
                lower, upper, required["lower"], required["upper"]
            )
            rows.append(
                {
                    "case_id": case.case.case_id,
                    "arm_id": arm_id,
                    "certified_mounted_q_box": _bounds(lower, upper),
                    "required_q_domain": required,
                    "geometry_status": "eligible"
                    if contains
                    else "required_q_domain_not_contained",
                }
            )
    return rows


def _author_bank(
    bank_id: str,
    *,
    settings: Mapping[str, Any],
    lo: NDArray[np.float64],
    hi: NDArray[np.float64],
    authoring_digest: str,
    geometry_digest: str,
) -> dict[str, Any]:
    rng = np.random.Generator(np.random.PCG64(settings["seed"]))
    application = bank_id == "application"
    width = hi - lo
    tasks: list[dict[str, Any]] = []
    ledger: list[dict[str, Any]] = []
    for proposal_index in range(_PROPOSAL_CAP):
        sample = rng.random(4)
        q_start = lo + width * sample[:2]
        goal_fractions = sample[2:]
        if application:
            low, high = _GOAL_FRACTIONS
            goal_fractions = low + (high - low) * goal_fractions
        q_goal = lo + width * goal_fractions
        displacement = float(np.linalg.norm(q_goal - q_start))
        proposal = {
            "proposal_index": proposal_index,
            "q_start": q_start.tolist(),
            "q_goal": q_goal.tolist(),
            "q_displacement_rad": displacement,
        }
        if displacement < _MIN_DISPLACEMENT:
            ledger.append({**proposal, "disposition": "below_minimum_q_displacement"})
            continue
        try:
            x_start = _FK.forward(q_start)
            x_goal = _FK.forward(q_goal)
        except (ValueError, FloatingPointError):
            ledger.append({**proposal, "disposition": "invalid_physical_state"})
            continue
        if not np.isfinite(x_start).all() or not np.isfinite(x_goal).all():
            ledger.append({**proposal, "disposition": "invalid_physical_state"})
            continue
        index = len(tasks)
        angle = math.tau * (index % 8) / 8
        task_id = f"{bank_id}_{index:03}"
        tasks.append(
            {
                "task_id": task_id,
                "bank_id": bank_id,
                "proposal_index": proposal_index,
                "q_start": q_start.tolist(),
                "x_start": x_start.tolist(),
                "q_goal": q_goal.tolist(),
                "x_goal": x_goal.tolist(),
                "required_q_domain": _bounds(lo, hi),
                "direction": [0.0, 1.0]
                if application
                else [math.cos(angle), math.sin(angle)],
                "path_id": "axis_y"
                if application
                else _PATH_IDS[index % len(_PATH_IDS)],
                "weight": 1.0 / _N_TASKS,
                "goal_kind": "exact_output",
                "normalized_time_convention": "declared_controller_time",
                "length_scale": _FK.L1 + _FK.L2,
                "authoring_digest": authoring_digest,
                "geometry_digest": geometry_digest,
            }
        )
        ledger.append({**proposal, "disposition": "accepted", "task_id": task_id})
        if len(tasks) == _N_TASKS:
            return {
                "bank_id": bank_id,
                "sampling_measure": settings["sampling_measure"],
                "proposal_count": len(ledger),
                "proposal_ledger": ledger,
                "tasks": tasks,
            }
    raise IntegratedTaskProposalLimit(bank_id, ledger)


def build_integrated_task_bank(
    *, authoring_revision: str, repo_root: Path = CANONICAL_REPO_ROOT
) -> dict[str, Any]:
    """Build the two 64-task banks in memory, including every proposal."""
    if re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", authoring_revision) is None:
        raise IntegratedTaskBankError("expected a full Git authoring revision")
    authoring = load_integrated_task_authoring(repo_root)
    _, geometry = _canonical_geometry(repo_root)
    authoring_digest = _digest(authoring)
    geometry_digest = _digest(geometry)
    required = geometry["required_q_domain"]
    lo = np.asarray(required["lower"], dtype=np.float64)
    hi = np.asarray(required["upper"], dtype=np.float64)
    body = {
        "schema_version": BANK_SCHEMA,
        "authoring_revision": authoring_revision,
        "authoring_digest": authoring_digest,
        "geometry_digest": geometry_digest,
        "geometry": geometry,
        "rng": authoring["rng"],
        "banks": [
            _author_bank(
                bank_id,
                settings=authoring[bank_id],
                lo=lo,
                hi=hi,
                authoring_digest=authoring_digest,
                geometry_digest=geometry_digest,
            )
            for bank_id in BANK_IDS
        ],
    }
    return {**body, "sha256": integrated_task_bank_digest(body)}


def validate_integrated_task_bank(
    payload: Mapping[str, Any], *, repo_root: Path = CANONICAL_REPO_ROOT
) -> None:
    """Replay membership, all proposals, physical targets and joins."""
    if payload.get("sha256") != integrated_task_bank_digest(payload):
        raise IntegratedTaskBankError("V4.6 task bank digest mismatch")
    revision = payload.get("authoring_revision")
    if not isinstance(revision, str):
        raise IntegratedTaskBankError("missing V4.6 task authoring revision")
    expected = build_integrated_task_bank(
        authoring_revision=revision, repo_root=repo_root
    )
    if strict_json(expected) != strict_json(payload):
        raise IntegratedTaskBankError(
            "V4.6 task bank differs from the seeded geometry replay"
        )


def load_integrated_task_bank(repo_root: Path = CANONICAL_REPO_ROOT) -> dict[str, Any]:
    """Load the committed bank and replay its full geometry-only inventory."""
    payload = _load_object(repo_root / BANK_REL, limit=2_000_000)
    validate_integrated_task_bank(payload, repo_root=repo_root)
    return payload
