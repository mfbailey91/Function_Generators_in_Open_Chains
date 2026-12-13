"""Audit a settled Phase B diagnostic without running a solver or changing it."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any

from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    verify_population_phase_inventory,
)

_PHASE_A_PLAN = (
    Path(__file__).resolve().parents[1]
    / "V4_8_CERTIFICATION_FOLLOWUP"
    / "phase_b_manifest.json"
)
_MAX_METADATA_BYTES = 4 * 1024**2
_MAX_JOURNAL_BYTES = 64 * 1024**2
_PHASES = ("planning", "flow")
_LANES = {"primary", "replay"}
_SETTLED_STATUSES = {"completed", "censored", "failed", "limit_breach"}


class DiagnosticAuditError(ValueError):
    """The recorded diagnostic cannot support the claimed disposition."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DiagnosticAuditError(message)


def _malformed_constant(value: str) -> Any:
    raise DiagnosticAuditError(f"Nonfinite JSON value {value}")


def _read_regular(path: Path, *, limit: int) -> bytes:
    _require(
        not path.is_symlink() and path.is_file(), f"Invalid diagnostic file {path}"
    )
    with path.open("rb") as stream:
        data = stream.read(limit + 1)
    _require(len(data) <= limit, f"Diagnostic file exceeds readback limit {path}")
    return data


def _json_object(data: bytes, context: str) -> dict[str, Any]:
    obj = json.loads(data, parse_constant=_malformed_constant)
    _require(isinstance(obj, dict), f"{context} must be a JSON object")
    return obj


def _read_json(path: Path) -> dict[str, Any]:
    return _json_object(_read_regular(path, limit=_MAX_METADATA_BYTES), str(path))


def _nonnegative(value: Any, context: str) -> float:
    _require(
        type(value) in {int, float} and math.isfinite(value) and value >= 0,
        f"Invalid {context}",
    )
    return float(value)


def _cell(raw: dict[str, Any]) -> PopulationCell:
    fields = {
        name: value
        for name, value in raw.items()
        if name not in {"cell_id", "ordinal", "predecessor_ordinal_zero_based"}
    }
    fields["level"] = PopulationLevel(**fields["level"])
    cell = PopulationCell(**fields)
    _require(cell.cell_id == raw["cell_id"], f"Cell identity changed: {cell.cell_id}")
    return cell


def _checked_phases(root, launch, expected, results):
    archives = {}
    source_revision = launch["source_revision"]
    for phase in _PHASES:
        phase_root = root / phase
        result = results.get(phase)
        if not phase_root.exists():
            _require(not phase_root.is_symlink(), f"Phase root is a symlink: {phase}")
            _require(result is None, f"Unmaterialized phase has a result: {phase}")
            archives[phase] = {"status": "not_materialized", "pair_archives": []}
            continue

        _require(
            not phase_root.is_symlink() and phase_root.is_dir(),
            f"Invalid phase root {phase}",
        )
        manifest_file = phase_root / "phase_manifest.json"
        if not manifest_file.exists():
            _require(
                not manifest_file.is_symlink(), f"Phase manifest is a symlink: {phase}"
            )
            _require(
                result is None or result["status"] != "complete",
                f"Complete phase lacks a manifest: {phase}",
            )
            pair_dir = phase_root / "pairs"
            _require(not pair_dir.is_symlink(), f"Pair directory is a symlink: {phase}")
            existing = sorted(path.name for path in pair_dir.glob("*.zip"))
            archives[phase] = {
                "status": "incomplete",
                "pair_archives": existing,
                "review_scope": "Observed files in an incomplete native phase.",
            }
            continue

        manifest_raw = _read_regular(manifest_file, limit=_MAX_METADATA_BYTES)
        manifest = _json_object(manifest_raw, str(manifest_file))
        digest = hashlib.sha256(manifest_raw).hexdigest()
        if result is not None:
            _require(
                result["status"] == "complete" and result["manifest_sha256"] == digest,
                f"Phase result and manifest disagree: {phase}",
            )
        identity = PopulationPhaseIdentity(**manifest["identity"])
        _require(
            identity.source_revision == source_revision,
            f"Phase source differs: {phase}",
        )
        _require(
            identity.environment_digest == launch["execution_digest"]
            and identity.config_digest == launch["design_digest"]
            and identity.phase_id == f"phase_b_{phase}",
            f"Phase launch identity differs: {phase}",
        )
        limits = PopulationPhaseLimits(**manifest["limits"])
        cells = [item for item in expected if item.column_id == phase]
        checked = verify_population_phase_inventory(
            phase_root, identity=identity, limits=limits, cells=cells
        )
        archives[phase] = {
            "status": "verified_native_inventory",
            "manifest_sha256": digest,
            "pair_archives": checked["completed_pairs"],
            "resource_totals": checked["resource_totals"],
            "review_scope": "Verified metadata, matrix, ledger and ZIP digests.",
            "phase_result_recorded": result is not None,
        }
    return archives


