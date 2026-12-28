"""Per-step decisions over the registered 2R joins and paired contrasts."""

from __future__ import annotations

import math
import statistics
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from .acceptance import (
    Attempt,
    AttemptKey,
    RefinementPair,
    RefinementSetting,
    Slot,
    _compare,
    _compare_group,
    _gate_tolerances,
    _pair_outcome,
    _selection,
)
from .finite_analysis_inputs import KEY, Plan, Record, fields, require, slot
from .finite_analysis_motion import compare_motion, doubled_schedule
from .finite_roster import ARMS, DOMAINS


@dataclass(frozen=True)
class Outcome:
    attempt: Attempt
    export: Record
    timed: Record | None = None


def _operand(row: Record, side: str) -> Slot:
    setting = RefinementSetting(
        int(row[side + "_grid"]),
        int(row[side + "_edge"]),
        int(row[side + "_ticks"]) if row[side + "_ticks"] else None,
    )
    return AttemptKey(*fields(row, KEY)), setting


def _ranking(index: Mapping[Slot, Outcome], slot_id: Slot) -> Record:
    key, level = slot_id
    results = {}
    for arm in ARMS:
        target = AttemptKey(
            key.case_id, key.bank_id, key.task_id, arm, key.domain_id, key.objective
        )
        results[arm] = index[target, level].attempt.value
    finite = {arm: value for arm, value in results.items() if value is not None}
    return {
        "ordered_tie_groups": [
            sorted(arm for arm, v in finite.items() if value == v)
            for value in sorted(set(finite.values()), reverse=key.objective == "load")
        ],
        "excluded": sorted(set(ARMS) - finite.keys()),
    }


def comparisons(
    plan: Plan, study: str, outcomes: Mapping[Slot, Outcome]
) -> tuple[list[Record], list[Record], list[Record]]:
    """Apply the original P05 gates to the exact 36 B or 864 R joins."""
    by_group: dict[tuple[str, str, str], list[AttemptKey]] = defaultdict(list)
    pairs: dict[str, RefinementPair] = {}
    attempts = {k: row.attempt for k, row in outcomes.items()}
    tolerances = _gate_tolerances(plan.protocol.config)
    joins, routes = [], []
    seen: set[Slot] = set()
    for row in plan.rows("comparisons.csv", study):
        coarse, fine = _operand(row, "coarse"), _operand(row, "fine")
        left, right = outcomes.get(coarse), outcomes.get(fine)
        if left is None or right is None:
            raise ValueError("missing operand in registered comparison")
        require(
            left.export["origin"] == row["coarse_origin"]
            and right.export["origin"] == row["fine_origin"],
            "unregistered comparison source",
        )
        a, b = left.attempt, right.attempt
        role = row["role"]
        group = (role, row["domain"], row["objective"])
        pair = RefinementPair(row["axis"], coarse[1], fine[1])
        require(
            pairs.setdefault(role, pair) == pair and a.key not in by_group[group],
            "mixed or duplicate comparison keys",
        )
        by_group[group].append(a.key)
        seen.update((coarse, fine))
        verdict, gap, relative = _compare(a, b, tolerances[0], tolerances[2])
        rank_a, rank_b = _ranking(outcomes, coarse), _ranking(outcomes, fine)
        a_q, b_q = left.export["q_route_sha256"], right.export["q_route_sha256"]
        detail = {
            **row,
            "coarse_status": a.status,
            "fine_status": b.status,
            "coarse_value": a.value,
            "fine_value": b.value,
            "coarse_value_kind": left.export["value_kind"],
            "fine_value_kind": right.export["value_kind"],
            "coarse_feasible": a.feasible,
            "fine_feasible": b.feasible,
            "coarse_reason": a.reason,
            "fine_reason": b.reason,
            "coarse_witness_sha256": left.export["witness_sha256"],
            "fine_witness_sha256": right.export["witness_sha256"],
            "verdict": verdict,
            "absolute_difference": gap,
            "relative_change": relative if relative != math.inf else None,
            "relative_change_overflow": relative == math.inf,
            "signed_change": b.value - a.value
            if a.value is not None and b.value is not None
            else None,
            "coarse_ranking": rank_a,
            "fine_ranking": rank_b,
            "ranking_or_coverage_changed": rank_a != rank_b,
            "same_q_vertices_without_waits": a_q == b_q if a_q and b_q else None,
        }
        if study == "B":
            if left.timed is None or right.timed is None:
                raise ValueError("missing timed witness record")
            distances = compare_motion(left.timed, right.timed)
            inclusion = None
            if pair.axis == "timed_ticks":
                require(
                    left.export["graph_sha256"] == right.export["graph_sha256"],
                    "clock comparison changed graph",
                )
                inclusion = doubled_schedule(left.timed, right.timed)
            routes.append(
                {**detail, "motion": distances, "doubled_schedule": inclusion}
            )
        joins.append(detail)
    count, per_group = (36, 3) if study == "B" else (864, 72)
    require(
        len(joins) == count
        and seen == set(outcomes)
        and len(by_group) == 12
        and all(len(keys) == per_group for keys in by_group.values()),
        "incomplete comparison coverage",
    )
    groups = []
    for (role, domain, objective), keys in by_group.items():
        groups.append(
            {
                "role": role,
                "axis": pairs[role].axis,
                "domain": domain,
                "objective": objective,
                **_compare_group(keys, pairs[role], attempts, tolerances),
            }
        )
    return joins, groups, routes


