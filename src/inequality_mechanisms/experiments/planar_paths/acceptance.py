"""Resolution and paired-evidence arithmetic for the frozen planar path study."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from fractions import Fraction
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol

_COMPARED_ARMS = ("fourbar", "span_matched_gearbox")
_TIMED_OBJECTIVES = ("timed_loss", "timed_loss_no_wait")
_FEASIBLE_STATUSES = {
    "success",
    "ok",
    "zero_motion",
    "feasible",
    "certified_feasible",
    "certified_incumbent",
    "budget_exhausted_with_incumbent",
}
_INFEASIBLE_STATUSES = {"infeasible", "unreachable", "certified_infeasible"}
_SHA256 = re.compile(r"[a-f0-9]{64}")
Axis = Literal["grid", "edge_samples", "timed_grid", "timed_ticks"]
Slot = tuple["AttemptKey", "RefinementSetting"]


@dataclass(frozen=True)
class RefinementSetting:
    grid_n: int
    edge_samples: int
    timed_ticks: int | None = None

    def __post_init__(self) -> None:
        if any(
            type(value) is not int or value < 2
            for value in (self.grid_n, self.edge_samples)
        ) or (
            self.timed_ticks is not None
            and (type(self.timed_ticks) is not int or self.timed_ticks < 1)
        ):
            raise ValueError("invalid spatial, edge or time resolution")


@dataclass(frozen=True, order=True)
class AttemptKey:
    case_id: str
    bank_id: str
    task_id: str
    arm_id: str
    domain_id: str
    objective: str

    @property
    def timed(self) -> bool:
        return self.objective in _TIMED_OBJECTIVES


@dataclass(frozen=True)
class RefinementPair:
    axis: Axis
    coarse: RefinementSetting
    fine: RefinementSetting

    @property
    def timed(self) -> bool:
        return self.coarse.timed_ticks is not None


@dataclass(frozen=True)
class Attempt:
    """One represented outcome under one frozen input and resolution identity."""

    key: AttemptKey
    setting: RefinementSetting
    input_sha256: str
    status: str
    feasible: bool | None
    value: float | None
    reason: str | None = None
    endpoint_limited: bool | None = None
    value_kind: Literal["ideal_unbounded"] | None = None

    def __post_init__(self) -> None:
        if not _SHA256.fullmatch(self.input_sha256):
            raise ValueError("attempt requires a SHA-256 input identity")
        if not self.status.strip():
            raise ValueError("attempt requires a typed status")
        if self.feasible is not None and type(self.feasible) is not bool:
            raise ValueError("feasibility must be Boolean or unknown")
        if (
            self.feasible is True
            and self.status not in _FEASIBLE_STATUSES
            or self.feasible is False
            and self.status not in _INFEASIBLE_STATUSES
            or self.feasible is None
            and self.status in (_FEASIBLE_STATUSES | _INFEASIBLE_STATUSES)
        ):
            raise ValueError(
                "attempt status disagrees with its feasibility classification"
            )
        if self.status in {
            "certified_incumbent",
            "budget_exhausted_with_incumbent",
        } and (self.value is not None or self.value_kind is not None):
            raise ValueError("an unresolved optimum cannot supply an optimum value")
        if self.value is not None and (
            self.feasible is not True
            or type(self.value) not in (int, float)
            or not math.isfinite(self.value)
            or self.value < 0
        ):
            raise ValueError(
                "objective must be finite and nonnegative on a feasible row"
            )
        if self.value_kind is not None and (
            self.value_kind != "ideal_unbounded"
            or self.feasible is not True
            or self.value is not None
            or self.key.objective != "load"
        ):
            raise ValueError("invalid ideal load outcome")
        if self.endpoint_limited is not None and (
            type(self.endpoint_limited) is not bool
            or self.key.objective != "load"
            or self.feasible is not True
        ):
            raise ValueError("endpoint limit requires a feasible load result")


def _ladder(values: Sequence[int], anchor: int) -> tuple[int, ...]:
    ladder = tuple(values)
    if (
        len(ladder) < 2
        or any(type(item) is not int or item < 1 for item in ladder)
        or ladder != tuple(sorted(set(ladder)))
        or anchor not in ladder
    ):
        raise ValueError(
            "resolution ladder is invalid or misses its calibration anchor"
        )
    return ladder


def build_refinement_plan(
    config: Mapping[str, Any], *, include_timed: bool = True
) -> tuple[RefinementPair, ...]:
    """Use the frozen center setting on every axis that is held fixed."""
    numerics = config["numerics"]
    anchor = numerics["calibration_reference"]
    grid, edge, ticks = anchor["grid_n"], anchor["edge_samples"], anchor["timed_ticks"]
    spatial = _ladder(numerics["grid_ladder"], grid)
    quadrature = _ladder(numerics["edge_samples_ladder"], edge)
    lines: list[tuple[Axis, tuple[RefinementSetting, ...]]] = [
        ("grid", tuple(RefinementSetting(n, edge) for n in spatial)),
        ("edge_samples", tuple(RefinementSetting(grid, n) for n in quadrature)),
    ]
    if include_timed:
        timing = config["p04_losses"]["timed_sensitivity"]
        timed_grid = _ladder(timing["spatial_grid_ladder"], grid)
        timed_ticks = _ladder(timing["tick_ladder"], ticks)
        if timed_grid != spatial or timed_ticks != tuple(
            numerics["timed_ticks_ladder"]
        ):
            raise ValueError("timed sensitivity and numerical ladders disagree")
        lines.extend(
            [
                (
                    "timed_grid",
                    tuple(RefinementSetting(n, edge, ticks) for n in timed_grid),
                ),
                (
                    "timed_ticks",
                    tuple(RefinementSetting(grid, edge, n) for n in timed_ticks),
                ),
            ]
        )
    return tuple(
        RefinementPair(axis, coarse, fine)
        for axis, line in lines
        for coarse, fine in zip(line, line[1:])
    )


def expected_attempt_keys(
    config: Mapping[str, Any],
    *,
    scope: str = "calibration",
    include_timed: bool = True,
) -> tuple[AttemptKey, ...]:
    """Enumerate only the registered primary and separate timed rosters."""
    matrix = config["matrix"]

    def roster(name: str, objectives: Sequence[str]) -> tuple[AttemptKey, ...]:
        study = matrix["scopes"][name]
        return tuple(
            AttemptKey(case, bank, task, arm, domain, objective)
            for case in study["case_ids"]
            for bank in matrix["bank_ids"]
            for task in study["task_ids_by_bank"][bank]
            for arm in matrix["arm_ids"]
            for domain in matrix["domain_ids"]
            for objective in objectives
        )

    primary = roster(scope, matrix["policy_ids"])
    if len(primary) != matrix["scopes"][scope]["primary_route_attempts"]:
        raise ValueError("primary roster count disagrees with the frozen scope")
    timed: tuple[AttemptKey, ...] = ()
    if include_timed:
        timing = config["p04_losses"]["timed_sensitivity"]
        timed = roster(timing["scope"], _TIMED_OBJECTIVES)
    combined = primary + timed
    if not combined or len(set(combined)) != len(combined):
        raise ValueError("frozen roster is empty or repeats a comparison key")
    return combined


def frozen_input_digests(
    protocol: PlanarProtocol,
    *,
    scope: str = "calibration",
    include_timed: bool = True,
    contract_sha256: str | None = None,
) -> dict[AttemptKey, str]:
    """Bind each key to the frozen protocol and optional adopted run contract."""
    if contract_sha256 is not None and not _SHA256.fullmatch(contract_sha256):
        raise ValueError("invalid prospective contract SHA-256")
    return {
        key: hashlib.sha256(
            json.dumps(
                {
                    "protocol_sha256": protocol.digest,
                    "contract_sha256": contract_sha256,
                    "key": asdict(key),
                    "task_scope": (
                        protocol.config["p04_losses"]["timed_sensitivity"]["scope"]
                        if key.timed
                        else scope
                    ),
                },
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        for key in expected_attempt_keys(
            protocol.config, scope=scope, include_timed=include_timed
        )
    }


def _slot_sort(slot: Slot) -> tuple[AttemptKey, int, int, int]:
    key, setting = slot
    return key, setting.grid_n, setting.edge_samples, setting.timed_ticks or 0


def _slot_dict(slot: Slot) -> dict[str, Any]:
    key, setting = slot
    return {"key": asdict(key), "setting": asdict(setting)}


def _index(
    attempts: Iterable[Attempt],
    keys: tuple[AttemptKey, ...],
    expected: set[Slot],
    expected_inputs: Mapping[AttemptKey, str],
) -> tuple[dict[Slot, Attempt], dict[str, Any]]:
    if set(keys) != set(expected_inputs) or any(
        not _SHA256.fullmatch(digest) for digest in expected_inputs.values()
    ):
        raise ValueError("expected input digests must cover the exact frozen roster")

    accepted: dict[Slot, Attempt] = {}
    seen: set[Slot] = set()
    duplicates: set[Slot] = set()
    unexpected: set[Slot] = set()
    mismatches: set[Slot] = set()
    dispositions: Counter[str] = Counter()
    submitted = 0
    for attempt in attempts:
        submitted += 1
        slot = attempt.key, attempt.setting
        if slot in seen:
            duplicates.add(slot)
        seen.add(slot)
        if slot not in expected:
            unexpected.add(slot)
        elif attempt.input_sha256 != expected_inputs[attempt.key]:
            mismatches.add(slot)
        else:
            accepted[slot] = attempt
    for slot in duplicates | mismatches:
        accepted.pop(slot, None)
    missing = expected - seen
    dispositions.update(attempt.status for attempt in accepted.values())
    state = (
        "invalid_evidence"
        if duplicates or unexpected or mismatches
        else "not_run"
        if not submitted
        else "incomplete_execution"
        if missing
        else "complete"
    )
    return accepted, {
        "status": state,
        "expected_attempts": len(expected),
        "submitted_attempts": submitted,
        "valid_unique_attempts": len(accepted),
        "missing_attempts": len(missing),
        "duplicate_slots": len(duplicates),
        "unexpected_slots": len(unexpected),
        "input_mismatch_slots": len(mismatches),
        "valid_statuses": dict(sorted(dispositions.items())),
        "missing": [_slot_dict(slot) for slot in sorted(missing, key=_slot_sort)],
        "duplicates": [_slot_dict(slot) for slot in sorted(duplicates, key=_slot_sort)],
        "unexpected": [_slot_dict(slot) for slot in sorted(unexpected, key=_slot_sort)],
        "input_mismatches": [
            _slot_dict(slot) for slot in sorted(mismatches, key=_slot_sort)
        ],
    }


def _gate_tolerances(config: Mapping[str, Any]) -> tuple[float, Fraction, float]:
    policy = config["numerics"]["acceptance"]
    max_rel = policy["max_relative_change"]
    passing = policy["minimum_common_nonzero_fraction_passing"]
    zero_abs = policy["zero_absolute_change"]
    if (
        policy["grouping"] != ["objective", "domain"]
        or policy["allow_unexplained_status_flip"] is not False
        or policy["require_same_feasibility_classification"] is not True
        or policy["refine_one_error_source_at_a_time"] is not True
        or type(max_rel) not in (int, float)
        or not math.isfinite(max_rel)
        or not 0 <= max_rel < 1
        or type(passing) not in (int, float)
        or not 0 < passing <= 1
        or type(zero_abs) not in (int, float)
        or not math.isfinite(zero_abs)
        or zero_abs < 0
    ):
        raise ValueError("unsupported numerical acceptance contract")
    return float(max_rel), Fraction(str(passing)), float(zero_abs)


def _attempt_dict(attempt: Attempt | None) -> dict[str, Any] | None:
    if attempt is None:
        return None
    return {
        "status": attempt.status,
        "reason": attempt.reason,
        "feasible": attempt.feasible,
        "value": attempt.value,
        "value_kind": attempt.value_kind,
        "endpoint_limited": attempt.endpoint_limited,
    }


def _compare(
    coarse: Attempt | None,
    fine: Attempt | None,
    max_relative: float,
    zero_absolute: float,
) -> tuple[str, float | None, float | None]:
    """Classify one coarse/fine pair and preserve its dimensional error."""
    if coarse is None or fine is None:
        return "missing_comparison", None, None
    if coarse.feasible != fine.feasible:
        return "feasibility_flip", None, None
    if coarse.status != fine.status or coarse.value_kind != fine.value_kind:
        return "status_flip", None, None
    if coarse.feasible is None:
        return "unresolved_feasibility", None, None
    if coarse.feasible is False:
        return "both_infeasible", None, None
    if coarse.value_kind == "ideal_unbounded":
        return "both_ideal_unbounded", None, None
    if coarse.value is None or fine.value is None:
        return "unavailable_objective", None, None

    gap = abs(fine.value - coarse.value)
    if coarse.value == 0 or fine.value == 0:
        status = "zero_pass" if gap <= zero_absolute else "zero_fail"
        return status, gap, None
    relative = gap / coarse.value
    status = "nonzero_pass" if relative <= max_relative else "nonzero_tail"
    return status, gap, relative


def _compare_group(
    keys: Sequence[AttemptKey],
    pair: RefinementPair,
    index: Mapping[Slot, Attempt],
    tolerances: tuple[float, Fraction, float],
) -> dict[str, Any]:
    max_relative, passing, zero_absolute = tolerances
    counts: Counter[str] = Counter()
    cohort_counts: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    exceptions = []
    denominator = Counter[str]()
    worst_nonzero: tuple[float, dict[str, Any]] | None = None
    worst_zero: tuple[float, dict[str, Any]] | None = None
    for key in sorted(keys):
        coarse = index.get((key, pair.coarse))
        fine = index.get((key, pair.fine))
        for label, operand in (("coarse", coarse), ("fine", fine)):
            denominator[f"{label}_valid_attempts"] += int(operand is not None)
            denominator[f"{label}_feasible"] += int(
                operand is not None and operand.feasible is True
            )
            denominator[f"{label}_finite"] += int(
                operand is not None and operand.value is not None
            )
        verdict, gap, relative = _compare(coarse, fine, max_relative, zero_absolute)
        counts[verdict] += 1
        cohort_counts[key.bank_id, key.arm_id][verdict] += 1
        details = {
            "key": asdict(key),
            "coarse": _attempt_dict(coarse),
            "fine": _attempt_dict(fine),
            "verdict": verdict,
            "absolute_difference": gap,
            "relative_change": (
                relative if relative is not None and math.isfinite(relative) else None
            ),
            "relative_change_overflow": relative == math.inf,
        }
        if verdict not in {"nonzero_pass", "zero_pass"}:
            exceptions.append(details)
        if relative is not None and (
            worst_nonzero is None or relative > worst_nonzero[0]
        ):
            worst_nonzero = relative, details
        if verdict.startswith("zero_"):
            assert gap is not None
            if worst_zero is None or gap > worst_zero[0]:
                worst_zero = gap, details
    nonzero = counts["nonzero_pass"] + counts["nonzero_tail"]
    zero = counts["zero_pass"] + counts["zero_fail"]
    blockers = []
    if counts["missing_comparison"]:
        blockers.append("incomplete_pairing")
    if counts["feasibility_flip"]:
        blockers.append("feasibility_classification_changed")
    if counts["status_flip"]:
        blockers.append("status_changed")
    if counts["unresolved_feasibility"] or counts["unavailable_objective"]:
        blockers.append("unresolved_outcome")
    if nonzero + zero == 0:
        blockers.append("no_common_finite_objective")
    if counts["zero_fail"]:
        blockers.append("zero_absolute_tolerance_failed")
    if nonzero and Fraction(counts["nonzero_pass"], nonzero) < passing:
        blockers.append("nonzero_pass_fraction_failed")
    return {
        "comparison_count": len(keys),
        "level_denominators": dict(sorted(denominator.items())),
        "classification_counts": dict(sorted(counts.items())),
        "bank_arm_counts": [
            {"bank_id": bank, "arm_id": arm, "counts": dict(sorted(values.items()))}
            for (bank, arm), values in sorted(cohort_counts.items())
        ],
        "common_finite_nonzero": nonzero,
        "common_finite_zero_involved": zero,
        "fraction_nonzero_within_tolerance": (
            counts["nonzero_pass"] / nonzero if nonzero else None
        ),
        "worst_nonzero": worst_nonzero[1] if worst_nonzero else None,
        "worst_zero": worst_zero[1] if worst_zero else None,
        "exceptions": exceptions,
        "blockers": blockers,
        "status": "resolution_limited" if blockers else "pass",
    }


def evaluate_refinement(
    attempts: Iterable[Attempt],
    expected_inputs: Mapping[AttemptKey, str],
    config: Mapping[str, Any],
    *,
    scope: str = "calibration",
    include_timed: bool = True,
) -> dict[str, Any]:
    """Gate adjacent levels; return explicit missing cells even before execution."""
    plan = build_refinement_plan(config, include_timed=include_timed)
    keys = expected_attempt_keys(config, scope=scope, include_timed=include_timed)
    expected = {
        (key, setting)
        for pair in plan
        for key in keys
        if key.timed == pair.timed
        for setting in (pair.coarse, pair.fine)
    }
    tolerances = _gate_tolerances(config)
    index, inventory = _index(attempts, keys, expected, expected_inputs)
    grouped: dict[tuple[bool, str, str], list[AttemptKey]] = defaultdict(list)
    for key in keys:
        grouped[key.timed, key.objective, key.domain_id].append(key)

    comparisons = [
        {
            "axis": pair.axis,
            "coarse": asdict(pair.coarse),
            "fine": asdict(pair.fine),
            "objective": objective,
            "domain_id": domain,
            **_compare_group(group, pair, index, tolerances),
        }
        for pair in plan
        for (timed, objective, domain), group in sorted(grouped.items())
        if timed == pair.timed
    ]
    state = inventory["status"]
    if state == "complete":
        state = (
            "pass"
            if all(pair["status"] == "pass" for pair in comparisons)
            else "resolution_limited"
        )
    return {
        "schema_version": "planar.paths.p05.refinement.v1",
        "scope": scope,
        "status": state,
        "expected_primary_attempts": sum(not key.timed for key, _ in expected),
        "expected_timed_attempts": sum(key.timed for key, _ in expected),
        "relative_reference": "absolute coarse objective; zero rule if either is zero",
        "relative_tolerance": tolerances[0],
        "minimum_nonzero_pass_fraction": float(tolerances[1]),
        "zero_absolute_tolerance": tolerances[2],
        "inventory": inventory,
        "comparisons": comparisons,
    }


def _pair_outcome(first: Attempt | None, second: Attempt | None) -> dict[str, Any]:
    first_feasible = None if first is None else first.feasible
    second_feasible = None if second is None else second.feasible
    if first_feasible is None or second_feasible is None:
        category = "unclassified"
    else:
        category = {
            (True, True): "both_feasible",
            (True, False): "fourbar_only",
            (False, True): "gearbox_only",
            (False, False): "neither_feasible",
        }[first_feasible, second_feasible]
    first_value = None if first is None else first.value
    second_value = None if second is None else second.value
    return {
        "classification": category,
        "fourbar": _attempt_dict(first),
        "gearbox": _attempt_dict(second),
        "fourbar_minus_gearbox": (
            first_value - second_value
            if first_value is not None and second_value is not None
            else None
        ),
    }


def _selection(
    pairs: Sequence[dict[str, Any]], config: Mapping[str, Any]
) -> dict[str, Any]:
    policy = config["p05_review"]["selection_per_bank"]

    def example(row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        return {
            "case_id": row["case_id"],
            "task_id": row["task_id"],
            "classification": row["classification"],
            "fourbar_minus_gearbox": row["fourbar_minus_gearbox"],
        }

    finite = [row for row in pairs if row["fourbar_minus_gearbox"] is not None]
    adverse = [row for row in finite if row["fourbar_minus_gearbox"] < 0]
    return {
        "fixed": example(pairs[0] if pairs else None),
        "endpoint_limited": example(
            next(
                (
                    row
                    for row in pairs
                    if any(
                        operand is not None and operand["endpoint_limited"] is True
                        for operand in (row["fourbar"], row["gearbox"])
                    )
                ),
                None,
            )
        ),
        "null": example(
            min(finite, key=lambda row: abs(row["fourbar_minus_gearbox"]), default=None)
        ),
        "adverse": example(
            min(adverse, key=lambda row: row["fourbar_minus_gearbox"], default=None)
        ),
        "exploratory": example(
            next(
                (row for row in pairs if row["case_id"] == policy["exploratory_case"]),
                None,
            )
        ),
    }


def summarize_pairs(
    attempts: Iterable[Attempt],
    expected_inputs: Mapping[AttemptKey, str],
    setting: RefinementSetting,
    config: Mapping[str, Any],
    *,
    scope: str = "deterministic",
) -> dict[str, Any]:
    """Preserve all primary paired outcomes and select examples by frozen rules."""
    if setting.timed_ticks is not None:
        raise ValueError("the deterministic primary report requires an untimed setting")
    keys = expected_attempt_keys(config, scope=scope, include_timed=False)
    index, inventory = _index(
        attempts, keys, {(key, setting) for key in keys}, expected_inputs
    )
    groups: dict[tuple[str, str, str, str], Counter[str]] = defaultdict(Counter)
    pairs = []
    for key in sorted(item for item in keys if item.arm_id == _COMPARED_ARMS[0]):
        other = AttemptKey(
            key.case_id,
            key.bank_id,
            key.task_id,
            _COMPARED_ARMS[1],
            key.domain_id,
            key.objective,
        )
        if other not in expected_inputs:
            raise ValueError("missing frozen gearbox comparison identity")
        first = index.get((key, setting))
        second = index.get((other, setting))
        outcome = _pair_outcome(first, second)
        counts = groups[key.case_id, key.bank_id, key.domain_id, key.objective]
        counts["expected_pairs"] += 1
        counts["fourbar_attempts"] += int(first is not None)
        counts["gearbox_attempts"] += int(second is not None)
        counts["common_finite"] += int(outcome["fourbar_minus_gearbox"] is not None)
        counts[outcome["classification"]] += 1
        pairs.append(
            {
                "case_id": key.case_id,
                "bank_id": key.bank_id,
                "task_id": key.task_id,
                "domain_id": key.domain_id,
                "objective": key.objective,
                **outcome,
            }
        )

    return {
        "schema_version": "planar.paths.p05.paired_review.v1",
        "scope": scope,
        "setting": asdict(setting),
        "inventory": inventory,
        "pairs": pairs,
        "case_bank_summaries": [
            {
                "case_id": case,
                "bank_id": bank,
                "domain_id": domain,
                "objective": objective,
                **{
                    item: counts[item]
                    for item in (
                        "expected_pairs",
                        "fourbar_attempts",
                        "gearbox_attempts",
                        "common_finite",
                        "both_feasible",
                        "fourbar_only",
                        "gearbox_only",
                        "neither_feasible",
                        "unclassified",
                    )
                },
            }
            for (case, bank, domain, objective), counts in sorted(groups.items())
        ],
        "examples_by_bank": {
            bank: _selection(
                [
                    pair
                    for pair in pairs
                    if pair["bank_id"] == bank
                    and pair["domain_id"] == "full_paired"
                    and pair["objective"] == "load"
                ],
                config,
            )
            for bank in config["matrix"]["bank_ids"]
        },
    }
