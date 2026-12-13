"""Read only the settled Phase C mixed-pair diagnostic and native inventory."""

from __future__ import annotations

import argparse
import hashlib
import math
from collections import Counter
from collections.abc import Sequence
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import read_json_text, strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.paired_population_matrix import PopulationCell
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationPhaseLimits,
    _iter_matrix,
    _remaining_checkpoint_record,
    _validate_ledger,
    iter_remaining_population_cell_ids,
    verify_population_phase_inventory,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_b_worker import PhaseBInputs
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
    mixed_phase_identity,
    mixed_phase_limits,
)

_PACKET = Path(__file__).resolve().parents[1]
_PLAN = _PACKET / "phase_c_mixed_manifest.json"

# Use the companion verifier by exact path without changing module search order.
_spec = spec_from_file_location("_phase_b_readback", _PACKET / "verify_diagnostic.py")
if _spec is None or _spec.loader is None:
    raise ImportError("Phase B readback helper is unavailable")
_phase_b = module_from_spec(_spec)
_spec.loader.exec_module(_phase_b)
_check_storage = _phase_b._check_storage
_nonnegative = _phase_b._nonnegative
_require = _phase_b._require
_stage_summary = _phase_b._stage_summary

_ROOT = "results/v4_review/v4_7_fine_mixed_qualification"
_STATUSES = {"completed", "censored", "failed", "limit_breach"}
_CAP_KEYS = {
    "aggregate_cpu_seconds": "aggregate_diagnostic_cpu_seconds",
    "supervisor_cpu_seconds": "supervisor_hard_cpu_seconds",
    "worker_cpu_seconds": "worker_hard_cpu_seconds",
    "termination_margin_seconds": "cpu_termination_margin_seconds",
    "retained_bytes": "additional_retained_bytes",
    "temporary_bytes": "additional_temporary_bytes",
    "combined_bytes": "peak_additional_retained_plus_temporary_bytes",
    "peak_rss_bytes": "aggregate_process_tree_peak_rss_bytes",
    "parent_retained_bytes": "parent_retained_bytes",
}


def _object(raw: bytes) -> dict[str, Any]:
    value = read_json_text(raw.decode())
    if not isinstance(value, dict):
        raise ValueError("Expected a diagnostic JSON object")
    return value


def _read(path: Path, ceiling: int = 4 * 1024**2) -> bytes:
    _require(path.is_file() and not path.is_symlink(), f"Invalid file: {path}")
    with path.open("rb") as stream:
        raw = stream.read(ceiling + 1)
    _require(len(raw) <= ceiling, f"Oversized file: {path}")
    return raw


def _ids_hash(ids: Sequence[str]) -> str:
    return hashlib.sha256("".join(f"{item}\n" for item in ids).encode()).hexdigest()


