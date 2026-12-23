"""Verify the frozen P00 source, matrix and certified mounted domains."""

from __future__ import annotations

import hashlib
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_evaluation_config import (
    integrated_evaluation_digest,
    load_integrated_evaluation,
)
from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    BANK_IDS,
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized

PLANAR_PROTOCOL_REL = Path("configs/planar_paths/planar_2r_v1.json")
PLANAR_PROTOCOL_SCHEMA = "planar.load_paths.protocol.v1"
PLANAR_STUDY_ID = "planar_2r_v1"
HISTORICAL_DOMAIN_ID = "historical_b"
FULL_DOMAIN_ID = "full_paired"
PLANAR_POLICIES = ("travel", "load", "loss")
_PROTOCOL_SHA256 = "17deec184cc16863e41d1212d084b7d943dfba8ca2d4a18740bb957953850fd2"
_MAX_PROTOCOL_BYTES = 64_000


class PlanarProtocolError(ValueError):
    """A planar protocol or its upstream scientific inputs failed validation."""


@dataclass(frozen=True, slots=True)
class PlanarProtocol:
    """Validated protocol and historical inputs for read-only study setup."""

    config: dict[str, Any]
    digest: str
    task_bank: dict[str, Any]
    evaluation: dict[str, Any]
    historical_domain: CommonQDomain
    full_domains: Mapping[str, CommonQDomain]

    def domain(self, case_id: str, domain_id: str) -> CommonQDomain:
        if case_id not in self.full_domains:
            raise PlanarProtocolError(f"unknown planar case {case_id}")
        if domain_id == HISTORICAL_DOMAIN_ID:
            return self.historical_domain
        if domain_id == FULL_DOMAIN_ID:
            return self.full_domains[case_id]
        raise PlanarProtocolError(f"unknown planar domain {domain_id}")


def _canonical_file(repo: Path, relative: Path) -> Path:
    path = repo / relative
    if path.resolve() != path or not path.is_file():
        raise PlanarProtocolError(f"missing or aliased planar input {relative}")
    return path


def _domain(record: Mapping[str, Any]) -> CommonQDomain:
    return CommonQDomain(tuple(record["lower"]), tuple(record["upper"]))


def _certified_domains(
    repo: Path, *, link_lengths: Sequence[float]
) -> tuple[dict[str, CommonQDomain], dict[str, list[dict[str, Any]]]]:
    """Intersect the two matched arm rectangles and check the identity control."""
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    domains: dict[str, CommonQDomain] = {}
    clipping: dict[str, list[dict[str, Any]]] = {}
    for mounted in realize_mounted_cases(registry):
        case_id = mounted.case.case_id
        arms = arms_for_realized(mounted, L1=link_lengths[0], L2=link_lengths[1])
        linkage = mounted.fourbar.certificate
        gearbox = mounted.gearbox.certificate
        lower = (
            max(float(linkage.output_lower[0]), float(gearbox.output_lower[0])),
            max(float(linkage.output_lower[1]), float(gearbox.output_lower[1])),
        )
        upper = (
            min(float(linkage.output_upper[0]), float(gearbox.output_upper[0])),
            min(float(linkage.output_upper[1]), float(gearbox.output_upper[1])),
        )
        domain = CommonQDomain(lower, upper)
        identity = arms["identity_on_shared_q"].branch.certificate
        if any(
            identity.output_lower[axis] > lower[axis]
            or identity.output_upper[axis] < upper[axis]
            for axis in range(2)
        ):
            raise PlanarProtocolError(f"identity misses paired range for {case_id}")
        domains[case_id] = domain
        clipping[case_id] = []
        for arm_id, cert in (("fourbar", linkage), ("span_matched_gearbox", gearbox)):
            for axis in range(2):
                if lower[axis] > cert.output_lower[axis]:
                    clipping[case_id].append(
                        {
                            "arm_id": arm_id,
                            "axis": axis,
                            "side": "lower",
                            "reason": "paired_certificate_intersection",
                        }
                    )
                if upper[axis] < cert.output_upper[axis]:
                    clipping[case_id].append(
                        {
                            "arm_id": arm_id,
                            "axis": axis,
                            "side": "upper",
                            "reason": "paired_certificate_intersection",
                        }
                    )
    return domains, clipping


def extend_axis(
    base_points: Sequence[float], lower: float, upper: float
) -> tuple[float, ...]:
    """Extend an ordered B axis using equal exterior subdivisions on each side."""
    base = tuple(base_points)
    if len(base) < 2 or not all(math.isfinite(v) for v in (*base, lower, upper)):
        raise PlanarProtocolError("the extension requires finite B and paired bounds")
    gaps = [right - left for left, right in zip(base, base[1:])]
    spacing = min(gaps)
    if spacing <= 0 or not lower <= base[0] < base[-1] <= upper:
        raise PlanarProtocolError("the extension must contain the increasing B axis")
    left_count = math.ceil((base[0] - lower) / spacing)
    right_count = math.ceil((upper - base[-1]) / spacing)
    left = tuple(
        lower + (base[0] - lower) * index / left_count for index in range(left_count)
    )
    right = tuple(
        base[-1] + (upper - base[-1]) * index / right_count
        for index in range(1, right_count)
    )
    upper_endpoint = (upper,) if right_count else ()
    return (*left, *base, *right, *upper_endpoint)


