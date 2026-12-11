"""Deterministic V4.8 trade-space readout and scientific figures.

This module renders only explicit, independently validated summary rows. It
does not read raw packages, select examples, pool cohorts, convert units, fit a
model, or derive a universal mechanism score. Package-level verification is
responsible for resolving each retained source record against its manifest.
For V4.7, the source-record digest binds the authenticated combined canonical
slice ``{estimand, policy_status}``, never an estimand-only projection.
"""

from __future__ import annotations

import hashlib
import html
import math
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from pathlib import Path, PurePosixPath
from typing import Any

from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TRADE_SPACE_AXES,
    trade_space_denominators,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.metrics.static_wrench import WrenchStateStatus
from inequality_mechanisms.metrics.velocity import VelocityStateStatus

SUMMARY_ROW_SCHEMA = "v4.8.trade_space.summary_row.v1"
REPRESENTATIVE_EXAMPLE_SCHEMA = "v4.8.trade_space.representative_example.v1"
READOUT_SCHEMA = "v4.8.trade_space.readout.v1"
INTEGRATED_COMPARISON_CATALOG_SCHEMA = "v4.8.integrated_trade_space.figure_catalog.v1"

EXECUTION_STATUSES = ("ready_for_review", "incomplete_execution", "blocked")
STAGE_IDS = ("V4.4", "V4.5", "V4.6", "V4.7")
COLUMN_IDS = ("planning", "tracking", "force", "flow")
EVIDENCE_CLASSES = (
    "historical_retained",
    "corrected_deterministic",
    "population_confirmation",
    "proposed_unavailable",
)
COMPLETION_STATUSES = (
    "verified_complete",
    "historical",
    "incomplete_execution",
    "blocked",
    "pending",
)
CLAIM_ELIGIBILITIES = (
    "historical_context",
    "validation_only",
    "deterministic_context",
    "population_confirmation",
    "none",
)
DISPOSITIONS = (
    "supported",
    "qualified",
    "inconclusive",
    "contradicted",
    "not_tested",
)
FAVORABLE_DIRECTIONS = ("higher", "lower", "descriptive")
EXAMPLE_SELECTION_RULES = {
    "identity_control": "identity_control",
    "stratum_median": "median_mechanism_in_preoutcome_stratum_tie_stable_id",
    "largest_absolute_paired_effect": ("largest_absolute_paired_effect_tie_stable_id"),
    "failure_or_resolution_sensitive": (
        "singularity_failure_or_resolution_sensitive_family_tie_stable_id"
    ),
}

_SHA256 = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_CLAIM_ID = re.compile(r"v4_8_[a-z0-9][a-z0-9_.-]*")
_SOURCE_FIELDS = {
    "stage_id",
    "evidence_id",
    "registered_root",
    "files_digest",
    "generation_source_revision",
    "verifier_source_revision",
    "evidence_commit_revision",
    "relative_path",
    "source_record_id",
    "source_record_sha256",
    "claim_id",
    "claim_sha256",
}
_ROW_FIELDS = {
    "schema_version",
    "row_id",
    "source_identity",
    "evidence_class",
    "completion_status",
    "claim_eligibility",
    "required_for_review",
    "scope",
    "metric_label",
    "estimate",
    "favorable_direction",
    "uncertainty",
    "denominators",
    "coverage",
    "disposition",
    "limitations",
    "exact_ids",
    "is_primary",
    "display_bounds",
}
_SCOPE_FIELDS = {"column", "bank", "cohort", "policy", "metric", "unit"}
_DENOMINATOR_FIELDS = {
    "intended",
    "attempted",
    "eligible",
    "defined",
    "successful",
    "failed",
    "missing",
}
_COVERAGE_FIELDS = {
    "status",
    "label",
    "available_pair_count",
    "effective_task_weight",
}
_UNCERTAINTY_FIELDS = {"kind", "label", "lower", "upper"}
_EXACT_ID_FIELDS = {"task_ids", "case_ids", "pair_ids", "mechanism_ids"}
_EXAMPLE_FIELDS = {
    "schema_version",
    "example_id",
    "role",
    "selection_rule",
    "label",
    "summary_row_ids",
    "source_record_ids",
    "task_ids",
    "case_ids",
    "pair_ids",
    "mechanism_ids",
    "stratum",
    "metric_id",
    "status",
    "interpretation",
}
_CLOSEOUT_IDENTITY_FIELDS = {
    "renderer_source_revision",
    "evidence_inventory_sha256",
    "claim_ledger_sha256",
}
_INTEGRATED_ROW_FIELDS = {
    "schema_version",
    "bank_id",
    "task_id",
    "case_id",
    "arm_id",
    "task_weight",
    "task_bank_digest",
    "config_digest",
    "policies",
    "witness",
    "physical_status",
    "metrics",
    "partial_tracking_metrics",
    "partial_flow_metrics",
    "tracking_reference",
}
_INTEGRATED_OPTIONAL_ROW_FIELDS = {"raw_shard"}
_INTEGRATED_PHYSICAL_STATUS_FIELDS = {"velocity", "force"}
_INTEGRATED_VELOCITY_STATUSES = frozenset(
    status.value for status in VelocityStateStatus
)
_INTEGRATED_FORCE_STATUSES = frozenset(status.value for status in WrenchStateStatus)
_INTEGRATED_PHYSICAL_WITNESS_ATOL = 1e-9
_INTEGRATED_METRIC_FIELDS = {
    "value",
    "unit",
    "favorable_direction",
    "status",
    "source_trial_id",
}
_INTEGRATED_POLICY_CONTRACT = {
    "planning": "dijkstra",
    "tracking": "dls_0_05_uniform_scale",
    "force": "unit_task_direction",
    "flow": "u_euclidean",
}
_INTEGRATED_METRIC_CONTRACT = {
    "actuator_travel": ("rad", "lower"),
    "tracking_requested_peak": ("fraction_of_unit_rate_box", "lower"),
    "tracking_cartesian_rms": ("link_length_unit", "lower"),
    "directional_force_capacity": (
        "unit_actuator_effort_per_link_length",
        "higher",
    ),
    "directional_ray_speed": (
        "link_length_unit_per_policy_second",
        "higher",
    ),
    "flow_convergence_time": ("policy_second", "lower"),
    "flow_actuator_travel": ("rad", "lower"),
}
# Presentation-only spellings keep the exact metric IDs and unit contracts in the
# catalog while making the two-dimensional figures readable at review scale.
_INTEGRATED_METRIC_DISPLAY = {
    "actuator_travel": ("Actuator travel", "rad"),
    "tracking_requested_peak": (
        "Peak requested rate utilization",
        "fraction of unit-rate box",
    ),
    "tracking_cartesian_rms": (
        "Cartesian tracking RMS error",
        "link-length unit",
    ),
    "directional_force_capacity": (
        "Directional force capacity",
        "unit actuator effort / link length",
    ),
    "directional_ray_speed": (
        "Directional ray speed",
        "link length / policy second",
    ),
    "flow_convergence_time": ("Flow convergence time", "policy second"),
    "flow_actuator_travel": ("Flow actuator travel", "rad"),
}
_ARM_STYLE = {
    "fourbar": ("#2563eb", "o"),
    "span_matched_gearbox": ("#dc2626", "s"),
    "identity_on_shared_q": ("#15803d", "^"),
}

NO_UNIVERSAL_LEADERBOARD = (
    "No universal leaderboard or combined score is defined. Each panel retains "
    "its physical metric, unit, bank, cohort, policy, denominator, uncertainty, "
    "and typed missingness."
)


class TradeSpaceCloseoutError(ValueError):
    """A V4.8 summary row or presentation contract is invalid."""


