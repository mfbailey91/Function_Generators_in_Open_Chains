"""Create an exact disposable software registry with the real inherited locks."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.p05a_monitored_admission import (
    MONITORED_IDS,
    SPATIAL_ID,
    SUCCESSOR_ID,
    TIMING_ID,
    V3_ID,
    V4_ID,
    V5_ID,
    V6_ID,
)
from inequality_mechanisms.audits.planar_p05a import (
    P05A_CONFIG_SCHEMA,
    P05A_SOFTWARE_QUALIFICATION_ID,
    P05A_SOFTWARE_QUALIFICATION_SCOPE,
    P05A_SOFTWARE_QUALIFICATION_SHAPE,
    P05A_SOFTWARE_QUALIFICATION_SHARDS,
    inspect_p05a_run,
)
from inequality_mechanisms.audits.planar_paths import PLANAR_MISSION_BRANCH
from inequality_mechanisms.audits.v4_production_guard import (
    P05A_MISSION_REL,
    P05A_RESULT_PARENT,
)
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    _reduced_protocol,
    rehearsal_contract,
)
from inequality_mechanisms.experiments.planar_paths.p05a_operands import digest_operands
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_PROTOCOL_REL,
    P05A_PROTOCOL_SHA256,
    P05A_STUDY_ID,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PLANAR_PROTOCOL_REL
from inequality_mechanisms.experiments.v4.integrated_task_bank import BANK_REL
from inequality_mechanisms.experiments.v4.population_phase_b_limits import PhaseBBudget
from inequality_mechanisms.experiments.v4.span_controlled_atlas_config import (
    FROZEN_V3_6D_REGISTRY_REL,
)

_RESERVED = "5a47d3cae4cf50dd4d6a2148e0a1758c5d4dd585"


def _git(cwd: Path, *args: str, data: bytes | None = None) -> bytes:
    return subprocess.run(
        ["git", *args], cwd=cwd, input=data, capture_output=True, check=True
    ).stdout


def _write_json(path: Path, value: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )


def reserved_test_repo(source: Path, scratch: Path, run_id: str) -> Path:
    """Keep refusal checks on a reserved registry after a diagnostic opens."""
    run = inspect_p05a_run(source, run_id)
    if run.status == "reserved":
        return source
    if run_id not in MONITORED_IDS:
        raise AssertionError("Only monitored runs may leave the reserved state")
    repo = scratch / "reserved"
    manifest = repo / P05A_MISSION_REL
    manifest.parent.mkdir(parents=True)
    payload = json.loads(_git(source, "show", f"{_RESERVED}:{P05A_MISSION_REL}"))
    order = (
        SPATIAL_ID if run_id == SPATIAL_ID else TIMING_ID,
        SUCCESSOR_ID,
        V3_ID,
        V4_ID,
        V5_ID,
        V6_ID,
    )
    for successor in order[1 : order.index(run_id) + 1]:
        payload["stages"][0]["result_roots"].append(
            (P05A_RESULT_PARENT / successor).as_posix()
        )
        payload["run_admissions"][successor] = {
            "status": "reserved",
            "reason": "Successor is reserved in this software control",
        }
    _write_json(manifest, payload)
    assert inspect_p05a_run(repo, run_id).status == "reserved"
    return repo


def _clone_database(source: Path, destination: Path) -> None:
    commit = _git(source, "rev-parse", "HEAD").decode().strip()
    _git(source, "clone", "--shared", "--no-checkout", str(source), str(destination))
    branch = f"refs/heads/{PLANAR_MISSION_BRANCH}"
    _git(destination, "update-ref", branch, commit)
    _git(destination, "symbolic-ref", "HEAD", branch)
    _git(destination, "read-tree", commit)
    # Reconstruct the pre-admission registry in this empty clone's index.
    # Never check out a paid run, its admission records or authority here.
    if inspect_p05a_run(source, TIMING_ID).status == "admitted":
        paths = _git(
            destination,
            "ls-files",
            "-z",
            "--",
            str(P05A_MISSION_REL),
            str(P05A_MISSION_REL.parent / "resource_plan.json"),
            str(P05A_MISSION_REL.parent / "admissions"),
            *(
                str(P05A_PROTOCOL_REL.parent / f"{run}.json")
                for run in sorted(MONITORED_IDS)
            ),
            str(P05A_RESULT_PARENT),
        )
        _git(
            destination,
            "restore",
            f"--source={_RESERVED}",
            "--staged",
            "--pathspec-from-file=-",
            "--pathspec-file-nul",
            data=paths,
        )
    # Reflinks avoid inflating the inherited, immutable result tree in scratch.
    # Git still authenticates its bytes at the common preflight.
    inherited = ("results/v3_review", "results/v4_review")
    if sys.platform == "darwin" and not _git(
        source, "status", "--porcelain", "--", *inherited
    ):
        (destination / "results").mkdir()
        copied = subprocess.run(
            [
                "/bin/cp",
                "-cRp",
                *(str(source / path) for path in inherited),
                str(destination / "results"),
            ],
            capture_output=True,
            check=False,
        )
        if copied.returncode == 0:
            files = _git(destination, "ls-files", "-z")
            checkout = (
                b"\0".join(
                    name
                    for name in files.split(b"\0")
                    if name
                    and not name.startswith(
                        (b"results/v3_review/", b"results/v4_review/")
                    )
                )
                + b"\0"
            )
            _git(destination, "checkout-index", "--stdin", "-z", data=checkout)
            return
        if any((destination / "results").iterdir()):
            raise RuntimeError(copied.stderr.decode(errors="replace"))
    _git(destination, "checkout-index", "--all")


def create_p05a_software_qualification(source_repo: Path, destination: Path) -> Path:
    """Commit the single reduced software run in a new, isolated checkout."""
    source = source_repo.resolve(strict=True)
    repo = destination.resolve()
    if repo.exists() or repo.is_relative_to(source) or source.is_relative_to(repo):
        raise ValueError("P05A qualification requires a fresh separate checkout")
    _clone_database(source, repo)
    source_revision = _git(repo, "rev-parse", "HEAD").decode().strip()
    protocol = _reduced_protocol(repo)
    run_id = P05A_SOFTWARE_QUALIFICATION_ID
    phase_names = ("generation", "independent_replay")
    phase_seconds = 180
    work_execution = digest_operands(
        {
            "scope": P05A_SOFTWARE_QUALIFICATION_SCOPE,
            "source_revision": source_revision,
            "protocol_sha256": protocol.digest,
        }
    )
    contracts = {
        phase: asdict(
            replace(
                rehearsal_contract(
                    repo, protocol, phase, source_revision=source_revision
                ),
                run_id=run_id,
                execution_sha256=work_execution,
            )
        )
        for phase in phase_names
    }
    limits = PhaseBBudget(
        aggregate_cpu_seconds=phase_seconds,
        worker_cpu_seconds=120,
        supervisor_cpu_seconds=30,
        retained_bytes=16 * 1024**2,
        temporary_bytes=16 * 1024**2,
        combined_bytes=32 * 1024**2,
        peak_rss_bytes=1024**3,
    )
    config_path = repo / P05A_PROTOCOL_REL.parent / f"{run_id}.json"
    _write_json(
        config_path,
        {
            "schema_version": P05A_CONFIG_SCHEMA,
            "study_id": P05A_STUDY_ID,
            "run_id": run_id,
            "protocol_sha256": P05A_PROTOCOL_SHA256,
            "status": "admitted",
            "scope": P05A_SOFTWARE_QUALIFICATION_SCOPE,
            "case_id": "span_j1_175_j2_175",
            "bank_id": "application",
            "task_id": "application_000",
            "settings": list(P05A_SOFTWARE_QUALIFICATION_SHAPE),
            "worker_wall_seconds": dict.fromkeys(phase_names, phase_seconds),
            "sealed_verification": {
                "cpu_seconds": 60,
                "wall_seconds": 90,
                "max_attempts": 1,
            },
            "allowance": {
                "generation_cpu_seconds": phase_seconds,
                "replay_cpu_seconds": phase_seconds,
                "retry_cpu_seconds": phase_seconds,
                "retained_bytes": limits.retained_bytes,
                "peak_combined_bytes": limits.combined_bytes,
                "peak_rss_bytes": limits.peak_rss_bytes,
                "workers": 1,
                "numeric_threads": 1,
            },
            "limits": asdict(limits),
            "recovery_limits": {
                "cpu_microseconds": 3 * phase_seconds * 1_000_000,
                "retained_bytes": limits.retained_bytes,
                "temporary_bytes": limits.temporary_bytes,
                "combined_bytes": limits.combined_bytes,
                "rss_bytes": limits.peak_rss_bytes,
                "max_attempts": 3,
            },
            "timing_work": contracts,
        },
    )
    manifest_path = repo / P05A_MISSION_REL
    registry = json.loads(manifest_path.read_text(encoding="utf-8"))
    upstream = json.loads((repo / PLANAR_PROTOCOL_REL).read_bytes())["upstream"][
        "file_sha256"
    ]
    inputs = {
        "config": {
            "path": config_path.relative_to(repo).as_posix(),
            "sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        },
        **{
            side: {"path": path.as_posix(), "sha256": upstream[path.as_posix()]}
            for side, path in (("bank", FROZEN_V3_6D_REGISTRY_REL), ("task", BANK_REL))
        },
    }
    registry["launch_authorization"] = "explicit_registered_software_qualification"
    registry["stages"][0]["result_roots"].append(
        (P05A_RESULT_PARENT / run_id).as_posix()
    )
    registry["run_admissions"][run_id] = {
        "status": "admitted",
        "reason": "Disposable reduced software qualification only",
        "inputs": inputs,
        "expected_shards": P05A_SOFTWARE_QUALIFICATION_SHARDS,
    }
    _write_json(manifest_path, registry)
    _git(repo, "add", str(manifest_path), str(config_path))
    _git(
        repo,
        "-c",
        "user.name=P05A fixture",
        "-c",
        "user.email=p05a@example.invalid",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "Admit disposable P05A software fixture",
    )
    return repo
