"""Scope the observed-memory exception to one exact P05A timing diagnostic."""

from __future__ import annotations

import hashlib
import json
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
    P05A_MISSION_REL,
    _duplicate_safe_json,
)

MODE = "monitored_timing_once_v1"
TIMING_ID = "p05a_probe_timing_v1"
PLAN = P05A_MISSION_REL.parent
ADMISSIONS = PLAN / "admissions"
BUDGET = RunInput(
    (PLAN / "bounded_attempt.json").as_posix(),
    "4a628b3e74c5d072b922b2c959b2e08f91b59b5d547c0a6fa75a56fcf5d77596",
)
CLOCK = ADMISSIONS / f"{TIMING_ID}_clock.json"
MEMORY = ADMISSIONS / f"{TIMING_ID}_memory.json"
AUTHORIZATION = ADMISSIONS / f"{TIMING_ID}_authorization.json"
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


def encoded(document: Mapping[str, Any]) -> bytes:
    return (
        json.dumps(document, indent=2, sort_keys=True, allow_nan=False) + "\n"
    ).encode()


def pointer(path: Path, document: Mapping[str, Any]) -> dict[str, str]:
    return {
        "path": path.as_posix(),
        "sha256": hashlib.sha256(encoded(document)).hexdigest(),
    }


def budget(repo: Path) -> dict[str, Any]:
    """The supplied proposal is immutable and confers no authority on its own."""
    payload = _duplicate_safe_json(_verified_input_file(repo, BUDGET))
    if not isinstance(payload, dict) or payload.get("resource_mode") != MODE:
        raise RunAdmissionError("P05A monitored proposal differs")
    return payload


def authorization(source: str) -> dict[str, Any]:
    """Keep the owner's instruction distinct from the scope applied here."""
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
    """A monitored entry is exclusive and cannot coexist with a static proof."""
    if "monitored_admissions" not in mission:
        return False
    selection = mission["monitored_admissions"]
    roster = mission["run_admissions"]
    if (
        mission.get("launch_authorization") != "explicit_registered_admissions"
        or "memory_qualifications" in mission
        or not isinstance(selection, Mapping)
        or set(selection) != {TIMING_ID}
        or not isinstance(selection[TIMING_ID], Mapping)
        or set(selection[TIMING_ID]) != set(_PIN_KEYS)
        or selection[TIMING_ID]["resource_mode"] != MODE
        or selection[TIMING_ID]["bounded_attempt"] != asdict(BUDGET)
        or not isinstance(roster.get(TIMING_ID), Mapping)
        or roster[TIMING_ID].get("status") != "admitted"
        or any(
            not isinstance(row, Mapping)
            or set(row) != {"status", "reason"}
            or row["status"] != "reserved"
            or not isinstance(row["reason"], str)
            or not row["reason"].strip()
            for name, row in roster.items()
            if name != TIMING_ID
        )
    ):
        raise RunAdmissionError(
            "P05A requires a sole positively pinned monitored timing admission"
        )
    return True


def config_body(spec: Mapping[str, Any], source: str) -> dict[str, Any]:
    """Build the complete workload before the derived runtime and memory digests."""
    run = spec["run"]
    return {
        **run,
        "schema_version": "planar.paths.run_config.p05a.v1",
        "status": "admitted",
        "protocol_sha256": spec["protocol"]["sha256"],
        "bounded_attempt": asdict(BUDGET),
        "authorization": pointer(AUTHORIZATION, authorization(source)),
        "clock_adoption": pointer(CLOCK, spec["clock_record_on_adoption"]),
        **{name: spec[name] for name in _CONFIG_KEYS},
        "timing_work": {
            phase: {
                **spec["per_phase_work_template"],
                "run_id": TIMING_ID,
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


def mission_pin(config: Mapping[str, Any]) -> dict[str, Any]:
    return {name: config[name] for name in _PIN_KEYS}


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
    if (
        config.get("run_id") != TIMING_ID
        or not set(_PIN_KEYS) <= config.keys()
        or mission_pin(config) != mission["monitored_admissions"][TIMING_ID]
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
        expected = config_body(spec, source)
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


def verify_monitored_scope(
    repo: Path, mission: Mapping[str, Any], config: Mapping[str, Any]
) -> None:
    if validate_selector(mission, config):
        source = validate_workload(config, budget(repo))
        _verified_input_file(
            repo, RunInput(**pointer(AUTHORIZATION, authorization(source)))
        )
