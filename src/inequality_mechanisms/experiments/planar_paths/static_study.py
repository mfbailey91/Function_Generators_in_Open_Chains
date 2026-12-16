"""Guarded, resource-bounded publication of P01 static controls."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict
from io import BytesIO
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np
from numpy.typing import NDArray
from threadpoolctl import (  # type: ignore[import-untyped]
    threadpool_info,
    threadpool_limits,
)

from inequality_mechanisms.audits.planar_paths import (
    inspect_planar_run,
    preflight_planar_fresh,
)
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.protocol import load_planar_protocol
from inequality_mechanisms.experiments.planar_paths.static_atlas import run_static_atlas
from inequality_mechanisms.experiments.planar_paths.static_integrals import (
    run_static_integrals,
)
from inequality_mechanisms.experiments.planar_paths.static_spatial import (
    run_static_spatial,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    open_phase_archive_file,
    publish_phase_archive_file,
    run_budgeted,
    validate_phase_b_supervision,
)

STATIC_RUN_ID = "p01_static_controls_v1"
PACKAGE_SCHEMA = "planar.paths.p01.package.v1"
PACKET = Path("docs/software/planning/codex/PLANAR_PATHS")
REPORTS = ("atlas", "integrals", "spatial")
JOURNAL = "resource.jsonl"
_INPUT_RECEIPT = PACKET / "verification/p00_preflight.json"


def static_shards(config: Mapping[str, Any]) -> dict[str, str]:
    """Enumerate all expected scientific members from the frozen P00 protocol."""
    shards = {name: f"{name}.json" for name in REPORTS}
    bins = config["p01_force_atlas"]["unique_x_grid"]["bins_per_axis_ladder"]
    for case in config["matrix"]["case_ids"]:
        for domain in ("historical_b", "full_paired"):
            for measure in ("uniform_q", *(f"cartesian_{n}" for n in bins)):
                key = f"{case}/{domain}/{measure}"
                shards[key] = f"spatial/{key}.npz"
        for bank in config["p01_force_atlas"]["goal_direction_cross"]["goal_banks"]:
            key = f"{case}/historical_b/{bank}_goals"
            shards[key] = f"spatial/{key}.npz"
    return shards


def json_bytes(payload: Mapping[str, Any]) -> bytes:
    return (json.dumps(payload, sort_keys=True, allow_nan=False) + "\n").encode()


def _publish(path: Path, write: Callable[[BinaryIO], Any]) -> None:
    temporary = path.with_name(f"{path.name}.partial")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with open_phase_archive_file(temporary) as stream:
            write(stream)
            stream.flush()
            os.fsync(stream.fileno())
        publish_phase_archive_file(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def run_static_study(repo: Path) -> Path:
    """Run all P01 controls from the clean source at their admitted exact root."""
    repo = repo.resolve(strict=True)
    plan = preflight_planar_fresh(repo, STATIC_RUN_ID)
    admission = inspect_planar_run(repo, STATIC_RUN_ID)
    assert admission.config is not None
    run_config = json.loads((repo / admission.config.path).read_bytes())
    protocol = load_planar_protocol(repo)
    shards = static_shards(protocol.config)
    if shards != dict(admission.expected_shards):
        raise ValueError("P01 admission differs from the complete spatial roster")
    progress = json.loads((repo / PACKET / "progress.json").read_bytes())
    p00 = progress["stages"]["P00"]
    if (
        p00["state"] != "internally_complete"
        or p00["verification"] != "verification/p00_preflight.json"
        or sha256_file(repo / _INPUT_RECEIPT) != run_config["p00_verification_sha256"]
        or progress["current_stage"] != "P01"
    ):
        raise ValueError("P01 requires the verified P00 receipt and P01 activation")
    limits = PhaseBBudget(**run_config["limits"])
    host_ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    if not 0 < limits.peak_rss_bytes <= host_ram // 2:
        raise ValueError("P01 memory ceiling exceeds half of known host RAM")
    root = plan.destination
    launch_identity = asdict(plan.identity)

    with threadpool_limits(limits=1):
        pools = threadpool_info()
        if not pools or any(pool["num_threads"] != 1 for pool in pools):
            raise ValueError("P01 requires a verified single-thread numerical runtime")
        execution = resource_execution_identity(
            capture_population_environment(archive_root=repo),
            source_revision=plan.identity.source_revision,
            design_digest=plan.identity.config_digest,
            workers=1,
            cache_regime="cold_process_shared_only_within_p01_worker",
        )
        validate_phase_b_supervision(limits)
        root.parent.mkdir(parents=True, exist_ok=True)
        root.mkdir(exist_ok=False)
        # Record the launch before starting numerical work, even after interruption.
        _publish(
            root / "launch.json",
            lambda stream: stream.write(
                json_bytes(
                    {
                        "identity": launch_identity,
                        "execution": execution,
                        "registered_root": plan.registered_root,
                        "verified_predecessor_locks": len(plan.verified_locks),
                    }
                )
            ),
        )

        def worker(
            event: Callable[[dict[str, Any]], None], stopped: Callable[[], bool]
        ) -> dict[str, Any]:
            completed: set[str] = set()

            def publish(key: str, write: Callable[[BinaryIO], Any]) -> None:
                if stopped():
                    raise KeyboardInterrupt
                if key in completed or key not in shards:
                    raise ValueError(f"unexpected or duplicate P01 shard: {key}")
                _publish(root / shards[key], write)
                completed.add(key)
                event(
                    {
                        "event": "shard_published",
                        "shard_id": key,
                        "worker_cpu_seconds": time.process_time(),
                    }
                )

            def spatial_shard(key: str, arrays: Mapping[str, NDArray[Any]]) -> None:
                if not arrays or any(
                    array.dtype.hasobject for array in arrays.values()
                ):
                    raise ValueError("P01 spatial records require typed numeric arrays")
                output = BytesIO()
                packed: dict[str, Any] = dict(arrays)
                np.savez_compressed(output, **packed)
                publish(key, lambda stream: stream.write(output.getvalue()))

            def publish_json(key: str, result: Mapping[str, Any]) -> None:
                payload = json_bytes(result)
                publish(key, lambda stream: stream.write(payload))

            for name in REPORTS:
                event(
                    {
                        "event": "stage_started",
                        "stage_id": name,
                        "worker_cpu_seconds": time.process_time(),
                    }
                )
                if name == "atlas":
                    result = run_static_atlas(repo, protocol.config)
                    passed = result.get("gate") == "pass"
                elif name == "integrals":
                    result = run_static_integrals(repo, protocol.config)
                    passed = result.get("passed") is True
                else:
                    result = run_static_spatial(repo, protocol, emit=spatial_shard)
                    passed = True
                publish_json(name, result)
                if not passed:
                    raise ValueError(f"P01 {name} scientific controls failed")
                event(
                    {
                        "event": "stage_completed",
                        "stage_id": name,
                        "worker_cpu_seconds": time.process_time(),
                    }
                )
            if completed != set(shards):
                raise ValueError(
                    "P01 components did not produce the frozen shard roster"
                )
            return {"status": "completed", "shards": len(completed)}

        settlement = run_budgeted(
            worker,
            journal=root / JOURNAL,
            archive_root=root,
            limits=limits,
        )
        records: dict[str, Any] = {}
        for key, relative in (
            shards | {"launch": "launch.json", "resources": JOURNAL}
        ).items():
            path = root / relative
            if path.is_file():
                records[key] = {
                    "path": relative,
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path, max_bytes=limits.retained_bytes),
                }
        status = settlement["status"]
        if status == "completed" and not set(shards) <= set(records):
            raise ValueError("completed P01 worker is missing registered shards")
        manifest = {
            "schema_version": PACKAGE_SCHEMA,
            "registered_root": plan.registered_root,
            "mission_id": plan.mission_id,
            "identity": launch_identity,
            "status": status,
            "expected_scientific_shards": len(shards),
            "settlement": settlement,
            "files": records,
        }
        metadata = json_bytes(manifest)
        if (
            sum(record["bytes"] for record in records.values()) + len(metadata)
            > limits.retained_bytes
        ):
            raise ValueError("P01 settlement exceeds its retained ceiling")
        _publish(root / "manifest.json", lambda stream: stream.write(metadata))
    return root
