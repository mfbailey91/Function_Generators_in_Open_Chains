"""Independently verify a settled derived mixed-pair continuation."""

from __future__ import annotations

import argparse
import hashlib
import subprocess
from contextlib import ExitStack
from dataclasses import replace
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from typing import IO, Any
from zipfile import ZipFile

from inequality_mechanisms.audits.v4_4_artifact import strict_json
from inequality_mechanisms.audits.v4_artifact_guard import CANONICAL_REPO_ROOT
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.v4.population_campaign_design import (
    population_digest,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.population_phase_c_resume import (
    _assert_scientific_source_equivalence,
)
from inequality_mechanisms.experiments.v4.population_phase_c_worker import (
    load_mixed_inputs,
    mixed_phase_identity,
    mixed_phase_limits,
)

_PACKET = Path(__file__).resolve().parents[1]
_PLAN_NAME = "phase_c_mixed_resume_manifest.json"
_ROOT = "results/v4_review/v4_7_fine_mixed_qualification_resume"
_PARENT_PROOFS = _PACKET / "verification/phase_c_mixed"
_spec = spec_from_file_location(
    "_mixed_readback", _PACKET / "verification/phase_c_mixed_readback.py"
)
if _spec is None or _spec.loader is None:
    raise ImportError("Mixed diagnostic readback helper is unavailable")
_mixed = module_from_spec(_spec)
_spec.loader.exec_module(_mixed)
_read = _mixed._read
_object = _mixed._object
_require = _mixed._require
_ids_hash = _mixed._ids_hash


def _read_object(path: Path) -> dict[str, Any]:
    return _object(_read(path))


def _locked_parents(parent: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    names = (
        ("readback.json", "readback_sha256"),
        ("git_custody.json", "custody_sha256"),
        ("ledger.json", "accounting_sha256"),
        ("scratch_recovery.json", "recovery_sha256"),
    )
    records = []
    for name, key in names:
        raw = _read(_PARENT_PROOFS / name)
        _require(
            hashlib.sha256(raw).hexdigest() == parent[key],
            f"Predecessor receipt changed: {name}",
        )
        records.append(_object(raw))
    return tuple(records)


def _verify_parent_custody(
    repo: Path, root: Path, parent: dict[str, Any], custody: dict[str, Any]
) -> None:
    expected = custody["members"]
    _require(
        root.is_dir()
        and root.resolve() == root
        and custody["evidence_revision"] == parent["evidence_revision"]
        and custody["source_revision"] == parent["historical_source_revision"]
        and len(expected) == custody["files"] == parent["files"],
        "Predecessor custody identity changed",
    )
    prefix = root.relative_to(repo).as_posix() + "/"
    tree = {}
    inventory = subprocess.check_output(
        ["git", "ls-tree", "-rz", parent["evidence_revision"], "--", prefix],
        cwd=repo,
    )
    for line in inventory.split(b"\0"):
        if line:
            descriptor, path = line.decode().split("\t", 1)
            mode, kind, oid = descriptor.split(" ")
            _require(
                mode == "100644" and kind == "blob" and path.startswith(prefix),
                "Predecessor Git inventory contains a nonregular member",
            )
            tree[path.removeprefix(prefix)] = oid
    actual = {}
    for path in root.rglob("*"):
        _require(
            not path.is_symlink() and (path.is_file() or path.is_dir()),
            "Predecessor archive contains a nonregular member",
        )
        if path.is_file():
            actual[path.relative_to(root).as_posix()] = path
    _require(set(tree) == set(actual) == set(expected), "Predecessor inventory changed")
    total = 0
    for name, path in actual.items():
        item = expected[name]
        size = path.stat().st_size
        _require(
            tree[name] == item["git_blob"]
            and size == item["bytes"]
            and sha256_file(path, max_bytes=max(1, size)) == item["sha256"],
            f"Predecessor bytes changed: {name}",
        )
        total += size
    _require(
        total == custody["retained_bytes"] == parent["retained_bytes"],
        "Predecessor bytes do not reconcile",
    )


def _same_stream(old: IO[bytes], new: IO[bytes]) -> bool:
    while chunk := old.read(1024**2):
        if new.read(len(chunk)) != chunk:
            return False
    return not new.read(1)


def _check_inherited_payloads(
    original: Path, derived: Path, custody: dict[str, Any], pair_id: str
) -> int:
    pair = derived / "mixed/pairs" / f"{pair_id}.zip"
    verified = 0
    with ExitStack() as stack:
        archive = stack.enter_context(ZipFile(pair)) if pair.is_file() else None
        if archive is not None:
            names = archive.namelist()
            _require(
                len(names) == len(set(names)),
                "Derived pair contains duplicate ZIP members",
            )
        for name, receipt in custody["members"].items():
            if not name.startswith("mixed/"):
                continue
            if name in {"mixed/phase_identity.json", "mixed/phase_ledger.json"}:
                continue
            copy = derived / name
            if copy.is_file():
                _require(
                    sha256_file(copy, max_bytes=max(1, receipt["bytes"]))
                    == receipt["sha256"],
                    f"Derived copied file differs from predecessor: {name}",
                )
            elif name.endswith((".events.zip", ".blobs.zip")) and archive is not None:
                with ZipFile(original / name) as prior:
                    task_id = Path(name).name.split(".")[0]
                    for member in prior.infolist():
                        destination = (
                            f"events/{task_id}/{Path(member.filename).name}"
                            if name.endswith(".events.zip")
                            else member.filename
                        )
                        with (
                            prior.open(member) as old,
                            archive.open(destination) as new,
                        ):
                            _require(
                                _same_stream(old, new),
                                "Derived sealed pair changed inherited member: "
                                f"{destination}",
                            )
            elif name.endswith(".start.json"):
                task_id = Path(name).parent.parent.name
                destination = f"events/{task_id}/{Path(name).name}"
                if archive is not None:
                    with archive.open(destination) as stream:
                        inherited = stream.read()
                else:
                    runtime = derived / "mixed/.phase_runtime" / pair_id
                    with ZipFile(runtime / "tasks" / f"{task_id}.events.zip") as task:
                        inherited = task.read(f"events/{Path(name).name}")
                _require(
                    hashlib.sha256(inherited).hexdigest() == receipt["sha256"],
                    "Derived archive changed the original interrupted attempt start",
                )
            else:
                raise ValueError(f"Derived archive omitted inherited bytes: {name}")
            verified += 1
    return verified


def _check_recovered_attempt(
    root: Path, pair_id: str, task_id: str, cursor: int, cell_id: str
) -> None:
    """Require the old unresolved start to settle separately from its retry."""
    name = f"{cursor:09d}.{cell_id}.0.result.json"
    phase = root / "mixed"
    runtime = phase / ".phase_runtime" / pair_id
    active = runtime / "active" / task_id / "events" / name
    pair = phase / "pairs" / f"{pair_id}.zip"
    if active.is_file():
        result = _read_object(active)
    elif pair.is_file():
        with ZipFile(pair) as archive:
            result = _object(archive.read(f"events/{task_id}/{name}"))
    else:
        with ZipFile(runtime / "tasks" / f"{task_id}.events.zip") as archive:
            result = _object(archive.read(f"events/{name}"))
    event_id = result.pop("event_id", None)
    _require(
        event_id == population_digest(result)
        and result["event_kind"] == "attempt_result"
        and result["cell_index"] == cursor
        and result["attempt"] == 0
        and result["cell_id"] == cell_id
        and result["disposition"] == "controlled_interruption"
        and result["outcome"] is None
        and result["cpu_seconds"] == 0.0,
        "Imported interruption was lost, replaced, or charged twice",
    )


def _check_launch(
    launch: dict[str, Any],
    plan: dict[str, Any],
    plan_hash: str,
    prior_launch: dict[str, Any],
) -> PhaseBBudget:
    parent = plan["predecessor"]
    historical = launch["historical_execution_identity"]
    current = launch["execution_identity"]
    prior = launch["production_identity"]
    _require(
        launch["schema_version"] == "v4.8.phase_c_mixed_resume_launch.v1"
        and launch["registered_root"] == _ROOT
        and launch["manifest_sha256"] == plan_hash
        and launch["predecessor"] == parent
        and launch["historical_source_revision"] == parent["historical_source_revision"]
        and launch["historical_execution_digest"]
        == parent["historical_execution_digest"]
        and historical == prior_launch["execution_identity"]
        and population_digest(historical) == parent["historical_execution_digest"]
        and dict(current, source_revision=parent["historical_source_revision"])
        == historical
        and current["source_revision"]
        == launch["source_revision"]
        == prior["source_revision"]
        and prior["config_digest"] == plan_hash
        and population_digest(current) == launch["execution_digest"]
        and not execution_identity_issues(current, workers=1)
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
        "Continuation launch differs from the frozen experiment or historical runtime",
    )
    limits = launch["effective_limits"]
    budget = PhaseBBudget(**limits)
    _require(
        all(limits[key] <= plan["caps"][cap] for key, cap in _mixed._CAP_KEYS.items()),
        "Effective continuation caps exceed the frozen allocation",
    )
    return budget


def _check_settlement(
    root: Path,
    launch: dict[str, Any],
    settlement: dict[str, Any],
    rows: list[dict[str, Any]],
    prior: dict[str, Any],
    budget: PhaseBBudget,
) -> None:
    terminal = rows[-1]
    limits = launch["effective_limits"]
    ledger = launch["reconciled_prior_ledger"]
    charge = _mixed._nonnegative(settlement["cpu_seconds_charged"], "settled CPU debit")
    _require(
        len(rows) >= 2
        and rows[0]["event"] == "profile_started"
        and rows[0]["limits"] == limits
        and terminal["event"] == "profile_settled"
        and terminal["status"] in _mixed._STATUSES
        and settlement["schema_version"] == "v4.8.phase_c_mixed_resume_settlement.v1"
        and settlement["source_revision"] == launch["source_revision"]
        and settlement["historical_source_revision"]
        == launch["historical_source_revision"]
        and settlement["historical_execution_digest"]
        == launch["historical_execution_digest"]
        and settlement["predecessor"] == launch["predecessor"]
        and type(settlement["cpu_seconds_charged"]) is int
        and settlement["cpu_cap_satisfied"] == (charge <= budget.aggregate_cpu_seconds)
        and settlement["worker_supervisor_settlement"] == terminal
        and settlement["diagnostic_state"] == terminal["status"]
        and charge >= terminal["total_cpu_seconds"]
        and terminal["terminal_cpu_upper_bound_seconds"] <= budget.aggregate_cpu_seconds
        and (
            charge <= budget.aggregate_cpu_seconds
            or terminal["status"] == "limit_breach"
        )
        and ledger["remaining_cpu_seconds"] == prior["remaining_campaign_cpu_seconds"]
        and ledger["remaining_artifact_bytes"]
        == prior["remaining_campaign_artifact_bytes"]
        and budget.aggregate_cpu_seconds
        <= prior["remaining_cpu_seconds_after_reserves"]
        and budget.combined_bytes <= ledger["remaining_artifact_bytes"]
        and settlement["remaining_campaign_cpu_seconds"]
        == ledger["remaining_cpu_seconds"] - charge
        and settlement["population_calibration_status"] == "incomplete"
        and settlement["continuation_projection_status"] == "insufficient_profile",
        "Continuation settlement or predecessor debit does not reconcile",
    )
    _mixed._check_storage(root, settlement, terminal, limits)
    _require(
        settlement["remaining_campaign_artifact_bytes"]
        == ledger["remaining_artifact_bytes"] - settlement["diagnostic_retained_bytes"],
        "Continuation artifact debit does not reconcile",
    )


def inspect_mixed_resume(
    root: Path, repo: Path = CANONICAL_REPO_ROOT
) -> dict[str, Any]:
    """Read the parent, derived archive, and exact journal without rewriting them."""
    root = root.absolute()
    _require(root.is_dir() and root.resolve() == root, "Invalid continuation root")
    plan_raw = _read(_PACKET / _PLAN_NAME)
    plan = _object(plan_raw)
    parent = plan["predecessor"]
    prior, custody, accounting, recovery = _locked_parents(parent)
    prior_root = repo / parent["registered_root"]
    _verify_parent_custody(repo, prior_root, parent, custody)
    _require(
        _mixed.inspect_mixed(prior_root, repo=repo) == prior,
        "Predecessor no longer reproduces its independent readback",
    )
    old_launch = _read_object(prior_root / "launch.json")
    launch_raw = _read(root / "launch.json")
    launch = _object(launch_raw)
    budget = _check_launch(
        launch, plan, hashlib.sha256(plan_raw).hexdigest(), old_launch
    )
    _assert_scientific_source_equivalence(
        repo, parent["historical_source_revision"], launch["source_revision"]
    )
    journal = _read(root / "supervisor.jsonl", budget.parent_retained_bytes)
    _require(journal.endswith(b"\n"), "Continuation supervisor journal is truncated")
    rows = [_object(line) for line in journal.splitlines()]
    _require(
        len(rows) >= 2, "Continuation supervisor journal lacks settlement boundaries"
    )
    settlement = _read_object(root / "settlement.json")
    _check_settlement(root, launch, settlement, rows, accounting, budget)

    inputs = load_mixed_inputs(repo)
    cursor = parent["cursor"]
    ids = [cell.cell_id for cell in inputs.cells]
    inherited_control = _read_object(prior_root / "mixed/phase_identity.json")
    inherited_ledger = _read_object(prior_root / "mixed/phase_ledger.json")
    historic_identity = mixed_phase_identity(
        inputs,
        source_revision=parent["historical_source_revision"],
        environment_digest=parent["historical_execution_digest"],
    )
    _require(
        inherited_control["identity_digest"]
        == historic_identity.digest
        == parent["native_phase_identity_digest"]
        and inherited_ledger["next_cell_index"]
        == prior["native_archive"]["verified_cursor"]
        == cursor
        and len(ids) == plan["expected_cells"]
        and _ids_hash(ids) == plan["ordered_cell_ids_sha256"]
        and len(ids[cursor:]) == parent["remaining_cells"]
        and _ids_hash(ids[cursor:])
        == parent["remaining_ids_sha256"]
        == recovery["remaining_ids_sha256"]
        and ids[cursor]
        == parent["first_remaining_cell_id"]
        == recovery["first_remaining_cell_verified"],
        "Continuation order, inherited cursor or first unfinished attempt changed",
    )
    phase_limits = replace(
        mixed_phase_limits(budget),
        max_cpu_seconds=inherited_ledger["cpu_seconds"] + budget.worker_cpu_seconds,
    )
    work = rows[1:-1]
    terminal = rows[-1]
    imports = [entry for entry in work if entry["event"] == "mixed_prefix_imported"]
    observed = _mixed._observations(
        work, inputs.cells, terminal, primary_start_index=cursor
    )
    verified_copies = 0
    prior_attempt_verified = False
    if imports:
        _require(
            len(imports) == 1, "Multiple continuation prefix imports were journaled"
        )
        entry = imports[0]
        _require(
            entry["imported_cursor"] == cursor
            and entry["remaining_ids_sha256"] == parent["remaining_ids_sha256"]
            and entry["inherited_native_cpu_seconds"] == inherited_ledger["cpu_seconds"]
            and entry["inherited_native_limits_digest"]
            == inherited_control["limits_digest"]
            and entry["resumed_native_limits_digest"] == phase_limits.digest
            and all(
                row["event"] != "cell_started" for row in work[: work.index(entry)]
            ),
            "Continuation prefix import evidence changed",
        )
        control = _read_object(root / "mixed/phase_identity.json")
        _require(
            control
            == dict(
                inherited_control,
                limits=phase_limits.to_dict(),
                limits_digest=phase_limits.digest,
            ),
            "Derived native controls changed outside the authorized resource rebase",
        )
        verified_copies = _check_inherited_payloads(
            prior_root, root, custody, plan["pair_id"]
        )
        if observed["primary_verified_observations"]:
            _check_recovered_attempt(
                root, plan["pair_id"], inputs.cells[cursor].task_id, cursor, ids[cursor]
            )
            prior_attempt_verified = True
        historical_launch = {
            "source_revision": historic_identity.source_revision,
            "execution_digest": historic_identity.environment_digest,
        }
        combined = dict(
            observed,
            primary_verified_observations=cursor
            + observed["primary_verified_observations"],
        )
        archive = _mixed._inspect_archive(
            root / "mixed",
            historical_launch,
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
            "Continuation ran work without a verified prefix import",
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
        "Continuation settlement promotes an incomplete archive or replay",
    )
    return {
        "schema_version": "v4.8.phase_c_mixed_resume_readback.v1",
        "source_revision": launch["source_revision"],
        "historical_source_revision": historic_identity.source_revision,
        "historical_execution_digest": historic_identity.environment_digest,
        "launch_sha256": hashlib.sha256(launch_raw).hexdigest(),
        "supervisor_journal_sha256": hashlib.sha256(journal).hexdigest(),
        "ordered_cell_ids_sha256": _ids_hash(ids),
        "predecessor": parent,
        "inherited_cursor": cursor if imports else None,
        "verified_inherited_payload_files": verified_copies,
        "inherited_interruption_recovery_verified": prior_attempt_verified,
        "settlement": settlement,
        "observations": observed,
        "native_archive": archive,
        "new_scientific_calibration_cells": 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_root", type=Path)
    args = parser.parse_args()
    print(strict_json(inspect_mixed_resume(args.run_root)))


if __name__ == "__main__":
    main()
