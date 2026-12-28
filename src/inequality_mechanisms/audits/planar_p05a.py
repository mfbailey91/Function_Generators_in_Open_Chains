"""Versioned candidate registry. Every production entry uses the common guard."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any
from unicodedata import normalize

from inequality_mechanisms.audits.p05a_memory import (
    DIAGNOSTIC_MEMORY_SCHEMA,
    PROCESS_TREE_CEILING,
    verified_historical_dimensions,
)
from inequality_mechanisms.audits.p05a_monitored_admission import (
    SPATIAL_ID,
    SPATIAL_MODE,
    SUCCESSOR_ID,
    TIMING_IDS,
    V3_ID,
    V4_ID,
    V5_ID,
    V6_ID,
    clock_path,
    is_monitored,
    memory_path,
    monitored_registry,
    verify_monitored_scope,
)
from inequality_mechanisms.audits.p05a_qualification import (
    DIAGNOSTIC_SHAPES,
    PHASES,
    DiagnosticDesign,
    digest,
    verify_diagnostic_memory,
)
from inequality_mechanisms.audits.planar_paths import (
    PLANAR_MISSION_BRANCH,
    PlanarRunAdmission,
    RunAdmissionError,
    RunInput,
    _committed_file,
    _input_lock,
    _shards,
    _verified_input_file,
)
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_ATTEMPT_JOURNAL,
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
    PLANAR_MISSION_REL,
    PLANAR_RESULT_PARENT,
    CampaignInputs,
    FreshGenerationPlan,
    ProductionIdentity,
    ProductionPathError,
    ProductionSourceError,
    ResumeGenerationPlan,
    _duplicate_safe_json,
    _git,
    load_mission_registry,
    preflight_fresh_generation,
    preflight_resume_generation,
)
from inequality_mechanisms.experiments.planar_paths.loss_study import (
    StreamedTiming,
    nominal_loss_model,
)
from inequality_mechanisms.experiments.planar_paths.p05a_monitored_caps import (
    SPATIAL_CEILING_BYTES,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_REL,
    P05A_PROTOCOL_SHA256,
    P05A_STUDY_ID,
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerificationLimits,
)
from inequality_mechanisms.experiments.planar_paths.p05a_work import TimingWorkContract
from inequality_mechanisms.experiments.planar_paths.protocol import (
    _PROTOCOL_SHA256,
    PLANAR_PROTOCOL_REL,
    PLANAR_STUDY_ID,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import BANK_REL
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    PhaseBBudgetError,
)
from inequality_mechanisms.experiments.v4.span_controlled_atlas_config import (
    FROZEN_V3_6D_REGISTRY_REL,
)

P05A_CONFIG_SCHEMA = "planar.paths.run_config.p05a.v1"
P05A_REVIEWED_COMMIT = "2779579936c7fda384468a4cbb0ee282b91a5ead"
_P05A_RESULTS_TREE = "1eff6f8f10f18c8e2692cc33848dd98d48464b96"
_RESERVED = {
    "launch",
    "resources",
    "launch.json",
    "resource.jsonl",
    P05A_ATTEMPT_JOURNAL,
    "resume.json",
    "manifest.json",
    ".v4_pending",
}
_PILOTS = {name: list(shape) for name, shape in DIAGNOSTIC_SHAPES.items()}
_RUNS = {
    *_PILOTS,
    "p05a_calibration_v1",
    "p05a_deterministic_v1",
    "p05a_review_v1",
} - {SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID}

P05A_SOFTWARE_QUALIFICATION_ID = "p05a_software_qualification_v1"
P05A_SOFTWARE_QUALIFICATION_SCOPE = "software_qualification"
P05A_SOFTWARE_QUALIFICATION_SHAPE = (5, 4, 16)
P05A_DIAGNOSTIC_SHARDS = {
    f"{phase}/{kind}": f"batches/{phase}/{kind}.json"
    for phase in PHASES
    for kind in ("primary", "timed")
}
P05A_SOFTWARE_QUALIFICATION_SHARDS = P05A_DIAGNOSTIC_SHARDS
_SOFTWARE_AUTHORIZATION = "explicit_registered_software_qualification"
_DIAGNOSTIC_TASK = ("span_j1_175_j2_175", "application", "application_000")


def _candidate_shards(raw: Any) -> tuple[tuple[str, str], ...]:
    """Reject name collisions even on case-insensitive, normalization-folding disks."""
    shards = _shards(raw)
    names: set[str] = set()
    paths: set[Path] = set()
    for key, value in shards:
        name = normalize("NFC", key).casefold()
        path = Path(normalize("NFC", value).casefold())
        if name in _RESERVED or _RESERVED.intersection(path.parts):
            raise RunAdmissionError("P05A shard ID or path is reserved metadata")
        if name in names or any(
            path == prior or path in prior.parents or prior in path.parents
            for prior in paths
        ):
            raise RunAdmissionError("P05A shard identifiers or paths physically alias")
        names.add(name)
        paths.add(path)
    return shards


def inspect_p05a_run(repo_root: Path, run_id: str) -> PlanarRunAdmission:
    """Read and validate one exact candidate admission without mutation."""
    repo = repo_root.expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    payload = _duplicate_safe_json(registry.mission_path)
    roots = {Path(root).name: root for root in registry.result_roots}
    admissions = payload["run_admissions"]
    flags = payload.get("launch_authorization")
    software_only = flags == _SOFTWARE_AUTHORIZATION
    roster = _RUNS | {P05A_SOFTWARE_QUALIFICATION_ID} if software_only else _RUNS
    monitored = monitored_registry(payload)
    # Historical manifests predate later successors. Later roots are
    # valid only in order, with a reservation or a registered monitor pin.
    for successor in (SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID):
        if successor not in roots:
            break
        if not isinstance(admissions, Mapping) or not (
            monitored
            or (
                isinstance(admissions.get(successor), Mapping)
                and admissions[successor].get("status") == "reserved"
            )
        ):
            break
        roster = roster | {successor}
    if (
        registry.branch != PLANAR_MISSION_BRANCH
        or registry.base_commit != P05A_REVIEWED_COMMIT
        or payload.get("predecessor_study") != PLANAR_STUDY_ID
        or payload.get("predecessor_revision") != P05A_REVIEWED_COMMIT
        or payload.get("protocol")
        != {"path": P05A_PROTOCOL_REL.as_posix(), "sha256": P05A_PROTOCOL_SHA256}
        or not isinstance(admissions, Mapping)
        or set(admissions) != set(roots)
        or set(roots) != roster
        or flags
        not in {
            "software_only",
            "explicit_registered_admissions",
            _SOFTWARE_AUTHORIZATION,
        }
    ):
        raise RunAdmissionError("P05A mission identity or admission roster differs")
    if software_only and any(
        not isinstance(admissions[name], Mapping)
        or set(admissions[name]) != {"status", "reason"}
        or admissions[name]["status"] != "reserved"
        or not isinstance(admissions[name]["reason"], str)
        or not admissions[name]["reason"].strip()
        for name in roster - {P05A_SOFTWARE_QUALIFICATION_ID}
    ):
        raise RunAdmissionError(
            "P05A software qualification requires all five runs reserved"
        )
    locks = {lock.path: (lock.kind, lock.object_id) for lock in registry.locks}
    if locks.get(PLANAR_RESULT_PARENT.as_posix()) != ("tree", _P05A_RESULTS_TREE):
        raise RunAdmissionError("P05A requires the reviewed v1 results tree lock")
    if run_id not in roots:
        raise ProductionPathError(f"unregistered P05A run {run_id!r}")
    admission = admissions[run_id]
    if not isinstance(admission, Mapping):
        raise RunAdmissionError("P05A admission must be an object")
    reason = admission.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise RunAdmissionError("P05A requires an admission reason")
    if admission.get("status") == "reserved" and set(admission) == {"status", "reason"}:
        return PlanarRunAdmission(run_id, roots[run_id], "reserved", reason)
    authorization = (
        _SOFTWARE_AUTHORIZATION
        if run_id == P05A_SOFTWARE_QUALIFICATION_ID
        else "explicit_registered_admissions"
    )
    if (
        admission.get("status") != "admitted"
        or flags != authorization
        or set(admission) != {"status", "reason", "inputs", "expected_shards"}
    ):
        raise RunAdmissionError("P05A has no explicit registered run authorization")
    inputs = admission["inputs"]
    if not isinstance(inputs, Mapping) or set(inputs) != {"config", "bank", "task"}:
        raise RunAdmissionError("P05A requires committed config, bank and task inputs")
    shards = _candidate_shards(admission["expected_shards"])
    if (
        run_id in {*_PILOTS, P05A_SOFTWARE_QUALIFICATION_ID}
        and dict(shards) != P05A_DIAGNOSTIC_SHARDS
    ):
        raise RunAdmissionError("P05A diagnostic requires all four registered shards")
    return PlanarRunAdmission(
        run_id,
        roots[run_id],
        "admitted",
        reason,
        config=_input_lock(inputs["config"], label="P05A run config"),
        bank=_input_lock(inputs["bank"], label="P05A geometry bank"),
        task=_input_lock(inputs["task"], label="P05A task bank"),
        expected_shards=shards,
    )


def _campaign_inputs(run: PlanarRunAdmission) -> CampaignInputs:
    if run.config is None or run.bank is None or run.task is None:
        raise RunAdmissionError(f"P05A run {run.run_id!r} is reserved: {run.reason}")
    return CampaignInputs(
        config_digest=run.config.sha256,
        bank_digest=run.bank.sha256,
        task_digest=run.task.sha256,
        campaign_id=f"{P05A_STUDY_ID}/{run.run_id}",
    )


def verify_p05a_admitted_inputs(
    repo: Path,
    run: PlanarRunAdmission,
    *,
    read_only: bool = False,
) -> CampaignInputs:
    """Validate all admission inputs, including the live diagnostic deployment."""
    identity, config, limits = _verify_admitted_contract(repo, run, read_only=read_only)
    if run.run_id in TIMING_IDS and is_monitored(config):
        # Historical captures retain the deployment fingerprint at admission.
        # They cannot qualify a new run on the current source or environment.
        pointer = _input_lock(
            config.get("memory_preflight"), label="P05A historical memory record"
        )
        if pointer.path != memory_path(run.run_id).as_posix():
            raise RunAdmissionError("P05A historical timing memory record path differs")
        _verified_input_file(repo, pointer)
    elif run.run_id in _PILOTS:
        _verify_memory_budget(repo, config, limits.peak_rss_bytes)
    return identity


def _verify_admitted_contract(
    repo: Path, run: PlanarRunAdmission, *, read_only: bool = False
) -> tuple[CampaignInputs, Mapping[str, Any], PhaseBBudget]:
    """Inspect static contracts only. This cannot authorize an output operation."""
    identity = _campaign_inputs(run)
    if run.run_id in TIMING_IDS and not read_only:
        raise RunAdmissionError(f"P05A {run.run_id} is historical and cannot restart")
    assert run.config and run.bank and run.task
    _committed_file(repo, P05A_MISSION_REL.as_posix())
    _verified_input_file(
        repo, RunInput(P05A_PROTOCOL_REL.as_posix(), P05A_PROTOCOL_SHA256)
    )
    old_file = _verified_input_file(
        repo, RunInput(PLANAR_PROTOCOL_REL.as_posix(), _PROTOCOL_SHA256)
    )
    old_manifest = _committed_file(repo, PLANAR_MISSION_REL.as_posix())
    old_registry = load_mission_registry(repo, mission_path=PLANAR_MISSION_REL)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    if (
        not set(old_registry.locks) <= set(registry.locks)
        or not {
            PLANAR_MISSION_REL.parent.as_posix(),
            PLANAR_PROTOCOL_REL.parent.as_posix(),
        }
        <= {lock.path for lock in registry.locks if lock.kind == "tree"}
        or old_manifest != old_registry.mission_path
        or _git(repo, "merge-base", P05A_REVIEWED_COMMIT, "HEAD").strip()
        != P05A_REVIEWED_COMMIT
    ):
        raise ProductionSourceError(
            "P05A inherited registry or history was not preserved"
        )
    upstream = _duplicate_safe_json(old_file)["upstream"]["file_sha256"]
    for item, allowed in ((run.bank, FROZEN_V3_6D_REGISTRY_REL), (run.task, BANK_REL)):
        if item != RunInput(allowed.as_posix(), upstream[allowed.as_posix()]):
            raise ProductionSourceError("P05A predecessor bank identity differs")
        _verified_input_file(repo, item)
    if run.config.path != (P05A_PROTOCOL_REL.parent / f"{run.run_id}.json").as_posix():
        raise ProductionSourceError("P05A run config requires its exact versioned path")
    config = _duplicate_safe_json(_verified_input_file(repo, run.config))
    expected = {
        "schema_version": P05A_CONFIG_SCHEMA,
        "study_id": P05A_STUDY_ID,
        "run_id": run.run_id,
        "protocol_sha256": P05A_PROTOCOL_SHA256,
        "status": "admitted",
    }
    if not isinstance(config, Mapping) or any(
        config.get(k) != v for k, v in expected.items()
    ):
        raise ProductionSourceError("P05A admitted config identity differs")
    verify_monitored_scope(
        repo, _duplicate_safe_json(registry.mission_path), config, read_only=read_only
    )
    if run.run_id in (SUCCESSOR_ID, V3_ID, V4_ID, V5_ID, V6_ID) and not is_monitored(
        config
    ):
        raise RunAdmissionError("P05A timing successor requires a monitored admission")
    spatial = run.run_id == SPATIAL_ID and config.get("resource_mode") == SPATIAL_MODE
    admission = config.get("allowance")
    diagnostic = run.run_id in {*_PILOTS, P05A_SOFTWARE_QUALIFICATION_ID}
    fields = (
        "generation_cpu_seconds",
        "replay_cpu_seconds",
        "retained_bytes",
        "peak_combined_bytes",
        "peak_rss_bytes",
    )
    if (
        not isinstance(admission, Mapping)
        or any(
            type(admission.get(name)) is not int or admission[name] <= 0
            for name in fields
        )
        or type(admission.get("retry_cpu_seconds")) is not int
        or admission["retry_cpu_seconds"] < (0 if diagnostic else 1)
        or admission["retained_bytes"] > admission["peak_combined_bytes"]
        or admission["peak_rss_bytes"]
        > (SPATIAL_CEILING_BYTES if spatial else PROCESS_TREE_CEILING)
        or type(admission.get("workers")) is not int
        or admission.get("workers") != 1
        or type(admission.get("numeric_threads")) is not int
        or admission.get("numeric_threads") != 1
        or not isinstance(config.get("limits"), Mapping)
    ):
        raise RunAdmissionError(
            "P05A requires a registered generation, replay and retry allowance"
        )
    try:
        limits = PhaseBBudget(**config["limits"])
    except (TypeError, PhaseBBudgetError) as exc:
        raise RunAdmissionError("P05A runtime partitions are invalid") from exc
    if (
        (
            not diagnostic
            and limits.aggregate_cpu_seconds > admission["generation_cpu_seconds"]
        )
        or limits.retained_bytes > admission["retained_bytes"]
        or limits.combined_bytes > admission["peak_combined_bytes"]
        or limits.peak_rss_bytes > admission["peak_rss_bytes"]
    ):
        raise RunAdmissionError(
            "P05A runtime partitions exceed the registered allowance"
        )
    recovery = config.get("recovery_limits")
    integer_fields = {
        "cpu_microseconds",
        "retained_bytes",
        "temporary_bytes",
        "combined_bytes",
        "rss_bytes",
        "max_attempts",
    }
    if (
        not isinstance(recovery, Mapping)
        or set(recovery) != integer_fields
        or any(
            type(recovery[name]) is not int or recovery[name] <= 0
            for name in integer_fields
        )
        or recovery["cpu_microseconds"]
        > 1_000_000
        * (
            admission["generation_cpu_seconds"]
            + admission["replay_cpu_seconds"]
            + admission["retry_cpu_seconds"]
        )
        or recovery["retained_bytes"] > admission["retained_bytes"]
        or recovery["combined_bytes"] > admission["peak_combined_bytes"]
        or recovery["rss_bytes"] > admission["peak_rss_bytes"]
    ):
        raise RunAdmissionError(
            "P05A recovery budgets exceed or lack a registered allowance"
        )
    if diagnostic:
        _verify_diagnostic_capacity(config, admission, limits, recovery)
    if run.run_id == P05A_SOFTWARE_QUALIFICATION_ID:
        _verify_software_qualification(repo, run, config)
        return identity, config, limits
    if config.get("scope") == P05A_SOFTWARE_QUALIFICATION_SCOPE:
        raise ProductionSourceError(
            "P05A software qualification cannot adopt a science run"
        )
    if run.run_id in _PILOTS and (
        config.get("settings") != _PILOTS[run.run_id]
        or any(type(value) is not int for value in config["settings"])
        or (config.get("case_id"), config.get("bank_id"), config.get("task_id"))
        != _DIAGNOSTIC_TASK
    ):
        raise ProductionSourceError("P05A pilot shape differs from its declared work")
    if run.run_id in TIMING_IDS or spatial:
        _verify_timing_clock_adoption(repo, config)
    if run.run_id not in _PILOTS and not read_only:
        raise RunAdmissionError(
            "P05A needs a verified campaign or derived-product admission adapter"
        )
    return identity, config, limits


def _verify_diagnostic_capacity(
    config: Mapping[str, Any],
    allowance: Mapping[str, Any],
    limits: PhaseBBudget,
    recovery: Mapping[str, Any],
) -> None:
    """Fund both initial reservations and, when declared, one shared retry."""
    phase_seconds = [
        allowance["generation_cpu_seconds"],
        allowance["replay_cpu_seconds"],
    ]
    retry = allowance["retry_cpu_seconds"]
    if retry:
        phase_seconds.append(retry)
    minimum = (
        limits.worker_cpu_seconds
        + limits.supervisor_cpu_seconds
        + limits.termination_margin_seconds
    )
    if (
        min(phase_seconds) < minimum
        or max(phase_seconds) > limits.aggregate_cpu_seconds
        or recovery["cpu_microseconds"] != sum(phase_seconds) * 1_000_000
        or recovery["max_attempts"] != len(phase_seconds)
    ):
        raise RunAdmissionError(
            "P05A recovery cannot fund both phase reservations and the declared retry"
        )
    if (
        recovery["retained_bytes"] > limits.retained_bytes
        or recovery["temporary_bytes"] > limits.temporary_bytes
        or recovery["combined_bytes"] > limits.combined_bytes
        or recovery["rss_bytes"] > limits.peak_rss_bytes
        or max(recovery["retained_bytes"], recovery["temporary_bytes"])
        > recovery["combined_bytes"]
    ):
        raise RunAdmissionError("P05A recovery exceeds runtime storage or RSS limits")

    # Both directions consume framing bytes. The monitored case must cover
    # the largest permitted request and response even at full retention.
    from inequality_mechanisms.experiments.planar_paths.p05a_worker import (
        HEADER,
        MAX_CONTROL_BYTES,
        MAX_FRAME_BYTES,
    )

    staging = min(
        recovery["temporary_bytes"],
        recovery["combined_bytes"] - recovery["retained_bytes"],
    )
    minimum_staging = MAX_CONTROL_BYTES + 2 * (HEADER.size + 1)
    if is_monitored(config):
        minimum_staging = MAX_CONTROL_BYTES + HEADER.size + 2 * MAX_FRAME_BYTES
    if staging < minimum_staging:
        raise RunAdmissionError(
            "P05A staging cannot fit reader control, input and captured output"
        )

    wall = config.get("worker_wall_seconds")
    verification = config.get("sealed_verification")
    if (
        not isinstance(wall, Mapping)
        or set(wall) != set(PHASES)
        or any(type(value) is not int or value <= 0 for value in wall.values())
        or not isinstance(verification, Mapping)
        or set(verification) != {"cpu_seconds", "wall_seconds", "max_attempts"}
        or any(type(value) is not int or value <= 0 for value in verification.values())
        or verification["max_attempts"] != 1
    ):
        raise RunAdmissionError(
            "P05A diagnostic needs finite launch and independent readback limits"
        )
    work = config.get("timing_work")
    if (
        not isinstance(work, Mapping)
        or set(work) != set(PHASES)
        or any(
            not isinstance(row, Mapping)
            or type(row.get("max_attempts")) is not int
            or not 1 + bool(retry) <= row["max_attempts"] <= len(phase_seconds)
            for row in work.values()
        )
    ):
        raise RunAdmissionError(
            "P05A timing work cannot fund the declared attempt policy"
        )


def _verify_timing_clock_adoption(repo: Path, config: Mapping[str, Any]) -> None:
    pointer = _input_lock(
        config.get("clock_adoption"), label="P05A timing clock adoption"
    )
    run_id = config["run_id"]
    expected_path = clock_path(run_id)
    if pointer.path != expected_path.as_posix():
        raise RunAdmissionError(
            "P05A timing clock adoption requires the exact record path"
        )
    adoption = _duplicate_safe_json(_verified_input_file(repo, pointer))
    if digest(adoption) != digest(
        {
            "schema_version": "planar.paths.p05a.timing_clock.v1",
            "status": "adopted",
            "run_id": run_id,
            "protocol_sha256": P05A_PROTOCOL_SHA256,
            "ticks_ladder": [128, 256, 512],
            "reference_ticks": 256,
            "selected_ticks": 256 if run_id == SPATIAL_ID else 512,
            "straight_joint_speed": 0.10,
            "deadline_factor": 1.5,
        }
    ):
        raise RunAdmissionError(
            "P05A timing clock adoption differs from the frozen proposal"
        )


def _verify_software_qualification(
    repo: Path, run: PlanarRunAdmission, config: Mapping[str, Any]
) -> None:
    settings = config.get("settings")
    work = config["timing_work"]
    if (
        config.get("scope") != P05A_SOFTWARE_QUALIFICATION_SCOPE
        or (config.get("case_id"), config.get("bank_id"), config.get("task_id"))
        != _DIAGNOSTIC_TASK
        or not isinstance(settings, list)
        or any(type(value) is not int for value in settings)
        or tuple(settings) != P05A_SOFTWARE_QUALIFICATION_SHAPE
    ):
        raise ProductionSourceError("P05A software qualification task or scope differs")

    try:
        model = nominal_loss_model(load_p05a_protocol(repo).config)
        contracts = [_work_contract(work[phase]) for phase in PHASES]
        generation = contracts[0]
        source = generation.source_revision
        if _git(repo, "merge-base", source, "HEAD").strip() != source or any(
            _git(repo, "rev-parse", f"{source}:{item}")
            != _git(repo, "rev-parse", f"HEAD:{item}")
            for item in ("src", "scripts", "pyproject.toml")
        ):
            raise ValueError("P05A software qualification source changed")
        for phase, contract in zip(PHASES, contracts, strict=True):
            if (
                contract.run_id != run.run_id
                or contract.phase != phase
                or contract.source_revision != source
                or contract.graph_sha256 != generation.graph_sha256
                or contract.execution_sha256 != generation.execution_sha256
                or contract.max_attempts > config["recovery_limits"]["max_attempts"]
            ):
                raise ValueError("P05A software qualification work binding differs")
            contract.check_input(*_DIAGNOSTIC_TASK, *P05A_SOFTWARE_QUALIFICATION_SHAPE)
            contract.check_model(model)
    except (TypeError, ValueError, KeyError) as exc:
        raise RunAdmissionError(
            "P05A software qualification work is not admitted"
        ) from exc


def load_p05a_diagnostic_admission(
    repo: Path, run_id: str, *, read_only: bool = False
) -> tuple[PlanarRunAdmission, Mapping[str, Any]]:
    """Open the committed contract only for an exact diagnostic admission."""
    if run_id not in {*_PILOTS, P05A_SOFTWARE_QUALIFICATION_ID}:
        raise RunAdmissionError("P05A run is outside the diagnostic adapter")
    run = inspect_p05a_run(repo, run_id)
    verify_p05a_admitted_inputs(repo, run, read_only=read_only)
    assert run.config is not None
    config = _duplicate_safe_json(_verified_input_file(repo, run.config))
    assert isinstance(config, Mapping)
    return run, config


def _reviewed_memory_inputs(
    repo: Path,
    run_id: str,
) -> dict[str, Mapping[str, Any]]:
    """Read separate immutable deployment inputs from the committed mission.

    The owner-reviewed registry is the trust anchor. Neither the per-run
    config nor its proposed preflight may supply or select these bounds.
    """
    path = _committed_file(repo, P05A_MISSION_REL.as_posix())
    entries = _duplicate_safe_json(path).get("memory_qualifications")
    pointers = entries.get(run_id) if isinstance(entries, Mapping) else None
    if not isinstance(pointers, Mapping) or set(pointers) != set(PHASES):
        raise RunAdmissionError("P05A independent deployment bounds are unavailable")
    basis: dict[str, Mapping[str, Any]] = {}
    for name in PHASES:
        pointer = _input_lock(pointers[name], label=f"P05A independent {name}")
        folder = P05A_MISSION_REL.parent / "qualification_04" / "reviewed" / run_id
        if pointer.path != (folder / f"{name}.json").as_posix():
            raise RunAdmissionError("P05A independent phase path differs")
        data = _duplicate_safe_json(_verified_input_file(repo, pointer))
        if not isinstance(data, Mapping):
            raise RunAdmissionError("P05A independent bounds record is invalid")
        basis[name] = data
    return basis


def _work_contract(row: Mapping[str, Any]) -> TimingWorkContract:
    """Rehydrate the exact JSON encoding without Python numeric coercion."""
    values = dict(row)
    values.pop("policies")
    values["task"] = tuple(values["task"])
    values["shape"] = tuple(values["shape"])
    values["producer"] = StreamedTiming(**values["producer"])
    values["verifier"] = TimingVerificationLimits(**values["verifier"])
    contract = TimingWorkContract(**values)
    if digest(row) != contract.digest:
        raise ValueError("P05A timing work is not canonical")
    return contract


def _execution_digest(
    repo: Path, config: Mapping[str, Any], source: str, workload: str
) -> str:
    """Derive the exact live identity for preparation and for every recheck."""
    if is_monitored(config):
        from inequality_mechanisms.audits.p05a_memory_monitored import (
            capture_monitored_environment,
        )

        environment = capture_monitored_environment(repo, config["run_id"])
    else:
        environment = capture_population_environment(
            archive_root=repo / P05A_RESULT_PARENT / config["run_id"]
        )
    identity = resource_execution_identity(
        environment,
        source_revision=source,
        design_digest=workload,
        workers=1,
        cache_regime="p05a_phase_local_solver_and_verifier",
    )
    issues = execution_identity_issues(identity, workers=1, require_storage=True)
    if issues or any(
        pool["num_threads"] != 1 for pool in environment["numerical_runtime"]["pools"]
    ):
        raise ValueError(f"P05A processor, runtime or backend not qualified: {issues}")
    return digest(identity)


def _memory_design(
    repo: Path,
    config: Mapping[str, Any],
    *,
    proposed_shards: tuple[tuple[str, str], ...] | None = None,
) -> DiagnosticDesign:
    """Bind reviewed costs to source, machine, banks, work and exact graph."""
    run_id = config["run_id"]
    try:
        run = inspect_p05a_run(repo, run_id)
    except ProductionPathError:
        if run_id != SUCCESSOR_ID or proposed_shards is None:
            raise
        # Source-era derivation reserves no authority and creates no output.
        run = PlanarRunAdmission(
            run_id,
            (P05A_RESULT_PARENT / run_id).as_posix(),
            "reserved",
            "successor admission has not been committed",
        )
    work = config["timing_work"]
    if not isinstance(work, Mapping) or set(work) != set(PHASES):
        raise ValueError("P05A needs both timing work contracts")
    contracts = [_work_contract(work[name]) for name in PHASES]
    generation, replay = contracts
    source = generation.source_revision
    # Work precedes its admission receipt. The supplied source must be an
    # ancestor with exactly the same executable trees as the current source.
    if _git(repo, "merge-base", source, "HEAD").strip() != source or any(
        _git(repo, "rev-parse", f"{source}:{item}")
        != _git(repo, "rev-parse", f"HEAD:{item}")
        for item in ("src", "scripts", "pyproject.toml")
    ):
        raise ValueError("P05A qualification source changed")
    model = nominal_loss_model(load_p05a_protocol(repo).config)
    for contract, phase in zip(contracts, PHASES, strict=True):
        contract.check_input(
            config["case_id"], config["bank_id"], config["task_id"], *config["settings"]
        )
        contract.check_model(model)
        if (
            contract.phase != phase
            or contract.run_id != run_id
            or contract.source_revision != source
            or contract.graph_sha256 != generation.graph_sha256
            or contract.max_attempts > config["recovery_limits"]["max_attempts"]
        ):
            raise ValueError("P05A execution proof and diagnostic contract differ")
    shards = run.expected_shards
    if proposed_shards is not None:
        if (
            run.status != "reserved"
            or not is_monitored(config)
            or proposed_shards != _candidate_shards(P05A_DIAGNOSTIC_SHARDS)
        ):
            raise ValueError("P05A initial workload requires the exact reserved roster")
        shards = proposed_shards
    workload = diagnostic_workload_digest(config, shards)
    execution = _execution_digest(repo, config, source, workload)
    if any(item.execution_sha256 != execution for item in contracts):
        raise ValueError("P05A execution fingerprint differs from approved work")
    return DiagnosticDesign(
        run_id,
        verified_historical_dimensions(repo, run_id),
        DIAGNOSTIC_SHAPES[run_id],
        source,
        workload,
        execution,
        generation.producer.edge_block_size,
        generation.producer.cache_bytes,
        generation.verifier.block_cells,
        generation.verifier.cache_bytes,
        (
            replay.producer.edge_block_size,
            replay.producer.cache_bytes,
            replay.verifier.block_cells,
            replay.verifier.cache_bytes,
        ),
    )


def diagnostic_workload_digest(
    config: Mapping[str, Any], expected_shards: tuple[tuple[str, str], ...]
) -> str:
    """Bind the ordered roster and work without hashing future proof or runtime keys."""
    work = config["timing_work"]
    return digest(
        {
            "config": {
                k: v
                for k, v in config.items()
                if k not in ("memory_preflight", "timing_work")
            },
            "expected_shards": expected_shards,
            "work": {
                name: {k: v for k, v in row.items() if k != "execution_sha256"}
                for name, row in work.items()
            },
        }
    )


def _verify_memory_budget(repo: Path, config: Mapping[str, Any], ceiling: int) -> None:
    """Require a positively registered whole-process envelope before admission."""
    pointer = _input_lock(config.get("memory_preflight"), label="P05A memory proof")
    run_id = config["run_id"]
    if (
        pointer.path
        != (P05A_MISSION_REL.parent / "admissions" / f"{run_id}_memory.json").as_posix()
    ):
        raise RunAdmissionError("P05A memory preflight requires the exact proof path")
    memory = _duplicate_safe_json(_verified_input_file(repo, pointer))
    if is_monitored(config):
        from inequality_mechanisms.audits.p05a_memory_monitored import (
            verify_monitored_record,
        )

        required = (
            SPATIAL_CEILING_BYTES if run_id == SPATIAL_ID else PROCESS_TREE_CEILING
        )
        if type(ceiling) is not int or ceiling != required:
            raise RunAdmissionError("P05A monitored ceiling differs")
        try:
            design = _memory_design(repo, config)
            verify_monitored_record(design, config, repo, memory)
        except (KeyError, TypeError, ValueError, OSError) as exc:
            raise RunAdmissionError(f"P05A invalid monitored admission: {exc}") from exc
        return
    if (
        type(ceiling) is not int
        or ceiling != PROCESS_TREE_CEILING
        or not isinstance(memory, Mapping)
        or memory.get("schema_version") != DIAGNOSTIC_MEMORY_SCHEMA
        or memory.get("run_id") != run_id
        or memory.get("study_id") != P05A_STUDY_ID
        or memory.get("protocol_sha256") != P05A_PROTOCOL_SHA256
    ):
        raise RunAdmissionError(
            "P05A admission requires the v3 diagnostic memory proof and 2 GiB ceiling"
        )
    reviewed = _reviewed_memory_inputs(repo, run_id)
    try:
        design = _memory_design(repo, config)
        peaks = verify_diagnostic_memory(design, reviewed, memory)
        if max(peaks.values()) > config["recovery_limits"]["rss_bytes"]:
            raise ValueError("P05A phase peaks exceed recovery RSS cap")
    except (KeyError, TypeError, ValueError) as exc:
        raise RunAdmissionError(f"P05A invalid memory admission: {exc}") from exc


def preflight_p05a_fresh(
    repo_root: Path,
    run_id: str,
    *,
    destination: Path | None = None,
) -> FreshGenerationPlan:
    run = inspect_p05a_run(repo_root, run_id)
    return preflight_fresh_generation(
        repo_root,
        registered_root=run.registered_root,
        inputs=_campaign_inputs(run),
        destination=destination,
        mission_path=P05A_MISSION_REL,
    )


def preflight_p05a_resume(
    repo_root: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    recoverable_shards: Mapping[str, str] | None = None,
    pending_temp_sha256: str | None = None,
    destination: Path | None = None,
) -> ResumeGenerationPlan:
    run = inspect_p05a_run(repo_root, run_id)
    _campaign_inputs(run)
    return preflight_resume_generation(
        repo_root,
        registered_root=run.registered_root,
        expected_identity=expected_identity,
        expected_shards=dict(run.expected_shards),
        recoverable_shards=recoverable_shards,
        pending_temp_sha256=pending_temp_sha256,
        destination=destination,
        mission_path=P05A_MISSION_REL,
    )