def _verify_matrix(config: Mapping[str, Any], task_bank: Mapping[str, Any]) -> None:
    matrix = config["matrix"]
    cases = task_bank["geometry"]["case_ids"]
    banks = {
        bank["bank_id"]: [row["task_id"] for row in bank["tasks"]]
        for bank in task_bank["banks"]
    }
    if (
        cases != sorted(cases)
        or len(set(cases)) != 17
        or matrix["case_ids"] != cases
        or tuple(banks) != BANK_IDS
        or any(len(set(ids)) != 64 for ids in banks.values())
        or tuple(matrix["arm_ids"]) != FROZEN_MECHANISM_IDS
        or tuple(matrix["domain_ids"]) != (HISTORICAL_DOMAIN_ID, FULL_DOMAIN_ID)
        or tuple(matrix["policy_ids"]) != PLANAR_POLICIES
    ):
        raise PlanarProtocolError("planar matrix differs from the pinned cases or arms")

    diagnostic_cases = [cases[0], cases[len(cases) // 2], cases[-1]]
    for scope, case_ids, n_per_bank in (
        ("smoke", diagnostic_cases, 2),
        ("calibration", diagnostic_cases, 4),
        ("deterministic", cases, 64),
    ):
        expected_ids = {bank: ids[:n_per_bank] for bank, ids in banks.items()}
        combinations = (
            len(case_ids)
            * len(banks)
            * n_per_bank
            * len(FROZEN_MECHANISM_IDS)
            * len(matrix["domain_ids"])
        )
        row = matrix["scopes"][scope]
        if (
            row["case_ids"] != case_ids
            or row["task_ids_by_bank"] != expected_ids
            or row["arm_task_domain_combinations"] != combinations
            or row["primary_route_attempts"] != combinations * len(PLANAR_POLICIES)
        ):
            raise PlanarProtocolError(f"frozen planar {scope} roster differs")


def load_planar_protocol(repo: Path) -> PlanarProtocol:
    """Authenticate P00 before any result directory is created or route is run."""
    repo = repo.absolute()
    path = _canonical_file(repo, PLANAR_PROTOCOL_REL)
    with path.open("rb") as stream:
        raw = stream.read(_MAX_PROTOCOL_BYTES + 1)
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) > _MAX_PROTOCOL_BYTES or digest != _PROTOCOL_SHA256:
        raise PlanarProtocolError("planar protocol differs from the frozen v1 bytes")
    config = read_json_text(raw.decode("utf-8"))
    if not isinstance(config, dict) or (
        config.get("schema_version") != PLANAR_PROTOCOL_SCHEMA
        or config.get("study_id") != PLANAR_STUDY_ID
    ):
        raise PlanarProtocolError("invalid planar protocol identity")

    upstream = config["upstream"]
    for name, expected in upstream["file_sha256"].items():
        if sha256_file(_canonical_file(repo, Path(name))) != expected:
            raise PlanarProtocolError(f"pinned planar input changed: {name}")
    tasks = load_integrated_task_bank(repo)
    evaluation = load_integrated_evaluation(repo)
    if (
        upstream["task_bank_digest"] != tasks["sha256"]
        or upstream["geometry_digest"] != tasks["geometry_digest"]
        or upstream["evaluation_digest"] != integrated_evaluation_digest(evaluation)
        or config["numerics"]["historical_planner"]
        != {
            field: evaluation[field]
            for field in ("grid_n", "edge_n_samples", "planning_resolution_status")
        }
    ):
        raise PlanarProtocolError("historical V4.6 task or evaluation identity changed")
    _verify_matrix(config, tasks)

    historical = _domain(tasks["geometry"]["required_q_domain"])
    domains, clipping = _certified_domains(repo, link_lengths=config["robot"]["links"])
    if (
        historical != _domain(config["domains"][HISTORICAL_DOMAIN_ID])
        or list(domains) != config["matrix"]["case_ids"]
        or clipping
        != {
            case: row["clipping"]
            for case, row in config["domains"][FULL_DOMAIN_ID]["cases"].items()
        }
        or domains
        != {
            case: _domain(row)
            for case, row in config["domains"][FULL_DOMAIN_ID]["cases"].items()
        }
        or any(
            not domain.contains(historical.lower)
            or not domain.contains(historical.upper)
            for domain in domains.values()
        )
    ):
        raise PlanarProtocolError(
            "physical boxes differ from the frozen mounted domains"
        )
    return PlanarProtocol(config, digest, tasks, evaluation, historical, domains)