def _observations(
    rows: Sequence[dict[str, Any]],
    cells: Sequence[PopulationCell],
    terminal: dict[str, Any],
    *,
    primary_start_index: int = 0,
) -> dict[str, Any]:
    ids = [cell.cell_id for cell in cells]
    _require(0 <= primary_start_index <= len(ids), "Invalid inherited cursor")
    primary_ids = ids[primary_start_index:]
    primary: list[str] = []
    replay: list[str] = []
    active_cell: str | None = None
    starts: dict[int, dict[str, Any]] = {}
    finished: list[dict[str, Any]] = []
    censored: list[dict[str, Any]] = []
    outcomes: dict[str, str] = {}
    result: dict[str, Any] | None = None
    seen: set[int] = set()
    replay_verified = False
    last_stage_cpu = 0.0
    attempts = 0

    for row in rows:
        name = row["event"]
        phase = row.get("phase")
        lane = row.get("lane")
        cell_id = row.get("cell_id")
        if name in ("stage_started", "stage_completed", "stage_interrupted"):
            key = row["stage_id"]
            cpu = _nonnegative(row["worker_cpu_seconds"], "stage CPU clock")
            _require(cpu >= last_stage_cpu, "Stage CPU clock regressed")
            last_stage_cpu = cpu
            _require(
                lane in {"primary", "replay"}
                and (
                    phase == "mixed"
                    or phase is None
                    and row["stage"]
                    in {"load_verified_inputs", "import_verified_mixed_prefix"}
                ),
                "Unexpected measurement phase or lane",
            )
            if name == "stage_started":
                _require(key not in seen, "Duplicate stage start")
                seen.add(key)
                starts[key] = row
                if lane == "replay":
                    _require(
                        result is not None and result["status"] == "complete",
                        "Replay began before the native mixed archive was sealed",
                    )
                continue
            start = starts.pop(key, None)
            if start is None:
                raise ValueError("Stage ended without a start")
            _require(
                all(start[field] == row[field] for field in ("stage", "phase", "lane")),
                "Stage identity changed",
            )
            elapsed = _nonnegative(row["elapsed_cpu_seconds"], "stage elapsed CPU")
            _require(
                elapsed <= cpu - start["worker_cpu_seconds"] + math.ulp(cpu),
                "Stage elapsed CPU exceeds its boundary",
            )
            stage = dict(start)
            if name == "stage_completed":
                stage.update(
                    status="completed",
                    elapsed_cpu_seconds=elapsed,
                    elapsed_wall_seconds=row["elapsed_wall_seconds"],
                )
            else:
                stage.update(
                    status="interrupted",
                    completion_cpu_lower_bound_seconds=elapsed,
                )
            finished.append(stage)
        elif name == "cell_started":
            i = len(primary)
            _require(
                result is None
                and phase == "mixed"
                and lane == "primary"
                and i < len(primary_ids)
                and cell_id == primary_ids[i]
                and active_cell in (None, cell_id),
                "Primary start departed from the frozen mixed order",
            )
            active_cell = cell_id
            attempts += 1
        elif name == "scientific_outcome" and lane == "primary":
            i = len(primary)
            _require(
                cell_id == active_cell
                and active_cell is not None
                and row["column_id"] == cells[primary_start_index + i].column_id
                and row["policy_id"] == cells[primary_start_index + i].policy_id,
                "Primary outcome lacks a matching active cell",
            )
            if active_cell is not None:
                outcomes[active_cell] = row["scientific_status"]
        elif name == "cell_complete":
            i = len(primary)
            _require(
                lane == "primary"
                and phase == "mixed"
                and i < len(primary_ids)
                and cell_id == primary_ids[i] == active_cell
                and cell_id in outcomes,
                "Primary completion lacks a matching outcome",
            )
            primary.append(primary_ids[i])
            active_cell = None
        elif name == "phase_result":
            _require(result is None and phase == "mixed", "Duplicate mixed result")
            if row["status"] == "complete":
                _require(
                    primary == primary_ids, "Sealed result lacks primary observations"
                )
            result = row
        elif name == "cell_replay_verified":
            i = len(replay)
            _require(
                result is not None
                and result["status"] == "complete"
                and phase == "mixed"
                and lane == "replay"
                and i < len(ids)
                and cell_id == ids[i],
                "Independent replay departed from the sealed native matrix",
            )
            replay.append(ids[i])
        elif name == "phase_replay_verified":
            _require(
                not replay_verified and phase == "mixed" and replay == ids,
                "Mixed replay reported completion without its exact full roster",
            )
            replay_verified = True
        elif name == "censored":
            censored.append(row)
    elapsed_worker = _nonnegative(terminal["worker_cpu_seconds"], "worker CPU total")
    for start in starts.values():
        finished.append(
            {
                **start,
                "status": "censored",
                "completion_cpu_lower_bound_seconds": max(
                    0.0, elapsed_worker - start["worker_cpu_seconds"]
                ),
            }
        )
    stage_summary, warm = _stage_summary(finished)
    if terminal["status"] == "completed":
        _require(replay_verified and not starts, "Completed run lacks full replay")
    return {
        "primary_verified_observations": len(primary),
        "primary_attempt_starts": attempts,
        "active_cell_at_stop": active_cell,
        "verified_replay_observations": len(replay),
        "full_replay_observed": replay_verified,
        "primary_scientific_outcomes": dict(Counter(outcomes[key] for key in primary)),
        "phase_result": result,
        "censored_events": censored,
        "stage_summary": stage_summary,
        "measured_warm_planning_accesses": len(warm),
    }


