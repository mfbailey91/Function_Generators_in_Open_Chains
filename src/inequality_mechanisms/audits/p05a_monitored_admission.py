"""Scope the observed-memory exception to one exact P05A timing diagnostic."""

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
TIMING_IDS = frozenset({TIMING_ID, SUCCESSOR_ID})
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
    if run_id == SUCCESSOR_ID:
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
    if run_id == SUCCESSOR_ID:
        locked = _predecessor_input(predecessor)
        return {
            "schema_version": "planar.paths.p05a.timing_authorization.v1",
            "owner_instruction": "Authorize the one bounded successor run",
            "instruction_date": "2026-12-18",
            "provenance": (
                "Owner confirmation in Codex of one new 65/32/512 timing diagnostic "
                "on the local Mac, 18 aggregate CPU-hours, 24 wall-hours, "
                "zero retries, and acceptance that sampled memory can miss "
                "transient peaks."
            ),
            "applied_scope": (
                "Only the separate successor after the interrupted original attempt. "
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
    """Keep the original pin for custody, admitting at most its exact successor."""
    if "monitored_admissions" not in mission:
        return False
    selection = mission["monitored_admissions"]
    roster = mission.get("run_admissions")
    if (
        mission.get("launch_authorization") != "explicit_registered_admissions"
        or "memory_qualifications" in mission
        or not isinstance(roster, Mapping)
        or not isinstance(selection, Mapping)
        or set(selection) not in ({TIMING_ID}, TIMING_IDS)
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
    if SUCCESSOR_ID in selection:
        _predecessor_input(selection[SUCCESSOR_ID]["predecessor"])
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
        **({"predecessor": predecessor} if run_id == SUCCESSOR_ID else {}),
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
    return (*_PIN_KEYS, "predecessor") if run_id == SUCCESSOR_ID else _PIN_KEYS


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


def _predecessor_input(value: object) -> RunInput:
    if (
        not isinstance(value, Mapping)
        or set(value) != {"path", "sha256"}
        or value["path"] != PREDECESSOR.as_posix()
        or not isinstance(value["sha256"], str)
        or re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is None
    ):
        raise RunAdmissionError("P05A successor must pin its exact predecessor receipt")
    return RunInput(PREDECESSOR.as_posix(), value["sha256"])


def original_admission(repo: Path) -> dict[str, Any]:
    """Read the original admission from its exact ancestral commit."""
    if (
        _git(repo, "merge-base", ORIGINAL_ADMISSION, "HEAD").strip()
        != ORIGINAL_ADMISSION
    ):
        raise RunAdmissionError(
            "P05A original timing admission is outside review ancestry"
        )
    original = json.loads(
        _git(repo, "show", f"{ORIGINAL_ADMISSION}:{P05A_MISSION_REL}")
    )
    if not isinstance(original, dict):
        raise RunAdmissionError("P05A original timing registry is invalid")
    return original


def verify_successor_predecessor(
    repo: Path, predecessor: object, *, check_archive: bool = True
) -> None:
    """Check the retained custody record and, for live work, its exact local files."""
    locked = _predecessor_input(predecessor)
    record = _duplicate_safe_json(_verified_input_file(repo, locked))
    original = original_admission(repo)
    inputs = original["run_admissions"][TIMING_ID]["inputs"]
    expected = {
        "schema_version": "planar.paths.p05a.interrupted_predecessor.v1",
        "run_id": TIMING_ID,
        "identity": {
            "source_revision": ORIGINAL_ADMISSION,
            "campaign_id": f"{P05A_RESULT_PARENT.name}/{TIMING_ID}",
            "config_digest": inputs["config"]["sha256"],
            "bank_digest": inputs["bank"]["sha256"],
            "task_digest": inputs["task"]["sha256"],
        },
        "attempt_id": "attempt_0001",
        "status": "interrupted",
        "cpu_microseconds": 505_667_569,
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
        raise RunAdmissionError("P05A original interrupted custody record differs")
    if not check_archive:
        return
    root = repo / P05A_RESULT_PARENT / TIMING_ID
    _assert_no_symlink_components(repo, root, label="P05A original timing archive")
    if not root.is_dir() or os.path.lexists(root / "manifest.json"):
        raise RunAdmissionError(
            "P05A original archive differs from its interrupted state"
        )
    for name, field in files.items():
        path = root / name
        _assert_no_symlink_components(repo, path, label="P05A original timing custody")
        if (
            not path.is_file()
            or path.stat().st_nlink != 1
            or sha256_file(path, max_bytes=MAX_PRODUCTION_METADATA_BYTES)
            != record[field]
        ):
            raise RunAdmissionError("P05A original interrupted custody bytes differ")
    if any(
        os.path.lexists(root / path)
        for path in original["run_admissions"][TIMING_ID]["expected_shards"].values()
    ):
        raise RunAdmissionError("P05A original archive has unexpected published shards")


def verify_monitored_scope(
    repo: Path,
    mission: Mapping[str, Any],
    config: Mapping[str, Any],
    *,
    read_only: bool = False,
) -> None:
    if validate_selector(mission, config):
        run_id = config["run_id"]
        if run_id == TIMING_ID:
            if not read_only:
                raise RunAdmissionError(
                    "P05A original timing is historical and cannot restart"
                )
            original = original_admission(repo)
            if any(
                mission[field][TIMING_ID] != original[field][TIMING_ID]
                for field in ("run_admissions", "monitored_admissions")
            ):
                raise RunAdmissionError("P05A original timing admission or pin differs")
        else:
            verify_successor_predecessor(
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
