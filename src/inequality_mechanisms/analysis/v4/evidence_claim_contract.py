"""Prospective V4.8 evidence, source-record, and claim-ledger contract.

This module is deliberately transport-only.  It names every prerequisite
result root and the only scientific role that root may play.  Filesystem,
manifest, Git, estimator, and claim checks live in the independent audit
module; keeping the profile table here prevents a report renderer from
silently promoting a smoke or an incomplete campaign.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from inequality_mechanisms.audits.v4_4_artifact import strict_json

EVIDENCE_INVENTORY_SCHEMA = "v4.8.evidence_inventory.v1"
VERIFICATION_RECORD_SCHEMA = "v4.8.evidence_verification_record.v1"
CLAIM_SOURCE_CATALOG_SCHEMA = "v4.8.claim_source_catalog.v1"
CLAIM_LEDGER_SCHEMA = "v4.8.claim_ledger.v1"

EvidenceClass = Literal[
    "historical_retained",
    "corrected_deterministic",
    "population_confirmation",
    "proposed_unavailable",
]
CompletionStatus = Literal[
    "historical",
    "verified_complete",
    "pending",
    "incomplete_execution",
    "blocked",
]
ClaimEligibility = Literal[
    "historical_context",
    "validation_only",
    "deterministic_context",
    "population_confirmation",
    "none",
]

_HEX_DIGEST = re.compile(r"[0-9a-f]{64}")
_CLAIM_ID = re.compile(r"v4_8_[a-z0-9][a-z0-9_.-]*")


class V4_8EvidenceContractError(ValueError):
    """The prospective V4.8 inventory or claim contract is invalid."""


@dataclass(frozen=True, slots=True)
class EvidenceProfile:
    """One exact prerequisite root and its maximum allowed scientific role."""

    stage_id: str
    registered_root: str
    evidence_class: EvidenceClass
    evidence_role: str
    complete_claim_eligibility: ClaimEligibility

    @property
    def evidence_id(self) -> str:
        return evidence_identity(self.stage_id, self.registered_root)

    def to_dict(self) -> dict[str, str]:
        return {
            "evidence_id": self.evidence_id,
            "stage_id": self.stage_id,
            "registered_root": self.registered_root,
            "evidence_class": self.evidence_class,
            "evidence_role": self.evidence_role,
            "complete_claim_eligibility": self.complete_claim_eligibility,
        }


_PREREQUISITE_PROFILES = (
    EvidenceProfile(
        "V4.4",
        "results/v4_review/v4_4_velocity_atlas_corrective",
        "corrected_deterministic",
        "corrected_atlas",
        "deterministic_context",
    ),
    EvidenceProfile(
        "V4.4",
        "results/v4_review/v4_4_velocity_tracking_smoke",
        "corrected_deterministic",
        "tracking_smoke",
        "validation_only",
    ),
    EvidenceProfile(
        "V4.4",
        "results/v4_review/v4_4_velocity_tracking_study",
        "corrected_deterministic",
        "tracking_study",
        "deterministic_context",
    ),
    EvidenceProfile(
        "V4.5",
        "results/v4_review/v4_5_potential_flow_smoke",
        "corrected_deterministic",
        "flow_smoke",
        "validation_only",
    ),
    EvidenceProfile(
        "V4.5",
        "results/v4_review/v4_5_potential_flow",
        "corrected_deterministic",
        "flow_study",
        "deterministic_context",
    ),
    EvidenceProfile(
        "V4.6",
        "results/v4_review/v4_6_integrated_application_smoke",
        "corrected_deterministic",
        "integrated_smoke",
        "validation_only",
    ),
    EvidenceProfile(
        "V4.6",
        "results/v4_review/v4_6_integrated_application_study",
        "corrected_deterministic",
        "integrated_study",
        "deterministic_context",
    ),
    EvidenceProfile(
        "V4.7",
        "results/v4_review/v4_7_paired_population_corrective",
        "population_confirmation",
        "paired_population_and_confirmation",
        "population_confirmation",
    ),
)

PREREQUISITE_PROFILES = tuple(_PREREQUISITE_PROFILES)
PREREQUISITE_ROOTS = tuple(item.registered_root for item in PREREQUISITE_PROFILES)

CLAIM_DISPOSITIONS = {
    "supported",
    "qualified",
    "inconclusive",
    "contradicted",
    "not_tested",
}
CLAIM_FAMILIES = {
    "planning_effect",
    "tracking_effect",
    "force_effect",
    "flow_effect",
    "task_dependence",
    "descriptor_relationship",
    "tradeoff",
}
CLAIM_SCOPE_FIELDS = {
    "robot",
    "population",
    "task_mode",
    "bank_ids",
    "cohorts",
    "columns",
    "policy_ids",
    "metric_ids",
    "comparison",
}
CLAIM_FIELDS = {
    "claim_id",
    "claim_sha256",
    "text",
    "claim_family",
    "scope",
    "estimand",
    "evidence",
    "uncertainty",
    "confirmation",
    "disposition",
    "limitations",
}


def canonical_digest(value: Any) -> str:
    """Return a finite canonical-JSON SHA-256."""
    return hashlib.sha256(strict_json(value, indent=None).encode("utf-8")).hexdigest()


def evidence_identity(stage_id: str, registered_root: str) -> str:
    """Derive an identity that cannot alias another stage or root."""
    if not stage_id or not registered_root:
        raise V4_8EvidenceContractError("evidence stage and root are required")
    identity = {"stage_id": stage_id, "root": registered_root}
    return f"evidence::{canonical_digest(identity)}"


def source_identity(
    *,
    evidence_id: str,
    relative_path: str,
    record_kind: str,
    selector: Mapping[str, Any],
) -> str:
    """Derive one stable source-record identity from its exact selector."""
    if not evidence_id or not relative_path or not record_kind:
        raise V4_8EvidenceContractError("claim source identity is incomplete")
    identity = {
        "evidence_id": evidence_id,
        "relative_path": relative_path,
        "record_kind": record_kind,
        "selector": selector,
    }
    return f"source::{canonical_digest(identity)}"


def prerequisite_profiles(mission: Mapping[str, Any]) -> tuple[EvidenceProfile, ...]:
    """Require the mission's V4.4--V4.7 roots to match the accepted table exactly."""
    stages = mission.get("stages")
    if not isinstance(stages, Sequence) or isinstance(stages, (str, bytes)):
        raise V4_8EvidenceContractError("mission stages are missing")
    indexed: dict[str, tuple[str, ...]] = {}
    for stage in stages:
        if not isinstance(stage, Mapping):
            raise V4_8EvidenceContractError("mission stage must be an object")
        stage_id = stage.get("id")
        roots = stage.get("result_roots")
        if (
            not isinstance(stage_id, str)
            or not isinstance(roots, Sequence)
            or isinstance(roots, (str, bytes))
            or any(not isinstance(root, str) for root in roots)
        ):
            raise V4_8EvidenceContractError("mission stage roots are invalid")
        indexed[stage_id] = tuple(roots)
    expected: dict[str, tuple[str, ...]] = {}
    for profile in PREREQUISITE_PROFILES:
        expected.setdefault(profile.stage_id, ())
        expected[profile.stage_id] += (profile.registered_root,)
    for stage_id, roots in expected.items():
        if indexed.get(stage_id) != roots:
            raise V4_8EvidenceContractError(
                f"mission prerequisite roots changed for {stage_id}"
            )
    if indexed.get("V4.8") != ("results/v4_review/v4_8_trade_space_closeout",):
        raise V4_8EvidenceContractError("V4.8 closeout root changed")
    return PREREQUISITE_PROFILES


