"""Read sealed candidate calibration, independently recomputing the result."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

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
    WorkContracts,
    calibration_workload_sha256,
    canonical_bytes,
    reconcile_calibration,
)
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    P05A_STUDY_ID,
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import (
    ReadMeter,
    SealedPackage,
    verify_sealed_p05a,
)
from inequality_mechanisms.experiments.planar_paths.p05a_supervisor import RunSupervisor
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol
from inequality_mechanisms.experiments.planar_paths.study_run import Emit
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
    """Require completed metering for original or verified retained raw bytes."""
    phases: dict[str, set[str]] = {"generation": set(), "independent_replay": set()}
    receipts = {meter.attempt_id: meter for meter in sealed.metered_attempts}
    requests = {request.attempt_id: request for request in sealed.attempt_requests}
    hashes = {row.shard_id: row.sha256 for row in sealed.shards}
    retained = {proof.shard_id: proof for proof in sealed.retained_verifications}
    require(
        requests.keys() == receipts.keys(),
        "P05A phase metering lacks its journal reservations",
    )
    for shard_id, attempt_id in sealed.published_by:
        phase = shard_id.partition("/")[0]
        if phase not in phases:
            continue
        original = requests.get(attempt_id)
        require(
            original is not None and original.phase == phase and shard_id in hashes,
            "P05A publisher does not belong to the raw shard's phase",
        )
        meter = receipts[attempt_id]
        phases[phase].add(attempt_id)
        if meter.status != "completed":
            proof = retained.get(shard_id)
            require(proof is not None, "P05A retained shard lacks complete metering")
            assert proof is not None
            retry = requests.get(proof.retry_attempt_id)
            retry_meter = receipts.get(proof.retry_attempt_id)
            require(
                proof.publisher_attempt_id == attempt_id
                and proof.phase == phase
                and proof.sha256 == hashes[shard_id]
                and retry is not None
                and retry.phase == phase
                and retry.kind == "retry"
                and retry_meter is not None
                and retry_meter.status == "completed"
                and (shard_id, proof.sha256) in retry_meter.revalidated_shards,
                "P05A retained shard lacks independently verified same-phase metering",
            )
            phases[phase].add(proof.retry_attempt_id)
    generation, replay = phases.values()
    require(
        generation and replay and generation.isdisjoint(replay),
        "P05A replay requires successful attempts independent of generation",
    )


@dataclass(frozen=True, slots=True)
class CalibrationPhaseProof:
    """Independently authenticated journal evidence, never an archived assertion."""

    attempt_id: str
    phase: Literal["generation", "independent_replay"]
    kind: Literal["initial", "retry"]
    journal_sha256: str
    execution_sha256: str
    workload_sha256: str
    shard_sha256s: tuple[tuple[str, str], ...]


ReadPhaseProof = Callable[[str], CalibrationPhaseProof | None]


def verify_phase_proofs(
    sealed: SealedPackage,
    *,
    read_phase_proof: ReadPhaseProof,
    execution_sha256: str,
    workload_sha256: str,
    allowance: Mapping[str, int],
) -> None:
    """Reconcile independently authenticated phases, exact shard bytes and CPU."""
    require_independent_phases(sealed)
    hashed = {row.shard_id: row.sha256 for row in sealed.shards}
    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for shard, owner in sealed.published_by:
        if shard.startswith(("generation/", "independent_replay/")):
            groups[owner].append((shard, hashed[shard]))
    charges = {"generation": 0, "independent_replay": 0, "retry": 0}
    originals: set[str] = set()
    requests = {request.attempt_id: request for request in sealed.attempt_requests}
    for attempt in sealed.metered_attempts:
        request = requests[attempt.attempt_id]
        proof = read_phase_proof(attempt.attempt_id)
        if proof is None:
            raise ValueError("P05A lacks independent phase publication evidence")
        rows = tuple(sorted(groups[attempt.attempt_id]))
        require(
            proof.attempt_id == attempt.attempt_id
            and proof.phase == request.phase
            and proof.kind == request.kind
            and proof.phase in {"generation", "independent_replay"}
            and proof.kind in {"initial", "retry"}
            and proof.journal_sha256 == attempt.journal_sha256
            and proof.execution_sha256 == execution_sha256
            and proof.workload_sha256 == workload_sha256
            and proof.shard_sha256s == rows
            and all(shard.startswith(f"{proof.phase}/") for shard, _ in rows),
            "P05A phase proof differs from verified attempted work or published bytes",
        )
        if proof.kind == "initial":
            require(
                proof.phase not in originals,
                "P05A phase counted an extra initial attempt",
            )
            originals.add(proof.phase)
        else:
            require(proof.phase in originals, "P05A retry preceded its initial attempt")
        account = "retry" if proof.kind == "retry" else proof.phase
        charges[account] += attempt.cpu_microseconds
    require(
        originals == {"generation", "independent_replay"},
        "P05A lacks both initial phases",
    )
    for phase, field in (
        ("generation", "generation_cpu_seconds"),
        ("independent_replay", "replay_cpu_seconds"),
        ("retry", "retry_cpu_seconds"),
    ):
        require(
            charges[phase] <= allowance[field] * 1_000_000,
            f"P05A {phase} CPU exceeds the registered partition",
        )


def verify_p05a_calibration(
    repo_root: Path,
    *,
    read_meter: ReadMeter,
    read_phase_proof: ReadPhaseProof | None = None,
    supervisor: RunSupervisor | None = None,
    expected_source_revision: str | None = None,
    emit_timing: Emit | None = None,
    work_contracts: WorkContracts | None = None,
) -> dict[str, Any]:
    """Recompute the full numerical receipt from both exact metered raw phases.

    The execution adapter must install the registered independent meter reader.
    No external summary, pathname or expected verdict is accepted.
    """
    repo = repo_root.resolve(strict=True)
    run = inspect_p05a_run(repo, P05A_CALIBRATION_ID)
    inputs = verify_p05a_admitted_inputs(repo, run, read_only=True)
    if (
        read_phase_proof is None
        or supervisor is None
        or expected_source_revision is None
    ):
        raise ValueError(
            "P05A production supervisor or trusted source identity is unbound"
        )
    assert run.config is not None
    allowance = read_object(repo / run.config.path)["allowance"]
    protocol = load_p05a_protocol(repo)
    shards = calibration_shards(protocol)
    require(
        dict(run.expected_shards) == shards, "P05A calibration archive roster differs"
    )
    path = repo / run.registered_root / "manifest.json"
    _assert_no_symlink_components(repo, path, label="P05A calibration manifest")
    manifest = read_object(path)
    require(
        manifest["identity"]["source_revision"] == expected_source_revision,
        "P05A manifest source contradicts the independently expected revision",
    )
    identity = ProductionIdentity(
        source_revision=expected_source_revision,
        config_digest=inputs.config_digest,
        bank_digest=inputs.bank_digest,
        task_digest=inputs.task_digest,
        campaign_id=inputs.campaign_id,
    )
    sealed = verify_sealed_p05a(
        repo,
        P05A_CALIBRATION_ID,
        expected_identity=identity,
        read_meter=read_meter,
        supervisor=supervisor,
    )
    require(
        sealed.status == "completed", "P05A calibration archive has incomplete work"
    )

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

    verify_phase_proofs(
        sealed,
        read_phase_proof=read_phase_proof,
        execution_sha256=binding["execution_sha256"],
        workload_sha256=binding["workload_sha256"],
        allowance=allowance,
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
                    == "planar.paths.p05a.calibration_batch.v4"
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

        # Group adjacent clock levels and objective rows over the same overlay.
        def group(row: Mapping[str, Any]) -> tuple[str, int, int, str, str]:
            key, setting = row["attempt"]["key"], row["attempt"]["setting"]
            return (
                key["case_id"],
                setting["grid_n"],
                setting["edge_samples"],
                key["bank_id"],
                key["task_id"],
            )

        return sorted(result, key=group)

    report = reconcile_calibration(
        protocol,
        binding,
        rows("generation"),
        rows("independent_replay"),
        generation_graph=ExpectedGraphCache(repo, protocol),
        replay_graph=ExpectedGraphCache(repo, protocol),
        emit_timing=emit_timing,
        work_contracts=work_contracts,
    )
    require(
        read("refinement") == report,
        "P05A stored numerical receipt differs from independent recomputation",
    )
    return report | {"manifest_sha256": sealed.manifest_sha256}
