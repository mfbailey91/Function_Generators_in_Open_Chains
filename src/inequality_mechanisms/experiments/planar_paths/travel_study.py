"""Replay all retained native travel paths under identical physical tasks."""

from __future__ import annotations

import gzip
import json
import math
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from hashlib import sha256
from itertools import groupby
from pathlib import Path
from typing import Any

import numpy as np

from inequality_mechanisms.audits.planar_study_package import (
    read_object,
    verify_study_package,
)
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.mounted_batch import (
    forward_mounted_u,
    lift_mounted_q,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    PlanarProtocol,
    load_planar_protocol,
)
from inequality_mechanisms.experiments.planar_paths.static_study import (
    PACKET,
    json_bytes,
)
from inequality_mechanisms.experiments.planar_paths.study_run import (
    Emit,
    run_admitted_study,
)
from inequality_mechanisms.experiments.planar_paths.travel_archive import (
    ArchivedArmTask,
    iter_archived_arm_tasks,
)
from inequality_mechanisms.experiments.planar_paths.travel_metrics import (
    OutputCurve,
    direct_curve,
    replay_curve,
)
from inequality_mechanisms.experiments.v4.controls import AtlasArm
from inequality_mechanisms.experiments.v4.integrated_transport import (
    integrated_task_shards,
)
from inequality_mechanisms.experiments.v4.span_common_physical_bank import (
    load_frozen_v3_6d_registry,
    realize_mounted_cases,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas import arms_for_realized

TRAVEL_PREDECESSOR = "p02_travel_replay_v1"
TRAVEL_RUN_ID = "p02_travel_replay_v2"
TRAVEL_SCHEMA = "planar.paths.p02.replay.v1"
POLICIES = ("dijkstra", "astar", "output_linear", "input_linear")
_ATOL = 2e-9
_RTOL = 1e-9


def travel_shards(protocol: PlanarProtocol, *, derived: bool = True) -> dict[str, str]:
    """Pin the same task blocks as V4.6 and one complete summary."""
    shards = {
        shard.shard_id: shard.relative_path.replace("cases/", "replay/", 1)
        for shard in integrated_task_shards(protocol.task_bank, scope="study")
    } | {
        "summary": "summary.json",
        "paired": "paired.jsonl.gz",
        "virtual_power": "virtual_power.json",
    }
    if derived:
        shards["predecessor_comparison"] = "predecessor_comparison.json"
    return shards


def verify_terminal(
    result: Mapping[str, Any], archived: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Compare a replayed exact terminal to the original force-column operands."""
    if archived is None:
        return {"status": "missing_provenance"}
    if result["status"] != "success":
        return {"status": "not_reached"}
    goal = result["goal"]
    vector_residuals: dict[str, float] = {}
    for now_key, archive_key in (
        ("q", "q"),
        ("u", "u"),
        ("x", "x"),
        ("direction", "direction"),
        ("signed_effort", "unit_force_actuator_effort"),
    ):
        current = np.asarray(goal[now_key])
        original = np.asarray(archived[archive_key])
        if current.shape != original.shape:
            return {"status": "terminal_mismatch"}
        vector_residuals[now_key] = float(np.max(np.abs(current - original)))
        if not np.allclose(current, original, atol=_ATOL, rtol=_RTOL):
            return {"status": "terminal_mismatch", "vector_residuals": vector_residuals}
    cap = goal["capacity"]
    expected_cap = archived["directional_capacity"]
    value = cap["value"]
    expected_value = expected_cap["value"]
    finite_pair = value is not None and expected_value is not None
    matches = (
        cap["status"] == expected_cap["status"]
        and (finite_pair or value is expected_value)
        and (
            not finite_pair or np.isclose(value, expected_value, atol=_ATOL, rtol=_RTOL)
        )
        and goal["whole_set_status"] == archived["whole_set_status"]
        and np.isclose(
            goal["peak_effort"],
            archived["unit_force_peak_effort_utilization"],
            atol=_ATOL,
            rtol=_RTOL,
        )
    )
    return {
        "status": "matched" if matches else "terminal_mismatch",
        "vector_residuals": vector_residuals,
        "capacity_absolute_residual": abs(value - expected_value)
        if finite_pair
        else None,
        "unit_force_peak_absolute_residual": abs(
            goal["peak_effort"] - archived["unit_force_peak_effort_utilization"]
        ),
    }


def verify_terminal_p05a(
    result: Mapping[str, Any], archived: Mapping[str, Any] | None
) -> dict[str, Any]:
    """Compare typed ideal ray outcomes without changing the frozen replay."""
    if archived is not None:
        capacity = archived["directional_capacity"]
        if (
            capacity["status"] == "unbounded"
            and capacity.get("reason") == "unbounded_ideal_direction"
            and capacity["value"] is None
        ):
            archived = dict(archived) | {
                "directional_capacity": capacity
                | {"status": "unbounded_ideal_direction"}
            }
    return verify_terminal(result, archived)


def _by_task(
    entries: Sequence[ArchivedArmTask],
    arms: Mapping[str, AtlasArm],
    protocol: PlanarProtocol,
) -> Iterable[dict[str, Any]]:
    config = protocol.config
    first = entries[0]
    task = first.task
    lookup = {row.arm_id: row for row in entries}
    if len(entries) != len(arms) or lookup.keys() != arms.keys():
        raise ValueError(
            f"missing or duplicate origin arms for {first.case_id}/{task.task_id}"
        )
    if any(archived.task != task for archived in entries):
        raise ValueError(
            f"origin arms carry different physical tasks for {task.task_id}"
        )
    loads = config["p03_load"]["frontier_loads"]
    quantile = config["p02_replay"]["arc_capacity_quantile"]
    timing = config["p04_losses"]["timed_sensitivity"]
    q_feed = config["p04_losses"]["q_feed"]
    smoke = config["matrix"]["scopes"][timing["scope"]]
    common_duration = None
    if (
        first.case_id in smoke["case_ids"]
        and task.task_id in smoke["task_ids_by_bank"][first.bank_id]
    ):
        common_duration = (
            timing["duration_factor"] * math.dist(task.q_start, task.q_goal) / q_feed
        )
    reference_samples = config["numerics"]["historical_planner"]["edge_n_samples"]
    direct_input = {
        arm_id: direct_curve(arm, task, "input_linear", n_samples=reference_samples)
        for arm_id, arm in arms.items()
    }

    for origin in entries:
        for policy in POLICIES:
            route = origin.routes.get(policy)
            if policy == "input_linear":
                curve = direct_input[origin.arm_id]
                original_status = "generated_direct_reference"
            else:
                assert route is not None
                original_status = route.status
                kind = (
                    "output_linear"
                    if policy == "output_linear"
                    else "archived_output_linear"
                )
                curve = None if route.q is None else OutputCurve(route.q, kind)
            q_digest = (
                sha256(np.asarray(curve.q, dtype="<f8").tobytes()).hexdigest()
                if curve is not None
                else None
            )
            if route is not None and route.trial_id is not None:
                route_id = route.trial_id
            else:
                route_id = sha256(
                    json_bytes(
                        {
                            "case": origin.case_id,
                            "arm": origin.arm_id,
                            "task": origin.task_id,
                            "policy": policy,
                            "q_sha256": q_digest,
                            "source": original_status,
                        }
                    )
                ).hexdigest()
            for arm_id, evaluator in arms.items():
                result: dict[str, Any]
                historical = lookup[arm_id]
                if curve is None:
                    result = {
                        "status": original_status
                        if route is not None
                        else "direct_unavailable"
                    }
                else:
                    result = replay_curve(
                        evaluator,
                        task,
                        curve,
                        loads=loads,
                        arc_quantile=quantile,
                        q_feed=q_feed,
                        common_duration=common_duration,
                    )
                terminal = verify_terminal(result, historical.force)
                if origin.provenance_issues or historical.provenance_issues:
                    terminal["status"] = "missing_provenance"
                if result["status"] == "success":
                    chord = math.dist(result["start"]["u"], result["goal"]["u"])
                    travel = result["lengths"]["u"]
                    result["direct_actuator_chord"] = chord
                    result["actuator_travel_excess"] = travel - chord
                    if travel < chord - _ATOL:
                        terminal["status"] = "historical_travel_mismatch"
                parity = None
                archive_pose_errors = None
                if (
                    route is not None
                    and route.lengths is not None
                    and arm_id == origin.arm_id
                    and result["status"] == "success"
                ):
                    parity = {
                        axis: abs(result["lengths"][axis] - route.lengths[axis])
                        for axis in ("u", "q", "x")
                    }
                    assert route.q is not None and route.u is not None
                    inverse = lift_mounted_q(evaluator.branch, route.q)
                    forward = forward_mounted_u(evaluator.branch, route.u)
                    pose_pass = bool(
                        np.all(inverse.valid)
                        and np.all(forward.valid)
                        and np.allclose(inverse.u, route.u, atol=_ATOL, rtol=_RTOL)
                        and np.allclose(
                            forward.q_forward, route.q, atol=1e-9, rtol=_RTOL
                        )
                    )
                    if pose_pass:
                        archive_pose_errors = {
                            "u": float(np.max(np.abs(inverse.u - route.u))),
                            "q": float(np.max(np.abs(forward.q_forward - route.q))),
                        }
                    if not pose_pass or not all(
                        math.isclose(
                            result["lengths"][axis],
                            route.lengths[axis],
                            abs_tol=_ATOL,
                            rel_tol=_RTOL,
                        )
                        for axis in parity
                    ):
                        terminal["status"] = "historical_travel_mismatch"
                yield {
                    "schema_version": TRAVEL_SCHEMA,
                    "source_case": origin.case_id,
                    "bank_id": origin.bank_id,
                    "task_id": origin.task_id,
                    "origin_arm": origin.arm_id,
                    "evaluating_arm": arm_id,
                    "domain_id": "historical_b",
                    "physical_task": {
                        "q_start": task.q_start,
                        "x_start": task.x_start,
                        "q_goal": task.q_goal,
                        "x_goal": task.x_goal,
                        "direction": task.direction,
                    },
                    "policy": policy,
                    "route_source_status": original_status,
                    "route_source_trial": route.trial_id if route is not None else None,
                    "physical_curve_sha256": q_digest,
                    "physical_curve_samples": len(np.asarray(curve.q))
                    if curve is not None
                    else 0,
                    "route_id": route_id,
                    "route_force_trial": historical.force_trial_id,
                    "route_custody": {
                        "shard_id": origin.shard_id,
                        "raw_sha256": origin.raw_sha256,
                        "joined_sha256": origin.joined_sha256,
                        "provenance_issues": list(origin.provenance_issues),
                    },
                    "historical_replay_parity_abs_error": parity,
                    "historical_origin_lengths": route.lengths
                    if route is not None
                    else None,
                    "historical_pose_parity_abs_error": archive_pose_errors,
                    "historical_force_check": terminal,
                    "metrics": result,
                }


def iter_travel_replay(
    repo: Path,
    protocol: PlanarProtocol,
    *,
    shard_ids: Sequence[str] | None = None,
) -> Iterable[tuple[str, list[dict[str, Any]]]]:
    """Yield bounded replay rows by immutable V4.6 archive shard."""
    l1, l2 = protocol.config["robot"]["links"]
    registry = load_frozen_v3_6d_registry(repo_root=repo)
    mounted = {case.case.case_id: case for case in realize_mounted_cases(registry)}
    arms: dict[str, dict[str, AtlasArm]] = {}
    for shard_id, block in groupby(
        iter_archived_arm_tasks(repo, protocol, shard_ids=shard_ids),
        key=lambda value: value.shard_id,
    ):
        rows: list[dict[str, Any]] = []
        for (_, case_id), same_task in groupby(
            block, key=lambda value: (value.task_id, value.case_id)
        ):
            if case_id not in arms:
                arms[case_id] = arms_for_realized(mounted[case_id], L1=l1, L2=l2)
            rows.extend(_by_task(list(same_task), arms[case_id], protocol))
        yield shard_id, rows


def paired_travel_contrasts(
    rows: Sequence[Mapping[str, Any]],
) -> Iterable[dict[str, Any]]:
    """Preserve the paired counterfactual differences at each physical task."""
    fourbar, gear = "fourbar", "span_matched_gearbox"
    for _, group in groupby(rows, key=lambda row: row["task_id"]):
        by_route = {
            (row["policy"], row["origin_arm"], row["evaluating_arm"]): row
            for row in group
        }
        contrasts = {
            "fourbar_route_transmission": ((fourbar, fourbar), (fourbar, gear)),
            "gearbox_route_transmission": ((gear, fourbar), (gear, gear)),
            "own_native_routes": ((fourbar, fourbar), (gear, gear)),
            "fourbar_rerouting": ((fourbar, fourbar), (gear, fourbar)),
            "gearbox_rerouting": ((gear, gear), (fourbar, gear)),
        }
        for policy in ("dijkstra", "astar"):
            for contrast, (left_key, right_key) in contrasts.items():
                left = by_route[policy, *left_key]
                right = by_route[policy, *right_key]
                am, bm = left["metrics"], right["metrics"]
                both = am["status"] == bm["status"] == "success"
                lc = am["sampled_capacity_minimum"]["value"] if both else None
                rc = bm["sampled_capacity_minimum"]["value"] if both else None
                yield {
                    "case": left["source_case"],
                    "bank_id": left["bank_id"],
                    "task_id": left["task_id"],
                    "policy": policy,
                    "contrast": contrast,
                    "left_route_id": left["route_id"],
                    "right_route_id": right["route_id"],
                    "left_status": am["status"],
                    "right_status": bm["status"],
                    "left_evaluating_arm": left["evaluating_arm"],
                    "right_evaluating_arm": right["evaluating_arm"],
                    "left_minus_right_actuator_travel": (
                        am["lengths"]["u"] - bm["lengths"]["u"] if both else None
                    ),
                    "left_minus_right_sampled_bottleneck_capacity": (
                        lc - rc if lc is not None and rc is not None else None
                    ),
                }


def travel_summary(
    counts: Mapping[tuple[str, ...], int], total: int, protocol: PlanarProtocol
) -> dict[str, Any]:
    expected = (
        len(protocol.config["matrix"]["case_ids"])
        * 128
        * len(protocol.config["matrix"]["arm_ids"]) ** 2
        * len(POLICIES)
    )
    mismatches = sum(
        count
        for (
            _,
            _,
            origin,
            evaluator,
            policy,
            route_status,
            result,
            terminal,
        ), count in counts.items()
        if terminal
        in {"terminal_mismatch", "historical_travel_mismatch", "missing_provenance"}
        or route_status == "missing_provenance"
        or (origin == evaluator and result != "success")
    )
    return {
        "schema_version": TRAVEL_SCHEMA,
        "status": "pass"
        if total == expected and mismatches == 0
        else "incomplete_or_unresolved",
        "attempted_replays": total,
        "expected_replays": expected,
        "mismatch_or_missing_count": mismatches,
        "archive_resolution": protocol.config["numerics"]["historical_planner"],
        "denominators_grouped_by": [
            "case",
            "bank",
            "origin",
            "evaluator",
            "policy",
            "recorded_route_status",
            "replay_status",
            "historical_force_check",
        ],
        "denominators": [
            {"group": list(category), "count": count}
            for category, count in sorted(counts.items())
        ],
    }


def travel_count_key(row: Mapping[str, Any]) -> tuple[str, ...]:
    return (
        row["source_case"],
        row["bank_id"],
        row["origin_arm"],
        row["evaluating_arm"],
        row["policy"],
        row["route_source_status"],
        row["metrics"]["status"],
        row["historical_force_check"]["status"],
    )


def _verify_stage_entry(repo: Path, config: Mapping[str, Any]) -> None:
    progress = json.loads((repo / PACKET / "progress.json").read_bytes())
    previous = progress["stages"]["P01"]
    profile = config["development_profile"]
    if sha256_file(repo / profile["path"]) != profile["sha256"]:
        raise ValueError("P02 development resource qualification changed")
    if progress["current_stage"] != "P02" or previous["state"] != "internally_complete":
        raise ValueError("P02 requires the completed P01 gate")
    if (
        sha256_file(repo / PACKET / previous["verification"])
        != config["p01_readback_sha256"]
        or sha256_file(repo / PACKET / previous["software_gate"])
        != config["p01_regression_sha256"]
        or sha256_file(repo / previous["generated_evidence"][0] / "manifest.json")
        != config["p01_manifest_sha256"]
    ):
        raise ValueError("P02 P01 evidence or verification identity changed")


def _load_rows(data: bytes) -> list[dict[str, Any]]:
    return [json.loads(line) for line in gzip.decompress(data).splitlines()]


def _compare_corrected_block(
    before: Sequence[Mapping[str, Any]], after: Sequence[Mapping[str, Any]]
) -> int:
    changed = 0
    if len(before) != len(after):
        raise ValueError("P02 correction changed the block denominator")
    for historic, corrected in zip(before, after, strict=True):
        old_check = historic["historical_force_check"]
        new_check = corrected["historical_force_check"]
        previous_status = old_check["status"]
        if (
            previous_status not in {"matched", "terminal_mismatch"}
            or new_check["status"] != "matched"
            or dict(historic)
            | {"historical_force_check": old_check | {"status": "matched"}}
            != corrected
        ):
            raise ValueError(
                "P02 correction changed a numerical operand or failed parity"
            )
        changed += int(previous_status == "terminal_mismatch")
    return changed


def run_travel_study(repo: Path) -> Path:
    """Derive the corrected P02 receipt from the authenticated full native replay."""
    protocol = load_planar_protocol(repo)
    predecessors = travel_shards(protocol, derived=False)
    before_root, before_manifest, before_receipt = verify_study_package(
        repo, TRAVEL_PREDECESSOR, predecessors
    )
    before_report = read_object(before_root / "summary.json")

    def validate(config: Mapping[str, Any]) -> None:
        _verify_stage_entry(repo, config)
        previous = config["predecessor"]
        if (
            previous["manifest_sha256"] != before_receipt["manifest_sha256"]
            or previous["run_id"] != TRAVEL_PREDECESSOR
            or before_manifest["status"] != "completed"
            or before_report["status"] != "incomplete_or_unresolved"
            or before_report["mismatch_or_missing_count"] != previous["rejected_rows"]
        ):
            raise ValueError("P02 correction requires the exact recorded predecessor")

    def produce(emit: Emit) -> Iterable[tuple[str, bytes]]:
        correction_cfg = read_object(
            repo / f"configs/planar_paths/{TRAVEL_RUN_ID}.json"
        )
        predecessor = correction_cfg["predecessor"]
        selected = tuple(predecessor["rerun_shards"])
        rerun = dict(iter_travel_replay(repo, protocol, shard_ids=selected))
        if set(rerun) != set(selected):
            raise ValueError("P02 correction omitted a rejected archival block")
        counts: Counter[tuple[str, ...]] = Counter()
        total = 0
        changes = {}
        for shard in integrated_task_shards(protocol.task_bank, scope="study"):
            key = shard.shard_id
            member = (before_root / predecessors[key]).read_bytes()
            if sha256(member).hexdigest() != before_manifest["files"][key]["sha256"]:
                raise ValueError("P02 predecessor changed after input preflight")
            rows = _load_rows(member)
            if key in rerun:
                corrected = [json.loads(json_bytes(row)) for row in rerun[key]]
                changes[key] = _compare_corrected_block(rows, corrected)
                rows = corrected
                member = gzip.compress(b"".join(map(json_bytes, rows)), mtime=0)
            elif any(
                row["historical_force_check"]["status"] != "matched" for row in rows
            ):
                raise ValueError("P02 predecessor has an unregistered parity failure")
            counts.update(travel_count_key(row) for row in rows)
            total += len(rows)
            yield key, member
            emit({"event": "derived_replay_block", "stage_id": key, "rows": len(rows)})
        if sum(changes.values()) != predecessor["rejected_rows"]:
            raise ValueError("P02 correction did not account for all prior rejections")
        for key in ("paired", "virtual_power"):
            data = (before_root / predecessors[key]).read_bytes()
            if sha256(data).hexdigest() != before_manifest["files"][key]["sha256"]:
                raise ValueError(f"P02 predecessor {key} changed")
            yield key, data
        yield (
            "predecessor_comparison",
            json_bytes(
                {
                    "predecessor": predecessor["run_id"],
                    "predecessor_manifest_sha256": before_receipt["manifest_sha256"],
                    "predecessor_source_revision": before_receipt["source_revision"],
                    "recomputed_shards": changes,
                    "byte_identical_archival_blocks": len(predecessors)
                    - 3
                    - len(changes),
                    "verdict_only_changes": sum(changes.values()),
                    "predicate": "abs(replay-archive) <= 2e-9 + 1e-9 * abs(archive)",
                }
            ),
        )
        yield "summary", json_bytes(travel_summary(counts, total, protocol))

    return run_admitted_study(
        repo,
        TRAVEL_RUN_ID,
        expected=travel_shards(protocol),
        validate=validate,
        produce=produce,
    )
