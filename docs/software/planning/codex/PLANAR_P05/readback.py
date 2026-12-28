"""Recompute the P05 review from pinned 2R archives and emit a read-only receipt."""

import argparse
import gzip
import json
import math
from collections import Counter
from hashlib import file_digest
from pathlib import Path
from statistics import fmean

from atlas_readback import audit_atlas
from native_witness import audit_native_witness

INTEGRATED = Path("results/v4_review/v4_6_integrated_application_study")
CORRECTION = Path("results/v4_review/v4_8_review_corrections")
TASK_BANK = Path("configs/v4/integrated_task_bank_v1.json")
EVALUATION = Path("configs/v4/integrated_evaluation_v1.json")
POPULATION = Path("docs/software/planning/codex/V4_8_CONTINUATION/progress.json")
ARMS = ("fourbar", "span_matched_gearbox", "identity_on_shared_q")
POLICIES = ("dijkstra", "astar", "unit_task_direction")
COMPARISON_ARMS = ARMS[:2]
BASELINE = "b7e2f1259d74073430f704b3cba37dbe85c5448b"
OUTCOMES = ("both", "fourbar_only", "gearbox_only", "neither")
STUDY_MANIFEST_SHA = "b326c0742056ebdd79ee1528d3eb3b7106ea063bd093a171cf323e5c9cfd5c6a"
CORRECTION_MANIFEST_SHA = (
    "5168d26e045649f486175918309bf442bdc4939bf0c8f74e0fa8a7aff6408365"
)
PINNED = {
    INTEGRATED / "manifest.json": STUDY_MANIFEST_SHA,
    CORRECTION / "manifest.json": CORRECTION_MANIFEST_SHA,
    TASK_BANK: "fe52833119900220ac2ca45b2ff23149fe9f5307bf34659799cb11d2071de432",
    EVALUATION: "f6da2e07c4e4e6ae2642aa9c1198bbf1921eead5e35b7f7b9047ab10945f8685",
    POPULATION: "52884c8ba2bba34ec7eb4db46f0e5472e685b0d3f291c00a80d6634f7ceb7f69",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def authenticated(path, sha256, byte_count=None):
    require(
        path.is_file() and path.resolve() == path, f"Missing or aliased input {path}"
    )
    if byte_count is not None:
        require(path.stat().st_size == byte_count, f"Length mismatch for {path}")
    with path.open("rb") as stream:
        actual = file_digest(stream, "sha256").hexdigest()
    require(actual == sha256, f"Digest mismatch for {path}")
    return path


def member(root, inventory, name):
    entry = inventory[name]
    return authenticated(root / name, entry["sha256"], entry["byte_count"])


def read_json(path):
    return json.loads(path.read_bytes())


def read_joined(root, inventory, manifest, cases, tasks):
    for bank, bank_tasks in sorted(tasks.items()):
        for case in sorted(cases):
            path = member(root, inventory, f"joined/{case}/{bank}.jsonl.gz")
            with gzip.open(path, "rt", encoding="utf-8") as stream:
                shard = [json.loads(line) for line in stream]
            seen = {row["task_id"] for row in shard}
            require(
                seen == set(bank_tasks) and len(shard) == len(seen),
                f"Incomplete or duplicate task IDs in {path}",
            )
            for row in sorted(shard, key=lambda item: item["task_id"]):
                require(
                    row["schema_version"] == "v4.6.integrated_paired_task.v1"
                    and row["bank_id"] == bank
                    and row["case_or_pair_id"] == case
                    and row["task_weight"] == bank_tasks[row["task_id"]]["weight"]
                    and row["bank_digest"] == manifest["source_bank_digest"]
                    and row["config_digest"] == manifest["config_digest"],
                    f"Unexpected joined row identity in {path}",
                )
                yield row, path.relative_to(root).as_posix()


def usable_record(policy, arm):
    source = policy["arms"][arm]
    value = source["value"]
    finite = type(value) in (float, int) and math.isfinite(value)
    result = {"trial_id": source["trial_id"], "status": source["status"]}
    if policy["column_id"] == "force":
        require(
            source["status"] == "finite" and finite,
            "Unexpected nonregular force in the frozen V4.6 task bank",
        )
        require(
            source["success"] is (value >= 0.0),
            "Joined log capacity and unit-demand feasibility disagree",
        )
        result.update(
            log_capacity=value, value=math.exp(value), feasible=source["success"]
        )
    else:
        success = source["status"] == "success"
        require(
            source["success"] is success and finite == success,
            "Unexpected planning operand and status",
        )
        require(not success or value >= 0, "Negative planning travel")
        require(success or value is None, "Undefined planning travel must be null")
        result.update(value=value, feasible=success)
    return result


def pair_record(joined, lineage):
    selected = {}
    for policy in joined["policies"]:
        name = policy["policy_id"]
        if name not in POLICIES:
            continue
        expected_column = "force" if name == "unit_task_direction" else "planning"
        require(
            name not in selected
            and policy["column_id"] == expected_column
            and set(policy["arms"]) == set(ARMS),
            "Duplicate or inconsistent P05 policy operands",
        )
        arms = {arm: usable_record(policy, arm) for arm in ARMS}
        left, right = (arms[arm]["value"] for arm in COMPARISON_ARMS)
        difference = None if left is None or right is None else left - right
        result = {"arms": arms, "fourbar_minus_gearbox": difference}
        if expected_column == "force":
            log_left, log_right = (arms[arm]["log_capacity"] for arm in COMPARISON_ARMS)
            log_ratio = log_left - log_right
            result.update(log_ratio=log_ratio, fourbar_over_gearbox=math.exp(log_ratio))
            expected_contrast = log_ratio
        else:
            expected_contrast = difference
        require(
            expected_contrast == policy["paired_continuous_contrast"],
            "Joined paired contrast differs from its operands",
        )
        selected[name] = result
    require(set(selected) == set(POLICIES), "Missing a P05 policy")
    return {
        "bank_id": joined["bank_id"],
        "case_id": joined["case_or_pair_id"],
        "task_id": joined["task_id"],
        "source_joined_shard": lineage,
        "policies": selected,
    }


def outcome(left, right):
    if left:
        return "both" if right else "fourbar_only"
    return "gearbox_only" if right else "neither"


def stats(pairs, policy):
    rows = [item["policies"][policy] for item in pairs]
    arms = {arm: [row["arms"][arm] for row in rows] for arm in ARMS}
    finite = {
        arm: [row["value"] for row in records if row["value"] is not None]
        for arm, records in arms.items()
    }
    means = {arm: fmean(values) if values else None for arm, values in finite.items()}
    categories = Counter(
        outcome(left["feasible"], right["feasible"])
        for left, right in zip(*(arms[arm] for arm in COMPARISON_ARMS), strict=True)
    )
    differences = [
        row["fourbar_minus_gearbox"]
        for row in rows
        if row["fourbar_minus_gearbox"] is not None
    ]
    report = {
        "attempted": len(rows),
        "defined_pairs": len(differences),
        "finite_counts": {arm: len(values) for arm, values in finite.items()},
        "statuses": {
            arm: dict(Counter(r["status"] for r in records))
            for arm, records in arms.items()
        },
        "paired_feasibility": {name: categories[name] for name in OUTCOMES},
        "mean_by_arm": means,
        "mean_fourbar_minus_gearbox": fmean(differences) if differences else None,
        "difference_sign_counts": {
            name: sum(sign == (d > 0) - (d < 0) for d in differences)
            for name, sign in (("lower", -1), ("equal", 0), ("higher", 1))
        },
    }
    if policy == "unit_task_direction":
        logs = [row["log_ratio"] for row in rows]
        report["mean_log_ratio"] = fmean(logs)
        report["geometric_mean_ratio"] = math.exp(report["mean_log_ratio"])
    elif all(means[arm] is not None for arm in COMPARISON_ARMS):
        report["ratio_of_mean_travel"] = (
            means["fourbar"] / means["span_matched_gearbox"]
        )
    return report


def examples(pairs):
    def travel(row):
        return row["policies"]["dijkstra"]["fourbar_minus_gearbox"]

    def terminal_ratio(row):
        return row["policies"]["unit_task_direction"]["fourbar_over_gearbox"]

    def identity(row):
        return {name: row[name] for name in ("case_id", "task_id")}

    defined = [row for row in pairs if travel(row) is not None]
    return {
        "first_sorted_pair": identity(pairs[0]),
        "smallest_absolute_travel_contrast": identity(
            min(defined, key=lambda r: abs(travel(r)))
        ),
        "greatest_fourbar_travel_disadvantage": identity(max(defined, key=travel))
        if max(map(travel, defined)) > 0
        else None,
        "greatest_fourbar_terminal_capacity_disadvantage": identity(
            min(pairs, key=terminal_ratio)
        ),
        "endpoint_limited_loaded_path": None,
        "exploratory_145_145": identity(
            next(r for r in pairs if r["case_id"] == "span_j1_145_j2_145")
        ),
    }


def calibration(root, inventory, evaluation):
    report = read_json(member(root, inventory, "calibration/report.json"))
    decision = report["decision"]
    require(
        all(
            decision[key] == evaluation[key]
            for key in ("grid_n", "edge_n_samples", "planning_resolution_status")
        ),
        "Inherited planning calibration and evaluation disagree",
    )
    comparisons = [
        *decision["grid_comparisons"],
        decision["edge_quadrature_comparison"],
    ]
    result = []
    for group in comparisons:
        rows = group["records"]
        require(
            len(rows) == group["n_attempted_arm_tasks"], "Calibration count mismatch"
        )
        for row in rows:
            relative = row["relative_cost_change_to_fine"]
            if relative is not None:
                coarse, fine = row["coarse_actuator_cost"], row["fine_actuator_cost"]
                require(
                    row["coarse_status"] == row["fine_status"] == "success"
                    and abs(fine - coarse) == row["absolute_cost_change"]
                    and abs(fine - coarse) / fine == relative,
                    "Calibration change differs from its recorded costs",
                )
        regular = [r for r in rows if r["relative_cost_change_to_fine"] is not None]
        worst = max(regular, key=lambda r: r["relative_cost_change_to_fine"])
        result.append(
            {
                **{key: value for key, value in group.items() if key != "records"},
                "n_nonzero_common_costs": len(regular),
                "n_over_proposed_two_percent": sum(
                    r["relative_cost_change_to_fine"] > 0.02 for r in regular
                ),
                "worst_relative_change_row": worst,
            }
        )
    return result


def audit(repo, atlas_html):
    pinned = {
        name: read_json(authenticated(repo / name, sha)) for name, sha in PINNED.items()
    }
    prior = pinned[POPULATION]
    require(
        prior["status"] == "incomplete_execution"
        and prior["exact_blocker"] == "resource_projection_insufficient_profile"
        and prior["active_profiling"]["c4_authorized"] is False,
        "Inherited campaign gate differs from the pinned P05 baseline",
    )
    task_bank, evaluation = pinned[TASK_BANK], pinned[EVALUATION]
    tasks = {
        b["bank_id"]: {t["task_id"]: t for t in b["tasks"]} for b in task_bank["banks"]
    }
    cases = task_bank["geometry"]["case_ids"]
    require(len(cases) == len(set(cases)) == 17, "Unexpected frozen case inventory")
    require(
        set(tasks) == {"neutral", "application"}
        and all(len(t) == 64 for t in tasks.values()),
        "Unexpected frozen task roster",
    )
    manifest = pinned[INTEGRATED / "manifest.json"]
    inventory = {entry["path"]: entry for entry in manifest["files"]}
    integrated_root = repo / INTEGRATED
    pairs = [
        pair_record(row, member_path)
        for row, member_path in read_joined(
            integrated_root, inventory, manifest, cases, tasks
        )
    ]
    require(
        len(pairs) == manifest["n_case_tasks"], "Integrated paired denominator mismatch"
    )
    trial_ids = [
        a["trial_id"]
        for row in pairs
        for p in row["policies"].values()
        for a in p["arms"].values()
    ]
    require(
        len(trial_ids) == len(set(trial_ids)), "Duplicate historical trial identity"
    )

    bank_results = {}
    for bank in sorted(tasks):
        rows = [row for row in pairs if row["bank_id"] == bank]
        bank_results[bank] = {
            "summary": {p: stats(rows, p) for p in POLICIES},
            "cases": {
                case: {
                    p: stats([row for row in rows if row["case_id"] == case], p)
                    for p in POLICIES
                }
                for case in sorted(cases)
            },
            "examples": examples(rows),
            "astar_dijkstra_objective_disagreements": sum(
                row["policies"]["astar"]["arms"][arm]["value"]
                != row["policies"]["dijkstra"]["arms"][arm]["value"]
                for row in rows
                for arm in ARMS
            ),
        }

    correction = pinned[CORRECTION / "manifest.json"]
    correction_files = {entry["path"]: entry for entry in correction["files"]}
    historical = read_json(
        member(repo / CORRECTION, correction_files, "effect_readout.json")
    )
    for row in historical["rows"]:
        policy = row["policy_id"]
        if policy not in POLICIES:
            continue
        summary = bank_results[row["bank_id"]]["summary"][policy]
        key = (
            "mean_log_ratio"
            if policy == "unit_task_direction"
            else "mean_fourbar_minus_gearbox"
        )
        require(
            math.isclose(summary[key], row["estimate"], rel_tol=1e-12),
            "Independently calculated estimate differs from corrected report",
        )
        require(
            summary["attempted"] == row["coverage"]["attempted"]
            and summary["defined_pairs"] == row["coverage"]["defined"],
            "Independently calculated coverage differs from corrected report",
        )
        expected = row["coverage"]["paired_outcomes"]
        require(
            list(summary["paired_feasibility"].values())
            == [
                expected["both_success"],
                expected["fourbar_only_success"],
                expected["gearbox_only_success"],
                expected["neither_success"],
            ],
            "Independently calculated outcomes differ from corrected report",
        )

    bounds = task_bank["geometry"]["required_q_domain"]
    return {
        "schema_version": "planar.p05.retained_evidence_readback.v1",
        "baseline_revision": BASELINE,
        "pinned_inputs": {key.as_posix(): value for key, value in PINNED.items()},
        "frozen_v46_source_revision": manifest["source_git_revision"],
        "frozen_v46_files_digest": manifest["files_digest"],
        "required_q_domain": bounds,
        "planning_resolution_status": evaluation["planning_resolution_status"],
        "planning_calibration_readback": calibration(
            integrated_root, inventory, evaluation
        ),
        "paired_results": bank_results,
        "paired_rows": pairs,
        "archived_trajectory_witness": audit_native_witness(repo, manifest, task_bank),
        "force_atlas": audit_atlas(repo, bounds, atlas_html),
        "population": {
            "status": prior["status"],
            "blocker": prior["exact_blocker"],
            "fine_cells_outstanding": prior["frozen_fine_cells_outstanding"],
            "C4_authorized": prior["active_profiling"]["c4_authorized"],
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    parser.add_argument(
        "--atlas-html", type=Path, help="Original attached offline atlas"
    )
    args = parser.parse_args()
    result = audit(args.repo.resolve(strict=True), args.atlas_html)
    print(json.dumps(result, allow_nan=False, sort_keys=True, separators=(",", ":")))


if __name__ == "__main__":
    main()
