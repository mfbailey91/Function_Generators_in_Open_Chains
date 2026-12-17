"""Versioned candidate registry. Every production entry uses the common guard."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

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
    P05A_MISSION_REL,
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
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_REL,
    P05A_PROTOCOL_SHA256,
    P05A_STUDY_ID,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    _PROTOCOL_SHA256,
    PLANAR_PROTOCOL_REL,
    PLANAR_STUDY_ID,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import BANK_REL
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
    "resume.json",
    "manifest.json",
    ".v4_pending",
}
_PILOTS = {
    "p05a_probe_spatial_v1": [129, 32, 256],
    "p05a_probe_timing_v1": [65, 32, 512],
}
_RUNS = {*_PILOTS, "p05a_calibration_v1", "p05a_deterministic_v1", "p05a_review_v1"}


def inspect_p05a_run(repo_root: Path, run_id: str) -> PlanarRunAdmission:
    """Read and validate one exact candidate admission without mutation."""
    repo = repo_root.expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=P05A_MISSION_REL)
    payload = _duplicate_safe_json(registry.mission_path)
    roots = {Path(root).name: root for root in registry.result_roots}
    admissions = payload["run_admissions"]
    flags = payload.get("launch_authorization")
    if (
        registry.branch != PLANAR_MISSION_BRANCH
        or registry.base_commit != P05A_REVIEWED_COMMIT
        or payload.get("predecessor_study") != PLANAR_STUDY_ID
        or payload.get("predecessor_revision") != P05A_REVIEWED_COMMIT
        or payload.get("protocol")
        != {"path": P05A_PROTOCOL_REL.as_posix(), "sha256": P05A_PROTOCOL_SHA256}
        or not isinstance(admissions, Mapping)
        or set(admissions) != set(roots)
        or set(roots) != _RUNS
        or flags not in {"software_only", "explicit_registered_admissions"}
    ):
        raise RunAdmissionError("P05A mission identity or admission roster differs")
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
    if (
        admission.get("status") != "admitted"
        or flags != "explicit_registered_admissions"
        or set(admission) != {"status", "reason", "inputs", "expected_shards"}
    ):
        raise RunAdmissionError("P05A has no explicit registered run authorization")
    inputs = admission["inputs"]
    if not isinstance(inputs, Mapping) or set(inputs) != {"config", "bank", "task"}:
        raise RunAdmissionError("P05A requires committed config, bank and task inputs")
    shards = _shards(admission["expected_shards"])
    if any(
        key in _RESERVED or _RESERVED.intersection(Path(path).parts)
        for key, path in shards
    ):
        raise RunAdmissionError("P05A shard ID or path is reserved metadata")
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


def verify_p05a_admitted_inputs(repo: Path, run: PlanarRunAdmission) -> CampaignInputs:
    """Reject cross-version identities before invoking an output operation."""
    identity = _campaign_inputs(run)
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
    admission = config.get("allowance")
    fields = (
        "generation_cpu_seconds",
        "replay_cpu_seconds",
        "retry_cpu_seconds",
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
        or admission["retained_bytes"] > admission["peak_combined_bytes"]
        or admission["peak_rss_bytes"] > 2 * 1024**3
        or admission.get("workers") != 1
        or admission.get("numeric_threads") != 1
        or not isinstance(config.get("limits"), Mapping)
    ):
        raise RunAdmissionError(
            "P05A requires a registered generation, replay and retry allowance"
        )
    if run.run_id in _PILOTS and (
        config.get("settings") != _PILOTS[run.run_id]
        or (config.get("case_id"), config.get("bank_id"), config.get("task_id"))
        != ("span_j1_175_j2_175", "application", "application_000")
    ):
        raise ProductionSourceError("P05A pilot shape differs from its declared work")
    if run.run_id not in _PILOTS:
        raise RunAdmissionError(
            "P05A needs a verified campaign or derived-product admission adapter"
        )
    return identity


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
