"""Read back committed input identities, resources and one planar shard roster."""

from __future__ import annotations

import math
import subprocess
from collections.abc import Mapping
from hashlib import sha256
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_paths import inspect_planar_run
from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.audits.v4_production_guard import (
    PLANAR_MISSION_REL,
    _assert_no_symlink_components,
    load_mission_registry,
    sha256_file,
    verify_mission_locks,
)
from inequality_mechanisms.experiments.planar_paths.study_run import (
    JOURNAL,
    LAUNCH,
    MANIFEST,
    RUN_SCHEMA,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)


def require(ok: Any, message: str) -> None:
    if not ok:
        raise ValueError(message)


def read_object(path: Path, *, ceiling: int = 16 * 1024**2) -> dict[str, Any]:
    with path.open("rb") as source:
        data = source.read(ceiling + 1)
    if len(data) > ceiling:
        raise ValueError(f"planar metadata exceeds its read limit: {path.name}")
    value = read_json_text(data.decode())
    if not isinstance(value, dict):
        raise ValueError(f"planar metadata must be a JSON object: {path.name}")
    return value


def verify_study_package(
    repo: Path, run_id: str, expected: Mapping[str, str]
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    """Authenticate even an incomplete run, with its missing members explicit."""
    repo = repo.resolve(strict=True)
    mission = load_mission_registry(repo, mission_path=PLANAR_MISSION_REL)
    locks = verify_mission_locks(repo, mission)
    admission = inspect_planar_run(repo, run_id)
    require(
        admission.status == "admitted" and dict(admission.expected_shards) == expected,
        "study package differs from its exact registered roster",
    )
    assert admission.config and admission.bank and admission.task
    root = repo / admission.registered_root
    manifest_path = root / MANIFEST
    _assert_no_symlink_components(repo, manifest_path, label="planar study package")
    manifest = read_object(manifest_path)
    identity = manifest["identity"]
    revision = identity["source_revision"]
    require(
        manifest["schema_version"] == RUN_SCHEMA
        and manifest["registered_root"] == admission.registered_root
        and manifest["mission_id"] == mission.mission_id
        and identity["campaign_id"] == f"planar_2r_v1/{run_id}"
        and manifest["expected_scientific_shards"] == len(expected)
        and len(revision) == 40
        and all(ch in "0123456789abcdef" for ch in revision)
        and subprocess.run(
            ["git", "merge-base", "--is-ancestor", revision, "HEAD"],
            cwd=repo,
            capture_output=True,
            check=False,
        ).returncode
        == 0,
        "invalid planar manifest or source identity",
    )
    for label, item in (
        ("config", admission.config),
        ("bank", admission.bank),
        ("task", admission.task),
    ):
        data = subprocess.check_output(
            ["git", "show", f"{revision}:{item.path}"], cwd=repo
        )
        require(
            sha256(data).hexdigest() == item.sha256 == identity[f"{label}_digest"]
            and sha256_file(repo / item.path) == item.sha256,
            f"planar source {label} identity mismatch",
        )
    config = read_object(repo / admission.config.path)
    limits = config["limits"]
    allowed = dict(expected) | {"launch": LAUNCH, "resources": JOURNAL}
    files = manifest["files"]
    missing = sorted(set(expected) - files.keys())
    require(
        {"launch", "resources"} <= files.keys() <= allowed.keys()
        and manifest["missing_shard_ids"] == missing
        and (manifest["status"] != "completed" or not missing),
        "planar missing shard list differs from observed roster",
    )
    members: set[str] = set()
    for path in root.rglob("*"):
        require(
            not path.is_symlink(), f"planar package has an aliased member: {path.name}"
        )
        if not path.is_dir():
            require(
                path.is_file(), f"planar package member is not regular: {path.name}"
            )
            members.add(path.relative_to(root).as_posix())
    require(
        members == {MANIFEST, *(allowed[key] for key in files)},
        "planar package contains extra or missing members",
    )
    total = manifest_path.stat().st_size
    ceiling = limits["retained_bytes"]
    for key, receipt in files.items():
        path = root / allowed[key]
        size = path.stat().st_size
        total += size
        require(
            total <= ceiling
            and receipt["path"] == allowed[key]
            and receipt["bytes"] == size
            and sha256_file(path, max_bytes=ceiling) == receipt["sha256"],
            f"planar package size or SHA-256 differs for {key}",
        )
    launch = read_object(root / LAUNCH)
    execution = launch["execution"]
    require(
        launch["identity"] == identity
        and launch["registered_root"] == manifest["registered_root"]
        and launch["verified_predecessor_locks"] == len(locks)
        and execution["source_revision"] == revision
        and execution["design_digest"] == admission.config.sha256
        and execution["workers"] == 1,
        "planar launch differs from its manifest and admitted workload",
    )
    with (root / JOURNAL).open() as stream:
        journal = [read_json_text(line) for line in stream]
    use = manifest["settlement"]
    cpu = tuple(
        use[field]
        for field in (
            "worker_cpu_seconds",
            "supervisor_cpu_seconds",
            "prelaunch_cpu_seconds",
            "startup_child_cpu_seconds",
        )
    )
    require(
        journal[0]["limits"] == limits
        and journal[-1] == use
        and use["status"] == manifest["status"]
        and all(math.isfinite(value) and value >= 0 for value in cpu)
        and math.isclose(sum(cpu), use["total_cpu_seconds"], abs_tol=1e-9),
        "planar journal and settlement do not reconcile",
    )
    if use["status"] == "completed":
        end = manifest["finalization"]
        require(
            end["supervisor_cpu_ceiling"] == limits["supervisor_cpu_seconds"]
            and 0
            <= end["cpu_seconds_before_manifest_publication"]
            <= end["supervisor_lifetime_cpu_seconds_before_manifest_publication"]
            <= limits["supervisor_cpu_seconds"]
            and end["bytes_before_manifest_publication"] + manifest_path.stat().st_size
            == total,
            "planar manifest publication lies outside the supervisor partition",
        )
        require(
            use["worker_exit_code"] == 0
            and cpu[0] <= limits["worker_cpu_seconds"]
            and cpu[1] <= limits["supervisor_cpu_seconds"]
            and use["total_cpu_seconds"]
            <= use["terminal_cpu_upper_bound_seconds"]
            <= limits["aggregate_cpu_seconds"]
            and 0 <= use["aggregate_rss_upper_bound_bytes"] <= limits["peak_rss_bytes"]
            and 0 <= use["peak_temporary_bytes"] <= limits["temporary_bytes"]
            and 0 <= use["peak_retained_bytes"] <= limits["retained_bytes"]
            and 0 <= use["peak_combined_bytes"] <= limits["combined_bytes"],
            "completed planar run exceeds an admitted resource ceiling",
        )
    return (
        root,
        manifest,
        {
            "package_status": manifest["status"],
            "source_revision": revision,
            "manifest_sha256": sha256_file(manifest_path),
            "retained_bytes": total,
            "historical_locks": len(locks),
            "missing_shards": missing,
            "resource_projection_identity_issues": execution_identity_issues(
                execution,
                workers=1,
                require_storage=True,
            ),
        },
    )
