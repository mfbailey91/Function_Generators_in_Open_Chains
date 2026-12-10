"""Pure Markdown research report over accepted V4.4--V4.7 records.

The renderer does not read result roots, fit models, select examples, alter
denominators, or infer a missing result.  It validates the retained transport
objects supplied by the closeout writer and presents their values verbatim.
"""

from __future__ import annotations

import html
import math
import posixpath
import re
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import PurePosixPath
from typing import Any, cast
from urllib.parse import quote

from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    CLAIM_FIELDS,
    CLAIM_LEDGER_SCHEMA,
    EVIDENCE_INVENTORY_SCHEMA,
    canonical_digest,
)
from inequality_mechanisms.analysis.v4.evidence_claim_contract import (
    claim_ledger as rebuild_claim_ledger,
)
from inequality_mechanisms.analysis.v4.trade_space_comparisons import (
    TRADE_SPACE_AXES,
)
from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.intrinsic_static_wrench_config import (
    FROZEN_MECHANISM_IDS,
)
from inequality_mechanisms.visualization.v4.trade_space_closeout import (
    READOUT_SCHEMA,
    build_trade_space_closeout_readout,
)

REPORT_SCHEMA = "v4.8.trade_space.research_report.v1"
REVIEW_HANDOFF_SCHEMA = "v4.8.trade_space.review_handoff.v1"

_HEX_SHA256 = re.compile(r"[0-9a-f]{64}")
_HEX_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
_STAGES = ("V4.4", "V4.5", "V4.6", "V4.7")
_COLUMNS = ("planning", "tracking", "force", "flow")
_INVENTORY_FIELDS = {
    "schema_version",
    "mission_id",
    "mission_digest",
    "progress_digest",
    "progress_snapshot_revision",
    "progress_source_path",
    "progress_source_git_blob",
    "progress_source_sha256",
    "profiles_digest",
    "evidence",
    "status_counts",
    "inventory_digest",
    "sha256",
}
_INVENTORY_ROW_FIELDS = {
    "evidence_id",
    "stage_id",
    "registered_root",
    "evidence_class",
    "evidence_role",
    "completion_status",
    "claim_eligibility",
    "manifest_schema",
    "package_id",
    "package_scope",
    "files_digest",
    "generation_source_revision",
    "verifier_source_revision",
    "evidence_commit_revision",
    "verification_log_revision",
    "git_tree_identity",
    "verification_log_path",
    "verification_log_sha256",
}
_CONFIRMATION_FIELDS = {
    "schema_version",
    "source_identity",
    "model_freeze_sha256",
    "claim_list_sha256",
    "cohort",
    "heldout_pair_ids",
    "heldout_descriptor_rows_sha256",
    "claims",
    "pooling_with_production_ci",
    "refit_performed",
    "sha256",
}
_CONFIRMATION_CLAIM_FIELDS = {
    "claim_id",
    "bank_id",
    "metric_id",
    "policy_id",
    "production_report_sha256",
    "heldout_report_sha256",
    "model_sha256",
    "model_status",
    "status",
    "predictions",
    "summary",
    "primary_ci",
    "refit_performed",
}
_PREDICTION_FIELDS = {
    "pair_id",
    "stratum",
    "descriptor_sha256",
    "available_task_weight",
    "prediction",
    "actual",
    "error",
    "absolute_error",
    "squared_error",
    "predicted_direction",
    "actual_direction",
    "direction_consistent",
}
_REFINEMENT_FIELDS = {"schema_version", "pair_ids", "columns", "claim_sensitivity"}
_REFINEMENT_REPORT_FIELDS = {
    "schema_version",
    "column",
    "n_attempted",
    "n_regular_common_success",
    "n_within_tolerance",
    "fraction_of_regular_common_success_within_tolerance",
    "passes",
    "counts",
    "maxima",
    "records",
}
_SENSITIVITY_FIELDS = {
    "bank_id",
    "metric_id",
    "policy_id",
    "mean_absolute_paired_refinement_change",
    "production_effect_magnitude",
    "status",
    "pair_support",
}
_JOINT_FIELDS = {
    "bank_id",
    "arm_id",
    "comparison_id",
    "metric_ids",
    "n_attempted_tasks",
    "n_jointly_defined",
    "n_asymmetrically_defined",
    "n_neither_defined",
    "status_counts",
}
_REPORT_ROOT = "results/v4_review/v4_8_trade_space_closeout"
_REPRODUCTION_COMMANDS = (
    "python scripts/reproduce_v4_8.py validate "
    "--output /ABSOLUTE/FRESH/DISJOINT/validation",
    "python scripts/reproduce_v4_8.py verify-validation --root /ABSOLUTE/validation",
    "python scripts/reproduce_v4_8.py verify-evidence --campaign v4.4-study",
    "python scripts/reproduce_v4_8.py verify-evidence --campaign v4.5-study",
    "python scripts/reproduce_v4_8.py verify-evidence --campaign v4.6-study",
    "python scripts/reproduce_v4_8.py verify-evidence --campaign v4.7-population",
    "python scripts/reproduce_v4_8.py inspect-resume --campaign <explicit-selector>",
    "python scripts/reproduce_v4_8.py resume --campaign <same-explicit-selector>",
    "python scripts/generate_v4_8_trade_space_closeout.py --verify",
    "python scripts/reproduce_v4_8.py render --output /ABSOLUTE/FRESH/DISJOINT/report",
)
_REVIEW_CHECKS = (
    (
        "uqx_maps_and_jacobians",
        "Reconstruct selected U/Q/X maps and Jacobians from serialized mechanisms.",
        "Serialized mechanism rows, validation replay, and Jacobian audit records.",
    ),
    (
        "paired_task_reference_equality",
        "Challenge paired physical-task and reference equality across every arm.",
        "Task-bank identities, pair joins, mounts, references, and normalization "
        "fields.",
    ),
    (
        "representative_quantities",
        "Recompute representative force, velocity, and inverse-demand quantities.",
        "Canonical source rows, policies, units, rank/status fields, and exact IDs.",
    ),
    (
        "trajectory_metrics",
        "Recompute tracking and flow metrics from retained trajectories.",
        "Lossless trajectory records, integration policies, terminal codes, and "
        "summaries.",
    ),
    (
        "population_estimators",
        "Rebuild population estimates, denominators, and confidence intervals.",
        "Frozen paired matrix, failure rows, stratum weights, and estimator "
        "configuration.",
    ),
    (
        "headline_traceability",
        "Trace each headline figure, table, and claim to exact retained records.",
        "Claim ledger, readout rows, figure catalogs, table rows, and source digests.",
    ),
    (
        "ui_and_join_observation",
        "Observe retained HTML joins, paired scales, labels, legends, keyboard use, "
        "and empty/error states.",
        "Canonical inspector and an observed-browser review record; rendering alone "
        "is insufficient.",
    ),
    (
        "preservation_and_resume",
        "Verify predecessor preservation and fail-closed reproduction/resume dispatch.",
        "Protected-root checks, source/evidence commits, manifests, failed audits, "
        "and resume identities.",
    ),
)


class TradeSpaceReportError(ValueError):
    """A report dependency is malformed, inconsistent, or overclaims evidence."""


def _fail(message: str) -> None:
    raise TradeSpaceReportError(message)


def _mapping(value: Any, *, label: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping) or not all(isinstance(key, str) for key in value):
        _fail(f"{label} must be an object")
    return cast(Mapping[str, Any], value)


def _sequence(value: Any, *, label: str) -> Sequence[Any]:
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        _fail(f"{label} must be an array")
    return cast(Sequence[Any], value)