def _inspect_archive(
    phase_root: Path,
    launch: dict[str, Any],
    observed: dict[str, Any],
    budget: PhaseBBudget,
    inputs: PhaseBInputs,
    *,
    phase_limits: PopulationPhaseLimits | None = None,
) -> dict[str, Any]:
    cells = inputs.cells
    ids = [cell.cell_id for cell in cells]
    identity = mixed_phase_identity(
        inputs,
        source_revision=launch["source_revision"],
        environment_digest=launch["execution_digest"],
    )
    if phase_limits is None:
        phase_limits = mixed_phase_limits(budget)
    manifest_file = phase_root / "phase_manifest.json"
    if manifest_file.is_file():
        manifest = verify_population_phase_inventory(
            phase_root, identity=identity, cells=cells, limits=phase_limits
        )
        manifest_sha = sha256_file(manifest_file)
        result = observed["phase_result"]
        if result is not None:
            _require(
                result["status"] == "complete"
                and result["manifest_sha256"] == manifest_sha,
                "Native archive differs from the recorded phase result",
            )
        _require(
            observed["primary_verified_observations"] == len(ids),
            "Native archive was sealed without a full observed primary roster",
        )
        return {
            "archive_state": "sealed_native_inventory_verified",
            "manifest_sha256": manifest_sha,
            "verified_cursor": len(ids),
            "remaining_cells": 0,
            "full_replay_verified": observed["full_replay_observed"],
            "pair_archives": manifest["completed_pairs"],
        }
    _require(
        not observed["full_replay_observed"]
        and not observed["verified_replay_observations"],
        "Replay was recorded without a sealed native archive",
    )
    ledger_path = phase_root / "phase_ledger.json"
    if not ledger_path.is_file():
        _require(
            observed["primary_verified_observations"] == 0,
            "Missing native ledger for observed completed cells",
        )
        return {
            "archive_state": "bootstrap_incomplete"
            if phase_root.exists()
            else "unstarted",
            "verified_cursor": 0,
            "remaining_cells": len(ids),
            "remaining_ids_sha256": _ids_hash(ids),
            "full_replay_verified": False,
        }

    phase_identity = _object(_read(phase_root / "phase_identity.json"))
    ledger = _object(_read(ledger_path))
    _require(
        phase_identity["identity"] == identity.to_dict()
        and phase_identity["identity_digest"] == identity.digest
        and phase_identity["limits"] == phase_limits.to_dict()
        and phase_identity["limits_digest"] == phase_limits.digest
        and phase_identity["n_cells"] == len(ids),
        "Incomplete native matrix identity changed",
    )
    _validate_ledger(ledger, phase_identity)
    _require(
        tuple(_iter_matrix(phase_root / "matrix.jsonl.gz")) == cells,
        "Incomplete native matrix differs from the frozen mixed cells",
    )
    cursor = ledger["next_cell_index"]
    remaining = list(iter_remaining_population_cell_ids(phase_root))
    observed_count = observed["primary_verified_observations"]
    # The kernel can stop the worker between atomic ledger publication and
    # the immediately following cell_complete journal event.
    _require(
        remaining == ids[cursor:] and observed_count <= cursor <= observed_count + 1,
        "Incomplete cursor, remaining cells, and primary observations disagree",
    )
    for checkpoint in ledger["remaining_checkpoints"]:
        checkpoint_ledger = dict(ledger, next_cell_index=checkpoint["next_cell_index"])
        _require(
            _remaining_checkpoint_record(
                phase_root, phase_root / checkpoint["path"], ledger=checkpoint_ledger
            )
            == checkpoint,
            "Remaining checkpoint differs from the frozen matrix suffix",
        )
    return {
        "archive_state": "unsealed_native_cursor_verified",
        "matrix_sha256": phase_identity["matrix_sha256"],
        "verified_cursor": cursor,
        "remaining_cells": len(remaining),
        "remaining_ids_sha256": _ids_hash(remaining),
        "remaining_checkpoints": ledger["remaining_checkpoints"],
        "full_replay_verified": False,
        "scope": "Native matrix, durable cursor and checkpoint verification only.",
    }


