"""Bounded fine-grid and fine-time witnesses for P05 resource qualification."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from threadpoolctl import threadpool_limits  # type: ignore[import-untyped]

from inequality_mechanisms.audits.planar_study_package import read_object, require
from inequality_mechanisms.audits.v4_production_guard import _git, sha256_file
from inequality_mechanisms.experiments.planar_paths.calibration_probe import (
    run_calibration_probe,
)
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_study import (
    PACKET,
    json_bytes,
)
from inequality_mechanisms.experiments.planar_paths.study_run import (
    Emit,
    run_admitted_study,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    execution_identity_issues,
    resource_execution_identity,
)

PROBES = {
    "p05_probe_spatial_fine_v1": (129, 32, 64),
    "p05_probe_timing_fine_v1": (65, 32, 128),
}
PROBE_SHARDS = {"witness": "witness.json"}


def probe_config(repo: Path, run_id: str) -> dict[str, Any]:
    require(run_id in PROBES, "Unknown P05 probe ID")
    return read_object(repo / f"configs/planar_paths/{run_id}.json")


def _validate(repo: Path, config: Mapping[str, Any], run_id: str) -> None:
    progress = read_object(repo / PACKET / "progress.json")
    p04 = progress["stages"]["P04"]
    require(
        progress["current_stage"] == "P05" and p04["state"] == "internally_complete",
        "P05 fine profile requires completed P04 software and evidence gates",
    )
    for key, receipt in (
        ("p04_readback_sha256", PACKET / p04["verification"]),
        ("p04_regression_sha256", PACKET / p04["software_gate"]),
        ("p04_manifest_sha256", Path(p04["generated_evidence"][0]) / "manifest.json"),
    ):
        require(
            sha256_file(repo / receipt) == config[key], "P05 P04 predecessor changed"
        )
    require(
        tuple(config["settings"]) == PROBES[run_id]
        and config["case_id"] == "span_j1_175_j2_175"
        and config["bank_id"] == "application"
        and config["task_id"] == "application_000",
        "P05 profile shape differs from the prospective witnesses",
    )
    with threadpool_limits(limits=1):
        actual = resource_execution_identity(
            capture_population_environment(archive_root=repo),
            source_revision=_git(repo, "rev-parse", "HEAD").strip(),
            design_digest=sha256_file(repo / f"configs/planar_paths/{run_id}.json"),
            workers=1,
            cache_regime="qualified_p05_probe",
        )
    issues = execution_identity_issues(actual, workers=1, require_storage=True)
    require(not issues, f"P05 runtime identity is unqualified: {issues}")


def compute_probe(repo: Path, config: Mapping[str, Any], emit: Emit) -> dict[str, Any]:
    protocol = load_planar_protocol(repo)
    n, edge, ticks = config["settings"]
    return run_calibration_probe(
        repo,
        protocol,
        config["case_id"],
        config["bank_id"],
        config["task_id"],
        grid_n=n,
        edge_n=edge,
        ticks=ticks,
        emit=emit,
    )


def run_probe(repo: Path, run_id: str) -> Path:
    config = probe_config(repo, run_id)

    def generate(emit: Emit) -> Iterable[tuple[str, bytes]]:
        yield "witness", json_bytes(compute_probe(repo, config, emit))

    def validate(admitted: Mapping[str, Any]) -> None:
        require(admitted == config, "P05 probe admission changed")
        _validate(repo, admitted, run_id)

    return run_admitted_study(
        repo,
        run_id,
        expected=PROBE_SHARDS,
        validate=validate,
        produce=generate,
    )
