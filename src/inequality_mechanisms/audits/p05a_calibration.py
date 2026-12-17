"""Read sealed candidate calibration, independently recomputing the result."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Any

from inequality_mechanisms.audits.planar_p05a import (
    inspect_p05a_run,
    verify_p05a_admitted_inputs,
)
from inequality_mechanisms.audits.planar_study_package import read_object, require
from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.audits.v4_production_guard import (
    ProductionIdentity,
    _assert_no_symlink_components,
)
from inequality_mechanisms.experiments.planar_paths.calibration_batches import (
    calibration_batches,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    binding_sha256,
    build_resource_workload,
)
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import (
    calibration_workload_sha256,
    canonical_bytes,
    reconcile_calibration,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_STUDY_ID,
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    ReadMeter,
    SealedPackage,
    verify_sealed_p05a,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    execution_identity_issues,
)

P05A_CALIBRATION_ID = "p05a_calibration_v1"


def calibration_shards(protocol: PlanarProtocol) -> dict[str, str]:
    """Both phases use one predeclared configuration and exact case batches."""
    outputs = {"binding": "binding.json", "refinement": "refinement.json"}
    for phase in ("generation", "independent_replay"):
        for batch in calibration_batches(protocol.config, scope="calibration"):
            setting = f"{batch.grid_n}_{batch.edge_samples}_{batch.ticks}"
            stem = f"{phase}/{batch.case_id}/{setting}"
            outputs[stem] = f"batches/{stem}.json"
    return outputs


def _batch_inventory(protocol: PlanarProtocol) -> dict[str, list[bytes]]:
    expected: dict[str, list[bytes]] = defaultdict(list)
    anchor_ticks = protocol.config["numerics"]["calibration_reference"]["timed_ticks"]
    for resource in build_resource_workload(protocol.config, scope="calibration"):
        key = resource.key
        level = key.setting
        clock = level.timed_ticks or anchor_ticks
        batch_id = f"{key.case_id}/{level.grid_n}_{level.edge_samples}_{clock}"
        expected[batch_id].extend(
            canonical_bytes((asdict(attempt), asdict(level)))
            for attempt in resource.attempts
        )
    return {key: sorted(items) for key, items in expected.items()}


def require_independent_phases(sealed: SealedPackage) -> None:
    """Every raw batch must be charged to its own successful phase attempt."""
    phases: dict[str, set[str]] = {"generation": set(), "independent_replay": set()}
    completed = {
        receipt.attempt_id
        for receipt in sealed.metered_attempts
        if receipt.status == "completed"
    }
    for shard_id, attempt_id in sealed.published_by:
        phase = shard_id.partition("/")[0]
        if phase in phases:
            require(attempt_id in completed, "P05A raw phase lacks complete metering")
            phases[phase].add(attempt_id)
    generation, replay = phases.values()
    require(
        generation and replay and generation.isdisjoint(replay),
        "P05A replay requires successful attempts independent of generation",
    )


def verify_p05a_calibration(
    repo_root: Path, *, read_meter: ReadMeter
) -> dict[str, Any]:
    """Recompute the full numerical receipt from both exact metered raw phases.

    The execution adapter must install the registered independent meter reader.
    No external summary, pathname or expected verdict is accepted.
    """
    repo = repo_root.resolve(strict=True)
    run = inspect_p05a_run(repo, P05A_CALIBRATION_ID)
    inputs = verify_p05a_admitted_inputs(repo, run, read_only=True)
    protocol = load_p05a_protocol(repo)
    shards = calibration_shards(protocol)
    require(
        dict(run.expected_shards) == shards, "P05A calibration archive roster differs"
    )
    path = repo / run.registered_root / "manifest.json"
    _assert_no_symlink_components(repo, path, label="P05A calibration manifest")
    manifest = read_object(path)
    identity = ProductionIdentity(
        source_revision=manifest["identity"]["source_revision"],
        config_digest=inputs.config_digest,
        bank_digest=inputs.bank_digest,
        task_digest=inputs.task_digest,
        campaign_id=inputs.campaign_id,
    )
    sealed = verify_sealed_p05a(
        repo, P05A_CALIBRATION_ID, expected_identity=identity, read_meter=read_meter
    )
    require(
        sealed.status == "completed", "P05A calibration archive has incomplete work"
    )
    require_independent_phases(sealed)

    def read(shard: str) -> dict[str, Any]:
        value = read_json_text(sealed.read_shard(shard).decode("utf-8"))
        require(isinstance(value, dict), "P05A calibration shard must be a JSON object")
        return value  # type: ignore[no-any-return]

    record = read("binding")
    execution = record["execution"]
    binding = record["binding"]
    execution_issues = execution_identity_issues(
        execution, workers=1, require_storage=True
    )
    require(
        not execution_issues
        and execution["source_revision"] == identity.source_revision
        and execution["design_digest"] == calibration_workload_sha256(protocol)
        and all(
            pool["num_threads"] == 1
            for pool in execution["environment"]["numerical_runtime"]["pools"]
        )
        and binding["archive_id"] == identity.campaign_id
        and binding["run_config_sha256"] == identity.config_digest
        and binding["case_bank_sha256"] == identity.bank_digest
        and binding["task_bank_sha256"] == identity.task_digest
        and binding["source_revision"] == identity.source_revision
        and binding["execution_sha256"] == binding_sha256(execution)
        and binding["cache_regime"] == execution["cache_regime"]
        and binding["study_id"] == P05A_STUDY_ID,
        "P05A calibration execution identity, inputs or workload changed",
    )

    batch_inventory = _batch_inventory(protocol)

    def rows(phase: str) -> list[Mapping[str, Any]]:
        result = []
        for shard_id in shards:
            if shard_id.startswith(f"{phase}/"):
                batch = read(shard_id)
                require(
                    set(batch) == {"schema_version", "shard_id", "rows"}
                    and batch["schema_version"]
                    == "planar.paths.p05a.calibration_batch.v1"
                    and batch["shard_id"] == shard_id
                    and isinstance(batch["rows"], list),
                    "P05A calibration batch has a stale or malformed identity",
                )
                actual = sorted(
                    canonical_bytes((row["attempt"]["key"], row["attempt"]["setting"]))
                    for row in batch["rows"]
                )
                require(
                    actual == batch_inventory[shard_id.removeprefix(f"{phase}/")],
                    "P05A raw attempts differ from their exact case batch inventory",
                )
                result.extend(batch["rows"])
        return result

    report = reconcile_calibration(
        protocol, binding, rows("generation"), rows("independent_replay")
    )
    require(
        read("refinement") == report,
        "P05A stored numerical receipt differs from independent recomputation",
    )
    return report | {"manifest_sha256": sealed.manifest_sha256}
