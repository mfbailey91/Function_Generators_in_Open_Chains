"""Read-only P05A derivations of the frozen P01 operands."""

from __future__ import annotations

import json
import math
from collections import Counter
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.planar_static import verify_planar_static
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS

_RATIO = "uniform_q_fourbar_to_gearbox_area_ratio"
_TIE_RELATIVE = 4 * math.ulp(1.0)


def _check(ok: Any, label: str) -> None:
    if not ok:
        raise ValueError(label)


def audit_integral_operands(
    data: Mapping[str, Any],
    expected_cases: Sequence[str],
    expected_orders: Sequence[int],
    tolerance: float,
) -> dict[str, Any]:
    """Recalculate the case/domain acceptance flags from the saved operands."""
    _check(
        set(data["cases"]) == set(expected_cases)
        and list(expected_orders) == data["orders"]
        and data["relative_tolerance"] == tolerance,
        "P01 integration inventory or tolerance differs",
    )
    operands = 0
    worst = 0.0
    accepted = 0
    worst_accepted = 0.0
    all_domains_pass = True
    for domains in data["cases"].values():
        _check(
            set(domains) == {"historical_b", "full_paired"}, "P01 integration domain"
        )
        for record in domains.values():
            quadrature = record["quadrature"]
            volumes = {}
            for arm, item in record["arms"].items():
                witness = item["preimage"]
                bounds = witness["preimage_u_bounds"]
                volume = math.prod(
                    hi - lo
                    for lo, hi in zip(bounds["lower"], bounds["upper"], strict=True)
                )
                _check(volume == witness["input_area"] > 0, "P01 area operand differs")
                volumes[arm] = volume
            _check(
                set(volumes)
                == {"fourbar", "span_matched_gearbox", "identity_on_shared_q"},
                "P01 integration arm inventory differs",
            )
            targets = {name: 4.0 * area for name, area in volumes.items()}
            targets[_RATIO] = volumes["fourbar"] / volumes["span_matched_gearbox"]
            _check(targets == quadrature["target"], "P01 quadrature target differs")
            _check(
                quadrature["uniform_q_target_equals_one_at_tolerance"]
                is (abs(targets[_RATIO] - 1) <= tolerance),
                "P01 uniform-Q target comparison differs",
            )
            passed = False
            attempts = quadrature["attempts"]
            _check(1 <= len(attempts) <= 2, "P01 integration attempt count differs")
            for index, attempt in enumerate(attempts):
                _check(
                    not passed and attempt["rectangles"] == (1, 4)[index],
                    "P01 integration subdivision differs",
                )
                levels = attempt["estimates_by_order"]
                _check(
                    set(levels) == {str(order) for order in expected_orders},
                    "P01 integration levels differ",
                )
                for values in levels.values():
                    _check(
                        set(values) == set(targets)
                        and all(math.isfinite(v) and v > 0 for v in values.values())
                        and values[_RATIO]
                        == values["fourbar"] / values["span_matched_gearbox"],
                        "P01 quadrature level operand differs",
                    )
                previous, latest = [
                    levels[str(order)] for order in expected_orders[-2:]
                ]
                residuals = {
                    name: {
                        "penultimate_to_target": abs(previous[name] / target - 1),
                        "highest_to_target": abs(latest[name] / target - 1),
                        "highest_to_penultimate": abs(
                            latest[name] / previous[name] - 1
                        ),
                    }
                    for name, target in targets.items()
                }
                _check(
                    residuals == attempt["relative_errors"],
                    "P01 integration residual differs",
                )
                highest = max(max(group.values()) for group in residuals.values())
                operands += 3 * len(residuals)
                worst = max(worst, highest)
                passed = highest <= tolerance
                if passed:
                    accepted += 3 * len(residuals)
                    worst_accepted = max(worst_accepted, highest)
                _check(
                    attempt["passed"] is passed, "P01 integration attempt flag differs"
                )
            _check(quadrature["passed"] is passed, "P01 quadrature flag differs")
            domain_pass = passed and all(
                arm["passed"] for arm in record["arms"].values()
            )
            _check(
                record["passed"] is domain_pass, "P01 domain integration flag differs"
            )
            all_domains_pass &= domain_pass
    complete_pass = all_domains_pass and all(
        row["passed"] for row in data["fixtures"].values()
    )
    _check(data["passed"] is complete_pass, "P01 aggregate integration flag differs")
    return {
        "relative_residuals_recomputed": operands,
        "maximum_residual": worst,
        "accepted_residuals_recomputed": accepted,
        "maximum_accepted_residual": worst_accepted,
        "tolerance": tolerance,
        "passed": complete_pass,
    }


