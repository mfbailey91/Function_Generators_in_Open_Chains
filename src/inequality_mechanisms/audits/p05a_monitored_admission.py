"""Preserve the timing attempt chain and admit only the approved v3 diagnostic."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_qualification import PHASES, digest
from inequality_mechanisms.audits.planar_paths import (
    RunAdmissionError,
    RunInput,
    _verified_input_file,
)
from inequality_mechanisms.audits.v4_production_guard import (
    MAX_PRODUCTION_METADATA_BYTES,
    P05A_ATTEMPT_JOURNAL,
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
    _assert_no_symlink_components,
    _duplicate_safe_json,
    _git,
    sha256_file,
)

MODE = "monitored_timing_once_v1"
TIMING_ID = "p05a_probe_timing_v1"
SUCCESSOR_ID = "p05a_probe_timing_v2"
V3_ID = "p05a_probe_timing_v3"
TIMING_IDS = frozenset({TIMING_ID, SUCCESSOR_ID, V3_ID})
V2_ADMISSION = "b22c871d881a84d0e2797224bbbd804cecf603d6"
ORIGINAL_ADMISSION = "d82db1e473fd0c2796bbadc38c29266eb651db97"
PLAN = P05A_MISSION_REL.parent
ADMISSIONS = PLAN / "admissions"
BUDGET = RunInput(
    (PLAN / "bounded_attempt.json").as_posix(),
    "4a628b3e74c5d072b922b2c959b2e08f91b59b5d547c0a6fa75a56fcf5d77596",
)
CLOCK = ADMISSIONS / f"{TIMING_ID}_clock.json"
MEMORY = ADMISSIONS / f"{TIMING_ID}_memory.json"
AUTHORIZATION = ADMISSIONS / f"{TIMING_ID}_authorization.json"
PREDECESSOR = ADMISSIONS / f"{SUCCESSOR_ID}_predecessor.json"
V3_PREDECESSOR = ADMISSIONS / f"{V3_ID}_predecessor.json"
# Reconstructed from the frozen timing_successor terminal status, archive
# inventory and authority receipts. A new admission cannot rewrite that charge.
V3_PREDECESSOR_SHA256 = (
    "1d13ae60f1642bdf3692d10a9e63753da09fcc5ffb14c97408f3974129974158"
)
_CONFIG_KEYS = (
    "resource_mode",
    "allowance",
    "limits",
    "worker_wall_seconds",
    "recovery_limits",
    "sealed_verification",
    "lifecycle",
    "transport",
    "reader_proof_work_across_both_phases",
)
_PIN_KEYS = ("resource_mode", "bounded_attempt", "memory_preflight", "authorization")


def clock_path(run_id: str) -> Path:
    return _admission_path(run_id, "clock")


def memory_path(run_id: str) -> Path:
    return _admission_path(run_id, "memory")


def authorization_path(run_id: str) -> Path:
    return _admission_path(run_id, "authorization")


def _admission_path(run_id: str, record: str) -> Path:
    if run_id not in TIMING_IDS:
        raise RunAdmissionError("P05A requires an exact monitored timing ID")
    return ADMISSIONS / f"{run_id}_{record}.json"


def encoded(document: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()


def pointer(path: Path, document: Mapping[str, Any]) -> dict[str, str]:
    return {
        "path": path.as_posix(),
        "sha256": hashlib.sha256(encoded(document)).hexdigest(),
    }


def budget(repo: Path, run_id: str = TIMING_ID) -> dict[str, Any]:
    """The supplied proposal is immutable and confers no authority on its own."""
    payload = _duplicate_safe_json(_verified_input_file(repo, BUDGET))
    if (
        run_id not in TIMING_IDS
        or not isinstance(payload, dict)
        or payload.get("resource_mode") != MODE
    ):
        raise RunAdmissionError("P05A monitored proposal differs")
    if run_id in (SUCCESSOR_ID, V3_ID):
        payload["run"]["run_id"] = run_id
        payload["destination"] = (P05A_RESULT_PARENT / run_id).as_posix()
        payload["clock_record_on_adoption"]["run_id"] = run_id
    return payload


def authorization(
    source: str,
    run_id: str = TIMING_ID,
    *,
    predecessor: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Keep the owner's instruction distinct from the scope applied here."""
    if run_id in (SUCCESSOR_ID, V3_ID):
        locked = _predecessor_input(predecessor, run_id)
        return {
            "schema_version": "planar.paths.p05a.timing_authorization.v1",
            "owner_instruction": (
                "Fix and launch one new local attempt here. I approve the same "
                "18 CPU-hour / 24 elapsed-hour limits, sampled memory monitoring "
                "and zero retries."
                if run_id == V3_ID
                else "Authorize the one bounded successor run"
            ),
            "instruction_date": "2026-12-19" if run_id == V3_ID else "2026-12-18",
            "provenance": (
                "Owner confirmation in Codex of one new 65/32/512 timing diagnostic "
                "on the local Mac, 18 aggregate CPU-hours, 24 wall-hours, "
                "zero retries, and acceptance that sampled memory can miss "
                "transient peaks."
            ),
            "applied_scope": (
                "Only the separate v3 timing attempt after the failed v2 generation. "
                "One generation, one independent replay, one sealed readback."
                if run_id == V3_ID
                else "Only the separate successor after the interrupted original "
                "attempt. "
                "One generation, one independent replay, one sealed readback."
            ),
            "run_id": run_id,
            "source_revision": source,
            "resource_mode": MODE,
            "bounded_attempt": asdict(BUDGET),
            "predecessor": asdict(locked),
            "static_v3_qualified": False,
            "selected_ticks": 512,
        }
    if run_id != TIMING_ID or predecessor is not None:
        raise RunAdmissionError("P05A original timing authorization differs")
    return {
        "schema_version": "planar.paths.p05a.timing_authorization.v1",
        "owner_instruction": "okay lets launch the campaigns",
        "instruction_date": "2026-12-18",
        "provenance": "Owner message following the review of 5a47d3ca in Codex",
        "applied_scope": (
            "One local 65/32/512 timing diagnostic under the bounded attempt package. "
            "Generation, independent replay and sealed readback each have one start. "
            "No numerical retries. Other IDs remain reserved pending scientific and "
            "resource gates. Sampled RSS can miss transient peaks."
        ),
        "run_id": TIMING_ID,
        "source_revision": source,
        "resource_mode": MODE,
        "bounded_attempt": asdict(BUDGET),
        "static_v3_qualified": False,
        "selected_ticks": 512,
    }


