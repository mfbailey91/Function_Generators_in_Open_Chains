"""P05 resource qualification controls using synthetic metering receipts."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from inequality_mechanisms.experiments.planar_paths.acceptance import (
    RefinementSetting,
)
from inequality_mechanisms.experiments.planar_paths.calibration_resources import (
    BenchmarkDimensions,
    BenchmarkReceipt,
    Cost,
    PhaseMeasurement,
    RegisteredBudget,
    RosterEnvelope,
    benchmark_receipt_sha256,
    binding_sha256,
    build_resource_workload,
    qualify_resources,
)
from inequality_mechanisms.experiments.v4.population_execution_identity import (
    PRODUCTION_ENVIRONMENT_SCHEMA,
    resource_execution_identity,
)

_PROTOCOL = Path(__file__).parents[2] / "configs/planar_paths/planar_2r_v1.json"
_CONTRACT = "a" * 64


def _config() -> dict[str, Any]:
    return json.loads(_PROTOCOL.read_bytes())  # type: ignore[no-any-return]


def _identity(*, threads: int = 1) -> dict[str, Any]:
    providers = {"library": "libsynthetic", "inspected_blas_sha256": "d" * 64}
    extensions = ("numpy_matmul", "numpy_linalg", "scipy_blas", "scipy_lapack")
    return resource_execution_identity(
        {
            "schema_version": PRODUCTION_ENVIRONMENT_SCHEMA,
            "platform": "synthetic macOS fixture",
            "python": "fixture",
            "python_implementation": "fixture",
            "processor": {
                "architecture": "arm64",
                "model": "fixture",
                "capacity_source": "darwin_sysctl",
                "active_logical_cpus": 4,
                "installed_logical_cpus": 4,
                "physical_cores": 4,
                "physical_memory_bytes": 2**30,
            },
            "storage": {
                "host": "fixture",
                "layout": "campaign_local_archives_and_scratch",
                "volume_uuid": "a" * 32,
                "allocation_block_bytes": 4096,
                "io_block_bytes": 4096,
                "mount_flags": 0,
            },
            "packages": {"numpy": "fixture", "scipy": "fixture"},
            "numerical_runtime": {
                "pools": [
                    {
                        "library": "libsynthetic",
                        "sha256": "d" * 64,
                        "user_api": "blas",
                        "internal_api": "fixture",
                        "version": "fixture",
                        "num_threads": threads,
                    }
                ],
                "dispatch": dict.fromkeys(extensions, [providers]),
                "extension_sha256": dict.fromkeys(extensions, "e" * 64),
            },
        },
        source_revision="f" * 40,
        design_digest=_CONTRACT,
        workers=1,
        cache_regime="fixture",
    )


def _small_config() -> dict[str, Any]:
    config = _config()
    config["matrix"].update(
        arm_ids=["fourbar"],
        bank_ids=["neutral"],
        domain_ids=["historical_b"],
        policy_ids=["travel"],
    )
    config["matrix"]["scopes"]["deterministic"] = {
        "case_ids": ["span_j1_095_j2_095"],
        "task_ids_by_bank": {"neutral": ["neutral_000"]},
        "primary_route_attempts": 1,
    }
    return config


def _qualified_fixture() -> tuple[
    dict[str, Any],
    BenchmarkReceipt,
    RegisteredBudget,
    RosterEnvelope,
    dict[str, Any],
]:
    config = _small_config()
    identity = _identity()
    (work,) = build_resource_workload(
        config, scope="deterministic", deterministic_setting=RefinementSetting(65, 32)
    )
    generation = PhaseMeasurement(
        "completed",
        1,
        work.roster_sha256,
        "1" * 64,
        Cost(3.0, 7, 15, 20),
        Cost(6.0, 10, 20, 30),
    )
    replay = PhaseMeasurement(
        "completed",
        1,
        work.roster_sha256,
        "2" * 64,
        Cost(2.0, 3, 4, 22),
        Cost(5.0, 5, 10, 40),
    )
    retry = replace(generation, artifact_sha256="3" * 64)
    receipt = BenchmarkReceipt(
        "deterministic",
        work.key,
        _CONTRACT,
        binding_sha256(identity),
        BenchmarkDimensions(3, 4, 2, 1, 0, 2),
        generation,
        replay,
        retry,
    )
    return config, receipt, RegisteredBudget(25, 35, 60, 72, Cost(3, 1, 2, 6)), identity


def _check(
    config: dict[str, Any],
    receipt: BenchmarkReceipt,
    budget: RegisteredBudget,
    identity: dict[str, Any],
    *,
    verified: bool = True,
    duplicated: bool = False,
    calibrated: bool = True,
    proof_sha256: str | None = None,
) -> dict[str, Any]:
    return qualify_resources(
        config,
        scope="deterministic",
        contract_sha256=_CONTRACT,
        benchmark_receipts=[receipt, receipt] if duplicated else [receipt],
        verified_artifact_sha256s={"1" * 64, "2" * 64, "3" * 64},
        verified_receipt_sha256s={benchmark_receipt_sha256(receipt)}
        if verified
        else set(),
        verified_bound_proof_sha256s={proof_sha256} if proof_sha256 else set(),
        execution_identity=identity,
        budget=budget,
        deterministic_setting=RefinementSetting(65, 32),
        calibration_report={
            "schema_version": "planar.paths.p05.refinement.v1",
            "scope": "calibration",
            "status": "pass",
        }
        if calibrated
        else None,
    )


def test_frozen_resource_keys_and_all_unmeasured_denominators() -> None:
    config = _config()
    groups = build_resource_workload(config, scope="calibration")
    assert len(groups) == 150
    assert (
        sum(
            len(group.attempts) for group in groups if not group.key.setting.timed_ticks
        )
        == 2160
    )
    assert (
        sum(len(group.attempts) for group in groups if group.key.setting.timed_ticks)
        == 720
    )
    report = qualify_resources(config, scope="calibration", contract_sha256=_CONTRACT)
    assert report["status"] == "held"
    assert report["missing_attempts_by_family"] == {"primary": 2160, "timed": 720}
    assert report["upper_bound"] is None
    full = qualify_resources(config, scope="deterministic", contract_sha256=_CONTRACT)
    assert (
        full["expected_attempts"]
        == full["missing_attempts_by_family"]
        == {"primary": 39168}
    )
    assert "missing_calibrated_setting" in full["blockers"]
    detailed = build_resource_workload(
        config, scope="deterministic", deterministic_setting=RefinementSetting(65, 32)
    )
    assert len(detailed) == 102


def test_registered_cpu_storage_rss_and_retry_bounds() -> None:
    config, receipt, budget, identity = _qualified_fixture()
    result = _check(config, receipt, budget, identity)
    assert result["status"] == "held"
    assert result["blockers"] == ["calibration_gate_has_not_passed"]
    assert result["upper_bound"] == {
        "cpu_seconds_by_phase": {
            "generation": 6,
            "independent_replay": 5,
            "bounded_retry": 6,
            "headroom": 3,
        },
        "aggregate_cpu_seconds": 20,
        "retained_bytes": 26,
        "peak_combined_bytes": 48,
        "aggregate_rss_bytes": 46,
    }
    result = _check(
        config,
        receipt,
        replace(
            budget,
            aggregate_cpu_seconds=19,
            peak_combined_bytes=47,
            aggregate_rss_bytes=45,
        ),
        identity,
    )
    assert result["status"] == "held"
    assert result["blockers"] == [
        "calibration_gate_has_not_passed",
        "aggregate_cpu_seconds_budget_exceeded",
        "peak_combined_bytes_budget_exceeded",
        "aggregate_rss_bytes_budget_exceeded",
    ]
    assert (
        "calibration_gate_has_not_passed"
        in _check(config, receipt, budget, identity, calibrated=False)["blockers"]
    )


def test_same_key_uncertainty_and_unverified_operands_keep_gate_held() -> None:
    config, receipt, budget, identity = _qualified_fixture()
    altered = replace(
        receipt,
        bounded_retry=replace(
            receipt.bounded_retry, status="censored", completed_attempts=0
        ),
    )
    result = _check(config, altered, budget, identity)
    assert result["status"] == "held"
    assert result["upper_bound"] is None
    assert "bounded_retry/censored" in result["unqualified_keys"][0]["reasons"]
    result = _check(config, receipt, budget, identity, verified=False, duplicated=True)
    assert "duplicate_benchmark_keys" in result["blockers"]
    assert "unverified_receipt_operands" in result["unqualified_keys"][0]["reasons"]
    result = _check(config, receipt, budget, _identity(threads=2))
    assert (
        "execution_requires_one_thread_per_pool" in result["execution_identity_issues"]
    )


def test_nearby_level_and_smaller_roster_cannot_supply_upper_bound() -> None:
    config, receipt, budget, identity = _qualified_fixture()
    coarse = replace(
        receipt, key=replace(receipt.key, setting=RefinementSetting(33, 32))
    )
    result = _check(config, coarse, budget, identity)
    assert result["qualified_keys"] == 0
    assert result["missing_attempts_by_family"] == {"primary": 1}
    assert "unexpected_benchmark_keys" in result["blockers"]
    sample_only = replace(
        receipt,
        generation=replace(receipt.generation, roster_sha256="9" * 64),
    )
    result = _check(config, sample_only, budget, identity)
    assert (
        "generation/incomplete_or_mismatched_roster"
        in result["unqualified_keys"][0]["reasons"]
    )


def test_partial_same_key_bound_needs_verified_target_proof() -> None:
    config, original, budget, identity = _qualified_fixture()
    roster = config["matrix"]["scopes"]["deterministic"]
    roster["task_ids_by_bank"]["neutral"].append("neutral_001")
    roster["primary_route_attempts"] = 2
    (work,) = build_resource_workload(
        config, scope="deterministic", deterministic_setting=RefinementSetting(65, 32)
    )
    proof = RosterEnvelope(
        work.roster_sha256,
        len(work.attempts),
        replace(original.dimensions, attachment_edges=4, archive_shards=4),
        "4" * 64,
    )
    witness = replace(
        original,
        generation=replace(original.generation, envelope=proof),
        independent_replay=replace(original.independent_replay, envelope=proof),
        bounded_retry=replace(original.bounded_retry, envelope=proof),
    )
    decision = _check(config, witness, budget, identity)
    assert (
        "generation/unverified_roster_upper_bound_proof"
        in (decision["unqualified_keys"][0]["reasons"])
    )
    qualified = _check(config, witness, budget, identity, proof_sha256="4" * 64)
    assert qualified["status"] == "held"
    assert qualified["blockers"] == ["calibration_gate_has_not_passed"]
    assert qualified["qualified_keys"] == 1
    assert qualified["expected_attempts"] == {"primary": 2}
    wrong = replace(
        witness,
        generation=replace(
            witness.generation,
            envelope=replace(proof, target_roster_sha256="5" * 64),
        ),
    )
    assert (
        "generation/proof_target_roster_mismatch"
        in _check(config, wrong, budget, identity, proof_sha256="4" * 64)[
            "unqualified_keys"
        ][0]["reasons"]
    )
