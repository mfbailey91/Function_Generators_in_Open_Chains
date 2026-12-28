"""Preserve all timing attempts and admit only the approved spatial diagnostic."""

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
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_CEILING_BYTES,
    SPATIAL_STOP_BYTES,
    V6_WALL_RESERVE_SECONDS,
    monitored_timing_caps,
    v6_sampling_policy,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_ID as SPATIAL_ID,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V5_ID as V5_ID,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    V6_ID as V6_ID,
)

MODE = "monitored_timing_once_v1"
TIMING_ID = "p05a_probe_timing_v1"
SUCCESSOR_ID = "p05a_probe_timing_v2"
V3_ID = "p05a_probe_timing_v3"
V4_ID = "p05a_probe_timing_v4"
_TIMING_ORDER = (TIMING_ID, SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID)
TIMING_IDS = frozenset(_TIMING_ORDER)
SPATIAL_MODE = "monitored_spatial_once_v1"
MONITORED_IDS = TIMING_IDS | {SPATIAL_ID}
SPATIAL_BASELINE = "84a803f00ee0ce22acb70d1b0998119c731fd78d"
V5_ADMISSION = "236e76badcb8cc2d2e41a5fdab44beec85c29c9a"
V4_ADMISSION = "f449f27e061a93c9cca5c3406df31a441c50038f"
V3_ADMISSION = "b1d50e123b5c1274f2988fa803aa2d6be65f16a6"
V2_ADMISSION = "b22c871d881a84d0e2797224bbbd804cecf603d6"
ORIGINAL_ADMISSION = "d82db1e473fd0c2796bbadc38c29266eb651db97"
PLAN = P05A_MISSION_REL.parent
ADMISSIONS = PLAN / "admissions"
RESOURCE_PLAN = PLAN / "resource_plan.json"
BUDGET = RunInput(
    (PLAN / "bounded_attempt.json").as_posix(),
    "4a628b3e74c5d072b922b2c959b2e08f91b59b5d547c0a6fa75a56fcf5d77596",
)
SPATIAL_BUDGET = RunInput(
    (PLAN / "spatial_v1/admission.draft.json").as_posix(),
    "0a97468dd190a1a6e9968fbf95851c85a00b5e0fe73fe8e592d0e069b2b2ec52",
)
SPATIAL_GEOMETRY = ADMISSIONS / f"{SPATIAL_ID}_geometry.json"
SPATIAL_QUALIFICATION = ADMISSIONS / f"{SPATIAL_ID}_qualification.json"
CLOCK = ADMISSIONS / f"{TIMING_ID}_clock.json"
MEMORY = ADMISSIONS / f"{TIMING_ID}_memory.json"
AUTHORIZATION = ADMISSIONS / f"{TIMING_ID}_authorization.json"
PREDECESSOR = ADMISSIONS / f"{SUCCESSOR_ID}_predecessor.json"
V3_PREDECESSOR = ADMISSIONS / f"{V3_ID}_predecessor.json"
V4_PREDECESSOR = ADMISSIONS / f"{V4_ID}_predecessor.json"
V5_PREDECESSOR = ADMISSIONS / f"{V5_ID}_predecessor.json"
V6_PREDECESSOR = ADMISSIONS / f"{V6_ID}_predecessor.json"
# Reconstructed from the frozen timing_successor terminal status, archive
# inventory and authority receipts. A new admission cannot rewrite that charge.
V3_PREDECESSOR_SHA256 = (
    "1d13ae60f1642bdf3692d10a9e63753da09fcc5ffb14c97408f3974129974158"
)
V4_PREDECESSOR_SHA256 = (
    "b03afe8377f9ec3cae8c5829d5eff6601c62dc39757afea91abf5099b3b1830f"
)
V5_PREDECESSOR_SHA256 = (
    "003ea946e57f934a43ed30cf41593e5ade761cefa5012eaf3b3432f6baa53018"
)
# V5 published both generation shards before replay stopped. Its independent
# review packet fixes two debits and the exact incomplete archive.
V6_PREDECESSOR_SHA256 = (
    "161ea4dd08dc8ada3de71fb16bb98516a93d328370409f1c820aef612c405d13"
)
V5_GENERATION_US = 51_498_733_212
V5_REPLAY_US = 49_030_127_577
_PREDECESSOR_PINS = {
    SUCCESSOR_ID: (PREDECESSOR, None, TIMING_ID, ORIGINAL_ADMISSION, 505_667_569),
    V3_ID: (
        V3_PREDECESSOR,
        V3_PREDECESSOR_SHA256,
        SUCCESSOR_ID,
        V2_ADMISSION,
        124_809_852,
    ),
    V4_ID: (V4_PREDECESSOR, V4_PREDECESSOR_SHA256, V3_ID, V3_ADMISSION, 165_218_479),
    V5_ID: (
        V5_PREDECESSOR,
        V5_PREDECESSOR_SHA256,
        V4_ID,
        V4_ADMISSION,
        18_116_816_865,
    ),
    V6_ID: (
        V6_PREDECESSOR,
        V6_PREDECESSOR_SHA256,
        V5_ID,
        V5_ADMISSION,
        V5_GENERATION_US + V5_REPLAY_US,
    ),
}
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