def _digest(value: Any) -> str:
    try:
        encoded = strict_json(value, indent=None).encode("utf-8")
    except ValueError as exc:
        raise TradeSpaceCloseoutError(
            "trade-space presentation requires finite canonical JSON"
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


def _text(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TradeSpaceCloseoutError(f"{label} must be a nonempty string")
    return value


def _finite(value: Any, *, label: str) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        raise TradeSpaceCloseoutError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise TradeSpaceCloseoutError(f"{label} must be finite")
    return result


def _finite_or_none(value: Any, *, label: str) -> float | None:
    return None if value is None else _finite(value, label=label)


def _nonnegative_int(value: Any, *, label: str) -> int:
    if type(value) is not int or value < 0:
        raise TradeSpaceCloseoutError(f"{label} must be a nonnegative integer")
    return value


def _canonical_relative_path(value: Any, *, label: str) -> str:
    text = _text(value, label=label)
    if "\\" in text:
        raise TradeSpaceCloseoutError(f"{label} must use canonical POSIX separators")
    path = PurePosixPath(text)
    if (
        path.is_absolute()
        or text == "."
        or text != path.as_posix()
        or any(part in ("", ".", "..") for part in path.parts)
    ):
        raise TradeSpaceCloseoutError(
            f"{label} must be a normalized repository-relative path"
        )
    return text


def _string_ids(value: Any, *, label: str) -> list[str]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise TradeSpaceCloseoutError(f"{label} must be a sequence")
    output = [_text(item, label=f"{label} item") for item in value]
    if len(set(output)) != len(output):
        raise TradeSpaceCloseoutError(f"{label} contains duplicate identities")
    return sorted(output)


def _source_identity(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _SOURCE_FIELDS:
        raise TradeSpaceCloseoutError("summary-row source identity fields changed")
    stage_id = _text(value["stage_id"], label="source stage ID")
    if stage_id not in STAGE_IDS:
        raise TradeSpaceCloseoutError("summary row has an unsupported V4 stage")
    output: dict[str, Any] = {
        "stage_id": stage_id,
        "evidence_id": _text(value["evidence_id"], label="evidence ID"),
        "registered_root": _canonical_relative_path(
            value["registered_root"], label="registered evidence root"
        ),
        "relative_path": _canonical_relative_path(
            value["relative_path"], label="source relative path"
        ),
        "source_record_id": _text(value["source_record_id"], label="source record ID"),
    }
    for field in (
        "generation_source_revision",
        "verifier_source_revision",
        "evidence_commit_revision",
    ):
        item = _text(value[field], label=field)
        if _REVISION.fullmatch(item) is None:
            raise TradeSpaceCloseoutError(f"{field} is not a full revision")
        output[field] = item
    for field in ("files_digest", "source_record_sha256"):
        item = _text(value[field], label=field)
        if _SHA256.fullmatch(item) is None:
            raise TradeSpaceCloseoutError(f"{field} is not a SHA-256")
        output[field] = item
    claim_id = value["claim_id"]
    claim_sha = value["claim_sha256"]
    if (claim_id is None) != (claim_sha is None):
        raise TradeSpaceCloseoutError(
            "claim ID and claim digest must both be present or both be null"
        )
    if claim_id is None:
        output["claim_id"] = None
        output["claim_sha256"] = None
    else:
        output["claim_id"] = _text(claim_id, label="claim ID")
        if _CLAIM_ID.fullmatch(output["claim_id"]) is None:
            raise TradeSpaceCloseoutError("claim ID is not canonical")
        digest = _text(claim_sha, label="claim SHA-256")
        if _SHA256.fullmatch(digest) is None:
            raise TradeSpaceCloseoutError("claim digest is not a SHA-256")
        output["claim_sha256"] = digest
    return output


def _scope(value: Any) -> dict[str, str | None]:
    if not isinstance(value, Mapping) or set(value) != _SCOPE_FIELDS:
        raise TradeSpaceCloseoutError("summary-row scope fields changed")
    output: dict[str, str | None] = {}
    for field in ("column", "bank", "cohort", "policy", "metric"):
        output[field] = _text(value[field], label=f"scope {field}")
    if output["column"] not in COLUMN_IDS:
        raise TradeSpaceCloseoutError("summary row has an unsupported column")
    unit = value["unit"]
    output["unit"] = None if unit is None else _text(unit, label="scope unit")
    return output


def _denominators(value: Any) -> dict[str, int]:
    if not isinstance(value, Mapping) or set(value) != _DENOMINATOR_FIELDS:
        raise TradeSpaceCloseoutError("summary-row denominator fields changed")
    output = {
        field: _nonnegative_int(value[field], label=f"denominator {field}")
        for field in sorted(_DENOMINATOR_FIELDS)
    }
    if output["attempted"] + output["missing"] != output["intended"]:
        raise TradeSpaceCloseoutError(
            "attempted plus missing must equal the intended denominator"
        )
    if output["successful"] + output["failed"] != output["attempted"]:
        raise TradeSpaceCloseoutError(
            "successful plus failed must equal the attempted denominator"
        )
    if output["eligible"] > output["attempted"]:
        raise TradeSpaceCloseoutError("eligible count exceeds attempted count")
    if output["defined"] > output["eligible"]:
        raise TradeSpaceCloseoutError("defined count exceeds eligible count")
    return output


def _coverage(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _COVERAGE_FIELDS:
        raise TradeSpaceCloseoutError("summary-row coverage fields changed")
    available = value["available_pair_count"]
    weight = value["effective_task_weight"]
    effective_weight = (
        None if weight is None else _finite(weight, label="effective task weight")
    )
    if effective_weight is not None and effective_weight < 0.0:
        raise TradeSpaceCloseoutError("effective task weight cannot be negative")
    result = {
        "status": _text(value["status"], label="coverage status"),
        "label": _text(value["label"], label="coverage label"),
        "available_pair_count": (
            None
            if available is None
            else _nonnegative_int(available, label="available pair count")
        ),
        "effective_task_weight": effective_weight,
    }
    return result


def _uncertainty(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _UNCERTAINTY_FIELDS:
        raise TradeSpaceCloseoutError("summary-row uncertainty fields changed")
    lower = _finite_or_none(value["lower"], label="uncertainty lower bound")
    upper = _finite_or_none(value["upper"], label="uncertainty upper bound")
    if (lower is None) != (upper is None):
        raise TradeSpaceCloseoutError(
            "uncertainty bounds must both be present or both be null"
        )
    if lower is not None and upper is not None and lower > upper:
        raise TradeSpaceCloseoutError("uncertainty bounds are reversed")
    kind = _text(value["kind"], label="uncertainty kind")
    if kind == "none" and lower is not None:
        raise TradeSpaceCloseoutError("uncertainty kind none cannot retain bounds")
    return {
        "kind": kind,
        "label": _text(value["label"], label="uncertainty label"),
        "lower": lower,
        "upper": upper,
    }


def _exact_ids(value: Any) -> dict[str, list[str]]:
    if not isinstance(value, Mapping) or set(value) != _EXACT_ID_FIELDS:
        raise TradeSpaceCloseoutError("summary-row exact identity fields changed")
    return {
        field: _string_ids(value[field], label=f"exact {field}")
        for field in sorted(_EXACT_ID_FIELDS)
    }


def _display_bounds(
    value: Any, *, estimate: float | None, uncertainty: Mapping[str, Any]
) -> dict[str, float] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping) or set(value) != {"lower", "upper"}:
        raise TradeSpaceCloseoutError("display bounds must have lower and upper")
    lower = _finite(value["lower"], label="display lower bound")
    upper = _finite(value["upper"], label="display upper bound")
    if lower >= upper:
        raise TradeSpaceCloseoutError("display bounds must be strictly increasing")
    displayed = [
        item
        for item in (estimate, uncertainty["lower"], uncertainty["upper"])
        if item is not None
    ]
    if any(float(item) < lower or float(item) > upper for item in displayed):
        raise TradeSpaceCloseoutError(
            "display bounds cannot silently clip an estimate or uncertainty bound"
        )
    return {"lower": lower, "upper": upper}


def _validate_row(value: Mapping[str, Any]) -> dict[str, Any]:
    if set(value) != _ROW_FIELDS or value.get("schema_version") != SUMMARY_ROW_SCHEMA:
        raise TradeSpaceCloseoutError("trade-space summary-row schema changed")
    row_id = _text(value["row_id"], label="summary row ID")
    source = _source_identity(value["source_identity"])
    evidence_class = _text(value["evidence_class"], label="evidence class")
    completion = _text(value["completion_status"], label="completion status")
    eligibility = _text(value["claim_eligibility"], label="claim eligibility")
    disposition = _text(value["disposition"], label="claim disposition")
    favorable = _text(value["favorable_direction"], label="favorable direction")
    if evidence_class not in EVIDENCE_CLASSES:
        raise TradeSpaceCloseoutError("summary row has an unsupported evidence class")
    if completion not in COMPLETION_STATUSES:
        raise TradeSpaceCloseoutError(
            "summary row has an unsupported completion status"
        )
    if eligibility not in CLAIM_ELIGIBILITIES:
        raise TradeSpaceCloseoutError("summary row has invalid claim eligibility")
    if disposition not in DISPOSITIONS:
        raise TradeSpaceCloseoutError("summary row has an invalid disposition")
    if favorable not in FAVORABLE_DIRECTIONS:
        raise TradeSpaceCloseoutError("summary row has invalid metric direction")
    required = value["required_for_review"]
    primary = value["is_primary"]
    if type(required) is not bool or type(primary) is not bool:
        raise TradeSpaceCloseoutError(
            "required-for-review and primary flags must be booleans"
        )
    scope = _scope(value["scope"])
    estimate = _finite_or_none(value["estimate"], label="summary estimate")
    uncertainty = _uncertainty(value["uncertainty"])
    denominators = _denominators(value["denominators"])
    coverage = _coverage(value["coverage"])
    exact_ids = _exact_ids(value["exact_ids"])
    limitations = _string_ids(value["limitations"], label="limitations")
    display_bounds = _display_bounds(
        value["display_bounds"], estimate=estimate, uncertainty=uncertainty
    )
    claim_present = source["claim_id"] is not None
    if source["stage_id"] == "V4.7" and evidence_class not in (
        "population_confirmation",
        "historical_retained",
        "proposed_unavailable",
    ):
        raise TradeSpaceCloseoutError(
            "V4.7 presentation rows must retain population-confirmation evidence class"
        )
    if source["stage_id"] != "V4.7" and evidence_class == "population_confirmation":
        raise TradeSpaceCloseoutError(
            "population-confirmation evidence cannot be relabeled as V4.4--V4.6"
        )
    if eligibility == "population_confirmation":
        if completion != "verified_complete" or not claim_present:
            raise TradeSpaceCloseoutError(
                "population-confirmation rows require verified evidence and a "
                "claim digest"
            )
        if evidence_class != "population_confirmation":
            raise TradeSpaceCloseoutError(
                "population-confirmation eligibility requires population evidence"
            )
    if evidence_class == "population_confirmation" and not claim_present:
        raise TradeSpaceCloseoutError(
            "population and confirmation rows require their frozen claim digest"
        )
    if eligibility == "deterministic_context":
        if evidence_class != "corrected_deterministic":
            raise TradeSpaceCloseoutError(
                "deterministic context must use corrected deterministic evidence"
            )
        if completion != "verified_complete":
            raise TradeSpaceCloseoutError(
                "deterministic context must be verified complete"
            )
    if eligibility == "validation_only" and (
        evidence_class != "corrected_deterministic" or completion != "verified_complete"
    ):
        raise TradeSpaceCloseoutError(
            "validation-only evidence must be corrected and verified"
        )
    if evidence_class == "historical_retained" and (
        eligibility != "historical_context" or completion != "historical"
    ):
        raise TradeSpaceCloseoutError(
            "historical evidence must remain historical context"
        )
    if evidence_class == "historical_retained" and disposition not in (
        "qualified",
        "inconclusive",
        "not_tested",
    ):
        raise TradeSpaceCloseoutError(
            "historical context cannot support or contradict a current claim"
        )
    if evidence_class == "proposed_unavailable" and eligibility != "none":
        raise TradeSpaceCloseoutError("unavailable evidence cannot support a claim")
    if completion in ("pending", "incomplete_execution", "blocked") and (
        eligibility != "none"
    ):
        raise TradeSpaceCloseoutError(
            "unfinished evidence must retain claim eligibility none"
        )
    if completion not in ("verified_complete", "historical") and estimate is not None:
        raise TradeSpaceCloseoutError(
            "incomplete, blocked, pending, or historical rows cannot assert an estimate"
        )
    if completion not in ("verified_complete", "historical") and disposition not in (
        "inconclusive",
        "not_tested",
    ):
        raise TradeSpaceCloseoutError(
            "unfinished rows require inconclusive or not-tested disposition"
        )
    if estimate is None and disposition not in ("inconclusive", "not_tested"):
        raise TradeSpaceCloseoutError(
            "an absent estimate must remain inconclusive or not tested"
        )
    if denominators["missing"] and completion == "verified_complete":
        raise TradeSpaceCloseoutError(
            "a verified-complete row cannot have missing required attempts"
        )
    if required and evidence_class in (
        "historical_retained",
        "proposed_unavailable",
    ):
        raise TradeSpaceCloseoutError(
            "historical or proposed evidence cannot satisfy a required review row"
        )
    output = {
        "schema_version": SUMMARY_ROW_SCHEMA,
        "row_id": row_id,
        "source_identity": source,
        "evidence_class": evidence_class,
        "completion_status": completion,
        "claim_eligibility": eligibility,
        "required_for_review": required,
        "scope": scope,
        "metric_label": _text(value["metric_label"], label="metric label"),
        "estimate": estimate,
        "favorable_direction": favorable,
        "uncertainty": uncertainty,
        "denominators": denominators,
        "coverage": coverage,
        "disposition": disposition,
        "limitations": limitations,
        "exact_ids": exact_ids,
        "is_primary": primary,
        "display_bounds": display_bounds,
    }
    _digest(output)
    return output


def validate_trade_space_summary_rows(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Validate and deterministically order explicit V4.4--V4.7 summaries."""
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise TradeSpaceCloseoutError("at least one explicit summary row is required")
    output = [_validate_row(row) for row in rows]
    row_ids = [row["row_id"] for row in output]
    if len(set(row_ids)) != len(row_ids):
        raise TradeSpaceCloseoutError("summary row IDs are duplicated")
    source_keys = [
        (
            row["source_identity"]["evidence_id"],
            row["source_identity"]["relative_path"],
            row["source_identity"]["source_record_id"],
            row["scope"]["column"],
            row["scope"]["bank"],
            row["scope"]["cohort"],
            row["scope"]["policy"],
            row["scope"]["metric"],
            row["scope"]["unit"],
        )
        for row in output
    ]
    if len(set(source_keys)) != len(source_keys):
        raise TradeSpaceCloseoutError(
            "one canonical source record and scope is projected more than once"
        )
    output.sort(
        key=lambda row: (
            STAGE_IDS.index(row["source_identity"]["stage_id"]),
            COLUMN_IDS.index(row["scope"]["column"]),
            row["scope"]["bank"],
            row["scope"]["cohort"],
            row["scope"]["policy"],
            row["scope"]["metric"],
            row["row_id"],
        )
    )
    comparison_groups: dict[tuple[Any, ...], list[Mapping[str, Any]]] = defaultdict(
        list
    )
    for row in output:
        scope = row["scope"]
        comparison_groups[
            (
                scope["column"],
                scope["bank"],
                scope["cohort"],
                scope["metric"],
                scope["unit"],
            )
        ].append(row)
    for grouped_rows in comparison_groups.values():
        if (
            len({row["metric_label"] for row in grouped_rows}) != 1
            or len({row["favorable_direction"] for row in grouped_rows}) != 1
        ):
            raise TradeSpaceCloseoutError(
                "one metric/bank/cohort group changes its label or direction"
            )
    return tuple(output)


def _validate_example(
    value: Mapping[str, Any], rows_by_id: Mapping[str, Mapping[str, Any]]
) -> dict[str, Any]:
    if (
        set(value) != _EXAMPLE_FIELDS
        or value.get("schema_version") != REPRESENTATIVE_EXAMPLE_SCHEMA
    ):
        raise TradeSpaceCloseoutError("representative-example schema changed")
    role = _text(value["role"], label="example role")
    if role not in EXAMPLE_SELECTION_RULES:
        raise TradeSpaceCloseoutError("representative example has an invalid role")
    if value["selection_rule"] != EXAMPLE_SELECTION_RULES[role]:
        raise TradeSpaceCloseoutError(
            "representative example differs from its frozen selection rule"
        )
    row_ids = _string_ids(value["summary_row_ids"], label="example summary row IDs")
    if not row_ids or any(row_id not in rows_by_id for row_id in row_ids):
        raise TradeSpaceCloseoutError(
            "representative example references an absent summary row"
        )
    referenced = [rows_by_id[row_id] for row_id in row_ids]
    source_ids = _string_ids(
        value["source_record_ids"], label="example source record IDs"
    )
    expected_sources = sorted(
        {row["source_identity"]["source_record_id"] for row in referenced}
    )
    if source_ids != expected_sources:
        raise TradeSpaceCloseoutError(
            "representative source IDs differ from referenced canonical records"
        )
    selected_ids = {
        field: _string_ids(value[field], label=f"example {field}")
        for field in sorted(_EXACT_ID_FIELDS)
    }
    for field, selected in selected_ids.items():
        available = {item for row in referenced for item in row["exact_ids"][field]}
        if not set(selected).issubset(available):
            raise TradeSpaceCloseoutError(
                f"representative {field} do not resolve through source summary rows"
            )
    if not any(selected_ids.values()):
        raise TradeSpaceCloseoutError(
            "representative example must retain at least one exact scientific ID"
        )
    stratum = value["stratum"]
    if stratum is not None and (type(stratum) is not int or stratum not in range(4)):
        raise TradeSpaceCloseoutError("representative stratum must be 0--3 or null")
    metric_id = value["metric_id"]
    if metric_id is not None:
        metric_id = _text(metric_id, label="representative metric ID")
        if metric_id not in {row["scope"]["metric"] for row in referenced}:
            raise TradeSpaceCloseoutError(
                "representative metric does not match its summary sources"
            )
    if role == "identity_control" and not any(
        "identity" in mechanism for mechanism in selected_ids["mechanism_ids"]
    ):
        raise TradeSpaceCloseoutError(
            "identity-control example must name the identity mechanism"
        )
    if role == "stratum_median" and stratum is None:
        raise TradeSpaceCloseoutError("stratum-median example must name its stratum")
    interpretation = _text(value["interpretation"], label="example interpretation")
    if role == "largest_absolute_paired_effect" and (
        metric_id is None or "extreme" not in interpretation.lower()
    ):
        raise TradeSpaceCloseoutError(
            "largest-effect examples must be labeled as extremes"
        )
    status = _text(value["status"], label="example status")
    if role == "failure_or_resolution_sensitive" and status.lower() in (
        "ok",
        "success",
    ):
        raise TradeSpaceCloseoutError(
            "failure or resolution-sensitive example cannot claim success"
        )
    return {
        "schema_version": REPRESENTATIVE_EXAMPLE_SCHEMA,
        "example_id": _text(value["example_id"], label="example ID"),
        "role": role,
        "selection_rule": EXAMPLE_SELECTION_RULES[role],
        "label": _text(value["label"], label="example label"),
        "summary_row_ids": row_ids,
        "source_record_ids": source_ids,
        **selected_ids,
        "stratum": stratum,
        "metric_id": metric_id,
        "status": status,
        "interpretation": interpretation,
    }


def _closeout_identity(value: Mapping[str, Any]) -> dict[str, str]:
    if set(value) != _CLOSEOUT_IDENTITY_FIELDS:
        raise TradeSpaceCloseoutError("closeout source identity fields changed")
    revision = _text(value["renderer_source_revision"], label="renderer revision")
    if _REVISION.fullmatch(revision) is None:
        raise TradeSpaceCloseoutError("renderer revision is not a full Git identity")
    output = {"renderer_source_revision": revision}
    for field in ("evidence_inventory_sha256", "claim_ledger_sha256"):
        item = _text(value[field], label=field)
        if _SHA256.fullmatch(item) is None:
            raise TradeSpaceCloseoutError(f"{field} is not a SHA-256")
        output[field] = item
    return output


def _ready_for_review_checks(
    rows: Sequence[Mapping[str, Any]], examples: Sequence[Mapping[str, Any]]
) -> None:
    required = [row for row in rows if row["required_for_review"]]
    if not required:
        raise TradeSpaceCloseoutError(
            "ready-for-review readout has no required scientific rows"
        )
    if any(
        row["completion_status"] != "verified_complete"
        or row["denominators"]["missing"] != 0
        for row in required
    ):
        raise TradeSpaceCloseoutError(
            "ready-for-review cannot contain unfinished required evidence"
        )
    if {row["source_identity"]["stage_id"] for row in required} != set(STAGE_IDS):
        raise TradeSpaceCloseoutError("ready-for-review requires V4.4--V4.7 evidence")
    if {row["scope"]["column"] for row in required} != set(COLUMN_IDS):
        raise TradeSpaceCloseoutError(
            "ready-for-review requires all four scientific columns"
        )
    population_rows = [
        row for row in required if row["evidence_class"] == "population_confirmation"
    ]
    if not population_rows:
        raise TradeSpaceCloseoutError(
            "ready-for-review requires production and independent confirmation"
        )
    if any(
        row["claim_eligibility"] != "population_confirmation" for row in population_rows
    ):
        raise TradeSpaceCloseoutError(
            "ready-for-review population evidence must remain claim eligible"
        )
    banks = {row["scope"]["bank"] for row in required}
    if not {"neutral", "application"}.issubset(banks) or not {
        "production",
        "heldout",
    }.issubset({row["scope"]["cohort"] for row in population_rows}):
        raise TradeSpaceCloseoutError(
            "ready-for-review requires separate neutral/application and "
            "production/heldout evidence"
        )
    roles = Counter(example["role"] for example in examples)
    if roles["identity_control"] == 0:
        raise TradeSpaceCloseoutError(
            "ready-for-review requires the frozen identity/control example"
        )
    median_strata = {
        example["stratum"]
        for example in examples
        if example["role"] == "stratum_median"
    }
    if median_strata != set(range(4)):
        raise TradeSpaceCloseoutError(
            "ready-for-review requires one median example per geometry stratum"
        )
    primary_metrics = {
        row["scope"]["metric"]
        for row in required
        if row["is_primary"] and row["denominators"]["defined"] > 0
    }
    extreme_metrics = {
        example["metric_id"]
        for example in examples
        if example["role"] == "largest_absolute_paired_effect"
    }
    if not primary_metrics.issubset(extreme_metrics):
        raise TradeSpaceCloseoutError(
            "ready-for-review lacks an extreme example for a primary metric"
        )
    if (
        any(row["denominators"]["failed"] for row in required)
        and roles["failure_or_resolution_sensitive"] == 0
    ):
        raise TradeSpaceCloseoutError(
            "ready-for-review lacks a failure or resolution-sensitive example"
        )


def build_trade_space_closeout_readout(
    rows: Sequence[Mapping[str, Any]],
    *,
    representative_examples: Sequence[Mapping[str, Any]],
    source_identity: Mapping[str, Any],
    execution_status: str,
) -> dict[str, Any]:
    """Build a deterministic readout without changing any scientific value."""
    if execution_status not in EXECUTION_STATUSES:
        raise TradeSpaceCloseoutError("closeout execution status is invalid")
    validated = validate_trade_space_summary_rows(rows)
    rows_by_id = {row["row_id"]: row for row in validated}
    examples = [
        _validate_example(example, rows_by_id) for example in representative_examples
    ]
    example_ids = [example["example_id"] for example in examples]
    if len(set(example_ids)) != len(example_ids):
        raise TradeSpaceCloseoutError("representative example IDs are duplicated")
    examples.sort(key=lambda item: (item["role"], item["example_id"]))
    if execution_status == "ready_for_review":
        _ready_for_review_checks(validated, examples)
    required = [row for row in validated if row["required_for_review"]]
    body = {
        "schema_version": READOUT_SCHEMA,
        "source_identity": _closeout_identity(source_identity),
        "execution_status": execution_status,
        "presentation_contract": {
            "scientific_values": "verbatim_explicit_validated_summary_rows",
            "unit_conversion": "none",
            "cohort_pooling": "none",
            "bank_pooling": "none",
            "policy_pooling": "none",
            "universal_score": None,
            "representative_selection": "upstream_frozen_rules_only",
        },
        "no_universal_leaderboard": NO_UNIVERSAL_LEADERBOARD,
        "inventory": {
            "n_rows": len(validated),
            "n_required_rows": len(required),
            "n_claim_eligible_rows": sum(
                row["claim_eligibility"] == "population_confirmation"
                for row in validated
            ),
            "n_rows_with_estimates": sum(
                row["estimate"] is not None for row in validated
            ),
            "n_typed_gaps": sum(row["estimate"] is None for row in validated),
            "n_missing_required_attempts": sum(
                row["denominators"]["missing"] for row in required
            ),
            "stage_ids": sorted(
                {row["source_identity"]["stage_id"] for row in validated}
            ),
            "column_ids": sorted({row["scope"]["column"] for row in validated}),
            "bank_ids": sorted({row["scope"]["bank"] for row in validated}),
            "cohort_ids": sorted({row["scope"]["cohort"] for row in validated}),
            "policy_ids": sorted({row["scope"]["policy"] for row in validated}),
        },
        "rows": list(validated),
        "representative_examples": examples,
    }
    return {**body, "sha256": _digest(body)}


def _validate_readout(value: Mapping[str, Any]) -> None:
    if (
        set(value)
        != {
            "schema_version",
            "source_identity",
            "execution_status",
            "presentation_contract",
            "no_universal_leaderboard",
            "inventory",
            "rows",
            "representative_examples",
            "sha256",
        }
        or value.get("schema_version") != READOUT_SCHEMA
    ):
        raise TradeSpaceCloseoutError("trade-space readout schema changed")
    expected = build_trade_space_closeout_readout(
        value["rows"],
        representative_examples=value["representative_examples"],
        source_identity=value["source_identity"],
        execution_status=value["execution_status"],
    )
    if strict_json(value, indent=None) != strict_json(expected, indent=None):
        raise TradeSpaceCloseoutError(
            "trade-space readout differs from its explicit source rows"
        )


def _esc(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def _format_value(value: float | None) -> str:
    return "typed gap" if value is None else f"{value:.8g}"


def _scope_label(row: Mapping[str, Any]) -> str:
    scope = row["scope"]
    return (
        f"{scope['bank']} · {scope['cohort']} · {scope['policy']} · {scope['metric']}"
    )


def _uncertainty_label(row: Mapping[str, Any]) -> str:
    uncertainty = row["uncertainty"]
    if uncertainty["lower"] is None:
        return f"{uncertainty['kind']}: {uncertainty['label']} (no bounds)"
    return (
        f"{uncertainty['kind']}: {uncertainty['label']} "
        f"[{uncertainty['lower']:.8g}, {uncertainty['upper']:.8g}]"
    )


def _figure_list(figures: Mapping[str, str]) -> str:
    blocks: list[str] = []
    for figure_id, relpath in sorted(figures.items()):
        path = _canonical_relative_path(relpath, label="figure relative path")
        blocks.append(
            f'<figure id="{_esc(figure_id)}"><img src="{_esc(path)}" '
            f'alt="{_esc(figure_id)}"><figcaption>{_esc(figure_id)}</figcaption>'
            "</figure>"
        )
    return "".join(blocks)


def render_trade_space_closeout_html(
    readout: Mapping[str, Any], *, figures: Mapping[str, str] | None = None
) -> str:
    """Render a deterministic static readout; no browser-side science exists."""
    _validate_readout(readout)
    figure_html = _figure_list({} if figures is None else figures)
    warning = (
        "All mandatory predecessor evidence is marked ready for internal review."
        if readout["execution_status"] == "ready_for_review"
        else (
            "This is an incomplete handoff. Missing, pending, or blocked evidence "
            "remains visible and this page does not promote it to completion."
        )
    )
    stage_rows: list[str] = []
    for stage_id in STAGE_IDS:
        selected = [
            row
            for row in readout["rows"]
            if row["source_identity"]["stage_id"] == stage_id
        ]
        if not selected:
            continue
        stage_rows.append(
            "<tr>"
            f"<td>{_esc(stage_id)}</td><td>{len(selected)}</td>"
            f"<td>{sum(row['required_for_review'] for row in selected)}</td>"
            f"<td>{sum(row['estimate'] is None for row in selected)}</td>"
            f"<td>{sum(row['denominators']['missing'] for row in selected)}</td>"
            "</tr>"
        )
    sections: list[str] = []
    grouped: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in readout["rows"]:
        grouped[row["scope"]["column"]].append(row)
    for column in COLUMN_IDS:
        rows = grouped.get(column, [])
        if not rows:
            continue
        table_rows: list[str] = []
        for row in rows:
            denominator = row["denominators"]
            coverage = row["coverage"]
            source = row["source_identity"]
            unit = row["scope"]["unit"] or "unitless / status"
            claim = (
                "deterministic / context-only"
                if source["claim_id"] is None
                else f"{source['claim_id']} · {source['claim_sha256']}"
            )
            limitations = (
                "<br>".join(_esc(item) for item in row["limitations"])
                or "none declared"
            )
            table_rows.append(
                "<tr>"
                f"<td><code>{_esc(row['row_id'])}</code><br>{_esc(_scope_label(row))}</td>"
                f"<td>{_esc(row['metric_label'])}<br><span class=muted>{_esc(unit)}; "
                f"{_esc(row['favorable_direction'])}</span></td>"
                f"<td>{_esc(_format_value(row['estimate']))}<br>"
                f"<span class=muted>{_esc(_uncertainty_label(row))}</span></td>"
                f"<td>intended {denominator['intended']} · "
                f"attempted {denominator['attempted']} · "
                f"eligible {denominator['eligible']} · "
                f"defined {denominator['defined']} · "
                f"success {denominator['successful']} · "
                f"failed {denominator['failed']} · "
                f"missing {denominator['missing']}<br><span class=muted>"
                f"{_esc(coverage['status'])}: {_esc(coverage['label'])}; pairs "
                f"{_esc(coverage['available_pair_count'])}; weight "
                f"{_esc(coverage['effective_task_weight'])}</span></td>"
                f"<td>{_esc(row['disposition'])}<br>{limitations}</td>"
                f"<td><code>{_esc(source['evidence_id'])}</code><br>"
                f"<code>{_esc(source['source_record_id'])}</code><br>"
                f"<span class=muted>{_esc(source['registered_root'])}/"
                f"{_esc(source['relative_path'])}<br>"
                f"{_esc(source['source_record_sha256'])}<br>claim {_esc(claim)}<br>"
                f"{_esc(row['evidence_class'])} · {_esc(row['completion_status'])} · "
                f"{_esc(row['claim_eligibility'])}</span></td>"
                "</tr>"
            )
        sections.append(
            f'<section id="{_esc(column)}"><h2>{_esc(column.title())}</h2>'
            "<p>Rows remain separated by bank, cohort, policy, metric, and unit.</p>"
            "<table><thead><tr><th>Scope</th><th>Metric</th>"
            "<th>Estimate / uncertainty</th><th>Denominators / coverage</th>"
            "<th>Disposition / limitations</th><th>Canonical source</th></tr></thead>"
            f"<tbody>{''.join(table_rows)}</tbody></table></section>"
        )
    example_rows: list[str] = []
    for example in readout["representative_examples"]:
        exact = "; ".join(
            f"{field}={','.join(example[field]) or 'none'}"
            for field in ("task_ids", "case_ids", "pair_ids", "mechanism_ids")
        )
        example_rows.append(
            "<tr>"
            f"<td><code>{_esc(example['example_id'])}</code></td>"
            f"<td>{_esc(example['role'])}<br><span class=muted>"
            f"{_esc(example['selection_rule'])}</span></td>"
            f"<td>{_esc(example['label'])}<br>{_esc(example['interpretation'])}</td>"
            f"<td>{_esc(exact)}</td>"
            f"<td>{_esc(', '.join(example['source_record_ids']))}</td>"
            "</tr>"
        )
    inventory = readout["inventory"]
    escaped_status = _esc(readout["execution_status"])
    escaped_leaderboard = _esc(readout["no_universal_leaderboard"])
    inventory_digest = _esc(readout["source_identity"]["evidence_inventory_sha256"])
    claim_digest = _esc(readout["source_identity"]["claim_ledger_sha256"])
    inventory_scope = (
        f"{inventory['n_missing_required_attempts']} missing required attempts."
    )
    if (
        readout["execution_status"] == "incomplete_execution"
        and "V4.7" not in inventory["stage_ids"]
    ):
        inventory_scope = (
            f"{inventory['n_missing_required_attempts']} missing required attempts "
            "among the displayed retained deterministic rows. V4.7 population and "
            "confirmation evidence are absent from this partial review and are not "
            "included in that count."
        )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>V4.8 cross-column trade-space closeout</title>
<style>
*,*::before,*::after{{box-sizing:border-box}}
body{{font:15px/1.45 system-ui,sans-serif;color:#17202a;
max-width:1500px;margin:0 auto;padding:1.5rem}}
.status{{border-left:5px solid #b45309;background:#fff7ed;padding:.8rem 1rem}}
.muted{{color:#53616f;font-size:.88em}}
section{{min-width:0}}
table{{border-collapse:collapse;width:100%;max-width:100%;table-layout:fixed;
font-size:.88rem}}
th,td{{border:1px solid #ccd4dc;padding:.45rem;
vertical-align:top;text-align:left;overflow-wrap:anywhere;word-break:break-word}}
th{{background:#edf2f7}}
code{{white-space:normal;overflow-wrap:anywhere;word-break:break-word}}
figure{{margin:1.5rem 0}}
img{{display:block;max-width:100%;height:auto}}
</style></head><body>
<h1>V4.8 cross-column trade-space closeout</h1>
<p class="status"><strong>{escaped_status}.</strong> {_esc(warning)}</p>
<p>{escaped_leaderboard}</p>
<p class="muted">Readout <code>{_esc(readout["sha256"])}</code> · evidence inventory
<code>{inventory_digest}</code> · claim ledger
<code>{claim_digest}</code>.</p>
<h2>Evidence inventory</h2>
<p>{inventory["n_rows"]} explicit rows; {inventory["n_required_rows"]} required;
{inventory["n_claim_eligible_rows"]} claim eligible;
{inventory["n_typed_gaps"]} typed gaps;
{inventory_scope}</p>
<table><thead><tr><th>Stage</th><th>Rows</th><th>Required</th>
<th>Typed gaps</th><th>Missing attempts</th></tr></thead>
<tbody>{"".join(stage_rows)}</tbody></table>
{figure_html}
{"".join(sections)}
<section id="representative-examples"><h2>Frozen representative examples</h2>
<p>These are illustrations selected upstream by the prospective rules.
Extreme examples are not typical-effect estimates.</p>
<table><thead><tr><th>ID</th><th>Role / frozen rule</th>
<th>Label / interpretation</th><th>Exact IDs</th>
<th>Source records</th></tr></thead>
<tbody>{"".join(example_rows)}</tbody></table></section>
</body></html>"""


def _require_matplotlib() -> Any:
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - required production dependency
        raise TradeSpaceCloseoutError(
            "Matplotlib is required for V4.8 scientific figures"
        ) from exc
    return plt


def _save_figure(fig: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    metadata: dict[str, Any] | None = None
    if path.suffix.lower() == ".svg":
        metadata = {"Date": None, "Creator": "V4.8 trade-space closeout"}
    fig.savefig(path, bbox_inches="tight", dpi=180, metadata=metadata)


def _effect_groups(
    rows: Sequence[Mapping[str, Any]],
) -> list[tuple[tuple[str, ...], list[Mapping[str, Any]]]]:
    grouped: dict[tuple[str, ...], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        scope = row["scope"]
        key = (
            scope["column"],
            scope["bank"],
            scope["cohort"],
            scope["metric"],
            "" if scope["unit"] is None else scope["unit"],
        )
        grouped[key].append(row)
    return [(key, grouped[key]) for key in sorted(grouped)]


def plot_trade_space_effect_estimates(
    readout: Mapping[str, Any], path: Path
) -> dict[str, Any]:
    """Plot estimates/intervals in separate metric-unit-bank-cohort panels."""
    _validate_readout(readout)
    groups = _effect_groups(readout["rows"])
    plt = _require_matplotlib()
    with plt.rc_context({"svg.hashsalt": "v4.8-trade-space", "svg.fonttype": "none"}):
        fig, axes = plt.subplots(
            len(groups),
            1,
            figsize=(11.0, max(3.2, 2.8 * len(groups))),
            squeeze=False,
        )
        group_payloads: list[dict[str, Any]] = []
        for index, (key, rows) in enumerate(groups):
            ax = axes[index][0]
            rows = sorted(rows, key=lambda row: (row["scope"]["policy"], row["row_id"]))
            labels = []
            for row in rows:
                counts = row["denominators"]
                labels.append(
                    f"{row['scope']['policy']} · {row['row_id']} · "
                    f"n={counts['defined']}/{counts['intended']} · "
                    f"{row['uncertainty']['kind']}"
                )
            y = list(range(len(rows)))
            finite_rows = [
                (position, row)
                for position, row in zip(y, rows, strict=True)
                if row["estimate"] is not None
            ]
            for position, row in finite_rows:
                estimate = float(row["estimate"])
                uncertainty = row["uncertainty"]
                if uncertainty["lower"] is not None:
                    ax.hlines(
                        position,
                        float(uncertainty["lower"]),
                        float(uncertainty["upper"]),
                        color="#475569",
                        linewidth=1.4,
                    )
                ax.plot(estimate, position, "o", color="#1d4ed8", markersize=5)
            gap_rows = [row for row in rows if row["estimate"] is None]
            for position, row in zip(y, rows, strict=True):
                if row["estimate"] is None:
                    gap_label = (
                        f"typed gap: {row['disposition']} / {row['coverage']['status']}"
                    )
                    ax.text(
                        0.01,
                        position,
                        gap_label,
                        transform=ax.get_yaxis_transform(),
                        va="center",
                        color="#9a3412",
                        fontsize=7,
                    )
            bounds = {
                strict_json(row["display_bounds"], indent=None)
                for row in rows
                if row["display_bounds"] is not None
            }
            if len(bounds) > 1:
                raise TradeSpaceCloseoutError(
                    "one metric/bank/cohort panel has conflicting display bounds"
                )
            applied_bounds = None
            if bounds:
                parsed = next(
                    row["display_bounds"]
                    for row in rows
                    if row["display_bounds"] is not None
                )
                displayed = [
                    value
                    for row in rows
                    for value in (
                        row["estimate"],
                        row["uncertainty"]["lower"],
                        row["uncertainty"]["upper"],
                    )
                    if value is not None
                ]
                if any(
                    float(value) < float(parsed["lower"])
                    or float(value) > float(parsed["upper"])
                    for value in displayed
                ):
                    raise TradeSpaceCloseoutError(
                        "shared display bounds would clip another policy row"
                    )
                ax.set_xlim(float(parsed["lower"]), float(parsed["upper"]))
                applied_bounds = dict(parsed)
            ax.set_yticks(y, labels)
            ax.invert_yaxis()
            unit = key[4] or "unitless / status"
            ax.set_xlabel(unit)
            ax.set_title(
                f"{key[0]} · {key[1]} · {key[2]} · {rows[0]['metric_label']} "
                f"[{rows[0]['favorable_direction']} is favorable]",
                loc="left",
                fontsize=9,
            )
            ax.grid(axis="x", color="#d7dee7", linewidth=0.6)
            if not finite_rows and not bounds:
                ax.set_xlim(0.0, 1.0)
            group_payloads.append(
                {
                    "column": key[0],
                    "bank": key[1],
                    "cohort": key[2],
                    "metric": key[3],
                    "unit": None if not key[4] else key[4],
                    "row_ids": [row["row_id"] for row in rows],
                    "n_typed_gaps": len(gap_rows),
                    "display_bounds": applied_bounds,
                    "uncertainty_kinds": sorted(
                        {row["uncertainty"]["kind"] for row in rows}
                    ),
                    "denominators": {
                        row["row_id"]: dict(row["denominators"]) for row in rows
                    },
                }
            )
        fig.suptitle(
            "V4.8 explicit effects: separate physical metrics, banks, and cohorts",
            fontsize=12,
        )
        _save_figure(fig, path)
        plt.close(fig)
    return {
        "figure_id": "trade_space_effect_estimates",
        "relative_name": path.name,
        "groups": group_payloads,
        "row_ids": [row["row_id"] for row in readout["rows"]],
        "no_universal_score": True,
    }


def plot_trade_space_coverage(readout: Mapping[str, Any], path: Path) -> dict[str, Any]:
    """Plot exact attempted/eligible/defined fractions and retain count labels."""
    _validate_readout(readout)
    rows = list(readout["rows"])
    plt = _require_matplotlib()
    with plt.rc_context({"svg.hashsalt": "v4.8-trade-space", "svg.fonttype": "none"}):
        fig, ax = plt.subplots(figsize=(11.0, max(4.0, 0.42 * len(rows) + 2.2)))
        labels = [f"{row['scope']['column']} · {_scope_label(row)}" for row in rows]
        positions = list(range(len(rows)))
        colors = {
            "attempted": "#2563eb",
            "eligible": "#0f766e",
            "defined": "#b45309",
        }
        offsets = {"attempted": -0.18, "eligible": 0.0, "defined": 0.18}
        for name in ("attempted", "eligible", "defined"):
            xs: list[float] = []
            ys: list[float] = []
            for position, row in zip(positions, rows, strict=True):
                intended = row["denominators"]["intended"]
                if intended:
                    xs.append(row["denominators"][name] / intended)
                    ys.append(position + offsets[name])
            ax.scatter(xs, ys, label=name, color=colors[name], s=24)
        for position, row in zip(positions, rows, strict=True):
            counts = row["denominators"]
            ax.text(
                1.015,
                position,
                f"{counts['attempted']}/{counts['eligible']}/{counts['defined']} "
                f"of {counts['intended']} · {row['coverage']['status']}",
                transform=ax.get_yaxis_transform(),
                va="center",
                fontsize=6.5,
            )
        ax.set_xlim(-0.01, 1.01)
        ax.set_yticks(positions, labels)
        ax.invert_yaxis()
        ax.set_xlabel(
            "fraction of intended denominator (computed from exact counts; "
            "not percent-converted)"
        )
        ax.set_title(
            "Attempted, eligible, and defined coverage; failures remain in "
            "attempted counts",
            loc="left",
        )
        ax.grid(axis="x", color="#d7dee7", linewidth=0.6)
        ax.legend(loc="lower right", fontsize=8)
        _save_figure(fig, path)
        plt.close(fig)
    return {
        "figure_id": "trade_space_coverage",
        "relative_name": path.name,
        "row_ids": [row["row_id"] for row in rows],
        "denominator_projection": (
            "attempted_eligible_defined_divided_by_exact_intended_count"
        ),
        "percentage_conversion": False,
    }


def _validated_integrated_metric(value: Any, *, metric_id: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != _INTEGRATED_METRIC_FIELDS:
        raise TradeSpaceCloseoutError(
            f"integrated trade-space metric fields changed: {metric_id}"
        )
    expected_unit, expected_direction = _INTEGRATED_METRIC_CONTRACT[metric_id]
    if (
        value.get("unit") != expected_unit
        or value.get("favorable_direction") != expected_direction
    ):
        raise TradeSpaceCloseoutError(
            f"integrated trade-space metric unit or direction changed: {metric_id}"
        )
    retained = _finite_or_none(value.get("value"), label=f"{metric_id} value")
    if retained is not None and retained < 0.0:
        raise TradeSpaceCloseoutError(
            f"integrated trade-space metric must be nonnegative: {metric_id}"
        )
    return {
        "value": retained,
        "unit": expected_unit,
        "favorable_direction": expected_direction,
        "status": _text(value.get("status"), label=f"{metric_id} status"),
        "source_trial_id": _text(
            value.get("source_trial_id"), label=f"{metric_id} source trial ID"
        ),
    }


def _validated_integrated_physical_status(value: Any) -> dict[str, str]:
    if (
        not isinstance(value, Mapping)
        or set(value) != _INTEGRATED_PHYSICAL_STATUS_FIELDS
    ):
        raise TradeSpaceCloseoutError(
            "integrated trade-space physical-status fields changed"
        )
    velocity = _text(value.get("velocity"), label="integrated velocity status")
    force = _text(value.get("force"), label="integrated force status")
    if velocity not in _INTEGRATED_VELOCITY_STATUSES:
        raise TradeSpaceCloseoutError(
            "integrated trade-space velocity status is not canonical"
        )
    if force not in _INTEGRATED_FORCE_STATUSES:
        raise TradeSpaceCloseoutError(
            "integrated trade-space force status is not canonical"
        )
    return {"velocity": velocity, "force": force}


def _integrated_point(value: Any, *, label: str) -> tuple[float, float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 2
    ):
        raise TradeSpaceCloseoutError(f"{label} must be a planar point")
    return (
        _finite(value[0], label=f"{label}[0]"),
        _finite(value[1], label=f"{label}[1]"),
    )


def _validated_integrated_rows(
    rows: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise TradeSpaceCloseoutError(
            "integrated trade-space rendering requires explicit arm/task rows"
        )
    output: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for value in rows:
        fields = set(value) if isinstance(value, Mapping) else set()
        if (
            not isinstance(value, Mapping)
            or fields
            not in (
                _INTEGRATED_ROW_FIELDS,
                _INTEGRATED_ROW_FIELDS | _INTEGRATED_OPTIONAL_ROW_FIELDS,
            )
            or value.get("schema_version") != "v4.8.trade_space.arm_task.v1"
        ):
            raise TradeSpaceCloseoutError(
                "integrated trade-space arm/task row schema changed"
            )
        bank = _text(value.get("bank_id"), label="integrated bank ID")
        if bank not in ("neutral", "application"):
            raise TradeSpaceCloseoutError(
                "integrated trade-space bank must be neutral or application"
            )
        task_id = _text(value.get("task_id"), label="integrated task ID")
        case_id = _text(value.get("case_id"), label="integrated case ID")
        arm_id = _text(value.get("arm_id"), label="integrated arm ID")
        if arm_id not in FROZEN_MECHANISM_IDS:
            raise TradeSpaceCloseoutError(
                "integrated trade-space row has an unknown arm"
            )
        identity = bank, case_id, task_id, arm_id
        if identity in seen:
            raise TradeSpaceCloseoutError(
                "integrated trade-space arm/task row is duplicated"
            )
        seen.add(identity)
        task_weight = _finite(value.get("task_weight"), label="integrated task weight")
        if task_weight <= 0.0:
            raise TradeSpaceCloseoutError(
                "integrated trade-space task weight must be positive"
            )
        digests: dict[str, str] = {}
        for field in ("task_bank_digest", "config_digest"):
            digest = _text(value.get(field), label=f"integrated {field}")
            if _SHA256.fullmatch(digest) is None:
                raise TradeSpaceCloseoutError(
                    f"integrated trade-space {field} is not a SHA-256"
                )
            digests[field] = digest
        if value.get("policies") != _INTEGRATED_POLICY_CONTRACT:
            raise TradeSpaceCloseoutError(
                "integrated trade-space primary policies changed"
            )
        tracking = value.get("tracking_reference")
        if (
            not isinstance(tracking, Mapping)
            or tracking.get("mode") != "common_physical"
        ):
            raise TradeSpaceCloseoutError(
                "integrated trade-space row is not a common-physical reference"
            )
        witness = value.get("witness")
        if not isinstance(witness, Mapping) or not witness:
            raise TradeSpaceCloseoutError(
                "integrated trade-space physical witness is missing"
            )
        metrics = value.get("metrics")
        if not isinstance(metrics, Mapping) or set(metrics) != set(
            _INTEGRATED_METRIC_CONTRACT
        ):
            raise TradeSpaceCloseoutError(
                "integrated trade-space metric inventory changed"
            )
        normalized_metrics = {
            metric_id: _validated_integrated_metric(
                metrics[metric_id], metric_id=metric_id
            )
            for metric_id in _INTEGRATED_METRIC_CONTRACT
        }
        physical_status = _validated_integrated_physical_status(
            value.get("physical_status")
        )
        raw_shard = (
            _canonical_relative_path(
                value.get("raw_shard"), label="integrated raw shard"
            )
            if "raw_shard" in value
            else None
        )
        normalized = {
            "schema_version": "v4.8.trade_space.arm_task.v1",
            "bank_id": bank,
            "task_id": task_id,
            "case_id": case_id,
            "arm_id": arm_id,
            "task_weight": task_weight,
            **digests,
            "policies": dict(_INTEGRATED_POLICY_CONTRACT),
            "witness": dict(witness),
            "physical_status": physical_status,
            "metrics": normalized_metrics,
            "partial_tracking_metrics": value["partial_tracking_metrics"],
            "partial_flow_metrics": value["partial_flow_metrics"],
            "tracking_reference": dict(tracking),
            "raw_shard": raw_shard,
        }
        _digest(normalized)
        output.append(normalized)
    if {row["bank_id"] for row in output} != {"neutral", "application"}:
        raise TradeSpaceCloseoutError(
            "integrated trade-space rendering requires both declared task banks"
        )
    if (
        len({row["task_bank_digest"] for row in output}) != 1
        or len({row["config_digest"] for row in output}) != 1
    ):
        raise TradeSpaceCloseoutError(
            "integrated trade-space rows mix task-bank or config identities"
        )
    rows_by_task: dict[tuple[str, str, str], list[Mapping[str, Any]]] = defaultdict(
        list
    )
    for row in output:
        rows_by_task[(row["bank_id"], row["case_id"], row["task_id"])].append(row)
    for task_rows in rows_by_task.values():
        if {row["arm_id"] for row in task_rows} != set(FROZEN_MECHANISM_IDS):
            raise TradeSpaceCloseoutError(
                "integrated trade-space task lacks the exact three-arm comparison"
            )
        if len({float(row["task_weight"]) for row in task_rows}) != 1 or any(
            row["tracking_reference"] != task_rows[0]["tracking_reference"]
            for row in task_rows[1:]
        ):
            raise TradeSpaceCloseoutError(
                "integrated trade-space arms changed task weight or reference"
            )
        # V4.6 independently binds every arm to the same frozen task endpoint
        # within 1e-9. Certified U->Q round trips can retain smaller, valid
        # arm-specific Q/X differences, so compare them to the identity arm at
        # that accepted physical tolerance without rewriting either record.
        physical_anchor = next(
            row for row in task_rows if row["arm_id"] == "identity_on_shared_q"
        )
        for physical_field in ("q", "x"):
            anchor = _integrated_point(
                physical_anchor["witness"].get(physical_field),
                label=f"integrated physical witness {physical_field}",
            )
            if any(
                math.dist(
                    _integrated_point(
                        row["witness"].get(physical_field),
                        label=f"integrated physical witness {physical_field}",
                    ),
                    anchor,
                )
                > _INTEGRATED_PHYSICAL_WITNESS_ATOL
                for row in task_rows
            ):
                raise TradeSpaceCloseoutError(
                    "integrated trade-space arms changed physical witness "
                    f"{physical_field}"
                )
        direction = _integrated_point(
            physical_anchor["witness"].get("direction"),
            label="integrated physical witness direction",
        )
        if any(
            _integrated_point(
                row["witness"].get("direction"),
                label="integrated physical witness direction",
            )
            != direction
            for row in task_rows
        ):
            raise TradeSpaceCloseoutError(
                "integrated trade-space arms changed physical witness direction"
            )
    output.sort(
        key=lambda row: (
            row["bank_id"],
            row["case_id"],
            row["task_id"],
            FROZEN_MECHANISM_IDS.index(row["arm_id"]),
        )
    )
    try:
        trade_space_denominators(output)
    except (KeyError, TypeError, ValueError) as exc:
        raise TradeSpaceCloseoutError(
            "integrated trade-space denominator replay failed"
        ) from exc
    return tuple(output)


def _full_value_bounds(values: Sequence[float]) -> list[float] | None:
    if not values:
        return None
    lower = min(values)
    upper = max(values)
    pad = max(abs(lower) * 0.05, 1e-9) if lower == upper else 0.05 * (upper - lower)
    return [max(0.0, lower - pad), upper + pad]


def _integrated_numeric_records(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for comparison_id, (x_metric, y_metric) in TRADE_SPACE_AXES.items():
        for row in rows:
            x_value = row["metrics"][x_metric]
            y_value = row["metrics"][y_metric]
            records.append(
                {
                    "record_id": (
                        f"{comparison_id}::{row['bank_id']}::{row['case_id']}::"
                        f"{row['task_id']}::{row['arm_id']}"
                    ),
                    "comparison_id": comparison_id,
                    "bank_id": row["bank_id"],
                    "case_id": row["case_id"],
                    "task_id": row["task_id"],
                    "arm_id": row["arm_id"],
                    "task_weight": row["task_weight"],
                    "task_bank_digest": row["task_bank_digest"],
                    "config_digest": row["config_digest"],
                    "raw_shard": row["raw_shard"],
                    "source_row_sha256": _digest(row),
                    "physical_witness_sha256": _digest(row["witness"]),
                    "physical_status": dict(row["physical_status"]),
                    "x": {"metric_id": x_metric, **dict(x_value)},
                    "y": {"metric_id": y_metric, **dict(y_value)},
                    "jointly_defined": (
                        x_value["value"] is not None and y_value["value"] is not None
                    ),
                }
            )
    return records


def _integrated_axis_label(metric_id: str, *, vertical: bool) -> str:
    label, displayed_unit = _INTEGRATED_METRIC_DISPLAY[metric_id]
    _, favorable_direction = _INTEGRATED_METRIC_CONTRACT[metric_id]
    if not vertical:
        return f"{label} [{displayed_unit}; {favorable_direction} is favorable]"
    return f"{label}\n[{displayed_unit}]\n[{favorable_direction} is favorable]"


def plot_integrated_trade_space_comparisons(
    rows: Sequence[Mapping[str, Any]], output_dir: Path
) -> dict[str, Any]:
    """Write six full-value joined scatters and return their lossless catalog."""
    validated = _validated_integrated_rows(rows)
    denominators = trade_space_denominators(validated)
    denominator_index = {
        (row["bank_id"], row["arm_id"], row["comparison_id"]): row
        for row in denominators
    }
    records = _integrated_numeric_records(validated)
    record_index: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for record in records:
        record_index[(record["comparison_id"], record["bank_id"])].append(record)
    figure_root = output_dir / "integrated_trade_space"
    figure_root.mkdir(parents=True, exist_ok=True)
    plt = _require_matplotlib()
    figures: list[dict[str, Any]] = []
    with plt.rc_context(
        {"svg.hashsalt": "v4.8-integrated-trade-space", "svg.fonttype": "none"}
    ):
        for index, (comparison_id, (x_metric, y_metric)) in enumerate(
            TRADE_SPACE_AXES.items(), start=1
        ):
            fig, axes = plt.subplots(1, 2, figsize=(12.5, 5.2), squeeze=False)
            fig.subplots_adjust(
                left=0.11,
                right=0.98,
                bottom=0.32,
                top=0.80,
                wspace=0.32,
            )
            panels: list[dict[str, Any]] = []
            for panel_index, bank in enumerate(("neutral", "application")):
                ax = axes[0][panel_index]
                selected = record_index[(comparison_id, bank)]
                x_values = [
                    float(record["x"]["value"])
                    for record in selected
                    if record["jointly_defined"]
                ]
                y_values = [
                    float(record["y"]["value"])
                    for record in selected
                    if record["jointly_defined"]
                ]
                x_bounds = _full_value_bounds(x_values)
                y_bounds = _full_value_bounds(y_values)
                denominator_lines: list[str] = []
                for arm in FROZEN_MECHANISM_IDS:
                    color, marker = _ARM_STYLE[arm]
                    arm_rows = [
                        record
                        for record in selected
                        if record["arm_id"] == arm and record["jointly_defined"]
                    ]
                    ax.scatter(
                        [float(record["x"]["value"]) for record in arm_rows],
                        [float(record["y"]["value"]) for record in arm_rows],
                        color=color,
                        marker=marker,
                        s=25,
                        alpha=0.78,
                        label=arm,
                    )
                    counts = denominator_index[(bank, arm, comparison_id)]
                    denominator_lines.append(
                        f"{arm}: {counts['n_jointly_defined']}/"
                        f"{counts['n_attempted_tasks']} jointly defined"
                    )
                if x_bounds is not None and y_bounds is not None:
                    ax.set_xlim(*x_bounds)
                    ax.set_ylim(*y_bounds)
                else:
                    ax.text(
                        0.5,
                        0.5,
                        "No jointly defined rows; typed statuses retained in export.",
                        transform=ax.transAxes,
                        ha="center",
                        va="center",
                        color="#9a3412",
                    )
                    ax.set_xlim(0.0, 1.0)
                    ax.set_ylim(0.0, 1.0)
                ax.set_xlabel(
                    _integrated_axis_label(x_metric, vertical=False), labelpad=8
                )
                ax.set_ylabel(
                    _integrated_axis_label(y_metric, vertical=True), labelpad=9
                )
                ax.set_title(f"{bank} bank", loc="left")
                ax.grid(color="#d7dee7", linewidth=0.55)
                ax.legend(fontsize=7, loc="best")
                ax.text(
                    0.0,
                    -0.23,
                    "\n".join(denominator_lines),
                    transform=ax.transAxes,
                    fontsize=6.2,
                    va="top",
                )
                panels.append(
                    {
                        "bank_id": bank,
                        "x_bounds": x_bounds,
                        "y_bounds": y_bounds,
                        "n_attempted_rows": len(selected),
                        "n_jointly_defined": sum(
                            bool(record["jointly_defined"]) for record in selected
                        ),
                        "denominators": [
                            dict(denominator_index[(bank, arm, comparison_id)])
                            for arm in FROZEN_MECHANISM_IDS
                        ],
                    }
                )
            fig.suptitle(
                f"{comparison_id}: common-physical arm/task rows; no combined score",
                fontsize=11,
                y=0.96,
            )
            relpath = f"integrated_trade_space/{index:02d}_{comparison_id}.svg"
            _save_figure(fig, output_dir / relpath)
            plt.close(fig)
            figures.append(
                {
                    "figure_id": comparison_id,
                    "relative_path": relpath,
                    "x_metric": x_metric,
                    "y_metric": y_metric,
                    "panels": panels,
                }
            )
    body = {
        "schema_version": INTEGRATED_COMPARISON_CATALOG_SCHEMA,
        "task_bank_digest": validated[0]["task_bank_digest"],
        "config_digest": validated[0]["config_digest"],
        "comparison_axes": {
            key: list(value) for key, value in TRADE_SPACE_AXES.items()
        },
        "metric_contract": {
            key: {"unit": value[0], "favorable_direction": value[1]}
            for key, value in _INTEGRATED_METRIC_CONTRACT.items()
        },
        "figures": figures,
        "denominators": denominators,
        "records": records,
        "numeric_export_contract": (
            "all arm/task/comparison rows retained; null values keep typed statuses "
            "and source trial IDs"
        ),
        "no_universal_score": True,
    }
    return {**body, "sha256": _digest(body)}


def _validate_integrated_catalog(catalog: Mapping[str, Any]) -> None:
    fields = {
        "schema_version",
        "task_bank_digest",
        "config_digest",
        "comparison_axes",
        "metric_contract",
        "figures",
        "denominators",
        "records",
        "numeric_export_contract",
        "no_universal_score",
        "sha256",
    }
    if (
        set(catalog) != fields
        or catalog.get("schema_version") != INTEGRATED_COMPARISON_CATALOG_SCHEMA
        or catalog.get("comparison_axes")
        != {key: list(value) for key, value in TRADE_SPACE_AXES.items()}
        or catalog.get("no_universal_score") is not True
    ):
        raise TradeSpaceCloseoutError(
            "integrated trade-space figure catalog schema changed"
        )
    body = {key: value for key, value in catalog.items() if key != "sha256"}
    if catalog.get("sha256") != _digest(body):
        raise TradeSpaceCloseoutError(
            "integrated trade-space figure catalog digest changed"
        )
    figures = catalog.get("figures")
    if not isinstance(figures, Sequence) or isinstance(figures, (str, bytes)):
        raise TradeSpaceCloseoutError("integrated trade-space figures are missing")
    if {
        figure.get("figure_id") for figure in figures if isinstance(figure, Mapping)
    } != set(TRADE_SPACE_AXES):
        raise TradeSpaceCloseoutError(
            "integrated trade-space figure inventory is incomplete"
        )
    for figure in figures:
        if not isinstance(figure, Mapping):
            raise TradeSpaceCloseoutError(
                "integrated trade-space figure row is invalid"
            )
        _canonical_relative_path(
            figure.get("relative_path"), label="integrated figure relative path"
        )
    records = catalog.get("records")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise TradeSpaceCloseoutError(
            "integrated trade-space numeric records are missing"
        )
    record_ids = [
        record.get("record_id") for record in records if isinstance(record, Mapping)
    ]
    if len(record_ids) != len(records) or len(set(record_ids)) != len(record_ids):
        raise TradeSpaceCloseoutError(
            "integrated trade-space numeric record IDs are invalid"
        )


def render_integrated_trade_space_comparisons_html(
    catalog: Mapping[str, Any],
    *,
    numeric_export_path: str = "integrated_trade_space/comparisons.json",
) -> str:
    """Render the six joined comparisons and exact conditional denominators."""
    _validate_integrated_catalog(catalog)
    export_path = _canonical_relative_path(
        numeric_export_path, label="integrated numeric export path"
    )
    figure_by_id = {figure["figure_id"]: figure for figure in catalog["figures"]}
    figure_blocks: list[str] = []
    for comparison_id, (x_metric, y_metric) in TRADE_SPACE_AXES.items():
        figure = figure_by_id[comparison_id]
        figure_blocks.append(
            f'<figure id="{_esc(comparison_id)}"><img '
            f'src="{_esc(figure["relative_path"])}" '
            f'alt="{_esc(comparison_id)}"><figcaption>'
            f"{_esc(x_metric)} versus {_esc(y_metric)}; neutral and application "
            "banks use separate full-value axes. Conditional denominators are "
            "shown below each panel.</figcaption></figure>"
        )
    denominator_rows: list[str] = []
    for row in catalog["denominators"]:
        status_counts = _esc(strict_json(row["status_counts"], indent=None))
        denominator_rows.append(
            "<tr>"
            f"<td>{_esc(row['comparison_id'])}</td>"
            f"<td>{_esc(row['bank_id'])}</td>"
            f"<td>{_esc(row['arm_id'])}</td>"
            f"<td>{row['n_attempted_tasks']}</td>"
            f"<td>{row['n_jointly_defined']}</td>"
            f"<td>{row['n_asymmetrically_defined']}</td>"
            f"<td>{row['n_neither_defined']}</td>"
            f"<td><code>{status_counts}</code></td>"
            "</tr>"
        )
    typed_gaps = sum(
        not bool(record["jointly_defined"]) for record in catalog["records"]
    )
    return f"""<section id="integrated-trade-space">
<h2>Common-physical integrated trade-space comparisons</h2>
<p>{_esc(NO_UNIVERSAL_LEADERBOARD)}</p>
<p>All six declared pairings retain the three arms and separate neutral and
application banks. The numeric export retains {typed_gaps} typed missing or
asymmetric rows rather than assigning favorable finite values.</p>
<p><a href="{_esc(export_path)}">Machine-readable comparison rows and statuses</a>
· catalog <code>{_esc(catalog["sha256"])}</code>.</p>
{"".join(figure_blocks)}
<h3>Conditional denominators and status combinations</h3>
<table><thead><tr><th>Comparison</th><th>Bank</th><th>Arm</th>
<th>Attempted</th><th>Joint</th><th>Asymmetric</th><th>Neither</th>
<th>Status combinations</th></tr></thead><tbody>
{"".join(denominator_rows)}</tbody></table></section>"""


def render_integrated_trade_space_html(
    catalog: Mapping[str, Any],
    *,
    numeric_export_path: str = "integrated_trade_space/comparisons.json",
) -> str:
    """Compatibility spelling for the integrated comparison HTML fragment."""
    return render_integrated_trade_space_comparisons_html(
        catalog, numeric_export_path=numeric_export_path
    )


def render_integrated_trade_space_comparisons_document(
    catalog: Mapping[str, Any],
    *,
    numeric_export_path: str = "integrated_trade_space/comparisons.json",
) -> str:
    """Wrap the reusable comparison fragment as a portable UTF-8 document."""
    content = render_integrated_trade_space_comparisons_html(
        catalog, numeric_export_path=numeric_export_path
    )
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>V4.8 common-physical integrated trade-space comparisons</title>
<style>
*,*::before,*::after{{box-sizing:border-box}}
body{{font:15px/1.45 system-ui,sans-serif;color:#17202a;
max-width:1280px;margin:0 auto;padding:1.5rem}}
section,figure{{min-width:0}}
figure{{margin:1.5rem 0}}
img{{display:block;max-width:100%;height:auto}}
table{{border-collapse:collapse;width:100%;max-width:100%;table-layout:fixed;
font-size:.88rem}}
th,td{{border:1px solid #ccd4dc;padding:.45rem;vertical-align:top;
text-align:left;overflow-wrap:anywhere;word-break:break-word}}
th{{background:#edf2f7}}
code{{white-space:normal;overflow-wrap:anywhere;word-break:break-word}}
</style></head><body>
{content}
</body></html>"""


__all__ = [
    "CLAIM_ELIGIBILITIES",
    "COLUMN_IDS",
    "COMPLETION_STATUSES",
    "DISPOSITIONS",
    "EVIDENCE_CLASSES",
    "EXAMPLE_SELECTION_RULES",
    "EXECUTION_STATUSES",
    "FAVORABLE_DIRECTIONS",
    "INTEGRATED_COMPARISON_CATALOG_SCHEMA",
    "NO_UNIVERSAL_LEADERBOARD",
    "READOUT_SCHEMA",
    "REPRESENTATIVE_EXAMPLE_SCHEMA",
    "STAGE_IDS",
    "SUMMARY_ROW_SCHEMA",
    "TRADE_SPACE_AXES",
    "TradeSpaceCloseoutError",
    "build_trade_space_closeout_readout",
    "plot_integrated_trade_space_comparisons",
    "plot_trade_space_coverage",
    "plot_trade_space_effect_estimates",
    "render_integrated_trade_space_comparisons_document",
    "render_integrated_trade_space_comparisons_html",
    "render_integrated_trade_space_html",
    "render_trade_space_closeout_html",
    "validate_trade_space_summary_rows",
]