def completed_eligibility(
    profile: EvidenceProfile, completion_status: CompletionStatus
) -> ClaimEligibility:
    """Never allow a historical, pending, incomplete, or blocked row to escalate."""
    if completion_status == "historical":
        return "historical_context"
    if completion_status != "verified_complete":
        return "none"
    return profile.complete_claim_eligibility


def validate_claim_id(value: Any) -> str:
    if not isinstance(value, str) or _CLAIM_ID.fullmatch(value) is None:
        raise V4_8EvidenceContractError("claim ID is not canonical")
    return value


def claim_with_digest(body: Mapping[str, Any]) -> dict[str, Any]:
    """Add the claim digest after checking its prospective top-level shape."""
    if set(body) != CLAIM_FIELDS - {"claim_sha256"}:
        raise V4_8EvidenceContractError("claim fields differ from the frozen schema")
    validate_claim_id(body.get("claim_id"))
    if body.get("disposition") not in CLAIM_DISPOSITIONS:
        raise V4_8EvidenceContractError("claim disposition is invalid")
    return {**body, "claim_sha256": canonical_digest(body)}


def claim_ledger(
    claims: Sequence[Mapping[str, Any]],
    *,
    evidence_inventory_digest: str,
    source_catalog_digest: str,
) -> dict[str, Any]:
    """Build a content-addressed ledger; semantic checks remain independent."""
    if (
        _HEX_DIGEST.fullmatch(evidence_inventory_digest) is None
        or _HEX_DIGEST.fullmatch(source_catalog_digest) is None
    ):
        raise V4_8EvidenceContractError("claim ledger dependency digest is invalid")
    retained = [dict(item) for item in claims]
    claim_ids = [validate_claim_id(item.get("claim_id")) for item in retained]
    if not retained or len(set(claim_ids)) != len(claim_ids):
        raise V4_8EvidenceContractError("claim ledger must be nonempty and unique")
    for item in retained:
        if set(item) != CLAIM_FIELDS:
            raise V4_8EvidenceContractError("claim ledger row fields changed")
        expected = canonical_digest(
            {key: value for key, value in item.items() if key != "claim_sha256"}
        )
        if item.get("claim_sha256") != expected:
            raise V4_8EvidenceContractError("claim digest changed")
    body = {
        "schema_version": CLAIM_LEDGER_SCHEMA,
        "evidence_inventory_digest": evidence_inventory_digest,
        "source_catalog_digest": source_catalog_digest,
        "claims": retained,
    }
    return {**body, "sha256": canonical_digest(body)}


__all__ = [
    "CLAIM_DISPOSITIONS",
    "CLAIM_FIELDS",
    "CLAIM_FAMILIES",
    "CLAIM_LEDGER_SCHEMA",
    "CLAIM_SCOPE_FIELDS",
    "CLAIM_SOURCE_CATALOG_SCHEMA",
    "EVIDENCE_INVENTORY_SCHEMA",
    "EvidenceProfile",
    "PREREQUISITE_PROFILES",
    "PREREQUISITE_ROOTS",
    "V4_8EvidenceContractError",
    "VERIFICATION_RECORD_SCHEMA",
    "canonical_digest",
    "claim_ledger",
    "claim_with_digest",
    "completed_eligibility",
    "evidence_identity",
    "prerequisite_profiles",
    "source_identity",
    "validate_claim_id",
]
