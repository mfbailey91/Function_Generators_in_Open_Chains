#!/usr/bin/env python3
"""Run one authorized profiling slot or independently read back its settlement."""

from __future__ import annotations

import argparse
import math
import resource
from collections.abc import Callable
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.population_budget_profile import (
    _READBACK_CPU_SECONDS,
    _READBACK_STORAGE_BYTES,
    PROFILE_RECEIPTS,
    ProfileBudgetError,
    ProfileLaunch,
    _same_source,
    file_inventory,
    prepare_profile_launch,
    settled_slot,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_roster import (
    PROFILE_MANIFEST,
    PROFILE_SLOT_NAMES,
    ProfileRoster,
    load_profile_roster,
)
from inequality_mechanisms.experiments.v4.population_budget_profile_worker import (
    run_profile_worker,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    publish_population_json,
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    process_tree_cpu_seconds,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    open_phase_archive_file,
    run_budgeted,
)

_AUDITOR = PROFILE_MANIFEST.parent / "verification/profile_budget_readback.py"
_WORKLOAD = PROFILE_MANIFEST.parent / "verification/workload.json"


def _load_auditor(repo: Path) -> ModuleType:
    spec = spec_from_file_location("_budget_profile_readback", repo / _AUDITOR)
    if spec is None or spec.loader is None:
        raise ProfileBudgetError("independent auditor import is unavailable")
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _startup_limit() -> None:
    soft, hard = resource.getrlimit(resource.RLIMIT_CPU)
    startup = 120 if soft == resource.RLIM_INFINITY else min(120, soft)
    resource.setrlimit(resource.RLIMIT_CPU, (startup, hard))


def _metered_json(path: Path, record: dict[str, Any]) -> None:
    with open_phase_archive_file(path) as out:
        out.write((strict_json(record) + "\n").encode())


def _qualify(
    repo: Path,
    launch: ProfileLaunch,
    auditor: ModuleType,
    emit: Callable[[dict[str, Any]], None],
    stop_requested: Callable[[], bool],
) -> dict[str, Any]:
    """Summarize measured coverage without inferring unmeasured upper bounds."""
    if stop_requested():
        return {"status": "incomplete"}
    workload = read_population_json(repo / _WORKLOAD)
    emit(
        {"event": "qualification_started", "verified_slots": list(launch.prior.records)}
    )
    evidence = {
        slot: {
            "readback": (PROFILE_RECEIPTS / f"{slot}.json").as_posix(),
            "state": record["settlement"]["diagnostic_state"],
            "cpu_seconds_charged": record["settlement"]["cpu_seconds_charged"],
            "retained_bytes": record["settlement"]["diagnostic_retained_bytes"],
            "independent_readback_cpu_seconds_charged": record["readback"][
                "readback_cpu_seconds_charged"
            ],
            "accounted_peak_combined_bytes": record["settlement"][
                "accounted_peak_combined_bytes"
            ],
            "peak_rss_bytes": record["settlement"]["worker_supervisor_settlement"][
                "aggregate_rss_upper_bound_bytes"
            ],
        }
        for slot, record in launch.prior.records.items()
    }
    if stop_requested():
        return {"status": "incomplete"}
    _metered_json(
        launch.destination / "qualification.json",
        {
            "schema_version": "v4.8.bounded_profile_qualification.v1",
            "source_revision": launch.record["source_revision"],
            "manifest_sha256": launch.record["manifest_sha256"],
            "execution_digest": launch.record["environment_digest"],
            "diagnostic_slots": evidence,
            "workload_applicability": auditor.reconcile_workload_applicability(
                workload,
                {
                    slot: record["readback"]["independent_readback"]
                    for slot, record in launch.prior.records.items()
                },
                execution_digest=launch.record["environment_digest"],
            ),
            "prior_profiling_cpu_seconds_charged": launch.prior.cpu_seconds,
            "prior_independent_readback_cpu_seconds_charged": (
                launch.prior.readback_cpu_seconds
            ),
            "frozen_fine_cells_outstanding": workload["phases"]["calibration_2"][
                "n_attempts"
            ],
            "planned_attempts_outstanding": workload[
                "total_planned_remaining_attempts"
            ],
            "new_scientific_cells": 0,
            "resource_projection_status": "insufficient_profile",
            "qualified_future_bounds": None,
            "unqualified_work": [
                "Complete production and heldout work was not measured.",
                "Cross-cohort operation counts and qualified costs are absent.",
                "Diagnostic archives alone cannot bound the campaign.",
            ],
            "numerical_calibration": "not_admitted",
            "c4_execution_authorized": False,
        },
    )
    emit({"event": "qualification_recorded", "status": "insufficient_profile"})
    return {"status": "complete"}


def run(repo: Path, roster: ProfileRoster, slot: str) -> int:
    launch = prepare_profile_launch(repo, roster, slot)
    auditor = _load_auditor(repo) if slot == "e" else None
    root = launch.destination
    root.mkdir(exist_ok=False)
    publish_population_json(root / "launch.json", launch.record)

    def worker(
        emit: Callable[[dict[str, Any]], None], stop_requested: Callable[[], bool]
    ) -> dict[str, Any]:
        if auditor is not None:
            return _qualify(repo, launch, auditor, emit, stop_requested)
        return run_profile_worker(
            roster,
            slot,
            root,
            source_revision=launch.record["source_revision"],
            environment_digest=launch.record["environment_digest"],
            limits=launch.budget,
            emit=emit,
            stop_requested=stop_requested,
        )

    terminal = run_budgeted(
        worker,
        journal=root / "supervisor.jsonl",
        archive_root=root,
        limits=launch.budget,
    )
    result = settled_slot(launch, terminal, roster.manifest["caps"])
    print(strict_json(result), flush=True)
    return int(result["diagnostic_state"] in {"failed", "limit_breach"})


def _inspect_e(
    repo: Path, root: Path, launch: dict[str, Any], auditor: ModuleType
) -> dict[str, Any]:
    report = read_population_json(root / "qualification.json")
    frozen = read_population_json(repo / _WORKLOAD)
    if (
        report["source_revision"] != launch["source_revision"]
        or report["manifest_sha256"] != launch["manifest_sha256"]
        or report["execution_digest"] != launch["environment_digest"]
        or report["frozen_fine_cells_outstanding"]
        != frozen["phases"]["calibration_2"]["n_attempts"]
        or report["planned_attempts_outstanding"]
        != frozen["total_planned_remaining_attempts"]
        or report["new_scientific_cells"] != 0
        or report["resource_projection_status"] != "insufficient_profile"
        or report["qualified_future_bounds"] is not None
        or report["c4_execution_authorized"] is not False
        or set(report["diagnostic_slots"]) != set(PROFILE_SLOT_NAMES[:-1])
    ):
        raise ProfileBudgetError("inconsistent diagnostic-only qualification report")
    readbacks = {}
    for slot, proof in report["diagnostic_slots"].items():
        receipt = read_population_json(repo / PROFILE_RECEIPTS / f"{slot}.json")
        if (
            proof["independent_readback_cpu_seconds_charged"]
            != receipt["readback_cpu_seconds_charged"]
        ):
            raise ProfileBudgetError("qualification changed an audited debit")
        readbacks[slot] = receipt["independent_readback"]
    expected = auditor.reconcile_workload_applicability(
        frozen, readbacks, execution_digest=launch["environment_digest"]
    )
    if report["workload_applicability"] != expected:
        raise ProfileBudgetError(
            "qualification changed the workload applicability matrix"
        )
    return report


def verify(repo: Path, roster: ProfileRoster, slot: str) -> int:
    """Charge the independent readback to a reserved E partition."""
    receipt_path = repo / PROFILE_RECEIPTS / f"{slot}.json"
    if receipt_path.exists() or receipt_path.is_symlink():
        raise ProfileBudgetError("independent readback slot has already been settled")
    root = repo / roster.manifest["slots"][slot]["registered_root"]
    manifest_sha = sha256_file(repo / PROFILE_MANIFEST)
    launch = read_population_json(root / "launch.json")
    result = read_population_json(root / "settlement.json")
    if (
        launch["slot"] != slot
        or root.resolve(strict=True) != root
        or launch["manifest_sha256"] != manifest_sha
        or result["manifest_sha256"] != manifest_sha
        or launch["source_revision"] != result["source_revision"]
        or launch["checkout_revision"] != result["checkout_revision"]
        or not _same_source(
            repo, launch["source_revision"], launch["checkout_revision"]
        )
        or not _same_source(repo, launch["source_revision"], "HEAD")
    ):
        raise ProfileBudgetError("readback source does not match the committed launch")

    auditor = _load_auditor(repo)
    auditor.verify_profile_git_launch(repo, launch)

    reaped = resource.getrusage(resource.RUSAGE_CHILDREN)
    startup_cpu = math.ceil(reaped.ru_utime + reaped.ru_stime)
    budget = PhaseBBudget(
        aggregate_cpu_seconds=_READBACK_CPU_SECONDS,
        supervisor_cpu_seconds=18,
        worker_cpu_seconds=_READBACK_CPU_SECONDS - 18 - 16 - startup_cpu,
        termination_margin_seconds=16,
        retained_bytes=_READBACK_STORAGE_BYTES,
        temporary_bytes=_READBACK_STORAGE_BYTES,
        combined_bytes=_READBACK_STORAGE_BYTES,
        peak_rss_bytes=launch["effective_limits"]["peak_rss_bytes"],
        parent_retained_bytes=256 * 1024,
    )
    with TemporaryDirectory(prefix="v48_profile_readback_") as isolated:
        scratch = Path(isolated).resolve()
        if scratch.stat().st_dev != root.stat().st_dev:
            raise ProfileBudgetError(
                "readback scratch is not on the verified archive volume"
            )

        def worker(
            emit: Callable[[dict[str, Any]], None], stop_requested: Callable[[], bool]
        ) -> dict[str, Any]:
            if stop_requested():
                return {"status": "incomplete"}
            if slot == "e":
                independent = _inspect_e(repo, root, launch, auditor)
            else:
                independent = auditor.inspect_profile_slot(repo, root, check_git=False)
            inventory = file_inventory(root)
            if (
                sum(item["bytes"] for item in inventory.values())
                != result["diagnostic_retained_bytes"]
                or result["new_scientific_cells"] != 0
            ):
                raise ProfileBudgetError(
                    "retained byte inventory or scientific scope changed"
                )
            _metered_json(
                scratch / "readback.json",
                {"independent_readback": independent, "files": inventory},
            )
            emit({"event": "independent_readback_complete", "slot": slot})
            return {"status": "complete"}

        terminal = run_budgeted(
            worker,
            journal=scratch / "audit_supervisor.jsonl",
            archive_root=scratch,
            limits=budget,
        )
        charged = math.ceil(process_tree_cpu_seconds() + 0.25)
        receipt = {
            "schema_version": "v4.8.bounded_profile_verified.v1",
            "slot": slot,
            "source_revision": launch["source_revision"],
            "manifest_sha256": manifest_sha,
            "settlement_sha256": sha256_file(root / "settlement.json"),
            "readback_cpu_seconds_charged": charged,
            "readback_supervisor": terminal,
        }
        if terminal["status"] != "completed" or charged > _READBACK_CPU_SECONDS:
            print(strict_json(receipt), flush=True)
            return 1
        receipt.update(read_population_json(scratch / "readback.json"))
        print(strict_json(receipt), flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--run", choices=PROFILE_SLOT_NAMES)
    modes.add_argument("--verify", choices=PROFILE_SLOT_NAMES)
    arguments = parser.parse_args()
    _startup_limit()
    repo = CANONICAL_REPO_ROOT
    roster = load_profile_roster(repo)
    if arguments.run:
        return run(repo, roster, arguments.run)
    return verify(repo, roster, arguments.verify)


if __name__ == "__main__":
    raise SystemExit(main())