def decisions(study: str, groups: list[Record]) -> Record:
    """Verdicts never pool across steps, policies, objectives or domains."""

    def gate(items: Iterable[Record], expected: int) -> str:
        subset = list(items)
        require(len(subset) == expected, "missing registered decision group")
        return (
            "pass"
            if all(item["status"] == "pass" for item in subset)
            else "resolution_limited"
        )

    roles = (
        ("coarse_clock", "clock_decision", "spatial")
        if study == "B"
        else ("grid", "edge_samples")
    )
    result: Record = {
        "study": study,
        "coverage": "complete",
        "numerical_stability": gate(groups, 12),
        "fresh_slots": 24 if study == "B" else 1296,
        "archived_reference_slots": 24 if study == "B" else 0,
        "control_bundles": 0 if study == "B" else 144,
        "comparisons": sum(g["comparison_count"] for g in groups),
        "steps": {
            role: gate(
                (g for g in groups if g["role"] == role), 4 if study == "B" else 6
            )
            for role in roles
        },
        "full_campaign_credit": 0,
        "owner_review": "pending",
    }
    if study == "B":
        result["task_256_tick_loss"] = result["steps"]["clock_decision"]
    else:
        result["by_objective_domain"] = [
            {
                "objective": objective,
                "domain": domain,
                "status": gate(
                    (
                        g
                        for g in groups
                        if g["objective"] == objective and g["domain"] == domain
                    ),
                    2,
                ),
            }
            for objective in ("travel", "load", "loss")
            for domain in DOMAINS
        ]
    return result


def _stats(values: Iterable[float | None]) -> Record:
    finite = [v for v in values if v is not None]
    return dict(
        count=len(finite),
        minimum=min(finite, default=None),
        maximum=max(finite, default=None),
        median=statistics.median(finite) if finite else None,
    )


def _favored(delta: float | None, objective: str) -> str:
    if delta is None:
        return "unclassified"
    if delta == 0:
        return "tie"
    return "fourbar" if (delta > 0) == (objective == "load") else "gearbox"