def plus_y_elbows(
    path: Path,
    direction_index: int,
    arms: Sequence[str],
    record: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare sets of +Y maximizing elbows, keeping the original envelope."""
    with np.load(path, allow_pickle=False) as data:
        case_index = np.searchsorted(data["best_sample_index"], data["sample_index"])
        selected = data["best_row"][:, :, direction_index]
        sheet = data["sheet"]
        peak = np.max(np.abs(data["j_xu"][:, :, 1, :]), axis=-1)
        demand = np.where(peak > DIRECTION_EPS, peak, 0.0)
        valid = (data["status"] == 0) & np.isfinite(peak)
    best = np.full(selected.shape, np.inf)
    np.minimum.at(best, case_index, np.where(valid, demand, np.inf))
    covered = np.isfinite(best)
    _check(np.array_equal(covered, selected >= 0), "P01 +Y selection coverage differs")
    masks = np.zeros_like(selected, dtype=np.uint8)
    is_maximizer = valid & np.isclose(
        demand, best[case_index], rtol=_TIE_RELATIVE, atol=0
    )
    bits = np.left_shift(np.uint8(1), (sheet + 1).astype(np.uint8))
    np.bitwise_or.at(masks, case_index, np.where(is_maximizer, bits[:, None], 0))
    cell, arm = np.where(covered)
    chosen = selected[cell, arm]
    _check(
        np.all(case_index[chosen] == cell) and np.all(is_maximizer[chosen, arm]),
        "P01 selected elbow is outside its maximizing set",
    )
    with np.errstate(divide="ignore"):
        capacity = np.where(covered, 1 / best, np.nan)
    useful = np.isfinite(capacity) & (capacity > 0)
    for i, name in enumerate(arms):
        counts = record["unique_x"]["world_plus_y"]["arms"][name]
        _check(
            counts["regular_finite_positive"] == int(useful[:, i].sum())
            and counts["unit_demand_feasible"]
            == int((useful[:, i] & (capacity[:, i] >= 1)).sum())
            and counts["all_admissible_ideal_unbounded"]
            == int(np.isposinf(capacity[:, i]).sum())
            and counts["missing_value"] == int(np.isnan(capacity[:, i]).sum()),
            "P01 stored +Y counts differ",
        )
    comparable = useful[:, 0] & useful[:, 1]
    ratio = capacity[comparable, 0] / capacity[comparable, 1]
    counts = record["unique_x"]["world_plus_y"]["paired_fourbar_over_gearbox"]
    _check(
        counts["finite_positive"] == len(ratio)
        and counts["above_one"] == np.count_nonzero(ratio > 1)
        and counts["below_one"] == np.count_nonzero(ratio < 1)
        and counts["equal_one"] == np.count_nonzero(ratio == 1),
        "P01 stored paired +Y counts differ",
    )
    paired = covered[:, 0] & covered[:, 1]
    different = paired & (selected[:, 0] != selected[:, 1])
    disjoint = paired & ((masks[:, 0] & masks[:, 1]) == 0)
    gearbox_tie = (masks[:, 1] & (masks[:, 1] - np.uint8(1))) != 0
    _check(
        record["unique_x_ideal"]["world_plus_y"][
            "different_selected_elbows_with_both_arms_available"
        ]
        == np.count_nonzero(different),
        "P01 stored +Y elbow selection count differs",
    )
    return {
        "paired": int(paired.sum()),
        "different_selected_elbows": int(different.sum()),
        "disjoint_maxima": int(disjoint.sum()),
        "different_selections_with_shared_maxima": int((different & ~disjoint).sum()),
        "different_selections_with_gearbox_tie": int((different & gearbox_tie).sum()),
    }


def audit_p05a_static(repo: Path) -> dict[str, Any]:
    """Authenticate P01 and recompute corrected elbows and original residuals."""
    custody = verify_planar_static(repo)
    root = repo / "results/planar_paths/planar_2r_v1/p01_static_controls_v1"
    cfg = load_planar_protocol(repo).config
    p01 = cfg["p01_force_atlas"]
    cases, arms = cfg["matrix"]["case_ids"], cfg["matrix"]["arm_ids"]
    settings = p01["area_integration"]
    integrals = audit_integral_operands(
        json.loads((root / "integrals.json").read_bytes()),
        cases,
        settings["tensor_gauss_orders"],
        settings["relative_acceptance"],
    )
    spatial = json.loads((root / "spatial.json").read_bytes())
    direction = spatial["metric_order"].index("world_plus_y")
    results: dict[str, dict[int, Counter[str]]] = {}
    for domain in ("historical_b", "full_paired"):
        results[domain] = {}
        for grid in p01["unique_x_grid"]["bins_per_axis_ladder"]:
            counts: Counter[str] = Counter()
            for case in cases:
                counts.update(
                    plus_y_elbows(
                        root / f"spatial/{case}/{domain}/cartesian_{grid}.npz",
                        direction,
                        arms,
                        spatial["cases"][case]["domains"][domain]["cartesian"][
                            str(grid)
                        ],
                    )
                )
            results[domain][grid] = counts
    return {
        "schema_version": "planar.paths.p05a.static_check.v1",
        "predecessor": custody,
        "elbow_tie_relative": _TIE_RELATIVE,
        "world_plus_y": results,
        "integrals": integrals,
    }