def is_monitored(config: Mapping[str, Any]) -> bool:
    """Recognize a validated config. This predicate never grants admission."""
    return config.get("resource_mode") == MODE


def monitored_registry(mission: Mapping[str, Any]) -> bool:
    """Permit only a contiguous chain of explicitly registered timing attempts."""
    if "monitored_admissions" not in mission:
        return False
    selection = mission["monitored_admissions"]
    roster = mission.get("run_admissions")
    if (
        mission.get("launch_authorization") != "explicit_registered_admissions"
        or "memory_qualifications" in mission
        or not isinstance(roster, Mapping)
        or not isinstance(selection, Mapping)
        or set(selection) not in ({TIMING_ID}, {TIMING_ID, SUCCESSOR_ID}, TIMING_IDS)
        or any(
            not isinstance(pin, Mapping)
            or set(pin) != set(_pin_keys(run_id))
            or pin["resource_mode"] != MODE
            or pin["bounded_attempt"] != asdict(BUDGET)
            or not isinstance(roster.get(run_id), Mapping)
            or roster[run_id].get("status") != "admitted"
            for run_id, pin in selection.items()
        )
        or any(
            not isinstance(row, Mapping)
            or set(row) != {"status", "reason"}
            or row["status"] != "reserved"
            or not isinstance(row["reason"], str)
            or not row["reason"].strip()
            for name, row in roster.items()
            if name not in selection
        )
    ):
        raise RunAdmissionError(
            "P05A requires a positively pinned monitored timing admission"
        )
    for run_id in (SUCCESSOR_ID, V3_ID):
        if run_id in selection:
            _predecessor_input(selection[run_id]["predecessor"], run_id)
    return True


