"""Independent arithmetic and complete-block checks for P02 path replay."""

from __future__ import annotations

import gzip
import math
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from itertools import product
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    require,
    verify_study_package,
)
from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_study import json_bytes
from inequality_mechanisms.experiments.planar_paths.travel_study import (
    POLICIES,
    TRAVEL_PREDECESSOR,
    TRAVEL_RUN_ID,
    TRAVEL_SCHEMA,
    _compare_corrected_block,
    iter_travel_replay,
    paired_travel_contrasts,
    travel_count_key,
    travel_shards,
    travel_summary,
)
from inequality_mechanisms.experiments.v4.integrated_application import TrialKey
from inequality_mechanisms.experiments.v4.integrated_transport import (
    integrated_task_shards,
)
from inequality_mechanisms.metrics.path_force import bounded_arc_fraction
from inequality_mechanisms.metrics.wrench_directions import DIRECTION_EPS


def _bounded_rows(path: Path, max_rows: int) -> Iterator[dict[str, Any]]:
    with gzip.open(path, "rt", encoding="utf-8") as source:
        count = 0
        while line := source.readline(512 * 1024 + 1):
            count += 1
            require(
                len(line) <= 512 * 1024 and count <= max_rows,
                f"P02 block exceeds its bounded roster: {path.name}",
            )
            yield read_json_text(line)


def _row_key(row: Mapping[str, Any]) -> tuple[str, str, str, str]:
    return row["task_id"], row["origin_arm"], row["evaluating_arm"], row["policy"]


def _check_route_metrics(
    rows: list[dict[str, Any]],
) -> tuple[int, int, int]:
    qx_lengths: dict[tuple[str, str, str], tuple[float, float]] = {}
    curve_ids: dict[tuple[str, str, str], tuple[Any, ...]] = {}
    goals: dict[tuple[str, str], tuple[Any, ...]] = {}
    endpoint_checks = geometry_checks = 0
    for row in rows:
        task, origin, evaluating, policy = _row_key(row)
        signature = (task, origin, policy)
        curve_id = (
            row["route_id"],
            row["physical_curve_sha256"],
            row["physical_curve_samples"],
        )
        require(
            curve_ids.setdefault(signature, curve_id) == curve_id,
            "P02 physical curve ID changed between evaluation arms",
        )
        metrics = row["metrics"]
        if metrics["status"] != "success":
            continue
        lengths = metrics["lengths"]
        geometry = (lengths["q"], lengths["x"])
        previous_geometry = qx_lengths.setdefault(signature, geometry)
        require(
            all(
                math.isclose(value, baseline, abs_tol=1e-12, rel_tol=1e-12)
                for value, baseline in zip(geometry, previous_geometry, strict=True)
            ),
            "P02 evaluator changed the physical Q or X arc length",
        )
        geometry_checks += 1
        start, goal = metrics["start"], metrics["goal"]
        physical = row["physical_task"]
        require(
            all(
                list(state["q"]) == list(physical[f"q_{endpoint}"])
                and list(state["direction"]) == list(physical["direction"])
                and math.dist(state["x"], physical[f"x_{endpoint}"]) <= 1e-9
                for endpoint, state in (("start", start), ("goal", goal))
            ),
            "P02 evaluation moved the frozen physical endpoints or direction",
        )
        if origin == evaluating and policy != "input_linear":
            errors = row["historical_replay_parity_abs_error"]
            archived_lengths = row["historical_origin_lengths"]
            pose = row["historical_pose_parity_abs_error"]
            require(
                set(errors) == set(archived_lengths) == {"u", "q", "x"}
                and set(pose) == {"u", "q"}
                and all(
                    math.isfinite(value) and 0 <= value <= 8e-9
                    for value in pose.values()
                )
                and all(
                    errors[axis] == abs(lengths[axis] - archived_lengths[axis])
                    and math.isclose(
                        lengths[axis],
                        archived_lengths[axis],
                        abs_tol=2e-9,
                        rel_tol=1e-9,
                    )
                    for axis in errors
                ),
                "P02 historical sample parity was not preserved",
            )
        for endpoint in (start, goal):
            signed = endpoint["signed_effort"]
            peak = max(abs(value) for value in signed)
            capacity = endpoint["capacity"]
            require(
                math.isclose(
                    peak, endpoint["peak_effort"], abs_tol=1e-12, rel_tol=1e-12
                )
                and (
                    (peak <= DIRECTION_EPS and capacity["value"] is None)
                    or (
                        peak > DIRECTION_EPS
                        and capacity["status"] == "finite"
                        and math.isclose(1 / peak, capacity["value"], rel_tol=1e-12)
                    )
                ),
                "P02 endpoint capacity and signed unit-force effort disagree",
            )
            endpoint_checks += 1
        terminal = (
            goal["q"],
            goal["direction"],
            goal["capacity"],
            goal["whole_set_status"],
        )
        require(
            goals.setdefault((task, evaluating), terminal) == terminal,
            "P02 terminal force changed with route",
        )
        chord = math.dist(start["u"], goal["u"])
        require(
            math.isclose(chord, metrics["direct_actuator_chord"], abs_tol=1e-12)
            and math.isclose(
                lengths["u"] - chord, metrics["actuator_travel_excess"], abs_tol=1e-12
            )
            and lengths["u"] >= chord - 2e-9
            and row["historical_force_check"]["status"] == "matched",
            "P02 travel or frozen terminal force parity failed",
        )
    return geometry_checks, endpoint_checks, len(goals)