def inspect_mixed(root: Path, repo: Path = CANONICAL_REPO_ROOT) -> dict[str, Any]:
    _require(root.is_dir() and not root.is_symlink(), "Invalid diagnostic root")
    launch_data = _read(root / "launch.json")
    launch = _object(launch_data)
    plan_data = _read(_PLAN)
    plan = _object(plan_data)
    inputs = load_mixed_inputs(repo)
    ids = [cell.cell_id for cell in inputs.cells]
    execution = launch["execution_identity"]
    _require(
        launch["schema_version"] == "v4.8.phase_c_mixed_launch.v1"
        and launch["registered_root"] == _ROOT
        and launch["scope"] == plan["scope"]
        and launch["manifest_sha256"] == hashlib.sha256(plan_data).hexdigest()
        and launch["pair_id"] == inputs.cells[0].pair_id
        and launch["expected_cells"] == len(ids)
        and launch["ordered_cell_ids_sha256"] == _ids_hash(ids)
        and inputs.design_digest
        == launch["design_digest"]
        == execution["design_digest"]
        and launch["source_revision"] == execution["source_revision"]
        and population_digest(execution) == launch["execution_digest"]
        and not execution_identity_issues(execution, workers=1),
        "Launch identity differs from the frozen mixed experiment",
    )
    limits = launch["effective_limits"]
    budget = PhaseBBudget(**limits)
    _require(
        all(
            limits[effective] <= plan["caps"][configured]
            for effective, configured in _CAP_KEYS.items()
        ),
        "Effective limits exceed the prospective mixed allocation",
    )
    journal = _read(root / "supervisor.jsonl", 64 * 1024**2)
    _require(journal.endswith(b"\n"), "Supervisor journal is truncated")
    rows = [_object(line) for line in journal.splitlines()]
    _require(
        len(rows) >= 2
        and rows[0]["event"] == "profile_started"
        and rows[0]["limits"] == limits
        and rows[-1]["event"] == "profile_settled",
        "Supervisor journal boundaries or configured limits differ",
    )
    terminal = rows[-1]
    settlement = _object(_read(root / "settlement.json"))
    prior = launch["reconciled_prior_ledger"]
    charge = _nonnegative(settlement["cpu_seconds_charged"], "settled CPU debit")
    _require(
        settlement["schema_version"] == "v4.8.phase_c_mixed_settlement.v1"
        and settlement["source_revision"] == launch["source_revision"]
        and settlement["worker_supervisor_settlement"] == terminal
        and settlement["diagnostic_state"] == terminal["status"]
        and terminal["status"] in _STATUSES
        and charge >= terminal["total_cpu_seconds"]
        and terminal["terminal_cpu_upper_bound_seconds"] <= budget.aggregate_cpu_seconds
        and (
            charge <= budget.aggregate_cpu_seconds
            or terminal["status"] == "limit_breach"
        )
        and settlement["remaining_campaign_cpu_seconds"]
        == prior["remaining_cpu_seconds"] - charge
        and settlement["population_calibration_status"] == "incomplete"
        and settlement["continuation_projection_status"] == "insufficient_profile",
        "Settlement does not reconcile the authoritative measured CPU debit",
    )
    _check_storage(root, settlement, terminal, limits)
    _require(
        settlement["remaining_campaign_artifact_bytes"]
        == prior["remaining_artifact_bytes"] - settlement["diagnostic_retained_bytes"],
        "Settlement does not reconcile the measured artifact debit",
    )
    observed = _observations(rows[1:-1], inputs.cells, terminal)
    archive = _inspect_archive(root / "mixed", launch, observed, budget, inputs)
    complete = archive["full_replay_verified"] and terminal["status"] == "completed"
    _require(
        settlement["mixed_pair_qualification"]
        == ("complete" if complete else "incomplete"),
        "Settlement qualifies mixed work without full sealed independent replay",
    )
    return {
        "schema_version": "v4.8.phase_c_mixed_readback.v1",
        "source_revision": launch["source_revision"],
        "launch_sha256": hashlib.sha256(launch_data).hexdigest(),
        "supervisor_journal_sha256": hashlib.sha256(journal).hexdigest(),
        "ordered_cell_ids_sha256": _ids_hash(ids),
        "settlement": settlement,
        "observations": observed,
        "native_archive": archive,
        "new_scientific_calibration_cells": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path)
    args = parser.parse_args()
    print(strict_json(inspect_mixed(args.run_root)))


if __name__ == "__main__":
    main()
