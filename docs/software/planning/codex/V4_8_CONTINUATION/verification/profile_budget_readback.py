"""Read-only verification and reconciliation for the bounded V4.8 resource profile."""

from __future__ import annotations

import argparse
import hashlib
import math
import re
import subprocess
from collections import Counter
from collections.abc import Mapping, Sequence
from itertools import groupby
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.integrated_application import (
    REQUIRED_POLICY_CELLS,
)
from inequality_mechanisms.experiments.v4.paired_population_matrix import (
    PopulationCell,
    PopulationLevel,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_roster import (
    PROFILE_MANIFEST,
    ProfilePhase,
    ProfileRoster,
    load_profile_roster,
    ordered_cell_ids_sha256,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_worker import (
    profile_phase_identity,
    profile_phase_limits,
)
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    ALL_COLUMNS,
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_evaluation import (
    PopulationEvaluator,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PHASE_MATRIX_SCHEMA,
    PopulationPhaseIdentity,
    PopulationPhaseLimits,
    _identity_payload,
    _iter_matrix,
    _pairs,
    _remaining_checkpoint_record,
    _sha256_json,
    _validate_ledger,
    iter_population_phase_outcomes,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_resource_projection import (
    resource_work,
)

_LAUNCH = "v4.8.bounded_profile_launch.v1"
_SETTLEMENT = "v4.8.bounded_profile_settlement.v1"
_STATUSES = {"completed", "censored", "failed", "limit_breach"}
_CONTROL = {"launch.json", "supervisor.jsonl", "settlement.json"}
_MAX_METADATA = 4 * 1024**2
_MAX_EVENT = 256 * 1024
_CLOCK_TICK = 1e-5  # process_time and wait4 use distinct kernel representations.


def _require(condition: Any, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _object(raw: bytes) -> dict[str, Any]:
    value = read_json_text(raw.decode())
    _require(isinstance(value, dict), "Expected a diagnostic JSON object")
    return value


def _read(path: Path) -> bytes:
    _require(path.is_file() and not path.is_symlink(), f"Invalid file: {path}")
    with path.open("rb") as stream:
        raw = stream.read(_MAX_METADATA + 1)
    _require(len(raw) <= _MAX_METADATA, f"Oversized metadata: {path}")
    return raw


def _number(value: Any, label: str) -> float:
    _require(
        type(value) in (int, float) and math.isfinite(value) and value >= 0,
        f"Invalid nonnegative number: {label}",
    )
    return float(value)


def _integer(value: Any, label: str) -> int:
    _require(type(value) is int and value >= 0, f"Invalid byte or count field: {label}")
    return value


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=repo)


def _inspect_launch(
    repo: Path,
    root: Path,
    roster: ProfileRoster,
    launch: dict[str, Any],
    *,
    check_git: bool,
) -> PhaseBBudget:
    slot = launch["slot"]
    _require(
        slot in roster.slots and roster.slots[slot],
        "Unregistered native profiling slot",
    )
    manifest = roster.manifest
    planned = manifest["slots"][slot]
    manifest_path = Path(PROFILE_MANIFEST)
    config = _read(repo / manifest_path)
    execution = launch["execution_identity"]
    source = launch["source_revision"]
    checkout = launch["checkout_revision"]
    _require(
        launch["schema_version"] == _LAUNCH
        and launch["registered_root"] == planned["registered_root"]
        and root == repo / planned["registered_root"]
        and launch["manifest_sha256"] == hashlib.sha256(config).hexdigest()
        and launch["environment_digest"] == population_digest(execution)
        and execution["source_revision"] == source
        and execution["design_digest"] == roster.design_digest
        and not execution_identity_issues(execution, workers=1, require_storage=True)
        and all(
            isinstance(rev, str) and re.fullmatch(r"[0-9a-f]{40}", rev)
            for rev in (source, checkout)
        ),
        "Launch identity differs from the registered profile",
    )
    if check_git:
        verify_profile_git_launch(repo, launch)

    budget = PhaseBBudget(**launch["effective_limits"])
    caps = manifest["caps"]
    prior_bytes = _integer(launch["prior_retained_bytes"], "prior retained bytes")
    prior_cpu = _integer(launch["prior_cpu_seconds_charged"], "prior profile CPU")
    prior_readback_cpu = _integer(
        launch["prior_readback_cpu_seconds_charged"], "prior readback CPU"
    )
    _require(
        budget.aggregate_cpu_seconds <= planned["cpu_seconds"]
        and prior_cpu + prior_readback_cpu + budget.aggregate_cpu_seconds
        <= caps["aggregate_cpu_seconds"]
        and prior_bytes + budget.retained_bytes <= caps["retained_bytes"]
        and prior_bytes + budget.combined_bytes <= caps["combined_bytes"]
        and budget.temporary_bytes <= budget.combined_bytes
        and budget.peak_rss_bytes <= caps["max_rss_bytes"]
        and budget.peak_rss_bytes
        <= execution["environment"]["processor"]["physical_memory_bytes"]
        * caps["max_ram_fraction"],
        "Launch limits exceed the approved profile allocation",
    )
    return budget


def verify_profile_git_launch(repo: Path, launch: Mapping[str, Any]) -> None:
    """Bind the previously validated launch to its recorded Git commits."""
    source, checkout = launch["source_revision"], launch["checkout_revision"]
    _require(
        all(
            isinstance(rev, str) and re.fullmatch(r"[0-9a-f]{40}", rev)
            for rev in (source, checkout)
        ),
        "Invalid launch revision",
    )
    _git(repo, "merge-base", "--is-ancestor", source, checkout)
    manifest_path = Path(PROFILE_MANIFEST)
    for revision in {source, checkout}:
        raw = _git(repo, "show", f"{revision}:{manifest_path.as_posix()}")
        _require(
            hashlib.sha256(raw).hexdigest() == launch["manifest_sha256"],
            "Launch Git revision does not pin the exact committed manifest",
        )
    _git(repo, "diff", "--quiet", source, checkout, "--", "src", "scripts", "configs")


def _root_inventory(root: Path) -> tuple[int, dict[str, str]]:
    total = 0
    members = {}
    for path in sorted(root.rglob("*")):
        _require(
            not path.is_symlink() and (path.is_file() or path.is_dir()),
            f"Untrusted member: {path}",
        )
        if path.is_file():
            size = path.stat().st_size
            members[path.relative_to(root).as_posix()] = sha256_file(
                path, max_bytes=max(1, size)
            )
            total += size
    return total, members


def _journal(path: Path, budget: PhaseBBudget) -> tuple[list[dict[str, Any]], str]:
    _require(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_size <= budget.parent_retained_bytes,
        "Invalid supervisor journal",
    )
    digest = hashlib.sha256()
    rows = []
    with path.open("rb") as stream:
        while raw := stream.readline(_MAX_EVENT + 1):
            _require(
                raw.endswith(b"\n") and len(raw) <= _MAX_EVENT,
                "Supervisor journal has a truncated or oversized record",
            )
            digest.update(raw)
            rows.append(_object(raw))
    _require(len(rows) >= 2, "Supervisor journal lacks settlement boundaries")
    return rows, digest.hexdigest()


def _check_settlement(
    launch: dict[str, Any],
    settlement: dict[str, Any],
    opening: dict[str, Any],
    terminal: dict[str, Any],
    budget: PhaseBBudget,
    retained_bytes: int,
    caps: Mapping[str, Any],
) -> None:
    status = terminal["status"]
    _require(
        opening["event"] == "profile_started"
        and opening["limits"] == launch["effective_limits"]
        and terminal["event"] == "profile_settled"
        and status in _STATUSES
        and settlement["schema_version"] == _SETTLEMENT
        and all(
            settlement[key] == launch[key]
            for key in (
                "slot",
                "source_revision",
                "checkout_revision",
                "manifest_sha256",
                "prior_retained_bytes",
                "prior_cpu_seconds_charged",
                "prior_readback_cpu_seconds_charged",
            )
        )
        and settlement["worker_supervisor_settlement"] == terminal
        and type(settlement["new_scientific_cells"]) is int
        and settlement["new_scientific_cells"] == 0,
        "Settlement differs from its exact journal boundaries or launch",
    )
    prelaunch = _number(terminal["prelaunch_cpu_seconds"], "prelaunch CPU")
    startup = _number(terminal["startup_child_cpu_seconds"], "startup child CPU")
    parent = _number(terminal["supervisor_cpu_seconds"], "supervisor CPU")
    worker = _number(terminal["worker_cpu_seconds"], "worker CPU")
    measured = _number(terminal["total_cpu_seconds"], "aggregate journal CPU")
    observed = _number(settlement["observed_cpu_seconds"], "observed invocation CPU")
    charged = _integer(settlement["cpu_seconds_charged"], "settled CPU charge")
    _number(terminal["elapsed_wall_seconds"], "settled wall clock")
    _require(
        prelaunch == opening["prelaunch_cpu_seconds"]
        and startup == opening["startup_child_cpu_seconds"]
        and measured == prelaunch + startup + parent + worker
        and measured <= observed
        and charged == math.ceil(observed + 0.25)
        and terminal["terminal_cpu_upper_bound_seconds"]
        == prelaunch
        + startup
        + budget.supervisor_cpu_seconds
        + budget.worker_cpu_seconds
        + budget.termination_margin_seconds
        and terminal["terminal_cpu_upper_bound_seconds"]
        <= budget.aggregate_cpu_seconds,
        "CPU clocks, prospective partition, or exact debit do not reconcile",
    )

    rss = _integer(terminal["aggregate_rss_upper_bound_bytes"], "aggregate RSS")
    retained_peak = _integer(terminal["peak_retained_bytes"], "retained high water")
    temporary_peak = _integer(terminal["peak_temporary_bytes"], "temporary high water")
    combined_peak = _integer(terminal["peak_combined_bytes"], "combined high water")
    _require(
        rss
        == _integer(terminal["worker_peak_rss_bytes"], "worker RSS")
        + _integer(terminal["supervisor_peak_rss_bytes"], "supervisor RSS")
        and settlement["diagnostic_retained_bytes"] == retained_bytes
        and settlement["accounted_peak_combined_bytes"]
        == launch["prior_retained_bytes"] + max(retained_bytes, combined_peak)
        and max(retained_peak, temporary_peak) <= combined_peak,
        "Memory or storage amounts do not reconcile",
    )
    postpublication_breach = (
        charged > budget.aggregate_cpu_seconds
        or launch["prior_retained_bytes"] + retained_bytes > caps["retained_bytes"]
        or settlement["accounted_peak_combined_bytes"] > caps["combined_bytes"]
        or rss > budget.peak_rss_bytes
    )
    _require(
        settlement["diagnostic_state"]
        == ("limit_breach" if postpublication_breach else status),
        "Post-publication resource disposition does not reconcile",
    )
    within_live_limits = (
        measured <= budget.aggregate_cpu_seconds
        and rss <= budget.peak_rss_bytes
        and retained_peak <= budget.retained_bytes
        and temporary_peak <= budget.temporary_bytes
        and combined_peak <= budget.combined_bytes
    )
    _require(
        within_live_limits or status == "limit_breach",
        "A live resource overrun was not settled as a breach",
    )


def _outcome(row: Mapping[str, Any], cell: PopulationCell) -> dict[str, Any]:
    _require(
        row["cell_id"] == cell.cell_id
        and row["column_id"] == cell.column_id
        and row["policy_id"] == cell.policy_id
        and isinstance(row["scientific_status"], str),
        "Scientific observation departed from the scheduled policy",
    )
    record = {"scientific_status": row["scientific_status"]}
    if cell.column_id == "flow":
        fields = (
            "dt",
            "scheduled_horizon",
            "final_t",
            "attempted_steps",
            "completed_steps",
        )
        record.update({key: row[key] for key in fields})
        _require(
            row["dt"] == cell.level.flow_dt
            and row["scheduled_horizon"] == 20.0
            and _number(row["final_t"], "flow final time") <= 20.0 + 32 * math.ulp(20.0)
            and _integer(row["completed_steps"], "flow completed steps")
            <= _integer(row["attempted_steps"], "flow attempted steps"),
            "Flow profile changed the frozen horizon or reported impossible steps",
        )
    return record


def _archive_outcome(
    outcome: Mapping[str, Any], cell: PopulationCell
) -> dict[str, Any]:
    record = {"scientific_status": outcome["status"]}
    if cell.column_id == "flow":
        result = outcome["result"]
        record.update(
            dt=result["spec"]["dt"],
            scheduled_horizon=result["spec"]["horizon"],
            final_t=result["final_t"],
            attempted_steps=result["attempted_steps"],
            completed_steps=result["completed_steps"],
        )
    return record


class _PhaseEvents:
    def __init__(self, phase: ProfilePhase) -> None:
        self.phase = phase
        self.primary: list[dict[str, Any]] = []
        self.replay = 0
        self.attempts = 0
        self.active: dict[str, Any] | None = None
        self.outcome: dict[str, Any] | None = None
        self.replay_outcome: dict[str, Any] | None = None
        self.result: dict[str, Any] | None = None
        self.interruption: dict[str, Any] | None = None
        self.replay_marker: dict[str, Any] | None = None
        self.restart_started = False
        self.archive_inventoried = False
        self.replay_read = 0
        self.replay_computed = 0
        self.replay_finished = False

    @property
    def finished(self) -> bool:
        return (
            self.result is not None
            and self.result["status"] == "complete"
            and self.archive_inventoried
            and (not self.phase.replay or self.replay_marker is not None)
        )

    def observe(self, row: dict[str, Any]) -> None:
        name = row["event"]
        lane = row["lane"]
        cells = self.phase.cells
        if lane == "replay":
            _require(
                self.phase.replay
                and self.result is not None
                and self.result["status"] == "complete",
                "Replay preceded a sealed archive or was unscheduled",
            )
        if name == "cell_started":
            cursor = len(self.primary)
            _require(
                lane == "primary"
                and self.result is None
                and cursor < len(cells)
                and row["cell_id"] == cells[cursor].cell_id,
                "Primary start departed from the exact ordered roster",
            )
            expected = 0 if self.active is None else self.active["attempt"] + 1
            _require(
                type(row["attempt"]) is int
                and row["attempt"] == expected
                and expected <= 1,
                "Native attempt sequence changed",
            )
            self.active, self.outcome = row, None
            self.attempts += 1
        elif name == "scientific_outcome":
            if lane == "primary":
                _require(
                    self.active is not None and self.outcome is None,
                    "Observed outcome without a unique active primary attempt",
                )
                self.outcome = _outcome(row, cells[len(self.primary)])
            else:
                _require(
                    self.replay < len(cells) and self.replay_outcome is None,
                    "Observed duplicate or excess replay outcome",
                )
                self.replay_outcome = _outcome(row, cells[self.replay])
        elif name == "cell_complete":
            _require(
                lane == "primary"
                and self.active is not None
                and row["cell_id"] == self.active["cell_id"]
                and self.outcome is not None,
                "Cell completion lacks an outcome",
            )
            self.primary.append(self.outcome)
            self.active, self.outcome = None, None
        elif name == "phase_result":
            _require(
                lane == "primary"
                and self.result is None
                and row["status"] in {"complete", "incomplete_execution"}
                and (row["status"] != "complete" or len(self.primary) == len(cells)),
                "Native result exceeds its observed generation",
            )
            self.result = row
        elif name == "cell_replay_verified":
            _require(
                lane == "replay"
                and self.replay < len(cells)
                and self.replay_read == self.replay_computed == self.replay + 1
                and row["cell_id"] == cells[self.replay].cell_id
                and self.replay_outcome == self.primary[self.replay],
                "Fresh replay order or scientific outcome differs from primary",
            )
            self.replay += 1
            self.replay_outcome = None
        elif name == "phase_replay_verified":
            _require(
                lane == "replay"
                and self.replay_marker is None
                and self.replay == len(cells)
                and self.replay_finished,
                "Replay omitted ordered cells or did not exhaust native readback",
            )
            self.replay_marker = row
        elif name == "phase_interrupted_for_resume":
            boundary = self.phase.interrupt_after
            _require(
                lane == "primary"
                and self.active is None
                and self.result is None
                and self.interruption is None
                and boundary == len(self.primary)
                and boundary == row["emission_count"]
                and row["progress"]["n_verified"] == boundary
                and row["progress"]["n_cells"] == len(cells)
                and row["progress"]["n_remaining"] == len(cells) - boundary
                and row["remaining_ids_sha256"]
                == ordered_cell_ids_sha256(cells[boundary:]),
                "Restart changed the deliberate emission boundary or exact suffix",
            )
            self.interruption = row
        elif name == "stage_completed":
            stage = row["stage"]
            if stage == "verify_archive_inventory":
                _require(
                    self.result is not None
                    and self.result["status"] == "complete"
                    and not self.archive_inventoried
                    and (lane == "replay") == self.phase.replay,
                    "Archive inventory preceded publication or used the wrong lane",
                )
                self.archive_inventoried = True
            elif stage in {"read_archive_next", "independent_replay"}:
                _require(
                    lane == "replay"
                    and self.archive_inventoried
                    and self.replay < len(cells)
                    and row["cell_id"] == cells[self.replay].cell_id,
                    "Native readback or replay stages departed from the ordered roster",
                )
                if stage == "read_archive_next":
                    _require(
                        self.replay_read == self.replay,
                        "Duplicate native readback of a replay cell",
                    )
                    self.replay_read += 1
                else:
                    _require(
                        self.replay_read == self.replay + 1
                        and self.replay_computed == self.replay,
                        "Fresh replay did not follow its retained archive read",
                    )
                    self.replay_computed += 1
            elif stage == "finish_archive_readback":
                _require(
                    lane == "replay"
                    and not self.replay_finished
                    and self.replay == len(cells),
                    "Archive readback ended early",
                )
                self.replay_finished = True
        elif name == "stage_started" and row["stage"] == "native_phase_resume":
            _require(
                lane == "primary"
                and self.interruption is not None
                and not self.restart_started,
                "Unscheduled restart",
            )
            self.restart_started = True
        if (
            name == "cell_started"
            and self.phase.interrupt_after is not None
            and len(self.primary) >= self.phase.interrupt_after
        ):
            _require(
                self.restart_started,
                "Primary passed the frozen boundary without restart",
            )


def _stage_group(
    row: Mapping[str, Any], cell: PopulationCell | None
) -> tuple[Any, ...]:
    detail = row["details"]
    stage = row["stage"]
    per_cell = cell is not None and stage in {
        "native_cell",
        "retained_cell",
        "evaluate_policy",
        "encode_cell_trajectory",
        "write_cell_archive",
        "scientific_validation",
        "read_archive_next",
        "independent_replay",
        "planning_policy_access",
    }
    return (
        row["phase"],
        row["lane"],
        stage,
        detail.get("arm_id", cell.arm_id if per_cell else None),
        detail.get(
            "algorithm", detail.get("policy_id", cell.policy_id if per_cell else None)
        ),
    )


def _observe(
    phases: Sequence[ProfilePhase],
    rows: Sequence[dict[str, Any]],
    terminal: dict[str, Any],
) -> tuple[dict[str, _PhaseEvents], list[dict[str, Any]], list[dict[str, Any]]]:
    states = {phase.phase_id: _PhaseEvents(phase) for phase in phases}
    order = list(states)
    by_cell = {
        phase.phase_id: {cell.cell_id: cell for cell in phase.cells} for phase in phases
    }
    stages: dict[tuple[Any, ...], dict[str, Any]] = {}
    active: list[dict[str, Any]] = []
    seen_stages: set[int] = set()
    censor_rows: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []
    last_cpu, last_wall = 0.0, 0.0
    index = -1

    def record(
        start: dict[str, Any], status: str, cpu: float, wall: float | None
    ) -> None:
        group = _stage_group(
            start, by_cell.get(start["phase"], {}).get(start["cell_id"])
        )
        summary = stages.setdefault(
            group,
            dict(
                zip(
                    ("phase", "lane", "stage", "arm_id", "policy_id"),
                    group,
                    strict=True,
                ),
                completed_count=0,
                completed_cpu_seconds=0.0,
                completed_wall_seconds=0.0,
                interrupted_count=0,
                peak_interrupted_cpu_lower_bound_seconds=None,
                warm_planning_policy_accesses=0,
            ),
        )
        if status == "stage_completed":
            summary["completed_count"] += 1
            summary["completed_cpu_seconds"] += cpu
            summary["completed_wall_seconds"] += wall
            if (
                start["stage"] == "planning_policy_access"
                and start["details"].get("cached") is True
            ):
                summary["warm_planning_policy_accesses"] += 1
        else:
            summary["interrupted_count"] += 1
            previous = summary["peak_interrupted_cpu_lower_bound_seconds"]
            summary["peak_interrupted_cpu_lower_bound_seconds"] = max(
                previous or 0.0, cpu
            )

    for row in rows:
        name = row["event"]
        if "worker_cpu_seconds" in row:
            cpu = _number(row["worker_cpu_seconds"], "worker CPU clock")
            _require(
                last_cpu <= cpu <= terminal["worker_cpu_seconds"] + _CLOCK_TICK,
                "Worker CPU clock regressed or exceeded the kernel debit",
            )
            last_cpu = cpu
        if "wall_seconds" in row:
            wall = _number(row["wall_seconds"], "worker wall clock")
            _require(
                last_wall <= wall <= terminal["elapsed_wall_seconds"],
                "Worker wall clock regressed or exceeded the supervisor boundary",
            )
            last_wall = wall
        if name == "censored":
            censor_rows.append(row)
            continue
        if name == "worker_result":
            results.append(row["result"])
            continue
        if (
            name
            in {
                "native_worker_limits_enabled",
                "worker_error",
                "worker_interrupted",
                "worker_storage_high_water",
            }
            and "phase" not in row
        ):
            continue

        phase_id = row["phase"]
        _require(row["lane"] in {"primary", "replay"}, "Unknown observation lane")
        if phase_id is None:
            _require(
                (index == -1 and row.get("stage") == "load_verified_inputs")
                or name == "worker_interrupted",
                "Unbound measurement phase",
            )
        else:
            _require(phase_id in states, "Unscheduled measurement phase")
            if index < 0 or order[index] != phase_id:
                _require(
                    index + 1 < len(order)
                    and order[index + 1] == phase_id
                    and (index < 0 or states[order[index]].finished)
                    and not active,
                    "Phase order departed from the prospective roster",
                )
                index += 1
            state = states[phase_id]
            cell_id = row["cell_id"]
            _require(
                cell_id is None or cell_id in by_cell[phase_id],
                "Journal event references a different phase's cell",
            )
            state.observe(row)

        if name == "stage_started":
            stage_id = _integer(row["stage_id"], "stage ID")
            _require(
                stage_id not in seen_stages and isinstance(row["details"], dict),
                "Duplicate or malformed measurement stage",
            )
            seen_stages.add(stage_id)
            active.append(row)
        elif name in {"stage_completed", "stage_interrupted"}:
            _require(bool(active), "Stage ended without its start")
            start = active.pop()
            _require(
                all(
                    row[key] == start[key]
                    for key in (
                        "stage_id",
                        "stage",
                        "phase",
                        "lane",
                        "cell_id",
                        "details",
                    )
                ),
                "Stage boundary changed identity or nesting",
            )
            cpu_elapsed = _number(row["elapsed_cpu_seconds"], "inclusive stage CPU")
            wall_elapsed = _number(
                row["elapsed_wall_seconds"], "inclusive stage wall clock"
            )
            _require(
                cpu_elapsed
                <= row["worker_cpu_seconds"]
                - start["worker_cpu_seconds"]
                + math.ulp(row["worker_cpu_seconds"])
                and wall_elapsed
                <= row["wall_seconds"]
                - start["wall_seconds"]
                + math.ulp(row["wall_seconds"]),
                "Inclusive stage clocks exceeded their observed boundaries",
            )
            record(start, name, cpu_elapsed, wall_elapsed)
        else:
            _require(
                name
                in {
                    "cell_started",
                    "scientific_outcome",
                    "cell_complete",
                    "phase_result",
                    "cell_replay_verified",
                    "phase_replay_verified",
                    "phase_progress",
                    "phase_interrupted_for_resume",
                    "worker_interrupted",
                },
                f"Unknown profile journal event: {name}",
            )

    # The supervisor reports only the most recent open attempt per cell.
    expected_censors = {
        (scope, row.get("stage_id"), row["cell_id"]): row
        for scope, entries in (
            ("stage", active),
            (
                "cell",
                [state.active for state in states.values() if state.active is not None],
            ),
        )
        for row in entries
    }
    for row in censor_rows:
        key = (row["scope"], row.get("stage_id"), row["cell_id"])
        start = expected_censors.pop(key, None)
        _require(
            start is not None,
            "Censor does not identify an observed open stage or attempt",
        )
        start_cpu = start["worker_cpu_seconds"]
        lower = max(0.0, terminal["worker_cpu_seconds"] - start_cpu)
        _require(
            row["worker_cpu_at_start_seconds"] == start_cpu
            and row["completion_cpu_lower_bound"] == lower
            and row.get("stage") == start.get("stage")
            and row["reason"] == (terminal["reason"] or "open event after worker exit"),
            "Censor overstates or obscures its timed lower bound",
        )
        if row["scope"] == "stage":
            record(start, "censored", lower, None)
    _require(not expected_censors, "Journal omitted an open stage or attempt censor")
    _require(len(results) <= 1, "Multiple worker exit summaries")
    if results:
        result = results[0]
        for key, attr in (("phases", "result"), ("interruptions", "interruption")):
            published = {
                phase_id: {
                    k: v
                    for k, v in marker.items()
                    if k
                    not in {
                        "event",
                        "phase",
                        "lane",
                        "cell_id",
                        "worker_cpu_seconds",
                        "wall_seconds",
                    }
                }
                for phase_id, state in states.items()
                if (marker := getattr(state, attr)) is not None
            }
            _require(
                result[key] == published, f"Worker summary differs from journal: {key}"
            )
        _require(
            result["replay_verified_phases"]
            == [
                phase_id
                for phase_id, state in states.items()
                if state.replay_marker is not None
            ],
            "Worker replay summary differs from its ordered journal",
        )
    if terminal["status"] == "completed":
        _require(
            bool(results)
            and results[0]["status"] == "complete"
            and all(state.finished for state in states.values())
            and not censor_rows,
            "Completed slot has unfinished generation, replay, or censored work",
        )
    return states, list(stages.values()), censor_rows


def _inspect_prefix(
    root: Path,
    identity: PopulationPhaseIdentity,
    cells: Sequence[PopulationCell],
    limits: PopulationPhaseLimits,
    observed: _PhaseEvents,
) -> tuple[str, int, list[dict[str, Any]]]:
    """Authenticate the durable native cursor by reading published metadata."""
    ledger_path = root / "phase_ledger.json"
    if not ledger_path.exists():
        _require(
            not observed.primary and observed.result is None,
            "Observed a native result without a durable ledger",
        )
        return ("bootstrap_incomplete" if root.exists() else "unstarted"), 0, []

    ledger = _object(_read(ledger_path))
    control = _object(_read(root / "phase_identity.json"))
    matrix = root / "matrix.jsonl.gz"
    _require(
        tuple(_iter_matrix(matrix)) == tuple(cells),
        "Censored native matrix differs from the frozen order",
    )
    pairs = _pairs(control)
    expected_pairs = []
    first = 0
    for pair_id, rows in groupby(cells, key=lambda cell: cell.pair_id):
        ids = [cell.cell_id for cell in rows]
        expected_pairs.append(
            {
                "pair_id": pair_id,
                "first_cell_index": first,
                "n_cells": len(ids),
                "cell_ids_digest": _sha256_json(ids),
            }
        )
        first += len(ids)
    semantic = hashlib.sha256()
    for cell in cells:
        record = {
            "schema_version": PHASE_MATRIX_SCHEMA,
            "cell_id": cell.cell_id,
            "cell": cell.to_dict(),
        }
        semantic.update((strict_json(record, indent=None) + "\n").encode())
    _require(
        [pair.to_dict() for pair in pairs] == expected_pairs
        and control
        == _identity_payload(
            identity,
            limits=limits,
            matrix_sha256=sha256_file(matrix),
            cell_bank_digest=semantic.hexdigest(),
            n_cells=len(cells),
            pairs=pairs,
        ),
        "Censored native matrix identity changed",
    )
    _validate_ledger(ledger, control)
    checkpoints = ledger["remaining_checkpoints"]
    for index, checkpoint in enumerate(checkpoints):
        _require(
            checkpoint["path"] == f"remaining/checkpoint-{index:04d}.jsonl.gz"
            and _remaining_checkpoint_record(
                root,
                root / checkpoint["path"],
                ledger=dict(ledger, next_cell_index=checkpoint["next_cell_index"]),
            )
            == checkpoint,
            "Native remaining checkpoint differs from the exact frozen suffix",
        )

    cursor = ledger["next_cell_index"]
    observed_cursor = len(observed.primary)
    _require(
        observed_cursor <= cursor <= observed_cursor + 1,
        "Censored native cursor differs from the journal and its atomic-write window",
    )
    for record, pair in zip(ledger["completed_pairs"], pairs):
        target = root / "pairs" / f"{pair.pair_id}.zip"
        _require(
            record["pair_id"] == pair.pair_id
            and record["path"] == f"pairs/{pair.pair_id}.zip"
            and record["n_cells"] == pair.n_cells
            and pair.first_cell_index + pair.n_cells <= cursor
            and record["byte_count"] == target.stat().st_size
            and record["sha256"]
            == sha256_file(target, max_bytes=limits.max_pair_bytes),
            "A finalized pair in the censored native prefix changed",
        )
    _require(
        len(ledger["completed_pairs"]) <= len(pairs),
        "Censored native prefix has additional finalized pairs",
    )
    if observed.result:
        _require(
            observed.result["status"] == "incomplete_execution"
            and observed.result["progress"]["n_verified"] == cursor
            and observed.result["remaining_inventory"] in checkpoints,
            "Worker stop result disagrees with the native incomplete cursor",
        )
    return "unsealed_native_cursor_verified", cursor, checkpoints


def _phase_archive(
    path: Path,
    roster: ProfileRoster,
    observed: _PhaseEvents,
    launch: dict[str, Any],
    limits: PopulationPhaseLimits,
    members: Mapping[str, str],
) -> dict[str, Any]:
    phase = observed.phase
    cells = phase.cells
    identity = profile_phase_identity(
        roster,
        phase,
        source_revision=launch["source_revision"],
        environment_digest=launch["environment_digest"],
    )
    manifest_path = path / "phase_manifest.json"
    manifest_sha = members.get(f"{phase.phase_id}/phase_manifest.json")
    verified_outcomes = 0
    witnesses: list[str] = []
    scientific_digest = None

    if manifest_sha is None:
        _require(
            observed.replay == 0 and observed.replay_marker is None,
            "Fresh replay was reported without a sealed native archive",
        )
        state, cursor, checkpoints = _inspect_prefix(
            path, identity, cells, limits, observed
        )
    else:
        native = _object(_read(manifest_path))
        checkpoints = native["remaining_checkpoints"]
        _require(
            len(observed.primary) == len(cells)
            and (
                observed.result is None
                or (
                    observed.result["status"] == "complete"
                    and observed.result["manifest_sha256"] == manifest_sha
                    and observed.result["progress"]["n_verified"] == len(cells)
                    and observed.result["progress"]["n_attempts"]
                    == native["n_attempts"]
                )
            ),
            "Sealed native archive differs from its ordered primary observations",
        )
        validator = PopulationEvaluator(
            roster.geometry,
            roster.tasks,
            config_digest=roster.design_digest,
            planning_enabled=False,
        )
        witnessed_policies: set[tuple[str, str]] = set()

        def validate(
            cell: PopulationCell, outcome: Mapping[str, Any], blobs: Mapping[str, bytes]
        ) -> None:
            # The native reader hashes every encoded blob. Decode one prospective
            # witness per policy here, in addition to the slot's full validation
            # and its separately timed exact replay where frozen.
            policy = (cell.column_id, cell.policy_id)
            if policy not in witnessed_policies:
                validator.validate(cell, outcome, blobs)
                witnessed_policies.add(policy)
                witnesses.append(cell.cell_id)

        stream = iter_population_phase_outcomes(
            path, identity=identity, cells=cells, limits=limits, validate=validate
        )
        for expected, (cell, outcome, _) in zip(observed.primary, stream, strict=True):
            _require(
                _archive_outcome(outcome, cell) == expected,
                f"Native outcome disagrees with journal: {cell.cell_id}",
            )
            verified_outcomes += 1
        _require(
            verified_outcomes == len(cells)
            and native["n_attempts"] == observed.attempts,
            "Native archive counts differ from observed attempts",
        )
        state, cursor = "sealed_native_payloads_verified", len(cells)
        scientific_digest = native["scientific_digest"]
        if observed.replay_marker is not None:
            _require(
                observed.replay_marker["manifest_sha256"] == manifest_sha,
                "Replay was not bound to this exact archive",
            )

    interruption = observed.interruption
    if interruption is not None:
        checkpoint = interruption["remaining_inventory"]
        _require(
            checkpoint in checkpoints
            and checkpoint["reason"] == "controlled_shutdown"
            and checkpoint["next_cell_index"] == phase.interrupt_after
            and checkpoint["n_remaining"] == len(cells) - phase.interrupt_after,
            "Deliberate restart differs from its retained native checkpoint",
        )
        if manifest_sha is not None:
            _require(
                observed.restart_started and checkpoints == [checkpoint],
                "Sealed restart did not preserve the single frozen interruption",
            )
    elif manifest_sha is not None:
        _require(
            phase.interrupt_after is None and not checkpoints,
            "Native archive lacks its frozen restart evidence",
        )

    columns = tuple(
        column
        for column in ALL_COLUMNS
        if any(cell.column_id == column for cell in cells)
    )
    work = Counter(
        resource_work(
            column=cell.column_id,
            policy=cell.policy_id,
            cohort=cell.cohort,
            level=cell.level,
            execution_digest=launch["environment_digest"],
            phase_columns=columns,
        )
        for cell in cells[:verified_outcomes]
    )
    return {
        "phase_id": phase.phase_id,
        "pair_ids": list(dict.fromkeys(cell.pair_id for cell in cells)),
        "levels": [
            level.to_dict() for level in dict.fromkeys(cell.level for cell in cells)
        ],
        "phase_columns": list(columns),
        "cells_by_column": dict(Counter(cell.column_id for cell in cells)),
        "archive_state": state,
        "manifest_sha256": manifest_sha,
        "scientific_payload_digest": scientific_digest,
        "expected_primary_cells": len(cells),
        "ordered_cell_ids_sha256": ordered_cell_ids_sha256(cells),
        "observed_primary_attempts": observed.attempts,
        "observed_primary_cells": len(observed.primary),
        "durable_native_cursor": cursor,
        "native_payloads_verified_by_readback": verified_outcomes,
        "decoded_policy_witness_cell_ids": witnesses,
        "remaining_primary_cells": len(cells) - cursor,
        "remaining_primary_ids_sha256": ordered_cell_ids_sha256(cells[cursor:]),
        "expected_replay_cells": len(cells) if phase.replay else 0,
        "observed_exact_replay_cells": observed.replay,
        "full_replay_verified": observed.replay_marker is not None,
        "remaining_replay_ids_sha256": ordered_cell_ids_sha256(cells[observed.replay :])
        if phase.replay
        else None,
        "observed_scientific_statuses": {
            column: dict(
                Counter(
                    item["scientific_status"]
                    for cell, item in zip(cells, observed.primary)
                    if cell.column_id == column
                )
            )
            for column in columns
        },
        "deliberate_restart": {
            "checkpoint": interruption["remaining_inventory"],
            "remaining_ids_sha256": interruption["remaining_ids_sha256"],
            "resume_started": observed.restart_started,
            "resumed_suffix_completed": observed.restart_started
            and cursor == len(cells),
            "fresh_exact_payload_replay_completed": observed.replay_marker is not None,
        }
        if interruption is not None
        else None,
        "measured_work": [
            {"work": key.to_dict(), "verified_primary_cells": count}
            for key, count in work.items()
        ],
    }


def inspect_profile_slot(
    repo: Path, root: Path, *, check_git: bool = True
) -> dict[str, Any]:
    """Inspect an exact settled slot and its frozen diagnostic coverage."""
    repo = repo.resolve(strict=True)
    root = root.absolute()
    _require(
        root.is_dir() and root.resolve() == root, "Profile slot is missing or aliased"
    )
    roster = load_profile_roster(repo)
    raw = _read(root / "launch.json")
    launch = _object(raw)
    budget = _inspect_launch(repo, root, roster, launch, check_git=check_git)
    phases = roster.slots[launch["slot"]]
    children = {item.name for item in root.iterdir()}
    _require(
        _CONTROL <= children <= _CONTROL | {phase.phase_id for phase in phases}
        and all((root / name).is_dir() for name in children - _CONTROL),
        "Unexpected slot files or phase directories",
    )
    retained, members = _root_inventory(root)
    journal, journal_sha = _journal(root / "supervisor.jsonl", budget)
    _require(
        journal_sha == members["supervisor.jsonl"], "Journal changed while observed"
    )
    settlement = _object(_read(root / "settlement.json"))
    terminal = journal[-1]
    _check_settlement(
        launch,
        settlement,
        journal[0],
        terminal,
        budget,
        retained,
        roster.manifest["caps"],
    )
    states, stages, censors = _observe(phases, journal[1:-1], terminal)
    limits = profile_phase_limits(budget)
    artifacts = [
        _phase_archive(
            root / phase.phase_id,
            roster,
            states[phase.phase_id],
            launch,
            limits,
            members,
        )
        for phase in phases
    ]
    return {
        "schema_version": "v4.8.bounded_profile_slot_readback.v1",
        "slot": launch["slot"],
        "source_revision": launch["source_revision"],
        "checkout_revision": launch["checkout_revision"],
        "environment_digest": launch["environment_digest"],
        "manifest_sha256": launch["manifest_sha256"],
        "launch_sha256": hashlib.sha256(raw).hexdigest(),
        "supervisor_journal_sha256": journal_sha,
        "retained_files_digest": population_digest(members),
        "retained_file_count": len(members),
        "settlement": settlement,
        "phases": artifacts,
        "inclusive_stage_clocks": stages,
        "censored_events": censors,
        "new_scientific_cells": 0,
    }


def reconcile_workload_applicability(
    workload: Mapping[str, Any],
    readbacks: Mapping[str, Mapping[str, Any]],
    *,
    execution_digest: str,
) -> list[dict[str, Any]]:
    """Match recorded native observations to frozen workload identities."""
    numerical_matches: dict[str, list[dict[str, Any]]] = {}
    for slot, readback in readbacks.items():
        _require(
            readback["environment_digest"] == execution_digest,
            "Readback uses a different execution identity",
        )
        for phase in readback["phases"]:
            for measured in phase["measured_work"]:
                work = measured["work"]
                controls = {
                    name: value for name, value in work.items() if name != "cohort"
                }
                numerical_matches.setdefault(population_digest(controls), []).append(
                    {
                        "slot": slot,
                        "diagnostic_phase_id": phase["phase_id"],
                        "diagnostic_cohort": work["cohort"],
                        "pair_ids": phase["pair_ids"],
                        "verified_primary_cells": measured["verified_primary_cells"],
                        "full_replay_verified": phase["full_replay_verified"],
                        "deliberate_restart_verified": bool(
                            (phase["deliberate_restart"] or {}).get(
                                "fresh_exact_payload_replay_completed"
                            )
                        ),
                    }
                )

    policy_count = Counter(column for column, _ in REQUIRED_POLICY_CELLS)
    coverage = []
    for phase_id, phase in workload["phases"].items():
        level = PopulationLevel(**phase["level"])
        counts = phase["attempts_by_column"]
        columns = tuple(column for column in ALL_COLUMNS if counts.get(column, 0))
        for column, policy in REQUIRED_POLICY_CELLS:
            if column not in columns:
                continue
            denominator, remainder = divmod(counts[column], policy_count[column])
            _require(remainder == 0, "Frozen policy denominators do not reconcile")
            work = resource_work(
                column=column,
                policy=policy,
                cohort=phase["cohort"],
                level=level,
                execution_digest=execution_digest,
                phase_columns=columns,
            ).to_dict()
            # Match the serialized qualification report's JSON array representation.
            work["phase_columns"] = list(columns)
            controls = {name: value for name, value in work.items() if name != "cohort"}
            matches = numerical_matches.get(population_digest(controls), [])
            same_cohort = any(
                item["diagnostic_cohort"] == work["cohort"] for item in matches
            )
            if same_cohort:
                disposition = "same_work_key_observed_diagnostic_subset"
            elif matches:
                disposition = "numerics_and_layout_observed_cohort_transfer_unqualified"
            else:
                disposition = "no_verified_numerical_layout_match"
            coverage.append(
                {
                    "phase_id": phase_id,
                    "work": work,
                    "planned_attempts": denominator,
                    "observations": matches,
                    "applicability": disposition,
                    "qualified_completion_bound": None,
                }
            )
    _require(
        sum(row["planned_attempts"] for row in coverage)
        == workload["total_planned_remaining_attempts"],
        "Workload coverage does not include every frozen attempt",
    )
    return coverage


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "root", type=Path, help="exact registered slot result directory"
    )
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    print(strict_json(inspect_profile_slot(args.repo, args.root)))


if __name__ == "__main__":
    main()