def _p05a_operands(
    metrics: Mapping[str, Any], loads: Sequence[float]
) -> tuple[int, int, int, float]:
    """Independently check sampled point labels and bound retained arc ratios."""
    for endpoint in ("start", "goal"):
        state = metrics[endpoint]
        raw = max(abs(value) for value in state["signed_effort"])
        projected = raw / math.hypot(*state["direction"])
        effective = 0.0 if projected <= DIRECTION_EPS else projected
        label = state["capacity"]
        coherent = (
            label["status"] == "unbounded_ideal_direction" and label["value"] is None
            if effective == 0.0
            else label["status"] == "finite"
            and label["value"] is not None
            and math.isclose(label["value"], 1.0 / effective, rel_tol=1e-12)
        )
        require(
            math.isclose(state["peak_effort"], raw, rel_tol=1e-12)
            and math.isclose(state["effective_demand"], effective, rel_tol=1e-12)
            and coherent,
            "P05A terminal label differs from its directional operand",
        )
    fractions = metrics["arc_fractions_below_load"]
    require(
        [row["load"] for row in fractions] == list(loads),
        "P05A arc fractions disagree with the frozen load thresholds",
    )
    finite = overshoots = 0
    max_raw = 0.0
    for row in fractions:
        raw = row["fraction"]
        if metrics["lengths"]["q"] == 0.0:
            require(raw is None, "P05A zero-motion arc fraction must be undefined")
        else:
            require(
                type(raw) in (int, float),
                "P05A moving route omits its retained arc fraction",
            )
            bounded = bounded_arc_fraction(raw, metrics["sample_count"] - 1)
            require(
                bounded["raw_fraction"] == raw, "P05A arc audit lost raw provenance"
            )
            finite += 1
            overshoots += raw > 1.0
            max_raw = max(max_raw, raw)
    return 2, finite, overshoots, max_raw


