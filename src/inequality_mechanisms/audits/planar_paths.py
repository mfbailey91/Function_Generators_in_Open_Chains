"""Read-only run admission and destination checks for the planar 2R study."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from inequality_mechanisms.audits.v4_production_guard import (
    PLANAR_MISSION_REL,
    PLANAR_RESULT_PARENT,
    CampaignInputs,
    FreshGenerationPlan,
    MissionRegistryError,
    ProductionIdentity,
    ProductionPathError,
    ProductionSourceError,
    ResumeGenerationPlan,
    _assert_no_symlink_components,
    _canonical_relative_path,
    _duplicate_safe_json,
    _git,
    load_mission_registry,
    preflight_fresh_generation,
    preflight_resume_generation,
    sha256_file,
)
from inequality_mechanisms.experiments.planar_paths.protocol import (
    _MAX_PROTOCOL_BYTES,
    _PROTOCOL_SHA256,
    PLANAR_PROTOCOL_REL,
    PLANAR_STUDY_ID,
)
from inequality_mechanisms.experiments.v4.integrated_task_bank import BANK_REL
from inequality_mechanisms.experiments.v4.span_controlled_atlas_config import (
    FROZEN_V3_6D_REGISTRY_REL,
)

PLANAR_RUN_CONFIG_SCHEMA = "planar.paths.run_config.v1"
PLANAR_MISSION_BRANCH = "codex/planar-load-paths"
_SHA256 = re.compile(r"[0-9a-f]{64}")


class RunAdmissionError(MissionRegistryError):
    """A planar run lacks a prospective, committed admission."""


@dataclass(frozen=True, slots=True)
class RunInput:
    """A frozen source file and its byte digest."""

    path: str
    sha256: str


@dataclass(frozen=True, slots=True)
class PlanarRunAdmission:
    """Read-only registry information for one run."""

    run_id: str
    registered_root: str
    status: Literal["reserved", "admitted"]
    reason: str
    config: RunInput | None = None
    bank: RunInput | None = None
    task: RunInput | None = None
    expected_shards: tuple[tuple[str, str], ...] = ()


def _input_lock(value: Any, *, label: str) -> RunInput:
    if not isinstance(value, Mapping) or set(value) != {"path", "sha256"}:
        raise RunAdmissionError(f"planar {label} input must pin path and SHA-256")
    path = _canonical_relative_path(value["path"], label=f"planar {label} input")
    digest = value["sha256"]
    if not isinstance(digest, str) or _SHA256.fullmatch(digest) is None:
        raise RunAdmissionError(f"planar {label} input SHA-256 is invalid")
    return RunInput(path=path, sha256=digest)


def _shards(raw: Any) -> tuple[tuple[str, str], ...]:
    if not isinstance(raw, Mapping) or not raw:
        raise RunAdmissionError("admitted planar run requires a frozen shard roster")
    shards = []
    paths: set[Path] = set()
    for shard_id, value in raw.items():
        if not isinstance(shard_id, str) or not 0 < len(shard_id) <= 256:
            raise RunAdmissionError("planar shard ID must contain 1..256 characters")
        relative = _canonical_relative_path(value, label="planar shard path")
        path = Path(relative)
        if path.parts[0] in {"manifest.json", "resume.json", ".v4_pending"}:
            raise RunAdmissionError("planar shard path overlaps package metadata")
        if any(
            path == item or path in item.parents or item in path.parents
            for item in paths
        ):
            raise RunAdmissionError("planar shard paths must be disjoint")
        paths.add(path)
        shards.append((shard_id, relative))
    return tuple(sorted(shards))


def inspect_planar_run(repo_root: Path, run_id: str) -> PlanarRunAdmission:
    """Read the registered run and its admission without permitting a write."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    registry = load_mission_registry(repo, mission_path=PLANAR_MISSION_REL)
    if registry.branch != PLANAR_MISSION_BRANCH:
        raise RunAdmissionError(f"planar registry must name {PLANAR_MISSION_BRANCH}")
    roots = {Path(root).name: root for root in registry.result_roots}
    if run_id not in roots:
        raise ProductionPathError(f"unregistered planar run {run_id!r}")
    payload = _duplicate_safe_json(registry.mission_path)
    admissions = payload.get("run_admissions") if isinstance(payload, Mapping) else None
    if not isinstance(admissions, Mapping) or set(admissions) != set(roots):
        raise RunAdmissionError("every registered planar run needs an admission record")
    admission = admissions[run_id]
    if not isinstance(admission, Mapping):
        raise RunAdmissionError(f"planar run {run_id!r} admission must be an object")
    status, reason = admission.get("status"), admission.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise RunAdmissionError(f"planar run {run_id!r} requires an admission reason")
    if status == "reserved" and set(admission) == {"status", "reason"}:
        return PlanarRunAdmission(run_id, roots[run_id], "reserved", reason)
    if status != "admitted" or set(admission) != {
        "status",
        "reason",
        "inputs",
        "expected_shards",
    }:
        raise RunAdmissionError(f"planar run {run_id!r} has an invalid admission")
    inputs = admission["inputs"]
    if not isinstance(inputs, Mapping) or set(inputs) != {"config", "bank", "task"}:
        raise RunAdmissionError(
            "admission requires frozen config, bank and task inputs"
        )
    return PlanarRunAdmission(
        run_id,
        roots[run_id],
        "admitted",
        reason,
        config=_input_lock(inputs["config"], label="configuration"),
        bank=_input_lock(inputs["bank"], label="geometry bank"),
        task=_input_lock(inputs["task"], label="task bank"),
        expected_shards=_shards(admission["expected_shards"]),
    )