def mode_for(run_id: str) -> str:
    if run_id == SPATIAL_ID:
        return SPATIAL_MODE
    if run_id not in TIMING_IDS:
        raise RunAdmissionError("P05A requires an exact monitored ID")
    return MODE


def clock_path(run_id: str) -> Path:
    return _admission_path(run_id, "clock")


def memory_path(run_id: str) -> Path:
    return _admission_path(run_id, "memory")


def authorization_path(run_id: str) -> Path:
    return _admission_path(run_id, "authorization")


def _admission_path(run_id: str, record: str) -> Path:
    mode_for(run_id)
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


def _approved_budget(run_id: str) -> dict[str, Any]:
    if run_id not in (V5_ID, V6_ID, SPATIAL_ID):
        raise RunAdmissionError("P05A phase-specific budget is unavailable")
    caps = monitored_timing_caps(run_id)
    return {
        "max_cpu_seconds": caps.aggregate_cpu_seconds,
        "max_wall_seconds": caps.wall_seconds,
        "max_total_seconds_including_handoffs": caps.wall_seconds,
        "phase_budgets": {
            role: asdict(caps.phase(role)) for role in (*PHASES, "verify")
        },
        "handoff_cpu_seconds": caps.handoff_cpu_seconds,
        "handoff_wall_seconds": caps.handoff_wall_seconds,
        **(
            {
                "phase_wall_termination_reserve_seconds": V6_WALL_RESERVE_SECONDS,
                **v6_sampling_policy(),
            }
            if run_id in (V6_ID, SPATIAL_ID)
            else {}
        ),
        **(
            {
                "observed_ceiling_bytes": SPATIAL_CEILING_BYTES,
                "observed_early_stop_bytes": SPATIAL_STOP_BYTES,
                "reserve_bytes": SPATIAL_CEILING_BYTES - SPATIAL_STOP_BYTES,
                "memory_assurance": "observed_only",
                "numerical_retries": 0,
            }
            if run_id == SPATIAL_ID
            else {}
        ),
    }


def _apply_phase_budgets(payload: dict[str, Any]) -> None:
    run_id = payload["run"]["run_id"]
    caps = monitored_timing_caps(run_id)
    write = caps.generation
    payload["allowance"].update(
        generation_cpu_seconds=write.aggregate_cpu_seconds,
        replay_cpu_seconds=caps.independent_replay.aggregate_cpu_seconds,
    )
    payload["limits"].update(
        aggregate_cpu_seconds=write.aggregate_cpu_seconds,
        worker_cpu_seconds=write.worker_cpu_seconds,
        supervisor_cpu_seconds=write.supervisor_cpu_seconds,
        termination_margin_seconds=write.termination_margin_seconds,
    )
    payload["recovery_limits"]["cpu_microseconds"] = (
        write.aggregate_cpu_seconds + caps.independent_replay.aggregate_cpu_seconds
    ) * 1_000_000
    payload["worker_wall_seconds"] = {
        role: caps.phase(role).wall_seconds for role in PHASES
    }
    payload["sealed_verification"].update(
        cpu_seconds=caps.verify.aggregate_cpu_seconds,
        wall_seconds=caps.verify.wall_seconds,
    )
    lifecycle = payload["lifecycle"]
    for legacy in (
        "phase_wall_seconds",
        "per_invocation_worker_cpu_seconds",
        "per_invocation_supervision_cpu_seconds",
        "per_invocation_termination_reserve_cpu_seconds",
    ):
        del lifecycle[legacy]
    lifecycle.update(_approved_budget(run_id))


