"""Independently verify the task-boundary retry of the mixed-pair diagnostic."""

from __future__ import annotations

import argparse
import hashlib
from dataclasses import replace
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.experiments.v4.population_phase_artifact import (
    PopulationPhaseLimits,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_c_resume import (
    _RETRY_SOURCE_CHANGES,
    _assert_retry_source_equivalence,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
    mixed_phase_identity,
    mixed_phase_limits,
)

_PACKET = Path(__file__).resolve().parents[1]
_PLAN = _PACKET / "phase_c_mixed_retry_manifest.json"
_MISSION = _PACKET / "phase_c_mixed_retry_mission.json"
_PARENT_PROOFS = _PACKET / "verification/phase_c_mixed_resume"
_ROOT = "results/v4_review/v4_7_fine_mixed_qualification_retry"
_PARENT_ROOT = "results/v4_review/v4_7_fine_mixed_qualification_resume"
_LAUNCH_SCHEMA = "v4.8.phase_c_mixed_resume_launch.v2"
_SETTLEMENT_SCHEMA = "v4.8.phase_c_mixed_resume_settlement.v2"

_spec = spec_from_file_location(
    "_mixed_resume_readback", _PACKET / "verification/phase_c_mixed_resume_readback.py"
)
if _spec is None or _spec.loader is None:
    raise ImportError("Mixed diagnostic continuation readback is unavailable")
_resume = module_from_spec(_spec)
_spec.loader.exec_module(_resume)
_mixed = _resume._mixed
_read = _resume._read
_read_object = _resume._read_object
_object = _resume._object
_require = _resume._require
_ids_hash = _resume._ids_hash


def _verify_predecessor(
    repo: Path, parent: dict[str, Any]
) -> tuple[dict[str, Any], ...]:
    proofs = {
        "readback": ("readback.json", "readback_sha256"),
        "custody": ("git_custody.json", "custody_sha256"),
        "accounting": ("ledger.json", "accounting_sha256"),
        "tasks": ("task_custody.json", "task_custody_sha256"),
    }
    records = {}
    for label, (name, digest_key) in proofs.items():
        raw = _read(_PARENT_PROOFS / name)
        _require(
            hashlib.sha256(raw).hexdigest() == parent[digest_key],
            f"Retry predecessor receipt changed: {name}",
        )
        records[label] = _object(raw)

    prior_root = repo / _PARENT_ROOT
    custody = records["custody"]
    prior = records["readback"]
    _require(
        parent["registered_root"] == _PARENT_ROOT
        and custody["root"] == _PARENT_ROOT
        and custody["status"] == "exact_readback",
        "Retry predecessor root or custody identity changed",
    )
    # The immediate archive was written by the continuation orchestrator.
    _resume._verify_parent_custody(
        repo,
        prior_root,
        dict(
            parent, historical_source_revision=parent["orchestration_source_revision"]
        ),
        custody,
    )
    reproduced = _resume.inspect_mixed_resume(prior_root, repo=repo)
    _require(
        hashlib.sha256((strict_json(reproduced) + "\n").encode()).hexdigest()
        == parent["readback_sha256"]
        and reproduced == prior,
        "Predecessor no longer reproduces its independent continuation readback",
    )

    launch = _read_object(prior_root / "launch.json")
    control = _read_object(prior_root / "mixed/phase_identity.json")
    ledger = _read_object(prior_root / "mixed/phase_ledger.json")
    archive = prior["native_archive"]
    settlement = prior["settlement"]
    observations = prior["observations"]
    tasks = records["tasks"]
    _require(
        launch["source_revision"]
        == prior["source_revision"]
        == parent["orchestration_source_revision"]
        and launch["historical_source_revision"] == parent["historical_source_revision"]
        and launch["historical_execution_digest"]
        == parent["historical_execution_digest"]
        and not (prior_root / "mixed/phase_manifest.json").exists()
        and archive["archive_state"] == "unsealed_native_cursor_verified"
        and archive["verified_cursor"] == parent["cursor"]
        and archive["remaining_cells"] == parent["remaining_cells"]
        and not archive["full_replay_verified"]
        and observations["active_cell_at_stop"] is None
        and observations["verified_replay_observations"] == 0
        and prior["inherited_interruption_recovery_verified"] is True
        and control["identity_digest"]
        == ledger["identity_digest"]
        == parent["native_phase_identity_digest"]
        and ledger["package_status"] == "incomplete"
        and ledger["next_cell_index"]
        == ledger["n_verified"]
        == tasks["verified_result_records"]
        == parent["cursor"]
        and ledger["current_attempts"] == 0
        and ledger["n_attempts"]
        == tasks["verified_attempt_records"]
        == parent["cursor"] + 1
        and ledger["completed_pairs"] == []
        and archive["remaining_ids_sha256"]
        == tasks["remaining_ids_sha256"]
        == parent["remaining_ids_sha256"]
        and tasks["first_remaining_cell_id"] == parent["first_remaining_cell_id"]
        and settlement["diagnostic_state"] == "censored"
        and settlement["worker_supervisor_settlement"]["reason"]
        == "unavailable archive watchdog sampling"
        and settlement["cpu_cap_satisfied"] is True
        and settlement["diagnostic_retained_bytes"] == parent["retained_bytes"],
        "Retry predecessor does not identify the settled task boundary",
    )
    return prior, custody, records["accounting"], launch, control, ledger


def _closeout_charge(accounting: dict[str, Any]) -> int:
    charges = accounting["closeout_charges"]
    _require(
        all(
            type(item["charged_cpu_seconds"]) is int
            and item["charged_cpu_seconds"]
            >= _mixed._nonnegative(
                item["measured_cpu_seconds"], "measured closeout CPU"
            )
            for item in charges
        ),
        "Predecessor closeout debit is below its measured CPU",
    )
    return sum(item["charged_cpu_seconds"] for item in charges)


def _check_accounting(
    parent: dict[str, Any],
    accounting: dict[str, Any],
    prior_settlement: dict[str, Any],
    prior_ledger: dict[str, Any],
    current_ledger: dict[str, Any],
    caps: dict[str, Any],
) -> None:
    paid = prior_settlement["cpu_seconds_charged"]
    closeout = _closeout_charge(accounting)
    replay_reserve = prior_ledger["reserved_independent_replay_cpu_seconds"]
    closeout_reserve = prior_ledger["reserved_closeout_cpu_seconds"] - closeout
    remaining = Decimal(str(prior_ledger["remaining_cpu_seconds"])) - paid - closeout
    remaining_bytes = (
        prior_ledger["remaining_artifact_bytes"] - parent["retained_bytes"]
    )
    _require(
        closeout_reserve >= 0
        and accounting["status"] == "settled_mixed_diagnostic"
        and accounting["generating_source_revision"]
        == parent["orchestration_source_revision"]
        and accounting["evidence_revision"] == parent["evidence_revision"]
        and accounting["diagnostic_cpu_seconds_charged"] == paid
        and accounting["retained_diagnostic_bytes"] == parent["retained_bytes"]
        and current_ledger["remaining_artifact_bytes"] == remaining_bytes
        and Decimal(str(current_ledger["remaining_cpu_seconds"])) == remaining
        and Decimal(str(prior_settlement["remaining_campaign_cpu_seconds"]))
        == remaining + closeout
        and prior_settlement["remaining_campaign_artifact_bytes"] == remaining_bytes
        and Decimal(str(accounting["remaining_campaign_cpu_seconds"])) == remaining
        and accounting["remaining_campaign_artifact_bytes"] == remaining_bytes
        and accounting["reserved_independent_replay_cpu_seconds"]
        == current_ledger["reserved_independent_replay_cpu_seconds"]
        == caps["reserved_independent_replay_cpu_seconds"]
        == replay_reserve
        and accounting["reserved_closeout_cpu_seconds"]
        == current_ledger["reserved_closeout_cpu_seconds"]
        == caps["reserved_closeout_cpu_seconds"]
        == closeout_reserve
        and Decimal(str(accounting["remaining_cpu_seconds_after_reserves"]))
        == remaining - replay_reserve - closeout_reserve
        and Decimal(str(current_ledger["total_charged_cpu_seconds"]))
        == Decimal(str(prior_ledger["total_charged_cpu_seconds"])) + paid + closeout
        and current_ledger["total_retained_bytes"]
        == prior_ledger["total_retained_bytes"] + parent["retained_bytes"],
        "Retry predecessor CPU or archive debits do not reconcile",
    )


def _check_launch(
    repo: Path,
    launch: dict[str, Any],
    plan: dict[str, Any],
    plan_hash: str,
    prior_launch: dict[str, Any],
    inherited_control: dict[str, Any],
) -> PhaseBBudget:
    parent = plan["predecessor"]
    historical = launch["historical_execution_identity"]
    current = launch["execution_identity"]
    production = launch["production_identity"]
    comparison = launch["scientific_source_comparison"]
    _require(
        launch["schema_version"] == _LAUNCH_SCHEMA
        and launch["registered_root"] == _ROOT
        and launch["mission_id"] == _read_object(_MISSION)["mission_id"]
        and launch["manifest_sha256"] == production["config_digest"] == plan_hash
        and launch["predecessor"] == parent
        and launch["historical_source_revision"] == parent["historical_source_revision"]
        and launch["historical_execution_digest"]
        == parent["historical_execution_digest"]
        and historical == prior_launch["historical_execution_identity"]
        and population_digest(historical) == parent["historical_execution_digest"]
        and dict(current, source_revision=parent["historical_source_revision"])
        == historical
        and current["source_revision"]
        == launch["source_revision"]
        == production["source_revision"]
        and population_digest(current) == launch["execution_digest"]
        and not execution_identity_issues(current, workers=1)
        and production["bank_digest"]
        == prior_launch["production_identity"]["bank_digest"]
        and production["task_digest"] == parent["remaining_ids_sha256"]
        and production["campaign_id"] == "v4.7_fine_mixed_qualification_retry_v1"
        and launch["predecessor_native_limits_digest"]
        == inherited_control["limits_digest"]
        and comparison["paths"] == prior_launch["scientific_source_comparison"]["paths"]
        and comparison["base_continuation_source_revision"]
        == parent["orchestration_source_revision"]
        and comparison["permitted_retry_changes"] == list(_RETRY_SOURCE_CHANGES)
        and all(
            launch[key] == plan[key]
            for key in (
                "scope",
                "native_phase",
                "design_digest",
                "pair_id",
                "expected_cells",
                "ordered_cell_ids_sha256",
            )
        ),
        "Retry launch differs from the frozen experiment or runtime",
    )
    _assert_retry_source_equivalence(
        repo,
        parent["historical_source_revision"],
        parent["orchestration_source_revision"],
        launch["source_revision"],
    )

    caps = plan["caps"]
    limits = launch["effective_limits"]
    budget = PhaseBBudget(**limits)
    _require(
        all(
            limits[name] == caps[cap]
            for name, cap in _mixed._CAP_KEYS.items()
            if name != "worker_cpu_seconds"
        )
        and limits["worker_cpu_seconds"] <= caps["worker_hard_cpu_seconds"],
        "Retry launch departs from the frozen resource partitions",
    )
    return budget


def _check_settlement(
    root: Path,
    launch: dict[str, Any],
    settlement: dict[str, Any],
    rows: list[dict[str, Any]],
    accounting: dict[str, Any],
    budget: PhaseBBudget,
) -> None:
    _require(
        settlement["schema_version"] == _SETTLEMENT_SCHEMA,
        "Unknown retry settlement schema",
    )
    # The retry settlement carries the same accounting fields as its predecessor.
    _resume._check_settlement(
        root,
        launch,
        dict(settlement, schema_version="v4.8.phase_c_mixed_resume_settlement.v1"),
        rows,
        accounting,
        budget,
    )


def inspect_mixed_retry(root: Path, repo: Path = CANONICAL_REPO_ROOT) -> dict[str, Any]:
    """Authenticate the complete predecessor chain and the retry's durable suffix."""
    root = root.absolute()
    _require(
        root == repo / _ROOT and root.is_dir() and root.resolve() == root,
        "Invalid registered mixed retry root",
    )
    plan_raw = _read(_PLAN)
    plan = _object(plan_raw)
    _require(
        plan["schema_version"] == "v4.8.phase_c_mixed_resume_manifest.v2"
        and plan["scope"] == "mixed_pair_qualification_continuation_diagnostic_only"
        and plan["native_phase"] == "mixed",
        "Unknown retry manifest",
    )
    parent = plan["predecessor"]
    prior, custody, accounting, prior_launch, inherited_control, inherited_ledger = (
        _verify_predecessor(repo, parent)
    )
    launch_raw = _read(root / "launch.json")
    launch = _object(launch_raw)
    budget = _check_launch(
        repo,
        launch,
        plan,
        hashlib.sha256(plan_raw).hexdigest(),
        prior_launch,
        inherited_control,
    )
    _check_accounting(
        parent,
        accounting,
        prior["settlement"],
        prior_launch["reconciled_prior_ledger"],
        launch["reconciled_prior_ledger"],
        plan["caps"],
    )

    journal = _read(root / "supervisor.jsonl", budget.parent_retained_bytes)
    _require(journal.endswith(b"\n"), "Retry supervisor journal is truncated")
    rows = [_object(line) for line in journal.splitlines()]
    _require(len(rows) >= 2, "Retry supervisor journal lacks settlement boundaries")
    settlement = _read_object(root / "settlement.json")
    _check_settlement(root, launch, settlement, rows, accounting, budget)

    inputs = load_mixed_inputs(repo)
    ids = [cell.cell_id for cell in inputs.cells]
    cursor = parent["cursor"]
    old_cursor = prior["predecessor"]["cursor"]
    historical_identity = mixed_phase_identity(
        inputs,
        source_revision=parent["historical_source_revision"],
        environment_digest=parent["historical_execution_digest"],
    )
    old_limits = PopulationPhaseLimits(**inherited_control["limits"])
    _require(
        inherited_control["identity"] == historical_identity.to_dict()
        and inherited_control["identity_digest"] == historical_identity.digest
        and inherited_control["limits_digest"] == old_limits.digest
        and 0 < old_cursor < cursor < len(ids) == plan["expected_cells"]
        and _ids_hash(ids) == plan["ordered_cell_ids_sha256"]
        and len(ids[cursor:]) == parent["remaining_cells"]
        and _ids_hash(ids[cursor:]) == parent["remaining_ids_sha256"]
        and ids[cursor] == parent["first_remaining_cell_id"]
        and inputs.cells[cursor - 1].task_id != inputs.cells[cursor].task_id
        and ids[old_cursor] == prior["predecessor"]["first_remaining_cell_id"],
        "Retry matrix, inherited native identity, or exact suffix changed",
    )
    phase_limits = replace(
        mixed_phase_limits(budget),
        max_cpu_seconds=inherited_ledger["cpu_seconds"] + budget.worker_cpu_seconds,
    )
    work = rows[1:-1]
    terminal = rows[-1]
    observed = _mixed._observations(
        work, inputs.cells, terminal, primary_start_index=cursor
    )
    imports = [entry for entry in work if entry["event"] == "mixed_prefix_imported"]
    verified_copies = 0
    if imports:
        _require(len(imports) == 1, "Duplicate mixed retry imports")
        entry = imports[0]
        _require(
            entry["imported_cursor"] == cursor
            and entry["remaining_ids_sha256"] == parent["remaining_ids_sha256"]
            and entry["inherited_native_cpu_seconds"] == inherited_ledger["cpu_seconds"]
            and entry["inherited_native_limits_digest"] == old_limits.digest
            and entry["resumed_native_limits_digest"] == phase_limits.digest
            and all(
                row["event"] != "cell_started" for row in work[: work.index(entry)]
            ),
            "Retry did not import its authenticated task boundary before evaluation",
        )
        control = _read_object(root / "mixed/phase_identity.json")
        _require(
            control
            == dict(
                inherited_control,
                limits=phase_limits.to_dict(),
                limits_digest=phase_limits.digest,
            ),
            "Retry native identity changed outside its resource allowance",
        )
        verified_copies = _resume._check_inherited_payloads(
            repo / _PARENT_ROOT, root, custody, plan["pair_id"]
        )
        _resume._check_recovered_attempt(
            root,
            plan["pair_id"],
            inputs.cells[old_cursor].task_id,
            old_cursor,
            ids[old_cursor],
        )
        combined = dict(
            observed,
            primary_verified_observations=cursor
            + observed["primary_verified_observations"],
        )
        archive = _mixed._inspect_archive(
            root / "mixed",
            {
                "source_revision": historical_identity.source_revision,
                "execution_digest": historical_identity.environment_digest,
            },
            combined,
            budget,
            inputs,
            phase_limits=phase_limits,
        )
    else:
        _require(
            terminal["status"] in {"censored", "failed", "limit_breach"}
            and observed["primary_attempt_starts"] == 0
            and observed["verified_replay_observations"] == 0
            and observed["phase_result"] is None,
            "Retry recorded work before importing its authenticated task boundary",
        )
        archive = {
            "archive_state": "prefix_import_unproven",
            "verified_cursor": None,
            "remaining_cells": parent["remaining_cells"],
            "remaining_ids_sha256": parent["remaining_ids_sha256"],
            "full_replay_verified": False,
        }

    complete = archive["full_replay_verified"] and terminal["status"] == "completed"
    _require(
        settlement["mixed_pair_qualification"]
        == ("complete" if complete else "incomplete"),
        "Retry settlement promotes an incomplete archive or replay",
    )
    return {
        "schema_version": "v4.8.phase_c_mixed_retry_readback.v1",
        "source_revision": launch["source_revision"],
        "historical_source_revision": historical_identity.source_revision,
        "historical_execution_digest": historical_identity.environment_digest,
        "launch_sha256": hashlib.sha256(launch_raw).hexdigest(),
        "supervisor_journal_sha256": hashlib.sha256(journal).hexdigest(),
        "ordered_cell_ids_sha256": _ids_hash(ids),
        "predecessor": parent,
        "inherited_cursor": cursor if imports else None,
        "verified_inherited_payload_files": verified_copies,
        "inherited_interruption_recovery_verified": bool(imports),
        "settlement": settlement,
        "observations": observed,
        "native_archive": archive,
        "new_scientific_calibration_cells": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path)
    args = parser.parse_args()
    print(strict_json(inspect_mixed_retry(args.run_root)))


if __name__ == "__main__":
    main()