def _committed_file(repo: Path, relative: str) -> Path:
    """Authenticate a materialized file as the unfiltered bytes in HEAD."""
    path = repo / relative
    _assert_no_symlink_components(repo, path, label="planar frozen input")
    if not path.is_file():
        raise ProductionSourceError(f"planar frozen file is missing: {relative}")
    try:
        expected = _git(repo, "rev-parse", "--verify", f"HEAD:{relative}").strip()
    except MissionRegistryError as exc:
        raise ProductionSourceError(
            f"planar frozen file is uncommitted: {relative}"
        ) from exc
    if _git(repo, "hash-object", "--no-filters", "--", relative).strip() != expected:
        raise ProductionSourceError(f"planar frozen file differs from HEAD: {relative}")
    return path


def _campaign_inputs(run: PlanarRunAdmission) -> CampaignInputs:
    if (
        run.status != "admitted"
        or run.config is None
        or run.bank is None
        or run.task is None
    ):
        raise RunAdmissionError(f"planar run {run.run_id!r} is reserved: {run.reason}")
    return CampaignInputs(
        config_digest=run.config.sha256,
        bank_digest=run.bank.sha256,
        task_digest=run.task.sha256,
        campaign_id=f"{PLANAR_RESULT_PARENT.name}/{run.run_id}",
    )


def _verified_input_file(repo: Path, item: RunInput) -> Path:
    source = _committed_file(repo, item.path)
    if sha256_file(source) != item.sha256:
        raise ProductionSourceError(f"planar frozen input SHA-256 changed: {item.path}")
    return source


def _verify_admitted_inputs(repo: Path, run: PlanarRunAdmission) -> CampaignInputs:
    inputs = _campaign_inputs(run)
    assert run.config is not None and run.bank is not None and run.task is not None
    _committed_file(repo, PLANAR_MISSION_REL.as_posix())

    protocol_file = _committed_file(repo, PLANAR_PROTOCOL_REL.as_posix())
    with protocol_file.open("rb") as stream:
        protocol_bytes = stream.read(_MAX_PROTOCOL_BYTES + 1)
    if (
        len(protocol_bytes) > _MAX_PROTOCOL_BYTES
        or hashlib.sha256(protocol_bytes).hexdigest() != _PROTOCOL_SHA256
    ):
        raise ProductionSourceError("planar admission requires the frozen v1 protocol")
    upstream_sha256 = json.loads(protocol_bytes)["upstream"]["file_sha256"]
    for item, canonical in (
        (run.bank, FROZEN_V3_6D_REGISTRY_REL),
        (run.task, BANK_REL),
    ):
        relative = canonical.as_posix()
        if item != RunInput(relative, upstream_sha256[relative]):
            raise ProductionSourceError(
                f"planar admission requires the protocol-pinned input {relative}"
            )
        _verified_input_file(repo, item)

    if not Path(run.config.path).is_relative_to(PLANAR_PROTOCOL_REL.parent):
        raise ProductionSourceError(
            "planar run configuration must be in configs/planar_paths"
        )
    config = _duplicate_safe_json(_verified_input_file(repo, run.config))
    expected_config = {
        "schema_version": PLANAR_RUN_CONFIG_SCHEMA,
        "study_id": PLANAR_STUDY_ID,
        "run_id": run.run_id,
        "protocol_sha256": _PROTOCOL_SHA256,
    }
    if not isinstance(config, Mapping) or any(
        config.get(key) != value for key, value in expected_config.items()
    ):
        raise ProductionSourceError(
            "planar run configuration identity differs from the admitted study or run"
        )
    return inputs


def preflight_planar_fresh(
    repo_root: Path,
    run_id: str,
    *,
    destination: Path | None = None,
) -> FreshGenerationPlan:
    """Check a prospectively admitted run at a fresh exact result root."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    run = inspect_planar_run(repo, run_id)
    return preflight_fresh_generation(
        repo,
        registered_root=run.registered_root,
        inputs=_campaign_inputs(run),
        destination=destination,
        mission_path=PLANAR_MISSION_REL,
    )


def preflight_planar_resume(
    repo_root: Path,
    run_id: str,
    *,
    expected_identity: ProductionIdentity,
    destination: Path | None = None,
) -> ResumeGenerationPlan:
    """Return the remaining targets of a positively identified incomplete run."""
    repo = Path(repo_root).expanduser().resolve(strict=True)
    run = inspect_planar_run(repo, run_id)
    _campaign_inputs(run)
    return preflight_resume_generation(
        repo,
        registered_root=run.registered_root,
        expected_identity=expected_identity,
        expected_shards=dict(run.expected_shards),
        destination=destination,
        mission_path=PLANAR_MISSION_REL,
    )