def config_body(
    spec: Mapping[str, Any],
    source: str,
    *,
    predecessor: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the complete workload before the derived runtime and memory digests."""
    run = spec["run"]
    run_id = run["run_id"]
    return {
        **run,
        "schema_version": "planar.paths.run_config.p05a.v1",
        "status": "admitted",
        "protocol_sha256": spec["protocol"]["sha256"],
        "bounded_attempt": asdict(BUDGET),
        "authorization": pointer(
            authorization_path(run_id),
            authorization(source, run_id, predecessor=predecessor),
        ),
        "clock_adoption": pointer(clock_path(run_id), spec["clock_record_on_adoption"]),
        **({"predecessor": predecessor} if run_id in (SUCCESSOR_ID, V3_ID) else {}),
        **{name: spec[name] for name in _CONFIG_KEYS},
        "timing_work": {
            phase: {
                **spec["per_phase_work_template"],
                "run_id": run_id,
                "phase": phase,
                "source_revision": source,
                "graph_sha256": spec["graph_sha256"],
                "model_sha256": spec["nominal_model_sha256"],
                "task": [run["case_id"], run["bank_id"], run["task_id"]],
                "shape": run["settings"],
                "policies": ["timed_loss", "timed_loss_no_wait"],
            }
            for phase in PHASES
        },
    }


def _pin_keys(run_id: str) -> tuple[str, ...]:
    return (*_PIN_KEYS, "predecessor") if run_id in (SUCCESSOR_ID, V3_ID) else _PIN_KEYS


def mission_pin(config: Mapping[str, Any]) -> dict[str, Any]:
    return {name: config[name] for name in _pin_keys(config["run_id"])}


def validate_selector(mission: Mapping[str, Any], config: Mapping[str, Any]) -> bool:
    """Reject missing or mixed opt-ins before entering either validation path."""
    if not monitored_registry(mission):
        if {
            "resource_mode",
            "bounded_attempt",
            "lifecycle",
            "transport",
        } & config.keys():
            raise RunAdmissionError("P05A monitored config has no matching mission pin")
        return False
    run_id = config.get("run_id")
    selection = mission["monitored_admissions"]
    if (
        not isinstance(run_id, str)
        or run_id not in selection
        or not set(_pin_keys(run_id)) <= config.keys()
        or mission_pin(config) != selection[run_id]
    ):
        raise RunAdmissionError("P05A monitored selector or mission pointer differs")
    return True


def validate_workload(config: Mapping[str, Any], spec: Mapping[str, Any]) -> str:
    """Check every numeric field, graph, model, control and ordered phase input."""
    try:
        first = config["timing_work"]["generation"]
        source = first["source_revision"]
        if not isinstance(source, str):
            raise ValueError("invalid monitored revision")
        expected = config_body(spec, source, predecessor=config.get("predecessor"))
        for phase in PHASES:
            expected["timing_work"][phase]["execution_sha256"] = first[
                "execution_sha256"
            ]
        expected["memory_preflight"] = config["memory_preflight"]
        if digest(config) != digest(expected):
            raise ValueError("monitored identity or resources differ")
    except (KeyError, ValueError, TypeError) as exc:
        raise RunAdmissionError(
            "P05A workload differs from the bounded timing contract"
        ) from exc
    return source


def _predecessor_input(value: object, run_id: str = SUCCESSOR_ID) -> RunInput:
    path = V3_PREDECESSOR if run_id == V3_ID else PREDECESSOR
    if (
        run_id not in (SUCCESSOR_ID, V3_ID)
        or not isinstance(value, Mapping)
        or set(value) != {"path", "sha256"}
        or value["path"] != path.as_posix()
        or not isinstance(value["sha256"], str)
        or re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is None
    ):
        raise RunAdmissionError("P05A successor must pin its exact predecessor receipt")
    if run_id == V3_ID and value["sha256"] != V3_PREDECESSOR_SHA256:
        raise RunAdmissionError("P05A failed predecessor receipt digest differs")
    return RunInput(path.as_posix(), value["sha256"])


def _admission_at(repo: Path, revision: str) -> dict[str, Any]:
    """Read an immutable admission from its exact ancestral commit."""
    if _git(repo, "merge-base", revision, "HEAD").strip() != revision:
        raise RunAdmissionError("P05A timing admission is outside review ancestry")
    original = json.loads(_git(repo, "show", f"{revision}:{P05A_MISSION_REL}"))
    if not isinstance(original, dict):
        raise RunAdmissionError("P05A timing registry is invalid")
    return original


def original_admission(repo: Path) -> dict[str, Any]:
    return _admission_at(repo, ORIGINAL_ADMISSION)


def v2_admission(repo: Path) -> dict[str, Any]:
    return _admission_at(repo, V2_ADMISSION)


def verify_successor_predecessor(
    repo: Path, predecessor: object, *, check_archive: bool = True
) -> None:
    """Check the settled v1 interruption retained by v2."""
    _verify_predecessor(repo, predecessor, SUCCESSOR_ID, check_archive)


def verify_failed_predecessor(
    repo: Path, predecessor: object, *, check_archive: bool = True
) -> None:
    """Check the settled v2 failure retained by v3."""
    _verify_predecessor(repo, predecessor, V3_ID, check_archive)


def _verify_predecessor(
    repo: Path, predecessor: object, run_id: str, check_archive: bool
) -> None:
    locked = _predecessor_input(predecessor, run_id)
    failed = run_id == V3_ID
    record = _duplicate_safe_json(_verified_input_file(repo, locked))
    original = v2_admission(repo) if failed else original_admission(repo)
    prior = SUCCESSOR_ID if failed else TIMING_ID
    status = "failed" if failed else "interrupted"
    inputs = original["run_admissions"][prior]["inputs"]
    expected = {
        "schema_version": f"planar.paths.p05a.{status}_predecessor.v1",
        "run_id": prior,
        "identity": {
            "source_revision": V2_ADMISSION if failed else ORIGINAL_ADMISSION,
            "campaign_id": f"{P05A_RESULT_PARENT.name}/{prior}",
            "config_digest": inputs["config"]["sha256"],
            "bank_digest": inputs["bank"]["sha256"],
            "task_digest": inputs["task"]["sha256"],
        },
        "attempt_id": "attempt_0001",
        "status": status,
        "cpu_microseconds": 124_809_852 if failed else 505_667_569,
        "published_shards": 0,
        "replay_attempts": 0,
        "sealed_readbacks": 0,
    }
    files = {
        "resume.json": "ledger_sha256",
        P05A_ATTEMPT_JOURNAL: "attempt_journal_sha256",
    }
    if (
        not isinstance(record, Mapping)
        or digest({field: record.get(field) for field in expected}) != digest(expected)
        or any(
            not isinstance(record.get(field), str)
            or re.fullmatch(r"[0-9a-f]{64}", record[field]) is None
            for field in files.values()
        )
    ):
        raise RunAdmissionError("P05A predecessor custody record differs")
    if not check_archive:
        return
    root = repo / P05A_RESULT_PARENT / prior
    _assert_no_symlink_components(repo, root, label="P05A historical timing archive")
    if not root.is_dir() or os.path.lexists(root / "manifest.json"):
        raise RunAdmissionError(
            "P05A predecessor archive differs from its settled state"
        )
    for name, field in files.items():
        path = root / name
        _assert_no_symlink_components(
            repo, path, label="P05A historical timing custody"
        )
        if (
            not path.is_file()
            or path.stat().st_nlink != 1
            or sha256_file(path, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
            != record[field]
        ):
            raise RunAdmissionError("P05A predecessor custody bytes differ")
    if any(
        os.path.lexists(root / path)
        for path in original["run_admissions"][prior]["expected_shards"].values()
    ):
        raise RunAdmissionError(
            "P05A predecessor archive has unexpected published shards"
        )


def _check_historical_admission(
    repo: Path, mission: Mapping[str, Any], run_id: str, original: Mapping[str, Any]
) -> None:
    for field in ("run_admissions", "monitored_admissions"):
        if mission[field].get(run_id) != original[field][run_id]:
            raise RunAdmissionError("P05A historical timing admission or pin differs")
    inputs = original["run_admissions"][run_id]["inputs"]
    pin = original["monitored_admissions"][run_id]
    prior = _duplicate_safe_json(
        _verified_input_file(repo, RunInput(**inputs["config"]))
    )
    for item in (
        pin["authorization"],
        pin["memory_preflight"],
        prior["clock_adoption"],
    ):
        _verified_input_file(repo, RunInput(**item))


def verify_monitored_scope(
    repo: Path,
    mission: Mapping[str, Any],
    config: Mapping[str, Any],
    *,
    read_only: bool = False,
) -> None:
    if validate_selector(mission, config):
        run_id = config["run_id"]
        if run_id != V3_ID and not read_only:
            raise RunAdmissionError(
                "P05A previous timing is historical and cannot restart"
            )
        _check_historical_admission(repo, mission, TIMING_ID, original_admission(repo))
        if run_id in (SUCCESSOR_ID, V3_ID):
            previous = v2_admission(repo)
            _check_historical_admission(repo, mission, SUCCESSOR_ID, previous)
            verify_successor_predecessor(
                repo,
                previous["monitored_admissions"][SUCCESSOR_ID]["predecessor"],
                check_archive=not read_only,
            )
        if run_id == V3_ID:
            verify_failed_predecessor(
                repo, config.get("predecessor"), check_archive=not read_only
            )
        source = validate_workload(config, budget(repo, run_id))
        _verified_input_file(
            repo,
            RunInput(
                **pointer(
                    authorization_path(run_id),
                    authorization(
                        source, run_id, predecessor=config.get("predecessor")
                    ),
                )
            ),
        )