def _stage_summary(stages):
    groups = {}
    measured_reuse = []
    for stage in stages:
        key = (stage["lane"], stage["phase"], stage["stage"])
        summary = groups.setdefault(
            key,
            {
                "lane": key[0],
                "phase": key[1],
                "stage": key[2],
                "completed_count": 0,
                "completed_cpu_seconds": 0.0,
                "completed_wall_seconds": 0.0,
                "interrupted_count": 0,
                "peak_interrupted_cpu_lower_bound_seconds": None,
            },
        )
        if stage["status"] == "completed":
            summary["completed_count"] += 1
            summary["completed_cpu_seconds"] += stage["elapsed_cpu_seconds"]
            summary["completed_wall_seconds"] += stage["elapsed_wall_seconds"]
            if (
                stage["stage"] == "planning_policy_access"
                and stage["details"].get("cached") is True
            ):
                measured_reuse.append(stage)
        else:
            summary["interrupted_count"] += 1
            limit = stage["completion_cpu_lower_bound_seconds"]
            previous = summary["peak_interrupted_cpu_lower_bound_seconds"]
            summary["peak_interrupted_cpu_lower_bound_seconds"] = (
                limit if previous is None else max(previous, limit)
            )
    return list(groups.values()), measured_reuse


def _inspect_worker_events(events, expected, journal_settlement):
    stages = []
    active = []
    used_stage_ids = set()
    started = []
    completed = []
    outcomes = {}
    phase_results = {}
    censored = []
    replay = []
    replay_cells = []
    replay_phases = []
    seen_replay = False
    attempts_by_cell = {}
    last_clock = (0.0, 0.0)
    active_cell = None

    for row in events:
        event = row["event"]
        if event in {"stage_started", "stage_completed", "stage_interrupted"}:
            clocks = (
                _nonnegative(row["worker_cpu_seconds"], "worker CPU clock"),
                _nonnegative(row["wall_seconds"], "worker wall clock"),
            )
            _require(
                all(
                    now >= prior for now, prior in zip(clocks, last_clock, strict=True)
                ),
                f"Stage clocks regressed: {row['stage_id']}",
            )
            last_clock = clocks
            if event == "stage_started":
                phase = row["phase"]
                lane = row["lane"]
                stage_id = row["stage_id"]
                _require(
                    (
                        phase in _PHASES
                        or (phase is None and row["stage"] == "load_verified_inputs")
                    )
                    and lane in _LANES
                    and stage_id not in used_stage_ids,
                    f"Invalid or duplicate stage: {stage_id}",
                )
                if lane == "replay":
                    _require(
                        phase_results.get(phase, {}).get("status") == "complete",
                        "Replay began before primary archive publication",
                    )
                    seen_replay = True
                else:
                    _require(
                        not seen_replay, "Primary work occurred after replay began"
                    )
                used_stage_ids.add(stage_id)
                active.append(row)
                continue
            _require(bool(active), f"Stage ended without a start: {row['stage_id']}")
            initial = active.pop()
            _require(
                all(
                    initial[k] == row[k] for k in ("stage_id", "stage", "phase", "lane")
                ),
                f"Stage nesting or identity changed: {row['stage_id']}",
            )
            cpu = _nonnegative(row["elapsed_cpu_seconds"], "inclusive stage CPU")
            wall = _nonnegative(
                row["elapsed_wall_seconds"], "inclusive stage wall time"
            )
            _require(
                cpu <= clocks[0] - initial["worker_cpu_seconds"] + math.ulp(clocks[0])
                and wall <= clocks[1] - initial["wall_seconds"] + math.ulp(clocks[1]),
                f"Stage elapsed time exceeds its own boundary: {row['stage_id']}",
            )
            stage = {
                "stage_id": initial["stage_id"],
                "stage": initial["stage"],
                "phase": initial["phase"],
                "lane": initial["lane"],
                "cell_id": initial.get("cell_id"),
                "details": initial.get("details", {}),
            }
            if event == "stage_completed":
                stage.update(
                    status="completed",
                    elapsed_cpu_seconds=cpu,
                    elapsed_wall_seconds=wall,
                )
            else:
                stage.update(
                    status="interrupted", completion_cpu_lower_bound_seconds=cpu
                )
            stages.append(stage)
        elif event == "cell_started":
            cell_id = row["cell_id"]
            _require(
                not seen_replay and row["lane"] == "primary", "Invalid primary lane"
            )
            if active_cell is None:
                i = len(started)
                _require(
                    i < len(expected)
                    and cell_id == expected[i].cell_id
                    and row["phase"] == expected[i].column_id,
                    f"Unscheduled, skipped or reordered cell: {cell_id}",
                )
                active_cell = cell_id
                started.append(active_cell)
            else:
                _require(
                    active_cell == cell_id,
                    "A second primary cell started before settlement",
                )
            attempts_by_cell.setdefault(cell_id, []).append(row)
        elif event == "cell_complete":
            cell_id = row["cell_id"]
            _require(
                cell_id == active_cell and row["lane"] == "primary",
                f"Completion without matching cell start: {cell_id}",
            )
            completed.append(cell_id)
            active_cell = None
        elif event == "scientific_outcome":
            cell_id = row["cell_id"]
            if row["lane"] == "primary":
                _require(
                    cell_id == active_cell,
                    f"Scientific outcome without matching active cell: {cell_id}",
                )
                outcomes.setdefault(cell_id, []).append(row)
            elif row["lane"] == "replay":
                _require(
                    seen_replay and cell_id in completed,
                    f"Replay outcome does not match retained primary work: {cell_id}",
                )
                replay.append(row)
            else:
                raise DiagnosticAuditError(
                    f"Unknown scientific observation lane: {cell_id}"
                )
        elif event == "phase_result":
            phase = row["phase"]
            _require(
                phase in _PHASES and phase not in phase_results and not seen_replay,
                f"Unknown or duplicate phase result: {phase}",
            )
            phase_results[phase] = row
        elif event == "censored":
            censored.append(row)
        elif event == "cell_replay_verified":
            i = len(replay_cells)
            cell_id = row["cell_id"]
            _require(
                i < len(expected)
                and cell_id == expected[i].cell_id
                and cell_id in completed
                and row["lane"] == "replay",
                f"Unscheduled, skipped or reordered replay: {cell_id}",
            )
            replay_cells.append(cell_id)
            replay.append(row)
        elif event == "phase_replay_verified":
            phase = row["phase"]
            i = len(replay_phases)
            required = [cell.cell_id for cell in expected if cell.column_id == phase]
            _require(
                i < len(_PHASES)
                and phase == _PHASES[i]
                and all(cell in replay_cells for cell in required),
                f"Replay phase ended before its cells were verified: {phase}",
            )
            replay_phases.append(phase)
            replay.append(row)

    if journal_settlement["status"] == "completed":
        _require(
            not active
            and active_cell is None
            and len(completed) == len(expected)
            and replay_phases == list(_PHASES),
            "Completed settlement has unsettled primary work or replay",
        )

    elapsed_worker = _nonnegative(
        journal_settlement["worker_cpu_seconds"], "settled worker CPU"
    )
    for initial in active:
        # The reaped worker CPU is an observation, not a completion estimate.
        start = float(initial["worker_cpu_seconds"])
        stages.append(
            {
                "stage_id": initial["stage_id"],
                "stage": initial["stage"],
                "phase": initial["phase"],
                "lane": initial["lane"],
                "cell_id": initial.get("cell_id"),
                "details": initial.get("details", {}),
                "status": "censored",
                "completion_cpu_lower_bound_seconds": max(0.0, elapsed_worker - start),
            }
        )

    return {
        "completed": completed,
        "attempts_by_cell": attempts_by_cell,
        "replay_verified_phases": replay_phases,
        "active_cell": active_cell,
        "phase_results": phase_results,
        "scientific_observations": outcomes,
        "censored_events": censored,
        "replay_events": replay,
        "stages": stages,
    }


