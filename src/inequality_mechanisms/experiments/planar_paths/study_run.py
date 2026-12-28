"""Meter and publish the declared shards for a registered planar study run."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from threadpoolctl import threadpool_info, threadpool_limits  # type: ignore[import-untyped]

from inequality_mechanisms.audits.planar_paths import (
    inspect_planar_run,
    preflight_planar_fresh,
)
from inequality_mechanisms.audits.v4_production_guard import sha256_file
from inequality_mechanisms.experiments.planar_paths.static_study import (
    _publish,
    json_bytes,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    capture_population_environment,
    resource_execution_identity,
)
from inequality_mechanisms.experiments.v4.population_phase_b_limits import (
    PhaseBBudget,
    run_budgeted,
    validate_phase_b_supervision,
)

RUN_SCHEMA = "planar.paths.package.v1"
JOURNAL = "resource.jsonl"
LAUNCH = "launch.json"
MANIFEST = "manifest.json"
Emit = Callable[[dict[str, Any]], None]
Produce = Callable[[Emit], Iterable[tuple[str, bytes]]]


def _publish_bytes(path: Path, data: bytes) -> None:
    _publish(path, lambda stream: stream.write(data))


def run_admitted_study(
    repo: Path,
    run_id: str,
    *,
    expected: Mapping[str, str],
    validate: Callable[[Mapping[str, Any]], None],
    produce: Produce,
) -> Path:
    """Bind the complete roster, observed environment and one-worker ceiling."""
    plan = preflight_planar_fresh(repo, run_id)
    admission = inspect_planar_run(repo, run_id)
    assert admission.config is not None
    if expected != dict(admission.expected_shards):
        raise ValueError(f"{run_id} expected shard roster differs from the admission")
    config = json.loads((repo / admission.config.path).read_bytes())
    validate(config)
    limits = PhaseBBudget(**config["limits"])
    root = plan.destination
    repo = repo.resolve(strict=True)
    with threadpool_limits(limits=1):
        execution = resource_execution_identity(
            capture_population_environment(archive_root=repo),
            source_revision=plan.identity.source_revision,
            design_digest=plan.identity.config_digest,
            workers=1,
            cache_regime="cold_process_shared_only_within_planar_stage_worker",
        )
        cpu = execution["environment"]["processor"]
        host_ram = cpu.get("physical_memory_bytes")
        if (
            not isinstance(host_ram, int)
            or not 0 < limits.peak_rss_bytes <= host_ram // 2
        ):
            raise ValueError(
                "planar RSS limit requires verified sufficient host memory"
            )
        pools = threadpool_info()
        if not pools or any(pool["num_threads"] != 1 for pool in pools):
            raise ValueError(
                "planar runs require a verified one-thread numerical runtime"
            )
        validate_phase_b_supervision(limits)
        root.parent.mkdir(parents=True, exist_ok=True)
        root.mkdir(exist_ok=False)
        launch = {
            "schema_version": RUN_SCHEMA,
            "identity": asdict(plan.identity),
            "execution": execution,
            "registered_root": plan.registered_root,
            "verified_predecessor_locks": len(plan.verified_locks),
        }
        metadata = json_bytes(launch)
        _publish_bytes(root / LAUNCH, metadata)

        def worker(event: Emit, stopped: Callable[[], bool]) -> dict[str, Any]:
            remaining = set(expected)
            for shard_id, data in produce(event):
                if stopped():
                    raise KeyboardInterrupt
                if shard_id not in remaining:
                    raise ValueError(
                        f"unexpected or duplicate scientific shard: {shard_id}"
                    )
                _publish_bytes(root / expected[shard_id], data)
                remaining.remove(shard_id)
                event({"event": "shard_published", "shard_id": shard_id})
            if remaining:
                raise ValueError(f"worker omitted {len(remaining)} expected shards")
            return {"status": "completed", "shards": len(expected)}

        settlement = run_budgeted(
            worker,
            journal=root / JOURNAL,
            archive_root=root,
            limits=limits,
        )
        finalization_started = time.process_time()
        files: dict[str, dict[str, Any]] = {}
        for key, relative in (
            dict(expected) | {"launch": LAUNCH, "resources": JOURNAL}
        ).items():
            path = root / relative
            if path.is_file() and not path.is_symlink():
                files[key] = {
                    "path": relative,
                    "bytes": path.stat().st_size,
                    "sha256": sha256_file(path, max_bytes=limits.retained_bytes),
                }
        status = settlement["status"]
        missing = sorted(set(expected) - files.keys())
        if status == "completed" and missing:
            raise ValueError("completed planar worker omitted registered shards")
        retained = sum(row["bytes"] for row in files.values())
        final = json_bytes(
            {
                "schema_version": RUN_SCHEMA,
                "registered_root": plan.registered_root,
                "mission_id": plan.mission_id,
                "identity": launch["identity"],
                "status": status,
                "expected_scientific_shards": len(expected),
                "missing_shard_ids": missing,
                "settlement": settlement,
                "finalization": {
                    "cpu_seconds_before_manifest_publication": (
                        time.process_time() - finalization_started
                    ),
                    "supervisor_lifetime_cpu_seconds_before_manifest_publication": (
                        time.process_time()
                    ),
                    "supervisor_cpu_ceiling": limits.supervisor_cpu_seconds,
                    "bytes_before_manifest_publication": retained,
                },
                "files": files,
            }
        )
        if (
            retained + len(final) > limits.retained_bytes
            or retained + 2 * len(final) > limits.combined_bytes
        ):
            raise ValueError("planar settlement exceeds the retained ceiling")
        _publish_bytes(root / MANIFEST, final)
    return root
