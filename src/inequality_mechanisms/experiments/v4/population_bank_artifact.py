"""Read and authenticate the frozen V4.7 geometry-only bank."""

from __future__ import annotations

import gzip
import hashlib
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from inequality_mechanisms.adapters.planar_2r_robot import (
    planar_2r_operating_branch_robot,
)
from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_motion import CommonQDomain
from inequality_mechanisms.experiments.v4.integrated_task_bank import (
    contains_closed_q_box,
    load_integrated_task_bank,
)
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    ACCEPTED_SIZE,
    OUTER_PAIR_CAP,
    allocate_population_pool,
    population_geometry_settings,
)
from inequality_mechanisms.mechanisms.operating_branch import OperatingBranch

POPULATION_GEOMETRY_BANK_REL = Path(
    "configs/v4/paired_population_geometry_bank_v1.json.gz"
)
MAX_POPULATION_BANK_COMPRESSED_BYTES = 90_000_000
_MAX_POPULATION_BANK_RAW_BYTES = 512_000_000
_BANK_FIELDS = {
    "schema_version",
    "source_revision",
    "task_bank_digest",
    "required_q_domain",
    "settings",
    "proposal_ledger",
    "pairs",
    "strata",
    "sha256",
}
_BRANCH_ROLES = set(FROZEN_MECHANISM_IDS)


class PopulationBankArtifactError(ValueError):
    """The retained population geometry cannot be authenticated."""


def population_geometry_bank_digest(bank: Mapping[str, Any]) -> str:
    payload = {key: value for key, value in bank.items() if key != "sha256"}
    return hashlib.sha256(strict_json(payload, indent=None).encode("utf-8")).hexdigest()


def load_population_geometry_bank(
    repo_root: Path = CANONICAL_REPO_ROOT,
) -> dict[str, Any]:
    """Validate the immutable geometry bank against the committed task bank."""
    path = repo_root / POPULATION_GEOMETRY_BANK_REL
    sha256_file(path, max_bytes=MAX_POPULATION_BANK_COMPRESSED_BYTES)
    with gzip.open(path, "rb") as stream:
        raw = stream.read(_MAX_POPULATION_BANK_RAW_BYTES + 1)
    if len(raw) > _MAX_POPULATION_BANK_RAW_BYTES:
        raise PopulationBankArtifactError(
            "the population geometry bank exceeds its raw byte ceiling"
        )
    payload = read_json_text(raw.decode("utf-8"))
    if not isinstance(payload, dict):
        raise PopulationBankArtifactError("population geometry bank must be an object")
    validate_population_geometry_bank(
        payload, task_bank=load_integrated_task_bank(repo_root)
    )
    return payload


def _index_proposals(bank: Mapping[str, Any]) -> dict[int, Mapping[str, Any]]:
    ledger = bank["proposal_ledger"]
    if (
        not isinstance(ledger, list)
        or not ACCEPTED_SIZE <= len(ledger) <= OUTER_PAIR_CAP
    ):
        raise PopulationBankArtifactError("population proposal ledger size is invalid")
    accepted: dict[int, Mapping[str, Any]] = {}
    for index, row in enumerate(ledger):
        if row["proposal_index"] != index or len(row["axis_proposals"]) != 2:
            raise PopulationBankArtifactError(
                "population proposal order or axis count changed"
            )
        if row["disposition"] == "accepted_pair":
            accepted[index] = row
    if len(accepted) != ACCEPTED_SIZE or max(accepted) != len(ledger) - 1:
        raise PopulationBankArtifactError(
            "population must stop at exactly the 256th accepted proposal"
        )
    return accepted


def validate_population_geometry_bank(
    bank: Mapping[str, Any], *, task_bank: Mapping[str, Any]
) -> None:
    """Check the closed geometry identity and deduplication of each accepted pair."""
    if (
        set(bank) != _BANK_FIELDS
        or bank["schema_version"] != "v4.7.paired_population_geometry_bank.v1"
    ):
        raise PopulationBankArtifactError("population geometry bank schema mismatch")
    revision = bank["source_revision"]
    if (
        not isinstance(revision, str)
        or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", revision) is None
    ):
        raise PopulationBankArtifactError(
            "population geometry source revision is invalid"
        )
    if bank["sha256"] != population_geometry_bank_digest(bank):
        raise PopulationBankArtifactError("population geometry bank digest mismatch")
    expected_domain = task_bank["geometry"]["required_q_domain"]
    if (
        bank["task_bank_digest"] != task_bank["sha256"]
        or bank["required_q_domain"] != expected_domain
    ):
        raise PopulationBankArtifactError(
            "population geometry does not consume the exact V4.6 bank/domain"
        )
    if strict_json(bank["settings"]) != strict_json(population_geometry_settings()):
        raise PopulationBankArtifactError(
            "population proposal or certification settings changed"
        )
    accepted = _index_proposals(bank)
    if [pair["proposal_index"] for pair in bank["pairs"]] != list(accepted):
        raise PopulationBankArtifactError(
            "accepted pair records differ from the proposal ledger"
        )
    identities: set[str] = set()
    axes: set[str] = set()
    for pair in bank["pairs"]:
        proposal = accepted[pair["proposal_index"]]
        axis_ids = pair["axis_ids"]
        if (
            len(axis_ids) != 2
            or len(set(axis_ids)) != 2
            or any(axis in axes for axis in axis_ids)
        ):
            raise PopulationBankArtifactError("a retained axis is reused or duplicated")
        if pair["pair_id"] in identities:
            raise PopulationBankArtifactError("a retained mechanism pair is reused")
        if pair["pair_id"] != proposal["pair_id"] or axis_ids != proposal["axis_ids"]:
            raise PopulationBankArtifactError(
                "accepted pair identity differs from its proposal"
            )
        if set(pair["branches"]) != _BRANCH_ROLES:
            raise PopulationBankArtifactError(
                "missing branch control in accepted mechanism geometry"
            )
        for branch in pair["branches"].values():
            cert = branch["certificate"]
            if not contains_closed_q_box(
                cert["output_lower"],
                cert["output_upper"],
                expected_domain["lower"],
                expected_domain["upper"],
            ):
                raise PopulationBankArtifactError(
                    "an accepted branch certificate fails closed-B coverage"
                )
        identities.add(pair["pair_id"])
        axes.update(axis_ids)
    if bank["strata"] != allocate_population_pool(bank["pairs"]):
        raise PopulationBankArtifactError(
            "population allocation differs from the frozen geometry rule"
        )


def restore_population_arms(
    pair: Mapping[str, Any], *, domain: CommonQDomain
) -> dict[str, AtlasArm]:
    """Restore all three exact certified branches for one physical task group."""
    if set(pair["branches"]) != _BRANCH_ROLES:
        raise PopulationBankArtifactError(
            "missing branch control in accepted mechanism geometry"
        )
    arms: dict[str, AtlasArm] = {}
    for name in FROZEN_MECHANISM_IDS:
        branch = OperatingBranch.from_dict(pair["branches"][name])
        cert = branch.certificate
        if not contains_closed_q_box(
            cert.output_lower, cert.output_upper, domain.lower, domain.upper
        ):
            raise PopulationBankArtifactError("retained branch fails closed-B coverage")
        if name == "fourbar" and branch.selector.get("mounting_application_count") != 1:
            raise PopulationBankArtifactError(
                "retained four-bar must record one Q mount"
            )
        arms[name] = AtlasArm(
            mechanism_id=name,
            branch=branch,
            robot=planar_2r_operating_branch_robot(branch),
            provenance={"pair_id": str(pair["pair_id"]), "branch_id": branch.branch_id},
        )
    return arms