def _domain_changes(index: Mapping[Slot, Outcome]) -> list[Record]:
    result = []
    for (key, level), first in index.items():
        if key.domain_id != "historical_b":
            continue
        next_key = AttemptKey(
            key.case_id,
            key.bank_id,
            key.task_id,
            key.arm_id,
            "full_paired",
            key.objective,
        )
        second = index[next_key, level]
        a, b = first.attempt, second.attempt
        result.append(
            {
                **slot("R", "fresh", key, level),
                "compared_domain": "full_paired",
                "historical_status": a.status,
                "full_status": b.status,
                "historical_feasible": a.feasible,
                "full_feasible": b.feasible,
                "historical_value": a.value,
                "full_value": b.value,
                "historical_kind": first.export["value_kind"],
                "full_kind": second.export["value_kind"],
                "full_minus_historical": b.value - a.value
                if a.value is not None and b.value is not None
                else None,
                "same_q_route": first.export["q_route_sha256"]
                == second.export["q_route_sha256"]
                if first.export["q_route_sha256"] and second.export["q_route_sha256"]
                else None,
            }
        )
    return result


def primary_panels(
    plan: Plan, outcomes: Mapping[Slot, Outcome]
) -> tuple[list[Record], list[Record], Record, list[Record]]:
    """Contrast all matched arm pairs and retain identity as a separate control."""
    rows = []
    candidates: dict[str, list[Record]] = defaultdict(list)
    grouped: dict[tuple[Any, ...], list[Record]] = defaultdict(list)
    prior: dict[tuple[str, ...], Record] = {}
    for n, edge in plan.design["R"]["settings_grid_edge"]:
        level = RefinementSetting(n, edge)
        for key in sorted(
            k for k, s in outcomes if s == level and k.arm_id == "fourbar"
        ):
            case, bank, task, domain, obj = (
                key.case_id,
                key.bank_id,
                key.task_id,
                key.domain_id,
                key.objective,
            )
            left, right, identity = [
                outcomes[AttemptKey(case, bank, task, arm, domain, obj), level]
                for arm in ARMS
            ]
            a, b, i = left.attempt, right.attempt, identity.attempt
            pair = _pair_outcome(a, b)
            delta = pair["fourbar_minus_gearbox"]
            percent = (
                100.0 * (delta / b.value)
                if delta is not None and b.value is not None and b.value > 0
                else None
            )
            signature = (case, bank, task, domain, obj)
            prior_row = prior.get(signature)
            sign = _favored(delta, obj)
            earlier = prior_row["favored"] if prior_row else None
            unavailable = {"unclassified", None}
            comparable = earlier not in unavailable and sign not in unavailable
            row = {
                "grid_n": n,
                "edge_samples": edge,
                "case_id": case,
                "bank_id": bank,
                "task_id": task,
                "domain": domain,
                "objective": obj,
                "classification": pair["classification"],
                "fourbar": a.value,
                "gearbox": b.value,
                "identity": i.value,
                "fourbar_status": a.status,
                "gearbox_status": b.status,
                "identity_status": i.status,
                "fourbar_kind": left.export["value_kind"],
                "gearbox_kind": right.export["value_kind"],
                "identity_kind": identity.export["value_kind"],
                "fourbar_minus_gearbox": delta,
                "percent": percent
                if percent is not None and math.isfinite(percent)
                else None,
                "percent_overflow": percent is not None and not math.isfinite(percent),
                "favored": sign,
                "prior_favored": earlier,
                "sign_reversal": {earlier, sign} == {"fourbar", "gearbox"}
                if comparable
                else None,
                "tie_changed": (earlier == "tie") != (sign == "tie")
                if comparable
                else None,
                "comparability_changed": (earlier in unavailable)
                != (sign in unavailable)
                if prior_row
                else None,
                "same_q_route": left.export["q_route_sha256"]
                == right.export["q_route_sha256"]
                if left.export["q_route_sha256"] and right.export["q_route_sha256"]
                else None,
            }
            rows.append(row)
            prior[signature] = row
            grouped[n, edge, case, bank, domain, obj].append(row)
            if (
                [n, edge] == plan.design["R"]["report_at"]
                and domain == "full_paired"
                and obj == "load"
            ):
                candidates[bank].append({"case_id": case, "task_id": task, **pair})
    selections = {
        bank: _selection(group, plan.protocol.config)
        for bank, group in candidates.items()
    }
    strata = []
    for (n, edge, case, bank, domain, obj), items in grouped.items():
        counts = Counter(r["classification"] for r in items)
        signs = Counter(r["favored"] for r in items)
        require(len(items) == 4, "incomplete paired stratum")
        strata.append(
            {
                "grid_n": n,
                "edge_samples": edge,
                "case_id": case,
                "bank_id": bank,
                "domain": domain,
                "objective": obj,
                **{
                    k: counts[k]
                    for k in (
                        "both_feasible",
                        "fourbar_only",
                        "gearbox_only",
                        "neither_feasible",
                        "unclassified",
                    )
                },
                "common_finite": sum(
                    r["fourbar_minus_gearbox"] is not None for r in items
                ),
                "favored": {
                    k: signs[k] for k in ("fourbar", "gearbox", "tie", "unclassified")
                },
                "different_routes": sum(r["same_q_route"] is False for r in items),
                "common_routes": sum(r["same_q_route"] is not None for r in items),
                "tasks": items,
                "stats": {
                    k: _stats(r[k] for r in items)
                    for k in (
                        "fourbar",
                        "gearbox",
                        "identity",
                        "fourbar_minus_gearbox",
                        "percent",
                    )
                },
            }
        )
    domains = _domain_changes(outcomes)
    require(
        len(rows) == 432
        and len(strata) == 108
        and len(domains) == 648
        and len(selections) == 2,
        "R paired coverage changed",
    )
    return rows, strata, selections, domains


