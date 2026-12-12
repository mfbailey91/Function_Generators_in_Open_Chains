"""Reconcile the frozen campaign and diagnostic debits without opening a writer."""

from __future__ import annotations

import argparse
import subprocess
from decimal import Decimal
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import (
    load_mission_registry,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.v4.population_campaign_runtime import (
    read_population_json,
)
from inequality_mechanisms.experiments.v4.population_phase_b import (
    PHASE_A_MANIFEST,
    _reconcile_prior_ledger,
)

_PLANNING = Path("docs/software/planning/codex")
_PACKET = _PLANNING / "V4_8_PHASE_B"
_VERIFICATION = _PACKET / "verification"
_BASELINE = "f2c332432118ea6eb6b71deee109db429c55ba36"
_REPLAY_RESERVE = 6200
_CLOSEOUT_RESERVE = 1000
_SETTLEMENTS = (
    ("v4_7_fine_resource_qualification", "phase_c_partial/closeout_ledger.json"),
    ("v4_7_fine_mixed_qualification", "phase_c_mixed/ledger.json"),
    ("v4_7_fine_mixed_qualification_resume", "phase_c_mixed_resume/ledger.json"),
    ("v4_7_fine_mixed_qualification_retry", "phase_c_mixed_retry/ledger.json"),
)


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def _debit(receipt: dict[str, Any]) -> int:
    if "new_charges" in receipt:
        charges = receipt["new_charges"]
    else:
        charges = receipt["closeout_charges"]
    result = 0
    for row in charges:
        amount = row["charged_cpu_seconds"]
        _require(
            type(amount) is int
            and amount > 0
            and amount >= row["measured_cpu_seconds"],
            "invalid closeout charge",
        )
        result += amount
    return result


def reconcile(repo: Path, retained_calibration: Path) -> dict[str, Any]:
    locks = {}
    for manifest in (
        _PLANNING / "V4_8_COMPLETION/mission.json",
        _PLANNING / "V4_8_REVIEW_FIXES/mission.json",
        _PACKET / "phase_c_mixed_retry_mission.json",
    ):
        registry = load_mission_registry(repo, mission_path=manifest)
        for lock in verify_mission_locks(repo, registry):
            old = locks.setdefault(lock.path, lock.object_id)
            _require(
                old == lock.object_id, f"conflicting protected lock at {lock.path}"
            )

    prior, design = _reconcile_prior_ledger(
        repo,
        retained_calibration.absolute(),
        read_population_json(repo / PHASE_A_MANIFEST),
    )
    cpu_cap = Decimal(str(design["max_cpu_seconds"]))
    artifact_cap = design["max_artifact_bytes"]
    remaining_cpu = Decimal(str(prior["remaining_cpu_seconds"]))
    remaining_bytes = prior["remaining_artifact_bytes"]
    closeout_reserve = _CLOSEOUT_RESERVE
    attempts = []
    for name, closeout_path in _SETTLEMENTS:
        root = Path("results/v4_review") / name
        _require(
            _git(repo, "rev-parse", f"{_BASELINE}:{root}")
            == _git(repo, "rev-parse", f"HEAD:{root}"),
            f"settled archive tree changed: {root}",
        )
        settlement_path = root / "settlement.json"
        receipt_path = _VERIFICATION / closeout_path
        for path in (settlement_path, receipt_path):
            original = _git(repo, "rev-parse", f"{_BASELINE}:{path}")
            _require(
                _git(repo, "hash-object", str(path)) == original,
                f"settled receipt changed: {path}",
            )
        settlement = read_population_json(repo / settlement_path)
        closeout = read_population_json(repo / receipt_path)
        charged = settlement["cpu_seconds_charged"]
        retained = settlement["diagnostic_retained_bytes"]
        _require(
            type(charged) is int
            and type(retained) is int
            and charged > 0
            and retained > 0
            and settlement["cpu_cap_satisfied"] is True
            and settlement["population_calibration_status"] == "incomplete",
            f"invalid diagnostic debit: {root}",
        )
        remaining_cpu -= charged
        remaining_bytes -= retained
        _require(
            remaining_cpu == Decimal(str(settlement["remaining_campaign_cpu_seconds"]))
            and remaining_bytes == settlement["remaining_campaign_artifact_bytes"],
            f"diagnostic settlement does not reconcile: {root}",
        )
        checks = _debit(closeout)
        remaining_cpu -= checks
        closeout_reserve -= checks
        _require(
            closeout_reserve == closeout["reserved_closeout_cpu_seconds"]
            and _REPLAY_RESERVE == closeout["reserved_independent_replay_cpu_seconds"]
            and remaining_cpu
            == Decimal(str(closeout["remaining_campaign_cpu_seconds"]))
            and remaining_bytes == closeout["remaining_campaign_artifact_bytes"]
            and remaining_cpu - closeout_reserve - _REPLAY_RESERVE
            == Decimal(str(closeout["remaining_cpu_seconds_after_reserves"])),
            f"closeout reserve does not reconcile: {receipt_path}",
        )
        attempts.append(
            {
                "root": str(root),
                "status": settlement["diagnostic_state"],
                "source_revision": settlement["source_revision"],
                "cpu_seconds_charged": charged,
                "retained_bytes": retained,
                "closeout_cpu_seconds_charged": checks,
                "settlement_git_blob": _git(repo, "hash-object", str(settlement_path)),
            }
        )

    return {
        "schema_version": "v4.8.final_continuation_ledger_readback.v1",
        "custody_baseline": _BASELINE,
        "verified_git_locks": locks,
        "cpu_cap_seconds": float(cpu_cap),
        "artifact_cap_bytes": artifact_cap,
        "calibration_and_early_diagnostic": prior,
        "subsequent_attempts": attempts,
        "settled_cpu_seconds": float(cpu_cap - remaining_cpu),
        "retained_campaign_bytes": artifact_cap - remaining_bytes,
        "remaining_campaign_cpu_seconds": float(remaining_cpu),
        "reserved_independent_replay_cpu_seconds": _REPLAY_RESERVE,
        "reserved_closeout_cpu_seconds": closeout_reserve,
        "unreserved_cpu_seconds": float(
            remaining_cpu - closeout_reserve - _REPLAY_RESERVE
        ),
        "remaining_campaign_artifact_bytes": remaining_bytes,
        "new_scientific_cells": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--retained-calibration", required=True, type=Path)
    args = parser.parse_args()
    print(strict_json(reconcile(CANONICAL_REPO_ROOT, args.retained_calibration)))


if __name__ == "__main__":
    main()