def _check_storage(root, settlement, terminal, limits):
    observed = 0
    for item in root.rglob("*"):
        _require(
            not item.is_symlink() and (item.is_file() or item.is_dir()),
            f"Non-regular member in diagnostic package: {item}",
        )
        if item.is_file() and item != root / "settlement.json":
            observed += item.stat().st_size
    _require(
        observed == settlement["diagnostic_bytes_before_settlement"],
        "Final logical byte count differs from the settlement",
    )
    mapping = {
        "peak_retained_bytes": "retained_bytes",
        "peak_temporary_bytes": "temporary_bytes",
        "peak_combined_bytes": "combined_bytes",
        "aggregate_rss_upper_bound_bytes": "peak_rss_bytes",
    }
    for recorded_name, limit_name in mapping.items():
        amount = _nonnegative(terminal[recorded_name], recorded_name)
        limit = _nonnegative(limits[limit_name], limit_name)
        _require(
            amount <= limit or terminal["status"] == "limit_breach",
            f"{recorded_name} exceeded its limit without a reported breach",
        )
    retained = observed + (root / "settlement.json").stat().st_size
    _require(
        settlement["diagnostic_retained_bytes"] == retained,
        "Final diagnostic byte charge differs from package size",
    )
    return observed


def _flow_horizon(observations, dt):
    measured = []
    for row in observations:
        tolerance = 32 * math.ulp(20.0)
        _require(
            row["dt"] == dt and row["scheduled_horizon"] == 20.0,
            "Flow observation differs from frozen timestep or horizon",
        )
        final_t = _nonnegative(row["final_t"], "flow final time")
        _require(
            final_t <= 20.0 + tolerance
            and type(row["completed_steps"]) is int
            and type(row["attempted_steps"]) is int
            and 0 <= row["completed_steps"] <= row["attempted_steps"],
            "Flow final time or step counts are inconsistent",
        )
        measured.append(
            {
                "scheduled_horizon": row["scheduled_horizon"],
                "observed_final_t": final_t,
                "completed_steps": row["completed_steps"],
                "scientific_status": row["scientific_status"],
                "full_horizon_observed": math.isclose(
                    final_t, 20.0, abs_tol=tolerance, rel_tol=0.0
                ),
            }
        )
    return measured