def _text(value: Any, *, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _fail(f"{label} must be a nonempty string")
    return cast(str, value)


def _integer(value: Any, *, label: str, minimum: int = 0) -> int:
    if type(value) is not int or value < minimum:
        _fail(f"{label} must be an integer of at least {minimum}")
    return cast(int, value)


def _finite_or_none(value: Any, *, label: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or type(value) not in (int, float):
        _fail(f"{label} must be finite numeric or null")
    result = float(value)
    if not math.isfinite(result):
        _fail(f"{label} must be finite numeric or null")
    return result


def _sha256(value: Any, *, label: str) -> str:
    result = _text(value, label=label)
    if _HEX_SHA256.fullmatch(result) is None:
        _fail(f"{label} must be a SHA-256")
    return result


def _canonical_relative(value: Any, *, label: str) -> str:
    result = _text(value, label=label)
    path = PurePosixPath(result)
    if (
        path.is_absolute()
        or path.as_posix() != result
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        _fail(f"{label} must be a canonical relative path")
    return result


def _validated_inventory(inventory: Mapping[str, Any]) -> tuple[dict[str, Any], ...]:
    if (
        set(inventory) != _INVENTORY_FIELDS
        or inventory.get("schema_version") != EVIDENCE_INVENTORY_SCHEMA
    ):
        _fail("evidence inventory schema changed")
    body = {key: value for key, value in inventory.items() if key != "sha256"}
    if inventory.get("sha256") != canonical_digest(body):
        _fail("evidence inventory digest changed")
    for field in (
        "mission_digest",
        "progress_digest",
        "progress_source_sha256",
        "profiles_digest",
        "inventory_digest",
    ):
        _sha256(inventory.get(field), label=f"inventory {field}")
    revision = _text(
        inventory.get("progress_snapshot_revision"),
        label="inventory progress revision",
    )
    blob = _text(
        inventory.get("progress_source_git_blob"), label="inventory progress blob"
    )
    if (
        _HEX_REVISION.fullmatch(revision) is None
        or _HEX_REVISION.fullmatch(blob) is None
    ):
        _fail("inventory progress Git identity changed")
    _canonical_relative(
        inventory.get("progress_source_path"), label="inventory progress source"
    )
    rows_raw = _sequence(inventory.get("evidence"), label="evidence rows")
    if inventory.get("inventory_digest") != canonical_digest(rows_raw):
        _fail("evidence inventory row digest changed")
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in rows_raw:
        row = _mapping(item, label="evidence row")
        evidence_id = _text(row.get("evidence_id"), label="evidence ID")
        if set(row) != _INVENTORY_ROW_FIELDS or evidence_id in seen:
            _fail("evidence inventory row fields or identity changed")
        _canonical_relative(row.get("registered_root"), label="registered result root")
        seen.add(evidence_id)
        rows.append(dict(row))
    counts = dict(
        sorted(Counter(str(row["completion_status"]) for row in rows).items())
    )
    if strict_json(inventory.get("status_counts"), indent=None) != strict_json(
        counts, indent=None
    ):
        _fail("evidence status counts changed")
    return tuple(rows)


def _validated_claims(
    ledger: Mapping[str, Any], *, inventory_digest: str
) -> tuple[dict[str, Any], ...]:
    if (
        set(ledger)
        != {
            "schema_version",
            "evidence_inventory_digest",
            "source_catalog_digest",
            "claims",
            "sha256",
        }
        or ledger.get("schema_version") != CLAIM_LEDGER_SCHEMA
        or ledger.get("evidence_inventory_digest") != inventory_digest
    ):
        _fail("claim ledger schema or inventory identity changed")
    claims_raw = _sequence(ledger.get("claims"), label="claim rows")
    rebuilt = rebuild_claim_ledger(
        [dict(_mapping(item, label="claim row")) for item in claims_raw],
        evidence_inventory_digest=inventory_digest,
        source_catalog_digest=_sha256(
            ledger.get("source_catalog_digest"), label="source catalog digest"
        ),
    )
    if strict_json(ledger, indent=None) != strict_json(rebuilt, indent=None):
        _fail("claim ledger differs from its content-addressed rows")
    output: list[dict[str, Any]] = []
    for item in claims_raw:
        claim = _mapping(item, label="claim row")
        if set(claim) != CLAIM_FIELDS:
            _fail("claim fields changed")
        _text(claim.get("text"), label="claim text")
        limitations = _sequence(claim.get("limitations"), label="claim limitations")
        if not limitations or any(
            not isinstance(value, str) or not value.strip() for value in limitations
        ):
            _fail("claim limitations are missing")
        for field in ("scope", "estimand", "uncertainty", "confirmation"):
            _mapping(claim.get(field), label=f"claim {field}")
        output.append(dict(claim))
    return tuple(output)


def _validated_readout(readout: Mapping[str, Any]) -> dict[str, Any]:
    if readout.get("schema_version") != READOUT_SCHEMA:
        _fail("trade-space readout schema changed")
    try:
        rebuilt = build_trade_space_closeout_readout(
            _sequence(readout.get("rows"), label="readout rows"),
            representative_examples=_sequence(
                readout.get("representative_examples"),
                label="readout representative examples",
            ),
            source_identity=_mapping(
                readout.get("source_identity"), label="readout source identity"
            ),
            execution_status=_text(
                readout.get("execution_status"), label="readout execution status"
            ),
        )
    except (TypeError, ValueError) as exc:
        raise TradeSpaceReportError("trade-space readout replay failed") from exc
    if strict_json(readout, indent=None) != strict_json(rebuilt, indent=None):
        _fail("trade-space readout differs from its explicit rows")
    return rebuilt


def _crosscheck_dependencies(
    inventory: Mapping[str, Any],
    inventory_rows: Sequence[Mapping[str, Any]],
    claim_ledger: Mapping[str, Any],
    claims: Sequence[Mapping[str, Any]],
    readout: Mapping[str, Any],
) -> None:
    identity = readout["source_identity"]
    if (
        identity["evidence_inventory_sha256"] != inventory["sha256"]
        or identity["claim_ledger_sha256"] != claim_ledger["sha256"]
    ):
        _fail("readout dependency digests differ from report inputs")
    evidence = {row["evidence_id"]: row for row in inventory_rows}
    claims_by_id = {claim["claim_id"]: claim for claim in claims}
    for row in readout["rows"]:
        source = row["source_identity"]
        accepted = evidence.get(source["evidence_id"])
        if accepted is None:
            _fail("readout references evidence absent from the inventory")
        accepted = cast(Mapping[str, Any], accepted)
        if (
            source["registered_root"] != accepted["registered_root"]
            or source["files_digest"] != accepted["files_digest"]
        ):
            _fail("readout evidence identity differs from the inventory")
        claim_id = source["claim_id"]
        if claim_id is None:
            continue
        claim = claims_by_id.get(claim_id)
        if claim is None or source["claim_sha256"] != claim["claim_sha256"]:
            _fail("readout claim identity differs from the claim ledger")
    if readout["execution_status"] == "ready_for_review":
        prerequisite_rows = [
            row for row in inventory_rows if row["stage_id"] in _STAGES
        ]
        if (
            not prerequisite_rows
            or {row["stage_id"] for row in prerequisite_rows} != set(_STAGES)
            or any(
                row["completion_status"] != "verified_complete"
                for row in prerequisite_rows
            )
        ):
            _fail("ready-for-review report has unfinished prerequisite evidence")


def _validated_joint_denominators(
    value: Sequence[Mapping[str, Any]], *, ready: bool
) -> tuple[dict[str, Any], ...]:
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in value:
        row = _mapping(item, label="joint denominator row")
        if set(row) != _JOINT_FIELDS:
            _fail("joint denominator fields changed")
        bank = _text(row.get("bank_id"), label="joint denominator bank")
        arm = _text(row.get("arm_id"), label="joint denominator arm")
        comparison = _text(
            row.get("comparison_id"), label="joint denominator comparison"
        )
        key = bank, arm, comparison
        if key in seen or arm not in FROZEN_MECHANISM_IDS:
            _fail("joint denominator identity is invalid or duplicated")
        expected_metrics = TRADE_SPACE_AXES.get(comparison)
        if expected_metrics is None or list(expected_metrics) != row.get("metric_ids"):
            _fail("joint denominator metric pair changed")
        attempted = _integer(
            row.get("n_attempted_tasks"), label="joint attempted tasks"
        )
        counts = [
            _integer(row.get(field), label=f"joint denominator {field}")
            for field in (
                "n_jointly_defined",
                "n_asymmetrically_defined",
                "n_neither_defined",
            )
        ]
        statuses = _mapping(row.get("status_counts"), label="joint status counts")
        if (
            sum(counts) != attempted
            or any(
                not isinstance(name, str)
                or not name
                or type(count) is not int
                or count < 0
                for name, count in statuses.items()
            )
            or sum(int(count) for count in statuses.values()) != attempted
        ):
            _fail("joint denominator arithmetic changed")
        seen.add(key)
        rows.append(dict(row))
    if ready:
        expected = {
            (bank, arm, comparison)
            for bank in ("neutral", "application")
            for arm in FROZEN_MECHANISM_IDS
            for comparison in TRADE_SPACE_AXES
        }
        if seen != expected:
            _fail("ready-for-review joint comparison matrix is incomplete")
    return tuple(
        sorted(
            rows, key=lambda row: (row["bank_id"], row["arm_id"], row["comparison_id"])
        )
    )


def _prediction_summary(predictions: Sequence[Mapping[str, Any]]) -> dict[str, int]:
    actual = sum(row["actual"] is not None for row in predictions)
    evaluated = sum(row["error"] is not None for row in predictions)
    direction = sum(row["direction_consistent"] is not None for row in predictions)
    consistent = sum(row["direction_consistent"] is True for row in predictions)
    return {
        "n_attempted_pairs": len(predictions),
        "n_actual_defined_pairs": actual,
        "n_prediction_evaluated_pairs": evaluated,
        "n_direction_defined_pairs": direction,
        "n_direction_consistent_pairs": consistent,
    }


def _validated_confirmation(
    value: Mapping[str, Any] | None, *, ready: bool
) -> tuple[dict[str, Any], ...]:
    if value is None or not value:
        if ready:
            _fail("ready-for-review report lacks independent heldout confirmation")
        return ()
    payload = _mapping(value, label="descriptor confirmation")
    if (
        set(payload) != _CONFIRMATION_FIELDS
        or payload.get("schema_version") != "v4.7.population_descriptor_confirmation.v1"
        or payload.get("cohort") != "heldout"
        or payload.get("pooling_with_production_ci") is not False
        or payload.get("refit_performed") is not False
    ):
        _fail("descriptor confirmation schema or no-refit contract changed")
    body = {key: item for key, item in payload.items() if key != "sha256"}
    if payload.get("sha256") != canonical_digest(body):
        _fail("descriptor confirmation digest changed")
    heldout = _sequence(payload.get("heldout_pair_ids"), label="heldout pair IDs")
    if (
        len(heldout) != 32
        or any(not isinstance(pair, str) or not pair for pair in heldout)
        or len(set(heldout)) != len(heldout)
    ):
        _fail("descriptor confirmation heldout inventory changed")
    claims_raw = _sequence(payload.get("claims"), label="descriptor confirmations")
    claims: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in claims_raw:
        claim = _mapping(item, label="descriptor confirmation claim")
        claim_id = _text(claim.get("claim_id"), label="descriptor claim ID")
        if set(claim) != _CONFIRMATION_CLAIM_FIELDS or claim_id in seen:
            _fail("descriptor confirmation claim fields or identity changed")
        if (
            claim.get("primary_ci") is not None
            or claim.get("refit_performed") is not False
        ):
            _fail("heldout confirmation may not refit or borrow the primary CI")
        predictions_raw = _sequence(
            claim.get("predictions"), label="descriptor predictions"
        )
        predictions: list[Mapping[str, Any]] = []
        for prediction_value in predictions_raw:
            prediction = _mapping(prediction_value, label="descriptor prediction")
            if set(prediction) != _PREDICTION_FIELDS:
                _fail("descriptor prediction fields changed")
            for field in (
                "prediction",
                "actual",
                "error",
                "absolute_error",
                "squared_error",
            ):
                _finite_or_none(prediction.get(field), label=f"prediction {field}")
            predictions.append(prediction)
        if [row["pair_id"] for row in predictions] != list(heldout):
            _fail("descriptor predictions differ from heldout pair order")
        summary = _mapping(claim.get("summary"), label="descriptor summary")
        counts = _prediction_summary(predictions)
        if any(
            summary.get(key) != count for key, count in counts.items() if key in summary
        ):
            _fail("descriptor summary denominator differs from predictions")
        seen.add(claim_id)
        claims.append(dict(claim))
    if ready and not claims:
        _fail("ready-for-review report has no heldout confirmation claims")
    return tuple(sorted(claims, key=lambda row: row["claim_id"]))


def _validated_refinement(
    value: Mapping[str, Any] | None, *, ready: bool
) -> tuple[dict[str, Any], tuple[dict[str, Any], ...]] | None:
    if value is None or not value:
        if ready:
            _fail("ready-for-review report lacks heldout refinement")
        return None
    payload = _mapping(value, label="heldout refinement")
    if (
        set(payload) != _REFINEMENT_FIELDS
        or payload.get("schema_version") != "v4.7.population_heldout_refinement.v1"
    ):
        _fail("heldout refinement schema changed")
    pair_ids_raw = _sequence(payload.get("pair_ids"), label="refinement pair IDs")
    pair_ids = [str(pair) for pair in pair_ids_raw]
    if (
        len(pair_ids) != 8
        or any(not isinstance(pair, str) or not pair for pair in pair_ids_raw)
        or len(set(pair_ids)) != len(pair_ids)
    ):
        _fail("heldout refinement pair inventory changed")
    columns = _mapping(payload.get("columns"), label="refinement columns")
    if set(columns) != {"planning", "tracking", "flow"}:
        _fail("heldout refinement numerical columns changed")
    validated_columns: dict[str, Any] = {}
    for column, report_value in columns.items():
        report = _mapping(report_value, label=f"{column} refinement report")
        if (
            set(report) != _REFINEMENT_REPORT_FIELDS
            or report.get("schema_version")
            != "v4.7.population_calibration_comparison.v1"
            or report.get("column") != column
            or type(report.get("passes")) is not bool
        ):
            _fail(f"{column} refinement report schema changed")
        attempted = _integer(report.get("n_attempted"), label="refinement attempts")
        common = _integer(
            report.get("n_regular_common_success"),
            label="refinement regular common successes",
        )
        passed = _integer(
            report.get("n_within_tolerance"),
            label="refinement within-tolerance count",
        )
        records = _sequence(report.get("records"), label="refinement records")
        counts = _mapping(report.get("counts"), label="refinement status counts")
        if (
            len(records) != attempted
            or not 0 <= passed <= common <= attempted
            or any(type(count) is not int or count < 0 for count in counts.values())
            or sum(int(count) for count in counts.values()) != attempted
        ):
            _fail(f"{column} refinement denominator arithmetic changed")
        fraction = _finite_or_none(
            report.get("fraction_of_regular_common_success_within_tolerance"),
            label="refinement pass fraction",
        )
        expected_fraction = None if common == 0 else passed / common
        if fraction != expected_fraction:
            _fail(f"{column} refinement fraction changed")
        validated_columns[column] = dict(report)
    sensitivity_raw = _sequence(
        payload.get("claim_sensitivity"), label="claim refinement sensitivity"
    )
    sensitivity: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in sensitivity_raw:
        row = _mapping(item, label="claim refinement row")
        if set(row) != _SENSITIVITY_FIELDS:
            _fail("claim refinement fields changed")
        key = (
            _text(row.get("bank_id"), label="claim refinement bank_id"),
            _text(row.get("metric_id"), label="claim refinement metric_id"),
            _text(row.get("policy_id"), label="claim refinement policy_id"),
        )
        if key in seen:
            _fail("claim refinement scope is duplicated")
        _finite_or_none(
            row.get("mean_absolute_paired_refinement_change"),
            label="mean paired refinement change",
        )
        _finite_or_none(
            row.get("production_effect_magnitude"),
            label="production effect magnitude",
        )
        supports = _sequence(row.get("pair_support"), label="refinement pair support")
        support_ids = [
            _text(
                _mapping(support, label="refinement support").get("pair_id"),
                label="refinement support pair ID",
            )
            for support in supports
        ]
        if support_ids != pair_ids:
            _fail("claim refinement support differs from fixed pair inventory")
        seen.add(key)
        sensitivity.append(dict(row))
    if ready and not sensitivity:
        _fail("ready-for-review report lacks claim refinement sensitivity")
    return validated_columns, tuple(
        sorted(
            sensitivity,
            key=lambda row: (row["bank_id"], row["metric_id"], row["policy_id"]),
        )
    )


def _md(value: Any) -> str:
    text = " ".join(str(value).split())
    return html.escape(text, quote=False).replace("|", "&#124;").replace("`", "&#96;")


def _code(value: Any) -> str:
    return f"`{_md(value)}`"


def _format_number(value: Any) -> str:
    if value is None:
        return "not defined"
    return f"{float(value):.8g}"


def _report_link(relative: str, *, label: str | None = None) -> str:
    path = _canonical_relative(relative, label="report link")
    target = posixpath.relpath(path, start=_REPORT_ROOT)
    return f"[{_md(path if label is None else label)}](<{quote(target, safe='/._-')}>)"


def _table(headers: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    head = "| " + " | ".join(_md(value) for value in headers) + " |"
    rule = "| " + " | ".join("---" for _ in headers) + " |"
    body = ["| " + " | ".join(str(value) for value in row) + " |" for row in rows]
    return "\n".join((head, rule, *body))


def _effect_table(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return (
            "No accepted retained row was supplied for this section; no result is "
            "inferred."
        )
    body: list[list[str]] = []
    for row in rows:
        scope = row["scope"]
        uncertainty = row["uncertainty"]
        bounds = (
            "none"
            if uncertainty["lower"] is None
            else (
                f"[{_format_number(uncertainty['lower'])}, "
                f"{_format_number(uncertainty['upper'])}]"
            )
        )
        denominator = row["denominators"]
        source = row["source_identity"]
        source_path = f"{source['registered_root']}/{source['relative_path']}"
        body.append(
            [
                _md(source["stage_id"]),
                _md(scope["bank"]),
                _md(scope["cohort"]),
                _md(scope["policy"]),
                _md(row["metric_label"]),
                _md(_format_number(row["estimate"])),
                _md(scope["unit"] if scope["unit"] is not None else "dimensionless"),
                _md(f"{uncertainty['kind']}: {bounds}"),
                _md(
                    f"{denominator['defined']}/{denominator['eligible']} defined; "
                    f"{denominator['failed']} failed; {denominator['missing']} missing"
                ),
                _md(row["disposition"]),
                _report_link(source_path, label=source["source_record_id"]),
            ]
        )
    return _table(
        (
            "Stage",
            "Bank",
            "Cohort",
            "Policy",
            "Metric",
            "Estimate",
            "Unit",
            "Uncertainty",
            "Denominator / failures",
            "Disposition",
            "Canonical record",
        ),
        body,
    )


def _inventory_table(rows: Sequence[Mapping[str, Any]]) -> str:
    body = []
    for row in rows:
        root = str(row["registered_root"])
        body.append(
            [
                _md(row["stage_id"]),
                _md(row["evidence_role"]),
                _md(row["evidence_class"]),
                _md(row["completion_status"]),
                _md(row["claim_eligibility"]),
                _report_link(root),
                _code(row["files_digest"] if row["files_digest"] else "none"),
            ]
        )
    return _table(
        (
            "Stage",
            "Role",
            "Evidence class",
            "Completion",
            "Claim eligibility",
            "Root",
            "Files digest",
        ),
        body,
    )


def _claim_table(claims: Sequence[Mapping[str, Any]]) -> str:
    rows = []
    for claim in claims:
        estimand = claim["estimand"]
        uncertainty = claim["uncertainty"]
        confirmation = claim["confirmation"]
        rows.append(
            [
                _code(claim["claim_id"]),
                _md(claim["claim_family"]),
                _md(claim["text"]),
                _md(_format_number(estimand["estimate"])),
                _md(
                    f"{uncertainty.get('kind', 'unknown')}: {uncertainty.get('bounds')}"
                ),
                _md(confirmation.get("status", "unknown")),
                _md(claim["disposition"]),
                _md("; ".join(str(value) for value in claim["limitations"])),
            ]
        )
    return _table(
        (
            "Claim ID",
            "Family",
            "Retained claim text",
            "Estimate",
            "Uncertainty",
            "Confirmation",
            "Disposition",
            "Limitations",
        ),
        rows,
    )


def _joint_table(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return (
            "No joint V4.6 denominator rows are available; cross-column coverage is "
            "unrun or incomplete."
        )
    return _table(
        (
            "Bank",
            "Arm",
            "Comparison",
            "Attempted",
            "Jointly defined",
            "Asymmetric",
            "Neither",
            "Typed status counts",
        ),
        [
            [
                _md(row["bank_id"]),
                _md(row["arm_id"]),
                _md(row["comparison_id"]),
                _md(row["n_attempted_tasks"]),
                _md(row["n_jointly_defined"]),
                _md(row["n_asymmetrically_defined"]),
                _md(row["n_neither_defined"]),
                _code(strict_json(row["status_counts"], indent=None)),
            ]
            for row in rows
        ],
    )


def _confirmation_table(rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return (
            "No authenticated independent heldout descriptor confirmation was "
            "supplied; it is not treated as run."
        )
    output = []
    for row in rows:
        summary = row["summary"]
        output.append(
            [
                _code(row["claim_id"]),
                _md(row["bank_id"]),
                _md(row["metric_id"]),
                _md(row["policy_id"]),
                _md(row["status"]),
                _md(
                    f"{summary['n_prediction_evaluated_pairs']}/"
                    f"{summary['n_attempted_pairs']}"
                ),
                _md(
                    _format_number(
                        summary["equal_stratum_mean_prediction_minus_actual"]
                    )
                ),
                _md(_format_number(summary["equal_stratum_root_mean_squared_error"])),
                _md(_format_number(summary["equal_stratum_direction_consistency"])),
                "no / no",
            ]
        )
    return _table(
        (
            "Frozen descriptor claim",
            "Bank",
            "Metric",
            "Policy",
            "Status",
            "Evaluated / attempted pairs",
            "Mean prediction − actual",
            "RMSE",
            "Direction consistency",
            "Refit / pooled primary CI",
        ),
        output,
    )


def _refinement_tables(
    value: tuple[dict[str, Any], tuple[dict[str, Any], ...]] | None,
) -> str:
    if value is None:
        return (
            "No authenticated heldout refinement was supplied; numerical "
            "sensitivity is not inferred."
        )
    columns, sensitivity = value
    column_table = _table(
        (
            "Column",
            "Attempted",
            "Regular common success",
            "Within tolerance",
            "Fraction",
            "Pass",
            "Disposition counts",
            "Maxima",
        ),
        [
            [
                _md(column),
                _md(row["n_attempted"]),
                _md(row["n_regular_common_success"]),
                _md(row["n_within_tolerance"]),
                _md(
                    _format_number(
                        row["fraction_of_regular_common_success_within_tolerance"]
                    )
                ),
                _md(row["passes"]),
                _code(strict_json(row["counts"], indent=None)),
                _code(strict_json(row["maxima"], indent=None)),
            ]
            for column, row in sorted(columns.items())
        ],
    )
    sensitivity_table = _table(
        (
            "Bank",
            "Metric",
            "Policy",
            "Mean absolute refinement change",
            "Production effect magnitude",
            "Status",
            "Fixed pair support",
        ),
        [
            [
                _md(row["bank_id"]),
                _md(row["metric_id"]),
                _md(row["policy_id"]),
                _md(_format_number(row["mean_absolute_paired_refinement_change"])),
                _md(_format_number(row["production_effect_magnitude"])),
                _md(row["status"]),
                _md(len(row["pair_support"])),
            ]
            for row in sensitivity
        ],
    )
    return f"{column_table}\n\n{sensitivity_table}"


def _extension_decision(execution_status: str) -> str:
    if execution_status != "ready_for_review":
        return (
            "**Decision: defer every dimensional extension.** The present package is "
            f"{_code(execution_status)}, so the evidence-backed next action is to "
            "complete or repair the explicitly missing V4.4–V4.7 gate. A 3R study "
            "remains only a candidate question; it is not authorized or counted as "
            "work performed."
        )
    return (
        "**Decision: the next isolated scientific extension should ask a 3R "
        "redundancy question; no implementation is opened by this report.** The "
        "question is: *under the same mounted physical tasks and normalized actuator "
        "budgets, does an added posture degree of freedom change the planning, "
        "tracking, force, and flow tradeoffs attributed to the transmission?* The "
        "current planar 2R evidence cannot answer it because its shared task map does "
        "not expose a redundant task-space null direction or posture-selection policy. "
        "This recommendation follows from the verified scope boundary, not from a "
        "favorable mechanism ranking."
    )


def _report_source_identity(
    *,
    inventory: Mapping[str, Any],
    claim_ledger: Mapping[str, Any],
    readout: Mapping[str, Any],
    denominators: Sequence[Mapping[str, Any]],
    confirmation: Mapping[str, Any] | None,
    refinement: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return {
        "inventory_sha256": inventory["sha256"],
        "claim_ledger_sha256": claim_ledger["sha256"],
        "readout_sha256": readout["sha256"],
        "joint_denominators_sha256": canonical_digest(denominators),
        "confirmation_sha256": (
            None if confirmation is None or not confirmation else confirmation["sha256"]
        ),
        "refinement_sha256": (
            None
            if refinement is None or not refinement
            else canonical_digest(refinement)
        ),
    }


def _report_identity(source_identity: Mapping[str, Any]) -> str:
    return canonical_digest({"schema_version": REPORT_SCHEMA, **dict(source_identity)})


def render_trade_space_research_report(
    *,
    inventory: Mapping[str, Any],
    claim_ledger: Mapping[str, Any],
    readout: Mapping[str, Any],
    joint_denominators: Sequence[Mapping[str, Any]],
    confirmation: Mapping[str, Any] | None,
    refinement: Mapping[str, Any] | None,
) -> str:
    """Render the thirteen paper-ready topics without deriving new science."""
    inventory_rows = _validated_inventory(inventory)
    claims = _validated_claims(
        claim_ledger, inventory_digest=str(inventory["inventory_digest"])
    )
    retained_readout = _validated_readout(readout)
    _crosscheck_dependencies(
        inventory, inventory_rows, claim_ledger, claims, retained_readout
    )
    ready = retained_readout["execution_status"] == "ready_for_review"
    denominators = _validated_joint_denominators(joint_denominators, ready=ready)
    confirmations = _validated_confirmation(confirmation, ready=ready)
    refinements = _validated_refinement(refinement, ready=ready)
    rows = retained_readout["rows"]
    by_column = {
        column: [row for row in rows if row["scope"]["column"] == column]
        for column in _COLUMNS
    }
    disposition_counts = dict(
        sorted(Counter(str(claim["disposition"]) for claim in claims).items())
    )
    missing_roles = [
        str(row["evidence_role"])
        for row in inventory_rows
        if row["stage_id"] in _STAGES
        and row["completion_status"] != "verified_complete"
    ]
    execution_warning = (
        "All mandatory predecessor rows supplied to this renderer are verified and "
        "the readout is marked ready for internal review. Human review and acceptance "
        "remain pending."
        if ready
        else (
            "This is an incomplete handoff. Missing or blocked work remains visible, "
            "and neither the report nor its formatting promotes unrun science to a "
            "completed result."
        )
    )
    missing_text = "none" if not missing_roles else ", ".join(sorted(missing_roles))
    source_identity = _report_source_identity(
        inventory=inventory,
        claim_ledger=claim_ledger,
        readout=retained_readout,
        denominators=denominators,
        confirmation=confirmation,
        refinement=refinement,
    )
    report_identity = _report_identity(source_identity)

    sections = [
        "# V4.8 transmission trade-space research report",
        (
            "**Execution disposition:** "
            f"{_code(retained_readout['execution_status'])}. "
            f"**Scientific conclusion:** claim-specific; dispositions are "
            f"{_code(strict_json(disposition_counts, indent=None))}. "
            f"{execution_warning}"
        ),
        (
            f"Report identity: {_code(report_identity)}. Unfinished prerequisite "
            f"roles: {_md(missing_text)}. No universal leaderboard or combined score "
            "is defined. Owner review and acceptance remain pending."
        ),
        "## 1. Research question and explicit transmission role",
        (
            "The question is what one certified monotone kinematic transmission "
            "changes across planning, velocity generation and tracking, static force, "
            "and continuous flow when the robot, physical task, mount, normalized "
            "actuator domain, and declared numerical policy are held explicit. The "
            "comparison is not a claim that a four-bar is universally better; each "
            "retained claim below keeps its own metric, bank, policy, denominator, "
            "uncertainty, confirmation status, and limitations."
        ),
        "## 2. Physical model, coordinates, mounts, and normalized inputs",
        (
            "The accepted scope is a mounted planar 2R robot. For mechanism arm "
            "$m$, actuator coordinates $u\\in U$ map through the certified branch "
            "$q=g_m(u)$ into the shared physical joint coordinates $Q$, and the same "
            "forward kinematics gives $x=f(q)$ in task space $X$. The three retained "
            "arms are the four-bar, span-matched gearbox, and identity-on-shared-Q "
            "control. Unit rate and effort boxes are normalizations, not motor, "
            "energy, thermal, or hardware models."
        ),
        "## 3. Design and fairness controls",
        (
            "Shared physical tasks are primary; capability-normalized tracking remains "
            "a separate mode. The readout contract performs no unit conversion, cohort "
            "pooling, bank pooling, policy pooling, or outcome-selected example "
            "selection. Conditional finite-valued comparisons remain beside "
            "unconditional attempts, failures, and missingness. Neutral and "
            "application banks, production and heldout cohorts, and policy identities "
            "are therefore reported separately."
        ),
        _inventory_table(inventory_rows),
        "## 4. Shared geometry and deterministic validation",
        (
            "Differentiation gives $J_g=\\partial g_m/\\partial u$, "
            "$J_f=\\partial f/\\partial q$, and the common composition "
            "$J_{xu}=J_fJ_g$. Tangents obey $\\dot q=J_g\\dot u$ and "
            "$\\dot x=J_f\\dot q=J_{xu}\\dot u$. A task covector pulls back as "
            "$\\tau_u=J_{xu}^{T}F_x=J_g^{T}J_f^{T}F_x$, preserving virtual "
            "power. The separate bounded reproduction entry evaluates a real retained "
            "U→Q→X witness; it is a validation, not a substitute for any campaign."
        ),
        "## 5. Planning and representation/solver limitations",
        (
            "Planning rows concern actuator-travel and success under an explicit graph "
            "or solver policy and exact physical goal representation. A difference in "
            "node expansions, heuristic behavior, graph discretization, or represented "
            "goal is not by itself a physical-capability difference. Failed plans stay "
            "in the attempted denominator and do not receive a favorable finite score."
        ),
        _effect_table(by_column["planning"]),
        "## 6. Velocity/IK and tracking",
        (
            "Velocity capability is the pushforward of the normalized actuator-rate "
            "box through $J_{xu}$; inverse demand additionally depends on the named IK "
            "policy, damping, and reference scaling. Tracking tables keep raw "
            "requested demand visible beside realized error and retain common-physical "
            "and capability-normalized modes as different estimands."
        ),
        _effect_table(by_column["tracking"]),
        "## 7. Static force, rank attribution, and numerical diagnostics",
        (
            "Static force uses the covector pullback under the declared unit actuator-"
            "effort box. Finite directional capacity, bounded zero/rank-deficient "
            "status, and unavailable directions are distinct outcomes. A singular or "
            "unbounded value is diagnostic missingness, never an infinite favorable "
            "score; rank is attributed separately to transmission, task kinematics, "
            "and their composition."
        ),
        _effect_table(by_column["force"]),
        "## 8. Continuous flow and coordinate controls",
        (
            "Flow retains the declared potential, gradient definition, mobility or "
            "control policy, integration coordinate, timestep, and terminal code. The "
            "Q-coordinate and covariant controls test coordinate sensitivity; retained "
            "fixed and adaptive refinements diagnose numerical behavior without "
            "entering the fixed primary denominator. Timeout, stall, boundary exit, "
            "inverse failure, and nonfinite integration remain typed outcomes."
        ),
        _effect_table(by_column["flow"]),
        "## 9. Neutral/application-conditioned comparisons",
        (
            "The two physical task banks answer different conditioned questions and "
            "are not pooled. The table below is the exact retained claim ledger, "
            "including task-dependence claims where available; its text and numerical "
            "fields are presented without reinterpretation."
        ),
        _claim_table(claims),
        "## 10. Population, uncertainty, failures, and independent confirmation",
        (
            "Population estimates retain equal-weight geometry strata, pair/task "
            "denominators, typed failures, and their declared bootstrap or "
            "deterministic uncertainty. Heldout confirmation applies the production-"
            "frozen descriptor model with no refit and does not pool a heldout value "
            "into the production confidence interval. An undefined prediction or "
            "actual remains undefined."
        ),
        _confirmation_table(confirmations),
        "### Heldout numerical refinement",
        _refinement_tables(refinements),
        "## 11. Cross-column findings and tradeoffs",
        (
            "Cross-column panels join the same bank, task, case, and arm. The "
            "denominator matrix below reports joint definition, asymmetric definition, "
            "and neither-defined cases for every plotted metric pair. These are "
            "separate physical axes with declared favorable directions; no Pareto or "
            "dominance statement is implied unless a retained claim defines it on "
            "common tasks and policies."
        ),
        _joint_table(denominators),
        (
            "## 12. Limitations, negative results, evidence needed next, and "
            "extension decision"
        ),
        (
            "Scope is limited to planar 2R geometry, certified monotone branches, "
            "fixed physical task banks, normalized rate/effort budgets, and named "
            "numerical policies. Obstacles, dynamics, actuator energetics, "
            "manufacturing tolerance, hardware, spatial motion, and redundancy were "
            "not tested. Null, mixed, contradicted, coverage-limited, and resolution-"
            "sensitive outcomes remain in the tables rather than being converted into "
            "a favorable conclusion."
        ),
        _extension_decision(retained_readout["execution_status"]),
        (
            "Other extensions answer different questions and should remain separate: "
            "spatial geometry tests 3D task/mount effects; obstacles test collision-"
            "aware planning rather than intrinsic travel alone; dynamics plus actuator "
            "models are required for energy or torque-time claims; and hardware tests "
            "external validity, calibration drift, backlash, compliance, and "
            "measurement noise."
        ),
        "## 13. Reproduction commands and source/evidence identities",
        (
            "A fast validation is not a full campaign rerun. Every command below is "
            "explicitly selected; resume is append-only and acts only on the "
            "registered incomplete campaign after its retained identity and completed-"
            "shard hashes are checked. Derived rendering writes only to a fresh "
            "disjoint root."
        ),
        "```text\n" + "\n".join(_REPRODUCTION_COMMANDS) + "\n```",
        (
            f"Inventory SHA-256: {_code(inventory['sha256'])}; claim-ledger SHA-256: "
            f"{_code(claim_ledger['sha256'])}; readout SHA-256: "
            f"{_code(retained_readout['sha256'])}; frozen progress revision: "
            f"{_code(inventory['progress_snapshot_revision'])}. Full raw rows, "
            "machine-readable tables, manifests, environments, verification logs, and "
            "canonical inspectors remain linked through the inventory and source "
            "records above."
        ),
    ]
    return "\n\n".join(sections).rstrip() + "\n"


def _joint_denominator_summary(
    rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    fields = (
        "n_attempted_tasks",
        "n_jointly_defined",
        "n_asymmetrically_defined",
        "n_neither_defined",
    )
    totals = {field: sum(int(row[field]) for row in rows) for field in fields}
    status_counts: Counter[str] = Counter()
    by_bank: dict[str, dict[str, Any]] = {}
    for row in rows:
        bank = str(row["bank_id"])
        bank_summary = by_bank.setdefault(
            bank,
            {
                "row_count": 0,
                **{field: 0 for field in fields},
                "status_counts": Counter(),
            },
        )
        bank_summary["row_count"] += 1
        for field in fields:
            bank_summary[field] += int(row[field])
        row_statuses = cast(Mapping[str, Any], row["status_counts"])
        status_counts.update(
            {str(status): int(count) for status, count in row_statuses.items()}
        )
        cast(Counter[str], bank_summary["status_counts"]).update(
            {str(status): int(count) for status, count in row_statuses.items()}
        )
    normalized_banks = {
        bank: {
            **{key: value for key, value in summary.items() if key != "status_counts"},
            "status_counts": dict(
                sorted(cast(Counter[str], summary["status_counts"]).items())
            ),
        }
        for bank, summary in sorted(by_bank.items())
    }
    return {
        "expected_row_count": (2 * len(FROZEN_MECHANISM_IDS) * len(TRADE_SPACE_AXES)),
        "row_count": len(rows),
        "matrix_sha256": canonical_digest(rows),
        **totals,
        "status_counts": dict(sorted(status_counts.items())),
        "by_bank": normalized_banks,
    }


def render_trade_space_review_handoff(
    *,
    inventory: Mapping[str, Any],
    claim_ledger: Mapping[str, Any],
    readout: Mapping[str, Any],
    joint_denominators: Sequence[Mapping[str, Any]],
    confirmation: Mapping[str, Any] | None,
    refinement: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Build the deterministic machine-readable owner-review handoff."""
    inventory_rows = _validated_inventory(inventory)
    claims = _validated_claims(
        claim_ledger, inventory_digest=str(inventory["inventory_digest"])
    )
    retained_readout = _validated_readout(readout)
    _crosscheck_dependencies(
        inventory, inventory_rows, claim_ledger, claims, retained_readout
    )
    ready = retained_readout["execution_status"] == "ready_for_review"
    denominators = _validated_joint_denominators(joint_denominators, ready=ready)
    confirmations = _validated_confirmation(confirmation, ready=ready)
    refinements = _validated_refinement(refinement, ready=ready)
    source_identity = _report_source_identity(
        inventory=inventory,
        claim_ledger=claim_ledger,
        readout=retained_readout,
        denominators=denominators,
        confirmation=confirmation,
        refinement=refinement,
    )
    source_identity["report_identity"] = _report_identity(source_identity)

    missing_roles = sorted(
        str(row["evidence_role"])
        for row in inventory_rows
        if row["stage_id"] in _STAGES
        and row["completion_status"] != "verified_complete"
    )
    inventory_statuses = dict(
        sorted(Counter(str(row["completion_status"]) for row in inventory_rows).items())
    )
    claim_statuses = dict(
        sorted(Counter(str(claim["disposition"]) for claim in claims).items())
    )
    confirmation_statuses = dict(
        sorted(Counter(str(row["status"]) for row in confirmations).items())
    )
    if refinements is None:
        refinement_status: dict[str, Any] = {
            "present": False,
            "pair_count": 0,
            "columns": {},
            "claim_sensitivity_count": 0,
        }
    else:
        columns, sensitivity = refinements
        retained_refinement = cast(Mapping[str, Any], refinement)
        refinement_status = {
            "present": True,
            "pair_count": len(cast(Sequence[Any], retained_refinement["pair_ids"])),
            "columns": {
                column: {
                    "passes": report["passes"],
                    "n_attempted": report["n_attempted"],
                    "n_regular_common_success": report["n_regular_common_success"],
                    "n_within_tolerance": report["n_within_tolerance"],
                    "status_counts": report["counts"],
                }
                for column, report in sorted(columns.items())
            },
            "claim_sensitivity_count": len(sensitivity),
        }

    checklist_status = (
        "pending_owner_review" if ready else "blocked_by_incomplete_execution"
    )
    next_extension = (
        {
            "disposition": "conditional_candidate",
            "candidate": "3R_redundancy",
            "question": (
                "Under the same mounted physical tasks and normalized actuator "
                "budgets, does an added posture degree of freedom change the "
                "planning, tracking, force, and flow tradeoffs attributed to the "
                "transmission?"
            ),
            "implementation_opened": False,
        }
        if ready
        else {
            "disposition": "deferred_incomplete_execution",
            "candidate": None,
            "question": None,
            "implementation_opened": False,
        }
    )
    body = {
        "schema_version": REVIEW_HANDOFF_SCHEMA,
        "source_identity": source_identity,
        "execution": {
            "status": retained_readout["execution_status"],
            "ready_for_owner_review": ready,
            "mandatory_predecessors_verified": not missing_roles,
            "inventory_status_counts": inventory_statuses,
            "missing_evidence_roles": missing_roles,
            "owner_review": "pending",
            "owner_acceptance": "not_recorded",
        },
        "scientific_status": {
            "axis": "claim_specific",
            "claim_count": len(claims),
            "claim_disposition_counts": claim_statuses,
            "universal_leaderboard": False,
        },
        "joint_denominators": _joint_denominator_summary(denominators),
        "heldout_confirmation": {
            "present": bool(confirmations),
            "cohort": "heldout" if confirmations else None,
            "claim_count": len(confirmations),
            "claim_status_counts": confirmation_statuses,
            "heldout_pair_count": (
                0
                if not confirmations or confirmation is None
                else len(cast(Sequence[Any], confirmation["heldout_pair_ids"]))
            ),
            "refit_performed": False if confirmations else None,
            "pooled_with_production_ci": False if confirmations else None,
        },
        "refinement": refinement_status,
        "next_extension": next_extension,
        "reproduction_commands": list(_REPRODUCTION_COMMANDS),
        "review_checklist": [
            {
                "check_id": check_id,
                "review_question": question,
                "required_evidence": evidence,
                "status": checklist_status,
            }
            for check_id, question, evidence in _REVIEW_CHECKS
        ],
    }
    return {**body, "sha256": canonical_digest(body)}


def _validated_review_handoff(handoff: Mapping[str, Any]) -> dict[str, Any]:
    expected_fields = {
        "schema_version",
        "source_identity",
        "execution",
        "scientific_status",
        "joint_denominators",
        "heldout_confirmation",
        "refinement",
        "next_extension",
        "reproduction_commands",
        "review_checklist",
        "sha256",
    }
    if (
        set(handoff) != expected_fields
        or handoff.get("schema_version") != REVIEW_HANDOFF_SCHEMA
    ):
        _fail("review handoff schema changed")
    body = {key: value for key, value in handoff.items() if key != "sha256"}
    if handoff.get("sha256") != canonical_digest(body):
        _fail("review handoff digest changed")
    source = _mapping(handoff.get("source_identity"), label="handoff source identity")
    for field in (
        "inventory_sha256",
        "claim_ledger_sha256",
        "readout_sha256",
        "joint_denominators_sha256",
        "report_identity",
    ):
        _sha256(source.get(field), label=f"handoff {field}")
    for field in ("confirmation_sha256", "refinement_sha256"):
        if source.get(field) is not None:
            _sha256(source.get(field), label=f"handoff {field}")
    execution = _mapping(handoff.get("execution"), label="handoff execution")
    status = _text(execution.get("status"), label="handoff execution status")
    if (
        status not in {"ready_for_review", "incomplete_execution", "blocked"}
        or execution.get("owner_review") != "pending"
        or execution.get("owner_acceptance") != "not_recorded"
        or type(execution.get("ready_for_owner_review")) is not bool
        or execution.get("ready_for_owner_review") != (status == "ready_for_review")
    ):
        _fail("review handoff execution or owner-review state changed")
    scientific = _mapping(
        handoff.get("scientific_status"), label="handoff scientific status"
    )
    if (
        scientific.get("axis") != "claim_specific"
        or scientific.get("universal_leaderboard") is not False
    ):
        _fail("review handoff scientific status changed")
    denominators = _mapping(
        handoff.get("joint_denominators"), label="handoff joint denominators"
    )
    for field in (
        "row_count",
        "expected_row_count",
        "n_attempted_tasks",
        "n_jointly_defined",
        "n_asymmetrically_defined",
        "n_neither_defined",
    ):
        _integer(denominators.get(field), label=f"handoff {field}")
    if (
        denominators["n_jointly_defined"]
        + denominators["n_asymmetrically_defined"]
        + denominators["n_neither_defined"]
        != denominators["n_attempted_tasks"]
    ):
        _fail("review handoff denominator arithmetic changed")
    commands = _sequence(
        handoff.get("reproduction_commands"), label="handoff reproduction commands"
    )
    if tuple(commands) != _REPRODUCTION_COMMANDS:
        _fail("review handoff reproduction commands changed")
    checklist = _sequence(
        handoff.get("review_checklist"), label="handoff review checklist"
    )
    expected_checks = {
        check_id: (question, evidence)
        for check_id, question, evidence in _REVIEW_CHECKS
    }
    observed_checks: dict[str, Mapping[str, Any]] = {}
    for item in checklist:
        row = _mapping(item, label="handoff review check")
        check_id = _text(row.get("check_id"), label="handoff review check ID")
        if (
            set(row) != {"check_id", "review_question", "required_evidence", "status"}
            or check_id in observed_checks
            or expected_checks.get(check_id)
            != (row.get("review_question"), row.get("required_evidence"))
            or row.get("status")
            not in {"pending_owner_review", "blocked_by_incomplete_execution"}
        ):
            _fail("review handoff checklist changed")
        observed_checks[check_id] = row
    if set(observed_checks) != set(expected_checks):
        _fail("review handoff checklist is incomplete")
    confirmation_status = _mapping(
        handoff.get("heldout_confirmation"), label="handoff confirmation"
    )
    if confirmation_status.get("present") is True and (
        confirmation_status.get("cohort") != "heldout"
        or confirmation_status.get("refit_performed") is not False
        or confirmation_status.get("pooled_with_production_ci") is not False
    ):
        _fail("review handoff no-refit confirmation changed")
    next_extension = _mapping(
        handoff.get("next_extension"), label="handoff next extension"
    )
    if next_extension.get("implementation_opened") is not False:
        _fail("review handoff may not open an extension")
    if status == "ready_for_review":
        if (
            denominators["row_count"] != denominators["expected_row_count"]
            or next_extension.get("candidate") != "3R_redundancy"
            or next_extension.get("disposition") != "conditional_candidate"
        ):
            _fail("ready review handoff is incomplete")
    elif (
        next_extension.get("candidate") is not None
        or next_extension.get("disposition") != "deferred_incomplete_execution"
    ):
        _fail("incomplete review handoff may not select an extension")
    return dict(handoff)


def render_trade_space_review_handoff_markdown(
    handoff: Mapping[str, Any],
) -> str:
    """Render the authenticated handoff as the retained REVIEW_HANDOFF.md."""
    retained = _validated_review_handoff(handoff)
    source = cast(Mapping[str, Any], retained["source_identity"])
    execution = cast(Mapping[str, Any], retained["execution"])
    scientific = cast(Mapping[str, Any], retained["scientific_status"])
    denominators = cast(Mapping[str, Any], retained["joint_denominators"])
    confirmation = cast(Mapping[str, Any], retained["heldout_confirmation"])
    refinement = cast(Mapping[str, Any], retained["refinement"])
    checklist = cast(Sequence[Mapping[str, Any]], retained["review_checklist"])
    source_rows = [
        [_md(field), _code("not present" if value is None else value)]
        for field, value in sorted(source.items())
    ]
    bank_rows = [
        [
            _md(bank),
            _md(summary["row_count"]),
            _md(summary["n_attempted_tasks"]),
            _md(summary["n_jointly_defined"]),
            _md(summary["n_asymmetrically_defined"]),
            _md(summary["n_neither_defined"]),
            _code(strict_json(summary["status_counts"], indent=None)),
        ]
        for bank, summary in sorted(
            cast(Mapping[str, Mapping[str, Any]], denominators["by_bank"]).items()
        )
    ]
    checklist_lines = [
        (
            f"- [ ] **{_md(item['check_id'])}** "
            f"({_code(item['status'])}) — {_md(item['review_question'])} "
            f"Required evidence: {_md(item['required_evidence'])}"
        )
        for item in checklist
    ]
    next_extension = cast(Mapping[str, Any], retained["next_extension"])
    next_text = (
        "A 3R redundancy question is a conditional candidate only. No implementation "
        "has been opened, and owner review does not authorize it."
        if next_extension["candidate"] == "3R_redundancy"
        else "Every extension is deferred until incomplete execution is resolved."
    )
    claim_dispositions = _code(
        strict_json(scientific["claim_disposition_counts"], indent=None)
    )
    sections = [
        "# V4.8 completion review handoff",
        (
            f"**Execution:** {_code(execution['status'])}. **Owner review:** "
            "`pending`. Owner review and acceptance remain pending. Internal "
            "readiness is not owner acceptance."
        ),
        (
            f"Handoff SHA-256: {_code(retained['sha256'])}. Scientific conclusions "
            f"remain {_code(scientific['axis'])}; dispositions are "
            f"{claim_dispositions}. "
            "No universal leaderboard is defined."
        ),
        "## Exact source and evidence identities",
        _table(("Identity", "SHA-256"), source_rows),
        "## Exact status and denominator handoff",
        (
            f"Inventory status counts: "
            f"{_code(strict_json(execution['inventory_status_counts'], indent=None))}. "
            f"Missing evidence roles: "
            f"{_code(strict_json(execution['missing_evidence_roles'], indent=None))}."
        ),
        (
            f"Joint comparison matrix: {_md(denominators['row_count'])} / "
            f"{_md(denominators['expected_row_count'])} rows; "
            f"attempted {_md(denominators['n_attempted_tasks'])}; jointly defined "
            f"{_md(denominators['n_jointly_defined'])}; asymmetrically defined "
            f"{_md(denominators['n_asymmetrically_defined'])}; neither defined "
            f"{_md(denominators['n_neither_defined'])}; statuses "
            f"{_code(strict_json(denominators['status_counts'], indent=None))}."
        ),
        _table(
            (
                "Bank",
                "Rows",
                "Attempted",
                "Joint",
                "Asymmetric",
                "Neither",
                "Statuses",
            ),
            bank_rows,
        ),
        (
            f"Independent heldout confirmation present: "
            f"{_code(confirmation['present'])}; claims "
            f"{_md(confirmation['claim_count'])}; heldout pairs "
            f"{_md(confirmation['heldout_pair_count'])}; refit "
            f"{_code(confirmation['refit_performed'])}; pooled with production CI "
            f"{_code(confirmation['pooled_with_production_ci'])}; statuses "
            f"{_code(strict_json(confirmation['claim_status_counts'], indent=None))}."
        ),
        (
            f"Heldout numerical refinement present: {_code(refinement['present'])}; "
            f"pairs {_md(refinement['pair_count'])}; column status "
            f"{_code(strict_json(refinement['columns'], indent=None))}; claim "
            f"sensitivity rows {_md(refinement['claim_sensitivity_count'])}."
        ),
        "## Review checklist",
        "\n".join(checklist_lines),
        (
            "Checklist boxes remain open for owner review. Their presence does not "
            "claim that an unobserved browser, replay, or scientific audit ran."
        ),
        "## Reproduction, verification, and resume commands",
        "```text\n" + "\n".join(_REPRODUCTION_COMMANDS) + "\n```",
        "## Next-extension disposition",
        next_text,
    ]
    return "\n\n".join(sections).rstrip() + "\n"


__all__ = [
    "REPORT_SCHEMA",
    "REVIEW_HANDOFF_SCHEMA",
    "TradeSpaceReportError",
    "render_trade_space_research_report",
    "render_trade_space_review_handoff",
    "render_trade_space_review_handoff_markdown",
]
