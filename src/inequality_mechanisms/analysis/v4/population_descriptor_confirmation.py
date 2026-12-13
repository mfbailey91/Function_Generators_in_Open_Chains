"""Production-frozen descriptor models and no-refit V4.7 confirmation.

This layer consumes the mechanism-level estimand reports produced by
``analyze_paired_population``.  It never reads task rows as independent
observations and never fits, selects, or repairs a model from heldout outcomes.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

import numpy as np

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.experiments.v4.paired_population_bank import (
    DESCRIPTOR_SAMPLE_COUNT,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    population_allocation,
)

MODEL_FREEZE_SCHEMA = "v4.7.population_descriptor_model_freeze.v1"
CONFIRMATION_SCHEMA = "v4.7.population_descriptor_confirmation.v1"
DESCRIPTOR_SCHEMA = "v4.7.population_descriptor_vector.v1"
MODEL_SCHEMA = "v4.7.population_descriptor_ols.v1"
MODEL_ALGORITHM = "complete_case_ols_all_predeclared_descriptors_standardized_v1"

FEATURE_IDS = (
    "gain_variation",
    "gain_asymmetry",
    "minimum_abs_gain",
    "maximum_abs_gain",
    "mean_input_span",
    "mean_output_span",
)
FEATURE_DEFINITIONS = {
    "gain_variation": (
        "arithmetic mean of the two within-axis population variances of "
        "log(abs(dq/du)) at the frozen 65 equal-Q samples"
    ),
    "gain_asymmetry": (
        "absolute difference between the two within-axis arithmetic means of "
        "abs(dq/du) at the frozen 65 equal-Q samples"
    ),
    "minimum_abs_gain": "minimum abs(dq/du) over both frozen axis sample sets",
    "maximum_abs_gain": "maximum abs(dq/du) over both frozen axis sample sets",
    "mean_input_span": "arithmetic mean of the two certified input spans",
    "mean_output_span": "arithmetic mean of the two certified output spans",
}

_SOURCE_FIELDS = {
    "campaign_id",
    "source_git_revision",
    "config_digest",
    "population_bank_digest",
    "task_bank_digest",
}
_DIGEST_SOURCE_FIELDS = {
    "config_digest",
    "population_bank_digest",
    "task_bank_digest",
}
_ALLOWED_BANKS = {"neutral", "application"}
_ALLOWED_METRICS = {
    "planning_actuator_travel",
    "tracking_rms_error",
    "directional_force_log_ratio",
    "flow_convergence_time",
    "task_success",
}
_POLICIES_BY_METRIC = {
    "planning_actuator_travel": {"dijkstra", "astar"},
    "tracking_rms_error": {"dls_0_05_uniform_scale"},
    "directional_force_log_ratio": {"unit_task_direction"},
    "flow_convergence_time": {
        "u_euclidean",
        "q_euclidean",
        "u_covariant_q_control",
    },
    "task_success": {
        "dijkstra",
        "astar",
        "dls_0_05_uniform_scale",
        "unit_task_direction",
        "u_euclidean",
        "q_euclidean",
        "u_covariant_q_control",
    },
}
_PAIR_ROW_FIELDS = {
    "pair_id",
    "stratum",
    "available_task_weight",
    "n_defined_tasks",
    "n_attempted_tasks",
    "mean",
}
_MODEL_FIELDS = {
    "schema_version",
    "claim_id",
    "bank_id",
    "metric_id",
    "policy_id",
    "production_report_sha256",
    "algorithm",
    "feature_ids",
    "standardization",
    "training_pair_ids",
    "undefined_target_pair_ids",
    "n_allocated_production_pairs",
    "n_training_pairs",
    "training_target_sha256",
    "status",
    "failure_detail",
    "design_rank",
    "singular_values",
    "intercept",
    "coefficients",
    "training_rmse",
    "model_sha256",
}


class PopulationDescriptorConfirmationError(ValueError):
    """Descriptor, freeze, claim, or heldout identities are invalid."""


def _digest(value: Any) -> str:
    try:
        encoded = strict_json(value, indent=None).encode("utf-8")
    except ValueError as exc:
        raise PopulationDescriptorConfirmationError(
            "descriptor confirmation requires finite canonical JSON"
        ) from exc
    return hashlib.sha256(encoded).hexdigest()


def _finite(value: Any, *, label: str, positive: bool = False) -> float:
    if isinstance(value, bool) or type(value) not in (int, float):
        raise PopulationDescriptorConfirmationError(f"{label} must be numeric")
    result = float(value)
    if not math.isfinite(result) or (positive and result <= 0.0):
        qualifier = "positive finite" if positive else "finite"
        raise PopulationDescriptorConfirmationError(f"{label} must be {qualifier}")
    return result


def _close(actual: float, expected: float) -> bool:
    return math.isclose(actual, expected, rel_tol=2e-12, abs_tol=2e-14)


def _source_identity(value: Mapping[str, Any]) -> dict[str, str]:
    if set(value) != _SOURCE_FIELDS:
        raise PopulationDescriptorConfirmationError(
            "descriptor source identity fields changed"
        )
    output: dict[str, str] = {}
    for field in sorted(_SOURCE_FIELDS):
        item = value[field]
        if not isinstance(item, str) or not item:
            raise PopulationDescriptorConfirmationError(
                f"descriptor source identity {field} is missing"
            )
        output[field] = item
    if (
        re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", output["source_git_revision"])
        is None
    ):
        raise PopulationDescriptorConfirmationError(
            "descriptor source revision is not a full Git identity"
        )
    for field in _DIGEST_SOURCE_FIELDS:
        if re.fullmatch(r"[0-9a-f]{64}", output[field]) is None:
            raise PopulationDescriptorConfirmationError(
                f"descriptor source identity {field} is not a SHA-256"
            )
    return output


def _bank_body_digest(bank: Mapping[str, Any]) -> str:
    return _digest({key: value for key, value in bank.items() if key != "sha256"})


def _validated_bank(
    bank: Mapping[str, Any], source_identity: Mapping[str, str]
) -> tuple[dict[str, Mapping[str, Any]], Any]:
    if bank.get("schema_version") != "v4.7.paired_population_geometry_bank.v1":
        raise PopulationDescriptorConfirmationError(
            "population bank schema differs from the frozen geometry bank"
        )
    digest = bank.get("sha256")
    if (
        not isinstance(digest, str)
        or re.fullmatch(r"[0-9a-f]{64}", digest) is None
        or digest != _bank_body_digest(bank)
        or digest != source_identity["population_bank_digest"]
    ):
        raise PopulationDescriptorConfirmationError(
            "population bank digest differs from the frozen source identity"
        )
    if bank.get("task_bank_digest") != source_identity["task_bank_digest"]:
        raise PopulationDescriptorConfirmationError(
            "population bank references another physical task bank"
        )
    if bank.get("source_revision") != source_identity["source_git_revision"]:
        raise PopulationDescriptorConfirmationError(
            "population bank source revision differs from the model source"
        )
    pairs = bank.get("pairs")
    if not isinstance(pairs, Sequence) or isinstance(pairs, (str, bytes)):
        raise PopulationDescriptorConfirmationError("population pairs are missing")
    indexed: dict[str, Mapping[str, Any]] = {}
    for pair in pairs:
        if not isinstance(pair, Mapping):
            raise PopulationDescriptorConfirmationError(
                "population pair must be an object"
            )
        pair_id = pair.get("pair_id")
        if not isinstance(pair_id, str) or not pair_id or pair_id in indexed:
            raise PopulationDescriptorConfirmationError(
                "population pair identity is missing or duplicated"
            )
        indexed[pair_id] = pair
    try:
        allocation = population_allocation(bank)
    except (KeyError, TypeError, ValueError) as exc:
        raise PopulationDescriptorConfirmationError(
            "population allocation is incomplete"
        ) from exc
    if set(indexed) != set(allocation.stratum_of_pair):
        raise PopulationDescriptorConfirmationError(
            "population descriptors differ from the allocated pool"
        )
    return indexed, allocation


def _axis_descriptor(value: Any, *, expected_axis: int) -> dict[str, float]:
    if not isinstance(value, Mapping):
        raise PopulationDescriptorConfirmationError("axis descriptor must be an object")
    fields = {
        "axis",
        "q_samples",
        "log_abs_gain",
        "log_gain_variance",
        "mean_abs_gain",
        "min_abs_gain",
        "max_abs_gain",
        "input_span",
        "output_span",
    }
    if set(value) != fields or value.get("axis") != expected_axis:
        raise PopulationDescriptorConfirmationError(
            "axis descriptor fields or ordering changed"
        )
    q_samples = value["q_samples"]
    log_gains = value["log_abs_gain"]
    if (
        not isinstance(q_samples, Sequence)
        or isinstance(q_samples, (str, bytes))
        or not isinstance(log_gains, Sequence)
        or isinstance(log_gains, (str, bytes))
        or len(q_samples) != DESCRIPTOR_SAMPLE_COUNT
        or len(log_gains) != DESCRIPTOR_SAMPLE_COUNT
    ):
        raise PopulationDescriptorConfirmationError(
            "axis descriptor does not retain the frozen 65-point sample"
        )
    q = [_finite(item, label="descriptor Q sample") for item in q_samples]
    logs = [_finite(item, label="descriptor log gain") for item in log_gains]
    if any(right <= left for left, right in zip(q[:-1], q[1:], strict=True)):
        raise PopulationDescriptorConfirmationError(
            "descriptor Q samples must be strictly increasing"
        )
    q_step = (q[-1] - q[0]) / (DESCRIPTOR_SAMPLE_COUNT - 1)
    if any(not _close(value, q[0] + index * q_step) for index, value in enumerate(q)):
        raise PopulationDescriptorConfirmationError(
            "descriptor Q samples must be the frozen equal-Q fractions"
        )
    try:
        gains = [math.exp(item) for item in logs]
    except OverflowError as exc:
        raise PopulationDescriptorConfirmationError(
            "descriptor log gain cannot be represented finitely"
        ) from exc
    if any(not math.isfinite(gain) or gain <= 0.0 for gain in gains):
        raise PopulationDescriptorConfirmationError(
            "descriptor log gain does not represent a positive finite gain"
        )
    mean_log = math.fsum(logs) / len(logs)
    variance = math.fsum((item - mean_log) ** 2 for item in logs) / len(logs)
    mean_gain = math.fsum(gains) / len(gains)
    expected = {
        "log_gain_variance": variance,
        "mean_abs_gain": mean_gain,
        "min_abs_gain": min(gains),
        "max_abs_gain": max(gains),
    }
    output: dict[str, float] = {}
    for field, calculated in expected.items():
        observed = _finite(
            value[field], label=f"axis {field}", positive=field != "log_gain_variance"
        )
        if not _close(observed, calculated):
            raise PopulationDescriptorConfirmationError(
                f"axis {field} differs from its retained samples"
            )
        output[field] = observed
    for field in ("input_span", "output_span"):
        output[field] = _finite(value[field], label=f"axis {field}", positive=True)
    return output


def population_descriptor_vector(pair: Mapping[str, Any]) -> dict[str, Any]:
    """Reduce only the six predeclared geometry descriptors for one pair."""
    descriptors = pair.get("descriptors")
    if not isinstance(descriptors, Mapping) or set(descriptors) != {
        "axes",
        "mean_log_gain_variance",
        "gain_asymmetry",
        "min_abs_gain",
        "max_abs_gain",
    }:
        raise PopulationDescriptorConfirmationError(
            "pair descriptor fields differ from the prospective contract"
        )
    axes = descriptors["axes"]
    if (
        not isinstance(axes, Sequence)
        or isinstance(axes, (str, bytes))
        or len(axes) != 2
    ):
        raise PopulationDescriptorConfirmationError(
            "pair descriptor requires exactly two axes"
        )
    rows = [_axis_descriptor(axes[index], expected_axis=index) for index in range(2)]
    calculated = {
        "gain_variation": 0.5 * math.fsum(row["log_gain_variance"] for row in rows),
        "gain_asymmetry": abs(rows[0]["mean_abs_gain"] - rows[1]["mean_abs_gain"]),
        "minimum_abs_gain": min(row["min_abs_gain"] for row in rows),
        "maximum_abs_gain": max(row["max_abs_gain"] for row in rows),
        "mean_input_span": 0.5 * math.fsum(row["input_span"] for row in rows),
        "mean_output_span": 0.5 * math.fsum(row["output_span"] for row in rows),
    }
    inherited = {
        "gain_variation": descriptors["mean_log_gain_variance"],
        "gain_asymmetry": descriptors["gain_asymmetry"],
        "minimum_abs_gain": descriptors["min_abs_gain"],
        "maximum_abs_gain": descriptors["max_abs_gain"],
    }
    for field, value in inherited.items():
        observed = _finite(value, label=f"pair {field}")
        if not _close(observed, calculated[field]):
            raise PopulationDescriptorConfirmationError(
                f"pair {field} differs from its two-axis reduction"
            )
    pair_id = pair.get("pair_id")
    if not isinstance(pair_id, str) or not pair_id:
        raise PopulationDescriptorConfirmationError("descriptor pair ID is missing")
    return {
        "schema_version": DESCRIPTOR_SCHEMA,
        "pair_id": pair_id,
        "features": {field: calculated[field] for field in FEATURE_IDS},
    }


def _descriptor_contract() -> dict[str, Any]:
    return {
        "schema_version": DESCRIPTOR_SCHEMA,
        "feature_ids": list(FEATURE_IDS),
        "definitions": dict(FEATURE_DEFINITIONS),
        "axis_sample_count": DESCRIPTOR_SAMPLE_COUNT,
        "axis_reduction": "unweighted_arithmetic_mean_across_two_robot_joints",
        "model_algorithm": MODEL_ALGORITHM,
        "feature_selection": "none_all_six_features_required",
        "standardization_population": (
            "all_128_allocated_production_pairs_before_target_availability_filter"
        ),
        "target": "production_estimator_pair_mean",
    }


def _claim_tuple(value: Sequence[str]) -> tuple[str, str, str]:
    if len(value) != 3 or any(not isinstance(item, str) or not item for item in value):
        raise PopulationDescriptorConfirmationError(
            "claim identity must be (bank_id, metric_id, policy_id)"
        )
    bank_id, metric_id, policy_id = value
    if (
        bank_id not in _ALLOWED_BANKS
        or metric_id not in _ALLOWED_METRICS
        or policy_id not in _POLICIES_BY_METRIC[metric_id]
    ):
        raise PopulationDescriptorConfirmationError(
            "claim bank, metric, or policy is outside the prospective estimands"
        )
    return bank_id, metric_id, policy_id


def _claim_id(claim: tuple[str, str, str]) -> str:
    return _digest({"bank_id": claim[0], "metric_id": claim[1], "policy_id": claim[2]})


def _report_claim(report: Mapping[str, Any]) -> tuple[str, str, str]:
    bank_id = report.get("bank_id")
    metric_id = report.get("metric_id")
    policy_id = report.get("policy_id")
    if not all(isinstance(item, str) for item in (bank_id, metric_id, policy_id)):
        raise PopulationDescriptorConfirmationError(
            "estimand report claim identity is missing"
        )
    assert isinstance(bank_id, str)
    assert isinstance(metric_id, str)
    assert isinstance(policy_id, str)
    return _claim_tuple((bank_id, metric_id, policy_id))


def _validate_estimand_report(
    report: Mapping[str, Any],
    *,
    claim: tuple[str, str, str],
    cohort: str,
    expected_pair_ids: Sequence[str],
    stratum_of_pair: Mapping[str, int],
) -> dict[str, Mapping[str, Any]]:
    if (
        report.get("schema_version") != "v4.7.paired_population_estimand.v1"
        or report.get("cohort") != cohort
        or _report_claim(report) != claim
        or report.get("contrast") != "fourbar_minus_span_matched_gearbox"
        or report.get("independent_unit") != "two_axis_mechanism_pair"
        or report.get("conditioning")
        != (
            "all_attempted_tasks"
            if claim[1] == "task_success"
            else "defined_paired_task_rows"
        )
    ):
        raise PopulationDescriptorConfirmationError(
            "estimand report schema, cohort, claim, or contrast changed"
        )
    rows = report.get("pairs")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise PopulationDescriptorConfirmationError("estimand pair rows are missing")
    indexed: dict[str, Mapping[str, Any]] = {}
    for row in rows:
        if not isinstance(row, Mapping) or set(row) != _PAIR_ROW_FIELDS:
            raise PopulationDescriptorConfirmationError(
                "estimand pair row fields changed"
            )
        pair_id = row.get("pair_id")
        if not isinstance(pair_id, str) or pair_id in indexed:
            raise PopulationDescriptorConfirmationError(
                "estimand pair ID is missing or duplicated"
            )
        if row.get("stratum") != stratum_of_pair.get(pair_id):
            raise PopulationDescriptorConfirmationError(
                "estimand pair belongs to another descriptor stratum"
            )
        weight = _finite(
            row.get("available_task_weight"), label="available task weight"
        )
        if not 0.0 <= weight <= 1.0:
            raise PopulationDescriptorConfirmationError(
                "available task weight must lie in [0,1]"
            )
        defined = row.get("n_defined_tasks")
        attempted = row.get("n_attempted_tasks")
        if (
            type(defined) is not int
            or type(attempted) is not int
            or attempted != 64
            or not 0 <= defined <= attempted
        ):
            raise PopulationDescriptorConfirmationError(
                "estimand task counts are invalid"
            )
        mean = row.get("mean")
        if mean is not None:
            _finite(mean, label="pair target mean")
            if defined == 0 or weight <= 0.0:
                raise PopulationDescriptorConfirmationError(
                    "defined pair target requires positive task support"
                )
        elif defined != 0 or weight != 0.0:
            raise PopulationDescriptorConfirmationError(
                "undefined pair target must have zero defined tasks"
            )
        if not math.isclose(weight, defined / attempted, rel_tol=0.0, abs_tol=1e-12):
            raise PopulationDescriptorConfirmationError(
                "available task weight differs from the frozen equal weights"
            )
        indexed[pair_id] = row
    if (
        tuple(sorted(indexed)) != tuple(sorted(expected_pair_ids))
        or report.get("n_pairs") != len(expected_pair_ids)
        or report.get("n_defined_pairs")
        != sum(row["mean"] is not None for row in indexed.values())
    ):
        raise PopulationDescriptorConfirmationError(
            "estimand report does not cover the exact allocated pair cohort"
        )
    _digest(report)
    return indexed


def _standardization(
    descriptors: Mapping[str, Mapping[str, Any]], pair_ids: Sequence[str]
) -> dict[str, dict[str, float]]:
    output: dict[str, dict[str, float]] = {}
    for feature in FEATURE_IDS:
        values = [
            float(descriptors[pair_id]["features"][feature]) for pair_id in pair_ids
        ]
        mean = math.fsum(values) / len(values)
        scale = math.sqrt(
            math.fsum((value - mean) ** 2 for value in values) / len(values)
        )
        output[feature] = {"mean": mean, "population_scale": scale}
    return output


def _fit_model(
    *,
    claim: tuple[str, str, str],
    report: Mapping[str, Any],
    rows: Mapping[str, Mapping[str, Any]],
    descriptors: Mapping[str, Mapping[str, Any]],
    production_pair_ids: Sequence[str],
    standardization: Mapping[str, Mapping[str, float]],
) -> dict[str, Any]:
    defined_ids = [
        pair_id for pair_id in production_pair_ids if rows[pair_id]["mean"] is not None
    ]
    undefined_ids = [
        pair_id for pair_id in production_pair_ids if rows[pair_id]["mean"] is None
    ]
    base: dict[str, Any] = {
        "schema_version": MODEL_SCHEMA,
        "claim_id": _claim_id(claim),
        "bank_id": claim[0],
        "metric_id": claim[1],
        "policy_id": claim[2],
        "production_report_sha256": _digest(report),
        "algorithm": MODEL_ALGORITHM,
        "feature_ids": list(FEATURE_IDS),
        "standardization": {
            feature: dict(standardization[feature]) for feature in FEATURE_IDS
        },
        "training_pair_ids": defined_ids,
        "undefined_target_pair_ids": undefined_ids,
        "n_allocated_production_pairs": len(production_pair_ids),
        "n_training_pairs": len(defined_ids),
        "training_target_sha256": _digest(
            [[pair_id, rows[pair_id]["mean"]] for pair_id in production_pair_ids]
        ),
    }
    zero_scale = [
        feature
        for feature in FEATURE_IDS
        if float(standardization[feature]["population_scale"]) <= 0.0
    ]
    if zero_scale:
        body = {
            **base,
            "status": "unavailable_zero_descriptor_variance",
            "failure_detail": {"zero_scale_feature_ids": zero_scale},
            "design_rank": None,
            "singular_values": None,
            "intercept": None,
            "coefficients": None,
            "training_rmse": None,
        }
        return {**body, "model_sha256": _digest(body)}
    required_rank = len(FEATURE_IDS) + 1
    defined_strata = {int(rows[pair_id]["stratum"]) for pair_id in defined_ids}
    if len(defined_ids) < required_rank or defined_strata != set(range(4)):
        body = {
            **base,
            "status": "unavailable_insufficient_defined_targets",
            "failure_detail": {
                "required_rank": required_rank,
                "requires_each_stratum": True,
            },
            "design_rank": None,
            "singular_values": None,
            "intercept": None,
            "coefficients": None,
            "training_rmse": None,
        }
        return {**body, "model_sha256": _digest(body)}
    matrix = np.asarray(
        [
            [
                1.0,
                *[
                    (
                        float(descriptors[pair_id]["features"][feature])
                        - float(standardization[feature]["mean"])
                    )
                    / float(standardization[feature]["population_scale"])
                    for feature in FEATURE_IDS
                ],
            ]
            for pair_id in defined_ids
        ],
        dtype=np.float64,
    )
    targets = np.asarray([float(rows[pair_id]["mean"]) for pair_id in defined_ids])
    coefficients, _, rank, singulars = np.linalg.lstsq(matrix, targets, rcond=None)
    if not np.isfinite(coefficients).all() or not np.isfinite(singulars).all():
        raise PopulationDescriptorConfirmationError(
            "production descriptor fit returned nonfinite values"
        )
    if int(rank) != required_rank:
        body = {
            **base,
            "status": "unavailable_rank_deficient_design",
            "failure_detail": {"required_rank": required_rank},
            "design_rank": int(rank),
            "singular_values": singulars.tolist(),
            "intercept": None,
            "coefficients": None,
            "training_rmse": None,
        }
        return {**body, "model_sha256": _digest(body)}
    fitted = matrix @ coefficients
    rmse = float(np.sqrt(np.mean((fitted - targets) ** 2)))
    body = {
        **base,
        "status": "frozen_available",
        "failure_detail": None,
        "design_rank": int(rank),
        "singular_values": singulars.tolist(),
        "intercept": float(coefficients[0]),
        "coefficients": {
            feature: float(coefficients[index + 1])
            for index, feature in enumerate(FEATURE_IDS)
        },
        "training_rmse": rmse,
    }
    return {**body, "model_sha256": _digest(body)}


def freeze_population_descriptor_models(
    production_reports: Sequence[Mapping[str, Any]],
    *,
    population_bank: Mapping[str, Any],
    source_identity: Mapping[str, Any],
    claim_identities: Sequence[Sequence[str]],
) -> dict[str, Any]:
    """Fit only the declared production claims and freeze every source binding."""
    source = _source_identity(source_identity)
    pair_index, allocation = _validated_bank(population_bank, source)
    claims = [_claim_tuple(claim) for claim in claim_identities]
    if not claims or len(set(claims)) != len(claims):
        raise PopulationDescriptorConfirmationError(
            "claim list must be nonempty and duplicate-free"
        )
    reports: dict[tuple[str, str, str], Mapping[str, Any]] = {}
    for report in production_reports:
        claim = _report_claim(report)
        if claim in reports:
            raise PopulationDescriptorConfirmationError(
                "duplicate production report for one claim"
            )
        reports[claim] = report
    if set(reports) != set(claims):
        raise PopulationDescriptorConfirmationError(
            "production reports differ from the frozen claim list"
        )
    production_ids = tuple(allocation.pairs_by_cohort["production"])
    descriptors = {
        pair_id: population_descriptor_vector(pair_index[pair_id])
        for pair_id in production_ids
    }
    descriptor_rows_sha256 = _digest(
        [[pair_id, descriptors[pair_id]] for pair_id in production_ids]
    )
    standardization = _standardization(descriptors, production_ids)
    frozen_claims: list[dict[str, Any]] = []
    claim_ledger: list[dict[str, str]] = []
    for claim in claims:
        report = reports[claim]
        rows = _validate_estimand_report(
            report,
            claim=claim,
            cohort="production",
            expected_pair_ids=production_ids,
            stratum_of_pair=allocation.stratum_of_pair,
        )
        model = _fit_model(
            claim=claim,
            report=report,
            rows=rows,
            descriptors=descriptors,
            production_pair_ids=production_ids,
            standardization=standardization,
        )
        claim_row = {
            "claim_id": _claim_id(claim),
            "bank_id": claim[0],
            "metric_id": claim[1],
            "policy_id": claim[2],
            "production_report_sha256": _digest(report),
            "model": model,
        }
        frozen_claims.append(claim_row)
        claim_ledger.append(
            {
                "claim_id": str(claim_row["claim_id"]),
                "bank_id": str(claim_row["bank_id"]),
                "metric_id": str(claim_row["metric_id"]),
                "policy_id": str(claim_row["policy_id"]),
                "production_report_sha256": str(claim_row["production_report_sha256"]),
            }
        )
    body = {
        "schema_version": MODEL_FREEZE_SCHEMA,
        "source_identity": source,
        "descriptor_contract": _descriptor_contract(),
        "production_pair_ids": list(production_ids),
        "production_descriptor_rows_sha256": descriptor_rows_sha256,
        "claim_list_sha256": _digest(claim_ledger),
        "claims": frozen_claims,
        "heldout_access_status": "not_opened_during_model_freeze",
    }
    return {**body, "sha256": _digest(body)}


def verify_population_descriptor_model_freeze(
    freeze: Mapping[str, Any],
    *,
    production_reports: Sequence[Mapping[str, Any]],
    population_bank: Mapping[str, Any],
    source_identity: Mapping[str, Any],
    claim_identities: Sequence[Sequence[str]],
) -> dict[str, int]:
    """Independently rebuild the freeze from production reports and geometry."""
    expected = freeze_population_descriptor_models(
        production_reports,
        population_bank=population_bank,
        source_identity=source_identity,
        claim_identities=claim_identities,
    )
    if strict_json(freeze, indent=None) != strict_json(expected, indent=None):
        raise PopulationDescriptorConfirmationError(
            "stored descriptor freeze differs from its production sources"
        )
    return {
        "n_claims": len(expected["claims"]),
        "n_production_pairs": len(expected["production_pair_ids"]),
        "n_available_models": sum(
            claim["model"]["status"] == "frozen_available"
            for claim in expected["claims"]
        ),
    }


def _validate_frozen_model(
    model: Mapping[str, Any],
    *,
    claim: tuple[str, str, str],
    production_report_sha256: str,
    production_pair_ids: Sequence[str],
    expected_standardization: Mapping[str, Mapping[str, float]],
) -> None:
    if (
        set(model) != _MODEL_FIELDS
        or model.get("schema_version") != MODEL_SCHEMA
        or model.get("claim_id") != _claim_id(claim)
        or model.get("bank_id") != claim[0]
        or model.get("metric_id") != claim[1]
        or model.get("policy_id") != claim[2]
        or model.get("production_report_sha256") != production_report_sha256
        or model.get("algorithm") != MODEL_ALGORITHM
        or model.get("feature_ids") != list(FEATURE_IDS)
        or model.get("n_allocated_production_pairs") != len(production_pair_ids)
    ):
        raise PopulationDescriptorConfirmationError(
            "frozen descriptor model identity or fields changed"
        )
    for field in (
        "model_sha256",
        "production_report_sha256",
        "training_target_sha256",
    ):
        value = model.get(field)
        if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
            raise PopulationDescriptorConfirmationError(
                f"frozen descriptor model {field} is invalid"
            )
    if model["model_sha256"] != _digest(
        {key: value for key, value in model.items() if key != "model_sha256"}
    ):
        raise PopulationDescriptorConfirmationError(
            "frozen descriptor model digest changed"
        )
    standardization = model.get("standardization")
    if not isinstance(standardization, Mapping) or set(standardization) != set(
        FEATURE_IDS
    ):
        raise PopulationDescriptorConfirmationError(
            "frozen descriptor standardization fields changed"
        )
    scales: dict[str, float] = {}
    for feature in FEATURE_IDS:
        row = standardization[feature]
        if not isinstance(row, Mapping) or set(row) != {"mean", "population_scale"}:
            raise PopulationDescriptorConfirmationError(
                "frozen descriptor standardization row changed"
            )
        _finite(row["mean"], label="frozen descriptor mean")
        scale = _finite(row["population_scale"], label="frozen descriptor scale")
        if scale < 0.0:
            raise PopulationDescriptorConfirmationError(
                "frozen descriptor scale cannot be negative"
            )
        scales[feature] = scale
    if strict_json(standardization, indent=None) != strict_json(
        expected_standardization, indent=None
    ):
        raise PopulationDescriptorConfirmationError(
            "frozen descriptor standardization differs from production geometry"
        )
    training_ids = model.get("training_pair_ids")
    undefined_ids = model.get("undefined_target_pair_ids")
    if (
        not isinstance(training_ids, Sequence)
        or isinstance(training_ids, (str, bytes))
        or not isinstance(undefined_ids, Sequence)
        or isinstance(undefined_ids, (str, bytes))
        or any(not isinstance(pair_id, str) for pair_id in training_ids)
        or any(not isinstance(pair_id, str) for pair_id in undefined_ids)
        or len(set(training_ids)) != len(training_ids)
        or len(set(undefined_ids)) != len(undefined_ids)
        or set(training_ids).intersection(undefined_ids)
        or set(training_ids).union(undefined_ids) != set(production_pair_ids)
        or model.get("n_training_pairs") != len(training_ids)
    ):
        raise PopulationDescriptorConfirmationError(
            "frozen descriptor training population changed"
        )
    status = model.get("status")
    allowed = {
        "frozen_available",
        "unavailable_zero_descriptor_variance",
        "unavailable_insufficient_defined_targets",
        "unavailable_rank_deficient_design",
    }
    if status not in allowed:
        raise PopulationDescriptorConfirmationError(
            "frozen descriptor model status changed"
        )
    if status == "frozen_available":
        coefficients = model.get("coefficients")
        singulars = model.get("singular_values")
        if (
            model.get("failure_detail") is not None
            or model.get("design_rank") != len(FEATURE_IDS) + 1
            or not isinstance(coefficients, Mapping)
            or set(coefficients) != set(FEATURE_IDS)
            or not isinstance(singulars, Sequence)
            or isinstance(singulars, (str, bytes))
            or len(singulars) != len(FEATURE_IDS) + 1
            or any(scale <= 0.0 for scale in scales.values())
        ):
            raise PopulationDescriptorConfirmationError(
                "available frozen descriptor model is incomplete"
            )
        _finite(model.get("intercept"), label="frozen model intercept")
        rmse = _finite(model.get("training_rmse"), label="frozen model RMSE")
        if rmse < 0.0:
            raise PopulationDescriptorConfirmationError(
                "frozen model RMSE cannot be negative"
            )
        for feature in FEATURE_IDS:
            _finite(coefficients[feature], label="frozen model coefficient")
        for singular in singulars:
            _finite(singular, label="frozen design singular value", positive=True)
    elif (
        model.get("intercept") is not None
        or model.get("coefficients") is not None
        or model.get("training_rmse") is not None
        or not isinstance(model.get("failure_detail"), Mapping)
    ):
        raise PopulationDescriptorConfirmationError(
            "unavailable frozen descriptor model contains fitted coefficients"
        )


def _validate_freeze(
    freeze: Mapping[str, Any],
    *,
    population_bank: Mapping[str, Any],
    source_identity: Mapping[str, Any],
) -> tuple[dict[str, Mapping[str, Any]], Any, dict[str, Mapping[str, Any]]]:
    fields = {
        "schema_version",
        "source_identity",
        "descriptor_contract",
        "production_pair_ids",
        "production_descriptor_rows_sha256",
        "claim_list_sha256",
        "claims",
        "heldout_access_status",
        "sha256",
    }
    if set(freeze) != fields or freeze.get("schema_version") != MODEL_FREEZE_SCHEMA:
        raise PopulationDescriptorConfirmationError(
            "descriptor freeze schema or fields changed"
        )
    body = {key: value for key, value in freeze.items() if key != "sha256"}
    if freeze.get("sha256") != _digest(body):
        raise PopulationDescriptorConfirmationError("descriptor freeze digest changed")
    source = _source_identity(source_identity)
    if freeze.get("source_identity") != source:
        raise PopulationDescriptorConfirmationError(
            "descriptor freeze source identity changed"
        )
    if freeze.get("descriptor_contract") != _descriptor_contract():
        raise PopulationDescriptorConfirmationError(
            "descriptor or model contract changed"
        )
    pair_index, allocation = _validated_bank(population_bank, source)
    production_ids = tuple(allocation.pairs_by_cohort["production"])
    if freeze.get("production_pair_ids") != list(production_ids):
        raise PopulationDescriptorConfirmationError(
            "descriptor freeze production allocation changed"
        )
    descriptors = {
        pair_id: population_descriptor_vector(pair_index[pair_id])
        for pair_id in production_ids
    }
    if freeze.get("production_descriptor_rows_sha256") != _digest(
        [[pair_id, descriptors[pair_id]] for pair_id in production_ids]
    ):
        raise PopulationDescriptorConfirmationError(
            "descriptor freeze geometry rows changed"
        )
    claims = freeze.get("claims")
    if (
        not isinstance(claims, Sequence)
        or isinstance(claims, (str, bytes))
        or not claims
    ):
        raise PopulationDescriptorConfirmationError("descriptor claims are missing")
    expected_standardization = _standardization(descriptors, production_ids)
    indexed_claims: dict[str, Mapping[str, Any]] = {}
    ledger: list[dict[str, str]] = []
    for row in claims:
        if not isinstance(row, Mapping) or set(row) != {
            "claim_id",
            "bank_id",
            "metric_id",
            "policy_id",
            "production_report_sha256",
            "model",
        }:
            raise PopulationDescriptorConfirmationError("descriptor claim is invalid")
        claim = _report_claim(row)
        claim_id = _claim_id(claim)
        model = row.get("model")
        report_sha = row.get("production_report_sha256")
        if (
            row.get("claim_id") != claim_id
            or claim_id in indexed_claims
            or not isinstance(model, Mapping)
            or not isinstance(report_sha, str)
            or re.fullmatch(r"[0-9a-f]{64}", report_sha) is None
        ):
            raise PopulationDescriptorConfirmationError(
                "descriptor claim or model digest binding changed"
            )
        _validate_frozen_model(
            model,
            claim=claim,
            production_report_sha256=report_sha,
            production_pair_ids=production_ids,
            expected_standardization=expected_standardization,
        )
        indexed_claims[claim_id] = row
        ledger.append(
            {
                key: str(row[key])
                for key in (
                    "claim_id",
                    "bank_id",
                    "metric_id",
                    "policy_id",
                    "production_report_sha256",
                )
            }
        )
    if freeze.get("claim_list_sha256") != _digest(ledger):
        raise PopulationDescriptorConfirmationError("frozen claim list changed")
    if freeze.get("heldout_access_status") != "not_opened_during_model_freeze":
        raise PopulationDescriptorConfirmationError(
            "model freeze claims prior heldout access"
        )
    return pair_index, allocation, indexed_claims


def _prediction(
    model: Mapping[str, Any], descriptor: Mapping[str, Any]
) -> float | None:
    if model.get("status") != "frozen_available":
        return None
    coefficients = model.get("coefficients")
    standardization = model.get("standardization")
    if (
        not isinstance(coefficients, Mapping)
        or set(coefficients) != set(FEATURE_IDS)
        or not isinstance(standardization, Mapping)
        or set(standardization) != set(FEATURE_IDS)
    ):
        raise PopulationDescriptorConfirmationError(
            "frozen model coefficients or standardization changed"
        )
    value = _finite(model.get("intercept"), label="model intercept")
    for feature in FEATURE_IDS:
        row = standardization[feature]
        if not isinstance(row, Mapping) or set(row) != {"mean", "population_scale"}:
            raise PopulationDescriptorConfirmationError(
                "frozen descriptor standardization changed"
            )
        mean = _finite(row["mean"], label="descriptor mean")
        scale = _finite(
            row["population_scale"], label="descriptor scale", positive=True
        )
        coefficient = _finite(coefficients[feature], label="model coefficient")
        feature_value = _finite(
            descriptor["features"][feature], label="heldout descriptor"
        )
        value += coefficient * (feature_value - mean) / scale
    if not math.isfinite(value):
        raise PopulationDescriptorConfirmationError("heldout prediction is nonfinite")
    return value


def _direction(value: float) -> str:
    if value < 0.0:
        return "negative"
    if value > 0.0:
        return "positive"
    return "zero"


def _error_summary(rows: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    actual_defined = [row for row in rows if row["actual"] is not None]
    evaluated = [row for row in actual_defined if row["error"] is not None]
    errors = [float(row["error"]) for row in evaluated]
    direction = [row for row in evaluated if row["direction_consistent"] is not None]
    return {
        "n_attempted_pairs": len(rows),
        "n_actual_defined_pairs": len(actual_defined),
        "n_prediction_evaluated_pairs": len(evaluated),
        "mean_prediction_minus_actual": (
            None if not errors else math.fsum(errors) / len(errors)
        ),
        "mean_absolute_error": (
            None
            if not errors
            else math.fsum(abs(error) for error in errors) / len(errors)
        ),
        "mean_squared_error": (
            None
            if not errors
            else math.fsum(error * error for error in errors) / len(errors)
        ),
        "root_mean_squared_error": (
            None
            if not errors
            else math.sqrt(math.fsum(error * error for error in errors) / len(errors))
        ),
        "n_direction_defined_pairs": len(direction),
        "n_direction_consistent_pairs": sum(
            bool(row["direction_consistent"]) for row in direction
        ),
        "direction_consistency": (
            None
            if not direction
            else sum(bool(row["direction_consistent"]) for row in direction)
            / len(direction)
        ),
    }


def _stratified_summary(predictions: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    strata = [
        {
            "stratum": stratum,
            **_error_summary([row for row in predictions if row["stratum"] == stratum]),
        }
        for stratum in range(4)
    ]

    def equal_mean(field: str) -> float | None:
        values = [row[field] for row in strata]
        if any(value is None for value in values):
            return None
        return math.fsum(float(value) for value in values) / 4.0

    mean_squared = equal_mean("mean_squared_error")
    return {
        "aggregation": "equal_weight_across_four_descriptor_strata",
        "strata": strata,
        "n_attempted_pairs": len(predictions),
        "n_actual_defined_pairs": sum(row["n_actual_defined_pairs"] for row in strata),
        "n_prediction_evaluated_pairs": sum(
            row["n_prediction_evaluated_pairs"] for row in strata
        ),
        "equal_stratum_mean_prediction_minus_actual": equal_mean(
            "mean_prediction_minus_actual"
        ),
        "equal_stratum_mean_absolute_error": equal_mean("mean_absolute_error"),
        "equal_stratum_root_mean_squared_error": (
            None if mean_squared is None else math.sqrt(mean_squared)
        ),
        "equal_stratum_direction_consistency": equal_mean("direction_consistency"),
        "direction_definition": (
            "exact sign of frozen prediction versus exact sign of heldout pair mean; "
            "zero is its own direction"
        ),
        "error_definition": "frozen_prediction_minus_heldout_actual_pair_mean",
    }


def evaluate_population_descriptor_confirmation(
    freeze: Mapping[str, Any],
    heldout_reports: Sequence[Mapping[str, Any]],
    *,
    population_bank: Mapping[str, Any],
    source_identity: Mapping[str, Any],
) -> dict[str, Any]:
    """Apply frozen production coefficients to all heldout pairs without refit."""
    pair_index, allocation, claims = _validate_freeze(
        freeze,
        population_bank=population_bank,
        source_identity=source_identity,
    )
    reports: dict[str, Mapping[str, Any]] = {}
    for report in heldout_reports:
        claim_id = _claim_id(_report_claim(report))
        if claim_id in reports:
            raise PopulationDescriptorConfirmationError(
                "duplicate heldout report for one frozen claim"
            )
        reports[claim_id] = report
    if set(reports) != set(claims):
        raise PopulationDescriptorConfirmationError(
            "heldout reports differ from the frozen claim list"
        )
    heldout_ids = tuple(allocation.pairs_by_cohort["heldout"])
    descriptor_rows = {
        pair_id: population_descriptor_vector(pair_index[pair_id])
        for pair_id in heldout_ids
    }
    outputs: list[dict[str, Any]] = []
    for claim_id, claim_row in claims.items():
        claim = _claim_tuple(
            (
                claim_row["bank_id"],
                claim_row["metric_id"],
                claim_row["policy_id"],
            )
        )
        report = reports[claim_id]
        rows = _validate_estimand_report(
            report,
            claim=claim,
            cohort="heldout",
            expected_pair_ids=heldout_ids,
            stratum_of_pair=allocation.stratum_of_pair,
        )
        model = claim_row["model"]
        predictions: list[dict[str, Any]] = []
        for pair_id in heldout_ids:
            predicted = _prediction(model, descriptor_rows[pair_id])
            actual_raw = rows[pair_id]["mean"]
            actual = None if actual_raw is None else float(actual_raw)
            error = None if predicted is None or actual is None else predicted - actual
            predictions.append(
                {
                    "pair_id": pair_id,
                    "stratum": allocation.stratum_of_pair[pair_id],
                    "descriptor_sha256": _digest(descriptor_rows[pair_id]),
                    "available_task_weight": rows[pair_id]["available_task_weight"],
                    "prediction": predicted,
                    "actual": actual,
                    "error": error,
                    "absolute_error": None if error is None else abs(error),
                    "squared_error": None if error is None else error * error,
                    "predicted_direction": (
                        None if predicted is None else _direction(predicted)
                    ),
                    "actual_direction": None if actual is None else _direction(actual),
                    "direction_consistent": (
                        None
                        if predicted is None or actual is None
                        else _direction(predicted) == _direction(actual)
                    ),
                }
            )
        outputs.append(
            {
                "claim_id": claim_id,
                "bank_id": claim[0],
                "metric_id": claim[1],
                "policy_id": claim[2],
                "production_report_sha256": claim_row["production_report_sha256"],
                "heldout_report_sha256": _digest(report),
                "model_sha256": model["model_sha256"],
                "model_status": model["status"],
                "status": (
                    "heldout_prediction_evaluated"
                    if model["status"] == "frozen_available"
                    else "heldout_prediction_unavailable_frozen_model"
                ),
                "predictions": predictions,
                "summary": _stratified_summary(predictions),
                "primary_ci": None,
                "refit_performed": False,
            }
        )
    body = {
        "schema_version": CONFIRMATION_SCHEMA,
        "source_identity": _source_identity(source_identity),
        "model_freeze_sha256": freeze["sha256"],
        "claim_list_sha256": freeze["claim_list_sha256"],
        "cohort": "heldout",
        "heldout_pair_ids": list(heldout_ids),
        "heldout_descriptor_rows_sha256": _digest(
            [[pair_id, descriptor_rows[pair_id]] for pair_id in heldout_ids]
        ),
        "claims": outputs,
        "pooling_with_production_ci": False,
        "refit_performed": False,
    }
    return {**body, "sha256": _digest(body)}


__all__ = [
    "CONFIRMATION_SCHEMA",
    "DESCRIPTOR_SCHEMA",
    "FEATURE_DEFINITIONS",
    "FEATURE_IDS",
    "MODEL_ALGORITHM",
    "MODEL_FREEZE_SCHEMA",
    "MODEL_SCHEMA",
    "PopulationDescriptorConfirmationError",
    "evaluate_population_descriptor_confirmation",
    "freeze_population_descriptor_models",
    "population_descriptor_vector",
    "verify_population_descriptor_model_freeze",
]