def budget(repo: Path, run_id: str = TIMING_ID) -> dict[str, Any]:
    """The supplied proposal is immutable and confers no authority on its own."""
    if run_id == SPATIAL_ID:
        from .p05a_spatial_admission import spatial_budget

        return spatial_budget(repo)
    payload = _duplicate_safe_json(_verified_input_file(repo, BUDGET))
    if (
        run_id not in TIMING_IDS
        or not isinstance(payload, dict)
        or payload.get("resource_mode") != MODE
    ):
        raise RunAdmissionError("P05A monitored proposal differs")
    if run_id in _PREDECESSOR_PINS:
        payload["run"]["run_id"] = run_id
        payload["destination"] = (P05A_RESULT_PARENT / run_id).as_posix()
        payload["clock_record_on_adoption"]["run_id"] = run_id
    if run_id in (V5_ID, V6_ID):
        _apply_phase_budgets(payload)
    return payload


def authorization(
    source: str,
    run_id: str = TIMING_ID,
    *,
    predecessor: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Keep the owner's instruction distinct from the scope applied here."""
    if run_id == SPATIAL_ID:
        if predecessor is not None:
            raise RunAdmissionError("P05A spatial scope has no timing predecessor")
        return {
            "schema_version": "planar.paths.p05a.spatial_authorization.v1",
            "owner_instruction": (
                "Approved. Qualify and admit Study A on PR #35, then launch one "
                "fresh 129/32/256 attempt with 80 CPU-hours, 100 elapsed hours, "
                "4 GiB monitored memory and zero retries. Continue through verified "
                "readback or a documented stop."
            ),
            "instruction_date": "2026-12-27",
            "provenance": "Owner approval in Codex of the Study A draft on PR #35.",
            "applied_scope": (
                "One generation, one independent replay, one sealed numerical "
                "readback and required offline verification. Include geometry "
                "preparation in handoff costs. Sampled memory may miss transient "
                "peaks. Stop at 3.5 GiB. No other scientific run is authorized."
            ),
            "reviewed_revision": SPATIAL_BASELINE,
            "run_id": run_id,
            "source_revision": source,
            "resource_mode": SPATIAL_MODE,
            "bounded_attempt": asdict(SPATIAL_BUDGET),
            "static_v3_qualified": False,
            "selected_ticks": 256,
            "approved_budget": _approved_budget(run_id),
        }
    if run_id in _PREDECESSOR_PINS:
        locked = _predecessor_input(predecessor, run_id)
        if run_id == V6_ID:
            return {
                "schema_version": "planar.paths.p05a.timing_authorization.v1",
                "owner_instruction": (
                    "Execute the attached P05A v6 plan on PR #35. Implement all five "
                    "corrective findings, qualify the revised monitoring and "
                    "accounting behavior, then automatically launch one fresh "
                    "full-size 65/32/512 diagnostic. I authorize the proposed "
                    "resource and monitoring "
                    "contract, including 64 CPU-hours, 80 elapsed hours and zero "
                    "retries. Continue through independent replay, sealed numerical "
                    "readback and offline verification. Return with 30/30 verified "
                    "rows or a documented terminal failure. No additional hardening "
                    "sprints or routine approval pauses."
                ),
                "instruction_date": "2026-12-21",
                "provenance": "Owner adopted P05A_V6_CODEX_PLAN.md in Codex.",
                "applied_scope": (
                    "One fresh 65/32/512 timing diagnostic on the original M4 Max. "
                    "One generation, one independent replay, one sealed numerical "
                    "readback and bounded offline verification. Zero retries. "
                    "Sampled RSS can miss transient peaks. Flag intervals over 2 s. "
                    "Stop above 5 s or above 10 s of flagged intervals per phase. "
                    "All other scientific runs remain reserved."
                ),
                "run_id": run_id,
                "source_revision": source,
                "resource_mode": MODE,
                "bounded_attempt": asdict(BUDGET),
                "predecessor": asdict(locked),
                "static_v3_qualified": False,
                "selected_ticks": 512,
                "approved_budget": _approved_budget(run_id),
            }
        if run_id == V5_ID:
            return {
                "schema_version": "planar.paths.p05a.timing_authorization.v1",
                "owner_instruction": (
                    "Approved. Run one fresh P05A 65/32/512 attempt on PR #35 with "
                    "the proposed phase limits, 64 CPU-hours, 80 wall-hours, and zero "
                    "retries. Monitor through verified readback or a documented stop. "
                    "Keep all other scientific runs reserved."
                ),
                "instruction_date": "2026-12-20",
                "provenance": (
                    "Owner confirmation in Codex after review of the v4 measurements "
                    "and the per-phase budget proposal."
                ),
                "applied_scope": (
                    "One fresh 65/32/512 attempt after the v4 worker CPU censor. One "
                    "generation, one independent replay and one sealed readback. Zero "
                    "retries. Original observed-memory and scientific limits."
                ),
                "run_id": run_id,
                "source_revision": source,
                "resource_mode": MODE,
                "bounded_attempt": asdict(BUDGET),
                "predecessor": asdict(locked),
                "static_v3_qualified": False,
                "selected_ticks": 512,
                "approved_budget": _approved_budget(run_id),
            }
        if run_id == V4_ID:
            return {
                "schema_version": "planar.paths.p05a.timing_authorization.v1",
                "owner_instruction": (
                    "After this fix I authorize another full size attempt"
                ),
                "instruction_date": "2026-12-19",
                "provenance": (
                    "Owner confirmation in Codex after review of the repaired "
                    "driver in P05A_v3_results.zip."
                ),
                "applied_scope": (
                    "Only the separate local 65/32/512 timing attempt after failed v3, "
                    "Adopted limits are 18 aggregate CPU-hours and 24 elapsed hours. "
                    "Observed-only sampled memory. One generation, one independent "
                    "replay, one sealed readback, zero numerical retries."
                ),
                "run_id": run_id,
                "source_revision": source,
                "resource_mode": MODE,
                "bounded_attempt": asdict(BUDGET),
                "predecessor": asdict(locked),
                "static_v3_qualified": False,
                "selected_ticks": 512,
            }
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
    return config.get("resource_mode") == MODE or (
        config.get("resource_mode") == SPATIAL_MODE
        and config.get("run_id") == SPATIAL_ID
    )


def monitored_registry(mission: Mapping[str, Any]) -> bool:
    """Spatial admission requires the complete, separate timing history."""
    if "monitored_admissions" not in mission:
        return False
    selection = mission["monitored_admissions"]
    roster = mission.get("run_admissions")
    if (
        mission.get("launch_authorization") != "explicit_registered_admissions"
        or "memory_qualifications" in mission
        or not isinstance(roster, Mapping)
        or not isinstance(selection, Mapping)
        or (
            set(selection) != MONITORED_IDS
            and set(selection) != set(_TIMING_ORDER[: len(selection)])
        )
        or not selection
        or any(
            not isinstance(pin, Mapping)
            or set(pin) != set(_pin_keys(run_id))
            or pin["resource_mode"] != mode_for(run_id)
            or pin["bounded_attempt"]
            != asdict(SPATIAL_BUDGET if run_id == SPATIAL_ID else BUDGET)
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
    for run_id in _PREDECESSOR_PINS:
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
    if run_id == SPATIAL_ID and spec.get("source_revision") != source:
        raise RunAdmissionError("P05A spatial work requires source-bound receipts")
    return {
        **run,
        "schema_version": "planar.paths.run_config.p05a.v1",
        "status": "admitted",
        "protocol_sha256": spec["protocol"]["sha256"],
        "bounded_attempt": asdict(SPATIAL_BUDGET if run_id == SPATIAL_ID else BUDGET),
        **(
            {name: spec[name] for name in ("geometry", "qualification", "preparation")}
            if run_id == SPATIAL_ID
            else {}
        ),
        "authorization": pointer(
            authorization_path(run_id),
            authorization(source, run_id, predecessor=predecessor),
        ),
        "clock_adoption": pointer(clock_path(run_id), spec["clock_record_on_adoption"]),
        **({"predecessor": predecessor} if run_id in _PREDECESSOR_PINS else {}),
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


def _registered_resources(
    repo: Path, config: dict[str, Any], config_lock: dict[str, str]
) -> dict[str, Any]:
    """Layer only the selected registration onto the immutable prior plan."""
    run_id = config["run_id"]
    spatial = run_id == SPATIAL_ID
    baseline = SPATIAL_BASELINE if spatial else V5_ADMISSION
    resources = json.loads(_git(repo, "show", f"{baseline}:{RESOURCE_PLAN}"))
    if not isinstance(resources, dict):
        raise RunAdmissionError("P05A resource plan is malformed")
    if spatial:
        if resources["registered_budget"]["run_id"] != V6_ID:
            raise RunAdmissionError("P05A requires the spent v6 timing registration")
        resources["v6_spent_timing_registration"] = resources["registered_budget"]
        resources["process_tree_rss_max_bytes"] = SPATIAL_CEILING_BYTES
    else:
        if run_id != V6_ID or resources["registered_budget"]["run_id"] != V5_ID:
            raise RunAdmissionError("P05A requires the spent v5 timing registration")
        resources["v5_spent_timing_registration"] = resources["registered_budget"]
        predecessor = next(
            row for row in resources["proposed_probes"] if row["run_id"] == V5_ID
        )
        resources["proposed_probes"].append({**predecessor, "run_id": run_id})
    resources.update(
        authorization="explicit_registered_admissions",
        registered_budget={
            "run_id": run_id,
            "resource_mode": mode_for(run_id),
            "config": config_lock,
            "bounded_attempt": asdict(SPATIAL_BUDGET if spatial else BUDGET),
            "static_v3_qualified": False,
            "allowance": config["allowance"],
            "lifecycle": config["lifecycle"],
            "sealed_verification": config["sealed_verification"],
        },
        replay_and_retry_allowance={
            "run_id": run_id,
            "replay_cpu_seconds": config["allowance"]["replay_cpu_seconds"],
            "retry_cpu_seconds": config["allowance"]["retry_cpu_seconds"],
        },
    )
    return resources


def _pin_keys(run_id: str) -> tuple[str, ...]:
    if run_id == SPATIAL_ID:
        return (*_PIN_KEYS, "geometry", "qualification")
    return (*_PIN_KEYS, "predecessor") if run_id in _PREDECESSOR_PINS else _PIN_KEYS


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
        if not isinstance(source, str) or (
            spec["run"]["run_id"] == SPATIAL_ID and source != spec["source_revision"]
        ):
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
    if run_id not in _PREDECESSOR_PINS:
        raise RunAdmissionError("P05A successor must pin its exact predecessor receipt")
    path, expected_digest, _, _, _ = _PREDECESSOR_PINS[run_id]
    if (
        not isinstance(value, Mapping)
        or set(value) != {"path", "sha256"}
        or value["path"] != path.as_posix()
        or not isinstance(value["sha256"], str)
        or re.fullmatch(r"[0-9a-f]{64}", value["sha256"]) is None
    ):
        raise RunAdmissionError("P05A successor must pin its exact predecessor receipt")
    if expected_digest is not None and value["sha256"] != expected_digest:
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


def v3_admission(repo: Path) -> dict[str, Any]:
    return _admission_at(repo, V3_ADMISSION)


def v4_admission(repo: Path) -> dict[str, Any]:
    return _admission_at(repo, V4_ADMISSION)


def v5_admission(repo: Path) -> dict[str, Any]:
    return _admission_at(repo, V5_ADMISSION)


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
    repo: Path,
    predecessor: object,
    run_id: str,
    check_archive: bool,
    *,
    separate_custody: bool = False,
) -> None:
    locked = _predecessor_input(predecessor, run_id)
    _, _, prior, revision, charge = _PREDECESSOR_PINS[run_id]
    record = _duplicate_safe_json(_verified_input_file(repo, locked))
    if prior == V5_ID:
        _verify_replay_censor(repo, record, check_archive=check_archive)
        return
    read_admission = {
        TIMING_ID: original_admission,
        SUCCESSOR_ID: v2_admission,
        V3_ID: v3_admission,
        V4_ID: v4_admission,
    }
    original = read_admission[prior](repo)
    status = "interrupted" if prior in (TIMING_ID, V4_ID) else "failed"
    disposition = "censored" if prior == V4_ID else status
    inputs = original["run_admissions"][prior]["inputs"]
    expected = {
        "schema_version": f"planar.paths.p05a.{disposition}_predecessor.v1",
        "run_id": prior,
        "identity": {
            "source_revision": revision,
            "campaign_id": f"{P05A_RESULT_PARENT.name}/{prior}",
            "config_digest": inputs["config"]["sha256"],
            "bank_digest": inputs["bank"]["sha256"],
            "task_digest": inputs["task"]["sha256"],
        },
        "attempt_id": "attempt_0001",
        "status": status,
        "cpu_microseconds": charge,
        "published_shards": 0,
        "replay_attempts": 0,
        "sealed_readbacks": 0,
    }
    if prior == V4_ID:
        expected.update(outer_status="censored", outer_stop="worker_cpu")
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
    archive_repo = repo
    if separate_custody:
        from ..experiments.planar_paths.p05a_successor_custody import (
            historical_timing_repo,
        )

        archive_repo = historical_timing_repo(prior)
    root = archive_repo / P05A_RESULT_PARENT / prior
    _assert_no_symlink_components(
        archive_repo, root, label="P05A historical timing archive"
    )
    if not root.is_dir() or os.path.lexists(root / "manifest.json"):
        raise RunAdmissionError(
            "P05A predecessor archive differs from its settled state"
        )
    for name, field in files.items():
        path = root / name
        _assert_no_symlink_components(
            archive_repo, path, label="P05A historical timing custody"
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


def _verify_replay_censor(
    repo: Path, record: Mapping[str, Any], *, check_archive: bool
) -> None:
    """Require both original debits and only the two signed generation files."""
    inputs = v5_admission(repo)["run_admissions"][V5_ID]["inputs"]
    expected = {
        "source_revision": V5_ADMISSION,
        "campaign_id": f"{P05A_RESULT_PARENT.name}/{V5_ID}",
        "config_digest": inputs["config"]["sha256"],
        "bank_digest": inputs["bank"]["sha256"],
        "task_digest": inputs["task"]["sha256"],
    }
    if (
        not isinstance(record, Mapping)
        or pointer(V6_PREDECESSOR, record)["sha256"] != V6_PREDECESSOR_SHA256
        or record["identity"] != expected
        or record["run_id"] != V5_ID
        or record["outer_stop"] != "observer_gap"
        or record["phase_settlements"]["generation"]["cpu_microseconds"]
        != V5_GENERATION_US
        or record["phase_settlements"]["independent_replay"]["cpu_microseconds"]
        != V5_REPLAY_US
        or set(record["shard_sha256"]) != {"generation/primary", "generation/timed"}
    ):
        raise RunAdmissionError("P05A v5 replay censor record differs")
    if check_archive:
        from ..experiments.planar_paths.p05a_successor_custody import (
            _settled_predecessor,
        )

        # The partial archive remains at its original physical checkout. A
        # copy in the launch tree cannot pass the signed inode checks.
        if _settled_predecessor(repo, V5_ID) != record:
            raise RunAdmissionError("P05A v5 live replay custody differs")


def _check_v5_locks(mission: Mapping[str, Any], previous: Mapping[str, Any]) -> None:
    # Match each lock entry even if the count remains 36.
    if any(
        mission.get(field) != previous[field]
        for field in ("frozen_contracts", "protected_roots")
    ):
        raise RunAdmissionError("P05A predecessor lock roster changed since v5")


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
        if run_id == SPATIAL_ID:
            from .p05a_spatial_admission import verify_spatial_scope

            verify_spatial_scope(repo, mission, config, read_only=read_only)
            return
        if not read_only:
            raise RunAdmissionError(
                "P05A previous timing is historical and cannot restart"
            )
        _check_historical_admission(repo, mission, TIMING_ID, original_admission(repo))
        for successor in _TIMING_ORDER[1 : _TIMING_ORDER.index(run_id) + 1]:
            pin = mission["monitored_admissions"][successor]
            if successor == SUCCESSOR_ID:
                _check_historical_admission(
                    repo, mission, successor, v2_admission(repo)
                )
            elif successor == V3_ID:
                _check_historical_admission(
                    repo, mission, successor, v3_admission(repo)
                )
            elif successor == V4_ID:
                _check_historical_admission(
                    repo, mission, successor, v4_admission(repo)
                )
            elif successor == V5_ID:
                previous = v5_admission(repo)
                _check_v5_locks(mission, previous)
                _check_historical_admission(repo, mission, successor, previous)
            _verify_predecessor(
                repo,
                pin["predecessor"],
                successor,
                check_archive=not read_only,
                separate_custody=run_id in (V5_ID, V6_ID),
            )
        source = validate_workload(config, budget(repo, run_id))
        if run_id == V6_ID and SPATIAL_ID in mission["monitored_admissions"]:
            _check_historical_admission(
                repo, mission, V6_ID, _admission_at(repo, SPATIAL_BASELINE)
            )
        elif run_id == V6_ID:
            lock = mission["run_admissions"][run_id]["inputs"]["config"]
            plan = _registered_resources(repo, dict(config), lock)
            _verified_input_file(repo, RunInput(**pointer(RESOURCE_PLAN, plan)))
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