def inspect_phase_b(root: Path):
    """Validate fixed-workload order and summarize recorded diagnostic evidence."""
    _require(
        not root.is_symlink() and root.is_dir(), "Diagnostic root must be a directory"
    )
    manifest_raw = _read_regular(_PHASE_A_PLAN, limit=_MAX_METADATA_BYTES)
    phase_a = _json_object(manifest_raw, str(_PHASE_A_PLAN))
    launch_path = root / "launch.json"
    launch_raw = _read_regular(launch_path, limit=_MAX_METADATA_BYTES)
    launch = _json_object(launch_raw, str(launch_path))
    settlement = _read_json(root / "settlement.json")
    journal_raw = _read_regular(root / "supervisor.jsonl", limit=_MAX_JOURNAL_BYTES)
    _require(
        journal_raw.endswith(b"\n"), "Diagnostic journal has a truncated final record"
    )
    events = [
        _json_object(line, f"supervisor.jsonl:{number}")
        for number, line in enumerate(journal_raw.splitlines(), start=1)
    ]
    _require(
        bool(events) and events[0]["event"] == "profile_started",
        "Missing launch boundary",
    )
    _require(events[-1]["event"] == "profile_settled", "Missing terminal boundary")
    expected = [_cell(row) for row in launch["ordered_cells"]]
    _require(
        launch["ordered_cells"] == phase_a["ordered_cells"]
        and launch["phase_a_manifest_sha256"]
        == hashlib.sha256(manifest_raw).hexdigest()
        and launch["design_digest"] == phase_a["scientific_design_digest"],
        "Launch changed the frozen Phase B workload",
    )
    _require(
        not execution_identity_issues(
            launch["execution_identity"], workers=1, allow_archived_v2=True
        )
        and population_digest(launch["execution_identity"])
        == launch["execution_digest"]
        and launch["execution_identity"]["source_revision"] == launch["source_revision"]
        and launch["execution_identity"]["design_digest"] == launch["design_digest"],
        "Launch execution identity is incomplete or inconsistent",
    )
    journal_settlement = events[-1]
    _require(
        settlement["worker_supervisor_settlement"] == journal_settlement
        and settlement["source_revision"] == launch["source_revision"],
        "Settlement differs from the terminal journal record",
    )
    _require(
        journal_settlement["status"] in _SETTLED_STATUSES, "Unknown stop disposition"
    )
    active = _inspect_worker_events(events[1:-1], expected, journal_settlement)
    archives = _checked_phases(root, launch, expected, active["phase_results"])
    cpu = _nonnegative(
        journal_settlement["total_cpu_seconds"], "kernel-observed aggregate CPU"
    )
    charged = _nonnegative(
        settlement["cpu_seconds_charged"], "diagnostic ledger charge"
    )
    remaining = _nonnegative(
        launch["reconciled_prior_ledger"]["remaining_cpu_seconds"],
        "prior remaining CPU allowance",
    )
    _require(
        charged >= cpu
        and settlement["remaining_campaign_cpu_seconds"] == remaining - charged,
        "Ledger settlement did not apply the measured charge",
    )
    upper_bound = _nonnegative(
        journal_settlement["terminal_cpu_upper_bound_seconds"],
        "prospective aggregate CPU upper bound",
    )
    budget = _nonnegative(
        launch["effective_limits"]["aggregate_cpu_seconds"], "diagnostic CPU allocation"
    )
    _require(
        budget <= float(phase_a["caps"]["aggregate_diagnostic_cpu_seconds"]),
        "Launch raised the frozen diagnostic ceiling",
    )
    _require(upper_bound <= budget, "Prospective resource envelope exceeds the cap")
    _require(
        charged <= budget or journal_settlement["status"] == "limit_breach",
        "Resource settlement exceeds the diagnostic ceiling without a reported breach",
    )
    _require(
        all(
            events[0]["limits"].get(key) == value
            for key, value in launch["effective_limits"].items()
        ),
        "Supervisor limits differ from the launch",
    )
    if journal_settlement["status"] == "completed":
        _require(
            all(
                info["status"] == "verified_native_inventory"
                for info in archives.values()
            ),
            "Completed diagnostic is missing a verified native archive",
        )
    observed_bytes = _check_storage(
        root, settlement, journal_settlement, launch["effective_limits"]
    )
    _require(
        settlement["remaining_campaign_artifact_bytes"]
        == launch["reconciled_prior_ledger"]["remaining_artifact_bytes"]
        - settlement["diagnostic_retained_bytes"],
        "Ledger settlement did not apply the measured artifact charge",
    )
    grouped_stages, reuse = _stage_summary(active["stages"])
    cells = []
    for row in launch["ordered_cells"]:
        cell_id = row["cell_id"]
        status = (
            "completed"
            if cell_id in active["completed"]
            else journal_settlement["status"]
            if cell_id == active["active_cell"]
            else "not_started"
        )
        observations = active["scientific_observations"].get(cell_id, [])
        cell_summary = {
            **row,
            "status": status,
            "attempt_starts": active["attempts_by_cell"].get(cell_id, []),
            "scientific_observations": observations,
        }
        if row["column_id"] == "flow":
            cell_summary["horizon_observations"] = _flow_horizon(
                observations, row["level"]["flow_dt"]
            )
        cells.append(cell_summary)
    return {
        "schema_version": "v4.8.phase_b_diagnostic_readback.v1",
        "source_revision": launch["source_revision"],
        "phase_a_manifest_sha256": hashlib.sha256(manifest_raw).hexdigest(),
        "launch_sha256": hashlib.sha256(launch_raw).hexdigest(),
        "supervisor_journal_sha256": hashlib.sha256(journal_raw).hexdigest(),
        "status": journal_settlement["status"],
        "reason": journal_settlement.get("reason"),
        "continuation_status": "insufficient_profile",
        "ordered_cells": cells,
        "published_archives": archives,
        "stage_observations": active["stages"],
        "stage_summary": grouped_stages,
        "measured_warm_policy_access": reuse,
        "explicit_censor_events": active["censored_events"],
        "recorded_replay_events": active["replay_events"],
        "replay_verified_phases": active["replay_verified_phases"],
        "resource_settlement": settlement,
        "supervisor_terminal_event": journal_settlement,
        "observed_final_logical_bytes_before_settlement": observed_bytes,
        "measurement_scope": (
            "Stage clocks are inclusive. Nested and parent timings overlap. "
            "Archive timings include storage quota checks. "
            "Reuse is observed only for matching warm accesses inside this attempt. "
            "Censored durations are lower bounds. Population costs remain unqualified."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path)
    args = parser.parse_args()
    print(
        json.dumps(
            inspect_phase_b(args.run_root), indent=2, sort_keys=True, allow_nan=False
        )
    )


if __name__ == "__main__":
    main()