def wait_effects(timed: list[Record]) -> list[Record]:
    """Pair schedules within one graph and clock. Keep witness and optimum separate."""
    identity = (
        "origin",
        "case_id",
        "bank_id",
        "task_id",
        "arm_id",
        "domain",
        "grid_n",
        "edge_samples",
        "timed_ticks",
        "graph_sha256",
    )
    by_policy: dict[tuple[str, ...], Record] = {}
    for row in timed:
        key = fields(row, (*identity, "objective"))
        require(key not in by_policy, "duplicate wait-effect key")
        by_policy[key] = row
    effects = []
    for allowed in timed:
        if allowed["objective"] != "timed_loss":
            continue
        excluded = by_policy.get((*fields(allowed, identity), "timed_loss_no_wait"))
        if excluded is None:
            raise ValueError("missing no-wait control at exact setting")
        movement = compare_motion(allowed["witness"], excluded["witness"])
        common = allowed["value"] is not None and excluded["value"] is not None
        paired = {
            **{k: allowed[k] for k in identity},
            "wait_status": allowed["status"],
            "no_wait_status": excluded["status"],
            "wait_value": allowed["value"],
            "no_wait_value": excluded["value"],
            "wait_ticks": allowed["wait_ticks"],
            "no_wait_minus_wait_loss": excluded["value"] - allowed["value"]
            if common
            else None,
            "both_optima": common,
            "both_witnesses": movement is not None,
            "same_q_vertices_without_waits": movement["same_q_vertices_without_waits"]
            if movement
            else None,
            "elapsed_time": movement["elapsed_time"] if movement else None,
            "q_arc_length": movement["q_arc_length"] if movement else None,
            "wait_witness_sha256": allowed["witness_sha256"],
            "no_wait_witness_sha256": excluded["witness_sha256"],
        }
        for name in (
            "q_length",
            "time_outside_b",
            "longest_move_fraction",
            "moving_q_speed_min",
            "moving_q_speed_p10",
            "moving_q_speed_median",
        ):
            paired[f"no_wait_minus_wait_{name}"] = (
                excluded["metrics"][name] - allowed["metrics"][name]
                if movement
                else None
            )
        effects.append(paired)
    require(len(effects) == 24 and len(by_policy) == 48, "incomplete wait-effect panel")
    return effects