def verify_planar_travel(
    repo: Path, *, p05a_compatibility: bool = False
) -> dict[str, Any]:
    """Check all represented comparisons and recompute a frozen block subset."""
    protocol = load_planar_protocol(repo)
    roster = travel_shards(protocol)
    root, manifest, receipt = verify_study_package(repo, TRAVEL_RUN_ID, roster)
    if manifest["status"] != "completed":
        return receipt | {"status": "incomplete_execution"}
    summary = read_object(root / "summary.json")
    predecessor, original_manifest, original_receipt = verify_study_package(
        repo, TRAVEL_PREDECESSOR, travel_shards(protocol, derived=False)
    )
    change = read_object(root / "predecessor_comparison.json")
    config = read_object(repo / f"configs/planar_paths/{TRAVEL_RUN_ID}.json")[
        "predecessor"
    ]
    rebuilt = change["recomputed_shards"]
    require(
        change["predecessor"] == TRAVEL_PREDECESSOR
        and change["predecessor_manifest_sha256"]
        == original_receipt["manifest_sha256"]
        == config["manifest_sha256"]
        and change["predecessor_source_revision"] == original_receipt["source_revision"]
        and set(rebuilt) == set(config["rerun_shards"]),
        "P02 corrective evidence has the wrong predecessor or correction scope",
    )
    copied = verdict_changes = 0

    archive_path = repo / protocol.config["upstream"]["archived_travel"]["manifest"]
    archive = read_object(archive_path)
    hashes = {row["path"]: row["sha256"] for row in archive["files"]}
    arm_ids = protocol.config["matrix"]["arm_ids"]
    smoke_cases = protocol.config["matrix"]["scopes"]["smoke"]["case_ids"]
    selected: dict[str, list[dict[str, Any]]] = {}
    task_index = {
        task["task_id"]: task
        for bank in protocol.task_bank["banks"]
        for task in bank["tasks"]
    }
    paired_rows = iter(_bounded_rows(root / "paired.jsonl.gz", 17 * 128 * 10))
    paired_count = 0
    bank_digest = protocol.task_bank["sha256"]
    evaluation_digest = protocol.config["upstream"]["evaluation_digest"]
    totals = [0, 0, 0]
    count: Counter[tuple[str, ...]] = Counter()
    total_rows = 0
    compatibility_endpoints = compatibility_fractions = compatibility_overshoots = 0
    max_raw_fraction = 0.0
    for shard in integrated_task_shards(protocol.task_bank, scope="study"):
        rows = list(_bounded_rows(root / roster[shard.shard_id], 216))
        expected = set(product(shard.task_ids, arm_ids, arm_ids, POLICIES))
        require(
            len(rows) == len(expected) and {_row_key(row) for row in rows} == expected,
            f"P02 block omits, repeats or changes a comparison: {shard.shard_id}",
        )
        raw = hashes[shard.relative_path]
        joined_sha = hashes[f"joined/{shard.case_id}/{shard.bank_id}.jsonl.gz"]
        for row in rows:
            custody = row["route_custody"]
            task_id, origin, evaluator, policy = _row_key(row)
            task = task_index[task_id]
            force_id = TrialKey(
                bank_digest,
                task_id,
                shard.case_id,
                evaluator,
                "force",
                "unit_task_direction",
                evaluation_digest,
            ).trial_id
            native_id = (
                TrialKey(
                    bank_digest,
                    task_id,
                    shard.case_id,
                    origin,
                    "planning",
                    policy,
                    evaluation_digest,
                ).trial_id
                if policy in ("astar", "dijkstra")
                else None
            )
            require(
                row["physical_task"]
                == {
                    key: task[key]
                    for key in ("q_start", "q_goal", "x_start", "x_goal", "direction")
                }
                and row["route_force_trial"] == force_id
                and row["route_source_trial"] == native_id
                and (native_id is None or native_id == row["route_id"])
                and len(row["route_id"]) == 64,
                f"P02 archived trial or physical task differs: {shard.shard_id}",
            )
            require(
                row["schema_version"] == TRAVEL_SCHEMA
                and row["source_case"] == shard.case_id
                and row["bank_id"] == shard.bank_id
                and row["domain_id"] == "historical_b"
                and custody["shard_id"] == shard.shard_id
                and custody["raw_sha256"] == raw
                and custody["joined_sha256"] == joined_sha,
                f"P02 row source and task lock mismatch: {shard.shard_id}",
            )
        if shard.shard_id in rebuilt:
            old = list(_bounded_rows(predecessor / roster[shard.shard_id], 216))
            correction_count = _compare_corrected_block(old, rows)
            require(
                correction_count == rebuilt[shard.shard_id], "Wrong P02 repair count"
            )
            verdict_changes += correction_count
        else:
            key = shard.shard_id
            require(
                original_manifest["files"][key]["sha256"]
                == manifest["files"][key]["sha256"],
                "P02 correction silently changed an unaffected source block",
            )
            copied += 1
        for i, value in enumerate(_check_route_metrics(rows)):
            totals[i] += value
        if p05a_compatibility:
            for row in rows:
                metrics = row["metrics"]
                if metrics["status"] != "success":
                    continue
                endpoints, fractions, bounded, raw_peak = _p05a_operands(
                    metrics, protocol.config["p03_load"]["frontier_loads"]
                )
                compatibility_endpoints += endpoints
                compatibility_fractions += fractions
                compatibility_overshoots += bounded
                max_raw_fraction = max(max_raw_fraction, raw_peak)
        for contrast in paired_travel_contrasts(rows):
            require(
                next(paired_rows, None) == contrast,
                "P02 paired comparison arithmetic changed",
            )
            paired_count += 1
        count.update(travel_count_key(row) for row in rows)
        total_rows += len(rows)
        if shard.case_id in smoke_cases and shard.block == 0:
            selected[shard.shard_id] = rows

    require(
        next(paired_rows, None) is None and paired_count == 17 * 128 * 10,
        "P02 paired comparison denominator changed",
    )
    require(
        verdict_changes == change["verdict_only_changes"] == config["rejected_rows"]
        and copied == change["byte_identical_archival_blocks"]
        and all(
            original_manifest["files"][key]["sha256"]
            == manifest["files"][key]["sha256"]
            for key in ("paired", "virtual_power")
        ),
        "P02 correction changed the recorded evidence-provenance scope",
    )
    power = read_object(root / "virtual_power.json")
    require(
        power["passed"] is True
        and power["seed"] == protocol.config["numerics"]["randomized_control_seed"]
        and set(power["cases"]) == set(smoke_cases)
        and all(
            set(controls) == set(arm_ids)
            and all(row["passed"] for row in controls.values())
            for controls in power["cases"].values()
        ),
        "P02 independent virtual-power fixtures did not pass",
    )
    require(
        summary == travel_summary(count, total_rows, protocol)
        and summary["status"] == "pass",
        "P02 report differs from replay rows or has unresolved source parity",
    )
    require(len(selected) == 6, "P02 replay witness did not select six fixed blocks")
    repeated = 0
    for shard_id, rows in iter_travel_replay(repo, protocol, shard_ids=tuple(selected)):
        require(
            [read_json_text(json_bytes(row).decode()) for row in rows]
            == selected.pop(shard_id),
            f"P02 fresh physical replay differs: {shard_id}",
        )
        repeated += len(rows)
    require(not selected, "P02 fresh replay omitted a selected archival block")
    if p05a_compatibility:
        receipt["p05a_compatibility"] = {
            "thresholded_endpoint_operands_checked": compatibility_endpoints,
            "finite_raw_arc_fractions_checked": compatibility_fractions,
            "raw_arc_fractions_above_one_within_bound": compatibility_overshoots,
            "maximum_raw_arc_fraction": max_raw_fraction,
        }
    return receipt | {
        "status": "pass",
        "attempted_replays": total_rows,
        "common_geometry_rows_checked": totals[0],
        "force_endpoints_checked": totals[1],
        "unique_evaluating_goal_groups": totals[2],
        "fresh_replay_rows": repeated,
        "corrected_terminal_verdicts": verdict_changes,
        "authenticated_unchanged_archival_blocks": copied,
        "paired_contrasts_checked": paired_count,
        "qualified_for_resource_projection": not receipt[
            "resource_projection_identity_issues"
        ],
    }
